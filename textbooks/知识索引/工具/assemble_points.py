#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""知识点装配器：按锚点定位真实页码，输出供 build_knowledge.py 使用的 points/*.json

源文件只需写「哪一节 + 标题 + 锚点 + 释义」，不用手填页码：
    [{"section": "ch1-s1", "title": "集合", "anchor": "研究对象统称为", ...}, ...]

脚本做的事：
1. 在小节页码范围里找锚点，取最早出现的页 → pdfPage / bookPage
2. 锚点找不到时给出全书范围内的候选页，便于快速修正
3. 按源文件名写出 chN.json（字段与 build_knowledge.py 约定一致）

用法：
    python assemble_points.py --book _work/math/book.json --md _work/math/content.md \
        --src _work/math/points_src --out ../../数据/points-math
"""
import argparse
import json
import os
import re
import sys

PAGE_RE = re.compile(r'<!--\s*Page\s+(\d+)\s*-->')


def norm(s):
    return re.sub(r'[\s\u00a0\u2003]+', '', str(s or ''))


def load_pages(md):
    parts = PAGE_RE.split(md)
    return {int(parts[i]): parts[i + 1] for i in range(1, len(parts), 2)}


def section_ranges(book):
    secs = book['sections']
    ranges = {}
    for i, s in enumerate(secs):
        hi = (secs[i + 1]['pdfPage'] - 1) if i + 1 < len(secs) else book['pageCount']
        ranges[s['id']] = (s['pdfPage'], hi)
    return ranges


_DEF_HINT = re.compile(r'叫做|称为|称作|规定|一般地|意义是|定义')


def locate(pages, anchor, lo, hi):
    """在 [lo, hi] 里找锚点所在页；返回 (pdfPage, 命中长度)。

    同一个词常在小节里出现好几次（标题、正文捎带一提、最后才给定义）。
    取「紧邻定义类动词」的那一页，避免把知识点标到随口一提的页上。
    """
    if not anchor:
        return None, 0
    a = norm(anchor)
    if not a:
        return None, 0
    hits = [p for p in range(lo, hi + 1) if a in norm(pages.get(p, ''))]
    if hits:
        def rank(p):
            t = norm(pages.get(p, ''))
            i = t.find(a)
            win = t[max(0, i - 40):i + len(a) + 40]
            return (1 if _DEF_HINT.search(win) else 0, -p)
        return max(hits, key=rank), len(a)
    # 退一步：把锚点截短再试（排版把长句拆开时很有用）
    for cut in (len(a) * 3 // 4, len(a) // 2, 6):
        sub = a[:cut]
        if len(sub) < 4:
            break
        for p in range(lo, hi + 1):
            if sub in norm(pages.get(p, '')):
                return p, len(sub)
    return None, 0


def whole_book_hint(pages, anchor, limit=3):
    a = norm(anchor)[:12]
    if not a:
        return []
    hits = []
    for p in sorted(pages):
        if a in norm(pages[p]):
            hits.append(p)
            if len(hits) >= limit:
                break
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--book', required=True)
    ap.add_argument('--md', required=True)
    ap.add_argument('--src', required=True, help='源 JSON 目录或单个文件')
    ap.add_argument('--out', required=True)
    args = ap.parse_args()

    book = json.load(open(args.book, encoding='utf-8'))
    pages = load_pages(open(args.md, encoding='utf-8').read())
    ranges = section_ranges(book)
    offset = book['offset']
    sec_title = {s['id']: s['title'] for s in book['sections']}
    ch_ids = {c['id'] for c in book['chapters']}

    src_files = ([args.src] if os.path.isfile(args.src)
                 else [os.path.join(args.src, f)
                       for f in sorted(os.listdir(args.src))
                       if f.endswith('.json')])
    os.makedirs(args.out, exist_ok=True)

    missed = []
    total = 0
    for f in src_files:
        raw = json.load(open(f, encoding='utf-8'))
        out = []
        for p in raw:
            sid = p.get('section', '')
            if sid not in ranges:
                missed.append('%s: 未知小节 %s' % (p.get('title'), sid))
                continue
            lo, hi = ranges[sid]
            pdf, _ = locate(pages, p.get('anchor', ''), lo, hi)
            if not pdf:
                hint = whole_book_hint(pages, p.get('anchor', ''))
                missed.append('%s [%s]: 锚点「%s」未命中，疑似在 pdf %s'
                              % (p.get('title'), sid, p.get('anchor', '')[:24], hint or '—'))
                continue
            item = dict(p)
            item['pdfPage'] = pdf
            item['bookPage'] = pdf + offset
            ch = sid.split('-')[0]
            item['chapter'] = ch if ch in ch_ids else p.get('chapter', ch)
            item.setdefault('aliases', [])
            item.setdefault('keyPoints', [])
            item.setdefault('pitfalls', [])
            item.setdefault('tags', [])
            item.setdefault('formula', '')
            item.setdefault('exam', '')
            item['location'] = '第%d页 · %s' % (item['bookPage'],
                                              sec_title.get(sid, p.get('section', '')))
            # 固定字段顺序，diff 好看
            order = ['id', 'chapter', 'section', 'title', 'aliases', 'pdfPage',
                     'bookPage', 'location', 'anchor', 'quote', 'definition',
                     'formula', 'keyPoints', 'pitfalls', 'exam', 'tags']
            out.append({k: item[k] for k in order if k in item})
            total += 1
        dst = os.path.join(args.out, os.path.basename(f))
        with open(dst, 'w', encoding='utf-8') as fh:
            json.dump(out, fh, ensure_ascii=False, indent=1)
        print('%s → %s（%d 条）' % (os.path.basename(f), dst, len(out)))

    print('共 %d 条知识点写入 %s' % (total, args.out))
    if missed:
        print('\n锚点未命中 %d 条，需修正：' % len(missed))
        for m in missed:
            print('  -', m)
        sys.exit(1)


if __name__ == '__main__':
    main()
