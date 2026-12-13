# -*- coding: utf-8 -*-
"""解答的确定性质检。

LLM 自审会漏、也会自我说服，所以这里再用不依赖模型的规则拦一道：
选择题选项一致性、验算结果、模型自检清单、结构性缺项。
返回的 hard=True 表示存在原则性问题，审查节点不得给出 pass。
"""
import re

_FULL_LETTER = {"Ａ": "A", "Ｂ": "B", "Ｃ": "C", "Ｄ": "D",
                "ａ": "a", "ｂ": "b", "ｃ": "c", "ｄ": "d"}

# 选项标记：行首/空白/标点后的 A. B、 C） 等，避免把正文里的字母当选项
_OPT_MARK = re.compile(r"(?:^|[\s。；;：:、，,])([A-H])\s*[.．、:：)）]\s*")
_ANSWER_LETTER = re.compile(r"(?:答案[:：]?\s*)?[（(]?\s*([A-H])(?![A-Za-z])")
_PICKED_LETTER = re.compile(r"(?:选|答案为|答案是|应选)\s*[（(]?\s*([A-H])(?![A-Za-z])")
_VALUE_PAIR = re.compile(r"([A-Za-z])\s*(?:为|是|=)\s*([^，,；;、）)\s]+)")
_NUM = re.compile(r"[-+]?\d+(?:\.\d+)?")


def _half(text: str) -> str:
    s = str(text or "")
    for a, b in _FULL_LETTER.items():
        s = s.replace(a, b)
    return s


def _strip_tex(text: str) -> str:
    """去命令、去花括号与标点，留下可比对的实义字符。"""
    s = str(text or "")
    s = re.sub(r"\\[A-Za-z]+", "", s)
    s = re.sub(r"[{}$\\^_\s、，,。；;:：()（）]", "", s)
    return s.lower()


def extract_options(question: str) -> dict:
    """从题干里抽出 {A: 文本, B: 文本...}；不像选择题就返回空字典。"""
    q = _half(question)
    marks = [(m.start(), m.end(), m.group(1)) for m in _OPT_MARK.finditer(q)]
    if len(marks) < 2:
        return {}
    out = {}
    for i, (_, end, letter) in enumerate(marks):
        stop = marks[i + 1][0] if i + 1 < len(marks) else len(q)
        text = q[end:stop].strip()
        if text and letter not in out:
            out[letter] = text
    return out if len(out) >= 2 else {}


def answer_letter(final_answer: str):
    """答案里写明的选项字母；没有就返回 None。"""
    a = _half(final_answer)
    m = _ANSWER_LETTER.match(a.strip()) or _PICKED_LETTER.search(a)
    return m.group(1) if m else None


def _numbers(text: str) -> list:
    vals = []
    for raw in _NUM.findall(_half(text)):
        try:
            vals.append(float(raw))
        except ValueError:
            pass
    return vals


def _close(a: float, b: float, tol: float = 1e-3) -> bool:
    if a == b:
        return True
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


def _is_false(value) -> bool:
    """模型常把布尔写成字符串：「false」「否」必须当成不通过。"""
    if isinstance(value, bool):
        return not value
    return str(value).strip().lower() in ("false", "0", "no", "否", "不通过", "未通过")


