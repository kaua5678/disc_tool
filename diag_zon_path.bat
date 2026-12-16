@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0diag_zon_path.ps1" %*
set "rc=%errorlevel%"
if not "%rc%"=="0" echo Diagnostic failed with exit code %rc%.
pause
exit /b %rc%
