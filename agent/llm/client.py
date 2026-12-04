# -*- coding: utf-8 -*-
"""大模型客户端。OpenAICompatClient 走 OpenAI 兼容协议（GLM / DeepSeek /
通义 / Kimi 都能用），只用标准库 urllib；MockClient 在没配 key 或没网时
生成演示数据，整条工作流照常跑通。"""
import json
import re
import time
import urllib.request
import urllib.error
from pathlib import Path

from . import mock
from ..tools.mdrender import repair_latex_controls


class LLMError(Exception):
    """大模型调用或输出解析失败。"""


# 模型在 JSON 字符串里写 LaTeX 的 \( 会弄坏解析，得补成 \\。
# 必须按"连续反斜杠整组"处理：\\( 本来就合法（\\→\），单斜杠 \( 才需要补。
_BS_RUN = re.compile(r'(\\+)([^"\\/bfnrtu])')


def _fix_invalid_escapes(text: str) -> str:
    """修复非法反斜杠转义。连续 n 个反斜杠跟非法字符：
    偶数组不动，奇数组补 1 个凑成对——\\( 能修好，
    模型本来就转义对的 \\\\ 也不会被弄坏。"""
    def repl(m):
        slashes, ch = m.group(1), m.group(2)
        if len(slashes) % 2 == 0:
            return slashes + ch          # 已配对，合法，保持原样
        return slashes + "\\" + ch       # 奇数：补 1 个反斜杠使其成对
    return _BS_RUN.sub(repl, text)



# \frac、\times 这些命令的 \f、\t 本身是合法 JSON 转义，解析后值里只剩
# 控制符和命令残字，要在值层面定向还原。规则表和渲染层共用（tools/mdrender.py），
# 口径只留一份；替换值必须是单反斜杠，双的会被 KaTeX 当成换行。
def _fix_latex_value(v):
    """递归修复解析后字符串值里的 LaTeX 转义撞车。"""
    if isinstance(v, str):
        return repair_latex_controls(v)
    if isinstance(v, list):
        return [_fix_latex_value(x) for x in v]
    if isinstance(v, dict):
        return {k: _fix_latex_value(x) for k, x in v.items()}
    return v


def _looks_truncated(text: str) -> bool:
    """疑似截断检测：忽略字符串内部后，花括号不平衡或引号未闭合。"""
    depth = 0
    in_str = False
    esc = False
    for ch in text:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
    return depth > 0 or in_str


def _fix_raw_newlines(text: str) -> str:
    """模型爱在字符串值里直接换行排版（非法 JSON）：
    状态机感知引号和转义，把字符串内的换行替换成 \\n，外面的不动。"""
    out = []
    in_str = False
    esc = False
    for ch in text:
        if in_str:
            if esc:
                out.append(ch)
                esc = False
                continue
            if ch == "\\":
                out.append(ch)
                esc = True
                continue
            if ch == '"':
                in_str = False
                out.append(ch)
                continue
            if ch == "\n":
                out.append("\\n")
                continue
            if ch == "\r":
                continue
            if ch == "\t":
                out.append("\\t")
                continue
            out.append(ch)
        else:
            if ch == '"':
                in_str = True
            out.append(ch)
    return "".join(out)


