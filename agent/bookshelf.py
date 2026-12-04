"""教材 PDF 的存放、首次启动下载与本地导入。

打包成 exe 后，仓库里不带教材 PDF（13MB，而且教材本身有版权），
所以第一次启动时要么从镜像地址拉一份，要么让用户选自己手里的 PDF。
源码运行时直接用项目 textbooks/ 里的文件，不会走这套流程。
"""

import os
import sys
import threading
import time
import urllib.request

PDF_FILENAME = "普通高中教科书·物理必修 第一册-2.pdf"

# 华为云 OBS 上的镜像（签名地址，文件名里已带 PDF 的 content-type/disposition）
PDF_URL = (
    "https://gitcode-user-img.obs.cn-north-4.myhuaweicloud.com/fb/db/"
    "80f68b83d89bccbef191a44d41348179f91680ec95fc76f8561858a505cc8a6f.png"
    "?response-content-type=application/pdf"
    "&response-content-disposition=attachment;+filename=%22%25E6%2599%25AE%25E9%2580%259A"
    "%25E9%25AB%2598%25E4%25B8%25AD%25E6%2595%2599%25E7%25A7%2591%25E4%25B9%25A6"
    "%25C2%25B7%25E7%2589%25A9%25E7%2590%2586%25E5%25BF%2585%25E4%25BF%25AE"
    "%2520%25E7%25AC%25AC%25E4%25B8%2580%25E5%2586%258C-2.pdf%22"
)

CHUNK_THREADS = 4          # 4 路 Range 并发，慢网下比 8 路稳
MIN_VALID_BYTES = 1024 * 1024   # 小于 1MB 认为是坏文件

# 直连 opener：显式忽略 http_proxy / https_proxy。
# 华为云这类国内镜像走代理没有意义，用户机器代理一抖就 urlopen timeout。
_NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))

_lock = threading.Lock()
_progress = {"state": "idle", "done": 0, "total": 0, "error": "", "started": 0}
_thread = None
_cancel = threading.Event()


def book_dir():
    """教材放置目录：打包版放用户目录，源码运行放项目里。"""
    from .config import DATA_ROOT, PROJECT_ROOT
    base = DATA_ROOT if getattr(sys, "frozen", False) else PROJECT_ROOT
    d = base / "textbooks"
    d.mkdir(parents=True, exist_ok=True)
    return d


def pdf_path():
    return book_dir() / PDF_FILENAME


def has_pdf():
    p = pdf_path()
    try:
        return p.is_file() and p.stat().st_size > MIN_VALID_BYTES
    except OSError:
        return False


def is_packaged():
    return bool(getattr(sys, "frozen", False))


def status():
    with _lock:
        d = dict(_progress)
    total = d["total"] or 0
    d["percent"] = round(d["done"] * 100.0 / total, 1) if total else 0.0
    d["pdfReady"] = has_pdf()
    d["frozen"] = is_packaged()
    # 只有打包版、且还没有教材时才要求初始化
    d["needSetup"] = is_packaged() and not d["pdfReady"]
    d["name"] = PDF_FILENAME
    return d


def _probe_size(url):
    """先探一下总大小。支持 Range 就顺手确认服务器能不能分段。"""
    last = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={
                "Range": "bytes=0-0",
                "User-Agent": "ThinkFlow/1.0",
            })
            with _NO_PROXY.open(req, timeout=60) as r:
                cr = r.headers.get("Content-Range") or ""
                if "/" in cr:
                    try:
                        return int(cr.rsplit("/", 1)[1]), True
                    except ValueError:
                        pass
                n = r.headers.get("Content-Length")
                return (int(n) if n else 0), False
        except Exception as e:              # noqa: BLE001
            last = e
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError("连不上镜像（%s）" % last)


def _set(**kw):
    with _lock:
        _progress.update(kw)


def _add_done(n):
    with _lock:
        _progress["done"] += n


def _ticker(stop):
    """每 0.5 秒算一次速度，前端轮询就能看到实时值。"""
    last_done, last_t = 0, time.time()
    while not stop.is_set():
        time.sleep(0.5)
        with _lock:
            done = _progress["done"]
        now = time.time()
        dt = now - last_t
        if dt > 0:
            speed = (done - last_done) / dt
            with _lock:
                _progress["speed"] = int(speed)
        last_done, last_t = done, now


