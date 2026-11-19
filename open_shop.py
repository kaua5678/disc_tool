# -*- coding: utf-8 -*-
"""盘子工坊 · 一键打开

用法：双击桌面上的「盘子工坊」快捷方式（或直接跑本文件）。

逻辑：
  1. 扫 8765..8805 端口，用 /api/health 认领真正的盘子工坊实例（返回里带 remielle）；
  2. 找到 → 直接开浏览器（不重启、不新起实例，避免多实例抢同一存档目录）；
  3. 没找到 → 后台静默启动 server.py（pythonw，无黑窗口），等它就绪再开浏览器。

端口号会由 server.py 自动写回 config.json，所以这里不依赖任何记忆。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG = HERE / "config.json"
HOST = "127.0.0.1"
SCAN = range(8765, 8806)
WAIT_SECONDS = 30


def read_port() -> int:
    try:
        cfg = json.loads(CONFIG.read_text(encoding="utf-8-sig"))
        return int(cfg.get("port") or 8765)
    except Exception:  # noqa: BLE001
        return 8765


def health(port: int) -> dict | None:
    """端口上如果是盘子工坊，返回 /api/health 的 json，否则 None。"""
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/api/health", timeout=0.6) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
        return data if isinstance(data, dict) and "remielle" in data else None
    except Exception:  # noqa: BLE001
        return None


def find_live() -> int | None:
    """先试 config.json 里的端口，再扫一圈。"""
    candidates = [read_port()] + [p for p in SCAN if p != read_port()]
    for port in candidates:
        if health(port) is not None:
            return port
    return None


def spawn_server() -> None:
    """后台静默起 server.py（不弹黑窗口、不随 launcher 退出）。"""
    exe = HERE / "runtime" / "python.exe"
    if exe.exists():
        py = str(exe)
    else:
        pyw = Path(sys.executable).with_name("pythonw.exe")
        py = str(pyw) if pyw.exists() else sys.executable
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(
        [py, "server.py"],
        cwd=str(HERE),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
    )


def main() -> int:
    port = find_live()
    if port is None:
        spawn_server()
        deadline = time.time() + WAIT_SECONDS
        while time.time() < deadline:
            time.sleep(0.5)
            port = find_live()
            if port is not None:
                break
    if port is None:
        # 起不来就退回 start.bat 的行为，让用户看到报错
        os.startfile(str(HERE / "start.bat"))
        return 1
    webbrowser.open(f"http://{HOST}:{port}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
