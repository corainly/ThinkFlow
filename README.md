# 启思 ThinkFlow

<img src="assets/icon-256.png" width="96" align="right" alt="启思">

面向初高中学科的题目求解与学习报告工具。输入一道题目（文本或图片），输出一份结构化报告，包含分步讲解、知识点分析、错题回顾和变式练习。

支持语文、数学、英语、物理、化学、生物、政治、历史、地理九个学科。数学与物理题目的报告会附带图形，如函数坐标图、运动学 v-t 图。

## 功能

- **分级解题路径**：概念题直接讲解，多步推理题分步展开，计算量大的题调用验算工具
- **图片输入**：支持上传、粘贴、拖拽，先识别为文本再进入流程
- **知识点定位**：给出所考知识点、教材页码与原文
- **电子课本（双教材）**：人教版物理必修第一册（107 个知识点）、数学 A 版必修第一册（130 个知识点）；点击知识点跳转到对应页并精确高亮定义原文。物理 PDF 随包，数学 PDF 首次打开时在线下载并缓存
- **错题本**：按学科和知识点两级归类；再次解答同类题时提示历史错题
- **变式练习**：基础、进阶、拓展三级，题目与答案分离
- **公式与排版**：KaTeX 本地渲染数学公式，无 CDN 依赖；报告可导出 PDF / Word
- **离线模式**：未配置模型时使用内置样例数据，可完整走通流程

## 两种运行方式

### 1. 桌面版（Windows，无需安装 Python）

使用 Release 中的 `ThinkFlow-<arch>-setup.exe` 安装，或直接运行单文件 `ThinkFlow.exe`。
后端、Python 运行时、物理教材 PDF、KaTeX/PDF.js 资源都在包内，断网也能用；
数学教材 PDF 体积较大，首次打开数学课本时在线下载并缓存到本机。

### 2. 网页版（源码运行）

需要 Python 3.8 或更高版本；核心功能只用标准库。

```bash
python webapp.py
```

或者双击 `start_web.bat`。启动器会依次尝试 `.venv`、`py -3`、`python`，
**首次运行自动创建项目内 `.venv` 并安装可选依赖**（符号验算等）；离线导致安装失败时
不影响核心功能，公式渲染所需的 KaTeX 已随项目分发。

跳过自动安装：`set THINKFLOW_SKIP_INSTALL=1` 后再运行 `start_web.bat`。

启动后访问 http://127.0.0.1:8765 。

## 依赖与离线资源

| 资源 | 位置 | 说明 |
|---|---|---|
| KaTeX（公式） | `web/vendor/katex/` | 脚本、样式、字体全量本地化；启动时自检，缺失会在页面提示 |
| PDF.js（课本） | `web/vendor/pdfjs/` | 本地副本，支持文本层精确高亮与分片加载 |
| 教材 PDF（物理） | `textbooks/知识索引/books/` | 随仓库与安装包分发，课本页开箱即用 |
| 教材 PDF（数学） | 首次打开时下载 | 26 MB，按 `知识库/index.json` 的 `pdfUrl` 下载到本机缓存（`textbooks_cache/`），不随包分发 |
| 可选 Python 依赖 | `requirements.txt` | 符号验算（sympy）、Word/PPT 文档脚本；缺省时自动降级 |

> 教材 PDF 仅用于随应用分发以支持课本页。物理 PDF 在仓库内；数学 PDF 不随仓库分发，
> 首次打开时从配置的地址下载。若仓库不宜公开分发教材，删除对应 PDF 并在发布说明中
> 提供自行放置方式即可，其余功能不受影响。

## 模型配置

将 `config.example.json` 复制为 `config.json`，填写三个字段：

```json
{
  "base_url": "https://open.bigmodel.cn/api/paas/v4",
  "api_key": "你的 key",
  "model": "glm-4-flash"
}
```

