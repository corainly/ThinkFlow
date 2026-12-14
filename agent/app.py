# -*- coding: utf-8 -*-
"""工作流编排：把 13 个节点连成一张图，提供运行入口。

拓扑：开始 → preprocess → understand → knowledge → mistake_review → route
    → solve_direct / solve_stepwise / solve_tool   （route 的 JSON 输出驱动三路分支）
    → verify → review
    → generalize（通过）/ repair（要修）→ review 循环
    → report → 结束
容错路径：输入无意义 → preprocess 短路拒绝（不生成报告，前端给友好提示）；
节点异常 → 直达 report 兜底，保证可解释的产出。
"""
import json
import time
from pathlib import Path

from .config import RUNS_DIR
from .llm.client import build_client
from .report import assemble_report
from .tools.mdrender import md_to_html
from .workflow.engine import Workflow, WorkflowContext, END
from .workflow.diagram import render_svg
from .stage_demo import is_stage_question, run_stage_demo
from .nodes import (PreprocessNode, UnderstandNode, KnowledgeNode,
                    MistakeReviewNode, RouteNode, SolveNode,
                    VerifyNode, ReviewNode, RepairNode, GeneralizeNode, ReportNode)

APP_NAME = "启思 ThinkFlow · 学科问题求解智能体"


def build_workflow() -> Workflow:
    """构建工作流图。节点坐标和边标签同时给流程图渲染用。"""
    wf = Workflow("学科问题求解工作流")

    wf.add_node(PreprocessNode())
    wf.add_node(UnderstandNode())
    wf.add_node(KnowledgeNode())
    wf.add_node(RouteNode())
    wf.add_node(SolveNode("direct", pos=(240, 552)))
    wf.add_node(SolveNode("stepwise", pos=(500, 552)))
    wf.add_node(SolveNode("tool", pos=(760, 552)))
    wf.add_node(VerifyNode())
    wf.add_node(ReviewNode())
    wf.add_node(RepairNode())
    wf.add_node(GeneralizeNode())
    wf.add_node(ReportNode())

    # 主干
    wf.add_edge("preprocess", "understand",
                cond=lambda s: s.get("input_ok"), label="输入有效")
    wf.add_edge("preprocess", END,
                cond=lambda s: not s.get("input_ok"), label="输入无效 · 结束")
    wf.add_node(MistakeReviewNode())
    wf.add_edge("understand", "knowledge")
    wf.add_edge("knowledge", "mistake_review")
    wf.add_edge("mistake_review", "route")

    # 三路分支：走哪条由路由节点的 JSON 输出决定
    wf.add_edge("route", "solve_direct",
                cond=lambda s: s.get("strategy") == "direct", label="简单题")
    wf.add_edge("route", "solve_stepwise",
                cond=lambda s: s.get("strategy") == "stepwise", label="中档题")
    wf.add_edge("route", "solve_tool",
                cond=lambda s: s.get("strategy") == "tool_assisted", label="计算重")
    for b in ("solve_direct", "solve_stepwise", "solve_tool"):
        wf.add_edge(b, "verify")

    # 审查-修复循环
    wf.add_edge("verify", "review")
    wf.add_edge("review", "generalize",
                cond=lambda s: (s.get("review") or {}).get("verdict") == "pass",
                label="pass 通过")
    wf.add_edge("review", "repair",
                cond=lambda s: (s.get("review") or {}).get("verdict") in ("fix", "fail"),
                label="fix/fail 修复")
    wf.add_edge("repair", "verify", label="修订后重验")

    wf.add_edge("generalize", "report")
    wf.add_edge("report", END)

    wf.set_start("preprocess")
    return wf


