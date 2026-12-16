# -*- coding: utf-8 -*-
"""launch.py —— 一键「编译服务端 → 起服务端 → 开客户端」。

为什么要有它：手动开一局要三步（`zig build` / 起 serve-all / 双击 remielle.exe），
每步都有坑（zig 不在 PATH、端口起没起、客户端要管理员）。这个脚本把三步串起来，
每一步都**先探测再动手**，全路径不写死：

    remielle 根  ← locate.resolve_paths（env > config（磁盘上真实存在才采信）> 扫盘）
    zig          ← ZIG 环境变量 > PATH > <remielle>\\.direnv\\zig-*\\zig.exe > 下载缓存
    客户端       ← <remielle 的父目录> 下的 remielle.exe（thaumiel loader）或 ZenlessZoneZeroBeta.exe

用法：
    python launch.py                 # 全套：build → serve-all → 客户端
    python launch.py --check         # 只探测并打印，不动任何东西（排障先跑这个）
    python launch.py --no-client     # 只 build + 起服务端（不想开游戏时）
    python launch.py --no-build      # 跳过 zig build（已经编译过，只想开）
    python launch.py --no-server     # 只 build 和开客户端（服务端你自己起）

退出码：0 全部就绪 / 1 探测或编译失败 / 2 服务端没起来 / 3 客户端没找到
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from urllib.request import urlopen

# ★★★ 2026-12-06：**顶部统一 import**。以前每个函数里各自 `import locate`，
#   机械替换 / 别名混用之后会漏（真踩到：server_running() 里 `locate` 未定义
#   → 抛 NameError → 判不出服务端在不在跑 → 启动退到最慢的路径）。
#   locate.py 只依赖标准库，没有循环导入风险。
import locate

ROOT = Path(__file__).resolve().parent

# ★ 控制台默认是 936(GBK)：打印 ✓ / ⚠ 这类字符会 UnicodeEncodeError 直接把脚本打死
#   （2026-11-14 真踩过：server.py 因为一句带 emoji 的提示崩在 serve_forever 之前，
#    桌面快捷方式表现为「双击完全没反应」）。这里统一把编码错误降级成替换字符。
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(errors="replace")
    except Exception:  # noqa: BLE001
        pass

# ★ 2026-11-14：两代端的 zig 版本不同，按端动态选（见 zig_version_for）
ZIG_VERSION_LEGACY = "0.16.0"
ZIG_VERSION_NEW = "0.17.1"   # 兜底值；实际从 build.zig.zon 的 minimum_zig_version 读
ZIG_VERSION = ZIG_VERSION_LEGACY  # 兼容旧引用（默认值，实际用 zig_version_for()）
ZIG_DIST = f"zig-x86_64-windows-{ZIG_VERSION}"
ZIG_URL = f"https://ziglang.org/download/{ZIG_VERSION}/{ZIG_DIST}.zip"


def zig_version_for(remielle: Path) -> str:
    """这个目录编译需要哪个 zig 版本 —— **读它自己的 build.zig.zon，不按端猜**。

    ★★ 2026-12-06 订正：**别硬编码版本号**。cecilia 的 `build.zig.zon` 写着
      `minimum_zig_version = "0.17.1"`，3.4.x 时代是 0.17.0，写死会在升级后挑到错版本。
    ★★★ 2026-12-09（三）：**「先判端、再按端返回版本」这一步删掉了**。
      它就是「按猜出来的代次决定怎么做」的又一个落点：判成 legacy 就硬返回 0.16.0，
      哪怕目录里其实是要 0.17.1 的 cecilia。版本是目录的属性（build.zig.zon 里写着），
      能读就读，读不到才回落到一个默认值 —— 这里用新端的常量，因为现在只发新端。
    """
    for name in ("build.zig.zon",):
        try:
            text = (Path(remielle) / name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        import re as _re
        m = _re.search(r'\.minimum_zig_version\s*=\s*"([\d.]+)"', text)
        if m:
            return m.group(1)
    return ZIG_VERSION_NEW


# 服务端会监听的 TCP 端口：http 12401 + gateway 20501。
# ★★★ 2026-12-09（三）：以前这里还分了「旧端一套 / 新端一套」，并且写了个 ports_for(edition)
#   让调用方**先判端再挑端口** —— 判端一错就去问一组永远没人监听的端口（旧端会去问 UDP
#   20501+15810），于是「服务端明明开着，工具说没在跑」。用户管这叫「死胡同」。
#   现在只保留一套：**两代服务端都会守 12401**，gateway 那端 TCP 20501 也是两代共用的端口号，
#   所以问这两个就能判活着没，不需要知道是第几代。
READY_TCP_PORTS = (20501, 12401)


# ---------------------------------------------------------------- 探测

def load_cfg() -> dict:
    p = ROOT / "config.json"
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8-sig"))
        except (json.JSONDecodeError, UnicodeDecodeError, OSError):
            return {}
    return {}


# ---- 「打开工具时是否顺带启动游戏」（2026-11-19 用户要求）---------------------
# 默认**不**开：很多人只想改盘子，游戏由他们自己的启动器（XXMI 之类）拉起来。
# 老用户（config.json 里已经写过游戏侧路径的那批）第一次升级后仍然默认开 —— 这是唯一的
# 迁移判据，不额外引入标记字段：用户一旦在界面里点过开关，就会落一个显式的 launch_game
# 布尔值，之后永远以它为准（界面上的「随启动游戏」开关写的就是这个键）。
LAUNCH_GAME_KEY = "launch_game"
_LEGACY_PATH_KEYS = ("game_root", "remielle", "save_dir", "client_exe")


def legacy_install(cfg: dict) -> bool:
    """老安装判据：config.json 里已经有游戏侧路径（新装的用户不会有这些键）。"""
    return any(cfg.get(k) for k in _LEGACY_PATH_KEYS)


def want_launch_game(cfg: dict, force: bool | None = None) -> bool:
    """工具启动时要不要顺带把客户端也开起来。

    force=True/False 优先（命令行 --client / --no-client）；
    其次看 config.json 的 launch_game；都没有就按老安装判据迁移。
    """
    if force is not None:
        return bool(force)
    if LAUNCH_GAME_KEY in cfg:
        return bool(cfg.get(LAUNCH_GAME_KEY))
    return legacy_install(cfg)


def should_open_client(cfg: dict, force: bool | None = None) -> bool:
    return want_launch_game(cfg, force)


def find_remielle(cfg: dict) -> Path | None:
    """remielle 根目录。locate 已经做了「config 路径真实存在才采信，否则扫盘」。"""
    try:
        import locate

        got = locate.resolve_paths(cfg).get("remielle")
        if got:
            return Path(got)
    except Exception as e:  # noqa: BLE001
        print(f"[!] locate 探测失败：{e}")
    return None


def resolve_more(cfg: dict) -> dict:
    """locate 解析出来的完整路径（含 game_root / client / save_dir）。"""
    try:
        import locate

        return locate.resolve_paths(cfg)
    except Exception as e:  # noqa: BLE001
        print(f"[!] locate 探测失败：{e}")
        return {}


def find_zig(remielle: Path | None = None) -> tuple[str | None, str]:
    """返回 (zig 可执行路径, 来源说明)。

    ★★ 2026-12-06：**必须按端版本挑 zig**，不能无脑用 PATH 上的。
      旧端（remielle-legacy）要 0.16.0；新端（cecilia）build.zig.zon 里写着
      \`minimum_zig_version = "0.17.1"\`，用 0.16 编译只会得到一堆看不懂的错。
      以前这里是「PATH 优先」，本机 PATH 正好是 0.16.0 → 编 cecilia 必炸。

    顺序：ZIG 环境变量（且版本匹配）→ 已知版本目录里找匹配的 → PATH（版本匹配才用）
          → remielle/.direnv 里下过的 → 无。
    """
    want = zig_version_for(remielle) if remielle is not None else ZIG_VERSION_LEGACY

    def _matches(cand: str) -> bool:
        v = zig_version(cand)
        return v == want or v.startswith(want + ".")

    env_zig = os.environ.get("ZIG")
    if env_zig and Path(env_zig).is_file():
        if _matches(env_zig):
            return env_zig, f"ZIG 环境变量（{zig_version(env_zig)}）"
        print(f"[!] ZIG 环境变量指向 {env_zig}（{zig_version(env_zig)}），"
              f"但当前端需要 {want} —— 继续找匹配版本")

    # 本机/工具目录里常见的手动解压位置（按版本号目录名挑）
    bases = [Path(r"F:\\zzz_upgrade\\tools"), ROOT / "tools"]
    try:
        bases.append(Path.home() / "zig")
    except (RuntimeError, KeyError):
        pass   # 某些环境（无 USERPROFILE）拿不到 home，跳过这个候选
    for base in bases:
        for pat in (f"zig-{want}*/**/zig.exe", f"zig-{want}*/zig.exe"):
            try:
                hits = sorted(base.glob(pat))
            except OSError:
                continue
            for h in hits:
                if h.is_file() and _matches(str(h)):
                    return str(h), f"tools 目录（{zig_version(str(h))}）"

    on_path = shutil.which("zig")
    if on_path:
        if _matches(on_path):
            return on_path, f"PATH（{zig_version(on_path)}）"
        print(f"[!] PATH 上的 zig 是 {zig_version(on_path)}，但当前端需要 {want}")

    direnv = remielle / ".direnv" if remielle is not None else None
    if direnv is not None and direnv.is_dir():
        for cand in sorted(direnv.glob("zig-*/zig.exe"), reverse=True):
            if _matches(str(cand)):
                return str(cand), f".direnv ({cand.parent.name})"
    return None, f"未找到 {want}"


def zig_version(zig: str) -> str:
    try:
        p = subprocess.run([zig, "version"], capture_output=True, text=True, timeout=30)
        return (p.stdout or "").strip() or "?"
    except Exception:  # noqa: BLE001
        return "?"


def find_game_root(remielle: Path, cfg: dict | None = None) -> Path:
    """游戏根 = 客户端 exe（remielle.exe）所在层。

    ★ 不能只取 remielle.parent：有人把 remielle 放在 <游戏>\\src\\remielle 或者
      单独一个源码目录里，父目录根本不是游戏根，于是「客户端没找到」。
      先看 config 的 game_root，再走 locate.game_root_of（父目录不像就往上看 3 层）。
    """
    try:
        import locate

        return locate.game_root_of(remielle, str((cfg or {}).get("game_root") or ""))
    except Exception:  # noqa: BLE001
        return remielle.parent


def find_client(game_root: Path, cfg: dict | None = None) -> tuple[Path | None, str]:
    """Kaysan 整包固定走自己的启动器；其它安装保留原来的白名单。"""
    selected = (cfg or {}).get("remielle")
    if selected and locate.is_kaysan_package(Path(selected)):
        exe = game_root / "kaysan.exe"
        if exe.is_file():
            return exe, "kaysanrooms 3.5.2 客户端"
        return None, "未找到 kaysan.exe，请先用原包 Play.cmd 完成 3.5.2 客户端安装"

    forced = str((cfg or {}).get("client_exe") or "").strip()
    if forced:
        cand = Path(forced)
        if not cand.is_absolute():
            cand = game_root / forced
        if cand.is_file():
            # 显式配置也不能把原版游戏 / 旧端当成私服启动链。
            # kaysan 只保留给明确要录战斗日志的人；go2k.bat 与 bootstrap 都是 harp 链。
            if cand.name.lower() in {"cecilia-bootstrap.exe", "go2k.bat", "kaysan.exe"}:
                return cand, f"{cand.name}（config.json 的 client_exe）"
            print(f"[!] client_exe={cand.name} 不是 cecilia 启动链 —— 已忽略，改找 cecilia-bootstrap.exe")
        else:
            print(f"[!] config.json 的 client_exe 指向 {cand}，但文件不存在 —— 回退自动探测")

    # 非 Kaysan 包不自动启用 kaysan。
    # 找不到就停下：旧 remielle.exe、kaysan 和原版游戏都不能冒充可用启动链。
    cand = game_root / "cecilia-bootstrap.exe"
    if cand.is_file():
        return cand, "cecilia-bootstrap.exe（harp loader，连 cecilia）"

    # 游戏根里只有 _Data 目录时，loader 可能在上一层（某些装法）。
    up = game_root.parent
    cand = up / "cecilia-bootstrap.exe"
    if cand.is_file():
        return cand, f"cecilia-bootstrap.exe（在上一层的 {up}）"
    return None, ("只支持 cecilia：未找到 cecilia-bootstrap.exe。"
                  "把它和 harp.dll 放到游戏根（和 ZenlessZoneZeroBeta.exe 同层）")


def port_open_udp(port: int) -> bool:
    """UDP 端口有没有 bind（Windows 用 Get-NetUDPEndpoint 看）。"""
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"if (Get-NetUDPEndpoint -LocalPort {port} -ErrorAction SilentlyContinue) "
             f"{{ 'yes' }} else {{ 'no' }}"],
            capture_output=True, text=True, timeout=15,
        ).stdout.strip().lower()
        return "yes" in out
    except Exception:  # noqa: BLE001
        return False


def port_open_tcp(port: int, timeout: float = 0.35) -> bool:
    """TCP 端口有没有在 listen（直接 connect 一次，比 Get-NetTCPConnection 快）。

    ★★ 2026-12-08（真 bug，连锁反应）：timeout 以前是 **1.5 秒**。
      本机实测：连一个**没在听**的端口（20501 / 12401）会**超时**而不是立刻 RST
      （Windows 防火墙把 SYN 丢了），于是每次探测都要死等 1.5 秒。
      `server_running()` 新端要探两个端口 → **3 秒**；
      `/api/health` 把它算进去 → **每次 2.2 秒**，于是连锁出三个问题：
        ① `server_new_test.py` 的 3 秒超时正好卡在边界上 → 整个测试起不来；
        ② 前端每次轮询 /api/health 都要等 2.2 秒，页面明显发木；
        ③ app.py 判「服务端起来了没」根本来不及（见 app.py 的 health_ok）。

      0.35 秒足够：**在监听**的端口 connect 是**瞬间完成**的（内核直接三次握手，
      不等应用层 accept；实测 8765 是 0.001 秒），所以短超时不会误判「没在跑」；
      **没在听**的端口要么立刻 RST、要么被丢包超时 —— 两种都是「不通」，早断早好。
    """
    import socket as _socket
    try:
        with _socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False

# ★★★ 2026-12-09（三）：「服务端起来了没」只有**一个**判据，放在这里。
#   以前有两条路各写一份：launch.start_server 按端挑（新端要 TCP 12401+20501 **都**通，
#   旧端要 UDP 20501+15810），remielle_patch.restart_server 又按端挑一次。
#   判端一错就整条链卡死（等 90 秒超时 → 「重启失败」）—— 这就是用户说的「死胡同」。
#   可两代服务端**都至少会监听这两个 TCP 端口里的一个**（cecilia: 12401+20501；
#   旧端: 12401+20100 → 12401 也有），所以「有没有在听」本身就能判，不必先判是哪一代。


def server_ready() -> bool:
    """服务端有没有在监听（**不看是哪一代**）。起服务端后等就绪、判「在跑」都用它。"""
    for _p in READY_TCP_PORTS:
        try:
            if port_open_tcp(_p):
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


def detect_edition(remielle: Path | None = None) -> str:
    """这个目录是哪一代端（"legacy" / "remielle2"）。

    ★★ 2026-12-07 用户报「zig build 这个为何每次进去都要编译 / 编完了又进不去游戏」：
      根因不是编译本身，而是**没人知道服务端已经在跑** —— 见 server_running()。
      要按端挑端口，就必须先有一个「不管传不传目录都能判端」的统一入口。
      传了目录：按目录判（旧端源码 / 新端源码都装着时必须用这个）。
      没传：用 locate 解析出来的当前 remielle（= 工具正在连的那一端）。
    """
    try:
        import locate
    except Exception:  # noqa: BLE001
        return "legacy"
    target = remielle
    if target is None:
        try:
            cfg = load_cfg()
            target = Path(locate.resolve_paths(cfg).get("remielle") or "")
        except Exception:  # noqa: BLE001
            target = None
    if not target:
        return "legacy"
    try:
        is_new = locate.edition_of(Path(target)) == locate.EDITION_NEW
    except Exception:  # noqa: BLE001
        return "legacy"
    if is_new:
        return locate.EDITION_NEW
    if locate.is_kaysan_package(Path(target)):
        return locate.EDITION_LEGACY

    # ★★★ 2026-12-07（下）：朋友发来截图「[*] 服务端 : 没在跑」，可他的服务端明明开着。
    #   根因：两代同时装着时 `config.remielle` 常常还指着**旧端源码**（留着查旧档），
    #   而真正在跑的是 cecilia（新端）。只按这个目录判端 → 判成 legacy → 去问
    #   UDP 20501/15810（新端是 TCP，永远没人监听）→ 永远「没在跑」。
    #   所以目录说是旧端时，再看两处**旁证**，任一命中就按新端处理：
    #     ① config.cecilia 指的目录是新端；
    #     ② config.save_dir（或 locate 解析出的存档目录）是 players（新端存档结构）。
    #   ★ 只在「传进来的目录**真实存在**」时才查旁证：路径都不存在（测试/误传）时
    #     按目录判即可，别拿全局 config 去顶替它 —— 那会让人以为这个目录是新端。
    try:
        if not Path(target).is_dir():
            return "legacy"
    except Exception:  # noqa: BLE001
        return "legacy"
    try:
        cfg = load_cfg()
    except Exception:  # noqa: BLE001
        cfg = {}
    cec_cfg = str(cfg.get("cecilia") or "")
    if cec_cfg:
        try:
            if Path(cec_cfg).is_dir() and locate.edition_of(Path(cec_cfg)) == locate.EDITION_NEW:
                return locate.EDITION_NEW
        except Exception:  # noqa: BLE001
            pass
    try:
        sd = locate.resolve_paths(cfg).get("save_dir") or ""
        if sd and locate.edition_of_save_dir(Path(sd)) == locate.EDITION_NEW:
            return locate.EDITION_NEW
    except Exception:  # noqa: BLE001
        pass
    return "legacy"


def server_running(remielle: Path | None = None, edition: str | None = None) -> bool:
    """服务端在不在跑。**整个工具唯一的实现**（app / remielle_patch / hadal 都调它）。

    ★ 2026-11-14：旧端靠 ctl UDP 15810 判断；**新端没有 ctl**，只能看 gateway 的 TCP 20501。
      （别拿 15810 判新端 —— 它永远不通，脚本会误以为服务端没起，反复重开。）

    ★★ 2026-12-07 修「每次都要 zig build、编完还进不去游戏」：
      以前 app.server_running() / remielle_patch.server_running() / hadal.is_server_running()
      **各写了一份**「只看 UDP 15810」的判据。新端（cecilia）压根没有 15810，于是：
        ① app 认为服务端没跑 → 走 start_game_stack() → launch.py（**不带 --no-server**）
        ② launch.py 无条件 zig build
        ③ install 要覆盖**正在运行**的 zig-out/bin/cecilia.exe → Windows 拒绝
           （实测：failed updating file ... AccessDenied，Build Summary 4/6，退出码 1）
        ④ launch.py 直接 return 1 —— 服务端没起、客户端也没开 = 「编完了又进不去游戏」
      所以判端 + 端口这件事只能有一份实现。
    """
    if remielle and locate.is_kaysan_package(Path(remielle)):
        return locate.active_kaysan_root() == Path(remielle).resolve()
    # 其余安装沿用 TCP 就绪判断。
    #   以前：判成新端就去问 TCP 20501+12401，判成旧端就去问 UDP 20501+15810。
    #   判端一错（两代同装时 config.remielle 还指着旧端目录、或目录里放的是整合包）
    #   就会去问一组**永远不会有人监听**的端口 → 永远「没在跑」→
    #   app 判没跑 → 走 launch.py → 编不过 / 起不来。用户管这叫「死胡同」。
    #   事实是：**两代服务端都会守 TCP 12401**（gates 20501 也会），所以问这两个端口
    #   本身就能判「有没有在跑」，不需要先知道它是第几代。
    #   `edition` 参数保留只是为了不改调用方签名（以前传它来挑端口，现在不用了）。
    return server_ready()


# ---------------------------------------------------------------- 动作

def ensure_zig(remielle: Path, assume_yes: bool) -> str | None:
    """找不到 zig 时，问一句就照 envrc.cmd 的做法下载 0.16.0 到 .direnv。"""
    zig, src = find_zig(remielle)
    if zig:
        print(f"[*] zig     : {zig}  ({src}, version {zig_version(zig)})")
        return zig

    want_ver = zig_version_for(remielle)
    print("[!] 没找到 zig。remielle 要求 zig " + want_ver + "。")
    direnv = remielle / ".direnv"
    target_dir = direnv / f"zig-x86_64-windows-{want_ver}"
    print(f"    可以按官方方式下载到：{target_dir}")
    ok = assume_yes
    if not ok:
        try:
            ans = input("    现在自动下载吗？约 50 MB [y/N] ").strip().lower()
            ok = ans in ("y", "yes")
        except (EOFError, KeyboardInterrupt):
            ok = False
    if not ok:
        print("    跳过下载。你可以：① 装上 zig 后加进 PATH；")
        print(f"               ② 手动把 {ZIG_DIST}.zip 解压到 {target_dir}")
        return None

    direnv.mkdir(parents=True, exist_ok=True)
    zp = direnv / f"{ZIG_DIST}.zip"
    print(f"[*] 下载 {ZIG_URL}")
    try:
        with urlopen(ZIG_URL, timeout=300) as r, open(zp, "wb") as f:
            shutil.copyfileobj(r, f)
        print(f"    -> {zp} ({zp.stat().st_size / 1048576:.1f} MB)")
        with zipfile.ZipFile(zp) as z:
            z.extractall(direnv)
        zp.unlink(missing_ok=True)
    except Exception as e:  # noqa: BLE001
        print(f"[!] 下载/解压失败：{e}")
        return None

    zig, src = find_zig(remielle)
    if zig:
        print(f"[*] zig     : {zig}  ({src}, version {zig_version(zig)})")
    return zig


def run_zig_build(zig: str, remielle: Path) -> bool:
    """`zig build`：产出 zig-out/bin 下的 dpsv/sdksv/gamesv/rmctl.exe。

    只装 installArtifact 的那几个；serve-all.exe 不 install（所以起服务端要用
    `zig build serve-all`，不能直接跑 zig-out\\bin\\serve-all.exe）。
    """
    print(f"[*] zig build  (cwd={remielle})")
    t0 = time.time()
    try:
        rc = subprocess.run([zig, "build"], cwd=str(remielle)).returncode
    except Exception as e:  # noqa: BLE001
        print(f"[!] 编译失败：{e}")
        return False
    if rc != 0:
        print(f"[!] zig build 退出码 {rc}（看上面 zig 的报错）")
        return False
    print(f"[+] 编译完成，用时 {time.time() - t0:.1f}s")
    try:
        if locate.edition_of(remielle) == locate.EDITION_NEW:
            artifact = locate.server_exe_in(remielle)
            expected = remielle / "zig-out" / "bin" / "cecilia.exe"
        else:
            artifact = locate.rmctl_in(remielle)
            expected = artifact
    except Exception:  # noqa: BLE001
        artifact = None
        expected = remielle / "zig-out" / "bin" / "rmctl.exe"
    print(f"    服务端构建产物: {artifact or expected}  {'OK' if artifact and artifact.is_file() else '缺失'}")
    return True


def newest_source_mtime(remielle: Path) -> float:
    """源码树里最新的那个 mtime（用来判断 exe 是不是已经过期）。

    只扫**编译时会嵌进去**的东西：build.zig / build.zig.zon / src 下 .zig /
    defaults 下 .zon / assets 下 .bin|.zon。
    """
    newest = 0.0
    root = Path(remielle)
    files = [root / "build.zig", root / "build.zig.zon"]
    for sub, pats in (("src", ("*.zig",)),
                      ("defaults", ("*.zon",)),
                      ("assets", ("*.bin", "*.zon"))):
        base = root / sub
        if not base.is_dir():
            continue
        for pat in pats:
            try:
                files.extend(base.rglob(pat))
            except OSError:
                continue
    for f in files:
        try:
            if f.is_file():
                newest = max(newest, f.stat().st_mtime)
        except OSError:
            continue
    return newest


def needs_rebuild(remielle: Path, exe: Path) -> tuple[bool, str]:
    """要不要重编：(需要?, 理由)。exe 不存在或比源码旧 → 需要。

    ★ 2026-12-07 用户问「这个为何每次进去都要编译」：以前是**无条件** zig build。
      现在先比 mtime —— 没改过源码就跳过编译直接起服务端。
    """
    if not exe.is_file():
        return True, f"{exe.name} 不存在（还没编译过）"
    try:
        exe_mtime = exe.stat().st_mtime
    except OSError as e:
        return True, f"读不到 {exe.name} 的 mtime：{e}"
    newest = newest_source_mtime(remielle)
    if newest <= 0:
        return True, "读不到源码 mtime（保守起见编一次）"
    if newest > exe_mtime:
        return True, ("源码比 %s 新（%s > %s）" % (
            exe.name,
            time.strftime("%m-%d %H:%M", time.localtime(newest)),
            time.strftime("%m-%d %H:%M", time.localtime(exe_mtime))))
    return False, f"源码不比 {exe.name} 新"

def start_server(zig: str, remielle: Path, wait_s: int = 90) -> bool:
    """起服务端，**带可见窗口**，让战斗结算报告（伤害占比）能看见。

    ★ 为什么要开窗口：remielle 的 gamesv 在每场战斗结束会往 stderr 打
      `=== Battle Result ===` + 每个角色的 `[ DMG x% | Daze y% | ... ]`
      （gamesv/src/messaging/handlers/quest.zig 的 endBattle）。
      之前用 CREATE_NO_WINDOW + 重定向，这份报告就没人看得见了 —— 用户明确说"丢失了"。
    ★ 但又不能只开窗口：工具要读日志（/api/log、/api/battle/last），所以走
      `server_console.py`（窗口 + 日志双写，等价 tee）。
    """
    if server_running(remielle):
        print("[*] 服务端已经在跑（新端 TCP 12401+20501 / 旧端 UDP 20501+15810 已 bind），直接复用。")
        print("    ⚠ 但战斗结算报告只打在**当时的那个窗口**里；看不见就关掉重开本脚本。")
        return True

    log = find_game_root(remielle, load_cfg()) / f"server_{time.strftime('%Y%m%d_%H%M%S')}.err"
    console = ROOT / "server_console.py"
    print(f"[*] 起服务端（可见窗口）：{console.name}  (日志 → {log})")
    print("    窗口里会实时打印每场战斗的 [ DMG / Daze / Anomaly / Heal / Shield ] 占比")

    # 给窗口一个独立的控制台（CREATE_NEW_CONSOLE），脚本退出后它还在
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)

    try:
        # ★ 用 python.exe（不是 pythonw.exe）起控制台：
        #   pythonw 没有控制台子系统，CREATE_NEW_CONSOLE 也开不出窗口 ——
        #   用户会遇到「服务端在跑但找不到窗口，关都关不掉」。
        py = Path(sys.executable)
        py_console = py.with_name("python.exe")
        exe = str(py_console) if py_console.is_file() else str(py)

        proc = subprocess.Popen(
            [exe, str(console),
             "--zig", zig, "--remielle", str(remielle), "--log", str(log)],
            cwd=str(ROOT), creationflags=flags, close_fds=True,
        )
        # 记下 pid，方便 app.py / 用户后续管理
        try:
            (ROOT / ".server_pid").write_text(str(proc.pid), encoding="utf-8")
        except OSError:
            pass
        print(f"    控制台窗口 pid={proc.pid}（关那个窗口 = 停服务端）")
    except Exception as e:  # noqa: BLE001
        print(f"[!] 启动失败：{e}")
        return False

    # ★★★ 2026-12-09（三）：等就绪也**不按端挑端口**了。
    #   以前：新端要求 TCP 12401 与 20501 **都**通、旧端要求 UDP 20501+15810 都通，
    #   判端一错就永远等不到 → 90 秒后报「服务端没起来」，可它其实早就起来了。
    #   现在只有一个判据 server_ready()：20501 或 12401 有在听就算起来了
    #   （两代至少都会守其中一个）。日志里的 "waiting for" 仍然打出来供排障，但不再当闸门。
    deadline = time.time() + wait_s
    ready = 0
    while time.time() < deadline:
        time.sleep(2)
        if log.exists():
            try:
                ready = log.read_text(encoding="utf-8", errors="replace").count("waiting for")
            except OSError:
                ready = 0
        if server_ready():
            print(f"    日志 waiting-for {ready} 条 · TCP "
                  + " ".join(f"{pp}={'yes' if port_open_tcp(pp) else 'NO'}"
                             for pp in READY_TCP_PORTS))
            print("[+] 服务端已就绪（看那个标题含服务端的窗口）。")
            return True

    print(f"[!] 服务端没起来。日志尾部（{log}）：")
    if log.exists():
        try:
            for line in log.read_text(encoding="utf-8", errors="replace").splitlines()[-20:]:
                print("    | " + line)
        except OSError:
            pass
    return False


def client_args(cfg: dict) -> list[str]:
    """本机专属的客户端启动参数（来自 config.json 的 `client_args`）。

    ★ 为什么放在 config.json 而不是代码里（2026-11-08 用户要求）：
      用户原话：「我这一键启动为了给朋友做，搞得我自己的启动参数都没有了，
                 给我本机单独设置一下一键启动行吗，我需要 dlss 参数 F:\\3.2\\go2k.bat」
      他以前的启动方式就是双击 `go2k.bat`：
          remielle.exe -screen-width 2560 -screen-height 1200 -screen-fullscreen 0 -use-d3d12
      而 `launch.py` 的 `open_client()` 只 `Start-Process <exe>`，**一个参数都不传** ——
      于是「一键启动」反而把他自己的 2K 窗口化 + D3D12(DLSS) 参数弄丢了。
      config.json 是**每台机器私有**的（发版/更新永远不覆盖它），
      所以把参数放这里 = 本机独有、不影响朋友、也不会被下一次更新冲掉。
    """
    raw = cfg.get("client_args")
    if isinstance(raw, str):
        # 允许写成一行字符串（方便手改）：按空白切，支持带引号的项
        import shlex
        try:
            return shlex.split(raw, posix=False)
        except ValueError:
            return raw.split()
    if isinstance(raw, list):
        return [str(x) for x in raw if str(x) != ""]
    return []


def open_client(game_root: Path, exe: Path, extra_args: list[str] | None = None) -> bool:
    """拉起客户端。remielle.exe 的 manifest 是 requireAdministrator，
    必须走 ShellExecute（会自动弹 UAC），直接 CreateProcess 会报 error 740。

    `extra_args` 来自 config.json 的 `client_args`（本机专属，如 DLSS/分辨率参数）。
    """
    import_args = list(extra_args or [])
    shown = " ".join([exe.name] + import_args)
    print(f"[*] 开客户端：{shown}")
    if import_args:
        print(f"    （带参数启动，来自 config.json 的 client_args）")

    # ★ 参数必须用 -ArgumentList 传，而且要传**单个字符串**：
    #   `-ArgumentList '-a' 'b'` 会被 PowerShell 当成「多个位置参数」直接报
    #   "A positional parameter cannot be found that accepts argument '-a'"（实测踩到）。
    #   正确做法是把参数拼成一整条命令行字符串，含空格的项自己加双引号。
    if import_args:
        def _q(a: str) -> str:
            if a == "" or any(c in a for c in ' \t"'):
                return '"' + a.replace('"', '\\"') + '"'
            return a

        # 外层用**双引号**包整条命令行；PowerShell 单引号字符串里的双引号是字面量，恰好合适
        cmdline = " ".join(_q(a) for a in import_args)
        arg_part = ' -ArgumentList "' + cmdline.replace('"', '`"') + '"'
    else:
        arg_part = ""
    ps = (
        f"$ErrorActionPreference='Stop'; "
        f"Start-Process -FilePath '{exe}' -WorkingDirectory '{game_root}'"
        f"{arg_part} -Verb RunAs"
    )
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                           capture_output=True, text=True, timeout=60)
        if r.returncode == 0:
            print("[+] 已拉起（UAC 点「是」后进游戏；登录走 127.0.0.1 私服）。")
            return True
        print(f"[!] Start-Process 失败（rc={r.returncode}）：{(r.stderr or '').strip()}")
    except Exception as e:  # noqa: BLE001
        print(f"[!] 提权启动异常：{e}")

    # 兜底：os.startfile 也是 ShellExecute，同样会弹 UAC
    #   ★ 注意 os.startfile 支持第二个参数当**命令行**（不是参数列表）
    try:
        cwd = os.getcwd()
        os.chdir(game_root)
        try:
            if import_args:
                os.startfile(str(exe), "open", " ".join(import_args))  # type: ignore[attr-defined]
            else:
                os.startfile(str(exe))  # type: ignore[attr-defined]
        finally:
            os.chdir(cwd)
        print("[+] 已拉起（走 os.startfile 兜底）。")
        return True
    except Exception as e:  # noqa: BLE001
        print(f"[!] 兜底也失败：{e}")
        print("    手动双击这个文件即可：" + str(exe))
        return False


