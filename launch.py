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
    """按 remielle/cecilia 属于哪一代端返回需要的 zig 版本。

    ★ 2026-11-14：旧端（remielle-legacy）要 0.16.0，新端要 0.17.x。
    ★★ 2026-12-06 订正：**别硬编码新端的次版本号**。
      cecilia 的 \`build.zig.zon\` 里写着 \`minimum_zig_version = "0.17.1"\`，
      而 3.4.x 时代是 0.17.0 —— 写死 0.17.0 会在升级后挑到错版本、编译失败。
      所以先读 build.zig.zon，读不到才回落到常量。
    """
    try:
        import locate
        rem = Path(remielle)
        if locate.edition_of(rem) != locate.EDITION_NEW:
            return ZIG_VERSION_LEGACY
    except Exception:  # noqa: BLE001
        return ZIG_VERSION_LEGACY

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


# 两代端的端口布局不同：
#   legacy    : sdksv TCP 20100 + dpsv TCP 12401 + gamesv UDP 20501 + ctl UDP 15810
#   remielle2 : http TCP 12401 + gateway **TCP** 20501（没有 ctl，没有 sdksv）
# 这里给两套；真正判断时用 ports_for(edition)。
TCP_PORTS = (12401, 20100)
UDP_PORTS = (20501, 15810)
NEW_TCP_PORTS = (12401, 20501)
NEW_UDP_PORTS = ()


def ports_for(remielle: Path) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """返回 (tcp_ports, udp_ports)。"""
    try:
        import locate
        if locate.edition_of(Path(remielle)) == locate.EDITION_NEW:
            return NEW_TCP_PORTS, NEW_UDP_PORTS
    except Exception:  # noqa: BLE001
        pass
    return TCP_PORTS, UDP_PORTS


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
    """返回 (要执行的文件, 说明)。

    ★★ 本机有**两条互斥的启动链**（2026-12-06 用户说明，别再混用）：
      · kaysan.exe  → 注入 zzzanalpromax.dll（战斗日志，给战绩卡用）
      · go2k.bat / cecilia-bootstrap.exe → 注入 harp.dll（连 cecilia 私服，玩游戏必须用这条）
      **两者不能同时用**（两个 loader 各注一份补丁，必冲突）。

    探测顺序（先看出的是哪一代端）：
      新端（cecilia）: cecilia-bootstrap.exe > remielle.exe > 原版 exe
      旧端（legacy） : remielle.exe（thaumiel loader）> kaysan.exe > 原版 exe

    config.json 的 client_exe 仍然可以覆盖（本机专属）。写相对游戏根或绝对路径都行；
    文件不存在就当没配、回退自动探测（并在终端说一句）。
    """
    forced = str((cfg or {}).get("client_exe") or "").strip()
    if forced:
        cand = Path(forced)
        if not cand.is_absolute():
            cand = game_root / forced
        if cand.is_file():
            return cand, f"{cand.name}（config.json 的 client_exe）"
        print(f"[!] config.json 的 client_exe 指向 {cand}，但文件不存在 —— 回退自动探测")

    # 新端：cecilia 的客户端补丁叫 harp，loader 是 cecilia-bootstrap.exe
    try:
        import locate
        is_new = (locate.edition_of(game_root) == locate.EDITION_NEW
                  or locate.edition_of(Path(str((cfg or {}).get("cecilia") or game_root)))
                  == locate.EDITION_NEW)
    except Exception:  # noqa: BLE001
        is_new = False
    if is_new:
        for name, why in (
            ("cecilia-bootstrap.exe", "cecilia-bootstrap.exe（harp loader，连 cecilia）"),
            ("remielle.exe", "remielle.exe（harp loader 的旧名）"),
        ):
            cand = game_root / name
            if cand.is_file():
                return cand, why
        client = game_root / "ZenlessZoneZeroBeta.exe"
        if client.is_file():
            return client, ("ZenlessZoneZeroBeta.exe"
                            "（⚠ 没找到 cecilia-bootstrap.exe，原版客户端连不上私服）")
        return None, "未找到"

    loader = game_root / "remielle.exe"
    if loader.is_file():
        return loader, "remielle.exe（thaumiel loader）"
    kaysan = game_root / "kaysan.exe"
    if kaysan.is_file():
        return kaysan, "kaysan.exe（战斗日志 loader —— 注意它不连私服）"
    client = game_root / "ZenlessZoneZeroBeta.exe"
    if client.is_file():
        return client, "ZenlessZoneZeroBeta.exe（⚠ 没找到 loader，这是原版客户端）"
    # 兜底：游戏根里只有 _Data 目录时，exe 可能在上一层（某些装法）
    up = game_root.parent
    for name in ("remielle.exe", "cecilia-bootstrap.exe", "ZenlessZoneZeroBeta.exe"):
        cand = up / name
        if cand.is_file():
            return cand, f"{name}（在上一层的 {up}）"
    return None, "未找到"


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


def port_open_tcp(port: int) -> bool:
    """TCP 端口有没有在 listen（直接 connect 一次，比 Get-NetTCPConnection 快）。"""
    import socket as _socket
    try:
        with _socket.create_connection(("127.0.0.1", port), timeout=1.5):
            return True
    except OSError:
        return False


