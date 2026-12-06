# -*- coding: utf-8 -*-
"""app.py —— 把盘子工坊变成一个「桌面应用」窗口（不是浏览器标签页）。

## 效果

双击后：**没有黑框、没有地址栏、没有标签页**，就是一个独立窗口，标题栏写「盘子工坊」，
任务栏有自己的图标，跟 Discord/QQ 那种桌面程序一样。关窗口 = 退出。

朋友不用找脚本、不用开命令行、不用记得端口。

## 怎么做到的（不打包、不装 Electron）

用 Edge / Chrome 的 **app 模式**：
    msedge.exe --app=http://127.0.0.1:8767/ --window-size=1440,900
这会把网页渲染成一个**独立窗口**：没有地址栏、没有标签页、没有书签栏。
它本质上还是浏览器内核，只是窗口壳子像原生应用。优点：
  - 零额外依赖（Windows 10/11 自带 Edge）
  - 不需要打包 200MB 的 Electron/WebView2
  - 我们本来就是个本地网页工具，这套最省事且效果一样

真正的「桌面感」还靠这几样：
  - `pythonw.exe` 起自己 → 没有控制台黑框
  - Edge 用**独立 user-data-dir** → 不跟你日常浏览器抢配置，也不会开在已有窗口里
  - 单实例锁 → 重复双击不会开第二个窗口（聚焦已有的）
  - 独立的 `--app-id` 让任务栏归组成一个应用图标

## 用法

    pythonw app.py            ← 双击快捷方式走这个（无黑框）
    python app.py             ← 想看得见日志时用这个
    python app.py --server    ← 只用它起服务（不弹窗口）
    python app.py --browser chrome   ← 强制用 Chrome
    python app.py --size 1600x1000

## 和 start.bat 的关系

`start.bat` = 一键开局（编译 + 服务端 + 客户端 + 工具）。
`app.py`     = **只管配盘工具这个窗口**（不会去碰游戏/服务端）。
想连游戏一起开：先 `start.bat`（或 `play.bat`），再用桌面快捷方式开工具。
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# ★ 2026-12-08：后端 server.py 的输出落盘到这里（崩了能查）。
#   以前 app.py 把它的 stdout/stderr 直接丢进 DEVNULL —— 崩了什么都不剩，
#   用户只看到「连不上后端」，没法判断是自己关的、端口被占、还是代码崩了。
LOG_DIR = ROOT / "logs"
CFG_PATH = ROOT / "config.json"
APP_NAME = "盘子工坊"
LOCK_PORT = 8766  # 单实例锁用的端口（本地回环，不冲突业务端口）

# 「打开工具时是否顺带启动游戏」的判定只有一份（launch.py），这里只复用。
# 单文件拷出去跑时兜底成「一律不开」，至少窗口还能开。
try:
    from launch import LAUNCH_GAME_KEY, legacy_install
except Exception:  # noqa: BLE001
    LAUNCH_GAME_KEY = "launch_game"

    def legacy_install(cfg: dict) -> bool:  # type: ignore[misc]
        return any(cfg.get(k) for k in ("game_root", "remielle", "save_dir", "client_exe"))


# ------------------------------------------------------------------ 工具

def load_cfg() -> dict:
    if CFG_PATH.exists():
        try:
            return json.loads(CFG_PATH.read_text(encoding="utf-8-sig"))
        except (json.JSONDecodeError, UnicodeDecodeError, OSError):
            return {}
    return {}


def _boot_note(t0: float, stage: str) -> None:
    """把「从双击到这一刻」的耗时追加到 _boot.log。

    pythonw 没有控制台，用户报「要等十几秒才开」时不能只靠猜 —— 这里留下时间戳，
    下次直接看 _boot.log 就知道是 服务端启动 / 等 health / 开窗口 / 页面首屏 哪一段慢。
    （页面侧还会往工具日志里打一行「页面就绪 N ms」，两段相加就是用户实际等待。）
    """
    try:
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {time.time() - t0:6.2f}s  {stage}\n"
        with open(ROOT / "_boot.log", "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:  # noqa: BLE001  计时永远不能影响启动
        pass


# ------------------------------------------------------------------ 启动遮罩
# ★ 便携包里的 Python 是 **embeddable** 版，没有 tkinter（2026-11-19 验证过），所以只能用
#   Win32（ctypes，标准库自带）。目的只有一个：双击后 0.2 秒内就有反馈，不要「点了没反应」。
#   任何一步失败都静默放弃 —— 没遮罩也能正常启动，绝不能因为界面把启动搞挂。

_SPLASH_CLS = "DiscToolStartupSplash"


class _Splash:
    """一个无边框、置顶、不进任务栏的小窗：标题 + 一行进度。"""

    def __init__(self, title: str = "盘子工坊", sub: str = "正在启动…") -> None:
        import ctypes
        from ctypes import wintypes as wt

        self.ctypes = ctypes
        self.u32 = ctypes.windll.user32
        self.g32 = ctypes.windll.gdi32
        self.alive = False
        u32, g32 = self.u32, self.g32

        # 64 位下不写 argtypes 会把指针截断成 int —— 那种崩是静默的，所以一个都别省
        u32.DefWindowProcW.restype = ctypes.c_longlong
        u32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        u32.CreateWindowExW.restype = wt.HWND
        u32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
                                        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                        wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
        for fn, args in (
            ("DestroyWindow", [wt.HWND]),
            ("ShowWindow", [wt.HWND, ctypes.c_int]),
            ("UpdateWindow", [wt.HWND]),
            ("SetWindowTextW", [wt.HWND, wt.LPCWSTR]),
            ("SendMessageW", [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]),
        ):
            getattr(u32, fn).argtypes = args
        u32.SendMessageW.restype = ctypes.c_longlong
        u32.GetSystemMetrics.argtypes = [ctypes.c_int]
        u32.GetSystemMetrics.restype = ctypes.c_int
        g32.CreateSolidBrush.restype = wt.HBRUSH
        g32.CreateSolidBrush.argtypes = [wt.DWORD]
        g32.CreateFontW.restype = wt.HFONT
        g32.CreateFontW.argtypes = [ctypes.c_int] * 5 + [ctypes.c_int] * 8 + [wt.LPCWSTR]
        g32.SetTextColor.argtypes = [wt.HDC, wt.DWORD]
        g32.SetBkMode.argtypes = [wt.HDC, ctypes.c_int]

        self._brush = g32.CreateSolidBrush(0x00120D0B)          # 深色底 #0b0d12（COLORREF 是 BGR）
        self._title_color = 0x0000D9F1                          # #f1d900
        self._sub_color = 0x00A3938B                            # #8b93a3
        self._cur_color = self._sub_color

        WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_longlong, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

        def _proc(hwnd, msg, wp, lp):
            try:
                if msg == 0x0010:                               # WM_CLOSE：别关，启动完自己走
                    return 0
                if msg == 0x0138:                               # WM_CTLCOLORSTATIC：透明底 + 白字
                    g32.SetTextColor(wt.HDC(wp), self._cur_color)
                    g32.SetBkMode(wt.HDC(wp), 1)                # TRANSPARENT
                    return int(self._brush or 0)
            except Exception:  # noqa: BLE001
                pass
            return u32.DefWindowProcW(hwnd, msg, wp, lp)

        self._proc_ref = WNDPROC(_proc)                         # 持有引用，否则回调被 GC 掉就崩

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [("style", wt.UINT), ("lpfnWndProc", WNDPROC),
                        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                        ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON),
                        ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH),
                        ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR)]

        hinst = ctypes.windll.kernel32.GetModuleHandleW(None)
        wc = WNDCLASSW(0, self._proc_ref, 0, 0, hinst, None, None, self._brush, None, _SPLASH_CLS)
        u32.RegisterClassW(ctypes.byref(wc))                    # 已注册过会失败，无所谓

        W, H = 420, 112
        x = (u32.GetSystemMetrics(0) - W) // 2
        y = (u32.GetSystemMetrics(1) - H) // 3
        EX = 0x00000008 | 0x00000080 | 0x08000000                # TOPMOST | TOOLWINDOW | NOACTIVATE
        self.hwnd = u32.CreateWindowExW(EX, _SPLASH_CLS, title, 0x80000000,
                                        x, y, W, H, None, None, hinst, None)
        if not self.hwnd:
            raise OSError("CreateWindowExW 失败")

        font_title = g32.CreateFontW(-22, 0, 0, 0, 700, 0, 0, 0, 0x86, 0, 0, 0, 0, "Microsoft YaHei UI")
        font_sub = g32.CreateFontW(-13, 0, 0, 0, 400, 0, 0, 0, 0x86, 0, 0, 0, 0, "Microsoft YaHei UI")
        child_style = 0x40000000 | 0x10000000 | 0x00000001 | 0x00000080  # CHILD|VISIBLE|CENTER|NOPREFIX
        self._cur_color = self._title_color
        h_title = u32.CreateWindowExW(0, "STATIC", title, child_style, 16, 20, W - 32, 30,
                                      self.hwnd, None, hinst, None)
        u32.SendMessageW(h_title, 0x0030, font_title, 1)        # WM_SETFONT
        self._cur_color = self._sub_color
        self.sub_hwnd = u32.CreateWindowExW(0, "STATIC", sub, child_style, 16, 58, W - 32, 26,
                                            self.hwnd, None, hinst, None)
        u32.SendMessageW(self.sub_hwnd, 0x0030, font_sub, 1)

        u32.ShowWindow(self.hwnd, 5)                            # SW_SHOW
        u32.UpdateWindow(self.hwnd)
        self.alive = True

    def set(self, text: str) -> None:
        if not self.alive:
            return
        try:
            self.u32.SetWindowTextW(self.sub_hwnd, text)
            self.pump()
        except Exception:  # noqa: BLE001
            pass

    def pump(self) -> None:
        """转一圈消息队列 —— 不转的话这个窗会显示「未响应」。"""
        if not self.alive:
            return
        try:
            import ctypes
            from ctypes import wintypes as wt

            msg = wt.MSG()
            while self.u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):   # PM_REMOVE
                self.u32.TranslateMessage(ctypes.byref(msg))
                self.u32.DispatchMessageW(ctypes.byref(msg))
        except Exception:  # noqa: BLE001
            self.alive = False

    def close(self) -> None:
        if not self.alive:
            return
        try:
            self.u32.DestroyWindow(self.hwnd)
        except Exception:  # noqa: BLE001
            pass
        self.alive = False


def _make_splash(title: str = "盘子工坊", sub: str = "正在启动…"):
    """建遮罩；任何异常都退化成 None（没有遮罩也照常启动）。"""
    try:
        return _Splash(title, sub)
    except Exception:  # noqa: BLE001
        return None


def _splash_set(splash, text: str) -> None:
    if splash:
        try:
            splash.set(text)
        except Exception:  # noqa: BLE001
            pass


def decide_launch_game(cfg: dict, cli_game: bool = False, cli_no_game: bool = False,
                       cli_no_client: bool = False) -> bool:
    """这次启动到底要不要顺带开游戏。

    优先级：`--no-game` / `--no-client`（强制关）> config.json 的 launch_game >
    `--game` / 老安装（迁移默认）。

    ★ `--game` 故意**不能**越过 `launch_game: false`：老用户的桌面快捷方式里还写着
      `--game`（老版本的语义），但用户在新界面上把开关关掉之后，那双快捷键也不该再
      把游戏拽起来 —— 否则「关不掉」这个诉求就白做了。
    """
    if cli_no_game or cli_no_client:
        return False
    if LAUNCH_GAME_KEY in cfg:
        return bool(cfg.get(LAUNCH_GAME_KEY))
    return bool(cli_game) or legacy_install(cfg)


def port_free(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def wait_http(url: str, timeout: float = 25.0, pump=None) -> bool:
    """等服务端真的能响应 HTTP（比只看端口靠谱：端口 bind 了也可能还没初始化完）。

    pump：每轮转一下 Windows 消息队列（给启动遮罩用，否则它会显示「未响应」）。
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pump:
            try:
                pump()
            except Exception:  # noqa: BLE001
                pump = None
        try:
            with urllib.request.urlopen(url, timeout=1.5) as r:
                if r.status == 200:
                    return True
        except Exception:  # noqa: BLE001
            time.sleep(0.25)
    return False