# ---------------------------------------------------------------- 3.5.2 打包运行时（多 exe）
# ★★ 2026-12-13：kaysanrooms 3.5.2 不再是「源码树 + zig build + 单 exe」那套，而是
#   our-run 这种**打包运行时**：bin/ 下 dpsv/sdksv/gamesv 三个 exe + 一个 Python 资源镜像，
#   由 scripts/Start-Services.ps1 一把拉起，Play.ps1 再起客户端和 Watch-Game.ps1（关游戏自动停）。
#   选中包后由目录结构确定脚本，不能信任上一次安装留下的 service_script：
#     · 起服务端 = 调 Start-Services.ps1（四个服务 + 就绪等待）
#     · 起客户端 = 仍由 launch.py 带 config.json 的 client_args（用户明确不能丢）
#     · 关游戏自动停 = 起 Watch-Game.ps1（和 Play.ps1 同一条链）


def package_service_script(cfg: dict) -> Path | None:
    """优先按实际选中包找；遗留的 service_script 不允许覆盖其他安装。"""
    selected = str(cfg.get("remielle") or "").strip()
    if selected:
        root = Path(selected)
        if not locate.is_kaysan_package(root):
            return None
        p = root / "scripts/Start-Services.ps1"
    else:
        p = Path(str(cfg.get("service_script") or "").strip())
    return p if p.is_file() else None


