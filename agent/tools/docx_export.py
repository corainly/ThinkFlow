# -*- coding: utf-8 -*-
"""学习报告 Markdown → .docx —— 纯标准库手写 OOXML，零依赖。

公式转换策略（v2 重写）：
1. 行内解析先把公式定界符（\\(...\\)、\\[...\\]、$...$、$$...$$）从 markdown
   流里剥出来，再解析 **bold** / *em* / `code`。这样「**\\( x_1=2 \\)**」这类
   加粗包公式的结构能正确分层，不会再出现 ** 漏转、公式被 _ 拆散的问题。
2. LaTeX 子集 → Word 原生 OMML 公式对象：分数 m:f、根号 m:rad、
   上下标 m:sSup/m:sSub/m:sSubSup、自动伸缩括号 m:d、顶线 m:bar、
   重音 m:acc、正体函数名（sin/cos/…）、符号宏映射 Unicode。
3. 解析失败自动退回可读纯文本（上下标走 w:vertAlign），导出永不中断。
"""
import re
import zipfile
from io import BytesIO

try:
    from .mdrender import normalize_latex, _parse_plot_spec
except ImportError:  # 直接脚本运行时
    from mdrender import normalize_latex, _parse_plot_spec

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
PIC_NS = "http://schemas.openxmlformats.org/drawingml/2006/picture"


def _x(s: str) -> str:
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


# ============================================================
# LaTeX → OMML（Word 原生公式）
# ============================================================

_SYMBOLS = {
    "pm": "±", "mp": "∓", "times": "×", "cdot": "·", "div": "÷",
    "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥",
    "ne": "≠", "neq": "≠", "approx": "≈", "equiv": "≡", "sim": "∼",
    "ll": "≪", "gg": "≫", "propto": "∝", "asymp": "≈",
    "infty": "∞", "to": "→", "rightarrow": "→", "longrightarrow": "⟶",
    "Rightarrow": "⇒", "leftarrow": "←", "Leftarrow": "⇐",
    "leftrightarrow": "↔", "Leftrightarrow": "⇔", "mapsto": "↦",
    "because": "∵", "therefore": "∴", "dots": "…", "cdots": "⋯",
    "ldots": "…", "vdots": "⋮", "perp": "⊥", "parallel": "∥",
    "angle": "∠", "triangle": "△", "cong": "≅", "simeq": "≃",
    "subseteq": "⊆", "supseteq": "⊇", "subset": "⊂", "supset": "⊃",
    "in": "∈", "notin": "∉", "ni": "∋", "cup": "∪", "cap": "∩",
    "emptyset": "∅", "varnothing": "∅", "forall": "∀", "exists": "∃",
    "neg": "¬", "land": "∧", "lor": "∨", "oplus": "⊕", "otimes": "⊗",
    "circ": "∘", "bullet": "•", "star": "⋆", "ast": "∗", "degree": "°",
    "partial": "∂", "nabla": "∇", "hbar": "ℏ", "ell": "ℓ",
    "Re": "ℜ", "Im": "ℑ", "aleph": "ℵ", "prime": "′",
    "pi": "π", "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ",
    "Delta": "Δ", "epsilon": "ε", "varepsilon": "ε", "zeta": "ζ",
    "eta": "η", "theta": "θ", "vartheta": "ϑ", "iota": "ι", "kappa": "κ",
    "lambda": "λ", "Lambda": "Λ", "mu": "μ", "nu": "ν", "xi": "ξ",
    "Xi": "Ξ", "rho": "ρ", "sigma": "σ", "Sigma": "Σ", "tau": "τ",
    "upsilon": "υ", "phi": "φ", "varphi": "φ", "Phi": "Φ", "chi": "χ",
    "psi": "ψ", "Psi": "Ψ", "omega": "ω", "Omega": "Ω", "Gamma": "Γ",
    "Theta": "Θ", "vert": "|", "Vert": "‖", "langle": "⟨", "rangle": "⟩",
    "lceil": "⌈", "rceil": "⌉", "lfloor": "⌊", "rfloor": "⌋",
}

# 转义字符（\% \& \{ \} …）
_ESCAPED = {"%": "%", "&": "&", "#": "#", "$": "$", "_": "_",
            "{": "{", "}": "}", "|": "‖"}

_FUNCTIONS = {"sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos",
              "arctan", "sinh", "cosh", "tanh", "log", "ln", "lg", "exp",
              "lim", "limsup", "liminf", "max", "min", "sup", "inf",
              "det", "dim", "gcd", "deg", "arg", "mod", "bmod", "Pr"}

_ACCENTS = {"vec": "⃗", "hat": "^", "tilde": "~", "dot": "˙", "ddot": "¨",
            "bar": "‾", "acute": "´", "grave": "`", "check": "ˇ",
            "breve": "˘"}

_BIG_OPS = {"sum": "∑", "prod": "∏", "coprod": "∐", "int": "∫",
            "iint": "∬", "iiint": "∭", "oint": "∮", "bigcup": "⋃",
            "bigcap": "⋂", "bigoplus": "⨁", "bigotimes": "⨂"}

_IGNORE = {"displaystyle", "textstyle", "limits", "nolimits", "quad",
           "qquad", "big", "Big", "bigg", "Bigg", "bigl", "bigr",
           "Bigl", "Bigr", "biggl", "biggr", "label", "nonumber",
           "notag", "\\"}

_SPACES = {",": " ", ";": " ", ":": " ", " ": " ", "enspace": " ",
           "thinspace": " ", "medspace": " ", "thickspace": " "}

_FRACS = {"frac", "dfrac", "tfrac", "cfrac"}