def audit_solution(question: str, solution: dict, verification: dict) -> dict:
    """返回 {issues, hard, summary}。issues 每条含 level/code/msg。"""
    issues = []

    def add(level, code, msg):
        issues.append({"level": level, "code": code, "msg": msg})

    solution = solution or {}
    verification = verification or {}
    answer = str(solution.get("final_answer") or "").strip()
    steps = list(solution.get("steps") or [])

    # 1) 结构：必须有答案，步骤不能空壳
    if not answer:
        add("hard", "no_answer", "最终答案为空")
    if not steps:
        add("hard", "no_steps", "缺少解题步骤")
    else:
        empty = [i + 1 for i, s in enumerate(steps)
                 if len(str((s or {}).get("detail") or "").strip()) < 6]
        if empty:
            add("soft", "thin_steps",
                "第 %s 步缺少说明，过程不可核查" % ("、".join(map(str, empty))))

    # 2) 验算：表达式和期望值不一致，就是硬错
    checked = int(verification.get("checked") or 0)
    passed = int(verification.get("passed") or 0)
    if checked and passed < checked:
        bad = [r.get("expr", "") for r in (verification.get("results") or [])
               if not r.get("ok")]
        add("hard", "verify_mismatch",
            "自动验算 %d/%d 通过，不一致项：%s"
            % (passed, checked, "；".join(str(x)[:40] for x in bad[:3])))

    # 3) 选择题：字母必须在选项里；选项内容要和答案对得上
    options = extract_options(question)
    letter = answer_letter(answer)
    if options:
        if letter and letter not in options:
            add("hard", "bad_letter",
                "答案给出的选项 %s 不在题目选项（%s）中"
                % (letter, "、".join(sorted(options))))
        if not letter:
            add("soft", "no_letter", "选择题未给出选项字母，阅卷不便")
        elif letter in options:
            want = _strip_tex(options[letter])
            pairs = _VALUE_PAIR.findall(_half(answer))
            values = [v for _, v in pairs]
            items = [x for x in re.split(r"[、,，;；]", options[letter])
                     if _strip_tex(x)]
            if len(items) == len(values) >= 2:
                # 有对应关系时按位置逐项比对：X、Y 的顺序通常与选项内顺序一致
                bad = [i for i in range(len(values))
                       if _strip_tex(values[i]) not in _strip_tex(items[i])]
                if bad:
                    add("soft", "option_mismatch",
                        "答案与选项 %s 的顺序/内容对不上（第 %s 项），请核对是否选错项"
                        % (letter, "、".join(str(i + 1) for i in bad)))
            else:
                missing = []
                for var, val in pairs:
                    token = _strip_tex(val)
                    if token and token not in want:
                        missing.append("%s=%s" % (var, val.strip()))
                if missing:
                    add("soft", "option_mismatch",
                        "答案与选项 %s 的文字对不上（%s），请核对是否选错项"
                        % (letter, "、".join(missing[:3])))

    # 4) 数值一致性：答案里的数应当能在验算结果里找到出处
    computed = [r.get("computed") for r in (verification.get("results") or [])
                if isinstance(r.get("computed"), (int, float))]
    expects = [r.get("expect") for r in (verification.get("results") or [])
               if isinstance(r.get("expect"), (int, float))]
    pool = [float(x) for x in computed + expects if x is not None]
    ans_nums = _numbers(answer)
    if pool and ans_nums:
        if not any(_close(n, p) for n in ans_nums for p in pool):
            add("soft", "number_mismatch",
                "答案里的数值(%s)与验算结果(%s)对不上，请复核计算"
                % (", ".join(_fmt(n) for n in ans_nums[:3]),
                   ", ".join(_fmt(p) for p in pool[:3])))

    # 5) 模型自检清单：自己标了不通过，就不能放行
    checks = solution.get("self_check") or []
    if isinstance(checks, list):
        bad = [str((c or {}).get("item") or "未命名检查项") for c in checks
               if isinstance(c, dict) and _is_false(c.get("ok"))]
        if bad:
            add("hard", "self_check_failed",
                "解答自检未通过：%s" % "、".join(bad))

    hard = any(i["level"] == "hard" for i in issues)
    if hard:
        summary = "质检发现 %d 项原则性问题" % sum(
            1 for i in issues if i["level"] == "hard")
    elif issues:
        summary = "质检通过，有 %d 项提示" % len(issues)
    else:
        summary = "质检通过，未发现问题"
    return {"issues": issues, "hard": hard, "summary": summary,
            "options": sorted(options), "letter": letter}


def _fmt(v: float) -> str:
    v = float(v)
    return str(int(v)) if v.is_integer() else "%.6g" % v