def start_package_services(script: Path, game_root: Path, wait_s: int = 90) -> bool:
    """调 Start-Services.ps1 起四个服务。脚本自己会等到就绪（内部 30 秒上限）。"""
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
           "-ClientPath", str(game_root)]
    print("[*] 起 3.5.2 服务端：" + " ".join(cmd))
    try:
        proc = subprocess.run(cmd, cwd=str(script.parent.parent), timeout=max(120, int(wait_s) + 60))
    except subprocess.TimeoutExpired:
        print("[!] Start-Services.ps1 超时")
        return False
    except Exception as e:  # noqa: BLE001
        print(f"[!] Start-Services.ps1 起不来：{e}")
        return False
    if proc.returncode != 0:
        print(f"[!] Start-Services.ps1 退出码 {proc.returncode}")
        return False
    return locate.active_kaysan_root() == script.parent.parent.resolve()


def start_game_watcher(script: Path) -> bool:
    """起 Watch-Game.ps1（隐藏窗口）：游戏退出后自动 Stop-Services。"""
    watch = script.with_name("Watch-Game.ps1")
    if not watch.is_file():
        print(f"[!] 没找到 {watch.name} —— 关游戏后服务端不会自动停")
        return False
    try:
        subprocess.Popen(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(watch)],
            cwd=str(script.parent.parent),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            close_fds=True,
        )
        print("[*] 已挂 Watch-Game.ps1：关游戏后自动停服务端")
        return True
    except Exception as e:  # noqa: BLE001
        print(f"[!] Watch-Game.ps1 起不来：{e}")
        return False