_TEXTLIKE = {"text", "mathrm", "mathit", "mathbf", "mathbb", "mathsf",
             "mathtt", "textrm", "textbf", "textit", "operatorname",
             "mbox", "verb"}

_LATEX_CMD = re.compile(r"\\([a-zA-Z]+|.)")


class _LatexParser:
    """LaTeX 子集 → OMML 片段（<m:oMath> 的内部内容）。"""

    def __init__(self, src: str, bold: bool = False):
        self.src = src or ""
        self.bold = bold
        self.toks = self._lex(self.src)
        self.i = 0

    # ---------- 词法 ----------
    def _lex(self, s):
        toks = []
        i, n = 0, len(s)
        while i < n:
            c = s[i]
            if c == "\\":
                m = _LATEX_CMD.match(s, i)
                if m:
                    toks.append(("cmd", m.group(1)))
                    i = m.end()
                    continue
            if c in "{}^_[]":
                toks.append((c, c))
                i += 1
                continue
            if c == "&":                # aligned 环境的对齐符：丢弃
                i += 1
                continue
            if c.isspace():
                i += 1              # 数学排版不吃源码空格
                continue
            toks.append(("ch", c))
            i += 1
        return toks

    def _peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else (None, None)

    def _next(self):
        t = self.toks[self.i] if self.i < len(self.toks) else (None, None)
        self.i += 1
        return t

    def _expect(self, kind):
        if self.i < len(self.toks) and self.toks[self.i][0] == kind:
            self.i += 1

    # ---------- run ----------
    def _rpr(self, plain=False):
        w = ('<w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math" '
             'w:eastAsia="微软雅黑"/>%s</w:rPr>') % ("<w:b/>" if self.bold else "")
        m = '<m:rPr><m:sty m:val="p"/></m:rPr>' if plain else ""
        return w + m

    def _mrun(self, text, plain=False):
        return ('<m:r>%s<m:t xml:space="preserve">%s</m:t></m:r>'
                % (self._rpr(plain), _x(text)))

    # ---------- 语法 ----------
    def parse(self):
        return self._parse_seq(frozenset())

    # 关系符单独成 run：以 = < > 开头的 m:t 会被部分 OMML 导入器
    # （含 LibreOffice）渲染成 ¿ 占位符，拆开即可规避
    _REL_SPLIT = re.compile(r"(=|<|>)")

    def _parse_seq(self, stop):
        """解析到 stop 中任一 token（不消费）为止。"""
        parts = []
        buf = []

        def flush():
            if buf:
                for seg in _LatexParser._REL_SPLIT.split("".join(buf)):
                    if seg:
                        parts.append(self._mrun(seg))
                del buf[:]

        while self.i < len(self.toks):
            k, v = self._peek()
            if (k, v) in stop:
                break
            self._next()
            if k == "ch":
                buf.append(v)
            elif k == "{":
                flush()
                inner = self._parse_seq({("}", "}")})
                self._expect("}")
                parts.append(inner)
            elif k in ("}", "]"):
                break
            elif k == "[":
                buf.append("[")
            elif k in ("^", "_"):
                flush()
                arg = self._parse_arg()
                base = parts.pop() if parts else ""
                if k == "^":
                    parts.append(
                        "<m:sSup><m:e>%s</m:e><m:sup>%s</m:sup></m:sSup>"
                        % (base, arg))
                else:
                    parts.append(
                        "<m:sSub><m:e>%s</m:e><m:sub>%s</m:sub></m:sSub>"
                        % (base, arg))
            elif k == "cmd":
                flush()
                atom = self._command(v)
                if atom is not None:
                    parts.append(atom)
        flush()
        return "".join(parts)

    def _parse_arg(self):
        """读一个参数：{group} / 单字符 / 命令原子。"""
        k, v = self._peek()
        if k == "{":
            self._next()
            inner = self._parse_seq({("}", "}")})
            self._expect("}")
            return inner
        if k == "cmd":
            self._next()
            return self._command(v) or ""
        if k == "ch":
            self._next()
            return self._mrun(v)
        return ""

    def _read_delim(self):
        """\\left / \\right 后面的定界符 → chr 值。"""
        k, v = self._peek()
        if k == "ch":
            self._next()
            return v
        if k == "cmd":
            self._next()
            if v in ("{", "}", "%", "&", "#", "$", "_"):
                return v
            if v == "|":
                return "‖"
            if v == ".":
                return ""
            return _SYMBOLS.get(v, "")
        return "("

    def _swallow_group(self):
        """吞掉一个 {…} 组（环境名等，不渲染）。"""
        if self._peek()[0] != "{":
            return
        self._next()
        depth = 1
        while self.i < len(self.toks) and depth:
            k2, v2 = self._next()
            if k2 == "{":
                depth += 1
            elif k2 == "}":
                depth -= 1

    def _read_text_arg(self):
        """text 族命令的参数按纯文本读（不做数学解析）。"""
        k, v = self._peek()
        if k != "{":
            if k is None:
                return ""
            self._next()
            if k == "ch":
                return v
            if k == "cmd":
                if v in _SPACES:
                    return " "
                if v in _ESCAPED:
                    return _ESCAPED[v]
                return _SYMBOLS.get(v, "")
            return ""
        self._next()
        depth, chars = 1, []
        while self.i < len(self.toks) and depth:
            k2, v2 = self._next()
            if k2 == "{":
                depth += 1
                chars.append("{")
            elif k2 == "}":
                depth -= 1
                if depth:
                    chars.append("}")
            elif k2 == "ch":
                chars.append(v2)
            elif k2 == "cmd":
                if v2 in _SPACES:
                    chars.append(" ")
                elif v2 in _ESCAPED:
                    chars.append(_ESCAPED[v2])
                else:
                    chars.append(_SYMBOLS.get(v2, v2))
            elif k2 in ("^", "_", "[", "]"):
                chars.append(v2)
        return "".join(chars)

    def _command(self, name):
        """处理一个宏命令，返回原子 XML；None 表示忽略。"""
        if name in _SPACES:
            return self._mrun(" ", plain=True)
        if name in ("begin", "end"):
            self._swallow_group()          # \begin{aligned} 的环境名
            return None
        if name in _IGNORE:
            return None
        if name in _ESCAPED:
            return self._mrun(_ESCAPED[name])
        if name in _SYMBOLS:
            return self._mrun(_SYMBOLS[name])
        if name in _BIG_OPS:
            return self._mrun(_BIG_OPS[name])
        if name in _FUNCTIONS:
            return self._mrun(name, plain=True)
        if name in _FRACS:
            num = self._parse_arg()
            den = self._parse_arg()
            return "<m:f><m:num>%s</m:num><m:den>%s</m:den></m:f>" % (num, den)
        if name == "sqrt":
            deg = ""
            if self._peek()[0] == "[":
                self._next()
                deg = self._parse_seq({("]", "]")})
                self._expect("]")
            rad = self._parse_arg()
            if deg:
                return ("<m:rad><m:radPr/><m:deg>%s</m:deg><m:e>%s</m:e>"
                        "</m:rad>" % (deg, rad))
            return ('<m:rad><m:radPr><m:degHide m:val="1"/></m:radPr>'
                    '<m:deg/><m:e>%s</m:e></m:rad>' % rad)
        if name == "left":
            beg = self._read_delim()
            inner = self._parse_seq({("cmd", "right")})
            end = ")"
            if self._peek() == ("cmd", "right"):
                self._next()
                end = self._read_delim()
            return ('<m:d><m:dPr><m:begChr m:val="%s"/>'
                    '<m:endChr m:val="%s"/></m:dPr><m:e>%s</m:e></m:d>'
                    % (_x(beg), _x(end), inner))
        if name == "overline":
            e = self._parse_arg()
            return ('<m:bar><m:barPr><m:pos m:val="top"/></m:barPr>'
                    '<m:e>%s</m:e></m:bar>' % e)
        if name == "underline":
            e = self._parse_arg()
            return ('<m:bar><m:barPr><m:pos m:val="bot"/></m:barPr>'
                    '<m:e>%s</m:e></m:bar>' % e)
        if name in _ACCENTS:
            e = self._parse_arg()
            return ('<m:acc><m:accPr><m:chr m:val="%s"/></m:accPr>'
                    '<m:e>%s</m:e></m:acc>' % (_x(_ACCENTS[name]), e))
        if name == "boxed":
            return self._parse_arg()          # 内容按数学解析，边框略去
        if name in _TEXTLIKE:
            return self._mrun(self._read_text_arg(), plain=True)
        # 未识别：丢弃命令名，随后的 {...} 会作为普通组解析，内容不丢
        return None

    def _parse_1cmd_arg(self):
        return self._parse_arg()