接口需兼容 OpenAI 格式。环境变量 `THINKFLOW_API_KEY`、`THINKFLOW_BASE_URL`、
`THINKFLOW_MODEL` 的优先级高于配置文件。未配置时进入离线模式，界面会标注当前为离线演示。

## 工作流程

```
输入预处理 → 题目理解（可识图）→ 知识分析 → 错题回顾
     ↓
  策略路由  ← 模型判断：直接解 / 分步解 / 工具辅助
     ↓
  求解 → 验算 → 解答审查  ← 模型判断：通过 / 不通过
                    ↓ 不通过
             解答修复 → 重新验算 → 再审（最多两轮）
     ↓ 通过
  举一反三 → 学习报告
```

审查不通过时退回修复；修复后**重新验算再送审**，避免沿用旧验算结果。
两轮后仍不过会强制放行，但报告顶部明确标注“自动审查未通过，仅供参考，请复核”，
并且只声明真正跑过的机器检查（例如本题没有可验算表达式时，不会写“自动验算通过”）。

引擎位于 `agent/workflow/engine.py`，支持条件边、循环、节点访问次数上限与全链路轨迹记录，
运行过程中前端流程图同步更新。未引入 LangGraph 等框架，运行时无第三方依赖。

## 目录

```
agent/       工作流引擎、节点、模型调用、知识库检索、验算与质检
web/         前端（原生 HTML/CSS/JS，无构建步骤；vendor 内含 KaTeX/PDF.js）
textbooks/   教材 PDF 与知识点索引（知识索引/工具 可重建索引）
data/        错题本数据
tests/       单元测试
build/       Wails 桌面壳、PyInstaller 配置与 NSIS 安装脚本
assets/      图标等静态资源
```

## 桌面版打包

单文件版把 Python 后端经 PyInstaller 打包后嵌入 Go 程序，启动时释放到本地缓存再拉起；
资源目录（`web/`、`textbooks/`）一并打入包内；数学教材 PDF 在首次打开时在线下载。

本地打包需要 Go 1.21+、PyInstaller、NSIS（可选，用于生成安装包）：

```
python -m pip install pyinstaller -r requirements.txt
build\build.ps1 -Arch amd64
```

CI 配置在 `.github/workflows/build.yml`：推 `v*` tag 或推送演示分支自动产出 amd64 与 386 的单文件 exe
与 NSIS 安装包，并附上 KaTeX/PDF.js 资源完整性检查；arm64 暂不自动构建。

## 技术构成

| 层 | 技术 | 职责 |
|---|---|---|
| 桌面壳 | Go + Wails v3 | 释放后端、启动进程、创建 WebView2 窗口 |
| 求解引擎 | Python 3.8+，纯标准库 | 图结构工作流、节点、验算/质检、知识库检索 |
| 界面 | 原生 HTML/CSS/JS | 无框架、无构建；KaTeX 与 PDF.js 本地副本 |
| 模型 | OpenAI 兼容接口 | 修改 base_url 即可切换服务商 |
| 打包 | PyInstaller + NSIS + Actions | 单文件 exe 与安装包 |

## 测试

```
python -m unittest discover -s tests -t .
```

覆盖工作流全链路、验算与质检、公式规整/渲染、错题本、教材索引与导出等，共 100 项。

## 已知限制

- **教材覆盖两册**：物理必修第一册、数学 A 版必修第一册；新增教材使用
  `textbooks/知识索引/工具/` 下的脚本重新生成索引
- **数学课本首次打开需联网**：26 MB PDF 从索引里的 `pdfUrl` 下载到本机缓存；
  下载一次后离线可用
- **识图需要视觉模型**：纯文本模型无法识别图片，需使用支持视觉输入的模型
- **PDF 导出依赖本机浏览器**：通过无头 Chrome/Edge 打印；缺少浏览器时不可用
- **离线模式使用样例数据**：仅用于演示流程，不产生真实推理结果

## 许可

MIT，见 [LICENSE](LICENSE)。
