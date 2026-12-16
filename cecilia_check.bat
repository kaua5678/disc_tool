@echo off
REM cecilia server diagnostic. Close ALL servers first, then double-click this file.
REM It starts cecilia.exe once, captures the real output, then stops ONLY that process.
setlocal
set "HERE=%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%HERE%cecilia_check.ps1" %*
echo.
echo Report: "%HERE%diag_report.txt"
pause