def latex_to_omml(latex: str, bold: bool = False) -> str:
    """LaTeX → <m:oMath>…</m:oMath>；失败/空返回 ''（由调用方兜底）。"""
    if not latex or not latex.strip():
        return ""
    try:
        inner = _LatexParser(latex, bold=bold).parse()
        if not inner.strip():
            return ""
        return "<m:oMath>%s</m:oMath>" % inner
    except Exception:
        return ""


# ============================================================
# LaTeX → 可读纯文本（兜底路径，保留 v1 行为）
# ============================================================

_BR = r"((?:[^{}]|\{[^{}]*\})*)"

_TEXT_SYMS = [
    (r"\\left", ""), (r"\\right", ""), (r"\\boxed", ""),
    (r"\\displaystyle", ""), (r"\\limits", ""),
    (r"\\frac\{" + _BR + r"\}\{" + _BR + r"\}", r"(\1)/(\2)"),
    (r"\\dfrac\{" + _BR + r"\}\{" + _BR + r"\}", r"(\1)/(\2)"),
    (r"\\tfrac\{" + _BR + r"\}\{" + _BR + r"\}", r"(\1)/(\2)"),
    (r"\\sqrt\{" + _BR + r"\}", r"√(\1)"),
    (r"\\text\{" + _BR + r"\}", r"\1"),
    (r"\\mathrm\{" + _BR + r"\}", r"\1"),
    (r"\\cdot", "·"), (r"\\times", "×"), (r"\\div", "÷"),
    (r"\\pm", "±"), (r"\\mp", "∓"),
    (r"\\le", "≤"), (r"\\leq", "≤"), (r"\\ge", "≥"), (r"\\geq", "≥"),
    (r"\\ne", "≠"), (r"\\neq", "≠"), (r"\\approx", "≈"), (r"\\equiv", "≡"),
    (r"\\infty", "∞"), (r"\\to", "→"), (r"\\rightarrow", "→"),
    (r"\\Rightarrow", "⇒"), (r"\\because", "∵"), (r"\\therefore", "∴"),
    (r"\\degree", "°"), (r"\\circ", "°"), (r"\\perp", "⊥"),
    (r"\\parallel", "∥"), (r"\\angle", "∠"), (r"\\triangle", "△"),
    (r"\\pi", "π"), (r"\\alpha", "α"), (r"\\beta", "β"), (r"\\gamma", "γ"),
    (r"\\theta", "θ"), (r"\\lambda", "λ"), (r"\\mu", "μ"), (r"\\rho", "ρ"),
    (r"\\omega", "ω"), (r"\\Delta", "Δ"), (r"\\Omega", "Ω"),
    (r"\\sin", "sin"), (r"\\cos", "cos"), (r"\\tan", "tan"),
    (r"\\overline\{([^{}]*)\}", r"\1̄"),
    (r"\\vec\{([^{}]*)\}", r"\1→"),
]

