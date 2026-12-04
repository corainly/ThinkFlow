#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
知识点装配 + 校验（通用）

把 extract.py 产出的 book.json 与手工/LLM 撰写的 points/*.json 合并为
前端使用的 knowledge.json，并校验：

  1. 页码一致性：bookPage 是否等于 pdfPage + offset
  2. 章节归属：知识点页码是否落在所属小节范围内
  3. 锚点命中：anchor 是否真的出现在该页文本中（用于前端高亮）
  4. 唯一性：id 不重复；章节/小节引用存在

用法：
  python build_knowledge.py --book _work/book.json --points ../数据/points \
        --md _work/content.md -o ../knowledge.json \
        --pdf-rel "../普通高中教科书·物理必修 第一册-2.pdf"

校验失败只告警、不阻断，最终以报告形式打印，便于逐条修正。
"""
import argparse
import glob
import json
import os
import re
import sys

PAGE_RE = re.compile(r'<!--\s*Page\s+(\d+)\s*-->')


def load_pages_text(md):
    parts = PAGE_RE.split(md)
    return {int(parts[i]): parts[i + 1] for i in range(1, len(parts), 2)}


def norm(s):
    """去掉空白与不可见字符，便于跨行/跨文本块匹配"""
    return re.sub(r'[\s\u00a0\u2003]+', '', s)


def clean_page_text(raw):
    """把 PDF 页文本合并成连续文本（中文换行不代表停顿），去掉页眉页脚"""
    t = raw.replace('仅供个人学习使用，未经授权不得另做他用', ' ')
    t = norm(t)
    t = re.sub(r'^\d{1,3}高中物理必修第一册', '', t)
    t = re.sub(r'^(第[一二三四五六七八九十]+章[^\d]{0,14})\d{1,3}', r'\1', t)
    return t


def tidy(txt, chapters, sections=None):
    """清掉串入的页眉、栏目名、例题标记等。

    PDF 文本层里，上一行的小节标题常被并到句子开头（「1 重力与弹力力是一个
    物体……」「## 3 位置变化快慢的描述……」）。这类前缀在 PDF 文本层里的
    字符顺序与呈现不一致，必须剥掉，否则整句高亮永远对不上。
    """
    t = txt
    # Markdown 标题残留（如「## 1 重力与弹力」）
    t = re.sub(r'^#{1,6}\s*', '', t)
    t = re.sub(r'^\d+(\.\d+)*\s+(?=[^\s])', '', t)
    t = re.sub(r'^【[^】]{1,8}】', '', t)
    t = re.sub(r'^图\d+(\.\d+)*-?\d*', '', t)

    # 收集所有章/节标题（规范化为无空格），长的优先，避免短标题误伤
    titles = []
    for c in chapters:
        titles.append(norm(c['title']))
    for s in (sections or []):
        titles.append(norm(s.get('title', '')))
    for c in chapters:
        for s in (c.get('sections') or []):
            titles.append(norm(s.get('title', '')))
    titles = sorted({x for x in titles if len(x) >= 2}, key=len, reverse=True)

    # 反复剥：可能出现「第三章相互作用——力##1重力与弹力力是……」这种叠加，
    # 因此每一轮都要重新去掉 Markdown 标题符号，再做标题匹配。
    # 注意：不能无条件去掉开头的数字，否则「1960年第11届……」这类正文会被切坏；
    # 只有在「编号+标题」确实命中某个小节名时才剥。
    for _ in range(4):
        before = t
        t = re.sub(r'^#{1,6}\s*', '', t)
        for ti in titles:
            m = re.match(re.escape(ti), t) or re.match(r'\d+(?:\.\d+)*' + re.escape(ti), t)
            if m:
                t = t[m.end():]
                break
        if t == before:
            break

    t = re.sub(r'(第[一二三四五六七八九十]+章[^\d]{0,14})$', '', t)
    return t.strip('，、；: #')


def sentence_span(flow, anchor):
    """在连续页文本中，把锚点扩展为完整的一句话（课本原文）"""
    a = norm(anchor)
    i = flow.find(a)
    if i < 0:
        return ''
    left = 0
    for ch in '。！？；':
        j = flow.rfind(ch, 0, i)
        if j >= 0:
            left = max(left, j + 1)
    right = len(flow)
    for ch in '。！？':
        j = flow.find(ch, i)
        if j >= 0:
            right = min(right, j + 1)
    txt = flow[left:right]
    # 过长时收缩到锚点附近的逗号/分号
    if len(txt) > 190:
        s = txt.find(a)
        cut = txt.rfind('，', 0, s + len(a))
        if cut > 10:
            txt = txt[max(0, txt.rfind('。', 0, cut) + 1):]
        if len(txt) > 190:
            txt = txt[:190]
    return txt.strip('，、；:')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--book', required=True)
    ap.add_argument('--points', required=True)
    ap.add_argument('--md', required=True)
    ap.add_argument('-o', '--out', required=True)
    ap.add_argument('--pdf-rel', default='')
    args = ap.parse_args()

    book = json.load(open(args.book, encoding='utf-8'))
    pages_text = load_pages_text(open(args.md, encoding='utf-8').read())

    points = []
    for f in sorted(glob.glob(os.path.join(args.points, '*.json'))):
        raw = json.load(open(f, encoding='utf-8'))
        for p in raw:
            p['_file'] = os.path.basename(f)
            points.append(p)

    # ---------- 校验 ----------
    problems = []
    ids = set()
    for p in points:
        if p['id'] in ids:
            problems.append('[重复 id] %s' % p['id'])
        ids.add(p['id'])

        pdf = p['pdfPage']
        if pdf not in pages_text:
            problems.append('[页码越界] %s pdf=%s' % (p['id'], pdf))
            continue
        body = norm(pages_text[pdf])
        if norm(p['anchor']) not in body:
            problems.append('[锚点未命中] %s p.%s 「%s」' % (
                p['id'], p['bookPage'], p['anchor']))
        # 由锚点自动扩展出完整句子，作为「课本定义原文」与高亮范围
        flow = clean_page_text(pages_text[pdf])
        q = norm(p.get('quote', ''))
        # 允许手写引用以句号结尾，而原文该处紧跟公式（PDF 文本层里公式顺序常错乱），
        # 此时去掉句末标点再匹配，避免退化成自动截句、把乱序公式一起圈进来。
        q_np = q.rstrip('。．.')
        if q and len(q) >= 8 and q in flow and '…' not in q:
            txt, src = q, 'quote'
        elif q_np and len(q_np) >= 8 and q_np in flow and '…' not in q:
            txt, src = q_np, 'quote'
        else:
            txt, src = sentence_span(flow, p['anchor']), 'auto'
        txt = tidy(txt, book['chapters'], book.get('sections'))
        p['textbookSource'] = src
        # 展示用定义：手写引用若能在原文中逐字命中则用它（下标更规范），否则用自动截取的原文
        p['defText'] = (p.get('quote', '') if src == 'quote' else txt)
        if txt and norm(txt) not in flow:
            problems.append('[原文不可定位] %s 「%s」' % (p['id'], txt[:40]))
        if not txt:
            problems.append('[原文抽取失败] %s 「%s」' % (p['id'], p['anchor']))
        elif len(txt) < 8:
            problems.append('[原文过短] %s 「%s」' % (p['id'], txt))
        p['textbookText'] = txt
        if p.get('bookPage') and p['bookPage'] != pdf + book['offset']:
            problems.append('[页码不符] %s 标称课本%s, 实为%s' % (
                p['id'], p['bookPage'], pdf + book['offset']))

    sec_by_id = {s['id']: s for s in book['sections']}
    ch_by_id = {c['id']: c for c in book['chapters']}
    # 章末「复习与提高」在不少教材里不是标准标题，无法由标题识别；
    # 若知识点引用了未登记的小节 id，则自动补一个「章末复习与提高」小节。
    for p in points:
        if p['section'] in sec_by_id:
            continue
        chapter_id = p['chapter']
        if chapter_id not in ch_by_id:
            continue
        same = [x['pdfPage'] for x in points
                if x['section'] == p['section'] and x['chapter'] == chapter_id]
        num = re.sub(r'^%s-s' % re.escape(chapter_id), '', p['section']) or '99'
        sec = {
            'id': p['section'],
            'chapterId': chapter_id,
            'num': int(num) if str(num).isdigit() else 99,
            'title': '章末复习与提高',
            'pdfPage': min(same) if same else p['pdfPage'],
        }
        row = next((r for r in book['pages'] if r['pdf'] == sec['pdfPage']), None)
        sec['bookPage'] = row['book'] if row else None
        sec['offsetInPage'] = 0
        book['sections'].append(sec)
        sec_by_id[sec['id']] = sec
        print('补充小节：%s（pdf %s / 课本 %s）' % (sec['id'], sec['pdfPage'], sec['bookPage']))

    for p in points:
        s = sec_by_id.get(p['section'])
        if not s:
            problems.append('[未知小节] %s -> %s' % (p['id'], p['section']))
            continue
        if p['chapter'] not in ch_by_id:
            problems.append('[未知章] %s -> %s' % (p['id'], p['chapter']))
        lo = s['pdfPage']
        nxt = [x for x in book['sections'] if x['pdfPage'] > lo]
        hi = (min(x['pdfPage'] for x in nxt) - 1) if nxt else book['pageCount']
        if not (lo <= p['pdfPage'] <= hi):
            problems.append('[超小节范围] %s 在第%s节(pdf %s-%s)，知识点在 pdf %s' % (
                p['id'], s['title'], lo, hi, p['pdfPage']))

    # ---------- 组装 ----------
    for c in book['chapters']:
        c['sections'] = [s for s in book['sections'] if s['chapterId'] == c['id']]
        for s in c['sections']:
            s['pointCount'] = sum(1 for p in points if p['section'] == s['id'])
        c['pointCount'] = sum(s['pointCount'] for s in c['sections'])

    meta = dict(book['book'])
    meta['pdfRelative'] = args.pdf_rel
    data = {
        'book': meta,
        'offset': book['offset'],
        'confidence': book['confidence'],
        'pageCount': book['pageCount'],
        'pageMap': book['pages'],
        'chapters': book['chapters'],
        'points': points,
        'stats': {
            'chapters': len(book['chapters']),
            'sections': len(book['sections']),
            'points': len(points),
        },
    }
    with open(args.out, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)

    print('知识点 %d 条，章 %d，节 %d' % (len(points), len(book['chapters']), len(book['sections'])))
    print('页码偏移 %+d，映射置信度 %.2f' % (book['offset'], book['confidence']))
    if problems:
        print('\n需修正 %d 项：' % len(problems))
        for x in problems:
            print('  -', x)
    else:
        print('校验全部通过：页码、章节归属、锚点命中')


if __name__ == '__main__':
    main()
