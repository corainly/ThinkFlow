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


def _norm_text(s) -> str:
    """去掉 LaTeX 命令与标点空白，只留中文/字母/数字，便于跨写法比对。"""
    s = re.sub(r"\\[A-Za-z]+", "", str(s or ""))
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", s.lower())


def _bigrams(s) -> set:
    """字符二元组：中文不依赖分词，能稳定比较题面相似度。"""
    s = _norm_text(s)
    return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) >= 2 else set()


def _sim(a, b) -> float:
    """Jaccard 相似度：题面写法不同但同一情境时仍会有明显重合。"""
    A, B = _bigrams(a), _bigrams(b)
    if not A or not B:
        return 0.0
    return len(A & B) / float(len(A | B))


def _topic_core(topic) -> str:
    """考点主名：去掉括号内的补充说明（「牛顿第三定律（反作用力）」→ 牛顿第三定律）。"""
    return _norm_text(re.split(r"[（(]", str(topic or ""))[0])


def _kp_hits(points, item) -> int:
    """当前考点与这条错题记录（考点/知识点）的命中数；泛词与短词不算。"""
    cur = {_norm_text(p) for p in (points or [])}
    cur = {p for p in cur if len(p) >= 3}
    mine = {_topic_core(item.get("topic", ""))}
    mine |= {_norm_text(k) for k in (item.get("key_points") or [])}
    mine = {m for m in mine if len(m) >= 3}
    hits = set()
    for c in cur:
        for m in mine:
            if c == m or (len(c) >= 4 and len(m) >= 4 and (c in m or m in c)):
                hits.add(c)
                break
    return len(hits)


def find_similar(subject: str, question: str, key_points=None, top_k=3) -> list:
    """相似错题检索：只在真正同考点/同情境时才返回记录。

    旧逻辑「同学科 +2 分」会把整个同学科的错题全带进来——问什么题都显示
    「参考了错题本记录」。现在学科只作为很小的加权，必须同时满足下列之一：
    考点命中且题面有重合、知识点命中且题面有重合、或题面本身足够相似。
    """
    q_norm = _norm_text(question)
    results = []
    for x in _load()["items"]:
        if subject and x.get("subject") and x["subject"] != subject:
            continue
        sim = _sim(question, x.get("question", ""))
        core = _topic_core(x.get("topic"))
        q_points = [_norm_text(p) for p in (key_points or [])]
        topic_hit = bool(core) and (
            (len(core) >= 3 and core in q_norm)
            or any(len(core) >= 3 and core in p for p in q_points))
        kp_hit = _kp_hits(key_points, x)

        related = (sim >= 0.30
                   or (topic_hit and sim >= 0.10)
                   or (kp_hit >= 1 and sim >= 0.08))
        if not related:
            continue

        # 同一道题重复收录（题面只差个别标点/措辞）的合并在排序后统一做

        score = 4.0 * sim + (2.0 if topic_hit else 0.0) + 1.2 * kp_hit
        if subject and x.get("subject") == subject:
            score += 0.3
        results.append({
            "id": x["id"], "time": x.get("time", ""),
            "subject": x.get("subject", ""), "topic": x.get("topic", ""),
            "question": x.get("question", ""), "answer": x.get("answer", ""),
            "reason": x.get("reason", ""),
            "score": round(score, 2),
        })
    results.sort(key=lambda r: -r["score"])
    kept = []
    for r in results:
        if any(_sim(r["question"], k["question"]) >= 0.55 for k in kept):
            continue
        kept.append(r)
    return kept[:top_k]


def stats() -> dict:
    items = _load()["items"]
    subjects = {}
    for x in items:
        subjects[x["subject"]] = subjects.get(x["subject"], 0) + 1
    return {"total": len(items), "subjects": subjects}
