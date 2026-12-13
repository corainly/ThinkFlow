# -*- coding: utf-8 -*-
"""OpenAICompatClient 的离线回归测试：用本地桩服务模拟中转的各种脾气。
纯标准库，不连外网。在项目根目录跑：
    python -m unittest tests.test_llm_client -v
"""
import json
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from agent.llm.client import (  # noqa: E402
    LLMEmptyOutput, LLMError, OpenAICompatClient)


def _sse_body(chunks):
    """把一串 OpenAI 分片拼成 SSE 报文。"""
    lines = []
    for chunk in chunks:
        lines.append("data: " + json.dumps(chunk, ensure_ascii=False))
    lines.append("data: [DONE]")
    return ("\n\n".join(lines) + "\n\n").encode("utf-8")


def _chunk(content="", reasoning="", finish=None, usage=None):
    body = {"choices": [{"index": 0,
                         "delta": {"content": content,
                                   "reasoning_content": reasoning},
                         "finish_reason": finish}]}
    if usage:
        body["usage"] = usage
    return body


def _completion(content, finish="stop"):
    return {"choices": [{"index": 0, "finish_reason": finish,
                         "message": {"role": "assistant",
                                     "content": content,
                                     "reasoning_content": ""}}],
            "usage": {"completion_tokens": 10}}


class _Stub:
    """本地桩：按 handler(payload) -> (status, ctype, bytes) 回应。"""

    def __init__(self, handler):
        self.calls = []
        self._handler = handler
        stub = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(length) or b"{}")
                stub.calls.append(payload)
                status, ctype, body = stub._handler(payload)
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base_url = "http://127.0.0.1:%d" % self.srv.server_address[1]

    def stop(self):
        self.srv.shutdown()
        self.srv.server_close()


def _client(stub, **kw):
    cfg = {"base_url": stub.base_url, "api_key": "k", "model": "m",
           "temperature": 0.2, "timeout": 5, "total_timeout": 30,
           "max_tokens": 512, "stream": True}
    cfg.update(kw)
    return OpenAICompatClient(cfg)