def _fetch_range(url, start, end, tmp, cancel):
    """下完 [start, end] 这一段；中途断了就回退进度、整段重取。"""
    last = None
    for attempt in range(3):
        written = 0
        try:
            req = urllib.request.Request(url, headers={
                "Range": "bytes=%d-%d" % (start, end),
                "User-Agent": "ThinkFlow/1.0",
            })
            with _NO_PROXY.open(req, timeout=90) as r:
                if r.status not in (200, 206):
                    raise RuntimeError("服务器返回 %s" % r.status)
                with open(tmp, "r+b") as f:
                    f.seek(start)
                    pos = start
                    while pos <= end:
                        if cancel.is_set():
                            raise RuntimeError("已取消")
                        want = min(65536, end - pos + 1)
                        buf = r.read(want)
                        if not buf:
                            break
                        f.write(buf)
                        pos += len(buf)
                        written += len(buf)
                        _add_done(len(buf))
                        if _progress["total"]:
                            _set(percent=round(_progress["done"] * 100.0 / _progress["total"], 1))
            if pos > end:
                return
            raise RuntimeError("连接提前结束（%d/%d）" % (pos, end + 1))
        except Exception as e:              # noqa: BLE001
            if cancel.is_set():
                raise RuntimeError("已取消")
            if written:
                _add_done(-written)
            last = e
            time.sleep(1.2 * (attempt + 1))
    raise RuntimeError("分段下载失败：%s" % last)


def _run(url):
    tmp = pdf_path().with_suffix(".part")
    stop = threading.Event()
    threading.Thread(target=_ticker, args=(stop,), daemon=True).start()
    try:
        _set(state="probing", started=time.time(), done=0, total=0, speed=0, error="")
        total, ranged = _probe_size(url)
        if total <= 0:
            raise RuntimeError("没拿到文件大小，可能地址已过期")
        _set(total=total, state="downloading")

        with open(tmp, "wb") as f:
            f.truncate(total)

        if ranged and total > 4 * 1024 * 1024:
            n = CHUNK_THREADS
            step = total // n
            jobs, errs = [], []
            for i in range(n):
                a = i * step
                b = total - 1 if i == n - 1 else (i + 1) * step - 1
                jobs.append((a, b))
            err_lock = threading.Lock()

            def worker(a, b):
                try:
                    _fetch_range(url, a, b, tmp, _cancel)
                except Exception as e:      # noqa: BLE001
                    with err_lock:
                        errs.append(str(e))

            ts = [threading.Thread(target=worker, args=(a, b), daemon=True) for a, b in jobs]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            if errs:
                raise RuntimeError(errs[0])
        else:
            with _NO_PROXY.open(
                    urllib.request.Request(url, headers={"User-Agent": "ThinkFlow/1.0"}),
                    timeout=90) as r, open(tmp, "r+b") as f:
                f.seek(0)
                while True:
                    if _cancel.is_set():
                        raise RuntimeError("已取消")
                    buf = r.read(65536)
                    if not buf:
                        break
                    f.write(buf)
                    _add_done(len(buf))
                    if _progress["total"]:
                        _set(percent=round(_progress["done"] * 100.0 / _progress["total"], 1))

        got = tmp.stat().st_size
        if got < MIN_VALID_BYTES:
            raise RuntimeError("下载到的文件不完整（%d 字节）" % got)
        os.replace(tmp, pdf_path())
        _set(state="done", done=got, total=got, percent=100.0, speed=0)
    except Exception as e:                  # noqa: BLE001
        try:
            tmp.unlink()
        except OSError:
            pass
        _set(state="error", error=str(e), speed=0)
    finally:
        stop.set()


def start_download():
    """开始后台下载；已经在下载就直接返回当前状态。"""
    global _thread
    with _lock:
        if _progress["state"] in ("probing", "downloading"):
            return status()
    _cancel.clear()
    _set(state="probing", done=0, total=0, error="", speed=0, started=time.time())
    _thread = threading.Thread(target=_run, args=(PDF_URL,), daemon=True)
    _thread.start()
    return status()


def cancel_download():
    _cancel.set()
    return status()


def save_upload(stream, length):
    """接收前端选的文件：流式写盘，避免整份读进内存。"""
    tmp = pdf_path().with_suffix(".upload")
    got = 0
    with open(tmp, "wb") as f:
        while got < length:
            buf = stream.read(min(65536, length - got))
            if not buf:
                break
            f.write(buf)
            got += len(buf)
    if got < MIN_VALID_BYTES:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise RuntimeError("文件太小，可能不是教材 PDF")
    header = open(tmp, "rb").read(5)
    if not header.startswith(b"%PDF"):
        try:
            tmp.unlink()
        except OSError:
            pass
        raise RuntimeError("这个文件不是 PDF")
    os.replace(tmp, pdf_path())
    _set(state="done", done=got, total=got, percent=100.0, error="")
    return status()
