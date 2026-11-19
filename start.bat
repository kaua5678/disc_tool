@echo off
chcp 65001 >nul
rem ===========================================================
rem  disc_tool launcher (Windows)
rem
rem  IMPORTANT - keep this file ASCII-only ABOVE the chcp line.
rem  cmd reads a .bat with the system ANSI codepage (GBK/936 on CN
rem  Windows) UNTIL chcp takes effect. A UTF-8 Chinese byte pair can
rem  swallow the trailing 0x0A of a CRLF, gluing the next "rem" line
rem  onto this one - cmd then tries to run the Chinese as a command
rem  and prints:  'xx' is not recognized as an internal or external
rem  command.  So: chcp FIRST, comments in English, and all Chinese
rem  text below only inside echo lines.
rem
rem  This file must stay CRLF + UTF-8 without BOM.
rem ===========================================================
cd /d "%~dp0"

set "PY="

rem external override wins: set DISC_TOOL_PY=D:\path\to\python.exe
if defined DISC_TOOL_PY set "PY=%DISC_TOOL_PY%"
if defined PY goto run

rem 0) bundled Python (runtime\python.exe = official embeddable zip)
if exist "%~dp0runtime\python.exe" "%~dp0runtime\python.exe" -c "" >nul 2>nul
if not errorlevel 1 if exist "%~dp0runtime\python.exe" set "PY=%~dp0runtime\python.exe"
if defined PY goto run

rem 1) python on PATH - verify it really runs (-c "" rejects the
rem    WindowsApps store alias, which exits 9009 with no output)
where python >nul 2>nul
if not errorlevel 1 python -c "" >nul 2>nul
if not errorlevel 1 set "PY=python"
if defined PY goto run

rem 1b) python3 (also verified)
where python3 >nul 2>nul
if not errorlevel 1 python3 -c "" >nul 2>nul
if not errorlevel 1 set "PY=python3"
if defined PY goto run

rem 2) py launcher fallback
where py >nul 2>nul
if not errorlevel 1 py -3 -c "" >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if defined PY goto run

rem 3) common install dirs
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*" "%ProgramFiles%\Python3*" "%ProgramFiles(x86)%\Python3*" "C:\Python3*") do if exist "%%~fD\python.exe" set "PY=%%~fD\python.exe"
if defined PY goto run

echo.
echo [!] No usable Python found.
echo     Note: python3 may be the WindowsApps store alias, which cannot run scripts.
echo     Install Python 3.10+ with "Add to PATH", or run first:
echo         set DISC_TOOL_PY=D:\path\to\python.exe
echo     Then double-click this file again.  Download: https://www.python.org/downloads/
echo.
pause
exit /b 1

:run
echo [*] python: %PY%
echo.
echo [*] Skip the game part (editor only): set DISC_TOOL_NO_LAUNCH=1
echo.

rem First run: drop a desktop shortcut so the friend never needs this file again.
rem Marked by a local flag file so it only happens once.
if exist "%~dp0.shortcut_created" goto skipicon
%PY% create_shortcut.py
echo created> "%~dp0.shortcut_created"
:skipicon

if defined DISC_TOOL_NO_LAUNCH goto tool

echo [1/2] Start game: build server, run server, launch client...
%PY% launch.py --yes
if errorlevel 1 echo [!] launch.py reported an error (see above); the editor still works.

:tool
echo.
echo [2/2] Start disc editor (browser opens automatically)...
echo [*] Port is auto-incremented if busy.
%PY% server.py

echo.
echo [i] Editor stopped.  The game server, if started, keeps running.
echo     Stop it: powershell -NoProfile -File "%~dp0..\zzz_server.ps1" stop
pause
