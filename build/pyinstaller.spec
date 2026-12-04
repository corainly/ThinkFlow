# -*- mode: python ; coding: utf-8 -*-
# 把 webapp.py 和服务端要读的资源一起冻成单个 exe
import os

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

datas = [
    (os.path.join(ROOT, "web"), "web"),
    (os.path.join(ROOT, "textbooks", "知识索引"), os.path.join("textbooks", "知识索引")),
    (os.path.join(ROOT, "examples"), "examples"),
    (os.path.join(ROOT, "data", "mistakes.json"), "data"),
    (os.path.join(ROOT, "docs", "workflow.svg"), "docs"),
]
datas = [(s, d) for s, d in datas if os.path.exists(s)]

a = Analysis(
    [os.path.join(ROOT, "webapp.py")],
    pathex=[ROOT],
    binaries=[],
    datas=datas,
    hiddenimports=[],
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
