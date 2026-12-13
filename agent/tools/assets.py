# -*- coding: utf-8 -*-
"""离线渲染资源自检：KaTeX（公式）与 PDF.js（课本页）。

打包版最容易出的问题不是代码，而是漏带 vendor 目录：页面能打开，公式
却整段显示成裸 TeX。启动时先检查，缺什么就明确报出来，而不是等用户
在报告里看到 `\frac` 才发现。
"""
from ..config import PROJECT_ROOT

_REQUIRED = (
    ("web/vendor/katex/katex.min.js", "KaTeX 脚本"),
    ("web/vendor/katex/katex.min.css", "KaTeX 样式"),
    ("web/vendor/pdfjs/pdf.min.js", "PDF.js 脚本"),
)


def missing_assets():
    """返回 [(相对路径, 说明)]；空列表表示离线渲染资源齐全。"""
    missing = []
    for rel, label in _REQUIRED:
        p = PROJECT_ROOT / rel
        if not p.is_file() or p.stat().st_size < 512:
            missing.append((rel, label))
    fonts = PROJECT_ROOT / "web/vendor/katex/fonts"
    if not fonts.is_dir() or not any(fonts.glob("*.woff2")):
        missing.append(("web/vendor/katex/fonts", "KaTeX 字体"))
    return missing


def describe_missing():
    miss = missing_assets()
    if not miss:
        return ""
    return ("离线渲染资源缺失："
            + "、".join("%s（%s）" % (rel, label) for rel, label in miss)
            + "。公式/课本页可能无法正常显示；请重新完整解压项目或安装包。")
