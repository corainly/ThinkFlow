# -*- coding: utf-8 -*-
"""体检：找出定义文本可疑（表格/数字/空白/跟标题无关）的知识点。"""
import io
import json
import re
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
PATH = sys.argv[1] if len(sys.argv) > 1 else '../知识库/math-1.json'
d = json.load(open(PATH, encoding='utf-8'))

CJK = re.compile(r'[\u4e00-\u9fff]')


def cjk_ratio(s):
    if not s:
        return 0
    return len(CJK.findall(s)) / max(1, len(s))


sus = []
for p in d['points']:
    t = p.get('defText') or ''
    score = 0
    why = []
    if len(t) < 12:
        score += 2
        why.append('过短')
    if cjk_ratio(t) < 0.35:
        score += 2
        why.append('中文占比低')
    if re.search(r'\d{3,}', t):
        score += 1
        why.append('长数字串')
    if t.count('．') > 6 or t.count('，') > 8:
        score += 1
        why.append('长句')
    if '…' in t or 'NÅO' in t:
        score += 2
        why.append('残留')
    title = re.sub(r'[（(].*?[)）]', '', p['title'])
    if title and len(title) >= 2 and title not in t and title not in (p.get('quote') or ''):
        score += 1
        why.append('标题未出现')
    if score >= 2:
        sus.append((score, p['id'], p['title'], p['pdfPage'], p['bookPage'], '、'.join(why), t))

sus.sort(key=lambda x: -x[0])
print('可疑 %d 条 / 共 %d 条' % (len(sus), len(d['points'])))
for s in sus:
    print('\n[%d分] %s %s  PDF %s / 课本 %s  (%s)' % (s[0], s[1], s[2], s[3], s[4], s[5]))
    print('   ', s[6][:220])