def find_free_port(start: int, tries: int = 40, skip: set | None = None) -> int:
    """从 start 往上找第一个**真能 bind** 的端口。

    ★ 2026-12-08：以前这个函数只有 `port_free()`，而且**从来没被调用过**（死代码）。
      现在它是「现象 A」修法的入口：起服务端之前先挑一个空端口，
      这样 server.py 根本不用顺延，app 也不用去猜它跑在哪个端口上。

    skip：跳过这些端口（单实例锁占着 LOCK_PORT，不能让服务端把它抢了 ——
    服务端一旦顺延到 8766，app 自己的单实例锁就 bind 不上了，
    于是 app 以为「已经有实例在跑」而直接退出）。
    """
    skip = skip or set()
    for i in range(tries):
        p = start + i
        if p > 65535:
            break
        if p in skip:
            continue
        if port_free(p):
            return p
    return start


def health_ok(port: int, timeout: float = 1.2) -> bool:
    """这个端口上是不是有个**盘子工坊**在跑。

    ★ 用 `/api/ping`（极轻量）**而不是** `/api/health`：
      /api/health 里含「服务端在不在跑」这个探测，要连 20501/12401 两个 TCP 端口，
      而 Windows 防火墙会把 SYN 丢掉 → connect 要等超时 → **每次 2.2 秒**（实测）。
      app.py 这边要反复探，2 秒一次根本没法用（2026-12-08 现象 A 的真正卡点）。
      /api/ping 只回 {"ok":true}，**毫秒级**。

    ★ 扫端口段时用这个 —— 它**不重试**。
      wait_http 会一直重试到超时，扫 40 个端口就是 40 秒（用户看到的是「卡死」）。

    ★ 要看返回体是不是我们的（返回体里有 ok: true）：
      端口被别的 HTTP 程序占着时，光看 status 200 会把它误认成盘子工坊，
      然后整个工具的 URL 指向一个不相干的服务。
    """
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=timeout) as r:
            if r.status != 200:
                return False
            body = r.read(4096)
    except Exception:  # noqa: BLE001
        return False
    try:
        import json as _json
        return bool(_json.loads(body.decode("utf-8", "replace")).get("ok"))
    except Exception:  # noqa: BLE001
        return False