_TEXT_GREEK = {"\\varepsilon": "ε", "\\phi": "φ", "\\varphi": "φ",
               "\\sigma": "σ", "\\tau": "τ", "\\epsilon": "ε", "\\eta": "η",
               "\\kappa": "κ", "\\nu": "ν", "\\xi": "ξ", "\\psi": "ψ",
               "\\Psi": "Ψ"}


def latex_to_text(s: str) -> str:
    """兜底：LaTeX 洗成可读文本（保留 ^/_ 供 vertAlign）。"""
    if not s:
        return s
    s = s.replace("\\(", "").replace("\\)", "")
    s = s.replace("\\[", "").replace("\\]", "")
    s = s.replace("$$", "").replace("$", "")
    for pat, rep in _TEXT_SYMS:
        s = re.sub(pat, rep, s)
    for k, v in _TEXT_GREEK.items():
        s = s.replace(k, v)
    s = re.sub(r"\\[a-zA-Z]+", "", s)
    s = re.sub(r"[{}]", "", s)
    s = re.sub(r"\s{2,}", " ", s)
    return s.strip()


# ============================================================
# 行内解析：公式剥离 + markdown 状态机
# ============================================================

_MATH_DELIMS = (
    ("\\(", "\\)"),
    ("\\[", "\\]"),
    ("$$", "$$"),
    ("$", "$"),
)


def _parse_inline(text: str):
    """把一行 markdown 切成 items 列表。

    item:
      ("t",    text,  bold, italic, mono)   普通文本
      ("math", latex, bold, italic, False)  行内公式
    公式定界符优先于 markdown 标记，公式内的 * _ ^ 不会被 markdown 吃掉。
    """
    items = []
    buf = []
    b = i2 = m2 = False
    pos = 0
    n = len(text)

    def flush():
        if buf:
            items.append(("t", "".join(buf), b, i2, m2))
            del buf[:]

    def _word(c):
        return bool(c) and (c.isalnum() or c == "_")

    while pos < n:
        c = text[pos]
        # —— 1. 公式定界符（最优先）——
        hit = False
        for op, cl in _MATH_DELIMS:
            if not text.startswith(op, pos):
                continue
            end = text.find(cl, pos + len(op))
            if end < 0 or "\n" in text[pos + len(op):end]:
                continue
            if op in ("$", "$$") and "$" in text[pos + len(op):end]:
                continue          # 内容里还有 $：视为普通货币符
            if end == pos + len(op):
                continue          # 空公式
            flush()
            items.append(("math", text[pos + len(op):end], b, i2, False))
            pos = end + len(cl)
            hit = True
            break
        if hit:
            continue
        # —— 2. markdown 标记 ——
        if text.startswith("**", pos):
            flush()
            b = not b
            pos += 2
            continue
        if c == "`":
            flush()
            m2 = not m2
            pos += 1
            continue
        if c == "*" and not m2:
            prev = text[pos - 1] if pos else ""
            nxt = text[pos + 1] if pos + 1 < n else ""
            if not i2:
                if not _word(prev) and prev != "*" and nxt and nxt != "*":
                    flush()
                    i2 = True
                    pos += 1
                    continue
            else:
                if not _word(nxt) and nxt != "*":
                    flush()
                    i2 = False
                    pos += 1
                    continue
        buf.append(c)
        pos += 1
    flush()
    return items


_VERT_SPLIT = re.compile(
    r"(\^\{[^{}]+\}|\^[0-9a-zA-Z+\-]|_\{[^{}]+\}|_[0-9a-zA-Z])")


def _text_run_xml(text, bold=False, italic=False, mono=False):
    """普通文本 → w:r 序列（代码样式不做上下标拆分）。"""
    if not text:
        return ""
    if mono:
        rpr = ('<w:rPr><w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" '
               'w:eastAsia="微软雅黑"/>%s<w:shd w:val="clear" w:fill="F2F3F5"/>'
               '</w:rPr>') % ("<w:b/>" if bold else "")
        return ('<w:r>%s<w:t xml:space="preserve">%s</w:t></w:r>'
                % (rpr, _x(text)))
    out = []
    for p in _VERT_SPLIT.split(text):
        if not p:
            continue
        vert = None
        if p.startswith("^") and len(p) > 1:
            vert = "superscript"
            p = p[2:-1] if p.startswith("^{") else p[1:]
        elif p.startswith("_") and len(p) > 1:
            vert = "subscript"
            p = p[2:-1] if p.startswith("_{") else p[1:]
        rpr = ['<w:rFonts w:ascii="微软雅黑" w:hAnsi="微软雅黑" '
               'w:eastAsia="微软雅黑"/>']
        if bold:
            rpr.append("<w:b/>")
        if italic:
            rpr.append("<w:i/>")
        if vert:
            rpr.append('<w:vertAlign w:val="%s"/>' % vert)
        out.append('<w:r><w:rPr>%s</w:rPr><w:t xml:space="preserve">%s</w:t>'
                   '</w:r>' % ("".join(rpr), _x(p)))
    return "".join(out)


