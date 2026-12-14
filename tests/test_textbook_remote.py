# -*- coding: utf-8 -*-
"""教材 PDF 在线下载：缓存、格式校验与索引元信息。"""
import http.server
import os
import tempfile
import threading
import unittest
from pathlib import Path

import webapp

PDF = b"%PDF-1.4\n" + (b"0" * 4096) + b"\n%%EOF\n"


class _Server:
    def __init__(self):
        pdf = PDF
        hits = {"n": 0}

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                hits["n"] += 1
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Length", str(len(pdf)))
                self.end_headers()
                self.wfile.write(pdf)

            def log_message(self, *a):
                pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.url = "http://127.0.0.1:%d/books/math.pdf" % self.httpd.server_port
        self.hits = hits

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()


class TextbookRemoteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old_cache = webapp.KB_CACHE_DIR
        webapp.KB_CACHE_DIR = Path(self.tmp.name) / "textbooks_cache"

    def tearDown(self):
        webapp.KB_CACHE_DIR = self._old_cache
        self.tmp.cleanup()

    def test_index_has_math_url_only(self):
        books, _ = webapp._kb_books()
        math = next(b for b in books if b["id"] == "math-1")
        phys = next(b for b in books if b["id"] == "physics-1")
        self.assertTrue(webapp._kb_pdf_remote(math).startswith("https://"))
        self.assertEqual(webapp._kb_pdf_remote(phys), "")
        self.assertTrue(webapp._kb_pdf_name(math).endswith(".pdf"))

    def test_download_then_reuse_cache(self):
        with _Server() as srv:
            book = {"id": "math-1", "file": "math-1.json", "pdfUrl": srv.url}
            first = webapp._kb_download_pdf(book)
            self.assertIsNotNone(first)
            self.assertTrue(first.is_file())
            self.assertEqual(first.read_bytes(), PDF)
            second = webapp._kb_download_pdf(book)
            self.assertEqual(first, second)
            self.assertEqual(srv.hits["n"], 1, "第二次应直接命中缓存")

    def test_reject_non_pdf(self):
        class Bad(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = b"<html>not a pdf</html>"
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Bad)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            book = {"id": "math-1", "file": "math-1.json",
                    "pdfUrl": "http://127.0.0.1:%d/x.pdf" % httpd.server_port}
            with self.assertRaises(ValueError):
                webapp._kb_download_pdf(book)
            leftovers = [p for p in webapp.KB_CACHE_DIR.rglob("*") if p.is_file()]
            self.assertEqual(leftovers, [])
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    unittest.main()
