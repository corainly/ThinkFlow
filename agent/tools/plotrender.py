# -*- coding: utf-8 -*-
"""```plot 图像规格 → 嵌入 Word 报告的 PNG 坐标图（纯标准库，零第三方依赖）。

思路：
1. plot_svg() 把图像规格画成独立 SVG——几何与配色 1:1 复刻 web/plot.js
   的静态部分（网格、刻度、坐标轴箭头、曲线、图例、关键点），
   观感与网页版报告一致；
2. render_plot_png() 借本机 Edge/Chrome 的无头模式把 SVG 截图成 PNG
   （与 PDF 导出共用同一浏览器依赖；支持 THINKFLOW_BROWSER 环境变量
   指定自定义浏览器路径）；
3. 找不到浏览器或截图失败返回 None，docx_export 自动退回占位文字，
   导出流程永不中断。
"""
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

try:
    from .mdrender import _parse_plot_spec
except ImportError:  # 直接脚本运行时
    from mdrender import _parse_plot_spec  # noqa: F401

# —— 与 web/plot.js / 亮色主题完全一致的画布与配色 ——
CW, CH = 560, 330                      # 画布逻辑尺寸
CM = {"l": 52, "r": 18, "t": 30, "b": 42}
SCALE = 2                              # 截图放大倍数（560x330 → 1120x660，Word里更清晰）
INK, INK2, INK3 = "#1a1d21", "#7a8087", "#9aa1ab"
LINE, CARD = "#e7e9ee", "#ffffff"
PALETTE = ["#3b6cf6", "#f59e0b", "#16a34a", "#7a8087"]
FONT_STACK = ("'Microsoft YaHei','PingFang SC','Noto Sans SC',"
              "'Noto Sans CJK SC',sans-serif")


def _esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _tag(name, attrs, text=None):
    a = "".join(' %s="%s"' % (k, _esc(v)) for k, v in attrs.items())
    if text is None:
        return "<%s%s/>" % (name, a)
    return "<%s%s>%s</%s>" % (name, a, _esc(text), name)


# ============================================================
# 表达式编译（移植 plot.js 的 compile：白名单校验后安全求值）
# ============================================================

_FNS = ["log10", "sqrt", "sin", "cos", "tan", "abs", "exp", "log", "ln", "pi"]
_TARGETS = ["log10", "sqrt", "sin", "cos", "tan", "abs", "exp", "log", "log",
            "pi"]
_MATH_NS = {
    "log10": math.log10, "sqrt": math.sqrt, "sin": math.sin, "cos": math.cos,
    "tan": math.tan, "abs": abs, "exp": math.exp, "log": math.log,
    "pi": math.pi,
}


def compile_expr(expr):
    """报告里的 y=f(x) 表达式 → 安全的 Python 函数；非法返回 None。"""
    s = re.sub(r"\s+", "", str(expr or ""))
    if not s or len(s) > 90 or not re.fullmatch(r"[0-9a-zA-Z+\-*/^().,]+", s):
        return None
    # 函数名/常量 → 占位记号（\x01A\x01），字母占位符不吃隐式乘法
    for idx, name in enumerate(_FNS):
        s = re.sub(r"\b%s\b" % name, "\x01%s\x01" % chr(65 + idx), s)
    # 隐式乘法：3x 2(x (x )( )x 3sin(x → 插 *
    s = re.sub(r"([0-9x\x01])(?=[0-9x(\x01])", r"\1*", s)
    s = re.sub(r"\)(?=[0-9x(\x01])", ")*", s)
    s = s.replace("^", "**")
    s = re.sub(r"\x01([A-J])\x01",
               lambda m: _TARGETS[ord(m.group(1)) - 65], s)
    # 语法白名单：数字、x、算符括号、白名单函数名，别的进不来
    if not re.fullmatch(r"(?:(?:log10|sqrt|sin|cos|tan|abs|exp|log|pi)"
                        r"|[0-9x+\-*/()., ])+", s):
        return None
    depth = 0
    for ch in s:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:
                return None
    if depth != 0:
        return None
    try:
        code = compile(s, "<plot-expr>", "eval")
    except SyntaxError:
        return None

    def f(x):
        return eval(code, {"__builtins__": {}}, dict(_MATH_NS, x=x))

    try:
        probe = f(1.0)
        if isinstance(probe, bool) or not isinstance(probe, (int, float)):
            return None
    except Exception:
        pass  # x=1 处无定义不算废表达式（如 sqrt(x-2)），采样时自动断笔
    return f


def _sample(f, x0, x1, n):
    pts = []
    for i in range(n + 1):
        x = x0 + (x1 - x0) * i / n
        try:
            y = f(x)
        except Exception:
            y = None
        if y is not None and math.isfinite(y) and abs(y) < 1e7:
            pts.append((x, y))
        else:
            pts.append(None)
    return pts


