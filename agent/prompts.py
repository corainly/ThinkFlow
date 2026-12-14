# -*- coding: utf-8 -*-
"""提示词模板。每个节点一份 system 人设 + 一个 JSON 输出格式，
【标记】用来往提示词里塞上下文（Mock 模式也从这里抠数据）。"""
import json


def _d(obj) -> str:
    """把字典紧凑地序列化为提示词片段。"""
    return json.dumps(obj, ensure_ascii=False, indent=1)


def _json_rule() -> str:
    return "（重要：只输出一个合法的JSON对象，不要输出任何其他文字或代码块标记。）"


# 数学公式的排版要求，注入到相关节点的提示词
_MATHNOTE = (
    "【数学公式排版】所有数学表达式一律使用 LaTeX 格式：行内公式用 \\( ... \\)，"
    "独立公式用 $$ ... $$。示例：分数 \\( \\frac{-b \\pm \\sqrt{b^2-4ac}}{2a} \\)、"
    "根号 \\( \\sqrt{5} \\)、乘号 \\( 3 \\times 4 \\)、上标 \\( x^2 \\)。"
    "禁止使用 Unicode 上标（如 x²、½）描述数学式。"
    "禁止使用 Unicode 数学字母、组合向量箭头或 Unicode 上下标（如 𝑁⃗、𝑣⃗、x₁）；"
    "向量写成 \\( \\vec{N} \\)，下标写成 \\( N_1 \\)。"
    "注意：JSON 中 expressions.expr 字段保持可求值的 Python 算术表达式（如 (5 + sqrt(1)) / 2），不要用 LaTeX。"
    "另外：JSON 字符串值内禁止使用未转义的英文双引号——引用词语请改用中文引号「」或『』。"
)


# ① 题目理解
UNDERSTAND_SYSTEM = (
    "你是资深学科教研专家，擅长快速而准确地分析学科题目（覆盖数学、物理、化学、"
    "生物、语文、英语、历史、地理、政治等全学科）。你的任务：识别学科与题型，"
    "评估难度，提取已知条件与求解目标，并把题目整理为规范表述。"
    "若附带题目图片，必须先仔细识别图片中的全部题目内容（文字、图形、表格），"
    "并把图形里的几何关系一并写进 normalized_question：斜面朝向与倾角、挡板/墙壁位置、"
    "各物体的连接方式（绳/杆/弹簧/接触面）、图中标注的角度或长度；不能只转录文字。"
    "再进行分析。" + _json_rule()
)

UNDERSTAND_USER = """请分析下面这道题目，按给定JSON结构输出。
{{
  "subject": "数学/物理/化学/生物/语文/英语/历史/地理/政治/其他 之一",
  "topic": "核心考点名称（如：一元二次方程）",
  "question_type": "计算题/应用题/证明题/概念题/实验题/阅读题/材料分析题 之一",
  "knowns": ["已知条件1", "已知条件2"],
  "target": "题目要求解或证明的目标",
  "difficulty": "基础/中等/较难 之一",
  "normalized_question": "规范化后的题目表述（若题目来自图片，此处必须是完整的识图转录文本）"
}}

【题目】__QUESTION__
【图片】__IMAGE__"""

# ② 知识分析
KNOWLEDGE_SYSTEM = (
    "你是学科知识图谱专家。任务：找出题目考查的知识点，生成知识卡片"
    "（概念解释与公式），指出常见易错点，并针对本题做知识补充讲解。"
    "可以参考给出的知识库检索结果，但不要局限于它。" + _json_rule()
)

KNOWLEDGE_USER = """请为下面这道题做知识分析，按给定JSON结构输出。
{{
  "points": ["考点1", "考点2"],
  "cards": [
    {{"title": "卡片标题", "summary": "概念解释（2-3句）",
      "formulas": ["相关公式"], "example_tip": "解题时如何使用"}}
  ],
  "misconceptions": ["常见易错点1", "易错点2"],
  "supplement": "针对本题的知识补充说明（2-3句话）"
}}

__MATHNOTE__

【题目】__QUESTION__
【学科】__SUBJECT__
【知识库检索结果】__KB__"""

