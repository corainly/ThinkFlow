# -*- coding: utf-8 -*-
"""坐标图导出回归测试：```plot 围栏不能被 LaTeX 规整破坏。

对应线上症状：Word 里出现「〔坐标图像见网页版报告〕（本机未找到 Edge/Chrome…）」，
而网页版其实也没有图——根因是 normalize_latex 把围栏里的 JSON 改坏了。
在项目根目录跑：python -m unittest tests.test_plot_export -v
"""
import io
import json
import sys
import unittest
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from agent.tools.mdrender import md_to_html, normalize_latex  # noqa: E402
from agent.tools.docx_export import build_docx                # noqa: E402

SPEC_JSON = (
    r'{"title": "刹车过程的 v-t 图", "domain": [0.0, 6.0], '
    r'"curves": [{"expr": "20-5*x", "label": "速度"}], '
    r'"points": [{"x": 4.0, "y": 0.0, "label": "停止点"}], '
    r'"caption": "面积为 \\(20\\times4/2=40\\,\\mathrm{m}\\)。"}'
)

REPORT_MD = ("# 报告\n\n**思路**：先换算单位。\n\n```plot\n%s\n```\n\n正文结束。\n"
             % SPEC_JSON)


def _docx_parts(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    return z.namelist(), z.read("word/document.xml").decode("utf-8")


class NormalizeLatexFenceTest(unittest.TestCase):
    def test_fenced_json_is_untouched(self):
        md = "```plot\n%s\n```" % SPEC_JSON
        self.assertEqual(normalize_latex(md), md)
        json.loads(SPEC_JSON)                      # 原样就是合法 JSON

    def test_fenced_json_still_parses_after_normalize(self):
        md = "前言 \\( x \\)\n```plot\n%s\n```\n后记" % SPEC_JSON
        out = normalize_latex(md)
        block = out.split("```plot\n", 1)[1].split("\n```", 1)[0]
        spec = json.loads(block)                   # 不能是非法转义
        self.assertIn("\\(", spec["caption"])

    def test_outside_fence_still_normalized(self):
        self.assertEqual(normalize_latex("孤立的 \\( x"), "孤立的 \\( x\\)")
        # 围栏外保留老规则：命令前的重复反斜杠折半（正是这条规则会毁掉围栏里的 JSON）
        self.assertEqual(normalize_latex(r"\\times"), r"\times")
        # 双重转义的定界符必须折回单个反斜杠，否则 KaTeX 认不出、整段显示裸 TeX
        self.assertEqual(normalize_latex(r"行内 \\( y \\)"), r"行内 \( y \)")

    def test_fence_indented_is_still_a_fence(self):
        md = "  ```json\n  {\"a\": \"\\\\(1\\\\)\"}\n  ```"
        self.assertEqual(normalize_latex(md), md)


class PlotExportTest(unittest.TestCase):
    def test_web_report_emits_plotbox(self):
        html = md_to_html(REPORT_MD)
        self.assertIn('class="plotbox"', html)
        self.assertIn("data-plot", html)

    def test_docx_embeds_chart_when_renderer_works(self):
        fake_png = b"\x89PNG\r\n\x1a\n" + b"0" * 800

        def renderer(spec):
            self.assertEqual(spec["title"], "刹车过程的 v-t 图")
            return fake_png

        names, xml = _docx_parts(build_docx(REPORT_MD, plot_png=renderer))
        self.assertIn("word/media/chart1.png", names)
        self.assertIn("<w:drawing>", xml)
        self.assertNotIn("坐标图像见网页版报告", xml)

    def test_caption_latex_becomes_readable_text(self):
        def renderer(spec):
            return b"\x89PNG\r\n\x1a\n" + b"0" * 800

        _, xml = _docx_parts(build_docx(REPORT_MD, plot_png=renderer))
        self.assertNotIn(r"\(", xml)
        self.assertIn("20×4/2=40", xml)

    def test_placeholder_blames_the_right_step(self):
        # 规格本身坏了：不可能是浏览器的问题
        bad = "```plot\n{不是JSON}\n```"
        _, xml = _docx_parts(build_docx(bad, plot_png=lambda spec: b"x" * 900))
        self.assertIn("规格无法解析", xml)
        self.assertNotIn("Edge/Chrome", xml)

        # 渲染器在位但渲染失败：本机确实有浏览器时不该冤枉它
        def broken(spec):
            return None

        _, xml = _docx_parts(build_docx(REPORT_MD, plot_png=broken))
        self.assertIn("渲染失败", xml)
        self.assertNotIn("本机未找到", xml)

        # 导出时压根没接渲染器
        _, xml = _docx_parts(build_docx(REPORT_MD))
        self.assertIn("〔坐标图像见网页版报告〕", xml)
        self.assertNotIn("Edge/Chrome", xml)


if __name__ == "__main__":
    unittest.main()
