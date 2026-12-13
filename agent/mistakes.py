# -*- coding: utf-8 -*-
"""错题本：JSON 存储，学科 → 知识点两级分组 + 相似题检索。
图片单独放 data/mistake_images/，JSON 里只记文件名。"""
import json
import re
import sys
import time
from pathlib import Path

from .config import DATA_ROOT, PROJECT_ROOT

# 打包版写用户数据目录；源码运行直接写项目 data/。首次启动时若用户目录
# 还没有错题本，把随包附带的示例迁过去（有就保留用户自己的记录）。
DATA_DIR = DATA_ROOT / "data"
STORE = DATA_DIR / "mistakes.json"
IMG_DIR = DATA_DIR / "mistake_images"

MIME_EXT = {"image/png": ".png", "image/jpeg": ".jpg",
            "image/webp": ".webp", "image/gif": ".gif"}


def _seed_if_missing():
    # 只在打包版首次启动时把随包示例迁到用户目录；源码运行/测试不要动。
    if not getattr(sys, "frozen", False):
        return
    try:
        if STORE.exists():
            return
        src = PROJECT_ROOT / "data" / "mistakes.json"
        if src.is_file() and src.resolve() != STORE.resolve():
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            STORE.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    except Exception:
        pass


def _load() -> dict:
    _seed_if_missing()
    if STORE.exists():
        try:
            return json.loads(STORE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"next_id": 1, "items": []}


def _save(data: dict):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    STORE.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                     encoding="utf-8")


def add_item(subject: str, topic: str, question: str, answer: str,
             key_points=None, strategy: str = "", steps_summary: str = "",
             image=None, report_file: str = "", reason: str = "",
             approach: str = "") -> int:
    """添加一条错题记录，返回 id。reason 是学生自己写的错因，可留空。"""
    data = _load()
    item_id = int(data.get("next_id", 1))
    data["next_id"] = item_id + 1

    img_file = ""
    if image and image.get("b64"):
        try:
            import base64
            IMG_DIR.mkdir(parents=True, exist_ok=True)
            mime = str(image.get("mime", "image/png"))
            ext = MIME_EXT.get(mime, ".png")
            img_path = IMG_DIR / f"{item_id}{ext}"
            img_path.write_bytes(base64.b64decode(image["b64"]))
            img_file = img_path.name
        except Exception:
            img_file = ""

    item = {
        "id": item_id,
        "time": time.strftime("%Y-%m-%d %H:%M"),
        "subject": (subject or "未分类").strip()[:20],
        "topic": (topic or "综合").strip()[:40],
        "question": (question or "").strip()[:500],
        "answer": (answer or "").strip()[:500],
        "approach": (approach or "").strip()[:400],
        "steps_summary": (steps_summary or "").strip()[:900],
        "key_points": [str(x)[:30] for x in (key_points or [])][:5],
        "strategy": (strategy or "").strip()[:20],
        "report_file": (report_file or "").strip(),
        "image": img_file,
        "reason": (reason or "").strip()[:300],   # 错因（可选）
    }
    data["items"].insert(0, item)  # 新记录排最前
    _save(data)
    return item_id


def delete_item(item_id: int) -> bool:
    data = _load()
    before = len(data["items"])
    data["items"] = [x for x in data["items"] if x["id"] != int(item_id)]
    changed = len(data["items"]) < before
    if changed:
        _save(data)
    return changed


def update_reason(item_id: int, reason: str) -> bool:
    """补充/修改某道错题的错因（学生事后回填）。"""
    data = _load()
    for x in data["items"]:
        if x["id"] == int(item_id):
            x["reason"] = (reason or "").strip()[:300]
            _save(data)
            return True
    return False


def get_reason(item_id: int) -> str:
    it = get_item(item_id)
    return (it or {}).get("reason", "") if it else ""


def list_items() -> list:
    """全部记录，新→旧。"""
    items = _load()["items"]
    out = []
    for x in items:
        y = dict(x)
        if y.get("image"):
            y["image_url"] = f"/api/mistake-image?id={x['id']}"
        out.append(y)
    return out


def list_grouped() -> list:
    """按 学科 → 知识点 两级分组。返回 [{subject, topics: [{topic, items}]}]"""
    groups = {}
    for x in list_items():
        g = groups.setdefault(x["subject"], {})
        t = g.setdefault(x["topic"], [])
        t.append(x)
    return [
        {"subject": subj,
         "topics": [{"topic": topic, "items": items}
                    for topic, items in sorted(topics.items())]}
        for subj, topics in sorted(groups.items())
    ]


def get_item(item_id: int):
    for x in _load()["items"]:
        if x["id"] == int(item_id):
            return x
    return None


def image_path(item_id: int):
    it = get_item(item_id)
    if it and it.get("image"):
        p = IMG_DIR / it["image"]
        if p.exists():
            return p
    return None


def _tokens(text: str) -> set:
    """简易分词：按标点/空白切分出长度≥2的词块。"""
    return {w for w in re.split(r"[\s，。；：、（）()「」『』,.;:]+", str(text))
            if len(w) >= 2}


def find_similar(subject: str, question: str, key_points=None, top_k=3) -> list:
    """相似错题检索：学科加权 + 词块重合度打分，按分数降序取前几条。"""
    q_tokens = _tokens(question) | {str(p) for p in (key_points or []) if p}
    results = []
    for x in _load()["items"]:
        score = 0.0
        if subject and x.get("subject") == subject:
            score += 2.0
        x_tokens = _tokens(x.get("question", "")) | set(x.get("key_points") or [])
        overlap = q_tokens & x_tokens
        score += len(overlap) * 1.5
        if x.get("topic") and x["topic"] in question:
            score += 1.0
        if score >= 2.0:  # 至少学科匹配 + 一点重合，或强词块重合
            results.append({
                "id": x["id"], "time": x.get("time", ""),
                "subject": x.get("subject", ""), "topic": x.get("topic", ""),
                "question": x.get("question", ""), "answer": x.get("answer", ""),
                "reason": x.get("reason", ""),
                "score": round(score, 1),
            })
    results.sort(key=lambda r: -r["score"])
    return results[:top_k]


def stats() -> dict:
    items = _load()["items"]
    subjects = {}
    for x in items:
        subjects[x["subject"]] = subjects.get(x["subject"], 0) + 1
    return {"total": len(items), "subjects": subjects}
