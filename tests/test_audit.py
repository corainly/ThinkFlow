# -*- coding: utf-8 -*-
"""解答质检（agent/tools/audit.py）的回归测试。
在项目根目录跑：python -m unittest tests.test_audit -v
"""
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from agent.tools.audit import (  # noqa: E402
    audit_solution, extract_options, answer_letter)

QUESTION = (
    "转换过程的中间核素 _{91}^{233}Pa 可能会经历两种核反应，"
    "反应式为 _{91}^{233}Pa + X → _{91}^{234}Pa、_{91}^{233}Pa → _{92}^{233}U + Y，"
    "则 X、Y 分别是（ ）\n"
    "A. _{-1}^{0}e、_{0}^{1}n  B. _{0}^{1}n、_{1}^{1}H  "
    "C. _{0}^{1}n、_{-1}^{0}e  D. _{-1}^{0}e、_{1}^{1}H"
)

SOLUTION_OK = {
    "steps": [{"title": "1", "detail": "由质量数守恒：233+1=234，得 X 的质量数为 1。"},
              {"title": "2", "detail": "由电荷数守恒：91+0=91，得 X 电荷数为 0，即中子。"}],
    "final_answer": "C（X 为 \\(_{0}^{1}n\\)，Y 为 \\(_{-1}^{0}e\\)）",
    "self_check": [
        {"item": "公式与规律", "ok": True, "note": "质量数、电荷数守恒"},
        {"item": "选项对应", "ok": True, "note": "C 项与推导一致"},
    ],
}


class OptionsTest(unittest.TestCase):
    def test_extract_four_options(self):
        opts = extract_options(QUESTION)
        self.assertEqual(sorted(opts), ["A", "B", "C", "D"])
        self.assertIn("e", opts["A"])
        self.assertIn("H", opts["D"])

    def test_answer_letter(self):
        self.assertEqual(answer_letter("C（X 为 n，Y 为 e）"), "C")
        self.assertEqual(answer_letter("答案是 B。"), "B")
        self.assertIsNone(answer_letter("40 m"))

    def test_non_choice_question(self):
        self.assertEqual(extract_options("求刹车后 6 秒内的滑行距离。"), {})


class AuditTest(unittest.TestCase):
    def test_clean_solution_passes(self):
        a = audit_solution(QUESTION, SOLUTION_OK, {"checked": 0, "passed": 0})
        self.assertFalse(a["hard"], a["issues"])
        self.assertEqual(a["letter"], "C")

    def test_bad_letter_is_hard(self):
        sol = dict(SOLUTION_OK, final_answer="E（X 为 n，Y 为 e）")
        a = audit_solution("A. 1  B. 2", sol, {})
        self.assertTrue(a["hard"])
        self.assertIn("bad_letter", [i["code"] for i in a["issues"]])

    def test_wrong_option_is_flagged(self):
        # 推导出 X 是中子、Y 是电子，却选了 A（电子、中子）
        sol = dict(SOLUTION_OK, final_answer="A（X 为 \\(_{0}^{1}n\\)，Y 为 \\(_{-1}^{0}e\\)）")
        a = audit_solution(QUESTION, sol, {})
        codes = [i["code"] for i in a["issues"]]
        self.assertIn("option_mismatch", codes)

    def test_verify_mismatch_is_hard(self):
        v = {"checked": 2, "passed": 1,
             "results": [{"expr": "(5+1)/2", "ok": True, "computed": 3.0},
                         {"expr": "20*4", "ok": False, "computed": 80.0}]}
        a = audit_solution(QUESTION, SOLUTION_OK, v)
        self.assertTrue(a["hard"])
        self.assertIn("verify_mismatch", [i["code"] for i in a["issues"]])

    def test_self_check_failure_is_hard(self):
        sol = dict(SOLUTION_OK, self_check=[
            {"item": "单位与量纲", "ok": False, "note": "把 km/h 当成了 m/s"}])
        a = audit_solution(QUESTION, sol, {})
        self.assertTrue(a["hard"])
        self.assertIn("self_check_failed", [i["code"] for i in a["issues"]])

    def test_self_check_string_false_counts_as_fail(self):
        sol = dict(SOLUTION_OK, self_check=[
            {"item": "符号方向", "ok": "false", "note": "方向写反"}])
        a = audit_solution(QUESTION, sol, {})
        self.assertTrue(a["hard"])

    def test_number_mismatch_is_soft(self):
        v = {"checked": 1, "passed": 1,
             "results": [{"expr": "20*4/2", "ok": True, "computed": 40.0,
                          "expect": 40.0}]}
        sol = dict(SOLUTION_OK, final_answer="45 m")
        a = audit_solution(QUESTION, sol, v)
        self.assertFalse(a["hard"])
        self.assertIn("number_mismatch", [i["code"] for i in a["issues"]])

    def test_missing_answer_is_hard(self):
        a = audit_solution(QUESTION, {"steps": []}, {})
        codes = [i["code"] for i in a["issues"]]
        self.assertIn("no_answer", codes)
        self.assertIn("no_steps", codes)
        self.assertTrue(a["hard"])


if __name__ == "__main__":
    unittest.main()