def _items_to_xml(items, extra_bold=False):
    """items → 段落级内容（w:r 与 m:oMath 混排）。extra_bold：表格表头。"""
    out = []
    for it in items:
        kind, content, b, i2, m2 = it
        b = b or extra_bold
        if kind == "math":
            om = latex_to_omml(content, bold=b)
            if om:
                out.append(om)
                continue
            out.append(_text_run_xml(latex_to_text(content), bold=b,
                                     italic=i2))
        else:
            out.append(_text_run_xml(content, bold=b, italic=i2, mono=m2))
    return "".join(out)


# ============================================================
# 段落 / 表格组装
# ============================================================

def _para(content, style=None, indent=None, center=False,
          space_before=None, space_after=None):
    ppr = []
    if style:
        ppr.append('<w:pStyle w:val="%s"/>' % style)
    if center:
        ppr.append('<w:jc w:val="center"/>')
    if indent:
        ppr.append('<w:ind w:left="%d" w:hanging="0"/>' % indent)
    if space_before is not None:
        ppr.append('<w:spacing w:before="%d" w:after="%d" w:line="312" '
                   'w:lineRule="auto"/>'
                   % (space_before, space_after if space_after is not None
                      else 80))
    elif space_after is not None:
        ppr.append('<w:spacing w:after="%d"/>' % space_after)
    return '<w:p><w:pPr>%s</w:pPr>%s</w:p>' % ("".join(ppr), content)


def _display_math_para(latex, bold=False):
    """独立公式段：oMathPara 居中；失败返回 ''。"""
    om = latex_to_omml(latex, bold=bold)
    if not om:
        return ""
    return ('<m:oMathPara><m:oMathParaPr><m:jc m:val="center"/>'
            '</m:oMathParaPr>%s</m:oMathPara>' % om)


def _table_xml(rows):
    """rows: 原始 md 表格行（第0行表头）。单元格内公式同样走 OMML。"""
    header = [c.strip() for c in rows[0].strip().strip("|").split("|")]
    borders = "".join('<w:%s w:val="single" w:sz="4" w:color="CBD5E4"/>' % side
                      for side in ("top", "left", "bottom", "right",
                                   "insideH", "insideV"))
    tbl = ['<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/>'
           '<w:tblBorders>' + borders + '</w:tblBorders>'
           '<w:tblCellMar><w:top w:w="50" w:type="dxa"/>'
           '<w:left w:w="130" w:type="dxa"/>'
           '<w:bottom w:w="50" w:type="dxa"/>'
           '<w:right w:w="130" w:type="dxa"/></w:tblCellMar>'
           '</w:tblPr><w:tblGrid>'
           + "".join('<w:gridCol/>' for _ in header) + '</w:tblGrid>']

    def _cell(text, head):
        content = _items_to_xml(_parse_inline(text), extra_bold=head)
        if not content.strip():
            content = '<w:r><w:t xml:space="preserve"> </w:t></w:r>'
        shd = '<w:shd w:val="clear" w:fill="EAF0FE"/>' if head else ''
        return ('<w:tc><w:tcPr><w:tcW w:w="0" w:type="auto"/>%s</w:tcPr>%s'
                '</w:tc>' % (shd, _para(content)))

    tr = ['<w:tr><w:trPr><w:tblHeader/></w:trPr>'
          + "".join(_cell(c, True) for c in header) + '</w:tr>']
    for line in rows[2:]:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        cells = (cells + [""] * len(header))[:len(header)]
        tr.append('<w:tr>' + "".join(_cell(c, False) for c in cells)
                  + '</w:tr>')
    tbl += tr
    tbl.append('</w:tbl>')
    return "".join(tbl) + _para("", space_after=60)


_DISPLAY_LINE = re.compile(r"^\s*\$\$(.+)\$\$\s*$")
_BRACKET_LINE = re.compile(r"^\s*\\\[(.+)\\\]\s*$")


# ============================================================
# 嵐入坐标图（```plot 块 → PNG → w:drawing）
# ============================================================

_EMU_PER_PX = 9525
_IMG_W_PX, _IMG_H_PX = 560, 330   # 与 plotrender 画布逻辑尺寸一致


def _image_para(rid, doc_id, descr=""):
    """内联图片段：居中，尺寸固定为 560x330px 对应的 EMU。"""
    cx, cy = _IMG_W_PX * _EMU_PER_PX, _IMG_H_PX * _EMU_PER_PX
    descr_attr = ' descr="%s"' % _x(descr[:80]) if descr else ""
    return ('<w:p><w:pPr><w:jc w:val="center"/>'
            '<w:spacing w:before="40" w:after="20"/></w:pPr>'
            '<w:r><w:drawing>'
            '<wp:inline distT="0" distB="0" distL="0" distR="0">'
            '<wp:extent cx="%d" cy="%d"/>'
            '<wp:effectExtent l="0" t="0" r="0" b="0"/>'
            '<wp:docPr id="%d" name="坐标图 %d"%s/>'
            '<wp:cNvGraphicFramePr>'
            '<a:graphicFrameLocks noChangeAspect="1"/>'
            '</wp:cNvGraphicFramePr>'
            '<a:graphic><a:graphicData '
            'uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            '<pic:pic><pic:nvPicPr>'
            '<pic:cNvPr id="%d" name="chart%d.png"/>'
            '<pic:cNvPicPr/></pic:nvPicPr>'
            '<pic:blipFill><a:blip r:embed="%s"/>'
            '<a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
            '<pic:spPr><a:xfrm><a:off x="0" y="0"/>'
            '<a:ext cx="%d" cy="%d"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
            '</pic:pic></a:graphicData></a:graphic>'
            '</wp:inline></w:drawing></w:r></w:p>'
            % (cx, cy, doc_id, doc_id, descr_attr,
               doc_id, doc_id, rid, cx, cy))


