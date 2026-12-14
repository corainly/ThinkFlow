# -*- coding: utf-8 -*-
"""「启思 ThinkFlow」Web 演示服务（纯标准库实现，零第三方依赖）。

启动：python webapp.py   然后浏览器打开 http://127.0.0.1:8765

API：
    GET  /api/graph     工作流流程图SVG + 节点元数据
    POST /api/run       提交一道题目，后台线程执行工作流
    GET  /api/status    轮询执行进度（事件流）与最终结果
    GET  /api/presets   预置演示题目
"""
import json
import base64
import os
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

sys_enc = None
import sys
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from agent import mistakes  
from agent.tools.assets import describe_missing as _asset_warning  
from agent.app import APP_NAME, run_agent, render_graph_svg  
from agent.config import load_config, save_config, PROJECT_ROOT, RUNS_DIR, DATA_ROOT
from agent.llm.client import OpenAICompatClient  

WEB_DIR = PROJECT_ROOT / "web"
PORT = int(os.environ.get("THINKFLOW_PORT") or 8765)

# 课本知识索引：数据由 textbooks/知识索引/工具/build_knowledge.py 生成。
# 多书模式：知识库/index.json 列课本，知识库/<id>.json 存各书数据，
# 新收录课本的 PDF 放 知识索引/books/；旧版 knowledge.json 仍作兜底。
# 这里只读取，不在运行时写任何文件。
KB_DIR = PROJECT_ROOT / "textbooks" / "知识索引"
KB_JSON = KB_DIR / "knowledge.json"
KB_BOOKS = KB_DIR / "知识库"
KB_PDF_DIR = KB_DIR / "books"
KB_BOOK_DIR = PROJECT_ROOT / "textbooks"
# 体积大的课本不随仓库/安装包分发：按索引里的 pdfUrl 首次打开时下载到这里
KB_CACHE_DIR = DATA_ROOT / "textbooks_cache"
_KB_DL_LOCKS = {}
_KB_DL_GUARD = threading.Lock()

# PDF 导出：无头浏览器渲染独立报告页后打印为 PDF
PRINT_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>{TITLE}</title>
<link rel="stylesheet" href="{KATEX_CSS}">
  <script defer src="{KATEX_JS}"></script>
  <script defer src="{AUTORENDER}"></script>
  <script defer src="{PLOT_JS}"></script>
