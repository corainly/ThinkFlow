# -*- coding: utf-8 -*-
"""自研的工作流引擎：节点 + 带条件的边。

边走不走由条件函数说了算，而条件一般来自大模型节点的 JSON 输出
（strategy、verdict 这些），所以执行路径不是写死的，支持分支和循环。
每个节点的耗时、走哪条边都记成事件流，前端流程图靠它做实时高亮。
"""
import time
from collections import defaultdict

# 特殊目标节点：结束
END = "__END__"


class NodeError(Exception):
    """节点执行失败时抛出，由引擎统一兜底处理。"""


class BaseNode:
    """节点基类。

    node_id 是图内英文标识，name/desc/pos 给流程图和界面展示用；
    max_visits 是循环护栏，防止审查-修复回路死循环。
    """

    def __init__(self, node_id, name, ntype="tool", desc="", pos=(0, 0), max_visits=3):
        self.node_id = node_id
        self.name = name
        self.ntype = ntype
        self.desc = desc
        self.pos = pos
        self.max_visits = max_visits

    def run(self, ctx: "WorkflowContext") -> dict:
        """执行节点，返回要合并进全局状态的字典。抛出异常则视为节点失败。"""
        raise NotImplementedError

    def summarize(self, state: dict, updates: dict) -> str:
        """节点完成后的简短说明，用于轨迹事件与界面展示。"""
        return ""


class Edge:
    """有向边。cond(state) 为 True 时才走这条边；按添加顺序匹配第一条。"""

    def __init__(self, src, dst, cond=None, label=""):
        self.src = src
        self.dst = dst
        self.cond = cond or (lambda state: True)
        self.label = label


class WorkflowContext:
    """一次运行的全部上下文：共享状态 + 事件轨迹 + 运行元信息。"""

    def __init__(self, llm, cfg, question, extra=None, on_event=None):
        self.llm = llm          # 大模型客户端（在线 / Mock）
        self.cfg = cfg          # 全局配置
        self.on_event = on_event  # 实时事件回调（Web轮询用），可None
        self.state = {
            "question": question,
            "mode": cfg.get("mode", "mock"),
            "error_notes": [],
            "simulate_review_fail": bool(extra.get("simulate_review_fail")) if extra else False,
            "image": extra.get("image") if extra else None,  # 图片输入 {mime,b64,name}
            # 从错题本带入的上下文：{id, subject, topic, question, answer, reason}
            "focus": extra.get("focus") if extra else None,
        }
        self.events = []        # 事件流（轨迹）
        self.visits = defaultdict(int)
        self._seq = 0

    def _next_seq(self):
        self._seq += 1
        return self._seq

    def _emit(self, event: dict):
        self.events.append(event)
        if self.on_event:
            try:
                self.on_event(event)
            except Exception:
                pass  # 回调异常不阻断工作流

    def emit_node(self, node, status, note="", dur_ms=None):
        self._emit({
            "type": "node", "seq": self._next_seq(),
            "id": node.node_id, "name": node.name, "ntype": node.ntype,
            "status": status, "note": note, "dur_ms": dur_ms,
        })

    def emit_edge(self, src, dst, label=""):
        self._emit({
            "type": "edge", "seq": self._next_seq(),
            "src": src, "dst": dst, "label": label,
        })

    def add_error(self, node, msg):
        self.state.setdefault("error_notes", []).append(f"{node.name}: {msg}")


