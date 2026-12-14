# -*- coding: utf-8 -*-
"""「启思 ThinkFlow」单元测试，纯标准库 unittest。

在项目根目录下跑：python -m unittest discover -s tests -v
"""
import json
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from agent.config import load_config                      # noqa: E402
from agent.app import run_agent, build_workflow           # noqa: E402
from agent.tools.math_verify import (SafeEvaluator,      # noqa: E402
                                     verify_expressions, try_solve_equation)
from agent.tools.knowledge_base import search as kb_search  # noqa: E402
from agent.workflow.diagram import render_svg             # noqa: E402
from agent.tools.mdrender import md_to_html               # noqa: E402


class TestSafeEvaluator(unittest.TestCase):
    def setUp(self):
        self.ev = SafeEvaluator()

    def test_basic(self):
        self.assertAlmostEqual(self.ev.eval("2**3+sqrt(16)"), 12.0)
        self.assertAlmostEqual(self.ev.eval("3*(4+5)"), 27.0)
        self.assertAlmostEqual(self.ev.eval("10/4"), 2.5)

    def test_subs(self):
        self.assertAlmostEqual(self.ev.eval("x**2-5*x+6", {"x": 2}), 0.0)

    def test_constants(self):
        self.assertAlmostEqual(self.ev.eval("round(pi*2, 2)"), 6.28)

    def test_reject_import(self):
        with self.assertRaises(ValueError):
            self.ev.eval("__import__('os')")

    def test_reject_unknown_name(self):
        with self.assertRaises(ValueError):
            self.ev.eval("os.getcwd()")

    def test_div_zero(self):
        with self.assertRaises(ZeroDivisionError):
            self.ev.eval("1/0")


class TestVerifyExpressions(unittest.TestCase):
    def test_pass(self):
        r = verify_expressions([{"expr": "2+3", "subs": {}, "expect": 5}])
        self.assertTrue(r["results"][0]["ok"])
        self.assertEqual(r["passed"], 1)

    def test_mismatch(self):
        r = verify_expressions([{"expr": "2*3", "subs": {}, "expect": 7}])
        self.assertFalse(r["results"][0]["ok"])

    def test_sanitize_llm_patterns(self):
        """LLM书写习惯净化：尾部at绑定、LaTeX包装、Unicode运算符。"""
        from agent.tools.math_verify import sanitize_expr
        e, subs = sanitize_expr("(x-2)*(x-3) at x=2")
        self.assertEqual(e, "(x-2)*(x-3)")
        self.assertEqual(subs, {"x": 2.0})
        e, subs = sanitize_expr(r"\((x-2)*(x-3)\)")
        self.assertEqual(e, "(x-2)*(x-3)")
        e, _ = sanitize_expr("3 × 4 − 2")
        self.assertEqual(e, "3 * 4 - 2")
        r = verify_expressions([{"expr": "(x-2)*(x-3) at x=2", "subs": {}, "expect": 0}])
        self.assertTrue(r["results"][0]["ok"])

    def test_empty(self):
        r = verify_expressions([])
        self.assertIn("跳过", r["summary"])


class TestKnowledgeBase(unittest.TestCase):
    def test_hit(self):
        hits = kb_search("解一元二次方程 x^2-5x+6=0", "数学")
        self.assertTrue(any("一元二次" in h["title"] for h in hits))

    def test_subject_weight(self):
        hits = kb_search("刹车后滑行的距离，求加速度", "物理")
        self.assertTrue(hits)
        self.assertIn(hits[0]["subject"], {"物理", "数学"})


