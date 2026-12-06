@echo off
title List-In
cd /d "%~dp0"
echo.
echo   Starting List-In...
echo.
set PY=
where py >nul 2>nul && set PY=py -3
if not defined PY ( where python >nul 2>nul && set PY=python )
if not defined PY goto nopython
if not exist .venv\Scripts\python.exe (
  echo   First start: setting up List-In. This takes a few minutes, only once.
  %PY% -m venv .venv || goto nopython
)
.venv\Scripts\python.exe -m pip install --disable-pip-version-check -q -r requirements.txt
if not exist .venv\.browser-ok (
  .venv\Scripts\python.exe -m playwright install chromium && echo ok> .venv\.browser-ok
)
.venv\Scripts\python.exe app.py
pause
goto :eof
:nopython
echo.
echo   List-In needs Python 3.10 or newer.
echo   Install it from https://www.python.org/downloads/
echo   IMPORTANT: tick "Add python.exe to PATH" in the installer, then double-click this file again.
echo.
pause