def probe_health_port(start: int, tries: int = 40) -> int | None:
    """扫一段端口，找第一个能响应 /api/health 的（= 真正在跑的那个实例）。"""
    for i in range(tries):
        p = start + i
        if p > 65535:
            break
        if health_ok(p):
            return p
    return None


def find_browser(preferred: str = "") -> tuple[str | None, str]:
    """找一个支持 --app 模式的 Chromium 浏览器，返回 (路径, 名字)。

    Windows 10/11 必带 Edge，所以正常情况一定找得到。
    顺序：显式指定 → Edge（注册表/常见路径）→ Chrome → 都没有就 None。
    """
    names = [preferred] if preferred else []
    names += ["edge", "chrome"]

    candidates = {
        "edge": [
            os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
            os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
            os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
        ],
        "chrome": [
            os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        ],
    }

    for name in names:
        for p in candidates.get(name, []):
            if p and Path(p).is_file():
                return p, name

    # 注册表兜底：App Paths 里登记的（Edge 一般都有）
    try:
        import winreg

        for exe, label in (("msedge.exe", "edge"), ("chrome.exe", "chrome")):
            try:
                with winreg.OpenKey(
                    winreg.HKEY_LOCAL_MACHINE,
                    rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}",
                ) as k:
                    p = winreg.QueryValue(k, None)
                    if p and Path(p).is_file():
                        return p, label
            except OSError:
                continue
    except Exception:  # noqa: BLE001
        pass
    return None, ""


