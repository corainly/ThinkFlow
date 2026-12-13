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
    t = t.replace('书书书', '')          # 页首装饰字
    t = norm(t)
    # pypdf 抽出来的页脚是一串乱码（「4 0 1 NÅO...」），从第一个标记处整段截掉，
    # 否则句末截取会把页脚当正文，"课本定义"里就冒出 NÅO... 这种垃圾
    t = re.split(r'NÅO|g\*~|_Sæ', t)[0]
    # 字体编码漏出来的 /G21/G3D 串与嵌套控制字符
    t = re.sub(r'(?:/[A-Z0-9$*]{1,4}){1,}', '', t)
    t = ''.join(ch for ch in t if ord(ch) >= 32 and not 0xE000 <= ord(ch) <= 0xF8FF)
    t = re.sub(r'^\d{1,3}高中物理必修第一册', '', t)
    # 页眉里的页码直接删掉太危险：数学书页眉没有页码，旧正则会一路吞到
    # 正文里的第一个数字（「（2）」「cosx＋1」），把公式和编号切坏。
    # 交给 tidy() 按「章/节标题」剥前缀，页码留在页首由截句边界自然避开。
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
    t = re.sub(r'^[^一-鿿]*图\d+(?:[．.]\d+)*-?\d*', '', t)
    t = re.sub(r'^图\d+(\.\d+)*-?\d*', '', t)
    t = re.sub(r'^表\d+', '', t)
    t = re.sub(r'^[．.，、；：;]+', '', t)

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


_MATH_GLYPH = {
    '狓': 'x', '狔': 'y', '狕': 'z', '犪': 'a', '犫': 'b', '犮': 'c', '犱': 'd',
    '犲': 'e', '犳': 'f', '犵': 'g', '犺': 'h', '犻': 'i', '犼': 'j', '犽': 'k',
    '犾': 'l', '犿': 'm', '狀': 'n', '狅': 'o', '狆': 'p', '狇': 'q', '狉': 'r',
    '狊': 's', '狋': 't', '狌': 'u', '狏': 'v', '狑': 'w', '犃': 'A', '犅': 'B',
    '犆': 'C', '犇': 'D', '犈': 'E', '犉': 'F', '犌': 'G', '犎': 'H', '犐': 'I',
    '犑': 'J', '犓': 'K', '犔': 'L', '犕': 'M', '犖': 'N', '犗': 'O', '犘': 'P',
    '犙': 'Q', '犚': 'R', '犛': 'S', '犜': 'T', '犝': 'U', '犞': 'V', '犠': 'W',
    '犡': 'X', '犢': 'Y', '犣': 'Z', '槡': '√',
}


_DISPLAY_DROP = set("烅烄烆烇")   # 分段函数大括号在 PDF 文本层拆成的部件字


def pretty_text(s):
    """把 PDF 文本层里的数学斜体字形换成正常字母，只用于展示（不改原文，高亮仍用原串）。"""
    out = []
    for ch in str(s or ''):
        if ch in _DISPLAY_DROP:
            continue
        if ch in _MATH_GLYPH:
            out.append(_MATH_GLYPH[ch])
            continue
        o = ord(ch)
        # 全角字母/数字 → 半角；中文标点保持全角
        if 0xFF10 <= o <= 0xFF19 or 0xFF21 <= o <= 0xFF3A or 0xFF41 <= o <= 0xFF5A:
            out.append(chr(o - 0xFEE0))
        else:
            out.append(ch)
    t = ''.join(out)
    return re.sub(r'(?<=[A-Za-z])\s+(?=[A-Za-z])', '', t)


# 数学教材的图形/表格在 PDF 文本层里是「图2．31」「表5．42」后面直接跟一串
# 坐标/表头字符，自动截句会把它们一起圈进高亮。这里在句子上再收一刀：
# 只保留定义本身，避免高亮框罩住半页图和表。
_MATH_GLYPHS = set(_MATH_GLYPH)

_DEF_CUE = re.compile(
    r"一般地|我们规定|规定|如果|设|对于|性质|公式|定理|定义|"
    r"曲线|这就是说|于是|从而|要证|如图|这时")
_JUNK_START = ("图", "表", "项", "目", "图象")
_FIG_TAG = re.compile(r"(?:图|表)\d+(?:[．.]\d+)?")


def _is_cn(ch):
    """真正的汉字（数学斜体字形 犪/狀/槡 也在 CJK 区，必须排除）。"""
    return "\u4e00" <= ch <= "\u9fff" and ch not in _MATH_GLYPHS