def package_main(args, cfg: dict, script: Path) -> int:
    """3.5.2 打包运行时的 main：不 zig build，只起服务 + 带 client_args 拉客户端。"""
    print("=" * 60)
    print("  绝区零本地服 · 3.5.2 打包运行时（Start-Services.ps1）")
    print("=" * 60)
    game_root_raw = str(cfg.get("game_root") or "").strip()
    game_root = Path(game_root_raw) if game_root_raw else Path()
    if not game_root_raw or not game_root.is_dir():
        print(f"[!] config.json 的 game_root 不存在：{game_root_raw or '(空)'}")
        return 1
    print(f"[*] 运行时  : {script.parent.parent}")
    print(f"[*] 游戏根  : {game_root}")
    exe, why = find_client(game_root, cfg)
    print(f"[*] 客户端  : {exe if exe else '(未找到)'}  {why}")
    _ca = client_args(cfg)
    print(f"[*] 启动参数: {' '.join(_ca) if _ca else '(无)'}   （config.json 的 client_args）")
    active = locate.active_kaysan_root()
    _srv = active == script.parent.parent.resolve()
    print(f"[*] 服务端  : {'在跑' if _srv else '没在跑'}")
    if args.check:
        print("\n(--check：到此为止，什么都没动)")
        return 0
    if args.build_only:
        print("[*] 打包运行时没有编译步骤（--build-only 直接返回）")
        return 0

    if not _srv and (active or args.no_server or server_ready()):
        print("[!] 没有确认当前包的服务归属，请检查是否有其他服务占用端口，已取消启动。")
        return 2
    force_client = False if args.no_client else (True if args.client else None)
    open_game = should_open_client(cfg, force_client)
    if open_game and not exe:
        print(f"[!] {why}")
        return 3
    if not args.no_server:
        if _srv:
            print("[*] 服务端已在跑：跳过 Start-Services.ps1")
        else:
            if not start_package_services(script, game_root, args.wait):
                return 2
    else:
        print("[*] --no-server：跳过服务端")

    if open_game:
        # 先挂 watcher 再拉客户端：客户端一退出就停服务，避免漏掉极短的会话
        if not args.no_server:
            start_game_watcher(script)
        if not open_client(game_root, exe, client_args(cfg)):
            return 3
    else:
        why2 = ("--no-client" if args.no_client else f"config.json 里的 {LAUNCH_GAME_KEY}=false")
        print(f"[*] 跳过客户端（{why2}）")
    print("\n[✓] 3.5.2 打包运行时就绪。")
    return 0