def _repair_strings(text: str) -> str:
    """最后一次修复，一个状态机把裸换行和值内英文引号一起处理：
    引号后面（跳过空白）不是 , } ] : 这些结构字符，就当成值内的字面引号
    转义保留——修的是模型写「"某某"」这种引用导致的字符串提前结束。"""
    out = []
    i, n = 0, len(text)
    in_str = False
    while i < n:
        ch = text[i]
        if not in_str:
            if ch == '"':
                in_str = True
            out.append(ch)
            i += 1
            continue
        # 字符串内部
        if ch == "\\" and i + 1 < n:
            out.append(text[i:i + 2])   # 转义序列原样保留（含 \\" ）
            i += 2
            continue
        if ch == '"':
            j = i + 1
            while j < n and text[j] in " \t\r\n":
                j += 1
            if j >= n or text[j] in ",}]:":
                in_str = False          # 真正的字符串结束
                out.append(ch)
                i += 1
                continue
            out.append('\\"')           # 值内字面引号 → 转义保留
            i += 1
            continue
        if ch == "\n":
            out.append("\\n")
            i += 1
            continue
        if ch == "\r":
            i += 1
            continue
        if ch == "\t":
            out.append("\\t")
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def extract_json(text: str) -> dict:
    """从模型输出里抠 JSON，逐级容错：代码围栏 → 截取首尾大括号 →
    尾逗号 → 裸换行 → 值内引号。全失败时把原始输出转储 runs/debug/。"""
    raw_text = text
    if not text:
        raise LLMError("模型输出为空")
    text = text.strip()

    fence = re.search(r"```(?:json)?\s*(.+?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()

    text = _fix_invalid_escapes(text)

    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else {"_list": data}
    except json.JSONDecodeError:
        pass

    # 截取第一个 { 到最后一个 } 再试
    s, e = text.find("{"), text.rfind("}")
    seg = text[s:e + 1] if 0 <= s < e else text
    # 修复常见小错误：尾逗号
    seg = re.sub(r",\s*([}\]])", r"\1", seg)
    try:
        data = json.loads(seg)
        return data if isinstance(data, dict) else {"_list": data}
    except json.JSONDecodeError:
        pass

    # 修复字符串内部的裸换行/制表符（模型多行排版常见病）
    fixed_nl = _fix_raw_newlines(seg)
    if fixed_nl != seg:
        try:
            data = json.loads(fixed_nl)
            return data if isinstance(data, dict) else {"_list": data}
        except json.JSONDecodeError:
            pass

    # 终极修复：值内未转义英文引号 + 裸换行（一次遍历状态机）
    repaired = _repair_strings(seg)
    if repaired != seg:
        try:
            data = json.loads(repaired)
            return data if isinstance(data, dict) else {"_list": data}
        except json.JSONDecodeError:
            pass

    # 调试转储：原始未修复文本 + 各阶段解析结果，便于定位残留问题（仅E盘）
    try:
        dbg = Path(__file__).resolve().parent.parent.parent / "runs" / "debug"
        dbg.mkdir(parents=True, exist_ok=True)
        (dbg / f"bad_output_{int(time.time()*1000)}.txt").write_text(
            "===RAW===\n" + (raw_text or "")[:8000] +
            "\n\n===FIXED===\n" + (text or "")[:8000], encoding="utf-8")
    except Exception:
        pass
    raise LLMError(f"模型输出不是有效JSON：{text[:120]}...")


class OpenAICompatClient:
    """OpenAI 兼容协议客户端（标准库实现）。"""

    def __init__(self, cfg: dict):
        self.base_url = str(cfg["base_url"]).rstrip("/")
        self.api_key = cfg["api_key"]
        self.model = cfg["model"]
        self.temperature = float(cfg.get("temperature", 0.3))
        self.timeout = int(cfg.get("timeout", 60))
        self.max_tokens = int(cfg.get("max_tokens", 2000))

    def chat(self, system: str, user: str, images=None, temperature=None,
             max_tokens=None) -> str:
        """单轮对话，失败退避重试。images 为 [{"mime","b64"}] 时按
        多模态 image_url 格式发送（GLM-4V / Qwen-VL 都认）。"""
        url = self.base_url + "/chat/completions"
        if images:
            content = [{"type": "text", "text": user}]
            for img in images:
                url_img = img.get("url") or \
                    f"data:{img.get('mime', 'image/png')};base64,{img.get('b64', '')}"
                content.append({"type": "image_url", "image_url": {"url": url_img}})
        else:
            content = user
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": content},
            ],
            "temperature": self.temperature if temperature is None else temperature,
            "max_tokens": max_tokens or self.max_tokens,
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        last_err = None
        for attempt in range(3):  # 中转站可能不稳：连接重置/超时都重试
            try:
                req = urllib.request.Request(
                    url, data=json.dumps(payload).encode("utf-8"), headers=headers,
                    method="POST")
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                return data["choices"][0]["message"]["content"]
            except urllib.error.HTTPError as e:
                body = ""
                try:
                    body = e.read().decode("utf-8", errors="replace")[:200]
                except Exception:
                    pass
                last_err = LLMError(f"HTTP {e.code}: {body}")
                if e.code in (401, 403, 404):
                    raise last_err  # 认证/地址错误，重试无意义
                if e.code == 500:
                    time.sleep(3 * (attempt + 1))  # 中转站偶发500，退避后重试
                    continue
            except Exception as e:
                last_err = LLMError(f"请求失败: {e}")
            time.sleep(2 * (attempt + 1))  # 退避后重试
        raise last_err

    def chat_json(self, system: str, user: str, node_id="", images=None,
                  temperature=None, max_tokens=None) -> dict:
        """要模型输出 JSON，最多试 3 次：解析失败就重申指令再要一遍；
        上一次疑似截断（括号引号不平衡）的话，max_tokens 翻倍再试。"""
        reminder = "\n\n【再次提醒】请严格只输出一个合法的JSON对象，不要有任何其他文字。"
        last_err = None
        last_text = ""
        for attempt in range(3):
            mt = max_tokens or self.max_tokens
            if attempt >= 1 and _looks_truncated(last_text):
                mt = min(mt * 2, 6000)  # 疑似截断：tokens加倍重试
            text = self.chat(system, user + (reminder if attempt else ""),
                             images=images, temperature=temperature,
                             max_tokens=mt)
            last_text = text
            try:
                return _fix_latex_value(extract_json(text))
            except LLMError as e:
                last_err = e
        raise last_err


class MockClient:
    """离线演示客户端：按节点 + 提示词里的【标记】生成演示数据。
    报告顶部会标注离线模式，不会跟真实输出搞混。"""

    def chat_json(self, system: str, user: str, node_id="", images=None,
                  temperature=None, max_tokens=None) -> dict:
        return mock.build_response(node_id, user)

    def chat(self, system: str, user: str, images=None, temperature=None,
             max_tokens=None) -> str:
        data = mock.build_response("", user)
        return json.dumps(data, ensure_ascii=False)


def build_client(cfg: dict):
    """根据配置构造客户端：有 api_key+base_url 用在线客户端，否则 Mock。"""
    if cfg.get("mode") == "online":
        return OpenAICompatClient(cfg)
    return MockClient()
