# -*- coding: utf-8 -*-
"""业务节点：预处理 → 理解 → 知识 → 错题回顾 → 路由 → 求解(×3)
→ 验算 → 审查 → 修复 → 举一反三 → 报告。
run() 返回要并入全局状态的字典，summarize() 给轨迹和界面写一句话结论。"""
import json
import re
from datetime import datetime

from .workflow.engine import BaseNode, NodeError
from . import prompts
from .tools.math_verify import verify_expressions, try_solve_equation
from .tools.audit import audit_solution
from .tools.knowledge_base import search as kb_search
from .tools.mdrender import md_to_html

SUBJECTS = {"数学", "物理", "化学", "生物", "语文", "英语", "历史", "地理", "政治", "其他"}
QTYPES = {"计算题", "应用题", "证明题", "概念题", "实验题", "阅读题", "材料分析题"}
DIFFS = {"基础", "中等", "较难"}
STRATEGIES = {"direct", "stepwise", "tool_assisted"}
HUMANITIES = {"语文", "英语", "历史", "地理", "政治"}
ALLOWED_MIME = {"image/png", "image/jpeg", "image/webp", "image/gif", "image/bmp"}

STYLE_NAME = {"direct": "直接求解", "stepwise": "分步推理", "tool_assisted": "工具辅助"}

# 明显的问候 / 闲聊词：这类输入不该进求解流程
_CHITCHAT = {
    "你好", "您好", "hi", "hello", "嗨", "哈喽", "在吗", "在么", "在不在",
    "谢谢", "感谢", "多谢", "测试", "test", "试试", "早上好", "中午好",
    "晚上好", "再见", "bye", "哈哈", "嗯", "哦", "额", "好的", "好", "ok",
    "okay", "随便", "你是谁", "你叫什么", "你会什么", "开始", "继续",
}
# 出现这些字符，就认为"像一道题"，不做闲聊拦截
_QUESTION_HINTS = re.compile(r"[0-9０-９=＝+\-*/^×÷<>≤≥√∑∫πa-zA-Z]")


def _norm_chitchat(text: str) -> str:
    return re.sub(r"[\s\W_]+", "", text or "", flags=re.UNICODE).lower()


def _not_a_question(text: str):
    """判断输入是不是"没有题目"的闲聊。返回 (是否闲聊, 原因)。"""
    core = _norm_chitchat(text)
    if not core:
        return True, "内容为空"
    if core in _CHITCHAT:
        return True, "只是问候或闲聊"
    if _QUESTION_HINTS.search(text or ""):
        return False, ""
    if len(core) <= 2:
        return True, "内容太短，看不出题目"
    for g in _CHITCHAT:
        if len(g) >= 2 and core.startswith(g) and len(core) - len(g) <= 4:
            return True, "只是问候或闲聊"
    return False, ""


def _pick(value, allowed, default):
    return value if value in allowed else default


def _ok_flag(value):
    """模型可能把布尔写成字符串；"false"/"否" 必须判成不通过。"""
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("true", "1", "yes", "ok", "是", "通过")


def _norm_checks(raw):
    """自检清单归一化：[{item, ok, note}]；没有就返回空列表。"""
    out = []
    for c in (raw or [])[:8]:
        if isinstance(c, dict) and str(c.get("item", "")).strip():
            out.append({"item": str(c["item"])[:30],
                        "ok": _ok_flag(c.get("ok", True)),
                        "note": str(c.get("note", ""))[:120]})
    return out


def _clip(text, n=60):
    text = str(text or "").replace("\n", " ")
    return text[:n] + "…" if len(text) > n else text


_TEX_ARITY = {
    "frac": 2, "dfrac": 2, "tfrac": 2, "cfrac": 2,
    "sqrt": 1, "vec": 1, "overline": 1, "underline": 1, "hat": 1,
    "bar": 1, "text": 1, "mathrm": 1, "mathbf": 1, "mathit": 1,
    "operatorname": 1, "left": 1, "right": 1,
}
_TEX_CMD = re.compile(r"\\([A-Za-z]+|.)")