# ③ 策略路由（★LLM判断节点）
ROUTE_SYSTEM = (
    "你是解题策略规划专家。根据题目理解与知识分析结果，判断该题最适合的"
    "求解策略并说明理由。策略定义：direct=直接求解（概念辨析/一步计算）；"
    "stepwise=分步推理（多步逻辑、证明、综合应用）；"
    "tool_assisted=工具辅助（计算量大、需要解方程或数值验算）。" + _json_rule()
)

ROUTE_USER = """请判断下面这道题的最优求解策略，按给定JSON结构输出。
{{
  "strategy": "direct/stepwise/tool_assisted 之一",
  "reason": "选择理由（60字以内中文）",
  "needs_calculation": true或false
}}

判定标准：概念辨析或一步计算选 direct；多步推理、证明、综合应用、
阅读分析、材料分析选 stepwise；计算量大、需要解方程或数值验算选 tool_assisted
（语文/英语/历史/政治等人文社科类题目一般不选 tool_assisted）。

__MATHNOTE__

【题目】__QUESTION__
【学科】__SUBJECT__　【题型】__QTYPE__　【难度】__DIFF__
【考点】__POINTS__"""

# ④ 求解（三种分支共用）
_SOLVE_SCHEMA = """{{
  "approach": "解题思路概述（一两句话）",
  "steps": [{{"title": "步骤标题", "detail": "这一步做什么、依据是什么"}}],
  "final_answer": "最终答案（含单位）",
  "expressions": [{{"expr": "可独立求值的Python算术表达式", "subs": {{"变量": 值}}, "expect": 期望数值}}],
  "equation": "若需解方程，给出形如 x**2-5*x+6=0 的表达式，否则留空",
  "confidence": "高/中/低",
  "self_check": [{{"item": "检查项", "ok": true, "note": "本题具体核对结果"}}],
  "visual": "可选字段。先判断：给这道题配一张坐标图像是否明显更利于理解？函数图像、运动学v-t图等答案是肯定的；纯文字概念题是否定的。肯定才输出本字段（形如下例），否定则整个字段省略：{{\"title\":\"图像标题\",\"domain\":[xmin,xmax],\"curves\":[{{\"expr\":\"x^2-5x+6（自变量一律用x）\",\"label\":\"图例\"}}],\"points\":[{{\"x\":2,\"y\":0,\"label\":\"关键点\"}}],\"xLabel\":\"x\",\"yLabel\":\"y\",\"caption\":\"看图要点\"}}"
}}"""

_SOLVE_NOTE = (
    "说明：expressions 用于自动验算；expr 必须是不含未知数或已通过 subs 代换的算式，"
    "支持 + - * / ** sqrt(...) sin(...) cos(...) tan(...) 及常量 pi；expect 是期望数值。"
)

_SELF_CHECK_NOTE = (
    "self_check 至少覆盖：物理规律、单位/量纲、方向符号、边界条件、选项对应。"
    "逐项填写 ok 与 note。"
)



_VISUAL_NOTE = (
    "物理模型、几何关系或运动过程题，若坐标图更利于理解就配图；"
    "纯文字概念题不必配图，省略 visual 字段即可。"
)

STYLE_REQUIRE = {
    "direct": "要求：简洁求解，步骤不超过3步。",
    "stepwise": "要求：步骤不少于4步，每一步注明依据（定理/公式/性质），逻辑链条完整。",
    "tool": "要求：先解出答案，再把关键计算整理进 expressions（至少1条），便于自动验算。",
}

SOLVE_SYSTEM = {
    "direct": "你是学科解题专家，擅长抓住问题本质快速求解。" + _json_rule(),
    "stepwise": "你是学科解题专家，擅长把复杂问题拆解为清晰的推理链。" + _json_rule(),
    "tool": "你是学科解题专家，擅长把解题过程中的关键计算整理为可验证的表达式。" + _json_rule(),
}

SOLVE_USER = """请求解下面这道题，按给定JSON结构输出。
__SCHEMA__

__NOTE__
__REQUIRE__

__SELFCHECK__

__VISUALNOTE__

__MATHNOTE__

【题目】__QUESTION__
【学科】__SUBJECT__　【题型】__QTYPE__
【考点与知识卡片】__KBTEXT__
【求解策略】__STRATEGY__
【错题本回顾】__MISTAKES__
【图片】__IMAGE__"""

