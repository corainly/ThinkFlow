@echo off
chcp 65001 >nul
cd /d "%~dp0"
title QiSi ThinkFlow Web
rem ThinkFlow requires Python 3.8+; force UTF-8 stdio so Chinese output is readable.
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

set "PY="
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if defined PY goto run

where py >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if defined PY goto run

where python >nul 2>nul
if not errorlevel 1 set "PY=python"
if not defined PY goto nopython

:run
%PY% -c "import sys;raise SystemExit(0 if sys.version_info>=(3,8) else 1)"
if errorlevel 1 goto badver
%PY% webapp.py
goto end

:nopython
echo [ERROR] Python not found. Please install Python 3.8 or newer first.
echo         https://www.python.org/downloads/
goto end

:badver
echo [ERROR] Python 3.8 or newer is required, current version:
%PY% -V

:end
pause
