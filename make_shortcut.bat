@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
echo ============================================================
echo   disc tool - create desktop shortcut
echo ============================================================
if exist "runtime\python.exe" goto use_embedded
python -c "" >nul 2>nul
if not errorlevel 1 goto use_python
python3 -c "" >nul 2>nul
if not errorlevel 1 goto use_python3
py -3 -c "" >nul 2>nul
if not errorlevel 1 goto use_py
echo [!] 没找到 Python —— 便携包里应该自带 runtime\python.exe，检查是不是被删了
pause
exit /b 1
:use_embedded
"runtime\python.exe" create_shortcut.py
goto done
:use_python
python create_shortcut.py
goto done
:use_python3
python3 create_shortcut.py
goto done
:use_py
py -3 create_shortcut.py
:done
echo.
echo 桌面 / 开始菜单各有一个「盘子工坊」图标，双击即可（无黑框、无地址栏）。
echo 想删掉：再跑一次 create_shortcut.py --remove（或直接删快捷方式）
pause
