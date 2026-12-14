# -*- coding: utf-8 -*-
"""大模型客户端。OpenAICompatClient 走 OpenAI 兼容协议（GLM / DeepSeek /
通义 / Kimi 都能用），只用标准库 urllib；MockClient 在没配 key 或没网时
生成演示数据，整条工作流照常跑通。"""
import json
import random
import re
import time
import urllib.request
import urllib.error
from pathlib import Path

from . import mock
from ..tools.mdrender import repair_latex_controls


class LLMError(Exception):
    """大模型调用或输出解析失败。"""


class LLMEmptyOutput(LLMError):
    """正文为空而调用本身「成功」：思考型模型把预算全用在思维链上，
    或者中转通道吐了个空包。带上现场信息，重试时才知道该不该加预算。"""

    def __init__(self, finish_reason="", reasoning_len=0, max_tokens=0,
                 node="", extra=""):
        if reasoning_len:
            why = (f"思考内容有 {reasoning_len} 字，正文为空——"
                   f"max_tokens={max_tokens} 的预算被思维链吃光了")
        else:
            why = "中转返回了空正文与空思考内容（通道异常）"
        prefix = f"{node}节点：" if node else ""
        super().__init__(f"{prefix}模型输出为空：{why}"
                         f"（finish_reason={finish_reason or '未返回'}）{extra}")
        self.finish_reason = finish_reason
        self.reasoning_len = reasoning_len
        self.max_tokens = max_tokens
        self.node = node


# 中转网关掐断长连接（Cloudflare 524）、上游 5xx、限流：这些都值得退避重试
_RETRY_CODES = {408, 425, 429, 500, 502, 503, 504, 524, 529}
# 参数/认证/地址一类错误，换几次都还是错
_FAST_FAIL_CODES = {400, 401, 403, 404, 422}

# 思考模型会把 reasoning 也计入 max_tokens；8192 仍可能只得到长思考、没有正文。
# 给一次更高预算的最终重试，避免直接把这种可恢复的截断报成空输出。
_MAX_TOKENS_CAP = 16384

# 空正文/被截断时，重试除了加预算还要收紧思考：思考会随预算一起膨胀，
# 只加预算而不约束推理，往往还是同一结果。
_CONCISE_NUDGE = (
    "\n\n【输出效率】上一轮思考过长，正文被挤成空。请把思考控制在必要范围，"
    "不要反复自我检查或罗列同义方案；确认要点后立刻输出最终JSON。")


