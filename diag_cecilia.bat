@echo off
REM Panzi Gongfang - cecilia server diagnostic (READ ONLY).
REM Double-click to run. It does NOT bind 12401/20501, does NOT touch a running server,
REM does NOT modify saves. Report goes to diag_report.txt next to this file.
setlocal
set "HERE=%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%HERE%diag_cecilia.ps1" %*
echo.
echo Report: "%HERE%diag_report.txt"  (fallback: %TEMP%\diag_report.txt)
pause
