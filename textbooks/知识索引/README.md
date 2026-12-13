# 教材知识索引（通用）

给教材 PDF 建一套「检索知识点 → 跳到课本对应页 → 原文高亮 → 显示解析」的本地工具。
当前已收录两本：

- **人教版《普通高中教科书·物理 必修 第一册》**，4 章 19 节、107 个知识点
- **人教版《普通高中教科书·数学（A版）必修 第一册》**，5 章 24 节、130 个知识点

顶部品牌栏的「课本」下拉框可随时切换，选择会记住；也可以用 `?book=math-1` 直接指定课本。

## 启动

双击 `启动知识索引.bat`，浏览器会自动打开 `http://127.0.0.1:8770/index.html`。

> 不要直接双击 `index.html`：浏览器在 `file://` 下会拦截数据文件与 PDF 的读取。
> 也可以用命令行：`python serve.py`（`--port 8771` 换端口，`--no-open` 不自动开浏览器）。

## 界面功能

| 区域 | 能力 |
|---|---|
| 课本切换 | 顶部下拉框在多本教材间切换；换书后目录、检索、页码映射整体重建 |
| 顶部检索 | 支持知识点名、别名、关键词，`Ctrl+K` 聚焦，↑↓ 选择、回车直达 |
| 左栏目录 | 章 → 节 → 知识点三级；可单独展开/收起；`目录` 按钮可整体隐藏 |
| 中间课本 | 直接渲染原始 PDF（PDF.js），**不是截图**；滚轮平滑缩放（以光标为中心）、按住拖拽平移、双击切「适页/适宽」、`←/→` 翻页 |
| 右栏解析 | 课本定义（原文）+ 公式 + 要点 + 易错 + 解读 + 课本定位 + 考查方式；`解析` 按钮可隐藏 |

页码显示规则：**课本 P.x**（书页右下角印刷页码）与 **PDF 第 y 页**同时给出。
本册满足 `课本页 = PDF 页 − 5`（正文第 1 页对应 PDF 第 6 页），封面/目录/序言等前置页不参与编号。

缩放与拖拽的机制：滚轮时**立即按比例缩放并保持光标下的点不动**（这一帧是位图拉伸，跟手无延迟），
停手约 0.3 秒后再按新比例重绘成清晰位图，滚动位置保持不变；因此连续滚轮不会一顿一顿。
拖拽是直接滚动容器，只有当页面放大到超出可视区域时才有可移动余量。

## 目录结构

```
知识索引/
├── index.html            页面骨架
├── style.css             样式（与主站同一套缓动/配色令牌）
├── app.js                PDF 渲染、检索、跳转、高亮、缩放拖拽
├── 知识库/               ★ 数据目录
│   ├── index.json        课本清单（标题/学科/文件/点数，顶部选择器据此生成）
│   ├── physics-1.json    物理书（书信息 + 页码映射 + 章节树 + 知识点）
│   └── math-1.json       数学书（同上）
├── books/*.pdf           新收录课本的 PDF（/_pdf/ 优先从这里取）
├── knowledge.json        旧版单书数据，仅作兼容兜底
├── serve.py              本地静态服务（支持 Range，PDF 可缓存）
├── 启动知识索引.bat
├── vendor/pdfjs/         PDF.js 3.11.174 + cmaps + 标准字体（离线可用）
├── 数据/points/*.json       物理书分章知识点源文件
├── 数据/points-math/*.json  数学书分章知识点源文件
└── 工具/
    ├── pdf2md.py         PDF → 带页标记 Markdown（并按目录识别章/节）
    ├── extract.py        Markdown → 逐页信息、页码映射、章节树
    ├── assemble_points.py 按锚点定位真实页码，生成 points/*.json
    ├── build_knowledge.py 合并 + 校验 + 生成 知识库/<id>.json
    └── _work/<书名>/      中间产物（content.md、book.json、源稿）
```

## 数据规格（知识库/&lt;id&gt;.json）

```jsonc
{
  "book": { "title": "...", "pdfRelative": "../xxx.pdf" },
  "offset": -5,                 // 课本页 = PDF 页 + offset
  "pageMap": [{ "pdf": 17, "book": 12, "label": "" }],
  "chapters": [{ "id": "ch1", "title": "第一章 ...", "pdfPage": 15, "bookPage": 10,
                 "sections": [{ "id": "ch1-s1", "title": "1 质点 参考系", "pdfPage": 16 }] }],
  "points": [{
    "id": "1-1-1", "chapter": "ch1", "section": "ch1-s1",
    "title": "质点", "aliases": ["理想化模型"],
    "pdfPage": 17, "bookPage": 12,
    "location": "第12页「物体和质点」第3段",
    "anchor": "叫作质点",              // 页面内的稳定锚点（校验用）
    "quote": "……",                    // 定义原文（可核验时优先展示）
    "textbookText": "……",             // 自动截取的整句原文，也是高亮范围
    "defText": "……",                  // 面板「课本定义」实际展示的文本
    "definition": "……",              // 解读（我的话）
    "formula": "……",
    "keyPoints": ["…"], "pitfalls": ["…"], "exam": "…",
    "tags": ["概念"]
  }]
}
```

## 新增一本教材（5 步，已脚本化）

```bash
# 0) PDF → 带 <!-- Page N --> 标记的 Markdown，并按目录写入章/节标题
python 工具/pdf2md.py 你的课本.pdf -o 工具/_work/新书/content.md --headings
#    页脚页码是图形化数字、识别不出偏移时，下一步加 --offset（pdf2md 会打印它算出的值）

# 1) 抽取结构：逐页信息、页码映射、章节树
python 工具/extract.py 工具/_work/新书/content.md -o 工具/_work/新书/book.json        --title "教材名" --subject 学科 --publisher 出版社 [--offset -7]

# 2) 写知识点源稿：只写「小节 + 标题 + 锚点 + 释义」，页码不用手填
python 工具/assemble_points.py --book 工具/_work/新书/book.json        --md 工具/_work/新书/content.md        --src 工具/_work/新书/points_src --out 数据/points-新书

# 3) 合并 + 校验（页码一致性 / 章节归属 / 锚点命中 / 原文可定位）
python 工具/build_knowledge.py --book 工具/_work/新书/book.json        --points 数据/points-新书 --md 工具/_work/新书/content.md        -o 知识库/新书.json --pdf-rel "../books/你的课本.pdf"

# 4) 把 PDF 放进 books/，在 知识库/index.json 的 books 里加一行 → 顶部选择器自动出现
```

`assemble_points.py` 会打印未命中的锚点，并给出全书范围内的候选页；按提示改源稿再跑一次即可。

校验不通过时脚本会逐条列出问题（锚点未命中 / 页码不符 / 超出小节范围），按提示修 JSON 再跑一次即可。
`extract.py` 对页眉页脚式页码（`12 高中物理必修第一册`、`第一章 运动的描述 13`、`序言 7`）做了兼容，
前置页（封面/目录/序言）统一不编号，避免给出错误页码。

## 已知限制

- 首次打开要把约 13 MB 的原始 PDF 读进内存，之后走浏览器缓存；扫描版 PDF 无法取文字，高亮会失效（需先 OCR）。
- 公式在 PDF 文本层里可能是「分母在前」的乱序（如 `x＝21（v0＋v）t`），这是排版拆字所致；面板同时给出规范公式对照。
- 教材版权归原出版社，本目录仅用于个人学习检索。
