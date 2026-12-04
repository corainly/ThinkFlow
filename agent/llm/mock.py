# -*- coding: utf-8 -*-
"""离线演示数据：从提示词里的【标记】抠出题目信息，按规则拼出演示输出。
所有数据都带 mock=True，界面上会明确标出"演示模式"，绝不冒充真实求解。"""
import re

from ..tools import knowledge_base as kb


def _marker(text: str, name: str) -> str:
    """提取提示词中【标记名】之后的整段文字（到下一个【为止）。"""
    m = re.search(r"【" + name + r"】(.*?)(?=【|$)", text, re.S)
    return m.group(1).strip() if m else ""


def _detect_subject(q: str) -> str:
    rules = [
        (r"速度|加速度|位移|牛顿|电流|电压|电阻|功率|压强|浮力|密度|m/s|焦耳|滑行|刹车", "物理"),
        (r"摩尔|化学方程式|溶液|质量分数|酸|碱|中和|金属|气体|反应", "化学"),
        (r"时光|时态|语态|从句|语法|完形|翻译|英语|阅读理解", "英语"),
        (r"文言|古诗|诗词|修辞|主旨|批注|病句|名著|赏析|作者|阅读|论语|课文|散文", "语文"),
        (r"朝代|战争|革命|条约|史料|历史|戊戌|辛亥|工业革命", "历史"),
        (r"经纬|气候|地形|板块|等高线|季风|河流|降水|地理", "地理"),
        (r"宪法|公民|法治|价值观|唯物|哲学|道德|政治", "政治"),
        (r"光合|呼吸作用|细胞|基因|染色体|生态系统", "生物"),
    ]
    for pattern, subj in rules:
        if re.search(pattern, q):
            return subj
    return "数学"


def _detect_qtype(q: str) -> str:
    if "证明" in q or "求证" in q:
        return "证明题"
    if re.search(r"阅读|赏析|主旨|文言|古诗词", q):
        return "阅读题"
    if re.search(r"材料|史料|结合材料", q):
        return "材料分析题"
    if "为什么" in q or "说明" in q or "概念" in q or "定义" in q:
        return "概念题"
    if re.search(r"应用|利润|最大|最多|费用|方案", q):
        return "应用题"
    return "计算题"


def _detect_difficulty(q: str) -> str:
    if "如图" in q or len(q) > 70:
        return "较难"
    if len(q) > 28:
        return "中等"
    return "基础"


def _numbers(q: str):
    vals = [float(v) for v in re.findall(r"\d+(?:\.\d+)?", q)]
    return (vals + [2.0, 3.0])[:2]


def _solve_template(q: str, subject: str, style: str) -> dict:
    """生成求解节点的演示数据（style: direct/stepwise/tool）。"""
    a, b = _numbers(q)
    data = {
        "mock": True,
        "approach": f"围绕「{subject}」核心考点，先审题提取已知条件，再套用对应公式求解。",
        "steps": [
            {"title": "审题与条件整理", "detail": "提取已知量与目标量，明确各量之间的关系。"},
            {"title": "调用知识卡片", "detail": "结合知识分析节点给出的公式与易错点，选择合适的解题模型。"},
        ],
        "final_answer": "",
        "expressions": [],
        "confidence": "中",
    }
    if style in ("stepwise", "tool"):
        data["steps"] += [
            {"title": "分步推理", "detail": "按逻辑链条逐步推导，每一步说明所依据的定理或公式。"},
            {"title": "结果复核", "detail": "回代检验结果是否满足题目条件，检查单位与取值范围。"},
        ]
    if style == "tool":
        # 这条表达式验算节点会真的代入算一遍
        data["expressions"] = [
            {"expr": f"{_fmt(a)}+{_fmt(b)}", "subs": {}, "expect": a + b},
            {"expr": f"{_fmt(a)}*{_fmt(b)}", "subs": {}, "expect": a * b},
        ]
        data["final_answer"] = f"计算得{_fmt(a)} + {_fmt(b)} = {_fmt(a + b)}"
    else:
        data["final_answer"] = "（离线演示）此处为示例结果。"
    visual = _demo_visual(q, subject)
    if visual:
        data["visual"] = visual
    return data