def trim_span(txt, anchor=""):
    """收窄自动截句：去掉图注/表格前缀、页脚数字和下一道例题。"""
    t = str(txt or "").strip()
    if not t:
        return t

    # 1) 例题/练习之后的内容不属于定义
    m = re.search(r"例\d+|练习|习题", t)
    if m and m.start() > 4:
        t = t[:m.start()]

    # 1b) 页内图注插进定义中间（「记作A B图1．21A B（或B A）」）：
    #     若图号紧跟在锚点后 30 字内、且不是「（图…）」「如图」「见表」这类
    #     正常引用，就在图号处收尾，别把图上的标签一起圈进高亮。
    a_at0 = t.find(anchor) if anchor else -1
    if a_at0 >= 0:
        fm = _FIG_TAG.search(t, a_at0)
        if fm:
            pre = t[max(0, fm.start() - 3):fm.start()]
            if not re.search(r"[（(如见入]|表$", pre):
                t = t[:fm.start()]

    # 1c) 节号/编号粘在句首（「51两角差的余弦公式…」「4 20静摩擦力…」）
    t = re.sub(r'^[;；:：,，、.．\d]+', '', t)   # 开头残留的编号/标点
    t = re.sub(r"^\d{1,3}(?:[．.]\d{1,3})*(?=[\u4e00-\u9fff])", "", t)

    # 2) 最后一个图表编号之前的图注/表头串不要；只保留编号之后的内容
    last = None
    anchor_at = t.find(anchor) if anchor else -1
    for m in _FIG_TAG.finditer(t):
        if anchor_at >= 0 and m.start() > anchor_at:
            break
        last = m
    if last:
        t = t[last.end():]
    elif "项目" in t and anchor_at > 0 and t.find("项目") < anchor_at:
        # 表格版定义：项目 | 0<a<1 | a>1 | 图象 | 定义域 | 值域 | 性质…
        t = t[t.find("项目") + 2:]
        i = t.find("性质")
        if 0 <= i < (t.find(anchor) if anchor in t else len(t)):
            t = t[i:]

    # 3) 开头若仍是公式/图形碎片，跳到第一个定义提示词；
    #    落点必须在锚点之前留出上下文，且整句至少有 8 个汉字（否则会切成
    #    「函数称为分段函数．」这种没有主语的残句）。
    lead_cn = sum(1 for c in t[:18] if _is_cn(c))
    if lead_cn < 5:
        a_at = t.find(anchor) if anchor else -1
        picked = None
        for m in _DEF_CUE.finditer(t):
            if a_at >= 0 and m.start() > a_at - 8:
                break
            cand = t[m.start():]
            if sum(1 for c in cand if _is_cn(c)) >= 8:
                picked = cand
                break
        if picked:
            t = picked
        else:
            # 没有强定义提示词时，取第一个「真汉字 + 紧随中文」的位置；
            # 这样「像例5中 y=… 这样的函数称为分段函数」会保留“像”，
            # 而「（2）f(x)=1 … 我们在初中…」会从“我们”起。
            for idx, ch in enumerate(t):
                if not _is_cn(ch) or ch in _JUNK_START:
                    continue
                if any(_is_cn(x) for x in t[idx + 1:idx + 4]) \
                        and sum(1 for c in t[idx:] if _is_cn(c)) >= 8:
                    t = t[idx:]
                    break

    # 4) 表格属性行「性质（1）…（2）…」：保留第一条属性，去掉列拼接
    if t.startswith("性质（"):
        t = t[2:]
        j = t.find("（2）")
        if j > 8 and "．" not in t[:j]:
            t = t[:j]

    # 5) 句末页脚页码（「…角叫做负角．861」）
    t = re.sub(r"([．。])\d{2,4}$", r"\1", t)
    return t.strip("，,、；;:： ")


def sentence_span(flow, anchor):
    """在连续页文本中，把锚点扩展为完整的一句话（课本原文）"""
    a = norm(anchor)
    i = flow.find(a)
    if i < 0:
        return ''
    # 句边界：数学教材用全角「．」作句号，但它也是小数点（1．41）。
    # 先把「数字．数字」的小数点遮起来，剩下的「．」一律按句号处理，
    # 否则「x∈A．17世纪……」这种句号后接数字的句子会被当成小数点吞掉。
    masked = re.sub(r'(?<=\d)．(?=\d)', '\u0001', flow)
    i = masked.find(a)
    if i < 0:
        return ''
    _END = r'[。！？；．]'
    left = 0
    for m in re.finditer(_END, masked[:i]):
        left = m.end()
    right = len(flow)
    m = re.search(_END, masked[i:])
    if m:
        right = i + m.end()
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
        if src == 'auto':
            txt = trim_span(txt, p['anchor'])
        p['textbookSource'] = src
        # 展示用定义：手写引用若能在原文中逐字命中则用它（下标更规范），否则用自动截取的原文
        p['defText'] = pretty_text(p.get('quote', '') if src == 'quote' else txt)
        p['displayText'] = pretty_text(txt)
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