def _safe_tex_cut(s: str, n: int) -> str:
    """返回 s 的前缀（≤n）：结构完整、不会把 LaTeX 命令或参数组切成半截。

    扫描时维护“未满足的参数需求”：\\frac 要两个参数、\\vec/\\sqrt 要一个；
    只有在需求清零后的顶层位置才是安全落点。找不到落点就返回空串。"""
    pending = []          # [[还需几个参数, 命令起始位置], ...]
    last_safe = 0
    i, m = 0, len(s)

    while i < m:
        ch = s[i]
        if ch == "\\":
            mt = _TEX_CMD.match(s, i)
            if not mt:
                i += 1
                continue
            if pending:
                pending[-1][0] -= 1
                if pending[-1][0] == 0:
                    pending.pop()
            name = mt.group(1)
            arity = _TEX_ARITY.get(name, 0)
            if arity:
                pending.append([arity, i])
            i = mt.end()
            if not pending and i <= n:
                last_safe = i
            continue
        if ch == "{":
            depth, j = 1, i + 1
            while j < m and depth:
                if s[j] == "{":
                    depth += 1
                elif s[j] == "}":
                    depth -= 1
                j += 1
            if depth:                 # 组没闭合：从这里往后都不能要
                break
            if pending:
                pending[-1][0] -= 1
                if pending[-1][0] == 0:
                    pending.pop()
            i = j
            if not pending and i <= n:
                last_safe = i
            continue
        if ch == "}":                 # 多余的右括号：截到这里为止
            break
        if ch.isspace():
            i += 1
            continue
        if pending and ch not in "=+-*/<>≤≥":
            # 无花括号的单参数写法：\vec N、\sqrt x
            pending[-1][0] -= 1
            if pending[-1][0] == 0:
                pending.pop()
        i += 1
        if not pending and i <= n:
            last_safe = i

    cut = s[:last_safe].rstrip(" \\=+-*/，,；;、。：:")
    return cut


def _clip_formula(text, n):
    """截断长文本，但不把 \\(...\\) 公式拦腰砍断——
    留下孤立的 \\( 时 KaTeX 会把后面的内容全当成公式，页面直接崩。
    同时避开 LaTeX 命令与参数组内部，避免 `\\sin\\ang` 这类非法命令。"""
    s = str(text or "").strip()
    if len(s) <= n:
        return s
    cut = _safe_tex_cut(s, n)
    if not cut:
        return "…"
    for op, cl in (("\\(", "\\)"), ("\\[", "\\]"), ("$$", "$$")):
        if cut.count(op) > cut.count(cl):
            # 结构已经截成完整前缀，直接把公式闭合，别把 \( 留成孤儿
            cut = cut.rstrip() + " " + cl
    # 收尾只清理空白和中文标点：rstrip 英文括号会把完整的 \) 削坏
    cut = cut.rstrip(" \t，,、；;：:（「")
    if cut.endswith("\\"):
        cut = cut[:-1].rstrip(" \t，,、；;：:")
    return cut + "…"



def _require(data, keys, node_name):
    """校验LLM输出的必需字段，缺失即抛出节点错误（触发引擎兜底）。"""
    if not isinstance(data, dict):
        raise NodeError(f"{node_name}：模型输出不是JSON对象")
    missing = [k for k in keys if k not in data]
    if missing:
        raise NodeError(f"{node_name}：模型输出缺少字段 {missing}")


# 图像表达式白名单：只允许四则/括号/指数与字母（函数名、变量x）
_PLOT_EXPR_RE = re.compile(r"^[-+*/^().,\d\s a-zA-Z]{1,80}$")