<style>
  body { font-family: "Microsoft YaHei", sans-serif; margin: 40px 48px;
         color: #1F2328; line-height: 1.8; font-size: 13px; }
  h1 { font-size: 20px; } h2 { font-size: 16px; border-left: 3px solid #2B5CE6;
       padding-left: 10px; margin: 20px 0 10px; }
  h3 { font-size: 14px; margin: 14px 0 8px; }
  table { border-collapse: collapse; width: 100%; }
  td, th { border: 1px solid #ccc; padding: 4px 10px; font-size: 12px; }
  code { background: #f2f3f5; padding: 1px 4px; border-radius: 3px; }
  blockquote { border-left: 3px solid #ddd; background: #fafafa; margin: 10px 0;
               padding: 6px 12px; color: #555; }
  strong { font-weight: 600; }
</style>
<script>
document.addEventListener("DOMContentLoaded", function () {
  if (window.renderMathInElement) {
    renderMathInElement(document.body, {
      delimiters: [
        { left: "$$", right: "$$", display: true },
        { left: "\\\\(", right: "\\\\)", display: false },
        { left: "$", right: "$", display: false },
      ],
      throwOnError: false,
    });
  }
  if (window.ThinkFlowPlot) {
    ThinkFlowPlot.render(document.body, { interactive: false });
  }
});
</script>
</head><body>
{BODY}
</body></html>"""


def _find_browser():
    """找本机的 Edge/Chrome 可执行文件（用于无头打印PDF）。"""
    cands = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
       r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        # Linux（演示机不一定都是 Windows）
        "/usr/bin/chromium", "/usr/bin/chromium-browser",
        "/usr/bin/google-chrome", "/usr/bin/google-chrome-stable",
        "/snap/bin/chromium",
    ]
    for c in cands:
        if os.path.exists(c):
            return c
    import shutil
    return shutil.which("msedge") or shutil.which("chrome")


def _safe_filename(name: str) -> str:
    """去掉 Windows 文件名里的非法字符。"""
    for ch in '\\/:*?"<>|':
        name = name.replace(ch, "·")
    return name


def _render_pdf_bytes(md: str, title: str):
    """Markdown → PDF 字节流：本机 Edge/Chrome 无头打印。

    返回 (bytes, error)；失败时 bytes 为 None、error 是可读原因。
    报告导出与错题本导出共用这条管线，保证版式一致。
    """
    from agent.tools.mdrender import md_to_html

    katex_dir = PROJECT_ROOT / "web" / "vendor" / "katex"
    html = (PRINT_TEMPLATE
            .replace("{TITLE}", title)
            .replace("{BODY}", md_to_html(md))
            .replace("{KATEX_CSS}", (katex_dir / "katex.min.css").as_uri())
            .replace("{KATEX_JS}", (katex_dir / "katex.min.js").as_uri())
            .replace("{AUTORENDER}",
                     (katex_dir / "contrib" / "auto-render.min.js").as_uri())
            .replace("{PLOT_JS}", (WEB_DIR / "plot.js").as_uri()))

    # 无头浏览器要用的临时 HTML 与用户配置放系统临时目录：
    # 放在 web/ 下会被当成前端资源一起打包，也会把 7MB 的 profile 留在仓库里
    print_dir = Path(tempfile.gettempdir()) / "thinkflow-print"
    print_dir.mkdir(parents=True, exist_ok=True)
    html_path = print_dir / ("print_%s.html" % uuid.uuid4().hex[:8])
    pdf_path = html_path.with_suffix(".pdf")
    html_path.write_text(html, encoding="utf-8")

    browser = _find_browser()
    if not browser:
        html_path.unlink(missing_ok=True)
        return None, "本机未找到 Edge/Chrome，无法生成PDF"

    profile = str(print_dir / "edge_profile")
    file_url = html_path.resolve().as_uri()
    try:
        for headless_flag in ("--headless=new", "--headless"):
            cmd = [browser, headless_flag, "--disable-gpu",
                   "--user-data-dir=%s" % profile, "--no-first-run",
                   "--no-pdf-header-footer", "--hide-scrollbars",
                   "--print-to-pdf=%s" % pdf_path,
                   "--virtual-time-budget=8000", file_url]
            try:
                subprocess.run(cmd, timeout=90, capture_output=True)
            except subprocess.TimeoutExpired:
                pass
            if pdf_path.exists() and pdf_path.stat().st_size > 500:
                break
        if not (pdf_path.exists() and pdf_path.stat().st_size > 500):
            return None, "PDF生成失败（浏览器无头打印未产出文件）"
        return pdf_path.read_bytes(), ""
    finally:
        html_path.unlink(missing_ok=True)
        if pdf_path.exists():
            pdf_path.unlink(missing_ok=True)

# 一次求解的状态：events 实时追加，前端轮询增量
RUNS = {}
_LOCK = threading.Lock()


def _is_within(path, root) -> bool:
    """path 是否位于 root 目录内。

    与 Path.is_relative_to 等价，但兼容 Python 3.8（该方法 3.9 才加入）。
    Windows 下大小写不敏感，故统一 normcase 后再比较。
    """
    try:
        p = os.path.normcase(str(Path(path).resolve()))
        r = os.path.normcase(str(Path(root).resolve()))
    except (OSError, RuntimeError, ValueError):
        return False
    if p == r:
        return True
    return p.startswith(r.rstrip("\\/") + os.sep)


def _kb_meta() -> dict:
    """读取旧版单书元信息（兼容兜底用）。"""
    try:
        data = json.loads(KB_JSON.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _kb_books():
    """课本清单：优先 知识库/index.json，没有就退回旧版单书。"""
    try:
        idx = json.loads((KB_BOOKS / "index.json").read_text(encoding="utf-8"))
        books = [b for b in (idx.get("books") or [])
                 if isinstance(b, dict) and b.get("id") and b.get("file")]
        if books:
            return books, idx.get("default")
    except Exception:
        pass
    meta = _kb_meta()
    if meta:
        title = (meta.get("book") or {}).get("title") or "教材"
        return [{"id": "legacy", "file": "", "label": title, "title": title}], "legacy"
    return [], None


def _kb_pick(book_id=None):
    """按 id 选课本；没指定或找不到就取默认/第一本。"""
    books, default = _kb_books()
    if not books:
        return None, []
    for b in books:
        if b.get("id") == book_id:
            return b, books
    for b in books:
        if b.get("id") == default:
            return b, books
    return books[0], books


def _kb_data(book) -> dict:
    """读一本课本的完整数据（章节树 + 知识点）。"""
    path = (KB_BOOKS / book["file"]) if book.get("file") else KB_JSON
    if not _is_within(path, KB_DIR):
        raise ValueError("知识库路径越界：%s" % path)
    return json.loads(path.read_text(encoding="utf-8"))


def _kb_pdf_path(book=None):
    """定位某本课本的 PDF：只允许 知识索引/books 与 textbooks/ 内的文件。

    多书模式下找不到本书的 PDF 就返回 None，不拿别的书顶替（否则页码全错）。
    """
    try:
        data = _kb_data(book) if book else _kb_meta()
    except Exception:
        data = {}
    rel = ((data.get("book") or {}).get("pdfRelative") or "").strip()
    name = os.path.basename(rel.replace("\\", "/")) if rel else ""
    roots = (KB_PDF_DIR, KB_BOOK_DIR, KB_CACHE_DIR)
    if name:
        for root in roots:
            f = root / name
            if f.is_file() and _is_within(f, root):
                return f
    if book and book.get("file"):
        return None
    for root in roots:
        try:
            for f in sorted(root.glob("*.pdf")):
                if f.is_file() and _is_within(f, root):
                    return f
        except OSError:
            pass
    return None


def _kb_pdf_name(book):
    """课本 PDF 的文件名（取索引里的 pdfRelative 基名）。"""
    try:
        data = _kb_data(book) if book else _kb_meta()
    except Exception:
        data = {}
    rel = ((data.get("book") or {}).get("pdfRelative") or "").strip()
    name = os.path.basename(rel.replace("\\", "/")) if rel else ""
    if not name and book:
        name = str(book.get("pdfName") or "")
    return name


def _kb_pdf_remote(book):
    """课本对应的在线 PDF 地址（知识库/index.json 里的 pdfUrl）。"""
    if not book:
        return ""
    url = str(book.get("pdfUrl") or "").strip()
    if url:
        return url
    try:
        data = _kb_data(book)
        return str((data.get("book") or {}).get("pdfUrl") or "").strip()
    except Exception:
        return ""


def _kb_download_pdf(book):
    """本地没有这本 PDF 时，按 pdfUrl 在线下载到缓存目录；失败返回 None。"""
    name = _kb_pdf_name(book)
    url = _kb_pdf_remote(book)
    if not name or not url:
        return None
    with _KB_DL_GUARD:
        lock = _KB_DL_LOCKS.setdefault(name, threading.Lock())
    with lock:
        KB_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        dest = KB_CACHE_DIR / name
        if dest.is_file() and dest.stat().st_size > 1024:
            return dest
        tmp = dest.with_name(dest.name + ".part")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "ThinkFlow/1.0"})
            with urllib.request.urlopen(req, timeout=120) as resp, \
                    open(str(tmp), "wb") as fh:
                shutil.copyfileobj(resp, fh, 256 * 1024)
            with open(str(tmp), "rb") as fh:
                if fh.read(5) != b"%PDF-":
                    raise ValueError("下载内容不是 PDF")
            os.replace(str(tmp), str(dest))
            return dest
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass


def _start_run(run_id: str, question: str, simulate_fail: bool, cfg: dict,
               image=None, focus=None):
    def worker():
        try:
            def on_event(ev):
                # 节点每走一步就推给轮询：真实模式一跑几分钟，不能等跑完才给
                with _LOCK:
                    RUNS[run_id]["events"].append(ev)

            result = run_agent(question, cfg,
                               simulate_review_fail=simulate_fail,
                               image=image, save=True, event_cb=on_event,
                               focus=focus)
            with _LOCK:
                RUNS[run_id]["result"] = result
                RUNS[run_id]["done"] = True
        except Exception as e:  # 引擎兜底之外的意外
            with _LOCK:
                RUNS[run_id]["error"] = str(e)
                RUNS[run_id]["done"] = True

    threading.Thread(target=worker, daemon=True).start()


class Handler(BaseHTTPRequestHandler):

    def log_message(self, fmt, *args):  # 静默默认访问日志
        pass

    def _send_json(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_file(self, path: Path):
        if not path.exists() or not _is_within(path, WEB_DIR):
            self.send_error(404)
            return
        ctype = {".html": "text/html; charset=utf-8",
                 ".css": "text/css; charset=utf-8",
                 ".js": "text/javascript; charset=utf-8",
                 ".svg": "image/svg+xml",
                 ".png": "image/png", ".jpg": "image/jpeg",
                 ".ico": "image/x-icon",
                 ".woff2": "font/woff2", ".woff": "font/woff",
                 ".ttf": "font/ttf"}.get(path.suffix, "application/octet-stream")
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")  # 开发演示期禁用缓存，改完刷新即生效
        self.end_headers()
        self.wfile.write(data)

    def _serve_pdf(self, path: Path, head_only=False):
        """发送电子课本 PDF。必须支持 Range，否则 PDF.js 的分片请求会被打断。"""
        if not path or not path.is_file():
            self.send_error(404)
            return
        size = path.stat().st_size
        start, end, partial = 0, size - 1, False
        rng = self.headers.get("Range")
        if rng and rng.startswith("bytes="):
            m = rng[len("bytes="):].split(",")[0].strip()
            a, _, b = m.partition("-")
            try:
                if a:
                    start = int(a)
                    end = int(b) if b else size - 1
                elif b:                       # bytes=-N → 末尾 N 字节
                    start = max(0, size - int(b))
                    end = size - 1
                partial = True
            except ValueError:
                start, end, partial = 0, size - 1, False
        if start > end or start >= size:
            self.send_response(416)
            self.send_header("Content-Range", "bytes */%d" % size)
            self.end_headers()
            return
        end = min(end, size - 1)
        length = end - start + 1

        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", "application/pdf")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "public, max-age=3600")
        if partial:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.end_headers()
        if head_only:
            return
        try:
            with path.open("rb") as f:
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

    def _body(self):
        length = int(self.headers.get("Content-Length", 0))
        if length <= 0:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            return {}

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/" or path == "/index.html":
            self._send_file(WEB_DIR / "index.html")
        elif path == "/style.css":
            self._send_file(WEB_DIR / "style.css")
        elif path == "/app.js":
            self._send_file(WEB_DIR / "app.js")
        elif path == "/plot.js":
            self._send_file(WEB_DIR / "plot.js")
        elif path in ("/kb.js", "/kb.css", "/kp.js"):
            self._send_file(WEB_DIR / path.lstrip("/"))
        elif path == "/api/kb":
            # 知识点索引：整本教材的结构 + 知识点，前端一次读入
            # ?book=<id> 指定课本；响应里带 books 清单供前端渲染切换器
            qs = parse_qs(urlsplit(self.path).query)
            want = (qs.get("book") or [""])[0]
            try:
                book, books = _kb_pick(want)
                if not book:
                    raise FileNotFoundError("知识库为空")
                data = _kb_data(book)
            except Exception as e:
                self._send_json({
                    "error": "未找到知识库，请先运行 textbooks/知识索引/工具/build_knowledge.py",
                    "detail": str(e)[:160],
                }, 404)
                return
            pdf = _kb_pdf_path(book)
            if pdf:
                data["pdfUrl"] = "/kb/pdf?book=" + quote(book["id"])
                data["pdfName"] = pdf.name
                data["pdfSize"] = pdf.stat().st_size
                data["pdfOnline"] = False
            elif _kb_pdf_remote(book):
                data["pdfUrl"] = "/kb/pdf?book=" + quote(book["id"])
                data["pdfName"] = _kb_pdf_name(book)
                data["pdfSize"] = 0
                data["pdfOnline"] = True
            else:
                data["pdfUrl"] = ""
                data["pdfName"] = ""
                data["pdfSize"] = 0
                data["pdfOnline"] = False
            data["bookId"] = book["id"]
            # books 清单给前端课本切换器用：带学科与规模信息，菜单里能展示
            data["books"] = [{"id": b["id"],
                              "label": b.get("label") or b.get("title") or b["id"],
                              "title": b.get("title") or "",
                              "subject": b.get("subject") or "",
                              "points": b.get("points") or 0,
                              "pages": b.get("pages") or 0} for b in books]
            self._send_json(data)
        elif path == "/kb/pdf":
            qs = parse_qs(urlsplit(self.path).query)
            want = (qs.get("book") or [""])[0]
            book, _books = _kb_pick(want)
            pdf = _kb_pdf_path(book)
            if not pdf:
                try:
                    pdf = _kb_download_pdf(book)
                except Exception as e:
                    print("[kb] 下载课本失败：%s" % e)
                    pdf = None
            self._serve_pdf(pdf)
        elif path == "/favicon.svg":
            self._send_file(WEB_DIR / "favicon.svg")
        elif path == "/favicon-32.png":
            self._send_file(WEB_DIR / "favicon-32.png")
        elif path == "/apple-touch-icon.png":
            self._send_file(WEB_DIR / "apple-touch-icon.png")
        elif path == "/api/health":
            warn = _asset_warning()
            self._send_json({"ok": not warn, "warning": warn})
        elif path == "/api/graph":
            self._send_json({
                "svg": render_graph_svg(theme="css"),  # CSS变量配色，亮/暗主题即时跟随
                "mode": load_config()["mode"],
                "model": load_config().get("model") or "离线演示",
                "app": APP_NAME,
            })
        elif path == "/api/config":
            # 本服务仅绑定 127.0.0.1 单用户使用，回传 key 用于表单回填
            cfg = load_config()
            self._send_json({
                "base_url": cfg.get("base_url", ""),
                "model": cfg.get("model", ""),
                "api_key": cfg.get("api_key", ""),
                "mode": cfg["mode"],
            })
        elif path == "/api/mistakes":
            self._send_json({"groups": mistakes.list_grouped(),
                             "stats": mistakes.stats()})
        elif path == "/api/mistake-report":
            qs = dict(p.split("=", 1) for p in self.path.split("?")[1].split("&")
                      if "=" in p)
            try:
                item_id = int(qs.get("id", "0"))
            except ValueError:
                item_id = 0
            it = mistakes.get_item(item_id)
            if not it:
                self._send_json({"error": "错题记录不存在"}, 404)
                return
            rp = it.get("report_file", "")
            # 源码运行 RUNS_DIR == PROJECT_ROOT/runs；打包版是用户数据目录
            # （%APPDATA%/ThinkFlow/runs），报告实际写在那里。
            runs_root = RUNS_DIR
            ok = bool(rp) and _is_within(rp, runs_root) and Path(rp).exists()
            # 报告缺失不作为错误：详情页仍可用题目/答案/错因卡片展示
            html = ""
            if ok:
                from agent.tools.mdrender import md_to_html
                html = md_to_html(Path(rp).read_text(encoding="utf-8"))
            self._send_json({
                "html": html,
                "id": item_id,
                "subject": it.get("subject", ""),
                "topic": it.get("topic", ""),
                "question": it.get("question", ""),
                "answer": it.get("answer", ""),
                "approach": it.get("approach", ""),
                "steps_summary": it.get("steps_summary", ""),
                "key_points": it.get("key_points") or [],
                "reason": it.get("reason", ""),
                "strategy": it.get("strategy", ""),
                "time": it.get("time", ""),
                "has_report": bool(ok),
                "image_url": f"/api/mistake-image?id={item_id}" if it.get("image") else "",
            })
        elif path == "/api/mistake-image":
            qs = dict(p.split("=", 1) for p in self.path.split("?")[1].split("&")
                      if "=" in p)
            try:
                item_id = int(qs.get("id", "0"))
            except ValueError:
                item_id = 0
            img = mistakes.image_path(item_id)
            if not img:
                # 打包版首次启动只把 mistakes.json 迁到用户目录，随包附带的
                # 示例图片仍在解包资源目录里；用户目录找不到时回退到内置图片。
                it = mistakes.get_item(item_id) or {}
                name = os.path.basename(str(it.get("image") or ""))
                bundled = PROJECT_ROOT / "data" / "mistake_images"
                cand = bundled / name if name else None
                if cand and cand.is_file() and _is_within(cand, bundled):
                    img = cand
            if not img:
                self.send_error(404)
                return
            ctype = {".png": "image/png", ".jpg": "image/jpeg",
                     ".webp": "image/webp", ".gif": "image/gif"}.get(img.suffix,
                                                                     "image/png")
            data = img.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
        elif path == "/workflow.svg":
            f = PROJECT_ROOT / "docs" / "workflow.svg"
            if not f.exists():
                self.send_error(404)
                return
            data = f.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "image/svg+xml")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
        elif path.startswith("/vendor/"):
            # 静态第三方资源（KaTeX 等），_send_file 内含目录穿越防护
            self._send_file(WEB_DIR / path.lstrip("/"))
        elif path == "/api/presets":
            f = PROJECT_ROOT / "examples" / "sample_questions.json"
            try:
                self._send_json({"items": json.loads(f.read_text(encoding="utf-8"))})
            except Exception:
                self._send_json({"items": []})
        elif path == "/api/status":
            qs = dict(p.split("=", 1) for p in self.path.split("?")[1].split("&")
                      if "=" in p)
            run_id = qs.get("run_id", "")
            with _LOCK:
                run = RUNS.get(run_id)
                if run is None:
                    self._send_json({"error": "unknown run_id"}, 404)
                    return
                idx = int(qs.get("after", 0))
                events = run.get("events", [])  # 实时事件流（运行中持续增长）
                payload = {
                    "done": run["done"],
                    "error": run.get("error"),
                    "events": events[idx:],
                    "total_events": len(events),
                }
                if run["done"] and run.get("result"):
                    r = run["result"]
                    payload["result"] = {
                        "rejected": r.get("rejected", False),
                        "reject_reason": r.get("reject_reason", ""),
                        "report_html": r["report_html"],
                        "report_md": r["report_md"],
                        "subject": r.get("subject", ""),
                        "topic": r.get("topic", ""),
                        "question": r.get("question", ""),
                        "answer": r.get("answer", ""),
                        "approach": r.get("approach", ""),
                        "steps": r.get("steps", []),
                        "key_points": r.get("key_points", []),
                        "focus": r.get("focus"),
                        "mistake_reason": r.get("mistake_reason", ""),
                        "report_path": (r.get("saved_files") or [""])[0],
                        "has_image": r.get("has_image", False),
                        "strategy": r["strategy"],
                        "route_reason": r["route_reason"],
                        "verdict": r["verdict"],
                        "repair_count": r["repair_count"],
                        "total_ms": r["total_ms"],
                        "error_notes": r["error_notes"],
                        "saved_files": r["saved_files"],
                    }
                self._send_json(payload)
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path == "/api/mistakes/add":
            body = self._body()
            item_id = mistakes.add_item(
                subject=str(body.get("subject", "")),
                topic=str(body.get("topic", "")),
                question=str(body.get("question", "")),
                answer=str(body.get("answer", "")),
                key_points=body.get("key_points") or [],
                strategy=str(body.get("strategy", "")),
                steps_summary=str(body.get("steps_summary", "")),
                image=body.get("image"),
                report_file=str(body.get("report_path", "")),
                reason=str(body.get("reason", "")),
                approach=str(body.get("approach", "")),
            )
            self._send_json({"id": item_id})
            return
        if self.path == "/api/mistakes/reason":
            body = self._body()
            ok = mistakes.update_reason(int(body.get("id", 0)),
                                        str(body.get("reason", "")))
            self._send_json({"ok": ok})
            return
        if self.path == "/api/mistakes/delete":
            body = self._body()
            ok = mistakes.delete_item(int(body.get("id", 0)))
            self._send_json({"ok": ok})
            return
        if self.path == "/api/mistakes/export":
            body = self._body()
            kind = str(body.get("format", "pdf")).lower()
            subject = str(body.get("subject") or "").strip() or None
            topic = str(body.get("topic") or "").strip() or None
            with_answer = body.get("answers", True) is not False
            try:
                from agent.mistake_export import (collect, scope_title,
                                                  build_markdown,
                                                  build_docx_bytes)
            except Exception as e:
                self._send_json({"error": "导出模块加载失败：" + str(e)[:120]}, 500)
                return
            groups = collect(subject, topic)
            total = sum(len(t["items"]) for g in groups for t in g["topics"])
            if not total:
                self._send_json({"error": "范围内没有错题，换个分类再试"}, 400)
                return
            title = _safe_filename(scope_title(groups, subject, topic))
            try:
                if kind == "docx":
                    data = build_docx_bytes(groups, with_answer=with_answer,
                                            title="错题本")
                    mime = ("application/vnd.openxmlformats-officedocument"
                            ".wordprocessingml.document")
                    ext = ".docx"
                else:
                    md = build_markdown(groups, with_answer=with_answer,
                                        title="错题本")
                    data, err = _render_pdf_bytes(md, title)
                    if not data:
                        self._send_json({"error": err or "PDF生成失败"}, 500)
                        return
                    mime = "application/pdf"
                    ext = ".pdf"
            except Exception as e:
                self._send_json({"error": "生成失败：" + str(e)[:160]}, 500)
                return
            self._send_json({"b64": base64.b64encode(data).decode("ascii"),
                             "filename": title + ext,
                             "mime": mime,
                             "count": total,
                             "scope": " ".join(x for x in (subject, topic) if x) or "全部"})
            return
        if self.path == "/api/export-pdf":
            body = self._body()
            md = str(body.get("md", "")).strip()
            if not md:
                self._send_json({"error": "报告内容为空"}, 400)
                return
            subject = str(body.get("subject", "") or "")
            topic = str(body.get("topic", "") or "").split("、")[0][:20]
            stamp = time.strftime("%Y%m%d-%H%M%S")
            # 文件名：学科+考点+时间（非法字符统一替换为·）
            fname = "启思学习报告"
            for part in (subject, topic):
                if part:
                    fname += "·" + part
            fname += "·" + stamp
            title = _safe_filename(fname)
            data, err = _render_pdf_bytes(md, title)
            if not data:
                self._send_json({"error": err or "PDF生成失败"}, 500)
                return
            b64 = base64.b64encode(data).decode("ascii")
            self._send_json({"b64": b64, "filename": title + ".pdf"})
            return
        if self.path == "/api/export-docx":
            body = self._body()
            md = str(body.get("md", "")).strip()
            if not md:
                self._send_json({"error": "报告内容为空"}, 400)
                return
            subject = str(body.get("subject", "") or "")
            topic = str(body.get("topic", "") or "").split("、")[0][:20]
            stamp = time.strftime("%Y%m%d-%H%M%S")
            fname = "启思学习报告"
            for part in (subject, topic):
                if part:
                    fname += "·" + part
            fname += "·" + stamp
            for ch in '\\/:*?"<>|':
                fname = fname.replace(ch, "·")
            try:
                from agent.tools.docx_export import build_docx
                # 坐标图：借本机 Edge/Chrome 无头截图成 PNG 嵌入 Word
                # （找不到浏览器时自动退回占位文字，导出不受影响）
                plot_png = None
                try:
                    from agent.tools import plotrender
                    plot_png = plotrender.render_plot_png
                except Exception:
                    plot_png = None
                b64 = base64.b64encode(
                    build_docx(md, plot_png=plot_png)).decode("ascii")
                self._send_json({"b64": b64, "filename": fname + ".docx"})
            except Exception as e:
                self._send_json({"error": "Word文档生成失败：" + str(e)[:160]}, 500)
            return
        if self.path == "/api/config":
            body = self._body()
            cfg = save_config({
                "base_url": str(body.get("base_url", "")),
                "api_key": str(body.get("api_key", "")),
                "model": str(body.get("model", "")),
            })
            self._send_json({"mode": cfg["mode"],
                             "model": cfg.get("model") or "离线演示"})
            return
        if self.path == "/api/test-config":
            body = self._body()
            cfg = load_config()
            # 用表单值覆盖（只测未保存的配置也能测）
            for k in ("base_url", "api_key", "model"):
                if str(body.get(k, "")).strip():
                    cfg[k] = str(body[k]).strip()
            # 覆盖后要重算模式：load_config 里的 mode 是按落盘配置算的，
            # 不重算的话「只测还没保存的配置」永远报缺少 base_url/api_key。
            cfg["mode"] = "online" if (cfg.get("api_key") and cfg.get("base_url")) \
                else "mock"
            if cfg.get("mode") != "online":
                self._send_json({"ok": False,
                                 "error": "缺少 base_url 或 api_key，无法测试"})
                return
            try:
                import time as _t
                t0 = _t.time()
                client = OpenAICompatClient(cfg)
                # 思考型模型的思维链也计入 max_tokens：给 8 个 token 时正文必空，
                # 会误报「模型坏了」，所以留出余量。
                reply = client.chat("你是连接测试助手", "收到请只回复：OK",
                                    max_tokens=256)
                ms = int((_t.time() - t0) * 1000)
                if not (reply or "").strip():
                    self._send_json({"ok": False, "ms": ms,
                                     "error": "模型返回空正文：思考型模型预算过小，"
                                              "或中转通道异常"})
                    return
                self._send_json({"ok": True, "ms": ms,
                                 "reply": reply.strip()[:40]})
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)[:200]})
            return
        if self.path != "/api/run":
            self.send_error(404)
            return
        body = self._body()
        question = str(body.get("question", "")).strip()
        image = self._parse_image(body.get("image"))
        if image is False:
            self._send_json({"error": "图片格式不支持或过大（需为 png/jpeg/webp/gif，解码后≤8MB）"}, 400)
            return
        # 从错题本带入错因，讲解直接对准上次错的地方
        focus = None
        if body.get("mistake_id"):
            try:
                it = mistakes.get_item(int(body["mistake_id"]))
            except (TypeError, ValueError):
                it = None
            if it:
                focus = {"id": it["id"], "subject": it.get("subject", ""),
                         "topic": it.get("topic", ""),
                         "question": it.get("question", ""),
                         "answer": it.get("answer", ""),
                         "reason": it.get("reason", "")}
                if not question:
                    question = focus["question"]
        if not question and not image:
            self._send_json({"error": "题目不能为空（文字或图片至少一项）"}, 400)
            return
        cfg = load_config()
        if body.get("force_mock"):
            cfg["mode"] = "mock"
        run_id = uuid.uuid4().hex[:12]
        with _LOCK:
            RUNS[run_id] = {"done": False, "events": [], "result": None,
                            "error": None}
        _start_run(run_id, question, bool(body.get("simulate_fail")), cfg, image,
                   focus)
        self._send_json({"run_id": run_id, "focus": focus})

    @staticmethod
    def _parse_image(raw):
        """解析前端传来的图片：{"mime":..., "data": "data:image/png;base64,..."}"""
        if not isinstance(raw, dict) or not raw.get("data"):
            return None
        data = str(raw["data"])
        if data.startswith("data:"):
            head, _, b64 = data.partition(",")
            mime = head[5:].split(";")[0] or "image/png"
        else:
            mime = str(raw.get("mime", "image/png")).lower()
            b64 = data
        if not mime.startswith("image/") or len(b64) > 12_000_000:
            return False
        return {"mime": mime, "b64": b64,
                "name": str(raw.get("name", ""))[:80]}


def main():
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    cfg = load_config()
    badge = f"在线模式 · {cfg.get('model')}" if cfg["mode"] == "online" \
        else "离线演示模式（未配置API，使用Mock数据）"
    print(f"\n  {APP_NAME}")
    print(f"  运行模式：{badge}")
    print(f"  演示界面：http://127.0.0.1:{PORT}")
    print("  按 Ctrl+C 停止服务\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止。")


if __name__ == "__main__":
    main()
