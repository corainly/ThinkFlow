# -*- coding: utf-8 -*-
"""极简 Markdown → HTML 渲染器（纯标准库）。
覆盖学习报告用到的语法：标题、列表、粗体、行内代码、引用、链接、表格。"""
import html
import json
import re


# 公式规整：\frac 的 \f 本身是合法 JSON 转义，解析后值里只剩控制符+残字，
# KaTeX 一遇控制字符整段罢工。规则表长的残体在前，防 \tan 抢了 \tanh。
_F, _T, _N, _B = "\f", "\t", "\n", "\b"
LATEX_ESCAPE_FIX = [
    (_F + "rac",     "\\frac"),
    (_T + "frac",    "\\tfrac"),
    (_T + "riangle", "\\triangle"),
    (_T + "imes",    "\\times"),
    (_T + "heta",    "\\theta"),
    (_T + "ext",     "\\text"),
    (_T + "anh",     "\\tanh"),
    (_T + "an",      "\\tan"),
    (_N + "otin",    "\\notin"),
    (_N + "abla",    "\\nabla"),
    (_N + "eq",      "\\neq"),
    (_B + "ecause",  "\\because"),
    (_B + "egin",    "\\begin"),
    (_B + "oxed",    "\\boxed"),
    (_B + "mod",     "\\bmod"),
    (_B + "eta",     "\\beta"),
]

# 其他不该出现的控制字符直接清掉
_CTRL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")

# 二次转义的 \\frac 折回单个 \（KaTeX 把 \\ 当换行，命令名会变裸文本）
_BS_CMD = re.compile(r"(\\+)(?=[A-Za-z])")

# 模型有时把行内公式定界符写成 \\( ... \\)（JSON 双重转义后残留两个反斜杠）。
# KaTeX 只认 \( ... \)，不折回就整段显示裸 TeX。
_DOUBLE_DELIM = re.compile(r"\\\\([()\[\]])")
_DOUBLE_SPACE = re.compile(r"\\\\([;,!])")


def repair_latex_controls(s: str) -> str:
    """把『控制符+命令残体』还原成 LaTeX 命令（值层修复，JSON 解析后调用）。"""
    if not s:
        return s
    for bad, good in LATEX_ESCAPE_FIX:
        if bad in s:
            s = s.replace(bad, good)
    return s


# 裸上下标：题目常从课本/PDF 复制而来，写的是 _{91}^{233}Pa 这种没有
# \(...\) 定界符的 TeX 片段。KaTeX 不认，Word 导出也只会印出源码。
_BARE_MATH = re.compile(r"(?:[_^](?:\{[^{}]{1,12}\}|[0-9A-Za-z+\-])){1,2}[A-Za-z]{0,3}")
_BARE_HEAD = re.compile(r"((?:[_^](?:\{[^{}]{1,12}\}|[0-9A-Za-z+\-])){1,2})")
_MATH_SPAN = re.compile(r"(\\\(.*?\\\)|\\\[.*?\\\])", re.S)


def _wrap_one_bare(m):
    text = m.group(0)
    if not re.search(r"\d", text):       # 没数字的多半是算式里的小下标，放过
        return text
    head = _BARE_HEAD.match(text).group(1)
    tail = text[len(head):]
    # {}_{91}^{233}\mathrm{Pa}：空基座让 KaTeX 按前置上下标排版
    return "\\(" + "{}" + head + ("\\mathrm{" + tail + "}" if tail else "") + "\\)"


def wrap_bare_math(text: str) -> str:
    r"""给裸上下标补 \(...\) 定界符；已有公式段的原样保留，不套娃。"""
    s = str(text or "")
    if "_" not in s and "^" not in s:
        return s
    parts = _MATH_SPAN.split(s)
    for i in range(0, len(parts), 2):     # 奇数位是已经定界的公式段
        parts[i] = _BARE_MATH.sub(_wrap_one_bare, parts[i])
    return "".join(parts)