def _image_table(rid, doc_id, descr=""):
    """图片包一层 1x1 描边表格：模仿网页版 plotbox 的浅色边框卡片。"""
    borders = "".join('<w:%s w:val="single" w:sz="4" w:color="E1E6EF"/>' % s
                      for s in ("top", "left", "bottom", "right",
                                "insideH", "insideV"))
    return ('<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/>'
            '<w:tblBorders>%s</w:tblBorders>'
            '<w:tblCellMar><w:top w:w="60" w:type="dxa"/>'
            '<w:left w:w="60" w:type="dxa"/>'
            '<w:bottom w:w="60" w:type="dxa"/>'
            '<w:right w:w="60" w:type="dxa"/></w:tblCellMar></w:tblPr>'
            '<w:tblGrid><w:gridCol w:w="9400"/></w:tblGrid>'
            '<w:tr><w:tc><w:tcPr><w:tcW w:w="5000" w:type="pct"/>'
            '<w:shd w:val="clear" w:fill="FFFFFF"/></w:tcPr>%s</w:tc></w:tr></w:tbl>'
            % (borders, _image_para(rid, doc_id, descr)))


def _browser_missing() -> bool:
    """本机是否真的没有可截图的 Edge/Chrome。导入失败时按「有」处理，避免误报。"""
    try:
        from .plotrender import find_browser
    except ImportError:
        try:
            from plotrender import find_browser      # 直接脚本运行时
        except ImportError:
            return False
    try:
        return not find_browser()
    except Exception:
        return False


def _plot_block_xml(spec_text, images, plot_png):
    """```plot 围栏 → [标题段, 图片卡片/占位段, 说明段]。"""
    try:
        spec = _parse_plot_spec(spec_text)
    except Exception:
        spec = None
    title = str((spec or {}).get("title") or "")
    caption = str((spec or {}).get("caption") or "")
    png = None
    if spec and plot_png:
        try:
            png = plot_png(spec)
        except Exception:
            png = None
    out = []
    if title:
        out.append(_para(_items_to_xml(_parse_inline(title), extra_bold=True),
                         center=True, space_before=60, space_after=30))
    if png and images is not None:
        rid = "rIdImg%d" % (len(images) + 1)
        images.append({"rid": rid, "media": "chart%d.png" % (len(images) + 1),
                       "bytes": png})
        out.append(_image_table(rid, len(images), title))
        out.append(_para("", space_after=60))
    else:
        # 占位提示要说清是哪一步坏的，别一律甩给浏览器
        note = "〔坐标图像见网页版报告〕"
        if spec is None:
            note = "〔坐标图规格无法解析，已跳过〕"
        elif not plot_png:
            pass                                  # 导出时没接渲染器，本来就只能看网页版
        elif _browser_missing():
            note += "（本机未找到 Edge/Chrome，无法将图嵌入 Word）"
        else:
            note = "〔坐标图渲染失败，见网页版报告〕"
        out.append(_para(_text_run_xml(note, italic=True), center=True,
                         space_after=40))
    if caption:
        # 图注里常带 \( \times \) 之类的行内公式；这里是纯文本段，
        # 换成可读字符，别把 LaTeX 源码直接印进 Word。
        cap = latex_to_text(caption).replace("\\,", "").replace("\\!", "")
        out.append('<w:p><w:pPr><w:jc w:val="center"/>'
                   '<w:spacing w:after="80"/></w:pPr>'
                   '<w:r><w:rPr><w:color w:val="5A616B"/><w:sz w:val="20"/>'
                   '<w:szCs w:val="20"/></w:rPr>'
                   '<w:t xml:space="preserve">%s</w:t></w:r></w:p>'
                   % _x(cap))
    return out