# ⑤ 解答审查（★LLM判断节点）
REVIEW_SYSTEM = (
    "你是严格的解题质量审查官（相当于阅卷老师）。你的首要职责是拦住科学性、原则性错误："
    "公式或物理规律用错、单位量纲不符、符号或方向反了、忽略边界条件、选择题选错项，"
    "都属于必须打回的硬错误。只有逐条核对全部通过才能给 pass。" + _json_rule()
)

REVIEW_USER = """请审查下面这道题的解答质量，按给定JSON结构输出。
{{
  "verdict": "pass/fix/fail 之一",
  "score": 0到10的整数,
  "checks": [{{"item": "检查项", "ok": true, "note": "本题的具体核对结论"}}],
  "comments": "总体评价（80字以内中文）",
  "fix_instructions": "需要修改时给出具体修改意见；通过则留空"
}}

必须逐条核对（checks 至少覆盖以下几项，如实填写 ok）：
1) 公式/物理规律选用是否正确（化学方程式配平、定律适用条件等）
2) 单位与量纲是否一致（含单位换算、数量级是否合理）
3) 符号与方向（正负号、电流/受力/速度方向、得失电子）
4) 边界与特例（定义域、临界状态、是否已停止/已到达）
5) 选择题：所选选项与推导出的量是否一一对应（逐项比对选项文字）
6) 计算复算：关键数值与验算结果是否一致
任何一项 ok=false，verdict 不得为 pass。若 pass，score 必须 ≥ 8。

【题目】__QUESTION__
【求解策略】__STRATEGY__
【确定性质检（机器规则，已发现的硬问题必须处理）】__AUDIT__
【解答】__SOLUTION__
【验算】__VERIFICATION__
【修复轮次】__ROUND__
【模拟审查失败】__SIMULATE__"""

# ⑥ 修复
REPAIR_SYSTEM = (
    "你是解题修复专家。根据审查意见修订原解答：verdict=fix 时保留原思路修正错误；"
    "verdict=fail 时彻底换一种更稳妥的方法重新求解。" + _json_rule()
)

REPAIR_USER = """请根据审查意见修复解答，按给定JSON结构输出（与求解节点相同结构）。
__SCHEMA__

__MATHNOTE__

【题目】__QUESTION__
【原解答】__SOLUTION__
【审查结论】__VERDICT__
【审查意见】__COMMENTS__
【修复轮次】__ROUND__
【修改说明要求】请额外输出 repair_note 字段，说明本次做了什么修改。"""

# ⑦ 举一反三
GENERALIZE_SYSTEM = (
    "你是命题与学法指导专家。围绕原题考点设计3道变式题（基础/进阶/拓展），"
    "每道变式需说明与原题的变化点，给出解题提示与参考答案，"
    "并给该学生提出学习建议。" + _json_rule()
)

GENERALIZE_USER = """请围绕原题考点设计「举一反三」变式训练，按给定JSON结构输出。
{{
  "variants": [
    {{"level": "基础", "problem": "变式题干", "change_note": "与原题相比的变化点",
      "hint": "解题提示（不直接给答案）", "reference_answer": "简要参考答案"}},
    {{"level": "进阶", "...": "..."}},
    {{"level": "拓展", "...": "..."}}
  ],
  "study_tips": ["给该学生的学习建议1", "建议2", "建议3"]
}}

命题要求：三道变式围绕同一核心考点，难度梯度递进；不得与原题数值完全相同；
题干表述完整、可直接作答。

__MATHNOTE__

【题目】__QUESTION__
【考点】__POINTS__
【原题解题要点】__KEY__"""


# 模板填充
def build(template: str, mapping: dict) -> str:
    """用 __TOKEN__ 替换填充模板（避免与JSON花括号冲突）。"""
    out = template
    for key, val in mapping.items():
        out = out.replace(f"__{key}__", str(val))
    return out


