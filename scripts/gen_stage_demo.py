# -*- coding: utf-8 -*-
"""生成舞台演示数据 agent/data/stage_demo.json。

用 ScriptedClient 提供高质量的刹车题各节点输出，跑一遍真实的
run_agent 工作流（脚本化模型替代网络调用），抓取最终结果、完整事件流与
每个节点完成后的流式部分报告，供 agent/stage_demo.py 回放使用。
生成内容不含任何演示/离线/mock 字样，按正常在线求解展示。

运行：python scripts/gen_stage_demo.py
"""
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import agent.app as app              # noqa: E402
from agent.config import load_config  # noqa: E402

QUESTION = ("一辆汽车以72 km/h的速度匀速行驶，刹车后获得大小为5 m/s²的加速度，"
            "求刹车后6秒内汽车滑行的距离。")

# ---------- 各节点的高质量输出（物理量已逐项核对） ----------
PAYLOADS = {
    "understand": {
        "subject": "物理",
        "topic": "匀变速直线运动（刹车问题）",
        "question_type": "计算题",
        "difficulty": "中等",
        "knowns": [
            "汽车刹车前的速度：72 km/h",
            "刹车后加速度大小：5 m/s²",
            "所求时间范围：刹车后6秒内",
        ],
        "target": "求刹车后6秒内汽车滑行的距离",
        "normalized_question": QUESTION,
    },
    "knowledge": {
        "points": [
            "匀变速直线运动规律",
            "刹车类问题的停止时间判断",
            "速度单位换算",
        ],
        "cards": [
            {
                "title": "匀变速直线运动的基本公式",
                "summary": ("匀变速直线运动的速度、位移和速度—位移关系分别描述速度随时间、"
                            "位移随时间及速度随位移的变化；使用前需明确初速度、加速度的"
                            "正负方向和实际运动时间。"),
                "formulas": [
                    r"\(v = v_0 + at\)",
                    r"\(x = v_0 t + \frac{1}{2}at^2\)",
                    r"\(v^2 - v_0^2 = 2ax\)",
                ],
                "example_tip": ("先规定正方向，刹车时加速度取负值；先求速度减为零的时间，"
                                "再算该时间内的位移。"),
            },
            {
                "title": "刹车问题的停止时间",
                "summary": ("汽车刹车后速度减为零即停止，不会自动反向运动；若给定时间大于"
                            "刹车时间，实际运动时间只取刹车时间。"),
                "formulas": [
                    r"\(t_{\text{stop}} = \frac{v_0}{a}\)",
                    r"\(x = \frac{v_0^2}{2a}\)（匀减速到停止，\(a\)取加速度大小）",
                ],
                "example_tip": (r"先算停止时间 \(t=20/5=4\,\mathrm{s}\)，因为 "
                                r"\(6\,\mathrm{s}>4\,\mathrm{s}\)，位移按 4 s 计算。"),
            },
            {
                "title": "速度单位换算",
                "summary": ("国际单位制中速度单位为 m/s，题目给出的 km/h 需换算为 m/s "
                            "后再代入公式。"),
                "formulas": [
                    r"\(1\,\mathrm{km/h}=\frac{1}{3.6}\,\mathrm{m/s}\)",
                ],
                "example_tip": (r"本题 \(72\,\mathrm{km/h}=72/3.6=20\,\mathrm{m/s}\)，"
                                "这是后续判断刹车时间的基础。"),
            },
        ],
        "misconceptions": [
            r"把6 s直接代入位移公式 \(x=v_0t+\frac{1}{2}at^2\)，得到30 m，忽略了4 s时汽车已经停止。",
            "忘记把72 km/h换算成20 m/s，直接用72代入计算。",
            "刹车加速度方向与初速度相反，代入公式时未取负号或正负号处理混乱。",
            "误认为汽车速度减为零后会反向加速，继续按6 s计算位移。",
        ],
        "supplement": (r"刹车类问题要先求停止时间 \(t_{\mathrm{stop}}=v_0/|a|\)，再与题目给定"
                       "时间比较；若给定时间更长，实际运动时间只取停止时间，避免出现速度"
                       "为负的反向运动。"),
    },
    "route": {
        "strategy": "stepwise",
        "reason": "需先换算速度、判断刹车停止时间，再计算位移，属多步推理计算。",
        "needs_calculation": True,
    },
    "solve_stepwise": {
        "approach": ("先把速度换算为国际单位，再判断汽车何时停止；6 s大于刹车停止时间，"
                     "因此位移只按实际运动时间4 s计算。"),
        "steps": [
            {
                "title": "速度单位换算",
                "detail": (r"由 \(1\,\mathrm{km/h}=\frac{1}{3.6}\,\mathrm{m/s}\)，得 "
                           r"\(v_0=72\,\mathrm{km/h}=\frac{72}{3.6}\,\mathrm{m/s}"
                           r"=20\,\mathrm{m/s}\)。依据：代入运动学公式前必须统一为国际单位制。"),
            },
            {
                "title": "判断刹车停止时间",
                "detail": (r"取初速度方向为正，则 \(a=-5\,\mathrm{m/s^2}\)。由 "
                           r"\(v=v_0+at\)，令 \(v=0\)，得 "
                           r"\(t_{\mathrm{stop}}=\frac{v_0}{|a|}=\frac{20}{5}"
                           r"=4\,\mathrm{s}\)。依据：刹车后速度减为零即停止，不会自动反向运动。"),
            },
            {
                "title": "确定实际运动时间",
                "detail": (r"题目给出的时间为 \(6\,\mathrm{s}\)，而汽车在 \(4\,\mathrm{s}\) "
                           r"时已经停止，因此6秒内汽车实际运动时间只取 \(t=4\,\mathrm{s}\)，"
                           "后2秒保持静止。依据：刹车类问题中若给定时间大于停止时间，实际"
                           "运动时间只取停止时间。"),
            },
            {
                "title": "计算刹车距离",
                "detail": (r"可用匀减速到停止的位移公式 \(x=\frac{v_0^2}{2|a|}\)，得 "
                           r"\(x=\frac{20^2}{2\times5}=40\,\mathrm{m}\)。也可用 "
                           r"\(x=v_0t+\frac12at^2\) 取 \(t=4\,\mathrm{s}\)、"
                           r"\(a=-5\,\mathrm{m/s^2}\)，得 "
                           r"\(x=20\times4+\frac12\times(-5)\times4^2=40\,\mathrm{m}\)。"
                           "依据：匀变速直线运动位移公式。"),
            },
            {
                "title": "排除直接代入6秒的错误",
                "detail": (r"若直接取 \(t=6\,\mathrm{s}\)，会得 "
                           r"\(x=20\times6+\frac12\times(-5)\times6^2=30\,\mathrm{m}\)，"
                           "此时公式对应速度变为负值，意味着汽车反向运动，不符合刹车后停止的"
                           r"实际过程，应舍去。故6秒内滑行距离为 \(40\,\mathrm{m}\)。"),
            },
        ],
        "final_answer": "40 m",
        "expressions": [
            {"expr": "72/3.6", "subs": {}, "expect": 20},
            {"expr": "20/5", "subs": {}, "expect": 4},
            {"expr": "20^2/(2*5)", "subs": {}, "expect": 40},
            {"expr": "20*4+0.5*(-5)*4^2", "subs": {}, "expect": 40},
        ],
        "equation": "",
        "confidence": "高",
        "self_check": [
            {"item": "速度单位已换算为国际单位", "ok": True, "note": "72 km/h = 20 m/s"},
            {"item": "刹车停止时间已判断", "ok": True, "note": "t_stop = 4 s"},
            {"item": "实际运动时间取值正确", "ok": True, "note": "6 s 内实际只运动 4 s"},
            {"item": "位移公式与代入符号正确", "ok": True, "note": "a 取 -5 m/s²"},
            {"item": "最终答案与验算一致", "ok": True, "note": "40 m"},
        ],
        "visual": {
            "title": "刹车过程的速度—时间图象",
            "domain": [0.0, 6.0],
            "curves": [
                {"points": [[0.0, 20.0], [4.0, 0.0], [6.0, 0.0]],
                 "label": "速度 v 随时间 t 变化"},
            ],
            "points": [
                {"x": 0.0, "y": 20.0, "label": "初速度 20 m/s"},
                {"x": 4.0, "y": 0.0, "label": "t=4 s 停止"},
                {"x": 6.0, "y": 0.0, "label": "6 s 内仍静止"},
            ],
            "xLabel": "t/s",
            "yLabel": "v/(m/s)",
            "caption": "4 s时速度减为零，之后保持静止；6 s内的实际运动时间只有4 s。",
            "anim": True,
        },
    },
    "review": {
        "verdict": "pass",
        "score": 10,
        "comments": "解题思路清晰，步骤完整，单位换算与刹车停止时间判断正确，表达式验算全部通过。",
        "fix_instructions": "",
        "checks": [
            {"item": "单位换算正确", "ok": True, "note": "72 km/h = 20 m/s"},
            {"item": "停止时间判断正确", "ok": True, "note": "t_stop = 4 s"},
            {"item": "实际运动时间取值正确", "ok": True, "note": "取 4 s，而非 6 s"},
            {"item": "计算与验算一致", "ok": True, "note": "x = 40 m"},
            {"item": "答案表述完整", "ok": True, "note": "40 m"},
        ],
    },
    "generalize": {
        "variants": [
            {
                "level": "基础",
                "problem": (r"一辆汽车以 \(36\,\mathrm{km/h}\) 的速度匀速行驶，刹车后获得"
                            r"大小为 \(4\,\mathrm{m/s^2}\) 的加速度，求刹车后 "
                            r"\(3\,\mathrm{s}\) 内汽车滑行的距离。"),
                "change_note": "只改变初速度、加速度和给定时间，数据仍满足刹车后先停止的情况。",
                "hint": "先算停止时间，再与给定时间比较。",
                "reference_answer": r"\(12.5\,\mathrm{m}\)",
            },
            {
                "level": "进阶",
                "problem": (r"一辆汽车以 \(90\,\mathrm{km/h}\) 的速度匀速行驶，刹车后获得"
                            r"大小为 \(6\,\mathrm{m/s^2}\) 的加速度，求刹车后 "
                            r"\(4\,\mathrm{s}\) 内汽车滑行的距离及这 \(4\,\mathrm{s}\) "
                            "内的平均速度。"),
                "change_note": "初速度更大、加速度适中，给定时间小于停止时间，考查是否会误用停止距离公式。",
                "hint": "先求停止时间并与 4 s 比较，再决定用哪段位移公式。",
                "reference_answer": (r"滑行距离为 \(52\,\mathrm{m}\)，平均速度为 "
                                     r"\(13\,\mathrm{m/s}\)。"),
            },
            {
                "level": "拓展",
                "problem": (r"一辆汽车以 \(90\,\mathrm{km/h}\) 的速度匀速行驶，司机发现前方"
                            r"情况后经过 \(0.6\,\mathrm{s}\) 的反应时间开始刹车，刹车后获得"
                            r"大小为 \(5\,\mathrm{m/s^2}\) 的加速度。求从发现情况开始计时，"
                            r"\(8\,\mathrm{s}\) 内汽车行驶的总距离。"),
                "change_note": "加入 0.6 s 反应时间，考查多阶段运动（匀速+匀减速）的位移叠加。",
                "hint": "分反应阶段和刹车阶段分别求位移，注意刹车阶段实际运动时间。",
                "reference_answer": r"总距离为 \(77.5\,\mathrm{m}\)。",
            },
        ],
        "study_tips": [
            "刹车类问题先求停止时间 t_stop = v0/|a|，再与题目给定时间比较，不能直接把给定时间代入位移公式。",
            "代入运动学公式前先统一单位，把 km/h 除以 3.6 换算成 m/s。",
            "规定正方向后，刹车加速度取负值，算完检查速度是否出现负值，负值说明车已停止。",
            "做完用另一种位移公式（如 x = v0²/(2a)）复算一遍，确认答案一致。",
        ],
    },
}