def _as_bool(value, default=None):
    """配置文件里可能写 "false"/"0" 这类字符串，直接 bool() 会判成 True。"""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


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
    """OpenAI 兼容协议客户端（标准库实现）。

    默认走流式：非流式请求要一直占着连接等全文生成完，中转前置的网关
    （Cloudflare 524）常在十五二十秒就把长输出判死；流式边收边拼既拿得
    到完整长输出，首块延迟也小。中转不支持流式时自动退回非流式。
    """

    def __init__(self, cfg: dict):
        self.base_url = str(cfg["base_url"]).rstrip("/")
        self.api_key = cfg["api_key"]
        self.model = cfg["model"]
        self.temperature = float(cfg.get("temperature", 0.3))
        self.timeout = int(cfg.get("timeout", 90))       # 单次请求的读超时
        self.total_timeout = int(cfg.get("total_timeout", 150))  # 含重试的总时长帽
        self.max_tokens = int(cfg.get("max_tokens", 4096))
        self.max_tokens_cap = max(
            self.max_tokens,
            int(cfg.get("max_tokens_cap", _MAX_TOKENS_CAP) or _MAX_TOKENS_CAP))
        self.retries = max(1, int(cfg.get("retries", 3)))
        self.stream = _as_bool(cfg.get("stream"), True)
        self.reasoning_effort = str(cfg.get("reasoning_effort", "low")).strip().lower()
        self.last_usage = {}   # 最近一次调用的 usage，便于上层展示 token 消耗

    # ---------- 请求构造 ----------
    def _headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "text/event-stream",
        }

    def _payload(self, system, user, images, temperature, max_tokens, stream):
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
            "stream": bool(stream),
        }
        if stream:
            # 让最后一帧带上 usage；不支持该参数的中转会在 _chat_once 里退回非流式
            payload["stream_options"] = {"include_usage": True}
        return payload

    # ---------- 响应解析 ----------
    @staticmethod
    def _parse_completion(data: dict):
        """整包 JSON（非流式，或中转无视 stream 参数）→ (message, finish, usage)。"""
        if data.get("error"):
            raise LLMError(f"中转返回错误：{str(data['error'])[:200]}")
        choices = data.get("choices") or []
        if not choices:
            raise LLMError("返回里没有 choices："
                           + json.dumps(data, ensure_ascii=False)[:200])
        cho = choices[0]
        return (cho.get("message") or {}, cho.get("finish_reason") or "",
                data.get("usage") or {})

    def _read_sse(self, resp):
        """读 SSE 流，拼出正文/思考内容/finish_reason/usage。"""
        content, reasoning, plain = [], [], []
        finish, usage = None, {}
        for raw in resp:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line or line.startswith(":"):     # 空行 / 心跳注释
                continue
            if line.startswith(("event:", "id:", "retry:")):   # 其他 SSE 字段
                continue
            if not line.startswith("data:"):
                plain.append(line)                   # 非 SSE 正文，稍后整包解析
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                chunk = json.loads(payload)
            except ValueError:
                continue
            if chunk.get("error"):
                raise LLMError(f"流式返回错误：{str(chunk['error'])[:200]}")
            if chunk.get("usage"):
                usage = chunk["usage"]
            for cho in chunk.get("choices") or []:
                delta = cho.get("delta") or {}
                if delta.get("content"):
                    content.append(delta["content"])
                if delta.get("reasoning_content"):
                    reasoning.append(delta["reasoning_content"])
                if cho.get("finish_reason"):
                    finish = cho["finish_reason"]
        if not content and plain:
            # 有些中转忽略 stream=true，直接回整包 JSON
            joined = "".join(plain)
            try:
                return self._parse_completion(json.loads(joined))
            except ValueError:
                raise LLMError(f"流式响应无法解析：{joined[:200]}")
        message = {"role": "assistant",
                   "content": "".join(content),
                   "reasoning_content": "".join(reasoning)}
        return message, finish or ("stop" if content else "length"), usage

    # ---------- 一次 HTTP 往返 ----------
    def _post(self, payload: dict):
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers=self._headers(), method="POST")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            if payload.get("stream"):
                return self._read_sse(resp)
            raw = resp.read().decode("utf-8", errors="replace")
        return self._parse_completion(json.loads(raw))

    def _chat_once(self, system, user, images, temperature, max_tokens) -> dict:
        """发一次请求（含流式→非流式的降级），返回正文与现场信息。"""
        payload = self._payload(system, user, images, temperature,
                                max_tokens, self.stream)
        try:
            message, finish, usage = self._post(payload)
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", errors="replace")[:300]
            except Exception:
                pass
            finally:
                e.close()          # 不关会漏连接（urllib 的 HTTPError 也是响应对象）
            # 中转/厂商不认 stream 或 stream_options：记住并退回非流式，不算失败。
            # 400 也一并试一次非流式——很多中转对未知参数只回笼统的 400；
            # 若真是参数错，退回后仍然 400，会在下面按不可重试处理。
            if self.stream and e.code in (400, 404, 422, 501):
                self.stream = False
                payload["stream"] = False
                payload.pop("stream_options", None)
                try:
                    message, finish, usage = self._post(payload)
                except urllib.error.HTTPError as e2:
                    body2 = ""
                    try:
                        body2 = e2.read().decode("utf-8", errors="replace")[:300]
                    except Exception:
                        pass
                    finally:
                        e2.close()
                    raise LLMError(f"HTTP {e2.code}: {body2}") from e2
            else:
                raise LLMError(f"HTTP {e.code}: {body}") from e
        self.last_usage = usage or {}
        return {
            "content": message.get("content") or "",
            "reasoning": message.get("reasoning_content") or "",
            "finish_reason": finish or "",
            "usage": self.last_usage,
        }

    def _chat_with_retry(self, system, user, images=None, temperature=None,
                         max_tokens=None) -> dict:
        """带退避重试与总时长上限的单轮调用，返回 chat_result 结构。"""
        last_err = None
        deadline = time.monotonic() + self.total_timeout
        for attempt in range(self.retries):
            # total_timeout=0 表示预算已耗尽：>= 避免同一时钟刻度内仍发出一次请求
            if time.monotonic() >= deadline:
                break
            try:
                return self._chat_once(system, user, images, temperature,
                                       max_tokens)
            except LLMError as e:
                msg = str(e)
                code = None
                m = re.match(r"HTTP (\d{3})", msg)
                if m:
                    code = int(m.group(1))
                if code in _FAST_FAIL_CODES:
                    raise
                if code is not None and code not in _RETRY_CODES:
                    raise
                last_err = e
            except Exception as e:      # 连接重置、读超时、坏 JSON……
                last_err = LLMError(f"请求失败：{type(e).__name__}: {e}")
            if attempt + 1 < self.retries:
                wait = min(1.5 * (2 ** attempt), 6) + random.uniform(0, 0.8)
                if time.monotonic() + wait > deadline:
                    break           # 剩余时间不够再试一轮，直接报错
                time.sleep(wait)
        raise last_err or LLMError("大模型调用失败（未获得任何响应）")

    # ---------- 对外接口 ----------
    def chat(self, system: str, user: str, images=None, temperature=None,
             max_tokens=None) -> str:
        """单轮对话，只要正文。images 为 [{"mime","b64"}] 时按
        多模态 image_url 格式发送（GLM-4V / Qwen-VL 都认）。"""
        return self._chat_with_retry(system, user, images=images,
                                     temperature=temperature,
                                     max_tokens=max_tokens)["content"]

    def chat_json(self, system: str, user: str, node_id="", images=None,
                  temperature=None, max_tokens=None) -> dict:
        """要模型输出 JSON，最多试 retries 次。

        空正文 / finish_reason=length / 疑似截断时：提高预算，并且收紧思考
        ——思考型模型的思维链也占预算，空正文往往不是不会答，而是思考把
        预算吃光了；只翻倍而不约束推理，思考会跟着预算一起膨胀，重试无效。"""
        reminder = "\n\n【再次提醒】请严格只输出一个合法的JSON对象，不要有任何其他文字。"
        base_mt = max_tokens or self.max_tokens
        mt = base_mt
        system_use = system
        starved = False          # 本轮是否发生过「思考吃光预算、正文为空」
        last_err = None
        for attempt in range(self.retries):
            res = self._chat_with_retry(
                system_use, user + (reminder if attempt else ""),
                images=images, temperature=temperature, max_tokens=mt)
            text = res["content"]
            if text:
                try:
                    return _fix_latex_value(extract_json(text))
                except LLMError as e:
                    last_err = e
            else:
                last_err = LLMEmptyOutput(res["finish_reason"],
                                          len(res["reasoning"]), mt, node_id)
                if res["reasoning"]:
                    starved = True
                    system_use = system + _CONCISE_NUDGE
            if not text or res["finish_reason"] == "length" \
                    or _looks_truncated(text):
                mt = min(max(mt * 2, base_mt * 2), self.max_tokens_cap)
        if isinstance(last_err, LLMEmptyOutput):
            extra = ""
            if starved and last_err.max_tokens >= self.max_tokens_cap:
                extra = (f"。该模型推理占用过大：可在 config.json 提高 max_tokens_cap"
                         f"（当前 {self.max_tokens_cap}，模型需支持更大输出），"
                         f"或换用非思考模型 / 拆分任务。")
            last_err = LLMEmptyOutput(last_err.finish_reason,
                                      last_err.reasoning_len,
                                      last_err.max_tokens, node_id, extra)
        elif isinstance(last_err, LLMError) and node_id:
            last_err = LLMError(f"{node_id}节点：{last_err}")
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