def run_agent(question: str, cfg: dict, simulate_review_fail=False,
              image=None, save=True, event_cb=None, focus=None) -> dict:
    """跑一次完整求解，返回结果与轨迹（save=True 时存档到 runs/）。
    image 为多模态输入 {"mime","b64","name"}；focus 从错题本带入，
    错因会写进提示词，讲解直接对准上次错的地方。
    event_cb 每个节点/跳转事件触发一次，供前端轮询实时展示。
    """
    # 舞台演示：命中预置刹车题时走预录回放，在创建 LLM 客户端之前分流
    if cfg.get("stage_demo") and is_stage_question(question):
        return run_stage_demo(question, cfg, save=save, event_cb=event_cb,
                              focus=focus)
    # 舞台演示开启但未配置真实 API 时，其余题目保持原有离线演示路径
    if cfg.get("stage_demo") and not (cfg.get("api_key") and cfg.get("base_url")):
        cfg = dict(cfg)
        cfg["mode"] = "mock"

    llm = build_client(cfg)
    wf = build_workflow()
    ctx = WorkflowContext(llm, cfg, question,
                          extra={"simulate_review_fail": simulate_review_fail,
                                 "image": image,
                                 "focus": focus})

    # 每完成一个节点就推一份部分报告给前端，报告跟着流程逐步生长；不进轨迹
    if event_cb is not None:
        def _cb(ev):
            event_cb(ev)
            if ev.get("type") == "node" and ev.get("status") == "done":
                if ctx.state.get("halt"):
                    return   # 输入不是题目：不推送任何报告片段
                try:
                    event_cb({"type": "report",
                              "html": md_to_html(assemble_report(ctx, partial=True))})
                except Exception:
                    pass  # 流式报告失败不影响主流程
        ctx.on_event = _cb

    state = wf.run(ctx)

    rejected = bool(state.get("halt"))   # 输入不是题目：整条流程短路，不产出报告
    result = {
        "app": APP_NAME,
        "mode": state.get("mode"),
        "rejected": rejected,
        "reject_reason": state.get("input_note", "") if rejected else "",
        "question": state.get("question_clean", question),
        "has_image": bool(state.get("image")),
        "subject": (state.get("understanding") or {}).get("subject", ""),
        "topic": (state.get("understanding") or {}).get("topic", ""),
        "answer": (state.get("solution") or {}).get("final_answer", ""),
        "approach": (state.get("solution") or {}).get("approach", ""),
        "steps": [str(s.get("title", ""))[:40]
                  for s in ((state.get("solution") or {}).get("steps") or [])
                  if isinstance(s, dict)][:6],
        "key_points": (state.get("knowledge") or {}).get("points", []),
        "focus": state.get("focus"),        # 本次若从错题本带入，回传错因供页面展示
        "mistake_reason": (state.get("focus") or {}).get("reason", ""),
        "report_md": state.get("report_md", ""),
        "report_html": state.get("report_html", ""),
        "strategy": state.get("strategy"),
        "route_reason": state.get("route_reason"),
        "verdict": (state.get("review") or {}).get("verdict"),
        "repair_count": state.get("repair_count", 0),
        "variants": state.get("variants", []),
        "study_tips": state.get("study_tips", []),
        "total_ms": state.get("_total_ms"),
        "error_notes": state.get("error_notes", []),
        "events": ctx.events,
        "saved_files": [],
    }

    if save and not rejected:
        result["saved_files"] = save_artifacts(ctx, wf, result)
    return result


def save_artifacts(ctx, wf, result: dict) -> list:
    """把报告与执行轨迹存档到 runs/时间戳/（开发测试的过程证据）。"""
    try:
        ts = time.strftime("%Y%m%d-%H%M%S")
        run_dir = RUNS_DIR / ts
        run_dir.mkdir(parents=True, exist_ok=True)

        report_path = run_dir / "report.md"
        report_path.write_text(result.get("report_md", ""), encoding="utf-8")

        trace_path = run_dir / "trace.json"
        trace_path.write_text(json.dumps(wf.trace(ctx), ensure_ascii=False,
                                         indent=2), encoding="utf-8")
        return [str(report_path), str(trace_path)]
    except Exception:
        return []  # 存档失败不影响主流程


def render_graph_svg(theme="css") -> str:
    """渲染当前工作流的流程图。

    theme="css"：颜色走 CSS 变量（Web 端亮/暗色主题即时跟随）；
    theme="light"/"dark"：静态配色（导出文档用）。
    """
    return render_svg(build_workflow(), theme=theme)