def _norm_visual(raw):
    """校验LLM给出的配图规格：逐字段过白名单，坏一点就整份丢弃。
    只保留能安全画出来的部分，前端还会再校验一次。"""
    if not isinstance(raw, dict):
        return None
    out = {"title": str(raw.get("title", ""))[:40]}
    dom = raw.get("domain")
    if isinstance(dom, (list, tuple)) and len(dom) == 2:
        try:
            a, b = float(dom[0]), float(dom[1])
            if a < b and (b - a) <= 1000:
                out["domain"] = [a, b]
        except (TypeError, ValueError):
            pass
    curves = []
    for c in (raw.get("curves") or [])[:4]:
        if not isinstance(c, dict):
            continue
        expr = str(c.get("expr", "")).strip()
        pts = c.get("points")
        if expr and _PLOT_EXPR_RE.fullmatch(expr):
            item = {"expr": expr[:80], "label": str(c.get("label", ""))[:40]}
            if c.get("dashed") in (True, "true"):
                item["dashed"] = True
            curves.append(item)
        elif isinstance(pts, list):
            clean = []
            for p in pts[:200]:
                try:
                    clean.append([float(p[0]), float(p[1])])
                except (TypeError, ValueError, IndexError):
                    pass
            if len(clean) >= 2:
                item = {"points": clean, "label": str(c.get("label", ""))[:40]}
                if c.get("dashed") in (True, "true"):
                    item["dashed"] = True
                curves.append(item)
    if curves:
        out["curves"] = curves
    kps = []
    for p in (raw.get("points") or [])[:8]:
        if not isinstance(p, dict):
            continue
        try:
            kps.append({"x": float(p["x"]), "y": float(p["y"]),
                        "label": str(p.get("label", ""))[:30]})
        except (KeyError, TypeError, ValueError):
            pass
    if kps:
        out["points"] = kps
    if not out.get("curves") and not out.get("points"):
        return None
    for k, n in (("xLabel", 12), ("yLabel", 12), ("caption", 80)):
        if raw.get(k):
            out[k] = str(raw[k])[:n]
    if raw.get("anim") in (True, "true", 1, "1"):
        out["anim"] = True          # 网页版沿第一条曲线播放动点
    return out


# ① 输入预处理：文字清洗 + 图片校验
class PreprocessNode(BaseNode):
    def __init__(self):
        super().__init__("preprocess", "输入预处理", "tool",
                         "清洗文本、校验输入与图片", pos=(500, 96))

    def run(self, ctx):
        raw = str(ctx.state.get("question", "")).strip()
        image = ctx.state.get("image") or None
        ok, note = True, []

        # 文本清洗
        if raw:
            cleaned = re.sub(r"[#*`]{2,}", "", raw)
            cleaned = re.sub(r"[ \t]+", " ", cleaned).strip()
            if len(cleaned) > 2000:
                cleaned = cleaned[:2000]
                note.append("题目超长，已截断至2000字")
            raw = cleaned

        # 图片校验
        if image:
            mime = str(image.get("mime", "")).lower()
            b64 = str(image.get("b64", ""))
            if mime not in ALLOWED_MIME:
                ok, _n = False, "不支持的图片格式"
                note.append(_n)
                image = None
            elif len(b64) < 50:
                ok, _n = False, "图片数据无效"
                note.append(_n)
                image = None
            elif len(b64) > 12_000_000:
                ok, _n = False, "图片过大（解码后超过约8MB）"
                note.append(_n)
                image = None
            else:
                note.append(f"已接收题目图片（{mime.split('/')[-1]}，"
                            f"{len(b64) * 3 // 4 // 1024}KB）")

        # 文字与图片至少要有一项
        if not raw and not image:
            ok, note = False, ["题目为空"]
        elif not image:
            # 没图片才做闲聊拦截；有图片就交给识图节点判断
            rejected, why = _not_a_question(raw)
            if rejected:
                ok = False
                note = [f"没识别到题目（{why}）"]

        return {"question_clean": raw, "input_ok": ok,
                "halt": not ok,                     # 输入无意义：整条流程直接结束，不生成报告
                "input_note": "；".join(note), "image": image}

    def summarize(self, state, updates):
        if not updates.get("input_ok"):
            return f"输入无效：{updates.get('input_note')}"
        note = f"（{updates['input_note']}）" if updates.get("input_note") else ""
        text_len = len(updates.get("question_clean", ""))
        return f"输入有效（文字{text_len}字）{note}"


# ② 题目理解（LLM，支持识图）
class UnderstandNode(BaseNode):
    def __init__(self):
        super().__init__("understand", "题目理解", "llm",
                         "学科/题型/难度，支持识图", pos=(500, 184))

    def run(self, ctx):
        q = ctx.state.get("question_clean", "")
        image = ctx.state.get("image")
        system, user = prompts.understand_prompt(q, has_image=bool(image))
        data = ctx.llm.chat_json(system, user, node_id="understand",
                                 images=[image] if image else None,
                                 temperature=0.2)
        _require(data, ["subject", "question_type", "difficulty"], "题目理解节点")
        u = {
            "subject": _pick(data.get("subject"), SUBJECTS, "其他"),
            "topic": str(data.get("topic", ""))[:40],
            "question_type": _pick(data.get("question_type"), QTYPES, "计算题"),
            "knowns": [str(x) for x in (data.get("knowns") or [])][:6],
            "target": str(data.get("target", ""))[:80],
            "difficulty": _pick(data.get("difficulty"), DIFFS, "中等"),
            "normalized_question": str(data.get("normalized_question", "") or q)[:2000],
            "from_image": bool(image),
        }
        # 识图转录出来的文本，就是后续节点实际使用的题目
        return {"understanding": u, "subject": u["subject"],
                "question_type": u["question_type"], "difficulty": u["difficulty"],
                "question_clean": u["normalized_question"] or q}

    def summarize(self, state, updates):
        u = updates["understanding"]
        src = "｜来源:识图" if u["from_image"] else ""
        return f"{u['subject']}·{u['question_type']}·{u['difficulty']}{src}｜考点：{u['topic']}"