def md_to_docx_body(md: str, images=None, plot_png=None) -> str:
    md = normalize_latex(md or "")
    lines = md.splitlines()
    out = []
    title_rule = True
    i = 0

    while i < len(lines):
        line = lines[i].rstrip()
        stripped = line.strip()

        # 代码/图像围栏
        if stripped.startswith("```"):
            block = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                block.append(lines[i])
                i += 1
            i += 1
            if stripped == "```plot":
                out.extend(_plot_block_xml("\n".join(block), images,
                                           plot_png))
            elif block:
                text = "\n".join(block)
                out.append('<w:p><w:pPr>'
                           '<w:pBdr><w:left w:val="single" w:sz="12" '
                           'w:space="4" w:color="D9DEE8"/></w:pBdr>'
                           '<w:shd w:val="clear" w:fill="F6F7FA"/>'
                           '<w:spacing w:before="40" w:after="80"/>'
                           '<w:ind w:left="141"/></w:pPr>'
                           '<w:r><w:rPr><w:rFonts w:ascii="Consolas" '
                           'w:hAnsi="Consolas" w:eastAsia="微软雅黑"/>'
                           '</w:rPr>'
                           '<w:t xml:space="preserve">%s</w:t></w:r></w:p>'
                           % _x(text))
            continue

        # 块级公式：整行 $$...$$
        m = _DISPLAY_LINE.match(line)
        if m:
            mp = _display_math_para(m.group(1))
            if mp:
                out.append(_para(mp, center=True, space_after=60))
            else:
                out.append(_para(_items_to_xml(_parse_inline(m.group(1))),
                                 center=True, space_after=60))
            i += 1
            continue
        # 跨行公式块
        if stripped == "$$":
            latex_lines = []
            i += 1
            while i < len(lines) and lines[i].strip() != "$$":
                latex_lines.append(lines[i])
                i += 1
            i += 1
            latex = " ".join(latex_lines)
            mp = _display_math_para(latex)
            if mp:
                out.append(_para(mp, center=True, space_after=60))
            else:
                out.append(_para(_items_to_xml(_parse_inline(latex)),
                                 center=True, space_after=60))
            continue
        # 整行 \[...\]
        m = _BRACKET_LINE.match(line)
        if m:
            mp = _display_math_para(m.group(1))
            if mp:
                out.append(_para(mp, center=True, space_after=60))
            i += 1
            continue

        # 表格
        if stripped.startswith("|") and i + 1 < len(lines) \
                and re.match(r"^\s*\|?[\s:|-]+\|?\s*$", lines[i + 1]) \
                and "-" in lines[i + 1]:
            block = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                block.append(lines[i])
                i += 1
            out.append(_table_xml(block))
            continue

        m = re.match(r"^(#{1,4})\s+(.*)$", line)
        if m:
            level = len(m.group(1))
            content = _items_to_xml(_parse_inline(m.group(2)))
            if level == 1:
                out.append(_para(content, style="DocTitle"))
                if title_rule:   # 首个标题下加品牌色分隔线
                    out.append(_TITLE_RULE)
                    title_rule = False
            elif level == 2:
                out.append(_para(content, style="Heading1"))
            else:
                out.append(_para(content, style="Heading2"))
            i += 1
            continue

        if re.match(r"^\s*>\s?", line):
            text = re.sub(r"^\s*>\s?", "", line)
            out.append('<w:p><w:pPr><w:pStyle w:val="Quote"/></w:pPr>%s</w:p>'
                       % _items_to_xml(_parse_inline(text)))
            i += 1
            continue

        if re.match(r"^\s*[-*]\s+", line):
            out.append(_para(_items_to_xml(
                _parse_inline(re.sub(r"^\s*[-*]\s+", "", line))),
                style="Body", indent=420))
            i += 1
            continue

        m = re.match(r"^\s*(\d+)[.、]\s+(.*)$", line)
        if m:
            out.append(_para(_items_to_xml(
                _parse_inline(m.group(1) + ". " + m.group(2))),
                style="Body", indent=420))
            i += 1
            continue

        if re.match(r"^\s*---+\s*$", line):
            out.append('<w:p><w:pPr><w:pBdr><w:bottom w:val="single" '
                       'w:sz="6" w:space="1" w:color="BFBFBF"/></w:pBdr>'
                       '</w:pPr></w:p>')
            i += 1
            continue

        if not stripped:
            i += 1
            continue

        out.append(_para(_items_to_xml(_parse_inline(line))))
        i += 1

    return "".join(out)


# ============================================================
# styles.xml / 页脚 / 包结构
# ============================================================

def _style(sid, name, size, bold=False, color=None, before=120, after=60,
           italic=False, font_ea="微软雅黑", font_ascii="微软雅黑",
           center=False, border_left=None, shading=None, ind=None):
    """段落样式。border_left=(色, 宽eighth-pt, 间距pt) 给段落左侧加色条。"""
    ppr = []
    if border_left:
        c, sz, sp = border_left
        ppr.append('<w:pBdr><w:left w:val="single" w:sz="%d" '
                   'w:space="%d" w:color="%s"/></w:pBdr>' % (sz, sp, c))
    if shading:
        ppr.append('<w:shd w:val="clear" w:fill="%s"/>' % shading)
    ppr.append('<w:spacing w:before="%d" w:after="%d" w:line="312" '
               'w:lineRule="auto"/>' % (before, after))
    if ind is not None:
        ppr.append('<w:ind w:left="%d" w:hanging="0"/>' % ind)
    if center:
        ppr.append('<w:jc w:val="center"/>')
    ppr.append('<w:outlineLvl w:val="0"/>'
               if sid in ("Heading1", "DocTitle") else
               ('<w:outlineLvl w:val="1"/>' if sid == "Heading2" else ""))
    rpr = ['<w:rFonts w:ascii="%s" w:hAnsi="%s" w:eastAsia="%s"/>'
           % (font_ascii, font_ascii, font_ea)]
    if bold:
        rpr.append("<w:b/>")
    if italic:
        rpr.append("<w:i/>")
    rpr.append('<w:sz w:val="%d"/><w:szCs w:val="%d"/>' % (size, size))
    if color:
        rpr.append('<w:color w:val="%s"/>' % color)
    return ('<w:style w:type="paragraph" w:styleId="%s">'
            '<w:name w:val="%s"/><w:qFormat/><w:pPr>%s</w:pPr>'
            '<w:rPr>%s</w:rPr></w:style>'
            % (sid, name, "".join(ppr), "".join(rpr)))


# 标题下的品牌色分隔线
_TITLE_RULE = ('<w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="10" '
              'w:space="2" w:color="2B5CE6"/></w:pBdr>'
              '<w:spacing w:before="0" w:after="140"/></w:pPr></w:p>')

STYLES_XML = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<w:styles xmlns:w="%s">'
              '<w:docDefaults><w:rPrDefault><w:rPr>'
              '<w:rFonts w:ascii="微软雅黑" w:hAnsi="微软雅黑" '
              'w:eastAsia="微软雅黑"/>'
              '<w:sz w:val="22"/><w:szCs w:val="22"/></w:rPr></w:rPrDefault>'
              '</w:docDefaults>'
              + _style("Normal", "Normal", 22, after=80)
              + _style("Body", "Body", 22, after=60)
              + _style("DocTitle", "Title", 44, bold=True, color="1F2328",
                       before=0, after=40, center=True)
              + _style("Heading1", "heading 1", 30, bold=True, color="2B5CE6",
                       before=280, after=120,
                       border_left=("2B5CE6", 20, 4), ind=141)
              + _style("Heading2", "heading 2", 24, bold=True, color="333B47",
                       before=200, after=80)
              + _style("Quote", "Quote", 20, color="6E7178", before=80,
                       after=80, border_left=("C7D2F0", 14, 4),
                       shading="F6F7FA", ind=141)
              + "</w:styles>") % W