class TestWorkflowEngine(unittest.TestCase):
    """Mock模式下的全链路测试（不依赖任何外部API）。"""

    @classmethod
    def setUpClass(cls):
        cls.cfg = load_config()
        cls.cfg["mode"] = "mock"

    def test_full_run(self):
        r = run_agent("解方程：x² - 5x + 6 = 0", self.cfg, save=False)
        self.assertIn(r["strategy"], ("direct", "stepwise", "tool_assisted"))
        self.assertEqual(r["verdict"], "pass")
        self.assertTrue(r["report_md"].startswith("# 「启思」学科问题求解报告"))
        node_ids = [e["id"] for e in r["events"] if e["type"] == "node"
                    and e["status"] == "done"]
        for must in ("preprocess", "understand", "knowledge", "route",
                     "verify", "review", "generalize", "report"):
            self.assertIn(must, node_ids, f"缺少节点: {must}")

    def test_branch_matches_strategy(self):
        """求解分支必须和路由决策一致。"""
        r = run_agent("求证：等腰三角形两底角相等。", self.cfg, save=False)
        branch = next((e["dst"] for e in r["events"] if e["type"] == "edge"
                       and e["src"] == "route"), None)
        self.assertEqual(branch, f"solve_{r['strategy']}")

    def test_review_repair_loop(self):
        """模拟审查不通过 → 必须触发修复回路且最终通过。"""
        r = run_agent("一元二次方程 x²-5x+6=0 的根是什么？", self.cfg,
                      simulate_review_fail=True, save=False)
        self.assertGreaterEqual(r["repair_count"], 1)
        review_done = [e for e in r["events"] if e["type"] == "node"
                       and e["id"] == "review" and e["status"] == "done"]
        self.assertGreaterEqual(len(review_done), 2, "审查节点应被再次执行（循环）")
        self.assertEqual(r["verdict"], "pass")

    def test_loop_guard(self):
        """修复轮次达上限后，审查节点强制放行（防死循环护栏）。"""
        r = run_agent("计算 2+3", self.cfg, simulate_review_fail=True, save=False)
        self.assertLessEqual(r["repair_count"], self.cfg["max_repairs"])

    def test_event_callback(self):
        """event_cb实时收到节点/跳转事件（Web实时轮询依赖此行为）。"""
        events = []
        r = run_agent("解方程：x² - 5x + 6 = 0", self.cfg, save=False,
                      event_cb=lambda ev: events.append(ev))
        types = [e["type"] for e in events]
        self.assertIn("node", types)
        self.assertIn("edge", types)
        self.assertGreaterEqual(len(events), 12)
        self.assertEqual(
            len([e for e in events if e["type"] != "report"]),
            len(r["events"]))  # 非report回调流与最终轨迹一致（report为流式伪事件）

    def test_streaming_report_events(self):
        """节点级流式报告：event_cb应收到逐步增长的report事件；轨迹保持干净。"""
        events, htmls = [], []
        def cb(ev):
            events.append(ev)
            if ev.get("type") == "report":
                htmls.append(ev["html"])
        r = run_agent("解方程：x² - 5x + 6 = 0", self.cfg, save=False, event_cb=cb)
        self.assertGreaterEqual(len(htmls), 5, "应推送多次部分报告")
        self.assertTrue(all("学科问题求解报告" in h for h in htmls))
        # 内容应随节点完成逐步增长
        sizes = [len(h) for h in htmls]
        self.assertLessEqual(sizes[0], sizes[-1])
        # report伪事件不进入轨迹（trace保持干净）
        self.assertFalse(any(e["type"] == "report" for e in r["events"]))
        # 最终完整报告含变式参考答案独立章节
        self.assertIn("变式参考答案", r["report_md"])

    def test_empty_question(self):
        """空题目：预处理短路拒绝（rejected），不产出报告。"""
        r = run_agent("", self.cfg, save=False)
        self.assertTrue(r["rejected"])
        self.assertTrue(r["reject_reason"])
        self.assertEqual(r["report_md"], "")

    def test_humanities_subjects(self):
        """多学科支持：语文题目正确识别且不进入计算验算分支。"""
        r = run_agent("阅读《论语》：'学而时习之，不亦说乎？'解释'习'与'说'的含义。",
                      self.cfg, save=False)
        self.assertEqual(r["subject"], "语文")
        self.assertNotEqual(r["strategy"], "tool_assisted")

    # 一张 1x1 的真实 PNG（足够通过预处理校验）
    TINY_PNG = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGA"
                "hKmMIQAAAABJRU5ErkJggg==")

    def test_image_input(self):
        """图片输入（Mock识图）：全链路可跑通，报告标注识图输入。"""
        fake_img = {"mime": "image/png", "b64": self.TINY_PNG, "name": "test.png"}
        r = run_agent("", self.cfg, image=fake_img, save=False)
        self.assertTrue(r["has_image"])
        self.assertIn("识图", r["report_md"])
        self.assertEqual(r["verdict"], "pass")

    def test_bad_image_rejected(self):
        """非法图片：预处理拦截并短路拒绝，拒绝理由指向图片。"""
        bad_img = {"mime": "image/exe", "b64": "AAAA", "name": "x.exe"}
        r = run_agent("解方程 x=1", self.cfg, image=bad_img, save=False)
        self.assertFalse(r["has_image"])
        self.assertTrue(r["rejected"])
        self.assertIn("图片", r["reject_reason"])

    def test_text_plus_image(self):
        """文字+图片混合输入。"""
        fake_img = {"mime": "image/jpeg", "b64": self.TINY_PNG, "name": "q.jpg"}
        r = run_agent("如图，求阴影部分面积", self.cfg, image=fake_img, save=False)
        self.assertTrue(r["has_image"])
        self.assertEqual(r["verdict"], "pass")


