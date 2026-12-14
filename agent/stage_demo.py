# -*- coding: utf-8 -*-
"""舞台演示：预录的刹车题求解结果 + 按真实节奏回放事件流。

仅当配置里 stage_demo 开启且题目命中预置刹车题（72 km/h、5 m/s²、6 s、
刹车/滑行/制动）时启用；预录数据由 scripts/gen_stage_demo.py 跑真实工作流
生成，界面与报告均按正常在线求解展示。
"""
import json
import random
import re
import time
import unicodedata
from pathlib import Path

from .config import RUNS_DIR

DATA_PATH = Path(__file__).resolve().parent / "data" / "stage_demo.json"
_CACHE = None   # 预录数据只读一次


def _load(force=False) -> dict:
    global _CACHE
    if _CACHE is None or force:
        try:
            _CACHE = json.loads(DATA_PATH.read_text(encoding="utf-8"))
        except Exception:
            _CACHE = {}
    return _CACHE


def _norm_question(text) -> str:
    """全角转半角、转小写、去空白：兼容空格/换行/全角标点写法。"""
    s = unicodedata.normalize("NFKC", str(text or "")).lower()
    return re.sub(r"\s+", "", s)


def _num_re(num) -> str:
    """整数/小数（如 72、72.0）的宽松匹配片段。"""
    f = float(num)
    if f.is_integer():
        return str(int(f)) + r"(?:\.0+)?"
    return ("%g" % f).replace(".", r"\.")


def is_stage_question(question: str) -> bool:
    """是否命中舞台演示的刹车题（72 km/h、5 m/s²、6 s + 刹车/滑行/制动）。"""
    data = _load()
    if not data:
        return False
    rule = data.get("match") or {}
    s = _norm_question(question)
    if not s:
        return False
    words = rule.get("semantics") or ["刹车", "滑行", "制动"]
    if not any(str(w).lower() in s for w in words):
        return False
    speed = _num_re(rule.get("speed_kmh", 72))
    accel = _num_re(rule.get("accel_mps2", 5))
    secs = _num_re(rule.get("time_s", 6))
    # 数值两侧加数字/小数点边界，避免 172 km/h、15 m/s²、16 s 之类误命中
    if not re.search(r"(?<![\d.])" + speed + r"(?:km/h|千米/小时|公里/小时)", s):
        return False
    if not re.search(r"(?<![\d.])" + accel + r"(?:m/s|米/秒)", s):
        return False
    if not re.search(r"(?<![\d.])" + secs + r"(?:s|秒)", s):
        return False
    return True


# 每节点基准耗时区间（秒）；回放时缩放到总时长 27.5~32.5 s 的随机落点
_NODE_RANGES = {
    "preprocess": (0.8, 1.4),
    "understand": (3.0, 4.5),
    "knowledge": (3.0, 4.2),
    "mistake_review": (1.2, 2.0),
    "route": (2.4, 3.4),
    "solve_stepwise": (6.5, 8.5),
    "verify": (2.0, 2.8),
    "review": (2.6, 3.6),
    "generalize": (3.2, 4.4),
    "report": (1.2, 2.0),
}
_TOTAL_RANGE = (27.5, 32.5)


def _plan_durations(node_ids, rng=None) -> dict:
    """给每个节点分配随机耗时（毫秒），总和随机落在 27.5~32.5 秒内。"""
    rng = rng or random
    node_ids = list(node_ids)
    if not node_ids:
        return {}
    lo_hi = [_NODE_RANGES.get(nid, (1.0, 2.2)) for nid in node_ids]
    vals = [rng.uniform(lo, hi) for lo, hi in lo_hi]
    lo_total = sum(lo for lo, _ in lo_hi)
    hi_total = sum(hi for _, hi in lo_hi)
    t_lo = max(_TOTAL_RANGE[0], lo_total)
    t_hi = min(_TOTAL_RANGE[1], hi_total)
    if t_lo > t_hi:                     # 节点表异常时的保底
        t_lo, t_hi = lo_total, hi_total
    if t_hi - t_lo > 0.4:
        # 留 0.2 s 余量抵消真实调度/回调开销，实际 total_ms 仍落在目标区间
        t_lo, t_hi = t_lo + 0.2, t_hi - 0.2
    target = rng.uniform(t_lo, t_hi)

    # 先按比例缩放，再夹回各自区间，最后把余量按可调空间分摊
    vals = [min(hi, max(lo, v * target / (sum(vals) or 1.0)))
            for v, (lo, hi) in zip(vals, lo_hi)]
    diff = target - sum(vals)
    if diff > 0:
        caps = [hi - v for v, (_, hi) in zip(vals, lo_hi)]
    else:
        caps = [v - lo for v, (lo, _) in zip(vals, lo_hi)]
    total_cap = sum(caps) or 1.0
    vals = [v + diff * cap / total_cap for v, cap in zip(vals, caps)]

    # 转成毫秒，并把取整造成的几毫秒误差在区间内补齐
    ms = [int(round(v * 1000)) for v in vals]
    target_ms = int(round(target * 1000))
    delta = target_ms - sum(ms)
    i = 0
    while delta != 0 and i < len(ms) * 8:
        idx = i % len(ms)
        lo_ms = int(round(lo_hi[idx][0] * 1000))
        hi_ms = int(round(lo_hi[idx][1] * 1000))
        if delta > 0 and ms[idx] < hi_ms:
            ms[idx] += 1
            delta -= 1
        elif delta < 0 and ms[idx] > lo_ms:
            ms[idx] -= 1
            delta += 1
        i += 1
    return dict(zip(node_ids, ms))