_FOOTER_RPR = ('<w:rPr><w:rFonts w:ascii="微软雅黑" w:hAnsi="微软雅黑" '
               'w:eastAsia="微软雅黑"/><w:color w:val="9AA1AC"/>'
               '<w:sz w:val="16"/><w:szCs w:val="16"/></w:rPr>')

FOOTER_XML = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<w:ftr xmlns:w="%s">'
              '<w:p><w:pPr><w:jc w:val="center"/>'
              '<w:spacing w:before="0" w:after="0" w:line="240" '
              'w:lineRule="auto"/></w:pPr>'
              '<w:r>%s<w:t xml:space="preserve">启思 ThinkFlow · 第 '
              '</w:t></w:r>'
              '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
              '<w:r><w:instrText xml:space="preserve"> PAGE '
              '</w:instrText></w:r>'
              '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
              '<w:r>%s<w:t>1</w:t></w:r>'
              '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
              '<w:r>%s<w:t xml:space="preserve"> 页</w:t></w:r>'
              '</w:p></w:ftr>') % (W, _FOOTER_RPR, _FOOTER_RPR, _FOOTER_RPR)

# 页眉：首页留白（titlePg 用空白首页页眉），第 2 页起右对齐灰色小字 + 细底线
HEADER_XML = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<w:hdr xmlns:w="%s">'
              '<w:p><w:pPr>'
              '<w:pBdr><w:bottom w:val="single" w:sz="4" w:space="2" '
              'w:color="D9DEE8"/></w:pBdr>'
              '<w:jc w:val="right"/>'
              '<w:spacing w:before="0" w:after="0" w:line="240" '
              'w:lineRule="auto"/></w:pPr>'
              '<w:r>%s<w:t xml:space="preserve">启思 ThinkFlow · 解题学习报告'
              '</w:t></w:r></w:p></w:hdr>') % (W, _FOOTER_RPR)

# 首页页眉：空白（配合 sectPr 的 titlePg，让封面标题区干净无页眉线）
HEADER_FIRST_XML = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    '<w:hdr xmlns:w="%s"><w:p/></w:hdr>') % W

CONTENT_TYPES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                 '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                 '<Default Extension="xml" ContentType="application/xml"/>'
                 '<Default Extension="png" ContentType="image/png"/>'
                 '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                 '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
                 '<Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>'
                 '<Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>'
                 '<Override PartName="/word/header2.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>'
                 '</Types>')

RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/></Relationships>')

SECT_PR = ('<w:sectPr><w:headerReference w:type="default" r:id="rIdHdr1"/>'
           '<w:headerReference w:type="first" r:id="rIdHdr2"/>'
           '<w:footerReference w:type="default" r:id="rIdFtr1"/>'
           '<w:footerReference w:type="first" r:id="rIdFtr1"/>'
           '<w:titlePg/>'
           '<w:pgSz w:w="11906" w:h="16838"/>'
           '<w:pgMar w:top="1247" w:right="1247" w:bottom="1247" '
           'w:left="1247" w:header="680" w:footer="680" w:gutter="0"/>'
           '</w:sectPr>')

MATH_NS = 'xmlns:m="%s"' % M
DRAWING_NS = ('xmlns:r="%s" xmlns:wp="%s" xmlns:a="%s" '
              'xmlns:pic="%s"' % (R_NS, WP_NS, A_NS, PIC_NS))


def _doc_rels_xml(images):
    """word/_rels/document.xml.rels：页脚 + 每张图一条 image 关系。"""
    # styles.xml 必须有关系条目：严格按关系解析的阅读器
    # （如 LibreOffice）会忽略没有关系的部件，样式表整体失效
    rs = ['<Relationship Id="rIdSty1" '
           'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
           'Target="styles.xml"/>',
          '<Relationship Id="rIdFtr1" '
           'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" '
           'Target="footer1.xml"/>'
          '<Relationship Id="rIdHdr1" '
           'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" '
           'Target="header1.xml"/>'
          '<Relationship Id="rIdHdr2" '
           'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" '
           'Target="header2.xml"/>']
    rs += ['<Relationship Id="%s" '
           'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
           'Target="media/%s"/>' % (im["rid"], im["media"])
           for im in images]
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships '
            'xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '%s</Relationships>' % "".join(rs))


def build_docx(md: str, plot_png=None) -> bytes:
    """报告 Markdown → .docx 字节流（公式为 Word 原生 OMML，
    ```plot 坐标图经 plot_png 渲染成 PNG 后嵌入文档）。"""
    images = []
    body = md_to_docx_body(normalize_latex(md or ""), images=images,
                           plot_png=plot_png)
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="%s" %s %s><w:body>%s%s</w:body></w:document>'
           % (W, MATH_NS, DRAWING_NS, body, SECT_PR))
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("_rels/.rels", RELS)
        z.writestr("word/document.xml", doc)
        z.writestr("word/styles.xml", STYLES_XML)
        z.writestr("word/footer1.xml", FOOTER_XML)
        z.writestr("word/header1.xml", HEADER_XML)
        z.writestr("word/header2.xml", HEADER_FIRST_XML)
        z.writestr("word/_rels/document.xml.rels", _doc_rels_xml(images))
        for im in images:
            z.writestr("word/media/" + im["media"], im["bytes"])
    return buf.getvalue()