# ---------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser(description="一键编译 + 起服务端 + 开客户端")
    ap.add_argument("--check", action="store_true", help="只探测并打印，不做任何改动")
    ap.add_argument("--build-only", action="store_true",
                    help="只探测 + 编译（不碰服务端和客户端）。给 start.bat 复用")
    ap.add_argument("--no-build", action="store_true", help="跳过 zig build")
    ap.add_argument("--no-server", action="store_true", help="不起服务端")
    ap.add_argument("--no-client", action="store_true", help="不开客户端（强制关）")
    ap.add_argument("--client", action="store_true",
                    help="这次强制开客户端（覆盖 config.json 的 launch_game）")
    ap.add_argument("--yes", action="store_true", help="需要下载 zig 时不再询问")
    ap.add_argument("--force-build", action="store_true",
                    help="无条件 zig build（默认只在 exe 缺失/比源码旧时才编；"
                         "服务端在跑时编译大概率 AccessDenied，因为 exe 被锁）")
    ap.add_argument("--wait", type=int, default=90, help="等服务端就绪的秒数（默认 90）")
    args = ap.parse_args()

    if args.build_only:
        # start.bat 只想要"编译好"，服务端和客户端它自己安排
        args.no_server = True
        args.no_client = True

    cfg = load_cfg()
    paths = resolve_more(cfg)
    selected = paths.get("remielle")
    remielle = Path(selected) if selected else None
    if remielle and locate.is_kaysan_package(remielle):
        cfg = dict(cfg, remielle=selected, game_root=paths.get("game_root"))
        script = package_service_script(cfg)
        if not script:
            print(f"[!] kaysanrooms 缺少 {remielle / 'scripts/Start-Services.ps1'}，请补齐上游运行包")
            return 1
        return package_main(args, cfg, script)
    if not remielle:
        print("[!] 没探测到 remielle 目录。")
        print("    做法一：在 config.json 里写 {\"remielle\": \"D:\\\\你的\\\\remielle\"}"
              "（也可以写 game_root，一行搞定客户端）")
        print("    做法二：删掉 config.json 里的 remielle 字段，让工具自动扫盘")
        print("    做法三：set REMEILLE=D:\\你的\\remielle 再跑")
        print("    做法四：双击 start.bat 起工具，点顶部「路径」按钮手动指定（会写进 config.json）")
        return 1
    game_root = find_game_root(remielle, cfg)
    print(f"[*] remielle: {remielle}")
    print(f"[*] 游戏根  : {game_root}")
    for pb in (paths.get("problems") or []):
        print(f"[!] {pb}")

    zig, _ = find_zig(remielle)
    if zig:
        print(f"[*] zig     : {zig}  (version {zig_version(zig)})")
    else:
        print("[*] zig     : 未找到（下面会提示下载）")

    exe, exe_src = find_client(game_root, cfg)
    print(f"[*] 客户端  : {exe if exe else '(未找到)'}  {exe_src}")
    _ca = client_args(cfg)
    if _ca:
        print(f"[*] 启动参数: {' '.join(_ca)}   （config.json 的 client_args）")
    else:
        print("[*] 启动参数: （无）—— 想在启动时传参就在 config.json 加 \"client_args\": [...]")
    # ★ 2026-12-07（下）：这行以前只印「在跑 / 没在跑」，朋友看到「没在跑」时无从判断
    #   是真没起、还是我们问错了端口。现在把**判据**一起印出来（哪个端口通/不通）。
    _srv = server_running(remielle)
    # ★★★ 2026-12-09（三）：这里以前按端挑两组端口印（新端印 TCP、旧端印 UDP），
    #   而判端本身就会错 —— 排障时看到的是假的。现在**只印实际判的那两个**。
    try:
        _probe = " ".join(f"TCP {p}={'y' if port_open_tcp(p) else 'N'}" for p in READY_TCP_PORTS)
    except Exception:  # noqa: BLE001
        _probe = "?"
    print(f"[*] 服务端  : {'在跑' if _srv else '没在跑'}  （{_probe}）")
    try:
        import locate as _loc_status
        _edition = _loc_status.edition_of(remielle)
        _cex = (_loc_status.server_exe_in(remielle) if _edition == _loc_status.EDITION_NEW
                else _loc_status.rmctl_in(remielle))
    except Exception:  # noqa: BLE001
        _edition, _cex = "legacy", None
    _target_name = "cecilia.exe" if _edition == "cecilia" else "rmctl.exe / gamesv serve-all"
    print(f"[*] 服务端  : {_cex or _target_name}  {'OK' if _cex and _cex.is_file() else '(需编译或启动)'}")

    if args.check:
        print("\n(--check：到此为止，什么都没动)")
        return 0

    # 1) zig
    # 新端以服务端 exe 的 mtime 判需不需要编译；旧端没有单体服务端 exe，
    # 用 build 安装的 rmctl.exe 作为源码构建新鲜度标记，启动本身走 serve-all。
    try:
        import locate as _loc3
        if _loc3.edition_of(remielle) == _loc3.EDITION_NEW:
            built_exe = _loc3.server_exe_in(remielle) or (remielle / "zig-out" / "bin" / "cecilia.exe")
        else:
            _legacy_artifacts = (remielle / "zig-out" / "bin" / "gamesv.exe",
                                 _loc3.rmctl_in(remielle))
            built_exe = next((p for p in _legacy_artifacts if p.is_file()), _legacy_artifacts[0])
    except Exception:  # noqa: BLE001
        built_exe = remielle / "zig-out" / "bin" / "rmctl.exe"
    if not (args.no_build and built_exe.is_file()):
        zig = ensure_zig(remielle, args.yes)
        if not zig:
            print("[!] 没有 zig，编译不了。（--no-build 可以跳过这一步）")
            return 1

    # 2) build
    #   ★★ 2026-12-07 两个真 bug（用户报「这个为何每次进去都要编译 / 编完了又进不去游戏」）：
    #     ① **服务端在跑时绝不能编译**：新端服务端就是 zig-out/bin/cecilia.exe 本身，
    #        install 要覆盖它 → Windows 拒绝（实测 AccessDenied，退出码 1）→ 这里 return 1
    #        → 服务端没起、客户端也没开。
    #     ② 没改源码时也不该编：先比 exe 与源码的 mtime（needs_rebuild）。
    serving = server_running(remielle)
    if args.no_build:
        print("[*] --no-build：跳过编译")
        if zig is None:
            zig, _ = find_zig(remielle)
    elif serving and not args.force_build:
        print("[*] 服务端已经在跑：跳过 zig build（运行中的 cecilia.exe 被锁，编译必然失败）。")
        print("    真要重编：先关掉服务端窗口再跑一次，或加 --force-build 强试。")
    else:
        want, why = needs_rebuild(remielle, built_exe)
        if want or args.force_build:
            print(f"[*] 需要编译：{why}" if want else "[*] --force-build：强制编译")
            if not run_zig_build(zig, remielle):
                return 1
        else:
            print(f"[*] 跳过 zig build：{why}（要强制重编加 --force-build）")

    # 3) 服务端
    if not args.no_server:
        if not zig:
            print("[!] 起服务端也要 zig（旧端 serve-all 是 run 步骤；新端没编译时要先 build）。")
            return 2
        if not start_server(zig, remielle, args.wait):
            return 2
    else:
        print("[*] --no-server：跳过服务端")

    # 4) 客户端
    # ★ 2026-11-19：默认不再「工具启动就把游戏也拽起来」。只看 config.json 的 launch_game
    #   （缺省时按老安装迁移）：改盘子的朋友可能压根不用这个私服客户端，或者用 XXMI 之类的
    #   自己的启动器。要玩就在界面里点「▶ 启动游戏」，那条路会带 --client 强制开。
    force_client = False if args.no_client else (True if args.client else None)
    if should_open_client(cfg, force_client):
        if not exe:
            print(f"[!] 找不到 cecilia 客户端。把 cecilia-bootstrap.exe 和 harp.dll 放在 {game_root} 里（和 ZenlessZoneZeroBeta.exe 同目录）。")
            return 3
        # 本机专属启动参数（DLSS / 分辨率 / 窗口化）从 config.json 的 client_args 来
        ex_args = client_args(cfg)
        if not open_client(game_root, exe, ex_args):
            return 3
    else:
        why = ("--no-client" if args.no_client
               else f"config.json 里的 {LAUNCH_GAME_KEY}=false")
        print(f"[*] 跳过客户端（{why}）")
        print("    只改盘子不用开游戏；想玩就点工具里的「▶ 启动游戏」，或把「随启动游戏」开关打开。")

    print("\n[✓] 全套就绪。游戏里登录应指向 127.0.0.1 私服。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