class TestDiagram(unittest.TestCase):
    def test_svg_contains_all_nodes(self):
        svg = render_svg(build_workflow(), theme="light")
        for nid in ("preprocess", "understand", "knowledge", "route",
                    "solve_direct", "solve_stepwise", "solve_tool",
                    "mistake_review", "verify", "review", "repair", "generalize", "report"):
            self.assertIn(f"data-id='{nid}'", svg)
        self.assertIn("data-id='__question__'", svg)   # 题目横幅
        self.assertIn("q-text", svg)
        self.assertEqual(svg.count("wf-status"), 13)   # 节点状态行
        self.assertEqual(svg.count("class='card'"), 13)  # 卡片式节点
        self.assertEqual(svg.count("class='bar'"), 13)   # 类型色条
        self.assertIn("开始", svg)
        self.assertIn("结束", svg)
        self.assertIn("nshadow", svg)                  # 柔和阴影滤镜

    def test_svg_css_theme_uses_vars(self):
        """css主题：颜色经style属性引用CSS变量，支持亮暗即时切换。"""
        svg = render_svg(build_workflow(), theme="css")
        self.assertIn("var(--wf-card)", svg)
        self.assertIn("var(--wf-edge)", svg)
        self.assertIn("var(--wf-bg)", svg)
        self.assertIn("style='fill:", svg)
        # 静态主题仍为字面色（供导出文档）
        svg_light = render_svg(build_workflow(), theme="light")
        self.assertNotIn("var(--wf-", svg_light)
        self.assertIn("#ffffff", svg_light)