def _fmt(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else str(v)


def _tof(s, default):
    """("+"/""/"-"/数字) → float；空串按系数1处理。"""
    s = (s or "").replace(" ", "")
    if s in ("", "+"):
        return float(default)
    if s == "-":
        return -float(default)
    try:
        return float(s)
    except ValueError:
        return float(default)


def _poly_txt(a, b, c):
    """二次多项式的紧凑写法：x^2-5x+6。"""
    parts = []
    if a == 1:
        parts.append("x^2")
    elif a == -1:
        parts.append("-x^2")
    else:
        parts.append("%gx^2" % a)
    if b:
        sign = "+" if b > 0 else "-"
        mag = "" if abs(b) == 1 else "%g" % abs(b)
        parts.append(sign + mag + "x")
    if c:
        parts.append(("+" if c > 0 else "-") + "%g" % abs(c))
    return "".join(parts) or "x^2"


def _parse_quadratic(q):
    """从题面抠二次项系数：x² - 5x + 6 → (1, -5, 6)。抠不出返回 None。"""
    m = re.search(r"([+-]?\d*\.?\d*)\s*[xX]\s*[²\^]\s*2?", q)
    if not m:
        return None
    a = _tof(m.group(1), 1.0)
    if a == 0:
        a = 1.0
    rest = q[m.end():]
    b, c = 0.0, 0.0
    mb = re.match(r"\s*([+-]\s*\d+\.?\d*)\s*[xX]", rest)
    if mb:
        b = _tof(mb.group(1), 0.0)
        rest = rest[mb.end():]
    mc = re.match(r"\s*([+-]\s*\d+\.?\d*)", rest)
    if mc:
        c = _tof(mc.group(1), 0.0)
    return a, b, c


def _visual_quadratic(a, b, c):
    expr = _poly_txt(a, b, c)
    vx = -b / (2 * a)
    vy = a * vx * vx + b * vx + c
    dom = [round(vx - 3, 2), round(vx + 3, 2)]
    pts = [{"x": round(vx, 2), "y": round(vy, 2),
            "label": "顶点 (%g, %g)" % (round(vx, 2), round(vy, 2))}]
    disc = b * b - 4 * a * c
    if 0 <= disc < 1e9:
        r = disc ** 0.5
        for x in sorted({(-b + r) / (2 * a), (-b - r) / (2 * a)}):
            pts.append({"x": round(x, 2), "y": 0.0,
                        "label": "与x轴交点 (%g, 0)" % round(x, 2)})
    return {
        "title": "y = %s 的图像" % expr,
        "domain": dom,
        "curves": [{"expr": expr, "label": "y = %s" % expr}],
        "points": pts[:4],
        "xLabel": "x", "yLabel": "y",
        "caption": "对着图看：对称轴 x = %g，开口%s，最低点在 (%g, %g)。"
                    % (round(vx, 2), "向上" if a > 0 else "向下",
                       round(vx, 2), round(vy, 2)),
    }


def _visual_line(k, b0):
    expr = ("%gx" % k if k != 1 else "x") + ("" if not b0 else
            ("+" if b0 > 0 else "-") + "%g" % abs(b0))
    pts = [{"x": 0, "y": b0, "label": "截距 (0, %g)" % b0}]
    if k:
        pts.append({"x": round(-b0 / k, 2), "y": 0,
                    "label": "与x轴交点 (%g, 0)" % round(-b0 / k, 2)})
    return {
        "title": "y = %s 的图像" % expr,
        "domain": [-5, 5],
        "curves": [{"expr": expr, "label": "y = %s" % expr}],
        "points": pts,
        "xLabel": "x", "yLabel": "y",
        "caption": "一次函数是一条直线，斜率 k = %g 决定倾斜程度。" % k,
    }


def _visual_motion(q):
    """物理运动题的 v-t 图：从题面读初速/加速度/时间（刹车陷阱直接可视化）。"""
    m = re.search(r"(\d+\.?\d*)\s*km/h", q)
    if m:
        v0 = float(m.group(1)) / 3.6
    else:
        m = re.search(r"(\d+\.?\d*)\s*m/s(?!²|\^2)", q)
        if not m:
            return None
        v0 = float(m.group(1))
    ma = re.search(r"(\d+\.?\d*)\s*m/s[²\^]2?", q)
    if not ma:
        return None
    a_mag = float(ma.group(1))
    braking = bool(re.search(r"刹车|减速|滑行|停下|停止", q))
    a = -a_mag if braking else a_mag
    mt = re.search(r"(\d+\.?\d*)\s*(?:秒|s)\b", q)
    t_end = float(mt.group(1)) if mt else max(6.0, abs(v0 / a) if a else 6.0)
    if t_end > 60:
        t_end = 60.0
    # 刹车：速度减到 0 就保持 0（车不会倒着开）
    t_stop = v0 / (-a) if a < 0 and v0 > 0 else None
    series = []
    n = 48
    for i in range(n + 1):
        t = t_end * i / n
        v = v0 + a * t
        if a < 0 and v < 0:
            v = 0.0
        series.append([round(t, 3), round(v, 3)])
    pts = []
    cap = "速度按 v = v₀ + a·t 变化，斜率就是加速度。"
    if t_stop is not None:
        ts = min(t_stop, t_end)
        pts.append({"x": round(ts, 2), "y": 0.0,
                    "label": "t=%gs 时停止" % round(ts, 2)})
        if t_stop < t_end:
            cap = ("注意：速度在 t = %g s 时就降到了 0，之后车停着不动——"
                   "题目问的「%g 秒内」里，最后 %g 秒其实没有位移。"
                   % (round(t_stop, 2), round(t_end, 2),
                      round(t_end - t_stop, 2)))
    return {
        "title": "v–t 图像（初速 %g m/s，加速度 %g m/s²）" % (round(v0, 2), a),
        "domain": [0, round(t_end, 2)],
        "curves": [{"points": series, "label": "v(t)"}],
        "points": pts,
        "xLabel": "t/s", "yLabel": "v/(m/s)",
        "caption": cap,
    }


def _demo_visual(q, subject):
    """离线演示的「智能配图」判断：函数/运动学题配图，其他不配。"""
    try:
        if subject == "数学":
            quad = _parse_quadratic(q)
            if quad:
                return _visual_quadratic(*quad)
            m = re.search(r"y\s*=\s*([+-]?\d*\.?\d*)\s*x\s*([+-]\s*\d+\.?\d*)?", q)
            if m and "函数" in q + "直线":
                k = _tof(m.group(1), 1.0)
                b0 = _tof(m.group(2) or "0", 0.0)
                return _visual_line(k, b0)
            return None
        if subject == "物理" and re.search(r"速度|加速度|刹车|滑行|匀加速|匀减速|运动", q):
            return _visual_motion(q)
        return None
    except Exception:
        return None

def build_response(node_id: str, user_prompt: str) -> dict:
    """根据节点标识与提示词标记生成演示输出。"""
    q = _marker(user_prompt, "题目") or "（未提取到题目）"
    has_image = "已附带" in _marker(user_prompt, "图片")
    if has_image and q.startswith("（"):
        q = "（识图演示）图片中题目的转录内容" + (f"：{q}" if len(q) > 2 else "")
    subject = _marker(user_prompt, "学科") or _detect_subject(q)
    qtype = _marker(user_prompt, "题型") or _detect_qtype(q)
    difficulty = _marker(user_prompt, "难度") or _detect_difficulty(q)
    kb_hits = kb.search(q, subject)

    # ---------- ① 题目理解 ----------
    if node_id == "understand":
        topic = kb_hits[0]["title"] if kb_hits else f"{subject}综合问题"
        knowns = [s for s in re.split(r"[，。；;,]", q) if 2 < len(s.strip()) <= 30][:4]
        norm = q if not has_image or q.startswith("（识图演示）") else q
        return {
            "mock": True, "subject": subject, "topic": topic,
            "question_type": qtype, "difficulty": difficulty,
            "knowns": knowns or ["题目条件"],
            "target": "求解题目所要求的答案",
            "normalized_question": norm + ("" if not has_image else "（来源：图片识别）"),
        }

    # ---------- ② 策略路由 ----------
    if node_id == "route":
        humanities = subject in ("语文", "英语", "历史", "地理", "政治")
        if qtype == "证明题":
            strategy, reason = "stepwise", "证明题需要完整推理链，适合分步推理模式。"
        elif humanities:
            strategy, reason = ("direct", "人文社科题目以理解分析为主，无需计算工具。"
                                if qtype == "概念题" else
                                "需要结合材料逐层分析作答，适合分步推理模式。")
        elif subject in ("物理", "化学"):
            strategy, reason = "tool_assisted", "存在较多数值计算，适合工具辅助求解并自动验算。"
        elif "解方程" in q or re.search(r"[0-9a-z]\s*[\+\-*/]\s*[0-9a-z]", q, re.I):
            strategy, reason = "tool_assisted", "包含方程与算式求解，适合工具辅助模式。"
        elif difficulty == "基础" and qtype == "计算题":
            strategy, reason = "direct", "步骤简单、计算量小，可一次求解。"
        else:
            strategy, reason = "stepwise", "属于多步推理问题，适合分步推理模式。"
        return {"mock": True, "strategy": strategy, "reason": reason,
                "needs_calculation": strategy == "tool_assisted"}

    # ---------- ③ 知识分析 ----------
    if node_id == "knowledge":
        points = [h["title"] for h in kb_hits] or [f"{subject}核心考点"]
        cards = [{"title": h["title"], "summary": h["summary"],
                  "formulas": h["formulas"], "example_tip": "结合本题条件选用对应公式。"}
                 for h in kb_hits[:2]]
        if not cards:
            cards = [{"title": f"{subject}知识卡片",
                      "summary": "接入大模型后，此处将生成本题涉及概念的详细解释与补充。",
                      "formulas": [], "example_tip": ""}]
        misconceptions = [m for h in kb_hits for m in h["misconceptions"]][:2] or \
            ["注意审题，避免遗漏隐含条件。"]
        return {"mock": True, "points": points, "cards": cards,
                "misconceptions": misconceptions,
                "supplement": "以上卡片来自内置知识库检索（离线演示）。"}

    # ---------- ④ 求解 / 修复 ----------
    if node_id in ("solve_direct", "solve_stepwise", "solve_tool", "repair"):
        style = {"solve_direct": "direct", "solve_stepwise": "stepwise",
                 "solve_tool": "tool"}.get(node_id, "stepwise")
        data = _solve_template(q, subject, style)
        if node_id == "repair":
            data["repair_note"] = "已根据审查意见修订解题过程，补充了推理依据并复核计算。"
        return data

    # ---------- ⑤ 解答审查 ----------
    if node_id == "review":
        rnd = _marker(user_prompt, "修复轮次") or "0"
        simulate = _marker(user_prompt, "模拟审查失败") == "true"
        if simulate and rnd.strip() == "0":
            return {"mock": True, "verdict": "fix", "score": 5,
                    "comments": "解答步骤缺少推理依据，表述不完整。",
                    "fix_instructions": "请补充每一步所依据的定理/公式，并复核最终计算。"}
        return {"mock": True, "verdict": "pass", "score": 8,
                "comments": "解题思路清晰，步骤完整，验算通过，质量达标。",
                "fix_instructions": ""}

    # ---------- ⑥ 举一反三 ----------
    if node_id == "generalize":
        brief = q if len(q) <= 24 else q[:24] + "……"
        return {
            "mock": True,
            "variants": [
                {"level": "基础", "problem": f"保持「{brief}」的考点不变，将已知数据替换为更简单的数值。",
                 "change_note": "只改变数值，训练基本方法的熟练度。",
                 "hint": "套用原题的知识卡片公式即可。",
                 "reference_answer": "（离线演示）示例参考答案。"},
                {"level": "进阶", "problem": f"将「{brief}」中的一个已知量改为未知量，逆向求解。",
                 "change_note": "由正向求解变为逆向分析，考查对公式关系的理解。",
                 "hint": "先设未知数，再列关系式。",
                 "reference_answer": "（离线演示）示例参考答案。"},
                {"level": "拓展", "problem": f"为「{brief}」增加一个新约束条件，构造综合应用情境。",
                 "change_note": "增加约束后需要分类讨论或综合多个考点。",
                 "hint": "注意新条件带来的取值范围限制。",
                 "reference_answer": "（离线演示）示例参考答案。"},
            ],
            "study_tips": [
                "解题前先梳理已知与目标，养成审题习惯。",
                "做完后回代验算，善用工具验证计算结果。",
                "完成变式训练后，用自己的话总结此类题的通法。",
            ],
        }

    # 兜底
    return {"mock": True, "note": "无该节点的演示数据"}
