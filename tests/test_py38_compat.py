# -*- coding: utf-8 -*-
"""Python 3.8 兼容性护栏。

项目要求向下兼容到 Python 3.8（学校机房常见 3.8），因此：
  * 不使用 3.9+ 的标准库 API（如 Path.is_relative_to / str.removeprefix）；
  * 不使用 3.9+ 的语法（如内建泛型 list[str]、PEP 604 的 X | Y、3.12 前非法的
    f-string 表达式内反斜杠）。

这些写法在新解释器（3.12+）上往往不报错，只会在旧机上炸，所以在测试里提前拦住。
运行：python -m unittest discover -s tests
"""
import ast
import pathlib
import re
import sys
import unittest

PROJECT_ROOT = pathlib.Path(__file__).resolve().parent.parent
SKIP_PARTS = {".git", "textbooks", "runs", "__pycache__", ".venv", "node_modules"}

# 3.9+ 才出现的方法名（按“属性访问”判定，注释和普通字符串不会误伤）
NEW_ATTRS = {
    "is_relative_to",     # 3.9  Path
    "removeprefix",       # 3.9  str
    "removesuffix",       # 3.9  str
    "with_stem",          # 3.9  Path
    "hardlink_to",        # 3.10 Path
    "is_junction",        # 3.12 Path
}
# 3.9+ 才有的模块
NEW_MODULES = {"zoneinfo", "graphlib", "tomllib"}

# 单行 f-string 里，花括号内部出现反斜杠：3.12 之前是语法错误
FSTRING_BACKSLASH = re.compile(r"""(?:^|[^A-Za-z0-9_])[fF][rR]?["'][^"']*\{[^}]*\\""")


def py_files():
    for p in PROJECT_ROOT.rglob("*.py"):
        if SKIP_PARTS.intersection(p.parts):
            continue
        yield p


class Py38CompatTest(unittest.TestCase):

    def test_interpreter_is_at_least_38(self):
        self.assertGreaterEqual(sys.version_info[:2], (3, 8),
                                "本项目最低要求 Python 3.8")

    def test_syntax_is_py38_compatible(self):
        """用 3.8 的语法特性解析全部源文件。"""
        problems = []
        for p in py_files():
            src = p.read_text(encoding="utf-8")
            try:
                ast.parse(src, filename=str(p), feature_version=(3, 8))
            except SyntaxError as e:
                problems.append("%s:%s %s" % (p.relative_to(PROJECT_ROOT), e.lineno, e.msg))
        self.assertEqual(problems, [], "存在 3.8 无法解析的语法：" + "; ".join(problems))

    def test_no_fstring_backslash_in_expression(self):
        """f-string 的{}里不能有反斜杠（3.12 之前）。"""
        problems = []
        for p in py_files():
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                if line.lstrip().startswith("#"):
                    continue
                if FSTRING_BACKSLASH.search(line):
                    problems.append("%s:%d %s" % (p.relative_to(PROJECT_ROOT), i, line.strip()[:80]))
        self.assertEqual(problems, [],
                         "f-string 表达式内出现反斜杠（3.12 之前语法错误），"
                         "请先把正则/转义算到变量里再插值：\n" + "\n".join(problems))

    def test_no_stdlib_api_added_after_38(self):
        """AST 层面检查 3.9+ 的模块与方法。"""
        problems = []
        for p in py_files():
            tree = ast.parse(p.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) and node.attr in NEW_ATTRS:
                    problems.append("%s:%d .%s" % (
                        p.relative_to(PROJECT_ROOT), node.lineno, node.attr))
                elif isinstance(node, (ast.Import, ast.ImportFrom)):
                    for alias in node.names:
                        root = (getattr(node, "module", None) or alias.name).split(".")[0]
                        if root in NEW_MODULES:
                            problems.append("%s:%d import %s" % (
                                p.relative_to(PROJECT_ROOT), node.lineno, root))
        self.assertEqual(problems, [],
                         "用到 3.9+ 标准库 API：" + "; ".join(problems))


if __name__ == "__main__":
    unittest.main()
