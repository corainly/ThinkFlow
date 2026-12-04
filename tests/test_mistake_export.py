# -*- coding: utf-8 -*-
"""错题本导出：整理逻辑的单元测试。

导出内容要和页面看到的一致，所以重点验证三件事：
  * 范围过滤（全部 / 学科 / 知识点）；
  * 「练习版」确实不打印答案与解析；
  * Markdown 结构能被现有的 PDF/Word 管线吃下去（标题层级、空块跳过）。
"""
import unittest
from unittest import mock

from agent import mistake_export as mx


def _item(i, subject="数学", topic="一元二次方程", **kw):
    d = {
        "id": i,
        "time": "2026-11-25 14:47",
        "subject": subject,
        "topic": topic,
        "question": "解方程：x² - 5x + 6 = 0",
        "answer": "x₁=2, x₂=3",
        "approach": "因式分解",
        "steps_summary": "1. 找公因式；2. 求出两根",
        "key_points": ["因式分解法"],
        "reason": "符号搞错",
    }
    d.update(kw)
    return d


def _groups():
    return [
        {"subject": "数学", "topics": [
            {"topic": "一元二次方程", "items": [_item(1)]},
            {"topic": "二次函数最值", "items": [_item(2, topic="二次函数最值")]},
        ]},
        {"subject": "物理", "topics": [
            {"topic": "牛顿第三定律", "items": [_item(3, subject="物理", topic="牛顿第三定律")]},
        ]},
    ]


class CollectTest(unittest.TestCase):
    def test_scope_filter(self):
        with mock.patch.object(mx.mistakes, "list_grouped", return_value=_groups()):
            self.assertEqual(len(mx.collect()), 2)                     # 全部学科
            only_phy = mx.collect(subject="物理")
            self.assertEqual([g["subject"] for g in only_phy], ["物理"])
            only_topic = mx.collect(topic="二次函数最值")
            self.assertEqual(len(only_topic), 1)
            self.assertEqual(only_topic[0]["topics"][0]["topic"], "二次函数最值")
            self.assertEqual(mx.collect(subject="化学"), [])            # 不存在 → 空

    def test_scope_title_has_stamp(self):
        t = mx.scope_title(_groups(), "物理", "牛顿第三定律")
        self.assertTrue(t.startswith("错题本·物理·牛顿第三定律·"))


class MarkdownTest(unittest.TestCase):
    def test_full_version_contains_answer(self):
        md = mx.build_markdown(_groups(), with_answer=True)
        self.assertIn("# 错题本", md)
        self.assertIn("共 3 题", md)
        self.assertIn("**答案**", md)
        self.assertIn("x₁=2, x₂=3", md)
        self.assertIn("**我的错因**", md)

    def test_practice_version_hides_answer(self):
        md = mx.build_markdown(_groups(), with_answer=False)
        self.assertIn("练习版", md)
        self.assertIn("解方程", md)          # 题目还在
        self.assertNotIn("x₁=2, x₂=3", md)   # 答案不打印
        self.assertNotIn("因式分解", md)      # 解析也不打印
        self.assertNotIn("**答案**", md)

    def test_empty_fields_skipped(self):
        g = [{"subject": "数学", "topics": [
            {"topic": "综合", "items": [_item(1, answer="", approach="", key_points=[])]},
        ]}]
        md = mx.build_markdown(g, with_answer=True)
        self.assertIn("**题目**", md)
        self.assertNotIn("**答案**", md)     # 空块不输出小标题，避免出现空章节
        self.assertNotIn("**考点**", md)

    def test_heading_levels_within_pipeline(self):
        """mdrender / docx 只认 1~4 级标题，导出用的层级必须落在范围内。"""
        import re
        md = mx.build_markdown(_groups(), with_answer=True)
        levels = [len(m.group(1)) for m in re.finditer(r"^(#{1,6})\s+", md, re.M)]
        self.assertTrue(levels)
        self.assertLessEqual(max(levels), 4)

    def test_docx_bytes_is_zip(self):
        raw = mx.build_docx_bytes(_groups(), with_answer=True)
        self.assertEqual(raw[:2], b"PK")     # OOXML 就是一个 zip
        self.assertGreater(len(raw), 2000)


if __name__ == "__main__":
    unittest.main()
