#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
教材结构抽取器（通用）
------------------------------------------------------------
输入：由 pdf 抽取得到的 Markdown（含 <!-- Page N --> 页标记）
输出：book.json —— 逐页信息、PDF页码↔课本页码映射、章节树

用法：
    python extract.py content.md -o book.json
    python extract.py content.md -o book.json --title "物理 必修 第一册" --subject 物理

设计要点：
1) 印刷页码识别：扫描每页前 3 行 / 后 2 行中的“页眉页脚”数字，
   兼容人教版常见形态：
       12 高中物理必修第一册
       第一章 运动的描述 13
       序言 7 / 课题研究 117 / 学生实验 121 / 索引 125 / 后记 127
2) 偏移求解：对全部页码候选用“常量偏移”投票，取票数最高者；
   逐页写回 book 页码，落不进合理区间的标 null 并标注 label。
3) 章节树：识别「第X章」开篇页与「1 质点 参考系」式节标题。
4) 置信度：命中页数 / 有正文页数，低于 0.8 时提示人工校验。
"""
import argparse
import json
import re
import sys
from collections import Counter

PAGE_RE = re.compile(r'<!--\s*Page\s+(\d+)\s*-->')
HEADING_RE = re.compile(r'^#{1,4}\s*(.+?)\s*$')
CN_NUM = '一二三四五六七八九十'

# 页眉/页脚风格：书中常见“栏目名 + 页码”或“页码 + 书名”
RUNNING_HEADS = [
    r'^(\d{1,3})\s+[^\d]{2,20}$',                      # 12 高中物理必修第一册
    r'^(第[一二三四五六七八九十]+章[^\d]{0,20})\s+(\d{1,3})\b',  # 第一章 运动的描述 13
    r'^(序言|课题研究|学生实验|索引|后记|目录|致同学们)\s*(\d{1,3})\b',
    r'^[^\d]{2,20}\s+(\d{1,3})$',                      # 运动的描述 13
]
BOOK_WORDS = ('高中', '初中', '必修', '选择性必修', '上册', '下册', '第一册', '第二册')


def split_pages(md):
    parts = PAGE_RE.split(md)
    pages = {}
    for i in range(1, len(parts), 2):
        pages[int(parts[i])] = parts[i + 1]
    return pages


def clean_lines(body):
    out = []
    for line in body.splitlines():
        s = line.strip()
        if not s or s.startswith('<!--'):
            continue
        if '仅供个人学习使用' in s:
            continue
        out.append(s)
    return out


def page_number_candidates(lines):
    """从页首/页尾行中提取可能的印刷页码"""
    cands = []
    probe = lines[:3] + lines[-2:]
    for line in probe:
        for pat in RUNNING_HEADS:
            m = re.search(pat, line)
            if not m:
                continue
            num = None
            if len(m.groups()) == 2:
                num = int(m.group(2))
            else:
                num = int(m.group(1))
            # 过滤：太小的数字多半是插图编号 / “1.” 题号
            if 1 <= num <= 999:
                # 带书名或栏目的命中更可信
                strong = any(w in line for w in BOOK_WORDS) or len(m.groups()) == 2
                cands.append((num, strong))
            break
    return cands


def solve_offset(pages):
    """用“常量偏移”投票求 PDF 页 → 印刷页 的偏移，并给出命中率"""
    votes = Counter()
    with_cand = 0
    matched_pages = set()
    for p, body in pages.items():
        lines = clean_lines(body)
        cands = page_number_candidates(lines) if lines else []
        if cands:
            with_cand += 1
        for num, strong in cands:
            if strong:
                votes[num - p] += 1
    if not votes:
        return 0, 0.0
    offset, _ = votes.most_common(1)[0]
    for p, body in pages.items():
        lines = clean_lines(body)
        for num, strong in page_number_candidates(lines) if lines else []:
            if strong and num - p == offset:
                matched_pages.add(p)
                break
    conf = len(matched_pages) / with_cand if with_cand else 0.0
    return offset, conf


def detect_structure(pages):
    chapters, sections = [], []
    cur_ch = None
    for p in sorted(pages):
        lines = clean_lines(pages[p])
        for idx, line in enumerate(lines):
            m = HEADING_RE.match(line)
            if not m:
                continue
            text = m.group(1).strip()
            # 章开篇：## 第一章 / # 第二章
            mc = re.match(r'^(第[%s]+章)$' % CN_NUM, text)
            if mc:
                title = ''
                # 章名通常在下一行标题里，末尾带章节号
                for nxt in lines[idx + 1: idx + 4]:
                    m2 = HEADING_RE.match(nxt)
                    if m2:
                        title = re.sub(r'\s*\d+\s*$', '', m2.group(1)).strip()
                        break
                cur_ch = {
                    'id': 'ch%d' % (len(chapters) + 1),
                    'title': (mc.group(1) + ' ' + title).strip(),
                    'pdfPage': p,
                }
                chapters.append(cur_ch)
                continue
            # 节标题：1 质点 参考系 / 3 位置变化快慢的描述——速度
            # 也支持数学教材的「N.M 标题」（1.1 集合的概念）：
            # 取小数点后那一位做节号，id 仍是 chN-sM，与单数字教材一致。
            mm = re.match(r'^(\d{1,2})\s*[.．]\s*(\d{1,2})\s+(.{2,40})$', text)
            if mm and cur_ch:
                title = mm.group(3).strip()
                if not (title.endswith('。') or len(title) < 2):
                    sections.append({
                        'id': '%s-s%s' % (cur_ch['id'], mm.group(2)),
                        'chapterId': cur_ch['id'],
                        'num': int(mm.group(2)),
                        'title': '%s.%s %s' % (mm.group(1), mm.group(2), title),
                        'pdfPage': p,
                    })
                continue
            ms = re.match(r'^(\d{1,2})[\s.、]+(\S.{1,40})$', text)
            if ms and not re.match(r'^\d+\.\s', text) and '（' not in text[:4]:
                num, title = ms.group(1), ms.group(2).strip()
                if title.endswith('。') or len(title) < 2:
                    continue
                ch_id = cur_ch['id'] if cur_ch else 'ch0'
                sections.append({
                    'id': '%s-s%s' % (ch_id, num),
                    'chapterId': ch_id,
                    'num': int(num),
                    'title': '%s %s' % (num, title),
                    'pdfPage': p,
                })
    return chapters, sections


def build(md, meta, offset_override=None):
    pages = split_pages(md)
    offset, conf = solve_offset(pages)
    # 有些教材的页脚是图形化数字（文本层里是乱码），投票投不出偏移；
    # 这时用 --offset 显式指定，置信度按 1.0 记。
    if offset_override is not None:
        offset, conf = offset_override, 1.0
    chapters, sections = detect_structure(pages)

    # 正文起始页：第一章开篇页；其之前的封面/目录/序言往往另用页码体系，
    # 不做换算，统一标为“前置页”，避免给出错误页码。
    body_start = min([c['pdfPage'] for c in chapters], default=1)

    page_rows = []
    for p in sorted(pages):
        lines = clean_lines(pages[p])
        book = None
        label = ''
        if p >= body_start:
            guess = p + offset
            if guess >= 1:
                book = guess
        elif p <= 4:
            label = '封面·目录'
        else:
            label = '前置页'
        page_rows.append({
            'pdf': p,
            'book': book,
            'label': label,
            'chars': sum(len(x) for x in lines),
        })

    # 章/节回填课本页码
    for item in chapters + sections:
        row = next((r for r in page_rows if r['pdf'] == item['pdfPage']), None)
        item['bookPage'] = row['book'] if row else None
        item['offsetInPage'] = 0

    return {
        'book': meta,
        'offset': offset,
        'confidence': round(conf, 3),
        'bodyStartPdfPage': body_start,
        'pageCount': len(pages),
        'pages': page_rows,
        'chapters': chapters,
        'sections': sections,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('md')
    ap.add_argument('-o', '--out', default='book.json')
    ap.add_argument('--title', default='')
    ap.add_argument('--subject', default='')
    ap.add_argument('--publisher', default='')
    ap.add_argument('--offset', type=int, default=None,
                    help='页脚页码无法识别时，直接用这个偏移（课本页 = PDF 页 + offset）')
    args = ap.parse_args()

    with open(args.md, encoding='utf-8') as f:
        md = f.read()
    meta = {
        'title': args.title,
        'subject': args.subject,
        'publisher': args.publisher,
    }
    data = build(md, meta, offset_override=args.offset)
    with open(args.out, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)

    print('页数: %d  偏移: %+d  置信度: %.2f' % (
        data['pageCount'], data['offset'], data['confidence']))
    print('章: %d  节: %d' % (len(data['chapters']), len(data['sections'])))
    for ch in data['chapters']:
        print('  %-28s pdf %3d / 课本 %s' % (ch['title'], ch['pdfPage'], ch['bookPage']))
    if data['confidence'] < 0.8:
        print('⚠ 置信度偏低，请人工核对页码映射', file=sys.stderr)


if __name__ == '__main__':
    main()