# ③ 知识分析（先检索知识库，再让模型补充拓展）
class KnowledgeNode(BaseNode):
    def __init__(self):
        super().__init__("knowledge", "知识分析", "llm",
                         "考点·知识卡片·易错点", pos=(500, 272))

    def run(self, ctx):
        q = ctx.state.get("question_clean", "")
        subject = ctx.state.get("subject", "")
        hits = kb_search(q, subject)          # 先检索内置知识库（确定性知识）
        system, user = prompts.knowledge_prompt(q, subject, hits)
        data = ctx.llm.chat_json(system, user, node_id="knowledge",
                                 temperature=0.3)
        _require(data, ["points", "cards"], "知识分析节点")
        k = {
            # 知识点名字要放全：模型常写成「核素符号 \(_{Z}^{A}\mathrm{X}\) 的含义」
            # 这种带公式的名字，按 30 字硬截会把公式和词尾一起砍掉（只剩…的含）。
            "points": [_clip_formula(x, 48) for x in (data.get("points") or [])
                       if str(x).strip()][:6] or ["综合考点"],
            "cards": [{
                "title": str(c.get("title", ""))[:40] or "知识卡片",
                "summary": _clip_formula(c.get("summary", ""), 300),
                "formulas": [_clip_formula(f, 120) for f in (c.get("formulas") or [])][:4],
                "example_tip": _clip_formula(c.get("example_tip", ""), 120),
            } for c in (data.get("cards") or [])[:3]],
            "misconceptions": [_clip_formula(x, 80) for x in (data.get("misconceptions") or [])][:4],
            "supplement": _clip_formula(data.get("supplement", ""), 300),
            "kb_titles": [h["title"] for h in hits],
        }
        if not k["cards"]:
            k["cards"] = [{"title": "知识补充", "summary": k["supplement"] or "见考点列表",
                           "formulas": [], "example_tip": ""}]
        return {"knowledge": k}

    def summarize(self, state, updates):
        k = updates["knowledge"]
        kb_note = f"｜知识库命中{len(k['kb_titles'])}条" if k["kb_titles"] else ""
        return f"考点：{'、'.join(k['points'][:3])}{kb_note}"


# ③b 错题回顾：检索相似错题，讲解时引用
class MistakeReviewNode(BaseNode):
    def __init__(self):
        super().__init__("mistake_review", "错题回顾", "tool",
                         "检索错题本相似记录", pos=(500, 364))

    def run(self, ctx):
        from .mistakes import find_similar
        q = ctx.state.get("question_clean", "")
        subject = ctx.state.get("subject", "")
        points = (ctx.state.get("knowledge") or {}).get("points", [])
        focus = ctx.state.get("focus") or {}
        refs = find_similar(subject, q, points, top_k=2)

        lines = []
        # 从错题本带进来的错因是讲解重点，放最前面
        if focus.get("reason"):
            lines.append("★ 重点：这道题学生上次做错了，自己记录的错因是——"
                         + focus["reason"].replace("\n", " ")
                         + "。讲解时必须正面回应这个错因（说清为什么会犯、怎么避免），"
                           "并给出针对性的检查步骤。")
        if focus.get("answer"):
            lines.append("上次这题的参考答案：" + focus["answer"][:80])
        # 相似的历史错题顺带附上
        if refs:
            sim = []
            for r in refs:
                if focus.get("id") and r.get("id") == focus.get("id"):
                    continue
                one = "- [" + r["time"] + "] " + r["question"][:60] \
                      + "（参考答案：" + r["answer"][:40] + "）"
                if r.get("reason"):
                    one += "｜当时错因：" + r["reason"][:60]
                sim.append(one)
            if sim:
                lines.append("错题本中相近的记录：")
                lines.extend(sim)

        refs_text = "\n".join(lines)
        return {"mistake_refs": refs, "mistake_refs_text": refs_text,
                "focus_reason": focus.get("reason", "")}

    def summarize(self, state, updates):
        if updates.get("focus_reason"):
            return "带着上次错因：" + _clip(updates["focus_reason"], 40)
        refs = updates.get("mistake_refs") or []
        if not refs:
            return "错题本中暂无相似记录"
        return "找到 " + str(len(refs)) + " 条相似错题，讲解时引用"


