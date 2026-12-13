@echo off
chcp 65001 >nul
cd /d "%~dp0"
title QiSi ThinkFlow Web
rem 启思 ThinkFlow 网页版启动器
rem - 首次运行会建一个项目内 .venv，并自动安装可选依赖（符号验算等）
rem - 公式渲染（KaTeX）与课本（PDF.js）资源随项目一起分发，无需联网安装
rem - 想跳过自动安装：set THINKFLOW_SKIP_INSTALL=1
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

set "PY="
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if defined PY goto run

rem ---- 找一个可用的系统 Python ----
where py >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if defined PY goto have_python
where python >nul 2>nul
if not errorlevel 1 set "PY=python"
if not defined PY goto nopython

:have_python
%PY% -c "import sys;raise SystemExit(0 if sys.version_info>=(3,8) else 1)"
if errorlevel 1 goto badver

if defined THINKFLOW_SKIP_INSTALL goto run

rem ---- 首次运行：建 .venv 并安装可选依赖（失败不阻断核心功能）----
echo [setup] 正在创建 .venv 并安装可选依赖（首次运行需要联网，失败不影响核心功能）...
%PY% -m venv .venv
if not exist ".venv\Scripts\python.exe" goto run
set "PY=.venv\Scripts\python.exe"
%PY% -m pip install --disable-pip-version-check --no-input -q -r requirements.txt
if errorlevel 1 echo [warn] 可选依赖安装失败（离线或版本不匹配），核心功能仍可用。

:run
%PY% -c "import sys;raise SystemExit(0 if sys.version_info>=(3,8) else 1)"
if errorlevel 1 goto badver
%PY% webapp.py
goto end

:nopython
echo [ERROR] 未找到 Python。请先安装 Python 3.8 或更高版本：
echo         https://www.python.org/downloads/
goto end

:badver
echo [ERROR] 需要 Python 3.8 或更高版本，当前版本：
%PY% -V

:end
pause