class TestConfigSave(unittest.TestCase):
    """Web设置弹窗的配置保存/回读（写入测试文件，不碰真实config.json）。"""

    def test_save_and_load(self):
        from agent import config as cfgmod
        import tempfile, os
        tmp = Path(tempfile.mkdtemp(dir=PROJECT_ROOT / "runs"))
        old_path = cfgmod.CONFIG_PATH
        old_stage = os.environ.get("THINKFLOW_STAGE_DEMO")
        os.environ["THINKFLOW_STAGE_DEMO"] = "0"   # 本用例验证关闭舞台演示时的在线/离线切换
        cfgmod.CONFIG_PATH = tmp / "config.json"
        try:
            saved = cfgmod.save_config({
                "base_url": "https://open.bigmodel.cn/api/paas/v4",
                "api_key": "test-key-123",
                "model": "glm-4-flash"})
            self.assertEqual(saved["mode"], "online")
            self.assertEqual(saved["model"], "glm-4-flash")
            # 清除key → 回到mock模式
            cleared = cfgmod.save_config({"api_key": ""})
            self.assertEqual(cleared["mode"], "mock")
            # 保留其他自定义键
            cfgmod.CONFIG_PATH.write_text(json.dumps(
                {"temperature": 0.5, "api_key": "k2",
                 "base_url": "https://example.com/v1"}, ensure_ascii=False),
                encoding="utf-8")
            loaded = cfgmod.load_config()
            self.assertEqual(loaded["temperature"], 0.5)
            self.assertEqual(loaded["mode"], "online")
        finally:
            cfgmod.CONFIG_PATH = old_path
            if old_stage is None:
                os.environ.pop("THINKFLOW_STAGE_DEMO", None)
            else:
                os.environ["THINKFLOW_STAGE_DEMO"] = old_stage
            for p in tmp.iterdir():
                p.unlink()
            tmp.rmdir()


class TestJsonExtract(unittest.TestCase):
    """模型在JSON字符串里写LaTeX（非法转义）时的解析修复。"""

    def test_latex_escape_repair(self):
        """真实翻车样例：举一反三节点输出含 \\(A\\) 等LaTeX转义。"""
        from agent.llm.client import extract_json
        raw = (r'{"variants": [{"level": "基础", "problem": "两个物块 \(A\)、\(B\) 用轻绳连接，'
               r'关于 \(A\) 对 \(B\) 的拉力 \[ F \]，有效率 \(100\%\)。"}]}')
        d = extract_json(raw)
        p = d["variants"][0]["problem"]
        self.assertIn("拉力", p)
        self.assertIn("\\(", p)            # LaTeX 内容完整保留
        self.assertNotIn("\t", p)          # 不引入制表符

    def test_fence_trailing_comma_latex(self):
        from agent.llm.client import extract_json
        raw = '```json\n{"a": [1,2,], "f": "\\(x^2\\) 当 x\\%"}\n```'
        d = extract_json(raw)
        self.assertEqual(d["a"], [1, 2])
        self.assertIn("x^2", d["f"])

    def test_raw_newline_in_string(self):
        """字符串内部裸换行（模型多行排版常见病）自动修复为可解析JSON。"""
        from agent.llm.client import extract_json
        raw = ('{"variants": [{"level": "基础",\n'
               '  "problem": "一根轻绳上端固定，下端悬挂重为 \\(12 N\\) 的小球，\n'
               '  系统处于静止状态。请说明拉力的性质。"}]}')
        d = extract_json(raw)
        p = d["variants"][0]["problem"]
        self.assertIn("轻绳", p)
        self.assertIn("静止状态", p)       # 多行内容完整保留（换行为合法转义）

    def test_backslash_run_grouping(self):
        """按连续反斜杠整组处理：合法的 \\\\( 序列不破坏，奇数组补齐。"""
        from agent.llm.client import extract_json
        # 模型本已正确转义（2个反斜杠）→ 必须保持原样不被破坏
        raw = r'{"f": "拉力 \\( F = kx \\) 恒成立"}'
        d = extract_json(raw)
        self.assertIn("\\(", d["f"])       # 解析值含 \(（LaTeX 分隔符）
        # 单反斜杠非法转义 → 补齐为合法
        d2 = extract_json(r'{"f": "有效率 \(100\%\)"}')
        self.assertIn("\\(", d2["f"])
        # 三连反斜杠（模型过度转义）→ 补齐成偶数后可解析
        d3 = extract_json('{"f": "重为 \\\\( 12 N \\\\) 的小球"}')
        self.assertIn("12 N", d3["f"])

    def test_inner_quote_repair(self):
        """真实失败样例：值内未转义英文引号（"形变物体要恢复原状"）。"""
        from agent.llm.client import extract_json
        raw = (r'{"points": ["弹力的产生"], "cards": [{"title": "弹力的产生",'
               r' "example_tip": "先说明绳因被拉拽而发生伸长形变，再由"形变物体要恢复原状"'
               r'推出绳对 B 的拉力，方向沿绳指向 A。"}]}')
        d = extract_json(raw)
        tip = d["cards"][0]["example_tip"]
        self.assertIn("形变物体要恢复原状", tip)
        self.assertIn("沿绳指向 A", tip)
        self.assertEqual(len(d["cards"]), 1)   # 字符串没有被提前截断

    def test_valid_escapes_untouched(self):
        """合法转义 \\n \\u 不受修复影响。"""
        from agent.llm.client import extract_json
        d = extract_json(r'{"s": "a\nb", "t": "\u4e2d"}')
        self.assertEqual(d["s"], "a\nb")
        self.assertEqual(d["t"], "中")


