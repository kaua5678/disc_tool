# -*- coding: utf-8 -*-
"""create_shortcut.py —— 在桌面 / 开始菜单建「盘子工坊」快捷方式。

做完之后，朋友只需要**双击桌面那个图标**：没有黑框、没有命令行、没有浏览器地址栏，
就是一个应用窗口。不用找 start.bat，不用记得端口。

## 为什么用 .lnk 而不是打包成 .exe

打包 exe（PyInstaller / Nuitka）要几十上百 MB，还要处理杀软误报；
而 Windows 快捷方式本来就支持：自定义图标 + 指定解释器 + 隐藏控制台窗口。
对我们这种"本地网页工具"来说，`.lnk → pythonw.exe app.py` 已经完全是原生应用的体验，
而且改代码立刻生效（不用重新打包）。

## 关键细节（都是踩过的坑）

1. **必须用 `pythonw.exe`**：用 `python.exe` 会带一个黑色控制台窗口。
2. **WindowStyle = 7（最小化）** 作为兜底：万一拿不到 pythonw，至少黑框不挡路。
3. **WorkingDirectory 必须是工具目录**：否则 app.py 找不到 config.json / assets。
4. **图标用 .ico**：`.png` 在快捷方式里不显示。图标已由 assets/app.png 生成。
5. 桌面路径**不要写死** `%USERPROFILE%\\Desktop`：OneDrive 重定向 / 中文系统都可能不一样，
   要问 Windows 自己（`SHGetFolderPath` / 注册表 `Desktop`）。

## 用法

    python create_shortcut.py                  # 桌面 + 开始菜单
    python create_shortcut.py --desktop-only
    python create_shortcut.py --remove         # 删掉快捷方式
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP_NAME = "盘子工坊"
APP_PY = ROOT / "app.py"
ICON = ROOT / "assets" / "app.ico"


def desktop_dir() -> Path:
    """当前用户的桌面目录（兼容 OneDrive 重定向）。"""
    # 1) 让 Windows 告诉我们（最准）
    try:
        import ctypes
        from ctypes import wintypes

        CSIDL_DESKTOPDIRECTORY = 0x0010
        buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
        if ctypes.windll.shell32.SHGetFolderPathW(None, CSIDL_DESKTOPDIRECTORY, None, 0, buf) == 0:
            p = Path(buf.value)
            if p.is_dir():
                return p
    except Exception:  # noqa: BLE001
        pass

    # 2) 注册表里的 Desktop（OneDrive 重定向会改这里）
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
        ) as k:
            v, _ = winreg.QueryValueEx(k, "Desktop")
            p = Path(os.path.expandvars(v))
            if p.is_dir():
                return p
    except Exception:  # noqa: BLE001
        pass

    # 3) 兜底
    return Path(os.path.expanduser("~")) / "Desktop"


def start_menu_dir() -> Path:
    p = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    return p


def pythonw() -> Path | None:
    """同一个 Python 安装里的 pythonw.exe（无控制台）。"""
    exe = Path(sys.executable)
    cand = exe.with_name("pythonw.exe")
    if cand.is_file():
        return cand
    # embeddable 包里可能没有 pythonw：退化到 python.exe（配合 WindowStyle=7）
    return None


def make_link(link_path: Path, with_game: bool = False) -> bool:
    """用 PowerShell 的 WScript.Shell 建快捷方式（不依赖 pywin32）。"""
    target = pythonw()
    use_pyw = target is not None
    if not use_pyw:
        target = Path(sys.executable)

    # ★ 2026-11-19：快捷方式**默认不再带 --game**。以前带它等于每次双击都「顺手把游戏拽起来」，
    #   可很多人只想改盘子、游戏走 XXMI 之类的自己的启动器。现在「要不要开游戏」由
    #   config.json 的 launch_game 决定（界面上的「随启动游戏」开关），启动器只负责开窗口。
    #   想恢复老行为：改 config.json 或点界面上的开关；真要强制，才用 --with-game。
    args = f'"{APP_PY}"' + (' --game' if with_game else '')
    icon = str(ICON) if ICON.is_file() else str(target)

    # WindowStyle: 7 = 最小化。没有 pythonw 时靠它把黑框压到任务栏。
    style = 7 if not use_pyw else 1

    ps = f"""
$ErrorActionPreference = 'Stop'
$ws = New-Object -ComObject WScript.Shell
$lnk = $ws.CreateShortcut('{link_path}')
$lnk.TargetPath = '{target}'
$lnk.Arguments = '{args}'
$lnk.WorkingDirectory = '{ROOT}'
$lnk.IconLocation = '{icon},0'
$lnk.Description = '{APP_NAME} - remielle 本地配装工具'
$lnk.WindowStyle = {style}
$lnk.Save()
"""
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True, text=True, timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if r.returncode != 0:
            print(f"[!] 建快捷方式失败：{(r.stderr or '').strip()[:200]}")
            return False
        return link_path.exists()
    except Exception as e:  # noqa: BLE001
        print(f"[!] 建快捷方式异常：{e}")
        return False


def main() -> int:
    ap = argparse.ArgumentParser(description=f"给{APP_NAME}建桌面快捷方式")
    ap.add_argument("--desktop-only", action="store_true")
    ap.add_argument("--start-menu-only", action="store_true")
    ap.add_argument("--remove", action="store_true", help="删除已建的快捷方式")
    ap.add_argument("--with-game", action="store_true",
                    help="快捷方式里写死 --game（老行为：每次双击都顺手起游戏，一般不需要）")
    ap.add_argument("--no-game", action="store_true",
                    help="兼容老参数，等同于默认行为（现在默认就不起游戏）")
    args = ap.parse_args()

    if not APP_PY.is_file():
        print(f"[!] 找不到 {APP_PY}")
        return 1

    targets: list[Path] = []
    if not args.start_menu_only:
        targets.append(desktop_dir() / f"{APP_NAME}.lnk")
    if not args.desktop_only:
        sm = start_menu_dir()
        if sm.is_dir():
            targets.append(sm / f"{APP_NAME}.lnk")

    if args.remove:
        n = 0
        for t in targets:
            if t.exists():
                t.unlink()
                print(f"[*] 已删除 {t}")
                n += 1
        print(f"删除 {n} 个。")
        return 0

    print(f"[*] 工具目录: {ROOT}")
    print(f"[*] pythonw : {pythonw() or '(没有，退化用 python.exe + 最小化窗口)'}")
    print(f"[*] 图标    : {ICON if ICON.is_file() else '(缺，用默认图标)'}")

    okn = 0
    for t in targets:
        if make_link(t, with_game=args.with_game and not args.no_game):
            print(f"[+] {t}")
            okn += 1

    if okn:
        print(f"\n完成：{okn} 个快捷方式。双击桌面上的「{APP_NAME}」即可 —— 无黑框、无地址栏。")
        print("（第一次会初始化独立窗口配置，可能稍慢一两秒）")
        return 0
    print("[!] 一个都没建成。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