# ------------------------------------------------------------------ 服务端

def start_backend(port: int, progress=None) -> tuple[subprocess.Popen | None, int]:
    """起 server.py（无窗口）。返回 (进程, **实际端口**)。

    ★★★ 2026-12-08（现象 A，真 bug）：以前返回的只是进程，调用方随后
      「读回 config.json 的 port」当实际端口用 —— 那是错的：
        ① app.py 起服务端时设了 DISC_TOOL_PORT，server.py 见这个环境变量就
           **故意不写回**实际端口（2026-12-06 为了不让测试污染用户 config 加的，别删）；
        ② config.json 的 port 被别的进程占着时，server.py 自己顺延到 +1…+40；
        ③ 于是 app 拿着**原端口**去等 /api/health，永远等不到 → 25 秒后放弃，
           遮罩文案又一直不变 → 用户看到的就是「卡在『正在探测路径 / 启动本地服务端…』」。

      现在改成：起进程**之前**就挑一个真正空着的端口传给它（server 不用顺延），
      起完再扫一段确认（万一被别人抢了），**用实际端口**继续。

    返回实际端口是必须的 —— 前端要用它拼 URL，同源才能用相对路径。

    progress：可选回调 progress(text)，用来更新启动遮罩的文字（别让用户以为卡死）。
    """
    # 已经是别人的实例在跑 → 直接复用
    if health_ok(port):
        if progress:
            progress(f"本地服务端已在运行（端口 {port}）")
        return None, port

    # 挑一个空端口。★ 跳过 LOCK_PORT：单实例锁占着它，
    #   服务端顺延到那儿会抢走锁 → app 第二次启动时 bind 不到锁，
    #   会误判「已有实例在跑」而直接退出。
    chosen = find_free_port(port, skip={LOCK_PORT})
    url = f"http://127.0.0.1:{chosen}/api/health"
    if progress:
        progress(f"正在启动本地服务端（端口 {chosen}）…")

    pyw = Path(sys.executable).with_name("pythonw.exe")
    exe = str(pyw) if pyw.is_file() else sys.executable
    env = dict(os.environ)
    env["DISC_TOOL_PORT"] = str(chosen)
    # ★ 别让 server.py 自己再 webbrowser.open 一次：那样会「应用窗口 + 浏览器标签页」
    #   各弹一个，看着像开了两个程序。窗口统一交给本脚本开。
    env["DISC_TOOL_NO_BROWSER"] = "1"
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    # ★★ 2026-12-08（真 bug，用户报「连不上后端 server.py 没在跑？」）：
    #   以前 stdout/stderr 都是 DEVNULL —— server.py 一崩就**什么都不剩**，
    #   页面上只剩一句「连不上后端」，用户完全没法判断是自己关的、端口占了、还是代码崩了。
    #   现在把后端的输出**落盘**到 logs/backend.log（追加），崩了能直接看。
    #   （用 pythonw.exe 时没有控制台子系统，不落盘就永远看不到 traceback。）
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        _blog = open(LOG_DIR / "backend.log", "a", encoding="utf-8", errors="replace")
        _blog.write(f"\n===== server.py 启动 {time.strftime('%Y-%m-%d %H:%M:%S')} (port {chosen}) =====\n")
        _blog.flush()
    except OSError:
        _blog = subprocess.DEVNULL
    proc = subprocess.Popen(
        [exe, str(ROOT / "server.py")],
        cwd=str(ROOT), env=env, creationflags=flags, close_fds=True,
        stdout=_blog, stderr=_blog,
    )
    # 自己轮询（不用 wait_http）：要**边等边更新遮罩文案** ——
    #   用户看到一行 25 秒不动的话会以为卡死（现象 A 的真实观感）。
    deadline = time.time() + 25.0
    while time.time() < deadline:
        if progress:
            progress(f"正在启动本地服务端（端口 {chosen}）…")
        if health_ok(chosen, timeout=1.0):
            return proc, chosen
        time.sleep(0.25)

    # 起是起来了但没在 chosen 上？扫一段找真正在跑的那个
    # （server.py 自己顺延了，或被别人抢了 chosen）。
    found = probe_health_port(chosen, tries=40)
    if found:
        return proc, found
    print(f"[!] 服务端 25 秒内没起来（{url}）", file=sys.stderr)
    return proc, chosen