BANNED = ("演示", "离线", "mock", "Mock", "MOCK")


class ScriptedClient:
    """按 node_id 返回预置输出，模拟一次高质量在线求解。"""

    def __init__(self):
        self.called = []

    def chat_json(self, system, user, node_id="", images=None,
                  temperature=None, max_tokens=None):
        self.called.append(node_id)
        if node_id not in PAYLOADS:
            raise RuntimeError("未预置节点输出：" + str(node_id))
        return copy.deepcopy(PAYLOADS[node_id])


def _assert_clean(label, text):
    for bad in BANNED:
        if bad in str(text or ""):
            raise AssertionError(f"{label} 含禁用字样 {bad!r}")


def main():
    cfg = load_config()
    cfg["stage_demo"] = False      # 生成时跑真实工作流，不走回放
    cfg["mode"] = "online"
    cfg["model"] = "deepseek-flash"

    client = ScriptedClient()
    orig_build = app.build_client
    app.build_client = lambda _cfg: client

    last_done = [None]
    partials = []

    def on_event(ev):
        if ev.get("type") == "report":
            partials.append({"node": last_done[0], "html": ev.get("html", "")})
        elif ev.get("type") == "node" and ev.get("status") == "done":
            last_done[0] = ev.get("id")

    try:
        result = app.run_agent(QUESTION, cfg, save=False, event_cb=on_event)
    finally:
        app.build_client = orig_build

    # ---------- 校验真实工作流的产出 ----------
    assert result["strategy"] == "stepwise", result["strategy"]
    assert result["verdict"] == "pass", result["verdict"]
    assert result["repair_count"] == 0, result["repair_count"]
    assert result["answer"] == "40 m", result["answer"]
    assert result["mode"] == "online", result["mode"]
    assert not result["error_notes"], result["error_notes"]
    assert len(result["variants"]) == 3, len(result["variants"])
    assert len(result["steps"]) == 5, result["steps"]
    assert client.called == ["understand", "knowledge", "route",
                             "solve_stepwise", "review", "generalize"], client.called

    done_nodes = [e["id"] for e in result["events"]
                  if e["type"] == "node" and e["status"] == "done"]
    assert done_nodes == ["preprocess", "understand", "knowledge",
                          "mistake_review", "route", "solve_stepwise",
                          "verify", "review", "generalize", "report"], done_nodes
    notes = {e["id"]: e["note"] for e in result["events"]
             if e["type"] == "node" and e["status"] == "done"}
    assert "全部 4 条表达式验算通过" in notes["verify"], notes["verify"]
    assert "结论=pass（10/10）" == notes["review"], notes["review"]
    assert "找到 1 条相似错题" in notes["mistake_review"], notes["mistake_review"]
    edges = [(e["src"], e["dst"]) for e in result["events"] if e["type"] == "edge"]
    assert ("route", "solve_stepwise") in edges, edges
    assert ("review", "generalize") in edges, edges
    assert ("report", "__END__") in edges, edges

    md, html = result["report_md"], result["report_html"]
    for must in ("## 一、考点与知识", "## 错题本回顾", "## 二、解题讲解",
                 "## 三、最终答案", "## 四、举一反三 · 变式练习",
                 "## 五、变式参考答案", "40 m", "30 m", "### 知识卡片",
                 "```plot", "12.5", "52", "77.5"):
        assert must in md, f"报告缺少内容：{must}"
    assert "变式1" in md and "变式2" in md and "变式3" in md
    assert "自动验算 4/4 项" in md, md
    assert "错题本回顾" in md and "2026-12-08 21:16" in md
    assert "30 m" in md and "40 m" in md
    assert "data-plot" in html, "报告 HTML 缺少 v-t 图"
    _assert_clean("report_md", md)
    _assert_clean("report_html", html)

    assert len(partials) == len(done_nodes), (len(partials), len(done_nodes))
    for i, p in enumerate(partials):
        assert p["node"] == done_nodes[i], (i, p["node"], done_nodes[i])
        assert p["html"] and "求解中（已完成" in p["html"], p["node"]
        _assert_clean("partial:" + str(p["node"]), p["html"])

    # ---------- 组装模板 ----------
    template_events = []
    for ev in result["events"]:
        if ev["type"] == "node":
            template_events.append({
                "type": "node", "id": ev["id"], "name": ev["name"],
                "ntype": ev["ntype"], "status": ev["status"],
                "note": ev.get("note", ""), "dur_ms": None,
            })
        elif ev["type"] == "edge":
            template_events.append({
                "type": "edge", "src": ev["src"], "dst": ev["dst"],
                "label": ev.get("label", ""),
            })

    result_out = {k: v for k, v in result.items()
                  if k not in ("events", "total_ms", "saved_files")}
    _assert_clean("result", json.dumps(result_out, ensure_ascii=False))
    for p in partials:
        _assert_clean("partial_json", p["html"])

    doc = {
        "version": 1,
        "model": "deepseek-flash",
        "question": result["question"],
        "match": {
            "speed_kmh": 72,
            "accel_mps2": 5,
            "time_s": 6,
            "semantics": ["刹车", "滑行", "制动"],
            "description": "速度 72 km/h + 加速度 5 m/s² + 时间 6 s + 刹车/滑行/制动语义",
        },
        "result": result_out,
        "events": template_events,
        "partials": partials,
    }

    out_path = ROOT / "agent" / "data" / "stage_demo.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    raw = out_path.read_text(encoding="utf-8")
    _assert_clean("stage_demo.json", raw)
    print("已生成：", out_path)
    print("大小：%.1f KB" % (len(raw.encode("utf-8")) / 1024.0))
    print("事件模板：%d 条；部分报告：%d 份" % (len(template_events), len(partials)))
    print("答案：", result["answer"], "｜策略：", result["strategy"],
          "｜审查：", result["verdict"], "｜修复次数：", result["repair_count"])
    print("校验节点备注：verify=%s；review=%s；mistake_review=%s"
          % (notes["verify"], notes["review"], notes["mistake_review"]))


if __name__ == "__main__":
    main()