def _fmt_num(v):
    if abs(v) >= 1000:
        return "%.0f" % v
    s = ("%.2f" % v).rstrip("0").rstrip(".")
    return "0" if s == "-0" else s


def _nice_step(span):
    raw = span / 6.0
    mag = 10 ** math.floor(math.log10(abs(raw) or 1))
    norm = raw / mag
    mult = 10 if norm >= 5 else 5 if norm >= 2 else 2 if norm >= 1 else 1
    return mult * mag


def _ticks(frm, to, step):
    out, eps = [], step / 1e6
    v = math.ceil((frm - eps) / step) * step
    while v <= to + eps:
        out.append(float("%.10f" % v))
        v += step
    return out


# ============================================================
# 规格 → SVG（静态图，供无头浏览器截图）
# ============================================================

def plot_svg(spec):
    """图像规格 dict → 独立 SVG 字符串；规格不可画返回 None。"""
    if not isinstance(spec, dict):
        return None
    dom = spec.get("domain")
    if (isinstance(dom, list) and len(dom) == 2
            and _isfin(dom[0]) and _isfin(dom[1]) and float(dom[0]) < float(dom[1])):
        xmin, xmax = float(dom[0]), float(dom[1])
    else:
        xmin, xmax = -5.0, 5.0

    curves = []
    for ci, c in enumerate(spec.get("curves") or []):
        if not isinstance(c, dict):
            continue
        if c.get("expr"):
            f = compile_expr(c["expr"])
            if f:
                curves.append({"pts": _sample(f, xmin, xmax, 300),
                               "label": str(c.get("label") or ""),
                               "dashed": bool(c.get("dashed")), "ci": ci})
        elif isinstance(c.get("points"), list) and len(c["points"]) >= 2:
            pts = []
            for p in c["points"]:
                try:
                    x, y = float(p[0]), float(p[1])
                except (TypeError, ValueError, IndexError):
                    continue
                if math.isfinite(x) and math.isfinite(y):
                    pts.append((x, y))
            if len(pts) >= 2:
                curves.append({"pts": pts, "label": str(c.get("label") or ""),
                               "dashed": bool(c.get("dashed")), "ci": ci})

    kps = []
    for p in spec.get("points") or []:
        if not isinstance(p, dict):
            continue
        try:
            x, y = float(p.get("x")), float(p.get("y"))
        except (TypeError, ValueError):
            continue
        if math.isfinite(x) and math.isfinite(y):
            kps.append({"x": x, "y": y, "label": str(p.get("label") or "")})

    if not curves and not kps:
        return None

    # y 范围：所有曲线与关键点都得装得下
    ymin, ymax = math.inf, -math.inf

    def see(y):
        nonlocal ymin, ymax
        if math.isfinite(y):
            ymin, ymax = min(ymin, y), max(ymax, y)

    for c in curves:
        for p in c["pts"]:
            if p:
                see(p[1])
    for p in kps:
        see(p["y"])
    if not math.isfinite(ymin):
        ymin, ymax = -1.0, 1.0
    if ymax - ymin < 1e-9:
        ymax, ymin = ymax + 1.0, ymin - 1.0
    pad_y = (ymax - ymin) * 0.1
    ymin, ymax = ymin - pad_y, ymax + pad_y

    def sx(x):
        return CM["l"] + (x - xmin) / (xmax - xmin) * (CW - CM["l"] - CM["r"])

    def sy(y):
        return (CH - CM["b"] - (y - ymin) / (ymax - ymin)
                * (CH - CM["t"] - CM["b"]))

    el = []
    el.append('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
              'viewBox="0 0 %d %d">' % (CW * SCALE, CH * SCALE, CW, CH))
    el.append("<style>text{font-family:%s}"
              "text.pt{fill:%s;font-size:11px}"
              "text.kp{fill:%s;font-size:10.5px}"
              "</style>" % (FONT_STACK, INK2, INK2))
    el.append(_tag("rect", {"width": CW, "height": CH, "fill": CARD}))

    # 网格与刻度
    x_step, y_step = _nice_step(xmax - xmin), _nice_step(ymax - ymin)
    for x in _ticks(xmin, xmax, x_step):
        el.append(_tag("line", {"x1": "%.1f" % sx(x), "y1": CM["t"],
                                "x2": "%.1f" % sx(x), "y2": CH - CM["b"],
                                "stroke": LINE, "stroke-width": 1,
                                "opacity": 0 if abs(x) < 1e-9 else .55}))
        if abs(x) > 1e-9:
            el.append(_tag("text", {"x": "%.1f" % sx(x), "y": CH - CM["b"] + 17,
                                    "text-anchor": "middle", "class": "pt"},
                           _fmt_num(x)))
    for y in _ticks(ymin, ymax, y_step):
        el.append(_tag("line", {"x1": CM["l"], "y1": "%.1f" % sy(y),
                                "x2": CW - CM["r"], "y2": "%.1f" % sy(y),
                                "stroke": LINE, "stroke-width": 1,
                                "opacity": 0 if abs(y) < 1e-9 else .55}))
        if abs(y) > 1e-9:
            el.append(_tag("text", {"x": CM["l"] - 8, "y": "%.1f" % (sy(y) + 4),
                                    "text-anchor": "end", "class": "pt"},
                           _fmt_num(y)))

    # 坐标轴（0 在范围内就画在 0，否则贴边）
    ax_y = sy(0) if ymin <= 0 <= ymax else CH - CM["b"]
    ax_x = sx(0) if xmin <= 0 <= xmax else CM["l"]
    el.append(_tag("line", {"x1": CM["l"] - 4, "y1": "%.1f" % ax_y,
                            "x2": CW - CM["r"] + 6, "y2": "%.1f" % ax_y,
                            "stroke": INK3, "stroke-width": 1.4}))
    el.append(_tag("line", {"x1": "%.1f" % ax_x, "y1": CH - CM["b"] + 4,
                            "x2": "%.1f" % ax_x, "y2": CM["t"] - 6,
                            "stroke": INK3, "stroke-width": 1.4}))
    # 轴箭头
    el.append(_tag("path", {"d": "M%.1f,%.1f l-7,-3.5 l0,7 z"
                            % (CW - CM["r"] + 6, ax_y), "fill": INK3}))
    el.append(_tag("path", {"d": "M%.1f,%.1f l-3.5,7 l7,0 z"
                            % (ax_x, CM["t"] - 6), "fill": INK3}))
    # 轴标签 + 原点
    el.append(_tag("text", {"x": CW - CM["r"] + 4, "y": "%.1f" % (ax_y - 8),
                            "text-anchor": "end", "class": "pt"},
                   str(spec.get("xLabel") or "x")))
    el.append(_tag("text", {"x": "%.1f" % (ax_x + 8), "y": CM["t"] - 8,
                            "class": "pt"},
                   str(spec.get("yLabel") or "y")))
    if ymin <= 0 <= ymax and xmin <= 0 <= xmax:
        el.append(_tag("text", {"x": "%.1f" % (ax_x - 8), "y": "%.1f" % (ax_y + 14),
                                "text-anchor": "end", "class": "pt"}, "O"))

    # 曲线
    for c in curves:
        d, pen = "", False
        for p in c["pts"]:
            if not p:
                pen = False
                continue
            d += ("%s%.1f,%.1f" % ("L" if pen else "M", sx(p[0]), sy(p[1])))
            pen = True
        if d:
            attrs = {"d": d, "fill": "none", "stroke": PALETTE[c["ci"] % 4],
                     "stroke-width": 2, "stroke-linejoin": "round",
                     "stroke-linecap": "round"}
            if c["dashed"]:
                attrs["stroke-dasharray"] = "7 5"
            el.append(_tag("path", attrs))

    # 图例（多于一条有名字的曲线才需要）
    legends = [c for c in curves if c["label"]]
    for i, c in enumerate(legends):
        if len(legends) <= 1:
            break
        y = CM["t"] + 4 + i * 18
        x = CW - CM["r"] - 8
        w = min(170, 10 + len(c["label"]) * 12)
        el.append(_tag("rect", {"x": "%.1f" % (x - w), "y": y - 11,
                                "width": w, "height": 16, "rx": 4,
                                "fill": CARD, "opacity": .82}))
        el.append(_tag("line", {"x1": x - w + 8, "y1": y - 3,
                                "x2": x - w + 26, "y2": y - 3,
                                "stroke": PALETTE[c["ci"] % 4],
                                "stroke-width": 2.2}))
        el.append(_tag("text", {"x": x - w + 32, "y": y + 1, "class": "pt"},
                       c["label"]))

    # 关键点（标签自动避让：相邻标签上下错开，互不压字）
    def _est_w(s):
        return sum(10.5 if ord(ch) > 127 else 5.8 for ch in s)

    placed = []
    for p in kps:
        x, y = sx(p["x"]), sy(p["y"])
        if x < CM["l"] - 6 or x > CW - CM["r"] + 6:
            continue
        el.append(_tag("circle", {"cx": "%.1f" % x, "cy": "%.1f" % y, "r": 4.5,
                                  "fill": PALETTE[0], "stroke": CARD,
                                  "stroke-width": 2}))
        if p["label"]:
            anchor = "end" if x > CW - CM["r"] - 110 else "start"
            w, h = _est_w(p["label"]), 14
            lx = x - 8 - w if anchor == "end" else x + 8
            box = None
            # 依次尝试：上方 / 再上一行 / 下方 / 更上面，取第一个不碰撞的
            for top in (y - 9 - h, y - 27 - h, y + 8, y - 45 - h):
                if top < CM["t"] - 2:
                    continue
                cand = (lx, top, lx + w, top + h)
                if all(cand[2] < r[0] - 2 or cand[0] > r[2] + 2 or
                       cand[3] < r[1] - 2 or cand[1] > r[3] + 2
                       for r in placed):
                    box = cand
                    break
            if box is None:
                box = (lx, y - 9 - h, lx + w, y - 9 - h + h)
            placed.append(box)
            el.append(_tag("text", {
                "x": "%.1f" % (box[0] if anchor == "start" else box[2]),
                "y": "%.1f" % (box[3] - 1),
                "text-anchor": anchor, "class": "pt kp"}, p["label"]))

    el.append("</svg>")
    return "".join(el)