# ------------------------------------------------------------------ 后端守护

def watch_backend(get_backend, get_port, stop_flag=None) -> None:
    """盯着后端 server.py，死了就自动重起。

    ★★ 2026-12-08（真 bug，用户报「启动游戏失败：连不上后端（server.py 没在跑？）」）：
      以前没人管后端的死活 —— 它崩了/被挤掉了，页面就一直报「连不上后端」，
      而用户除了重启整个工具没有别的办法。现在这个守护线程会自动把它拉起来，
      页面自己就恢复了（不用重启工具、不用重启游戏）。

      · 独立线程 → **所有模式都生效**（窗口模式 / --server 模式都管）。
      · 每次检查隔 3 秒；重起有冷却，避免「起不来 → 疯狂重试」把 CPU 打满。
      · 只重起**自己起的**那个后端（get_backend() 返回 None 时不动作 ——
        那是「复用别人已经在跑的实例」的情况，不能乱杀乱起）。
    """
    import threading

    last_restart = 0.0
    while True:
        try:
            time.sleep(3)
            if stop_flag is not None and stop_flag.is_set():
                return
            proc = get_backend()
            if proc is None:
                continue          # 复用的是别人的实例，别管
            if proc.poll() is None:
                continue          # 还活着
            port = get_port()
            now = time.time()
            if now - last_restart < 10:
                continue          # 冷却中，别疯狂重试
            last_restart = now
            print(f"[!] 后端 server.py 退出了（code {proc.returncode}），自动重起…",
                  file=sys.stderr)
            new_proc, new_port = start_backend(port)
            if new_proc is not None:
                _BACKEND_HOLDER["proc"] = new_proc
                _BACKEND_HOLDER["port"] = new_port
                print(f"[*] 后端已重起（http://127.0.0.1:{new_port}/）")
        except Exception:  # noqa: BLE001
            continue


# 守护线程要能替换后端进程 → 用一个共享 holder
_BACKEND_HOLDER: dict = {"proc": None, "port": 0}


# ------------------------------------------------------------------ 窗口

def server_running() -> bool:
    """游戏服务端在不在跑。**委托给 launch.server_running（全工具唯一实现）**。

    ★★ 2026-12-07 用户报「zig build 这个为何每次进去都要编译 / 编完了又进不去游戏」：
      这里原来自己写了一份「只看 UDP 15810」的判据。新端（cecilia）没有 ctl、
      15810 永远不通 → 永远判「没在跑」→ 每次都走 start_game_stack() →
      launch.py 无条件 zig build → 覆盖正在运行的 cecilia.exe → AccessDenied →
      服务端没起、客户端也没开。判端 + 端口口径只能有一份，别在这儿重写。
      （launch.server_running 会按端挑端口：新端 TCP 12401+20501 / 旧端 UDP 20501+15810。）
    """
    try:
        from launch import server_running as _sr
        return bool(_sr())
    except Exception:  # noqa: BLE001
        return False


def start_game_stack(client: bool = True) -> bool:
    """起游戏服务端，并且**默认把客户端也拉起来**（这就是"一键开局"的本意）。

    ★ 之前这里传了 `--no-client`，等于明确告诉 launch.py "别开客户端"，
      结果就是服务端起来了、游戏却没开 —— 用户报的「没有自动开启客户端」。
    ★ 客户端是 remielle.exe（thaumiel loader），要管理员权限，会弹 UAC；
      launch.py 里已用 ShellExecute 处理。
    ★ 这条链比较长（zig build → 起 serve-all → 等端口 → 提权开客户端），
      所以给一个可见控制台窗口，进度和报错都看得见。
    """
    what = "服务端 + 客户端" if client else "服务端"
    print(f"[*] 游戏{what}没在跑，用 launch.py 起（会开一个控制台窗口）…")
    # ★ 必须用 python.exe（不是 pythonw.exe）：pythonw 没有控制台子系统，
    #   CREATE_NEW_CONSOLE 开不出窗口，用户会"找不到服务端窗口，关都关不掉"。
    pyw = Path(sys.executable).with_name("pythonw.exe")
    py = Path(sys.executable).with_name("python.exe")
    exe = str(py) if py.is_file() else (str(pyw) if pyw.is_file() else sys.executable)
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
    cmd = [exe, str(ROOT / "launch.py")]
    if not client:
        cmd.append("--no-client")
    try:
        subprocess.Popen(cmd, cwd=str(ROOT), creationflags=flags, close_fds=True)
        return True
    except Exception as e:  # noqa: BLE001
        print(f"[!] 起游戏失败：{e}", file=sys.stderr)
        return False