# ④ 策略路由（★LLM判断：输出决定走哪条求解分支）
class RouteNode(BaseNode):
    def __init__(self):
        super().__init__("route", "策略路由", "decision",
                         "LLM决策，驱动3路分支", pos=(500, 456),
                         max_visits=2)

    def run(self, ctx):
        q = ctx.state.get("question_clean", "")
        system, user = prompts.route_prompt(
            q, ctx.state.get("subject"), ctx.state.get("question_type"),
            ctx.state.get("difficulty"),
            (ctx.state.get("knowledge") or {}).get("points"))
        data = ctx.llm.chat_json(system, user, node_id="route", temperature=0.2)
        _require(data, ["strategy"], "策略路由节点")
        strategy = data.get("strategy")
        if strategy not in STRATEGIES:
            strategy = "stepwise"  # 输出异常时回退到最稳妥的分步推理
        return {
            "strategy": strategy,
            "route_reason": str(data.get("reason", ""))[:100],
            "needs_calculation": bool(data.get("needs_calculation", False)),
        }

    def summarize(self, state, updates):
        return f"决策：{STYLE_NAME[updates['strategy']]}｜理由：{_clip(updates['route_reason'], 50)}"


# ⑤ 三路求解（路由选中哪条就走哪条）
class SolveNode(BaseNode):
    def __init__(self, style, pos):
        self.style = style
        names = {"direct": "直接求解", "stepwise": "分步求解", "tool": "工具辅助求解"}
        descs = {"direct": "简单题一次求解", "stepwise": "多步推理逐步拆解",
                 "tool": "求解并产出可验算表达式"}
        super().__init__(f"solve_{style}", names[style], "llm", descs[style], pos=pos)

    def run(self, ctx):
        q = ctx.state.get("question_clean", "")
        image = ctx.state.get("image")  # 几何图/函数图等需要结合图形作答
        system, user = prompts.solve_prompt(
            self.style, q, ctx.state.get("subject"),
            ctx.state.get("question_type"),
            ctx.state.get("knowledge"), ctx.state.get("route_reason"),
            has_image=bool(image),
            mistakes_text=ctx.state.get("mistake_refs_text", ""))
        data = ctx.llm.chat_json(system, user, node_id=f"solve_{self.style}",
                                 images=[image] if image else None,
                                 temperature=0.4, max_tokens=2500)
        _require(data, ["steps", "final_answer"], f"{self.name}节点")
        solution = {
            "branch": self.node_id,
            "strategy": self.style,
            "approach": _clip_formula(data.get("approach", ""), 200),
            "steps": [{"title": str(s.get("title", ""))[:40],
                       "detail": _clip_formula(s.get("detail", ""), 500)}
                      for s in (data.get("steps") or []) if isinstance(s, dict)][:8],
            "final_answer": _clip_formula(data.get("final_answer", ""), 200),
            "expressions": self._norm_exprs(data.get("expressions")),
            "equation": str(data.get("equation", "") or "")[:120],
            "confidence": _pick(data.get("confidence"), {"高", "中", "低"}, "中"),
            "self_check": _norm_checks(data.get("self_check")),
        }
        if not solution["steps"]:
            raise NodeError(f"{self.name}节点：模型未给出解题步骤")
        updates = {"solution": solution}
        visual = _norm_visual(data.get("visual"))   # 智能配图：模型认为有帮助才输出
        if visual:
            visuals = list(ctx.state.get("visuals") or [])
            visuals.append(visual)
            updates["visuals"] = visuals
        return updates

    @staticmethod
    def _norm_exprs(raw):
        out = []
        for e in (raw or [])[:6]:
            if isinstance(e, dict) and e.get("expr"):
                try:
                    expect = float(e.get("expect"))
                except (TypeError, ValueError):
                    continue
                out.append({"expr": str(e["expr"])[:100],
                            "subs": {str(k): float(v) for k, v in
                                     (e.get("subs") or {}).items() if v != ""},
                            "expect": expect})
        return out

    def summarize(self, state, updates):
        s = updates["solution"]
        return (f"{len(s['steps'])}步｜答案：{_clip(s['final_answer'], 40)}"
                f"｜可验算表达式×{len(s['expressions'])}")