def _isfin(v):
    try:
        return math.isfinite(float(v))
    except (TypeError, ValueError):
        return False


# ============================================================
# SVG → PNG：无头浏览器截图（与 PDF 导出同一浏览器依赖）
# ============================================================

_BROWSER_CANDS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    "/usr/bin/chromium", "/usr/bin/chromium-browser",
    "/usr/bin/google-chrome", "/usr/bin/google-chrome-stable",
    "/snap/bin/chromium",
]


def find_browser():
    """找本机的 Edge/Chrome；可用环境变量 THINKFLOW_BROWSER 指定路径。"""
    override = os.environ.get("THINKFLOW_BROWSER", "")
    if override and os.path.exists(override):
        return override
    for c in _BROWSER_CANDS:
        if os.path.exists(c):
            return c
    return shutil.which("msedge") or shutil.which("chrome") \
        or shutil.which("chromium") or shutil.which("google-chrome")


def _screenshot_png(svg: str, browser=None):
    """SVG 字符串 → PNG 字节流；任何一步失败返回 None。"""
    browser = browser or find_browser()
    if not browser:
        return None
    tmp = tempfile.mkdtemp(prefix="thinkflow-plot-")
    try:
        svg_path = os.path.join(tmp, "chart.svg")
        png_path = os.path.join(tmp, "chart.png")
        with open(svg_path, "w", encoding="utf-8") as f:
            f.write(svg)
        uri = Path(svg_path).resolve().as_uri()
        ok = False
        for flags in (["--headless=new"], ["--headless"],
                      ["--headless=new", "--no-sandbox"],
                      ["--headless", "--no-sandbox"]):
            cmd = [browser] + flags + [
                "--disable-gpu", "--hide-scrollbars",
                "--default-background-color=FFFFFFFF",
                "--user-data-dir=" + os.path.join(tmp, "profile"),
                "--window-size=%d,%d" % (CW * SCALE, CH * SCALE),
                "--screenshot=" + png_path, uri]
            try:
                subprocess.run(cmd, timeout=45, capture_output=True)
            except Exception:
                pass
            if os.path.exists(png_path) and os.path.getsize(png_path) > 500:
                ok = True
                break
            if os.path.exists(png_path):
                os.remove(png_path)  # 失败产物清掉再重试
        if not ok:
            return None
        with open(png_path, "rb") as f:
            data = f.read()
        if data[:8] != b"\x89PNG\r\n\x1a\n":
            return None
        return data
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# 相同规格的图只截一次（一次导出里可能重复出现同一张图）
_CACHE, _CACHE_MAX = {}, 16


def render_plot_png(spec, browser=None):
    """图像规格 → PNG 字节流（失败返回 None，绝不抛异常）。"""
    if not isinstance(spec, dict):
        return None
    try:
        key = json.dumps(spec, sort_keys=True, ensure_ascii=False, default=str)
    except Exception:
        key = None
    if key and key in _CACHE:
        return _CACHE[key]
    png = None
    try:
        svg = plot_svg(spec)
        if svg:
            png = _screenshot_png(svg, browser)
    except Exception:
        png = None
    if png and key:
        if len(_CACHE) >= _CACHE_MAX:
            _CACHE.clear()
        _CACHE[key] = png
    return png


if __name__ == "__main__":  # 自测：python plotrender.py
    _spec = {"title": "y = x^2-5x+6", "domain": [-0.5, 5.5],
             "curves": [{"expr": "x^2-5x+6", "label": "y = x^2-5x+6"}],
             "points": [{"x": 2.5, "y": -0.25, "label": "顶点 (2.5, -0.25)"}],
             "xLabel": "x", "yLabel": "y"}
    out = render_plot_png(_spec)
    print("browser:", find_browser() or "(not found)")
    print("png:", (len(out), "bytes") if out else "FAILED")