def start_client_only() -> bool:
    """服务端已在跑，只把客户端拉起来（提权，会弹 UAC）。

    复用 launch.py 的探测逻辑：它自己会找 remielle 和客户端 exe。
    用 `--no-server` 就只做「开客户端」这一件事。
    """
    pyw = Path(sys.executable).with_name("pythonw.exe")
    py = Path(sys.executable).with_name("python.exe")
    exe = str(py) if py.is_file() else (str(pyw) if pyw.is_file() else sys.executable)
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
    try:
        subprocess.Popen(
            [exe, str(ROOT / "launch.py"), "--no-server", "--no-build"],
            cwd=str(ROOT), creationflags=flags, close_fds=True,
        )
        return True
    except Exception as e:  # noqa: BLE001
        print(f"[!] 开客户端失败：{e}", file=sys.stderr)
        return False


def prepare_app_profile(profile_dir: Path) -> None:
    """把 app 模式用的 Edge profile 修成「上次正常退出」的样子。

    ★★ 2026-12-04 用户报「每次更新都会弹窗十几个盘子工坊到前台来」。
    根因：`--user-data-dir` 这个 profile 的 `Preferences` 里 `profile.exit_type` 是
    `Crashed`（app 窗口被 taskkill / 关机 / 强关打断就会这样），Edge 见到它就**整批恢复**
    上次的会话 —— 而每次更新、每开一次工具都会往里加一个 `127.0.0.1:xxxx/` 的 app 窗口条目，
    攒够十几个之后一次性全弹出来。
    实测数据：`.app_profile/Default/Sessions/Apps_*` 里 4+8 条、`Tabs_*` 里 52 条引用。

    做法（三件事，缺一不可）：
      ① Preferences: profile.exit_type → Normal、exited_cleanly → True
      ② 删掉 Sessions/ 下的旧会话文件（恢复数据的来源）
      ③ open_app_window 里再加 --no-session-restore 等参数（参数不一定覆盖 profile 状态，
         两边都做才稳）
    """
    try:
        prof = profile_dir / "Default"
        prefs = prof / "Preferences"
        if prefs.is_file():
            try:
                data = json.loads(prefs.read_text(encoding="utf-8", errors="replace"))
            except (json.JSONDecodeError, OSError):
                data = {}
            if isinstance(data, dict):
                p = data.setdefault("profile", {})
                if not isinstance(p, dict):
                    p = {}
                    data["profile"] = p
                changed = p.get("exit_type") != "Normal" or p.get("exited_cleanly") is not True
                p["exit_type"] = "Normal"
                p["exited_cleanly"] = True
                # 明确关掉「继续上次浏览」；Edge 有些版本会读 session.restore_on_startup
                sess = data.setdefault("session", {})
                if isinstance(sess, dict):
                    # ★ 这一项的"要不要写盘"也算进 changed —— 以前只看 exit_type/exited_cleanly，
                    #   两者本来就正常时**整个文件不写**，restore_on_startup 永远落不下去
                    #   （2026-12-05 app_profile_test 抓到的真 bug）。
                    if sess.get("restore_on_startup") != 5 or "startup_urls" in sess:
                        changed = True
                    sess["restore_on_startup"] = 5      # 5 = 打开新标签页（不恢复）
                    sess.pop("startup_urls", None)
                if changed:
                    prefs.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        # ② 清旧会话（不是用户数据，只是"上次开了哪些窗口"）
        sess_dir = prof / "Sessions"
        if sess_dir.is_dir():
            for f in sess_dir.iterdir():
                try:
                    if f.is_file() or f.is_symlink():
                        f.unlink()
                    elif f.is_dir():
                        shutil.rmtree(f, ignore_errors=True)
                except OSError:
                    pass
    except Exception:  # noqa: BLE001
        # 清理失败绝不该拦住开窗口 —— 最差也就是多恢复几个旧窗口
        pass


def open_app_window(browser: str, url: str, size: str, profile_dir: Path) -> bool:
    """用 app 模式开一个无地址栏的独立窗口。"""
    w, h = (size.lower().split("x") + ["900"])[:2]
    profile_dir.mkdir(parents=True, exist_ok=True)
    # ★ 2026-12-04：先把 profile 修成「正常退出」并清掉旧会话，否则 Edge 会把
    #   历史积累的十几个 app 窗口一次性恢复出来（用户报的「弹十几个到前台」）。
    prepare_app_profile(profile_dir)

    args = [
        browser,
        f"--app={url}",
        f"--window-size={w},{h}",
        # 独立配置目录：不跟日常浏览器互相干扰，也保证真的是"独立窗口"
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        # ★★ 防恢复三件套（2026-12-04）：
        #   不加这几条，只要 profile 被判定为「上次崩溃」，Edge 就会把 Sessions 里
        #   攒下的所有 app 窗口整批弹出来 —— 用户看到的就是「十几个盘子工坊」。
        #   SessionRestore 必须并进**同一个** --disable-features（Chromium 只认最后一个
        #   同名开关，写两条后面那条会覆盖前面，Translate/MediaRouter 就白关了）。
        "--disable-features=Translate,MediaRouter,SessionRestore",
        "--disable-background-networking",
        "--no-session-restore",
        "--disable-session-crashed-bubble",
        "--hide-crash-restore-bubble",
    ]
    try:
        subprocess.Popen(args, cwd=str(ROOT), close_fds=True)
        return True
    except Exception as e:  # noqa: BLE001
        print(f"[!] 开窗口失败：{e}", file=sys.stderr)
        return False


