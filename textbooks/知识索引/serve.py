#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""教材知识索引 · 本地静态服务

浏览器直接双击 index.html 时，file:// 协议会拦截 knowledge.json 与 PDF 的读取，
因此用本脚本起一个本地服务（默认 http://127.0.0.1:8770）。

用法：
    python serve.py            # 自动打开浏览器
    python serve.py --no-open  # 只启动服务
    python serve.py --port 8771
"""
import argparse
import http.server
import os
import socket
import socketserver
from http.server import ThreadingHTTPServer
import sys
import threading
import webbrowser

ROOT = os.path.dirname(os.path.abspath(__file__))
PARENT = os.path.dirname(ROOT)


class Handler(http.server.SimpleHTTPRequestHandler):
    """静态服务 + /_pdf/<文件名> 白名单映射到上级目录的 PDF。

    电子课本通常放在 textbooks/ 根下，而本应用在 textbooks/知识索引/。
    浏览器不允许跨目录读文件，因此这里只把 /_pdf/ 前缀的请求映射到
    上级目录中的 .pdf 文件，不暴露其他内容。
    """

    protocol_version = 'HTTP/1.1'

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=ROOT, **kw)

    def translate_path(self, path):
        from urllib.parse import unquote, urlsplit
        p = unquote(urlsplit(path).path)
        if p.startswith('/_pdf/'):
            name = os.path.basename(p[len('/_pdf/'):])
            if name.lower().endswith('.pdf'):
                for base in (os.path.join(ROOT, 'books'), PARENT):
                    f = os.path.join(base, name)
                    if os.path.isfile(f):
                        return f
            return os.path.join(ROOT, '__missing__')
        return super().translate_path(path)

    def end_headers(self):
        if getattr(self, '_pdf_resp', False):
            self.send_header('Cache-Control', 'public, max-age=86400')
        else:
            self.send_header('Cache-Control', 'no-store, must-revalidate')
        super().end_headers()

    # ---- PDF 需要支持 Range，否则 PDF.js 会中断请求 ----
    def do_GET(self):
        from urllib.parse import unquote, urlsplit
        p = unquote(urlsplit(self.path).path)
        if p.startswith('/_pdf/'):
            return self._serve_pdf(self.translate_path(self.path))
        return super().do_GET()

    def do_HEAD(self):
        from urllib.parse import unquote, urlsplit
        p = unquote(urlsplit(self.path).path)
        if p.startswith('/_pdf/'):
            return self._serve_pdf(self.translate_path(self.path), head_only=True)
        return super().do_HEAD()

    def _serve_pdf(self, path, head_only=False):
        if not path or not os.path.isfile(path):
            self.send_error(404, 'PDF not found')
            return
        size = os.path.getsize(path)
        start, end = 0, size - 1
        rng = self.headers.get('Range')
        partial = False
        if rng and rng.startswith('bytes='):
            m = rng[len('bytes='):].split(',')[0].strip()
            a, _, b = m.partition('-')
            try:
                if a:
                    start = int(a)
                    end = int(b) if b else size - 1
                elif b:                      # bytes=-N 表示最后 N 字节
                    start = max(0, size - int(b))
                    end = size - 1
                partial = True
            except ValueError:
                start, end, partial = 0, size - 1, False
        if start > end or start >= size:
            self.send_response(416)
            self.send_header('Content-Range', 'bytes */%d' % size)
            self.end_headers()
            return
        end = min(end, size - 1)
        length = end - start + 1

        self._pdf_resp = True
        self.send_response(206 if partial else 200)
        self.send_header('Content-Type', 'application/pdf')
        self.send_header('Accept-Ranges', 'bytes')
        self.send_header('Content-Length', str(length))
        if partial:
            self.send_header('Content-Range', 'bytes %d-%d/%d' % (start, end, size))
        self.end_headers()
        if head_only:
            return
        try:
            with open(path, 'rb') as f:
                f.seek(start)
                remain = length
                while remain > 0:
                    chunk = f.read(min(262144, remain))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remain -= len(chunk)
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            pass

    def log_message(self, fmt, *args):
        # 简化日志：只打印错误，避免刷屏
        if args and str(args[1]).startswith(('4', '5')):
            sys.stderr.write('%s - %s\n' % (self.address_string(), fmt % args))


def free_port(start):
    for p in range(start, start + 30):
        with socket.socket() as s:
            try:
                s.bind(('127.0.0.1', p))
                return p
            except OSError:
                continue
    return start


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8770)
    ap.add_argument('--no-open', action='store_true')
    args = ap.parse_args()

    port = free_port(args.port)
    ThreadingHTTPServer.allow_reuse_address = True
    ThreadingHTTPServer.daemon_threads = True
    with ThreadingHTTPServer(('127.0.0.1', port), Handler) as httpd:
        url = 'http://127.0.0.1:%d/index.html' % port
        print('知识索引已启动： %s' % url)
        print('目录： %s' % ROOT)
        print('按 Ctrl+C 停止')
        if not args.no_open:
            threading.Timer(0.8, lambda: webbrowser.open(url)).start()
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print('\n已停止')


if __name__ == '__main__':
    main()
