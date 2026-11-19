@echo off
chcp 65001 >nul
rem ===========================================================
rem  create_icon.bat - make the desktop shortcut for THIS machine
rem
rem  Why this exists: a .lnk file stores absolute paths, so it only
rem  works on the machine that created it. Never send a .lnk to a
rem  friend - send the portable zip and let them run this once.
rem
rem  Keep this file ASCII-only above the chcp line (see AGENTS.md).
rem ===========================================================
cd /d "%~dp0"

set "PY="
if exist "%~dp0runtime\pythonw.exe" set "PY=%~dp0runtime\pythonw.exe"
if defined PY goto run
if exist "%~dp0runtime\python.exe" set "PY=%~dp0runtime\python.exe"
if defined PY goto run
where python >nul 2>nul
if not errorlevel 1 python -c "" >nul 2>nul
if not errorlevel 1 set "PY=python"
if defined PY goto run
echo [!] Python not found. Run start.bat first.
pause
exit /b 1

:run
echo [*] Creating desktop shortcut for this machine...
"%PY%" create_shortcut.py
echo.
pause