# ------------------------------------------------------------------ 单实例

def acquire_single_instance_lock():
    """占一个本地端口当锁。返回 socket（保持打开）或 None（说明已有实例）。

    为什么用端口而不是文件锁：Windows 上文件锁在异常退出后容易留残，
    端口会在进程死亡时由系统自动释放。
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 0)
    try:
        s.bind(("127.0.0.1", LOCK_PORT))
        s.listen(1)
        return s
    except OSError:
        s.close()
        return None


# ------------------------------------------------------------------ main

def main() -> int:
    ap = argparse.ArgumentParser(description=f"{APP_NAME} 桌面应用启动器")
    ap.add_argument("--browser", default="", help="edge / chrome（默认自动）")
    ap.add_argument("--size", default="1440x900", help="窗口尺寸，如 1600x1000")
    ap.add_argument("--port", type=int, default=0, help="端口（默认读 config.json）")
    ap.add_argument("--server", action="store_true", help="只起服务端，不弹窗口")
    ap.add_argument("--game", action="store_true",
                    help="希望顺带起游戏（仍受 config.json 的 launch_game 开关管制）")
    ap.add_argument("--no-game", action="store_true",
                    help="这次不起游戏（覆盖 config.json）")
    ap.add_argument("--no-client", action="store_true",
                    help="同 --no-game（老参数，保留兼容）")
    ap.add_argument("--url", default="", help="只开窗口连到指定地址（不自己起服务）")
    ap.add_argument("--no-lock", action="store_true", help="跳过单实例检查（调试用）")
    args = ap.parse_args()

    t_boot = time.time()
    _boot_note(t_boot, "app.py 进入 main（pythonw 起来了）")

    cfg = load_cfg()
    port = args.port or int(cfg.get("port") or 8765)
    # 「随启动游戏」以 config.json 为准（老用户第一次升级仍是开，见 decide_launch_game）
    want_game = decide_launch_game(cfg, args.game, args.no_game, args.no_client)

    # 单实例：已经在跑就直接把窗口拉到前面（重新开一个 app 窗口也是"聚焦"效果）
    lock = None
    if not args.no_lock:
        lock = acquire_single_instance_lock()
        if lock is None and not args.server:
            # 已有实例：找到它**实际**用的端口，把窗口再开一次
            # ★ 2026-12-08：以前读 config.json 的 port —— 但服务端被
            #   DISC_TOOL_PORT 指定时不会把顺延后的端口写回 config，
            #   于是这里拿到的是原端口 → 连不上 → 报「似乎已在运行，但连不上」。
            #   现在扫一段端口找真正能响应 /api/health 的那个。
            actual = probe_health_port(port, tries=40)
            if actual is None:
                actual = int(load_cfg().get("port") or port)
            url = f"http://127.0.0.1:{actual}/"
            if wait_http(url + "api/health", timeout=3.0):
                b, _ = find_browser(args.browser)
                if b:
                    # ★ 这里以前直接 return 0，把 --game 整个吞掉了：已经开着一个盘子工坊时，
                    #   再点桌面图标只会重开窗口，游戏永远不起（2026-11-17 用户报的就是这个）。
                    #   桌面图标的语义是「我要玩」，所以单实例分支也要补开游戏。
                    if want_game:
                        if server_running():
                            print("[*] 已有实例在跑，服务端在跑：只补开客户端。")
                            start_client_only()
                        else:
                            print("[*] 已有实例在跑，服务端没跑：起服务端 + 客户端。")
                            start_game_stack(client=not args.no_client)
                    open_app_window(b, url, args.size, ROOT / ".app_profile")
                    return 0
            print(f"[!] {APP_NAME} 似乎已在运行，但连不上（{url}）", file=sys.stderr)
            return 1

    # 从这里开始才需要「用户看得见的反馈」：--server / --url 这些无人值守模式不弹遮罩
    splash = None if args.server else _make_splash("盘子工坊", "正在启动配盘工具…")
    _splash_set(splash, "正在探测路径 / 启动本地服务端…")

    backend = None
    actual = port
    if not args.url:
        # ★ 2026-12-08：用 start_backend **返回的实际端口**，
        #   不要再「读回 config.json 的 port」—— 服务端被 DISC_TOOL_PORT 指定时
        #   故意不写回 config（server.py 那条别删），而且端口被占时它自己会顺延。
        #
        #   遮罩文案带秒数/端口：以前那行「正在探测路径 / 启动本地服务端…」
        #   25 秒一动不动，用户看着像卡死（2026-12-08 朋友那台机器的现象 A）。
        def _progress(msg: str) -> None:
            _splash_set(splash, f"{msg}（已等 {time.time() - t_boot:.0f} 秒）")

        backend, actual = start_backend(port, progress=_progress)
        url = f"http://127.0.0.1:{actual}/"
        _boot_note(t_boot, f"配盘服务端可用（{url}）")
        _splash_set(splash, "本地服务端就绪，正在打开窗口…")
        # ★★ 2026-12-08：后端守护（崩了自动重起，别让用户只能重启整个工具）
        if backend is not None:
            _BACKEND_HOLDER["proc"] = backend
            _BACKEND_HOLDER["port"] = actual
            _stop_watch = threading.Event()
            threading.Thread(
                target=watch_backend,
                args=(lambda: _BACKEND_HOLDER["proc"],
                      lambda: _BACKEND_HOLDER["port"],
                      _stop_watch),
                daemon=True,
            ).start()
    else:
        url = args.url

    if args.server:
        print(f"服务端: {url}")
        print("窗口没开（--server）。按 Ctrl+C 退出。")
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pass
        finally:
            if backend:
                backend.terminate()
            if lock:
                lock.close()
        return 0

    if not wait_http(url + "api/health", timeout=25.0,
                    pump=(splash.pump if splash else None)):
        print(f"[!] 打不开 {url} —— 服务端没起来", file=sys.stderr)
        if backend:
            backend.terminate()
        if lock:
            lock.close()
        if splash:
            splash.close()
        return 1

    # 游戏：--game 才做（默认这是「配盘工具」，没游戏也能用）。
    # 分两种情况：
    #   ① 服务端没跑 → 一次把 服务端 + 客户端 都拉起来
    #   ② 服务端已在跑（比如你手滑重启了图标）→ 只补开客户端，不动服务端
    #      （重启服务端会把你的存档内存态和已设的危局期数冲掉）
    if want_game:
        _splash_set(splash, "正在启动游戏（看那个控制台窗口）…")
        if server_running():
            print("[*] 游戏服务端已在跑，只开客户端（不重启服务端）。")
            start_client_only()
        else:
            print("[*] 顺带起游戏（config.json 的 launch_game 为真或老安装迁移默认）。")
            start_game_stack(client=not args.no_client)
    else:
        print("[*] 只开配盘工具，不启动游戏（想玩点界面上的「▶ 启动游戏」，"
              "或在「📁 路径」里打开「随启动游戏」）。")

    _splash_set(splash, "正在打开窗口…")
    browser, bname = find_browser(args.browser)
    if not browser:
        # 实在没有 Chromium 就用默认浏览器打开（退化成普通标签页）
        print("[!] 没找到 Edge/Chrome，改用默认浏览器打开（会是普通标签页）。", file=sys.stderr)
        if splash:
            splash.close()
            splash = None
        import webbrowser

        webbrowser.open(url)
        if backend:
            # 没有窗口可以盯着，就用这个进程守着服务端
            try:
                while True:
                    time.sleep(3600)
            except KeyboardInterrupt:
                backend.terminate()
        if lock:
            lock.close()
        return 0

    print(f"[*] {APP_NAME}: {url}  ({bname} app 模式)")
    ok = open_app_window(browser, url, args.size, ROOT / ".app_profile")
    _boot_note(t_boot, f"已拉起 {bname} app 窗口（之后就是页面首屏时间）")
    if splash:
        splash.close()
        splash = None

    # 关键：本进程要**一直活着**，否则 lock 释放 + backend 被回收。
    # 窗口本身是独立进程，这里只当"守护"：定期检查窗口还在不在。
    # Edge app 模式的窗口进程会在 user-data-dir 里留 SingletonLock；这里用更简单的办法：
    # 等浏览器退出（Popen 句柄是浏览器主进程）。
    if ok:
        # 找我们刚起的那个浏览器进程（--app 的那个）
        try:
            while True:
                time.sleep(3)
                # ★ 2026-12-08：后端守护已经移到**独立线程** watch_backend
                #   （所有模式都生效，这里就不重复管了）。
                alive = subprocess.run(
                    ["powershell", "-NoProfile", "-Command",
                     "if (Get-CimInstance Win32_Process -Filter \"Name='msedge.exe' OR Name='chrome.exe'\" | "
                     "Where-Object { $_.CommandLine -like '*--app=http://127.0.0.1*' }) { 'yes' } else { 'no' }"],
                    capture_output=True, text=True, timeout=15,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                ).stdout.strip().lower()
                if "yes" not in alive:
                    break
        except KeyboardInterrupt:
            pass

    if backend:
        backend.terminate()
        try:
            backend.wait(timeout=5)
        except Exception:  # noqa: BLE001
            pass

    # ★ 关工具时，如果游戏服务端还在跑，明确告诉用户怎么关。
    #   用户踩过：服务端起在看不见的地方，想关都关不掉。
    if server_running():
        print()
        print("=" * 60)
        print("  注意：游戏服务端还在后台运行。")
        print("  · 想关掉：找到标题为「remielle 服务端」的那个窗口，直接关掉它")
        print("    或运行：powershell -NoProfile -File ..\\zzz_server.ps1 stop")
        print("  · 想留着继续玩：不用管它")
        print("=" * 60)

    if lock:
        lock.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
