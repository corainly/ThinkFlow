# -*- mode: python ; coding: utf-8 -*-
# 把 webapp.py 和服务端要读的资源一起冻成单个 exe
import os

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

# 教材 PDF 一并在包内：课本页（物理 107 点 / 数学 130 点）开箱即用，
# 不依赖首次启动联网下载。KaTeX（web/vendor/katex）随 web/ 一起打包，
# 公式渲染在离线机器上也能工作。
# 说明：目录型 datas 会递归收集当时目录下的全部文件，所以 agent/data/
# 后续新增的 stage_demo.json 也会自动进包；config.json（含 API Key）
# 不属于任何 datas，绝不会被打进 exe。
datas = [
    (os.path.join(ROOT, "agent", "data"), os.path.join("agent", "data")),
    (os.path.join(ROOT, "web"), "web"),
    (os.path.join(ROOT, "textbooks"), "textbooks"),
    (os.path.join(ROOT, "examples"), "examples"),
    (os.path.join(ROOT, "data", "mistakes.json"), "data"),
    (os.path.join(ROOT, "data", "mistake_images"), os.path.join("data", "mistake_images")),
    (os.path.join(ROOT, "docs", "workflow.svg"), "docs"),
]
datas = [(s, d) for s, d in datas if os.path.exists(s)]

a = Analysis(
    [os.path.join(ROOT, "webapp.py")],
    pathex=[ROOT],
    binaries=[],
    datas=datas,
    hiddenimports=["sympy"],   # 符号验算可选依赖；装上就一并打包，没装则自动跳过
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "unittest", "pydoc", "doctest"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="thinkflow-server",
    debug=False,
    strip=False,
    upx=False,
    console=False,          # 由桌面壳拉起，不需要黑窗
    icon=os.path.join(ROOT, "assets", "icon.ico"),
)
