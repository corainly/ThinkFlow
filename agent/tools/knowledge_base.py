# -*- coding: utf-8 -*-
"""内置学科知识库：关键词检索，给知识分析节点垫底，模型再往上补充。"""
import json
from pathlib import Path

_KB_PATH = Path(__file__).resolve().parent.parent / "data" / "knowledge_base.json"
_entries = None


def _load():
    global _entries
    if _entries is None:
        try:
            data = json.loads(_KB_PATH.read_text(encoding="utf-8"))
            _entries = data.get("entries", [])
        except Exception:
            _entries = []
    return _entries


def search(question: str, subject: str = "", top_k=3) -> list:
    """按关键词命中数对知识库条目打分，返回 top_k 条。"""
    q = question or ""
    scored = []
    for e in _load():
        score = sum(1 for kw in e.get("keywords", []) if kw and kw in q)
        if score <= 0:
            continue
        if subject and e.get("subject") == subject:
            score += 1  # 学科匹配加权
        scored.append((score, e))
    scored.sort(key=lambda x: -x[0])
    return [e for _, e in scored[:top_k]]


def stats() -> dict:
    entries = _load()
    subjects = {}
    for e in entries:
        subjects[e.get("subject", "?")] = subjects.get(e.get("subject", "?"), 0) + 1
    return {"total": len(entries), "subjects": subjects}