class Workflow:
    """工作流图：节点字典 + 出边表 + 起点定义。"""

    def __init__(self, name="workflow"):
        self.name = name
        self.nodes = {}
        self.edges = defaultdict(list)
        self.start = None
        self._edge_counter = 0

    def add_node(self, node: BaseNode):
        if node.node_id in self.nodes:
            raise ValueError(f"节点重复: {node.node_id}")
        self.nodes[node.node_id] = node
        return self

    def add_edge(self, src, dst, cond=None, label=""):
        if src not in self.nodes and src != END:
            raise ValueError(f"未知源节点: {src}")
        if dst not in self.nodes and dst != END:
            raise ValueError(f"未知目标节点: {dst}")
        self.edges[src].append(Edge(src, dst, cond, label))
        return self

    def set_start(self, node_id):
        self.start = node_id
        return self

    def run(self, ctx: WorkflowContext, max_steps=40) -> dict:
        """跑完整张图，返回最终状态。节点出错时跳到 report 兜底，保证有产出。"""
        if not self.start:
            raise ValueError("工作流未设置起点")

        cur = self.start
        steps = 0
        t0 = time.time()
        ctx.state["_total_ms"] = 0

        while cur and cur != END and steps < max_steps:
            node = self.nodes.get(cur)
            if node is None:
                break
            steps += 1
            ctx.visits[cur] += 1

            # 循环护栏
            if ctx.visits[cur] > node.max_visits:
                ctx.add_error(node, f"访问次数超过上限({node.max_visits})，强制跳过")
                ctx.emit_node(node, "error", note="超出访问上限")
                cur = "report" if "report" in self.nodes and cur != "report" else END
                continue

            ctx.emit_node(node, "running")
            node_t0 = time.time()
            try:
                updates = node.run(ctx) or {}
            except NodeError as e:
                dur = int((time.time() - node_t0) * 1000)
                ctx.emit_node(node, "error", note=str(e), dur_ms=dur)
                ctx.add_error(node, str(e))
                cur = ("report" if "report" in self.nodes and node.node_id != "report"
                       else END)
                continue
            except Exception as e:
                # 大模型空输出、网络中断等非 NodeError 异常也要兜底：
                # 已跑出的部分内容仍要生成报告，不能让整页只剩一条报错。
                dur = int((time.time() - node_t0) * 1000)
                msg = str(e) or type(e).__name__
                ctx.emit_node(node, "error", note=msg, dur_ms=dur)
                ctx.add_error(node, msg)
                cur = ("report" if "report" in self.nodes and node.node_id != "report"
                       else END)
                continue

            dur = int((time.time() - node_t0) * 1000)
            ctx.state.update(updates)
            ctx.state["_total_ms"] = int((time.time() - t0) * 1000)  # 运行中累计，报告节点可实时读取
            ctx.emit_node(node, "done",
                          note=node.summarize(ctx.state, updates), dur_ms=dur)

            # 输入不是题目之类的情况：节点喊停，后面全跳过，由调用方给提示
            if ctx.state.get("halt"):
                break

            # 按条件选择下一条边
            nxt, label = None, ""
            for edge in self.edges[node.node_id]:
                try:
                    if edge.cond(ctx.state):
                        nxt, label = edge.dst, edge.label
                        break
                except Exception:
                    continue  # 条件函数异常视为不匹配
            if nxt is None:
                raise NodeError(f"节点 {node.node_id} 没有可匹配的出边")
            ctx.emit_edge(node.node_id, nxt, label)
            cur = nxt

        ctx.state["_total_ms"] = int((time.time() - t0) * 1000)
        return ctx.state

    def trace(self, ctx: WorkflowContext, question="") -> dict:
        """导出执行轨迹（存成 trace.json，过程可回溯）。"""
        st = ctx.state
        return {
            "question": question or st.get("question", ""),
            "mode": st.get("mode"),
            "model": ctx.cfg.get("model", "") or "mock",
            "strategy": st.get("strategy"),
            "route_reason": st.get("route_reason"),
            "verdict": st.get("review", {}).get("verdict") if isinstance(st.get("review"), dict) else None,
            "repair_count": st.get("repair_count", 0),
            "total_ms": st.get("_total_ms"),
            "events": ctx.events,
            "error_notes": st.get("error_notes", []),
            "visits": dict(ctx.visits),
        }

    def node_list(self):
        return [self.nodes[nid] for nid in self.nodes]
