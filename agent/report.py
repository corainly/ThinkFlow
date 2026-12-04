# -*- coding: utf-8 -*-
"""把各节点的产出拼成给学生看的学习报告：
题目 → 考点知识 → 讲解 → 答案 → 变式题（参考答案单独放最后，先做后看）。
partial=True 时只拼已完成节点的内容，给页面做流式展示。"""
from datetime import datetime
import json

STYLE_NAME = {"direct": "直接求解", "stepwise": "分步推理", "tool_assisted": "工具辅助"}
VERDICT_NAME = {"pass": "通过", "fix": "修复后通过", "fail": "未通过"}


def _level_badge(level):
    return {"基础": "基础", "进阶": "进阶", "拓展": "拓展"}.get(level, level)


def assemble_report(ctx, partial=False) -> str:
    """装配学习报告。partial=True 时只输出已完成节点的内容（流式展示）。"""
    st = ctx.state
    u = st.get("understanding") or {}
    k = st.get("knowledge") or {}
    sol = st.get("solution") or {}
    variants = st.get("variants") or []
    q = st.get("question_clean") or st.get("question", "")
    mode = st.get("mode", "mock")
    errors = st.get("error_notes") or []
    if st.get("input_ok") is False and st.get("input_note"):
        errors = errors + ["输入无效：" + st["input_note"]]

    L = []
    L.append("# 「启思」学科问题求解报告")
    L.append("")
    # 副标题随题目变化：学科·考点·题型·难度·时间，导出的文档里也带着
    sub = " · ".join(x for x in (u.get("subject"), u.get("topic"),
                                  u.get("question_type"), u.get("difficulty")) if x)
    if sub:
        # 注意：不要用含中文的 strftime 格式串——Windows 英文 locale 下会
        # 触发 UnicodeEncodeError('locale' codec can't encode ...)（GitHub CI 上就是这么炸的）
        _n = datetime.now()
        _stamp = "%d年%d月%d日 %02d:%02d" % (_n.year, _n.month, _n.day, _n.hour, _n.minute)
        L.append("> {} ｜ {}".format(sub, _stamp))
        L.append("")
    if mode != "online":
        L.append("*离线演示 · 内置示例数据；配置大模型 API 后即为真实求解*")
        L.append("")
    if st.get("image"):
        L.append("本题来自图片，已识图转录。")
        L.append("")
    if errors:
        L.append(f"> 运行异常：{'；'.join(errors)}")
        L.append("")
    if partial:
        done = sum(1 for e in ctx.events
                   if e["type"] == "node" and e.get("status") == "done")
        L.append(f"*求解中（已完成 {done} 步），以下内容会随分析推进逐步补全。*")
        L.append("")
    if q:
        L.append(f"**题目**：{q}")
        L.append("")

    # 一、考点与知识
    if u.get("subject") or k.get("points") or k.get("cards"):
        L.append("## 一、考点与知识")
        if u.get("subject"):
            L.append(f"- **学科/题型/难度**：{u.get('subject', '—')} · "
                     f"{u.get('question_type', '—')} · {u.get('difficulty', '—')}")
        if u.get("topic"):
            L.append(f"- **核心考点**：{u['topic']}")
        if u.get("knowns"):
            L.append("- **已知条件**：" + "；".join(u["knowns"]))
        L.append("")
        if k.get("points"):
            L.append("**考查知识点**：" + "、".join(k["points"]))
            L.append("")
        for c in (k.get("cards") or []):
            L.append(f"### 知识卡片 · {c.get('title', '')}")
            if c.get("summary"):
                L.append(c["summary"])
            for f in (c.get("formulas") or []):
                L.append(f"- 公式：{f}")
            if c.get("example_tip"):
                L.append(f"- 应用提示：{c['example_tip']}")
            L.append("")
        if k.get("misconceptions"):
            L.append("**易错提醒**：")
            for m in k["misconceptions"]:
                L.append(f"- {m}")
            L.append("")

    # 错题本回顾（本次求解参考过的历史错题）
    focus = st.get("focus") or {}
    mistake_refs = st.get("mistake_refs") or []
    if focus.get("reason"):
        L.append("## 错因回顾")
        L.append(f"> 上次这道题你做错的原因是：**{focus['reason'].strip()}**")
        L.append("")
        L.append("下面的讲解会针对这一点展开：先定位错在哪一步，再给出避免同类错误的自查方法。")
        L.append("")
    if mistake_refs:
        L.append("## 错题本回顾")
        L.append("讲解本题时参考了你错题本中的相近记录：")
        L.append("")
        for r in mistake_refs:
            line = (f"- **[{r.get('time', '')}] {r.get('topic', '')}**："
                    f"{r.get('question', '')[:80]}")
            if r.get("reason"):
                line += f"（当时的错因：{r['reason'][:50]}）"
            L.append(line)
        L.append("")
        L.append("对比本题与这些记录，注意同类考点的共同易错点。")
        L.append("")

    # 二、解题讲解
    if sol.get("steps"):
        L.append("## 二、解题讲解")
        if st.get("route_reason"):
            L.append(f"*解法选择：{st['route_reason']}*")
            L.append("")
        if sol.get("approach"):
            L.append(f"**思路**：{sol['approach']}")
            L.append("")
        # 配图：求解节点判断“加上图像更利于理解”时才生成，嵌在思路后面
        for v in (st.get("visuals") or []):
            L.append("```plot")
            L.append(json.dumps(v, ensure_ascii=False))
            L.append("```")
            L.append("")
        for i, s in enumerate(sol.get("steps") or [], 1):
            L.append(f"**第{i}步 · {s.get('title', '')}**")
            L.append(s.get("detail", ""))
            L.append("")

    # 三、最终答案
    if sol.get("final_answer"):
        L.append("## 三、最终答案")
        L.append(f"**{sol['final_answer']}**")
        L.append("")

    # 四、举一反三 · 变式练习（只给题目）
    if variants:
        L.append("## 四、举一反三 · 变式练习")
        L.append("")
        for i, v in enumerate(variants, 1):
            L.append(f"### 变式{i}｜{_level_badge(v.get('level', ''))}")
            L.append(v.get("problem", ""))
            L.append("")

    # 五、变式参考答案（独立一节，做完再看）
    if variants:
        L.append("## 五、变式参考答案")
        L.append("")
        for i, v in enumerate(variants, 1):
            ref = v.get("reference_answer", "")
            if ref:
                L.append(f"**变式{i}**：{ref}")
                L.append("")
        L.append("*建议先独立完成，再对照参考答案；卡住时回看上面的知识卡片。*")
        L.append("")

    L.append("---")
    L.append("*由「启思」智能体生成*")
    return "\n".join(L)
