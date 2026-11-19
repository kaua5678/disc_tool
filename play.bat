@echo off
chcp 65001 >nul
rem ===========================================================
rem  disc_tool one-click launcher (direct entry)
rem
rem  IMPORTANT - keep this file ASCII-only ABOVE the chcp line.
rem  cmd parses a .bat with the system ANSI codepage (GBK/936) until
rem  chcp takes effect; a UTF-8 Chinese byte pair can swallow the
rem  0x0A of CRLF, glue the next rem line on, and cmd then tries to
rem  execute the Chinese text as a command:
rem      'xx' is not recognized as an internal or external command
rem  Comments here are English on purpose. Chinese output only via echo.
rem
rem  Keep CRLF + UTF-8 without BOM.
rem ===========================================================
cd /d "%~dp0"

set "PY="

if defined DISC_TOOL_PY set "PY=%DISC_TOOL_PY%"
if defined PY goto run

if exist "%~dp0runtime\python.exe" "%~dp0runtime\python.exe" -c "" >nul 2>nul
if not errorlevel 1 if exist "%~dp0runtime\python.exe" set "PY=%~dp0runtime\python.exe"
if defined PY goto run

where python >nul 2>nul
if not errorlevel 1 python -c "" >nul 2>nul
if not errorlevel 1 set "PY=python"
if defined PY goto run

where python3 >nul 2>nul
if not errorlevel 1 python3 -c "" >nul 2>nul
if not errorlevel 1 set "PY=python3"
if defined PY goto run

where py >nul 2>nul
if not errorlevel 1 py -3 -c "" >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if defined PY goto run

for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*" "%ProgramFiles%\Python3*" "%ProgramFiles(x86)%\Python3*" "C:\Python3*") do if exist "%%~fD\python.exe" set "PY=%%~fD\python.exe"
if defined PY goto run

echo.
echo [!] No usable Python found.
echo     Install Python 3.10+ with "Add to PATH", or run first:
echo         set DISC_TOOL_PY=D:\path\to\python.exe
echo     Download: https://www.python.org/downloads/
echo.
pause
exit /b 1

:run
echo [*] python: %PY%
rem no args = full run (build + server + client)
rem   play.bat --check       probe only, change nothing
rem   play.bat --no-client   build + server only
rem   play.bat --no-build    skip zig build
%PY% launch.py %*

echo.
echo [i] Done.  The game server, if started by this script, keeps running.
echo     Stop it: powershell -NoProfile -File "%~dp0..\zzz_server.ps1" stop
pause
