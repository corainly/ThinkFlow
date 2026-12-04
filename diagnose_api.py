# -*- coding: utf-8 -*-
"""API 诊断脚本：实测本地中转站连通性 / 模型列表 / 非流式与流式请求的真实表现。
只读诊断，不改任何配置。输出已脱敏（不打印完整 key）。"""
import json
import sys
import time
import urllib.request
import urllib.error

sys.stdout.reconfigure(encoding="utf-8", errors="replace") if hasattr(sys.stdout, "reconfigure") else None

cfg = json.load(open("config.json", encoding="utf-8"))
BASE = cfg["base_url"].rstrip("/")
KEY = cfg["api_key"]
CUR = cfg.get("model", "")

def req(path, payload=None, timeout=25, stream=False):
    url = BASE + path
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {KEY}"}
    data = json.dumps(payload).encode() if payload is not None else None
    r = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
    t0 = time.time()
    try:
        resp = urllib.request.urlopen(r, timeout=timeout)
        body = resp.read()
        if stream:
            return resp.status, body.decode("utf-8", errors="replace"), int((time.time()-t0)*1000)
        return resp.status, body.decode("utf-8", errors="replace"), int((time.time()-t0)*1000)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")[:400], int((time.time()-t0)*1000)
    except Exception as e:
        return None, f"{type(e).__name__}: {e}", int((time.time()-t0)*1000)

print("=" * 60)
print("① 服务是否在线：GET /models")
st, body, ms = req("/models", timeout=10)
print(f"   状态 {st}，耗时 {ms}ms")
if st == 200:
    try:
        ids = [m.get("id") for m in json.loads(body).get("data", [])]
        print(f"   共 {len(ids)} 个模型")
        glm = [i for i in ids if i and "glm" in i.lower()]
        print("   含 glm 的模型:", glm[:10] if glm else "无")
        print("   前12个:", ids[:12])
    except Exception as e:
        print("   解析失败:", e, body[:200])
else:
    print("   响应:", body[:300])

def chat(model, stream):
    payload = {"model": model, "stream": stream, "max_tokens": 32,
               "messages": [{"role": "user", "content": "只回复两个字：正常"}]}
    st, body, ms = req("/chat/completions", payload, timeout=40, stream=stream)
    return st, body, ms

print("=" * 60)
print(f"② 非流式请求（当前模型 {CUR}）")
st, body, ms = chat(CUR, stream=False)
print(f"   状态 {st}，耗时 {ms}ms")
if st == 200:
    try:
        msg = json.loads(body)["choices"][0]["message"]["content"]
        print("   回复:", (msg or "")[:60])
    except Exception:
        print("   原始:", body[:300])
else:
    print("   错误:", body[:300])

print("=" * 60)
print(f"③ 流式请求（当前模型 {CUR}，stream=true）")
st, body, ms = chat(CUR, stream=True)
print(f"   状态 {st}，耗时 {ms}ms")
if st == 200:
    lines = [l for l in body.splitlines() if l.startswith("data:")]
    print(f"   收到 {len(lines)} 个SSE数据块")
    if lines:
        try:
            chunk = json.loads(lines[0][5:].strip())
            delta = chunk.get("choices", [{}])[0].get("delta", {}).get("content", "")
            print("   首块内容:", repr(delta[:40]))
        except Exception as e:
            print("   首块解析:", e)
    if lines and lines[-1].strip() == "data: [DONE]":
        print("   末尾 [DONE] ✓")
else:
    print("   错误:", body[:300])

print("=" * 60)
print("④ 探测 GLM-5.3-Flash 相关模型名是否可用（非流式）")
for name in ["GLM-5.3-Flash", "glm-5.3-flash", "glm-5.3", "GLM-5.3"]:
    st, body, ms = chat(name, stream=False)
    tag = "✓可用" if st == 200 else f"✗({st})"
    detail = ""
    if st == 200:
        try:
            detail = json.loads(body)["choices"][0]["message"]["content"][:20]
        except Exception:
            detail = body[:80]
    else:
        detail = body[:120]
    print(f"   {name:16s} -> {tag} {ms}ms {detail}")
print("=" * 60)
print("诊断完成。")
