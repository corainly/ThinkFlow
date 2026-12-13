#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""教材 PDF → 带页标记的 Markdown（第 0 步，原 workbuddy-pdf 的替代）

输出格式与 extract.py / build_knowledge.py 约定一致：
    <!-- Page 1 -->

    每页正文……
    <!-- Page 2 -->

实现用 pypdf，并对中文数学/物理教材常见的 Type1 子集字体打两个兼容补丁
（字体字典里的 /Widths、/Encoding 值是 IndirectObject，pypdf 直接当数字/
字符串用会抛 TypeError）。补丁只作用于本进程，不改 site-packages。

用法：
    python pdf2md.py 课本.pdf -o _work/math/content.md
    python pdf2md.py 课本.pdf -o out.md --headings   # 顺便识别章/节并加标题
"""
import argparse
import re
import sys

from pypdf.generic import IndirectObject


def patch_pypdf():
    """让 IndirectObject 在算术/比较里自动解引用。"""
    get = IndirectObject.get_object
    ops = {
        '__float__': lambda s: float(get(s)),
        '__index__': lambda s: int(get(s)),
        '__truediv__': lambda s, o: get(s) / o,
        '__rtruediv__': lambda s, o: o / get(s),
        '__mul__': lambda s, o: get(s) * o,
        '__rmul__': lambda s, o: o * get(s),
        '__add__': lambda s, o: get(s) + o,
        '__radd__': lambda s, o: o + get(s),
        '__sub__': lambda s, o: get(s) - o,
        '__lt__': lambda s, o: get(s) < o,
        '__le__': lambda s, o: get(s) <= o,
        '__gt__': lambda s, o: get(s) > o,
        '__ge__': lambda s, o: get(s) >= o,
    }
    for name, fn in ops.items():
        setattr(IndirectObject, name, fn)

    # 字体编码表的值也可能是 IndirectObject，拼字符串时会炸
    import pypdf._text_extraction as tx
    from pypdf.generic import encode_pdfdocencoding  # noqa: F401

    def get_text_operands(operands, cm_matrix, tm_matrix, font, orientations):
        t, is_str = '', False
        if tx.orient(tx.mult(tm_matrix, cm_matrix)) in orientations and operands:
            if isinstance(operands[0], str):
                t, is_str = operands[0], True
            else:
                tt = (encode_pdfdocencoding(operands[0])
                      if isinstance(operands[0], str) else operands[0])
                enc = font.encoding
                if isinstance(enc, str):
                    try:
                        t = tt.decode(enc, 'surrogatepass')
                    except Exception:
                        t = tt.decode('charmap', 'surrogatepass')
                else:
                    out = []
                    for x in tt:
                        v = enc.get(x)
                        if isinstance(v, IndirectObject):
                            v = v.get_object()
                        out.append(str(v) if v is not None
                                   else bytes((x,)).decode('latin-1'))
                    t = ''.join(out)
        return (t, is_str)

    tx.get_text_operands = get_text_operands
    import pypdf._text_extraction._text_extractor as te
    te.get_text_operands = get_text_operands


# —— 文本清洗 ——
_PUA = re.compile(r'[\ue000-\uf8ff]')
_FULLWIDTH = {ord(c): ord('0') + i for i, c in enumerate('０１２３４５６７８９')}


def clean_text(s):
    """去私用区字形、全角数字转半角（页码识别依赖半角）、压缩多余空白。"""
    s = _PUA.sub('', s or '')
    s = s.translate(_FULLWIDTH)
    s = s.replace('\u3000', ' ')
    s = re.sub(r'[ \t]+', ' ', s)
    return s.strip()


def extract(pdf_path):
    patch_pypdf()
    from pypdf import PdfReader
    reader = PdfReader(pdf_path)
    pages = []
    for i, pg in enumerate(reader.pages):
        try:
            text = pg.extract_text() or ''
        except Exception as e:                      # 单页失败不拖垮整本
            print('  ! PDF 第 %d 页抽取失败：%s: %s'
                  % (i + 1, type(e).__name__, e), file=sys.stderr)
            text = ''
        pages.append(clean_text(text))
    return pages


CHAPTER_RE = re.compile(r'^第([一二三四五六七八九十]+)章\s*$')
SEC_HEAD_RE = re.compile(r'^(\d{1,2})\s*[.．]\s*(\d{1,2})\s+(\S.{1,32})$')

_CN_NUM = '一二三四五六七八九十'

# 数学教材的斜体拉丁字母在文本层里是「犪 犫 狓 狔」这类生僻字（字体私用映射）。
# 只用于目录标题的美化；正文保持原样，锚点才能和 PDF 文本层对得上。
_GLYPH = {'狓': 'x', '狔': 'y', '犪': 'a', '犫': 'b', '犮': 'c', '犾': 'l',
          '狆': 'p', '狇': 'q', '犃': 'A', '犅': 'B', '犆': 'C',
          'ｓ': 's', 'ｉ': 'i', 'ｎ': 'n', 'Ａ': 'A', 'ａ': 'a', 'ｂ': 'b',
          'ｃ': 'c', 'ｘ': 'x', 'ｙ': 'y', 'ω': 'ω', 'φ': 'φ'}


def _pretty_title(t):
    t = ''.join(_GLYPH.get(ch, ch) for ch in t)
    t = re.sub(r'(?<=[A-Za-z])\s+(?=[A-Za-z])', '', t)   # 「ｓ ｉ ｎ」→「sin」
    return _tidy_title(t)


def _tidy_title(t):
    t = re.sub(r'\s*([、，。：；（）()·])\s*', r'\1', t)
    return re.sub(r'\s+', ' ', t).strip()


def parse_toc(pages):
    """从目录页解析章 / 节及其印刷页码（页码在文本层里被拆成「1 0 3」）。"""
    chapters, sections = [], []
    for p in range(4, min(10, len(pages)) + 1):
        for line in pages[p - 1].splitlines():
            s = line.strip()
            if not s or '…' not in s:
                continue
            s = re.sub(r'(?<=\d)\s+(?=\d)', '', s)        # 「1 0 3」→「103」
            s = re.sub(r'\s*…+\s*$', '', s)
            mc = re.match(r'^第([%s]+)章\s*(.+?)\s+(\d+)$' % _CN_NUM, s)
            if mc:
                chapters.append({'title': _pretty_title(mc.group(2)),
                                 'num': mc.group(1),
                                 'bookPage': int(mc.group(3))})
                continue
            ms = re.match(r'^(\d)\s*[．.]\s*(\d)\s+(.+?)\s+(\d+)$', s)
            if ms:
                sections.append({'ch': ms.group(1), 'sub': ms.group(2),
                                 'title': _pretty_title(ms.group(3)),
                                 'bookPage': int(ms.group(4))})
    return chapters, sections


def find_offset(pages, chapters):
    """章开篇页的 PDF 页码 vs 目录上的印刷页码，取出现最多的差。"""
    if not chapters:
        return None
    pdf_at = {}
    for i, text in enumerate(pages, 1):
        first = next((x.strip() for x in text.splitlines() if x.strip()), '')
        m = CHAPTER_RE.match(first)
        if m:
            pdf_at.setdefault(m.group(1), i)
    diffs = []
    for ch in chapters:
        p = pdf_at.get(ch['num'])
        if p:
            diffs.append(ch['bookPage'] - p)
    if not diffs:
        return None
    return max(set(diffs), key=diffs.count)


def add_headings(pages, toc):
    """按目录把章 / 节标题写成 Markdown 标题，插在对应页开头。

    标题是“外加”的，不改动原文；extract.py 由此得到章节树与页码边界。
    """
    chapters, sections = toc or ([], [])
    offset = find_offset(pages, chapters)
    if offset is None:                      # 没有目录时退回按行首特征识别
        out = []
        for text in pages:
            buff = []
            for line in text.splitlines():
                s = line.strip()
                mc = CHAPTER_RE.match(s)
                ms = SEC_HEAD_RE.match(s)
                if mc:
                    buff.append('# 第%s章' % mc.group(1))
                elif ms and not ms.group(3)[0].isdigit():
                    buff.append('## %s.%s %s' % (ms.group(1), ms.group(2), ms.group(3)))
                else:
                    buff.append(line)
            out.append('\n'.join(buff))
        return out, None

    by_page = {}
    for ch in chapters:
        by_page.setdefault(ch['bookPage'] - offset, []).append(
            ('# 第%s章\n## %s' % (ch['num'], ch['title'])))
    for sec in sections:
        by_page.setdefault(sec['bookPage'] - offset, []).append(
            '## %s.%s %s' % (sec['ch'], sec['sub'], sec['title']))

    out = []
    for i, text in enumerate(pages, 1):
        head = by_page.get(i)
        out.append(('\n'.join(head) + '\n\n' + text) if head else text)
    return out, offset


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('pdf')
    ap.add_argument('-o', '--out', required=True)
    ap.add_argument('--headings', action='store_true',
                    help='识别章/节标题并写成 Markdown 标题')
    args = ap.parse_args()

    pages = extract(args.pdf)
    offset = None
    if args.headings:
        toc = parse_toc(pages)
        print('目录：章 %d，节 %d' % (len(toc[0]), len(toc[1])))
        pages, offset = add_headings(pages, toc)
        if offset is not None:
            print('页码偏移（课本页 - PDF 页）：%+d' % offset)
    chunks = []
    for i, text in enumerate(pages, 1):
        chunks.append('<!-- Page %d -->\n\n%s\n' % (i, text))
    md = '\n'.join(chunks)
    with open(args.out, 'w', encoding='utf-8') as f:
        f.write(md)
    chars = sum(len(x) for x in pages)
    empty = sum(1 for x in pages if len(x.strip()) < 20)
    print('已写出 %s：%d 页，%d 字符，疑似无文字页 %d 页'
          % (args.out, len(pages), chars, empty))


if __name__ == '__main__':
    main()