def understand_prompt(question: str, has_image=False):
    return UNDERSTAND_SYSTEM, build(UNDERSTAND_USER, {
        "QUESTION": question or "（无文字输入，题目在图片中）",
        "IMAGE": "已附带1张题目图片（请先识图转录）" if has_image else "无"})


def knowledge_prompt(question, subject, kb_hits):
    kb_brief = [{"title": h["title"], "summary": h["summary"],
                 "formulas": h["formulas"]} for h in kb_hits]
    return KNOWLEDGE_SYSTEM, build(KNOWLEDGE_USER, {
        "QUESTION": question, "SUBJECT": subject or "待定",
        "KB": _d(kb_brief) if kb_brief else "（无检索结果，请基于模型知识补充）",
        "MATHNOTE": _MATHNOTE})


def route_prompt(question, subject, qtype, difficulty, points):
    return ROUTE_SYSTEM, build(ROUTE_USER, {
        "QUESTION": question, "SUBJECT": subject or "待定",
        "QTYPE": qtype or "未识别", "DIFF": difficulty or "未评估",
        "POINTS": "、".join(points or ["无"]) or "无"})


def solve_prompt(style, question, subject, qtype, knowledge, strategy_reason,
                 has_image=False, mistakes_text=""):
    """style: direct / stepwise / tool"""
    cards = (knowledge or {}).get("cards", [])
    points = (knowledge or {}).get("points", [])
    kbtext = ""
    for i, c in enumerate(cards, 1):
        kbtext += f"\n卡片{i}《{c.get('title','')}》：{c.get('summary','')}"
        if c.get("formulas"):
            kbtext += "｜公式：" + "；".join(c["formulas"])
    if points:
        kbtext = "考点：" + "、".join(points) + "\n" + kbtext
    user = build(SOLVE_USER, {
        "SCHEMA": _SOLVE_SCHEMA, "NOTE": _SOLVE_NOTE,
        "REQUIRE": STYLE_REQUIRE.get(style, ""),
        "SELFCHECK": _SELF_CHECK_NOTE,
        "VISUALNOTE": _VISUAL_NOTE,
        "QUESTION": question or "（题目见附图）",
        "SUBJECT": subject or "待定",
        "QTYPE": qtype or "未识别", "KBTEXT": kbtext or "（无）",
        "STRATEGY": f"{style}（{strategy_reason or ''}）",
        "IMAGE": "已附带题目原图片（作答时务必结合图中图形/表格信息）" if has_image else "无",
        "MISTAKES": mistakes_text or "（错题本中暂无相似记录）",
        "MATHNOTE": _MATHNOTE})
    return SOLVE_SYSTEM.get(style, SOLVE_SYSTEM["stepwise"]), user


def review_prompt(question, strategy, solution, verification, round_idx, simulate,
                  audit=None):
    audit_text = "（无）"
    if audit:
        bits = [f"· {i['msg']}" for i in (audit.get("issues") or [])]
        audit_text = "\n".join(bits) if bits else "（机器规则未发现问题）"
    return REVIEW_SYSTEM, build(REVIEW_USER, {
        "QUESTION": question, "STRATEGY": strategy or "-",
        "SOLUTION": _d(solution or {}), "VERIFICATION": _d(verification or {}),
        "ROUND": round_idx, "SIMULATE": "true" if simulate else "false",
        "AUDIT": audit_text})


def repair_prompt(question, solution, verdict, comments, round_idx):
    return REPAIR_SYSTEM, build(REPAIR_USER, {
        "SCHEMA": _SOLVE_SCHEMA, "QUESTION": question,
        "SOLUTION": _d(solution or {}), "VERDICT": verdict,
        "COMMENTS": comments or "（无具体意见）", "ROUND": round_idx,
        "MATHNOTE": _MATHNOTE})


def generalize_prompt(question, points, solution):
    key = ""
    if isinstance(solution, dict):
        key = f"思路：{solution.get('approach', '')}｜答案：{solution.get('final_answer', '')}"
    return GENERALIZE_SYSTEM, build(GENERALIZE_USER, {
        "QUESTION": question, "POINTS": "、".join(points or ["无"]), "KEY": key,
        "MATHNOTE": _MATHNOTE})
