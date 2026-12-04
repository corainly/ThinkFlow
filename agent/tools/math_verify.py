# -*- coding: utf-8 -*-
"""自动验算。SafeEvaluator 是基于 ast 的白名单求值器，只放行数字、四则、
幂和常用函数，模型给的任何代码都执行不了；verify_expressions 逐条代入
比对期望值；装了 sympy 还能顺手解方程（没装就跳过，不报错）。"""
import ast
import math
import re

# 白名单：能出现的函数和常量都在这里
_ALLOWED_FUNCS = {
    "sqrt": math.sqrt, "abs": abs, "sin": math.sin, "cos": math.cos,
    "tan": math.tan, "log": math.log, "log10": math.log10, "exp": math.exp,
    "floor": math.floor, "ceil": math.ceil, "round": round,
    "asin": math.asin, "acos": math.acos, "atan": math.atan,
}
_ALLOWED_NAMES = {"pi": math.pi, "e": math.e, "π": math.pi}
_ALLOWED_BINOPS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.Mod,
                   ast.FloorDiv)
_ALLOWED_UNARY = (ast.UAdd, ast.USub)


class SafeEvaluator:
    """白名单算术表达式求值器。"""

    def eval(self, expr: str, subs: dict = None) -> float:
        tree = ast.parse(str(expr).replace("^", "**").replace("×", "*")
                         .replace("÷", "/"), mode="eval")
        return self._visit(tree.body, dict(_ALLOWED_NAMES, **(subs or {})))

    def _visit(self, node, names):
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
                return float(node.value)
            raise ValueError(f"不允许的常量: {node.value!r}")
        if isinstance(node, ast.BinOp) and isinstance(node.op, _ALLOWED_BINOPS):
            left = self._visit(node.left, names)
            right = self._visit(node.right, names)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                if right == 0:
                    raise ZeroDivisionError("除数为零")
                return left / right
            if isinstance(node.op, ast.FloorDiv):
                return left // right
            if isinstance(node.op, ast.Mod):
                return left % right
            # 幂的结果设个上限，防 10**10**10 之类卡死
            result = left ** right
            if abs(result) > 1e15:
                raise ValueError("幂运算结果过大")
            return result
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, _ALLOWED_UNARY):
            val = self._visit(node.operand, names)
            return val if isinstance(node.op, ast.UAdd) else -val
        if isinstance(node, ast.Name):
            if node.id in names:
                return float(names[node.id])
            raise ValueError(f"未知变量: {node.id}（请通过 subs 提供代换值）")
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in _ALLOWED_FUNCS \
                    and not node.keywords:
                args = [self._visit(a, names) for a in node.args]
                if node.func.id == "round" and len(args) == 2:
                    args[1] = int(args[1])  # round 的 ndigits 必须是整数
                return float(_ALLOWED_FUNCS[node.func.id](*args))
            raise ValueError(f"不允许的函数调用")
        raise ValueError(f"不允许的语法: {type(node).__name__}")


def _close(a: float, b: float, tol=1e-6) -> bool:
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


# 模型常在表达式尾部写 "at x=2" 这种绑定，单独拆出来
_AT_PAT = re.compile(r"[\s,;，。]*(?:at|当)\s*([a-zA-Z])\s*=\s*(-?\d+(?:\.\d+)?)\s*$",
                     re.IGNORECASE)


def sanitize_expr(expr: str):
    """净化模型输出的表达式，返回 (表达式, 代换)：剥 LaTeX 包装、
    换掉 ×÷− 和上标²、拆出尾部的变量绑定。"""
    e = str(expr).strip()
    e = re.sub(r"^[$\s]+|[$\s]+$", "", e)                    # $ 包装
    e = re.sub(r"^\\\((.*)\\\)$", r"\1", e.strip())          # \( 包装
    e = re.sub(r"^\\\[(.*)\\\]$", r"\1", e.strip())          # \[ 包装
    e = e.replace("×", "*").replace("÷", "/").replace("−", "-")
    e = e.replace("²", "**2").replace("³", "**3").replace("⁴", "**4")
    subs = {}
    m = _AT_PAT.search(e)
    if m:
        subs[m.group(1)] = float(m.group(2))
        e = e[: m.start()].strip()
        e = e.rstrip(",;，。")
    return e, subs


def verify_expressions(expressions: list) -> dict:
    """逐条验算求解节点输出的表达式。返回 {results, checked, passed, summary}。"""
    ev = SafeEvaluator()
    results = []
    for item in (expressions or []):
        expr = str(item.get("expr", "")).strip()
        subs = dict(item.get("subs") or {})
        expect = item.get("expect")
        expr, extra_subs = sanitize_expr(expr)
        subs = {str(k): float(v) for k, v in subs.items()}
        subs.update(extra_subs)
        row = {"expr": expr, "subs": subs, "expect": expect, "ok": False}
        if not expr or expect is None:
            row["detail"] = "缺少表达式或期望值，跳过"
            results.append(row)
            continue
        try:
            computed = ev.eval(expr, subs)
            row["computed"] = round(computed, 6)
            row["ok"] = _close(computed, float(expect))
            row["detail"] = (f"代入计算 = {_fmt(computed)}，"
                             f"与期望值 {_fmt(float(expect))} {'一致' if row['ok'] else '不一致'}")
        except Exception as e:
            row["computed"] = None
            row["detail"] = f"无法求值：{e}"
        results.append(row)

    checked = len(results)
    passed = sum(1 for r in results if r["ok"])
    if checked == 0:
        summary = "本题未提供可自动验算的表达式，跳过验算。"
    elif passed == checked:
        summary = f"全部 {checked} 条表达式验算通过 ✓"
    else:
        summary = f"{passed}/{checked} 条表达式验算通过，存在不一致项 ✗"
    return {"results": results, "checked": checked, "passed": passed,
            "summary": summary, "mock": False}


def _fmt(v: float) -> str:
    v = float(v)
    return str(int(v)) if v.is_integer() else f"{v:.6g}"


def try_solve_equation(equation: str) -> dict:
    """装了 sympy 就顺手解方程；没装返回 skipped，不报错。"""
    if not equation or "=" not in str(equation):
        return {"skipped": True, "detail": "无方程可解"}
    try:
        import sympy  # 可选依赖
    except ImportError:
        return {"skipped": True,
                "detail": "未安装 sympy（pip install sympy 可启用符号求解增强）"}
    try:
        lhs, rhs = str(equation).split("=", 1)
        lhs = lhs.replace("^", "**").replace("×", "*").replace("÷", "/")
        rhs = rhs.replace("^", "**").replace("×", "*").replace("÷", "/")
        symbols = sorted({m for m in
                          set("".join(c for c in equation if c.isalpha() and c not in "eE"))})
        sym = {name: sympy.Symbol(name) for name in symbols}
        eq = sympy.Eq(sympy.sympify(lhs, locals=sym), sympy.sympify(rhs, locals=sym))
        roots = sympy.solve(eq, list(sym.values())) if sym else []
        roots_fmt = [str(sympy.nsimplify(r)) for r in roots]
        return {"skipped": False, "solutions": roots_fmt,
                "detail": f"sympy 解得：{', '.join(roots_fmt) if roots_fmt else '无实数解'}"}
    except Exception as e:
        return {"skipped": True, "detail": f"符号求解失败：{e}"}