class LLMClientTest(unittest.TestCase):
    def setUp(self):
        self.stubs = []

    def tearDown(self):
        for s in self.stubs:
            s.stop()

    def stub(self, handler):
        s = _Stub(handler)
        self.stubs.append(s)
        return s

    # ---------- 流式 ----------
    def test_stream_assembles_content_and_reasoning(self):
        def handler(payload):
            self.assertTrue(payload["stream"])
            self.assertEqual(payload["stream_options"], {"include_usage": True})
            return 200, "text/event-stream", _sse_body([
                _chunk(reasoning="先想想。"),
                _chunk(content="答"),
                _chunk(content="案", finish="stop"),
                {"choices": [], "usage": {"completion_tokens": 7,
                                          "completion_tokens_details":
                                              {"reasoning_tokens": 3}}},
            ])

        stub = self.stub(handler)
        c = _client(stub)
        self.assertEqual(c.chat("s", "u"), "答案")
        self.assertEqual(c.last_usage.get("completion_tokens"), 7)

    def test_plain_json_when_relay_ignores_stream(self):
        def handler(payload):
            self.assertTrue(payload["stream"])
            body = json.dumps(_completion("整包"), ensure_ascii=False)
            return 200, "application/json", body.encode("utf-8")

        c = _client(self.stub(handler))
        self.assertEqual(c.chat("s", "u"), "整包")

    def test_stream_rejected_falls_back_to_nonstream(self):
        def handler(payload):
            if payload.get("stream"):
                return 400, "application/json", json.dumps(
                    {"error": {"message": "unsupported parameter"}}).encode()
            body = json.dumps(_completion("退流成功"), ensure_ascii=False)
            return 200, "application/json", body.encode("utf-8")

        stub = self.stub(handler)
        c = _client(stub)
        self.assertEqual(c.chat("s", "u"), "退流成功")
        self.assertFalse(c.stream)            # 记住这次中转不吃流式
        self.assertEqual(len(stub.calls), 2)
        self.assertTrue(stub.calls[0]["stream"])
        self.assertFalse(stub.calls[1]["stream"])

    # ---------- 空正文 / 截断 ----------
    def test_empty_content_retries_with_bigger_budget(self):
        """思考型模型把预算吃光：空正文必须让 max_tokens 翻倍，而不是原样重试。"""
        def handler(payload):
            if payload["max_tokens"] < 512:
                return 200, "text/event-stream", _sse_body([
                    _chunk(reasoning="想了很久但没写完", finish="length")])
            body = json.dumps(_completion('{"ok": true}'), ensure_ascii=False)
            return 200, "application/json", body.encode("utf-8")

        stub = self.stub(handler)
        c = _client(stub)                     # base max_tokens=512
        data = c.chat_json("s", "u", max_tokens=128)
        self.assertEqual(data, {"ok": True})
        budgets = [p["max_tokens"] for p in stub.calls]
        self.assertEqual(budgets, [128, 256, 512])

    def test_max_budget_empty_content_gets_one_cap_retry(self):
        """如果标准重试在 8192 仍耗尽思考预算，再给一次 16384 的正文机会。"""
        budgets = []

        def handler(payload):
            budgets.append(payload["max_tokens"])
            if payload["max_tokens"] < 16384:
                return 200, "text/event-stream", _sse_body([
                    _chunk(reasoning="长思考", finish="length")])
            body = json.dumps(_completion('{"ok": true}'), ensure_ascii=False)
            return 200, "application/json", body.encode("utf-8")

        c = _client(self.stub(handler), retries=3, total_timeout=30)
        self.assertEqual(c.chat_json("s", "u", max_tokens=4096), {"ok": True})
        self.assertEqual(budgets, [4096, 8192, 16384])

    def test_empty_content_reports_reasoning_in_error(self):
        def handler(payload):
            return 200, "text/event-stream", _sse_body([
                _chunk(reasoning="只想不做", finish="length")])

        c = _client(self.stub(handler), retries=2, total_timeout=10)
        with self.assertRaises(LLMEmptyOutput) as ctx:
            c.chat_json("s", "u", max_tokens=64)
        self.assertIn("思维链", str(ctx.exception))
        self.assertEqual(ctx.exception.reasoning_len, 4)

    def test_truncated_json_raises_budget(self):
        budgets = []

        def handler(payload):
            budgets.append(payload["max_tokens"])
            text = '{"a": 1}' if len(budgets) >= 2 else '{"a": '
            body = json.dumps(_completion(text), ensure_ascii=False)
            return 200, "application/json", body.encode("utf-8")

        c = _client(self.stub(handler))
        self.assertEqual(c.chat_json("s", "u", max_tokens=128), {"a": 1})
        self.assertEqual(budgets, [128, 256])

    # ---------- 错误分类 ----------
    def test_auth_error_fails_fast(self):
        def handler(payload):
            return 401, "application/json", b'{"error":"bad key"}'

        stub = self.stub(handler)
        c = _client(stub)
        with self.assertRaises(LLMError):
            c.chat("s", "u")
        self.assertEqual(len(stub.calls), 1)     # 认证错不该白重试

    def test_bad_request_fails_after_stream_fallback(self):
        """真参数错：流式试一次、退回非流式再确认一次，然后直接报错。"""
        def handler(payload):
            return 400, "application/json", b'{"error":"model not found"}'

        stub = self.stub(handler)
        c = _client(stub)
        with self.assertRaises(LLMError):
            c.chat("s", "u")
        self.assertEqual(len(stub.calls), 2)

    def test_gateway_timeout_is_retried(self):
        def handler(payload):
            return 524, "text/plain", b"error code: 524"

        stub = self.stub(handler)
        c = _client(stub)
        t0 = time.time()
        with self.assertRaises(LLMError):
            c.chat("s", "u")
        self.assertEqual(len(stub.calls), 3)     # 重试用满
        self.assertLess(time.time() - t0, 30)    # 且被总时长帽住

    def test_retries_respect_total_timeout(self):
        def handler(payload):
            return 502, "text/plain", b"bad gateway"

        stub = self.stub(handler)
        c = _client(stub, total_timeout=0)       # 一上来就过截止线，不该发请求
        with self.assertRaises(LLMError):
            c.chat("s", "u")
        self.assertEqual(len(stub.calls), 0)


if __name__ == "__main__":
    unittest.main()