def server_running(remielle: Path | None = None) -> bool:
    """服务端在不在跑。

    ★ 2026-11-14：旧端靠 ctl UDP 15810 判断；**新端没有 ctl**，只能看 gateway 的 TCP 20501。
      （别拿 15810 判新端 —— 它永远不通，脚本会误以为服务端没起，反复重开。）
    """
    tcp, udp = ports_for(remielle) if remielle else (TCP_PORTS, UDP_PORTS)
    if udp:
        return all(port_open_udp(p) for p in udp)
    # 新端：http 12401 与 gateway 20501 都在才算齐
    return all(port_open_tcp(p) for p in tcp)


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
        import locate
        is_new = locate.edition_of(remielle) == locate.EDITION_NEW
    except Exception:  # noqa: BLE001
        is_new = False
    if is_new:
        exe = remielle / "zig-out" / "bin" / "cecilia.exe"
        print(f"    cecilia: {exe}  {'OK' if exe.is_file() else '缺失!'}"
              "（新端没有 rmctl，危局期数只能改 defaults/cecilia.zon 后重编）")
    else:
        rmctl = remielle / "zig-out" / "bin" / "rmctl.exe"
        print(f"    rmctl: {rmctl}  {'OK' if rmctl.is_file() else '缺失!'}")
    return True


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
        print("[*] 服务端已经在跑（15810/udp 已 bind），直接复用。")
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

    # ★ 2026-11-14：两代端的就绪信号不同 ——
    #   旧端：日志里 3 条 "waiting for"（dpsv/sdksv/gamesv）+ 两个 UDP 端口
    #   新端：只有一条 "waiting for dispatch and sdk requests" + "gateway is listening at tcp://"，
    #         端口全是 TCP（没有 ctl UDP 15810）。拿旧判据判新端会永远"没起来"。
    want_tcp, want_udp = ports_for(remielle)
    is_new = not want_udp
    deadline = time.time() + wait_s
    ready = 0
    while time.time() < deadline:
        time.sleep(2)
        if log.exists():
            try:
                txt = log.read_text(encoding="utf-8", errors="replace")
                ready = txt.count("waiting for")
                if is_new and "gateway is listening" in txt:
                    ready = max(ready, 3)      # 新端只有 1 条 waiting，靠 gateway 那条补齐
            except OSError:
                ready = 0
        probe = port_open_tcp if is_new else port_open_udp
        ports = want_tcp if is_new else want_udp
        if ready >= 3 and all(probe(pp) for pp in ports):
            break

    probe = port_open_tcp if is_new else port_open_udp
    ports = want_tcp if is_new else want_udp
    ok_map = {pp: probe(pp) for pp in ports}
    kind = "tcp" if is_new else "udp"
    print(f"    waiting-for {ready}/3 · {kind} " +
          " ".join(f"{pp}={'yes' if v else 'NO'}" for pp, v in ok_map.items()))
    if ready >= 3 and all(ok_map.values()):
        print("[+] 服务端已就绪（看那个标题含 remielle 服务端的窗口）。")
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
    ap.add_argument("--wait", type=int, default=90, help="等服务端就绪的秒数（默认 90）")
    args = ap.parse_args()

    if args.build_only:
        # start.bat 只想要"编译好"，服务端和客户端它自己安排
        args.no_server = True
        args.no_client = True

    print("=" * 60)
    print("  绝区零本地服 · 一键启动（探测模式，不写死路径）")
    print("=" * 60)

    cfg = load_cfg()
    paths = resolve_more(cfg)
    remielle = find_remielle(cfg)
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
    print(f"[*] 服务端  : {'在跑' if server_running(remielle) else '没在跑'}")
    try:
        import locate as _loc
        _is_new = _loc.edition_of(remielle) == _loc.EDITION_NEW
    except Exception:  # noqa: BLE001
        _is_new = False
    if _is_new:
        _cex = remielle / "zig-out" / "bin" / "cecilia.exe"
        print(f"[*] 服务端  : cecilia.exe  {'OK' if _cex.is_file() else '(还没编译)'}"
              "  · 新端无 rmctl，危局期数改 defaults/cecilia.zon 后重编")
    else:
        rmctl = remielle / "zig-out" / "bin" / "rmctl.exe"
        print(f"[*] rmctl   : {rmctl}  {'OK' if rmctl.is_file() else '(还没编译)'}")

    if args.check:
        print("\n(--check：到此为止，什么都没动)")
        return 0

    # 1) zig
    if not (args.no_build and rmctl.is_file()):
        zig = ensure_zig(remielle, args.yes)
        if not zig:
            print("[!] 没有 zig，编译不了。（--no-build 可以跳过这一步）")
            return 1

    # 2) build
    if not args.no_build:
        if not run_zig_build(zig, remielle):
            return 1
    else:
        print("[*] --no-build：跳过编译")
        if zig is None:
            zig, _ = find_zig(remielle)

    # 3) 服务端
    if not args.no_server:
        if not zig:
            print("[!] 起 serve-all 也需要 zig（它是个 run 步骤，不产出 exe）。")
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
            print(f"[!] 找不到客户端。把 remielle.exe 放在 {game_root} 里（和 ZenlessZoneZeroBeta.exe 同目录）。")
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