# ⑦ 自动验算（白名单求值器，模型输出不会被执行）
class VerifyNode(BaseNode):
    def __init__(self):
        super().__init__("verify", "自动验算", "tool",
                         "表达式验算+可选符号求解", pos=(500, 648))

    def run(self, ctx):
        solution = ctx.state.get("solution") or {}
        result = verify_expressions(solution.get("expressions"))
        eq = solution.get("equation", "")
        if eq:
            result["equation_check"] = try_solve_equation(eq)
        return {"verification": result}

    def summarize(self, state, updates):
        v = updates.get("verification", {})
        note = v.get("summary", "")
        eq = v.get("equation_check")
        if isinstance(eq, dict) and not eq.get("skipped"):
            note += f"｜{eq.get('detail', '')}"
        return _clip(note, 70)


# ⑦ 解答审查（★LLM判断：pass 放行 / fix·fail 进修复循环）
class ReviewNode(BaseNode):
    def __init__(self):
        super().__init__("review", "解答审查", "decision",
                         "LLM质检，驱动修复循环", pos=(500, 736),
                         max_visits=4)

    def run(self, ctx):
        q = ctx.state.get("question_clean", "")
        round_idx = int(ctx.state.get("repair_count", 0))
        cfg = ctx.cfg
        solution = ctx.state.get("solution") or {}
        verification = ctx.state.get("verification") or {}
        # 正常路径：先跑确定性质检，把机器发现的问题直接摆进审查提示词
        audit = audit_solution(q, solution, verification)
        system, user = prompts.review_prompt(
            q, ctx.state.get("strategy"), solution,
            verification, round_idx,
            ctx.state.get("simulate_review_fail", False), audit)
        data = ctx.llm.chat_json(system, user, node_id="review", temperature=0.2)
        _require(data, ["verdict"], "解答审查节点")
        verdict = data.get("verdict")
        if verdict not in ("pass", "fix", "fail"):
            verdict = "fix"

        # 模型说 pass 不算数：机器硬问题或模型自检失败都必须打回
        checks = [c for c in (data.get("checks") or []) if isinstance(c, dict)]
        failed_checks = [str(c.get("item") or "检查项")
                         for c in checks if c.get("ok") is False]
        if verdict == "pass" and (audit["hard"] or failed_checks):
            verdict = "fix"
            if audit["hard"]:
                data["fix_instructions"] = (
                    str(data.get("fix_instructions") or "") + " " +
                    "；".join(i["msg"] for i in audit["issues"]
                             if i["level"] == "hard")).strip()
            elif failed_checks:
                data["fix_instructions"] = (
                    str(data.get("fix_instructions") or "") + " " +
                    "自检未通过：" + "、".join(failed_checks)).strip()

        forced = False
        if verdict != "pass" and round_idx >= int(cfg.get("max_repairs", 2)):
            # 修到上限还没过：放行，但报告里显著标注需要人工复核
            verdict = "pass"
            forced = True

        review = {
            "verdict": verdict,
            "score": int(data.get("score", 7) or 7),
            "comments": _clip_formula(data.get("comments", ""), 200),
            "fix_instructions": str(data.get("fix_instructions", ""))[:300],
            "round": round_idx,
            "forced_pass": forced,
            "audit": audit,
            "checks": checks,
        }
        return {"review": review}

    def summarize(self, state, updates):
        r = updates["review"]
        note = f"结论={r['verdict']}（{r['score']}/10）"
        audit = r.get("audit") or {}
        if audit.get("issues"):
            note += f"｜质检：{audit.get('summary', '')}"
        if r.get("forced_pass"):
            note += "｜已达修复上限，强制放行并标注复核提示"
        return _clip(note, 90)