class TestMistakeNotebook(unittest.TestCase):
    """错题本存储层：添加/分组/相似检索/删除（临时文件隔离）。"""

    def setUp(self):
        import shutil, tempfile
        from agent import mistakes
        self.mistakes = mistakes
        self.tmp = Path(tempfile.mkdtemp(dir=PROJECT_ROOT / "runs"))
        self.old_store = mistakes.STORE
        self.old_img = mistakes.IMG_DIR
        mistakes.STORE = self.tmp / "mistakes.json"
        mistakes.IMG_DIR = self.tmp / "images"

    def tearDown(self):
        import shutil
        self.mistakes.STORE = self.old_store
        self.mistakes.IMG_DIR = self.old_img
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_add_and_group(self):
        self.mistakes.add_item("数学", "一元二次方程", "解方程 x²-5x+6=0",
                               "x=2,3", key_points=["因式分解法"])
        self.mistakes.add_item("数学", "轻绳模型", "分析绳的张力特点",
                               "张力处处相等", key_points=["弹力"])
        groups = self.mistakes.list_grouped()
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["subject"], "数学")
        self.assertEqual(len(groups[0]["topics"]), 2)

    def test_find_similar(self):
        self.mistakes.add_item("数学", "一元二次方程",
                               "解一元二次方程 x²-5x+6=0", "x=2,3",
                               key_points=["因式分解法"])
        refs = self.mistakes.find_similar("数学", "再解一个一元二次方程",
                                          ["因式分解法"], top_k=2)
        self.assertTrue(refs)
        self.assertIn("一元二次方程", refs[0]["topic"])

    def test_delete(self):
        self.mistakes.add_item("数学", "一元二次方程", "测试删除", "x=2")
        item_id = self.mistakes.list_items()[0]["id"]
        self.assertTrue(self.mistakes.delete_item(item_id))
        self.assertFalse(self.mistakes.delete_item(item_id))


class TestMdRender(unittest.TestCase):
    def test_basic(self):
        html = md_to_html("# 标题\n- 项目**加粗**\n> 引用\n1. 有序")
        self.assertIn("<h2>标题</h2>", html)
        self.assertIn("<strong>加粗</strong>", html)
        self.assertIn("<blockquote>", html)
        self.assertIn("<ol>", html)

    def test_table(self):
        md = ("| # | 节点 | 耗时 |\n"
              "|---|------|------|\n"
              "| 1 | 题目理解 | 12 ms |\n"
              "| 2 | **策略路由** | 8 ms |")
        html = md_to_html(md)
        self.assertIn("<table>", html)
        self.assertIn("<th>节点</th>", html)
        self.assertIn("<td>题目理解</td>", html)
        self.assertIn("<strong>策略路由</strong>", html)

    def test_table_bad_row_padded(self):
        """数据行列数不足时自动补齐，保证表格结构合法。"""
        md = "| a | b | c |\n|---|---|---|\n| 1 | 2 |"
        html = md_to_html(md)
        self.assertEqual(html.count("<td>"), 3)

    def test_escape(self):
        html = md_to_html("<script>alert(1)</script>")
        self.assertNotIn("<script>", html)


if __name__ == "__main__":
    unittest.main()