def normalize_latex(s: str) -> str:
    r"""渲染前统一规整公式：控制符污染、二次转义、孤立 \(
    三类脏数据都在这一步兜住。

    代码/图像围栏（```…```）里的内容必须原样保留：那里是 JSON 或代码，
    把 \\( 压成 \( 会让 ```plot 的规格变成非法 JSON，整张图就没了。"""
    if not s:
        return s
    out = []
    in_fence = False
    dollars = 0
    for ln in s.split("\n"):
        if ln.lstrip().startswith("```"):        # 围栏行本身不动
            in_fence = not in_fence
            out.append(ln)
            continue
        if in_fence:                             # 围栏内：JSON/代码，一个字符都别改
            out.append(ln)
            continue
        ln = _DOUBLE_DELIM.sub(r"\\\1", ln)
        ln = _DOUBLE_SPACE.sub(r"\\\1", ln)
        ln = repair_latex_controls(ln)
        ln = _BS_CMD.sub(lambda m: "\\" * ((len(m.group(1)) + 1) // 2), ln)
        ln = _CTRL_CHARS.sub("", ln)
        # 行内公式按**行**配对闭合：整段配对会把 \) 补在全文末尾，
        # 结果该行之后的所有正文都被吞进公式，KaTeX 报错，页面退化成一堆裸 TeX
        for op, cl in (("\\(", "\\)"), ("\\[", "\\]")):
            if ln.count(op) > ln.count(cl):
                ln += cl
        dollars += ln.count("$$")
        out.append(ln)
    s = "\n".join(out)
    if dollars % 2 and not in_fence:    # 块级公式落单时补收尾（别补进未闭合的围栏里）
        s += "$$"
    return s


def _inline(s: str) -> str:
    """行内元素：转义 → 行内代码 → 粗体 → 斜体 → 链接。"""
    s = html.escape(s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    # 单星号斜体：两侧不能紧贴字母数字/星号，避免把 2*3*4 这类乘式误判
    s = re.sub(r"(?<![\w*])\*([^*\n]{1,160}?)\*(?![\w*])", r"<em>\1</em>", s)
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2" target="_blank">\1</a>', s)
    return s


def _split_row(line: str) -> list:
    """把 '| a | b | c |' 切分为 ['a', 'b', 'c']。"""
    cells = line.strip().strip("|").split("|")
    return [c.strip() for c in cells]


def _is_table_sep(line: str) -> bool:
    """判断是否为表格分隔行，如 |---|:---:| 或 | --- | --- |。"""
    if "|" not in line or "-" not in line:
        return False
    cells = _split_row(line)
    if not cells:
        return False
    return all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c != "")


def _render_table(rows: list) -> str:
    """rows: 原始表格行列表（第0行表头，第1行分隔符，其后为数据行）。"""
    header = _split_row(rows[0])
    out = ["<table>", "<thead>", "<tr>"]
    out += [f"<th>{_inline(c)}</th>" for c in header]
    out += ["</tr>", "</thead>", "<tbody>"]
    for line in rows[2:]:
        cells = _split_row(line)
        # 补齐/截断到表头列数，保证表格结构合法
        cells = (cells + [""] * len(header))[:len(header)]
        out.append("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in cells) + "</tr>")
    out += ["</tbody>", "</table>"]
    return "".join(out)


def _parse_plot_spec(text: str):
    """解析 ```plot 围栏里的图像规格 JSON；形状不对就丢弃，不阻塞报告。"""
    try:
        spec = json.loads(text)
    except Exception:
        return None
    if not isinstance(spec, dict):
        return None
    has_curve = isinstance(spec.get("curves"), list) and spec["curves"]
    has_points = isinstance(spec.get("points"), list) and spec["points"]
    if not (has_curve or has_points):
        return None
    dom = spec.get("domain")
    if isinstance(dom, list) and len(dom) == 2:
        try:
            a, b = float(dom[0]), float(dom[1])
            spec["domain"] = [a, b] if a < b else None
        except (TypeError, ValueError):
            spec["domain"] = None
    else:
        spec["domain"] = None
    return spec


def _plotbox_html(spec) -> str:
    payload = json.dumps(spec, ensure_ascii=False)
    return ('<div class="plotbox" data-plot="{}"></div>'
            .format(html.escape(payload, quote=True)))


def md_to_html(md: str) -> str:
    md = normalize_latex(md or "")
    lines = md.splitlines()
    out, in_list, list_tag = [], False, "ul"
    i = 0

    def close_list():
        nonlocal in_list
        if in_list:
            out.append(f"</{list_tag}>")
            in_list = False

    while i < len(lines):
        line = lines[i].rstrip()

        # 表格块：当前行以 | 开头，下一行是分隔行
        if line.strip().startswith("|") and i + 1 < len(lines) \
                and _is_table_sep(lines[i + 1]):
            close_list()
            block = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                block.append(lines[i])
                i += 1
            out.append(_render_table(block))
            continue

        if not line.strip():
            close_list()
            i += 1
            continue

        # ```plot 围栏 → 前端交互坐标图；普通代码围栏 → 原样展示
        stripped = line.strip()
        if stripped == "```plot" or (stripped.startswith("```") and stripped != "```"):
            close_list()
            want_plot = stripped == "```plot"
            block = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                block.append(lines[i])
                i += 1
            i += 1  # 收尾围栏
            if want_plot:
                spec = _parse_plot_spec("\n".join(block))
                if spec:
                    out.append(_plotbox_html(spec))
            else:
                out.append("<pre><code>{}".format(html.escape("\n".join(block)))
                           + "</code></pre>")
            continue

        m = re.match(r"^(#{1,4})\s+(.*)$", line)
        if m:
            close_list()
            level = min(len(m.group(1)) + 1, 6)  # 报告标题整体降一级，页面有自己的 h1
            out.append(f"<h{level}>{_inline(m.group(2))}</h{level}>")
            i += 1
            continue
        if re.match(r"^\s*[-*]\s+", line):
            if not in_list or list_tag != "ul":
                close_list()
                out.append("<ul>")
                in_list, list_tag = True, "ul"
            # 正则先算出来再进 f-string：3.12 之前 f-string 的表达式里不能出现反斜杠
            ul_body = re.sub(r"^\s*[-*]\s+", "", line)
            out.append(f"<li>{_inline(ul_body)}</li>")
            i += 1
            continue
        m = re.match(r"^\s*(\d+)[.、]\s+(.*)$", line)
        if m:
            if not in_list or list_tag != "ol":
                close_list()
                out.append("<ol>")
                in_list, list_tag = True, "ol"
            out.append(f"<li>{_inline(m.group(2))}</li>")
            i += 1
            continue
        if re.match(r"^\s*>\s?", line):
            close_list()
            quote_body = re.sub(r"^\s*>\s?", "", line)
            out.append(f"<blockquote>{_inline(quote_body)}</blockquote>")
            i += 1
            continue
        if re.match(r"^\s*---+\s*$", line):
            close_list()
            out.append("<hr/>")
            i += 1
            continue

        close_list()
        out.append(f"<p>{_inline(line)}</p>")
        i += 1

    close_list()
    return "\n".join(out)