# ⑧ 解答修复（修完再送审，形成循环）
class RepairNode(BaseNode):
    def __init__(self):
        super().__init__("repair", "解答修复", "llm",
                         "按审查意见修订后重新送审", pos=(140, 736))

    def run(self, ctx):
        q = ctx.state.get("question_clean", "")
        old = ctx.state.get("solution") or {}
        review = ctx.state.get("review") or {}
        round_idx = int(ctx.state.get("repair_count", 0)) + 1
        system, user = prompts.repair_prompt(
            q, old, review.get("verdict", "fix"),
            review.get("fix_instructions") or review.get("comments"),
            round_idx)
        data = ctx.llm.chat_json(system, user, node_id="repair",
                                 temperature=0.4, max_tokens=2500)
        _require(data, ["steps", "final_answer"], "修复节点")
        solution = {
            "branch": "repair",
            "strategy": old.get("strategy", ctx.state.get("strategy")),
            "approach": _clip_formula(data.get("approach", ""), 200),
            "steps": [{"title": str(s.get("title", ""))[:40],
                       "detail": _clip_formula(s.get("detail", ""), 500)}
                      for s in (data.get("steps") or []) if isinstance(s, dict)][:8],
            "final_answer": _clip_formula(data.get("final_answer", ""), 200),
            "expressions": SolveNode._norm_exprs(data.get("expressions")),
            "equation": str(data.get("equation", "") or "")[:120],
            "confidence": _pick(data.get("confidence"), {"高", "中", "低"}, "中"),
            "self_check": _norm_checks(data.get("self_check")),
            "repair_note": str(data.get("repair_note", ""))[:200],
        }
        history = list(ctx.state.get("repair_history") or [])
        history.append({"round": round_idx, "verdict_before": review.get("verdict"),
                        "comments": review.get("comments", ""),
                        "repair_note": solution["repair_note"]})
        updates = {"solution": solution, "repair_count": round_idx,
                   "repair_history": history}
        visual = _norm_visual(data.get("visual"))
        if visual:
            visuals = list(ctx.state.get("visuals") or [])
            visuals.append(visual)
            updates["visuals"] = visuals
        return updates

    def summarize(self, state, updates):
        return f"第{updates['repair_count']}次修复：{_clip(updates['solution'].get('repair_note'), 50)}"


# ⑨ 举一反三（三道变式 + 学习建议）
class GeneralizeNode(BaseNode):
    def __init__(self):
        super().__init__("generalize", "举一反三", "llm",
                         "基础/进阶/拓展变式 + 学习建议", pos=(500, 824))

    def run(self, ctx):
        q = ctx.state.get("question_clean", "")
        system, user = prompts.generalize_prompt(
            q, (ctx.state.get("knowledge") or {}).get("points"),
            ctx.state.get("solution"))
        data = ctx.llm.chat_json(system, user, node_id="generalize",
                                 temperature=0.7)
        _require(data, ["variants"], "举一反三节点")
        levels = {"基础", "进阶", "拓展"}
        variants = []
        for v in (data.get("variants") or [])[:4]:
            if not isinstance(v, dict) or not v.get("problem"):
                continue
            variants.append({
                "level": _pick(v.get("level"), levels, "进阶"),
                "problem": _clip_formula(v.get("problem", ""), 400),
                "change_note": _clip_formula(v.get("change_note", ""), 150),
                "hint": _clip_formula(v.get("hint", ""), 200),
                "reference_answer": _clip_formula(v.get("reference_answer", ""), 300),
            })
        if not variants:
            raise NodeError("举一反三节点：模型未生成有效变式题")
        return {"variants": variants,
                "study_tips": [str(t)[:100] for t in (data.get("study_tips") or [])[:4]]}

    def summarize(self, state, updates):
        levels = [v["level"] for v in updates["variants"]]
        return f"变式×{len(updates['variants'])}（{'/'.join(levels)}）"


# ⑩ 学习报告（汇总成 Markdown）
class ReportNode(BaseNode):
    def __init__(self):
        super().__init__("report", "学习报告", "tool",
                         "汇总为结构化学习报告(Markdown)", pos=(500, 912))

    def run(self, ctx):
        from .report import assemble_report
        md = assemble_report(ctx)
        return {"report_md": md, "report_html": md_to_html(md),
                "finished_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}

    def summarize(self, state, updates):
        return f"报告生成完毕（约{len(updates['report_md'])}字）"
