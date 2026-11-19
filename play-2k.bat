@echo off
chcp 65001 >nul
rem ===========================================================
rem  play-2k.bat - MY LOCAL one-click launcher (2K + DLSS)
rem
rem  Same as play.bat, but the client is started with MY args:
rem      -screen-width 2560 -screen-height 1200
rem      -screen-fullscreen 0 -use-d3d12
rem  The args live in config.json -> "client_args"; edit them there.
rem
rem  IMPORTANT - keep this file ASCII-only ABOVE the chcp line.
rem  cmd parses .bat with the system ANSI codepage (GBK/936) until
rem  chcp takes effect; a UTF-8 Chinese byte pair can swallow the
rem  0x0A of CRLF and make cmd execute the Chinese text.
rem  Comments are English on purpose. Keep CRLF + UTF-8 without BOM.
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

echo.
echo [!] No usable Python found next to this script.
echo.
pause
exit /b 1

:run
echo [*] python: %PY%
echo [*] launcher: play-2k.bat  (client args come from config.json client_args)
echo.
%PY% launch.py %*

echo.
echo [i] Done. The game server, if started here, keeps running in its own window.
pause