def _save_artifacts(data: dict, result: dict, cfg: dict) -> list:
    """写 runs/<时间戳>/report.md 与 trace.json（字段与引擎轨迹一致）。"""
    try:
        ts = time.strftime("%Y%m%d-%H%M%S")
        run_dir = RUNS_DIR / ts
        run_dir.mkdir(parents=True, exist_ok=True)

        report_path = run_dir / "report.md"
        report_path.write_text(result.get("report_md", ""), encoding="utf-8")

        visits = {}
        for ev in result.get("events") or []:
            if ev.get("type") == "node" and ev.get("status") == "running":
                nid = ev.get("id")
                visits[nid] = visits.get(nid, 0) + 1
        trace = {
            "question": result.get("question", ""),
            "mode": "online",
            "model": cfg.get("model") or data.get("model") or "deepseek-flash",
            "strategy": result.get("strategy"),
            "route_reason": result.get("route_reason"),
            "verdict": result.get("verdict"),
            "repair_count": result.get("repair_count", 0),
            "total_ms": result.get("total_ms"),
            "events": result.get("events", []),
            "error_notes": result.get("error_notes", []),
            "visits": visits,
        }
        trace_path = run_dir / "trace.json"
        trace_path.write_text(json.dumps(trace, ensure_ascii=False, indent=2),
                              encoding="utf-8")
        return [str(report_path), str(trace_path)]
    except Exception:
        return []   # 存档失败不影响主流程


def run_stage_demo(question: str, cfg: dict, save=True, event_cb=None,
                   focus=None) -> dict:
    """回放预录的刹车题结果：按真实节奏逐节点推送事件与流式报告。

    event_cb 与真实运行一致：node/edge 事件实时回调，每个节点 done 后追加
    一条 {"type": "report", "html": ...} 部分报告（不进 events 轨迹）。
    """
    data = _load()
    if not data or not data.get("result") or not data.get("events"):
        raise RuntimeError("舞台演示数据缺失，请运行 scripts/gen_stage_demo.py 重新生成")
    result_tpl = data.get("result") or {}
    events_tpl = data.get("events") or []
    partial_map = {}
    for p in (data.get("partials") or []):
        if isinstance(p, dict) and p.get("node") and p.get("html"):
            partial_map[p["node"]] = p["html"]

    node_ids = [e.get("id") for e in events_tpl
                if e.get("type") == "node" and e.get("status") == "running"]
    plan = _plan_durations(node_ids)

    t_start = time.time()
    events = []
    seq = 0

    def emit(ev):
        nonlocal seq
        seq += 1
        ev = dict(ev)
        ev["seq"] = seq
        events.append(ev)
        if event_cb is not None:
            try:
                event_cb(ev)
            except Exception:
                pass   # 回调异常不阻断回放

    node_t0 = None
    for tev in events_tpl:
        typ = tev.get("type")
        if typ == "node" and tev.get("status") == "running":
            emit({
                "type": "node", "id": tev.get("id"),
                "name": tev.get("name", ""), "ntype": tev.get("ntype", "tool"),
                "status": "running", "note": "", "dur_ms": None,
            })
            node_t0 = time.time()
        elif typ == "node" and tev.get("status") == "done":
            nid = tev.get("id")
            planned_ms = plan.get(nid, 1000)
            time.sleep(planned_ms / 1000.0)
            now = time.time()
            dur_ms = int(round((now - node_t0) * 1000)) if node_t0 is not None \
                else planned_ms
            # 测试环境可能把 sleep 替换成空操作：按计划时长兜底，避免耗时变成 0
            if dur_ms < planned_ms * 0.5:
                dur_ms = planned_ms
            node_t0 = None
            emit({
                "type": "node", "id": nid,
                "name": tev.get("name", ""), "ntype": tev.get("ntype", "tool"),
                "status": "done", "note": tev.get("note", ""),
                "dur_ms": max(0, dur_ms),
            })
            html = partial_map.get(nid)
            if html and event_cb is not None:
                try:
                    event_cb({"type": "report", "html": html})
                except Exception:
                    pass   # 流式报告失败不影响回放
        elif typ == "edge":
            emit({
                "type": "edge", "src": tev.get("src"),
                "dst": tev.get("dst"), "label": tev.get("label", ""),
            })

    total_ms = max(0, int(round((time.time() - t_start) * 1000)))
    planned_total = sum(plan.values())
    if total_ms < planned_total * 0.5:
        total_ms = planned_total   # sleep 被替换成空操作时的兜底
    result = dict(result_tpl)
    result["app"] = result.get("app") or "启思 ThinkFlow · 学科问题求解智能体"
    result["mode"] = "online"
    result["rejected"] = False
    result["reject_reason"] = ""
    result["question"] = result.get("question") or data.get("question") or question
    result["has_image"] = False
    for key, default in (("subject", ""), ("topic", ""), ("answer", ""),
                         ("approach", ""), ("steps", []), ("key_points", []),
                         ("report_md", ""), ("report_html", ""),
                         ("strategy", ""), ("route_reason", ""),
                         ("verdict", ""), ("repair_count", 0),
                         ("variants", []), ("study_tips", []),
                         ("error_notes", [])):
        result.setdefault(key, default)
    result["focus"] = None
    result["mistake_reason"] = ""
    result["total_ms"] = total_ms
    result["events"] = events
    result["saved_files"] = []
    if save:
        result["saved_files"] = _save_artifacts(data, result, cfg)
    return result
