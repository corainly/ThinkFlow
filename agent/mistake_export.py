# -*- coding: utf-8 -*-
"""错题本导出：把错题整理成 Markdown，再交给现有的 PDF / Word 管线。

这里只做「排版与整理」，不碰存储：数据全部来自 agent.mistakes。
好处是导出内容与页面看到的一致，且 PDF（无头浏览器打印）与
Word（docx_export 手写 OOXML）两条链都能直接复用，公式仍是原生格式。
"""
import re
import time

from . import mistakes

# 题目里偶尔会混进图片占位、多余空行，导出时收拾干净
_BLANK_RE = re.compile(r"\n{3,}")
_IMG_MD_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")


def _clean(text):
    t = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    t = _IMG_MD_RE.sub("", t)
    t = _BLANK_RE.sub("\n\n", t)
    return t


def collect(subject=None, topic=None):
    """按「学科 / 知识点」范围取错题；两个参数都可省略（None = 全部）。"""
    out = []
    for g in mistakes.list_grouped():
        if subject and g.get("subject") != subject:
            continue
        topics = []
        for t in g.get("topics") or []:
            if topic and t.get("topic") != topic:
                continue
            items = [x for x in (t.get("items") or []) if x]
            if items:
                topics.append({"topic": t.get("topic") or "综合", "items": items})
        if topics:
            out.append({"subject": g.get("subject") or "未分类", "topics": topics})
    return out


def scope_title(groups, subject=None, topic=None):
    """给导出文件取个能看懂的名字（不含扩展名）。"""
    stamp = time.strftime("%Y%m%d-%H%M")
    name = "错题本"
    if subject:
        name += "·" + str(subject)[:20]
    if topic:
        name += "·" + str(topic)[:20]
    return name + "·" + stamp


def _block(title, body):
    body = _clean(body)
    if not body:
        return []
    return ["**%s**" % title, "", body, ""]


def build_markdown(groups, with_answer=True, title="错题本"):
    """把分组后的错题拼成一份 Markdown。

    with_answer=False 时只保留题干与错因，导出的就是「空白练习版」，
    适合打印出来重做一遍。
    """
    total = sum(len(t["items"]) for g in groups for t in g["topics"])
    points = len({t["topic"] for g in groups for t in g["topics"]})
    lines = ["# " + title, ""]
    lines.append("> 共 %d 题 · 覆盖 %d 个知识点 · 导出于 %s"
                 % (total, points, time.strftime("%Y-%m-%d %H:%M")))
    if not with_answer:
        lines.append("> ")
        lines.append("> 本份为练习版：只保留题目与错因，答案与解析未打印。")
    lines.append("")

    for g in groups:
        lines.append("## " + str(g["subject"]))
        lines.append("")
        for t in g["topics"]:
            lines.append("### " + str(t["topic"]))
            lines.append("")
            for idx, it in enumerate(t["items"], 1):
                lines.append("#### 第 %d 题 · %s" % (idx, it.get("time", "")))
                lines.append("")
                lines.extend(_block("题目", it.get("question")))
                if it.get("reason"):
                    lines.extend(_block("我的错因", it.get("reason")))
                if with_answer:
                    lines.extend(_block("解题思路", it.get("approach")))
                    kp = it.get("key_points") or []
                    if kp:
                        lines.append("**考点**")
                        lines.append("")
                        for k in kp:
                            lines.append("- " + str(k))
                        lines.append("")
                    lines.extend(_block("关键步骤", it.get("steps_summary")))
                    lines.extend(_block("答案", it.get("answer")))
                lines.append("---")
                lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def build_docx_bytes(groups, with_answer=True, title="错题本"):
    """Markdown → .docx 字节流（公式为 Word 原生 OMML）。"""
    from .tools.docx_export import build_docx

    md = build_markdown(groups, with_answer=with_answer, title=title)
    plot_png = None
    try:
        from .tools import plotrender
        plot_png = plotrender.render_plot_png
    except Exception:
        plot_png = None
    return build_docx(md, plot_png=plot_png)


def build_pdf_markdown(groups, with_answer=True, title="错题本"):
    """给 PDF 管线用的 Markdown（内容与 Word 版完全一致）。"""
    return build_markdown(groups, with_answer=with_answer, title=title)
