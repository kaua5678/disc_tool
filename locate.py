# -*- coding: utf-8 -*-
"""remielle / 游戏根目录自动探测 + 手动路径识别。

为什么需要：config.json 里写死的路径只对一台机器有效。给别人用时对方的
remielle 可能在任何盘、任何目录名，常见几种层次：

    D:\\zzz\\3.2\\remielle          ← 游戏根 D:\\zzz\\3.2，remielle 在里面一层
    D:\\zzz\\remielle
    E:\\games\\zzz\\3.4.1\\remielle

★ 2026-11 修的真 bug：旧版只扫「盘符 → 命中名字的第 1 层 → 它们的直接子目录」，
  也就是**最深 2 层**，而且从不检查「候选目录下的 remielle 子目录」。
  于是 `D:\\zzz\\3.2\\remielle` 这种（remielle 在第 3 层）永远扫不到，
  用户看到的症状就是「路径找错了 / 客户端没找到」。
  现在改成：按名字优先级做**有预算的广度搜索**（默认最多 6 层 / 8 秒 / 6 万目录），
  并且在每一层都顺手认「本目录是游戏根，remielle 在它下面」。

判定一个目录是不是 **remielle 根**，看它有没有这些特征（任意一条即可）：
    <dir>/zig-out/bin/rmctl.exe                    ← 已编译的 rmctl（最可靠）
    <dir>/Persistent/LocalStorage                  ← 存档目录
    <dir>/assets/filecfg/AvatarBaseTemplateTb.zon  ← 资源表
    <dir>/gamesv/config.zon                        ← 源码

判定 **游戏根**（客户端和 remielle 的上一层）：
    <dir>/remielle.exe 或 <dir>/ZenlessZoneZeroBeta.exe 或 <dir>/version_info
    （并且通常 <dir>/remielle 是个 remielle 根）

找不到也不报错：工具本身能离线导入/导出，只是不能读写本机存档。

命令行排查：
    python locate.py                 # 只读当前配置 + 自动探测
    python locate.py D:\\zzz\\3.2      # 识别一个路径（游戏根 / remielle / 存档目录都行）
    python locate.py --scan          # 扫盘并列出所有候选
"""
from __future__ import annotations

import json
import os
import string
import time
from collections import deque
from pathlib import Path

# remielle 根目录的特征文件：强特征（源码/编译产物/资源表）与弱特征分开。
# ★ 只有 Persistent/LocalStorage 不能证明是 remielle：客户端的
#   `ZenlessZoneZeroBeta_Data\Persistent\LocalStorage` 也有这个目录，
#   2026-11 实测被误认成 remielle 根（候选里出现 "…Beta_Data"）。所以弱特征
#   必须配合「不像客户端数据目录」或另一个特征才算。
STRONG_MARKERS = (
    ("zig-out", "bin", "rmctl.exe"),
    ("assets", "filecfg", "AvatarBaseTemplateTb.zon"),
    ("gamesv", "config.zon"),
    # ★ 2026-11-14 新端（xeon 重写版，单 exe）：模板是客户端原始 FlatBuffers，
    #   放在 assets/TemplateTb/*.bin，没有 filecfg。见 docs/devlog/2026-11-14.md
    ("assets", "TemplateTb", "AvatarBaseTemplateTb.bin"),
    # 2026-11-29 上游把项目改名 cecilia：defaults/remielle.zon -> defaults/cecilia.zon
    ("defaults", "cecilia.zon"),
    ("defaults", "remielle.zon"),
    # ★★ 2026-12-08：**standalone 整合包**（朋友包 zzz-prive-3.5.1-friend.zip 的布局）：
    #   只有 cecilia.exe + **根目录**的 cecilia.zon，没有任何源码标志。
    #   ★ 之前靠 "cecilia-storage/players"（弱特征）才能认出来，但那是
    #     **服务端首次启动后**才生成的目录 —— 朋友刚拿到包、还没启动服务端时
    #     整个目录只有 cecilia.exe + cecilia.zon → is_remielle_root=False
    #     → 扫盘扫不到、手工指定也被拒 → 「工具认不出我的服务端」。
    #   这条把 standalone 布局提成**强特征**，首次启动前也能认。
    ("cecilia.exe",),
    ("cecilia.zon",),
    # ★★ 2026-12-13：kaysanrooms 3.5.2 多 exe 包（our-run）：
    #   bin/remielle-{dpsv,sdksv,gamesv}.exe + runtime/Persistent/LocalStorage，
    #   没有 cecilia.exe / 源码标志。不加这条，config 的 remielle 会被判「不是服务端目录」
    #   → 自动探测又跑回旧的 F:\3.2\cecilia，配置等于没改。
    ("bin", "remielle-gamesv.exe"),
    ("bin", "remielle-dpsv.exe"),
)
WEAK_MARKERS = (
    ("Persistent", "LocalStorage"),
    # 新端的存档根（<启动目录>/cecilia-storage/players/<uid>.bin）；
    # 本身也可能是「只有存档没有源码」的目录，所以算弱特征。
    # ★★ 2026-12-06 真 bug：这两条以前只看**目录在不在**，不看里面有没有档。
    #   于是 F:\\zzz_upgrade\\cecilia-storage\\players（**空的**，0 个文件，
    #   某次把服务端 cwd 设错留下的）让整个 F:\\zzz_upgrade（装着几百个日志、
    #   几个 zip、源码副本的目录）被判成「服务端根」，扫盘时 score=9 排第一，
    #   把真正的好友包压到第 4 位。
    #   ⇒ 现在要求 players 里**至少有一个 .bin** 才算（见 _has_real_saves）。
    ("cecilia-storage", "players"),
    ("remielle-storage", "players"),
)


def _has_real_saves(players_dir: Path) -> bool:
    """players 目录里有没有**真的存档**（至少一个 *.bin）。

    ★ 空目录不算 —— 见 WEAK_MARKERS 那段注释（空壳目录害得整棵树被认成服务端）。
    """
    try:
        if not players_dir.is_dir():
            return False
        for f in players_dir.iterdir():
            if f.is_file() and f.suffix.lower() == ".bin":
                return True
    except OSError:
        return False
    return False
# 兼容旧代码引用
MARKERS = STRONG_MARKERS + WEAK_MARKERS

# 游戏根（客户端所在层）的特征文件
# ★ 2026-12-06：新端客户端补丁改名 harp，loader 是 cecilia-bootstrap.exe；
#   旧的 remielle.exe 已被用户改名成 remielle.exe.legacy-350（防误用）。
GAME_MARKERS = ("cecilia-bootstrap.exe", "remielle.exe", "harp.dll",
                "ZenlessZoneZeroBeta.exe", "version_info")

# ★★★ 2026-12-06：**客户端补丁目录名**（好友包布局里那个 storyteller\）。
#   好友包是这么装的：
#       <包>\cecilia\      ← 服务端 exe + cecilia.zon + cecilia-storage\players
#       <包>\storyteller\  ← 客户端补丁：cecilia-bootstrap.exe + harp.dll
#   **真正的游戏根（ZenlessZoneZeroBeta.exe 所在层）是另一个目录。**
#   storyteller 里有 cecilia-bootstrap.exe → is_game_root() 命中 → 被当成游戏根，
#   于是工具去启动 storyteller 里的 loader —— 但那个 loader **必须复制到游戏根才生效**。
CLIENT_PATCH_DIR_NAMES = ("storyteller",)


def is_client_patch_dir(p: Path) -> bool:
    """这个目录是**客户端补丁包**，不是游戏根。

    ★ 判据用「有 loader 但没有游戏本体」：只有 cecilia-bootstrap.exe / harp.dll，
      却没有 ZenlessZoneZeroBeta.exe / version_info / *_Data。
      名字命中 CLIENT_PATCH_DIR_NAMES 直接算（好友包就是 storyteller）。
    """
    try:
        if not p.is_dir():
            return False
    except OSError:
        return False
    if p.name.lower() in CLIENT_PATCH_DIR_NAMES:
        return True
    loaders = ("cecilia-bootstrap.exe", "remielle.exe", "harp.dll", "thaumiel.dll")
    try:
        has_loader = any((p / m).is_file() for m in loaders)
    except OSError:
        return False
    if not has_loader:
        return False
    try:
        if (p / "ZenlessZoneZeroBeta.exe").is_file() or (p / "version_info").is_file():
            return False
        if any(d.is_dir() and d.name.lower().endswith("_data") for d in p.iterdir()):
            return False
    except OSError:
        pass
    return True


def find_client_patch_near(*bases: Path) -> Path | None:
    """游戏根附近有没有客户端补丁目录（供「把 loader 复制过来」的提示用）。"""
    seen: set[str] = set()
    for base in bases:
        if base is None:
            continue
        try:
            base = Path(base)
        except (TypeError, ValueError):
            continue
        dirs: list[Path] = []
        if base.is_dir():
            dirs.append(base)
            try:
                dirs.extend(sorted(d for d in base.iterdir() if d.is_dir()))
            except OSError:
                pass
        for d in dirs:
            k = str(d).lower()
            if k in seen:
                continue
            seen.add(k)
            try:
                if is_client_patch_dir(d) and client_in(d) is not None:
                    return d
            except OSError:
                continue
    return None

# remielle 可能要往下找的子目录名（游戏根下常见写法）
# 2026-11-29 上游改名 cecilia；两代可能同时装着（旧端当备份），都要认
REMIELLE_SUBDIRS = ("cecilia", "remielle", "cecilia-src", "remielle-src",
                    "remielle_master", "Remielle")

# 扫盘时优先看的目录名（小写匹配，含子串即算候选）
HINT_WORDS = ("kaysan", "our-run", "cecilia", "remielle", "zzz", "zenless", "绝区零", "3.", "game", "mihoyo",
              "hoyoverse", "zzz_upgrade", "私服", "客户端")

# 整棵跳过的大目录（进去只会浪费时间，remielle 不可能在里面）
SKIP_DIR_NAMES = {
    "windows", "$recycle.bin", "system volume information", "recovery", "perflogs",
    "node_modules", ".git", ".zig-cache", "__pycache__", "appdata", "application data",
    "config.msi", "$winreagent", "windows.old", "msocache", "temp", "tmp",
    "programdata", "packages", "driverstore", "winsxs", "installer",
}

CACHE_NAME = ".locate_cache.json"
CACHE_TTL = 3600 * 6          # 缓存 6 小时（路径还在就仍然可信）

_UNITS = ("", "k", "m", "g")


# ---------------------------------------------------------------- 目录身份

def _is_client_data_dir(p: Path) -> bool:
    """是不是客户端的数据目录（<游戏>\\ZenlessZoneZeroBeta_Data 这种）。

    这类目录里也有 Persistent/LocalStorage，但**不是** remielle——
    当成 remielle 会把 rmctl/资源表全指错地方。
    """
    name = p.name.lower()
    if name.endswith("_data"):
        return True
    try:
        # Unity 客户端数据目录的标志
        if (p / "il2cpp_data").is_dir() or (p / "StreamingAssets").is_dir():
            return True
        if (p / "globalgamemanagers").is_file() or (p / "data.unity3d").is_file():
            return True
    except OSError:
        pass
    return False


# 服务端根**自己**不该是这些名字（它们是服务端根**下面**的目录）。
# ★★ 2026-12-06 真 bug：`<cecilia>/defaults/` 里就有 cecilia.zon，而 STRONG_MARKERS
#   有一条 ("defaults", "cecilia.zon") —— 于是 `<cecilia>/defaults` 自己也被判成
#   「服务端根」，扫盘时多出一条 saveDir 指向 `<root>/defaults/cecilia-storage/players`
#   （**不存在的路径**），用户会在路径列表里看到假候选。
_NOT_SERVER_ROOT = frozenset({
    "defaults", "assets", "src", "zig-out", "bin", "gamesv", "dpsv", "sdksv",
    "cecilia-storage", "remielle-storage", "persistent", "localstorage",
    "node_modules", "__pycache__", ".git",
})


def is_kaysan_package(root: Path) -> bool:
    """认布局而非目录名；上游源码包在首次 Build.cmd 前还没有 bin。"""
    scripts = root / "scripts"
    return ((root / "bin/remielle-gamesv.exe").is_file() or
            ((scripts / "Start-Services.ps1").is_file() and
             (scripts / "resource_hotfix_352.json").is_file()))


def _package_parent(p: Path) -> Path | None:
    """仅折叠包内已知路径；备份、用户手填的独立存档目录不能向上吞并。"""
    if p.name.lower() in ("bin", "scripts", "runtime", "server") and is_kaysan_package(p.parent):
        return p.parent
    if p.name.lower() == "localstorage" and p.parent.name.lower() == "persistent":
        runtime = p.parent.parent
        if runtime.name.lower() == "runtime" and is_kaysan_package(runtime.parent):
            return runtime.parent
    return None


def active_kaysan_root() -> Path | None:
    """只查本地 rmctl 目标端口的归属，不向服务端发包，也不采信遗留的 PID 文件。"""
    if os.name != "nt":
        return None
    import subprocess
    import ctypes
    from ctypes import wintypes
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "UDP"], capture_output=True,
                             timeout=4, creationflags=subprocess.CREATE_NO_WINDOW, check=True)
        owners = {int(row[-1]) for line in out.stdout.splitlines() if len(row := line.split()) == 4
                  and row[0] == b"UDP" and row[1] in (b"127.0.0.1:15810", b"0.0.0.0:15810")}
        if len(owners) != 1:
            return None
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        handle = kernel.OpenProcess(0x1000, False, owners.pop())  # QUERY_LIMITED_INFORMATION
        if not handle:
            return None
        try:
            buf = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(len(buf))
            if not kernel.QueryFullProcessImageNameW(wintypes.HANDLE(handle), 0, buf, ctypes.byref(size)):
                return None
            exe = Path(buf.value)
        finally:
            kernel.CloseHandle(wintypes.HANDLE(handle))
        if exe.name.lower() == "remielle-gamesv.exe" and exe.parent.name.lower() == "bin":
            root = exe.parent.parent
            if is_kaysan_package(root):
                return root
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def _mirror_game(root: Path) -> Path | None:
    """直接运行 Start-Services 不一定写 client-path.txt，核对本包镜像脚本和 PID。"""
    if os.name != "nt" or not (root / "runtime/services.json").is_file():
        return None
    import re
    import subprocess
    try:
        entries = json.loads((root / "runtime/services.json").read_text(encoding="utf-8-sig"))
        pid = next(int(row["pid"]) for row in entries if row["name"] == "mirror")
        if active_kaysan_root() != root.resolve():
            return None
        cmd = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
               f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}').CommandLine")
        result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
                                capture_output=True, timeout=4, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        args = result.stdout.decode("utf-8-sig")
        script = re.escape(str((root / "scripts/client352_assets.py").resolve()))
        m = re.search(r'(?i)(?:^|\s)"?' + script + r'"?\s+--client\s+(?:"([^"]+)"|(\S+))', args)
        if m:
            game = Path(m[1] or m[2])
            if game.is_absolute() and is_game_root(game):
                return game
    except (OSError, ValueError, TypeError, KeyError, StopIteration, subprocess.SubprocessError):
        pass
    return None


def _remembered_game(root: Path) -> Path | None:
    # Play.ps1 在 Windows PowerShell 下可能用系统代码页写入中文路径。
    try:
        raw = (root / "runtime/client-path.txt").read_bytes()
        for enc in ("utf-8-sig", "utf-16", "mbcs"):
            try:
                p = Path(raw.decode(enc).strip().strip('"'))
                if p.is_absolute() and is_game_root(p):
                    return p
            except (UnicodeError, LookupError, ValueError):
                continue
    except OSError:
        pass
    return None


def _client_for_install(root: Path | None, game: Path) -> Path | None:
    if root and is_kaysan_package(root):
        exe = game / "kaysan.exe"
        return exe if exe.is_file() else None
    return client_in(game)


def is_remielle_root(p: Path) -> bool:
    """目录是否像服务端根（cecilia / 旧 remielle）。

    ★ 名字从 is_remielle_root 保留下来（到处在用），但**新端叫 cecilia** ——
      is_server_root() 是它的新名字，两个是同一个函数。

    强特征（服务端 exe / 资源表 / gamesv 源码）命中任意一条即可；
    只有「Persistent/LocalStorage」这个弱特征时，还要求它**不是**客户端数据目录
    （客户端也有同样的目录，见 _is_client_data_dir）。
    """
    try:
        if not p.is_dir():
            return False
    except OSError:
        return False
    # ★ 服务端根下面的子目录不算服务端根（defaults/ 里有 cecilia.zon，会误命中）
    if p.name.lower() in _NOT_SERVER_ROOT or _package_parent(p):
        return False
    if (p / "scripts/Start-Services.ps1").is_file() and is_kaysan_package(p):
        return True
    for parts in STRONG_MARKERS:
        try:
            if p.joinpath(*parts).exists():
                return True
        except OSError:
            continue
    if _is_client_data_dir(p):
        return False
    for parts in WEAK_MARKERS:
        try:
            cand = p.joinpath(*parts)
            # ★★ 2026-12-06：storage 类弱特征必须**真的有档** —— 空壳 players
            #   会让整棵树被认成服务端（见 WEAK_MARKERS 注释）。
            if parts[0] in ("cecilia-storage", "remielle-storage"):
                if not _has_real_saves(cand):
                    continue
            if cand.exists():
                return True
        except OSError:
            continue
    return False


# ★★★ 2026-12-06：新端口径 —— 服务端现名 **cecilia**，不是 remielle。
#   旧名字保留成别名（238 处引用先不动，但那只是兼容，不是「它还是 remielle」）。
is_server_root = is_remielle_root


def is_game_root(p: Path) -> bool:
    """目录是否像游戏根（客户端 exe / version_info 所在层）。

    ★★ 2026-12-06：**客户端补丁目录（storyteller\）不算游戏根**。
      好友包里 storyteller\ 有 cecilia-bootstrap.exe + harp.dll，
      但游戏本体（ZenlessZoneZeroBeta.exe）在**另一个目录**。
      以前它会命中 GAME_MARKERS → 被判成游戏根 → 工具去启动那个 loader，
      而那个 loader **必须复制到游戏根才生效** → 「启动不了」。
    """
    try:
        if not p.is_dir():
            return False
    except OSError:
        return False
    if is_client_patch_dir(p):
        return False
    for name in GAME_MARKERS:
        try:
            if (p / name).is_file():
                return True
        except OSError:
            continue
    return False


def find_remielle_under(p: Path) -> Path | None:
    """游戏根下面的 remielle 根（含 remielle-src 之类的变体）。"""
    # 上游解压文件夹可任意改名；只在确有客户端的游戏根找直属包。
    if (p / "kaysan.exe").is_file():
        packages = [d for d in _child_dirs(p) if is_kaysan_package(d)]
        if len(packages) == 1:
            return packages[0]
        if packages:
            active = active_kaysan_root()
            if active in packages:
                return active
    for name in REMIELLE_SUBDIRS:
        cand = p / name
        if is_remielle_root(cand):
            return cand
    return None


def rmctl_in(p: Path) -> Path:
    if is_kaysan_package(p):
        return p / "bin/rmctl.exe"
    return p / "zig-out" / "bin" / "rmctl.exe"


# ---------------------------------------------------------------- 服务端 exe 定位
#
# ★★★ 2026-12-06：**服务端 exe 在哪，只有这一份实现**（用户报「好友包启动不了」）。
#
# 新端（cecilia）的服务端 exe 有**三种**布局，别再各写一份候选列表：
#   ① 源码树     <cecilia>\zig-out\bin\cecilia.exe      ← 本机自己编译的那种
#   ② 整合包     <包>\cecilia\cecilia.exe                 ← 群友发的 standalone（exe 直接在服务端目录）
#   ③ 包根散放   <包>\cecilia.exe                         ← 更扁的装法
# 以前 server_console.build_server_cmd() / launch.py 都**只认 ①** → 好友包
# 永远 is_file()=False → 退化成 `zig build`（只编译不启动）→ 客户端连不上。
# 现在两边都调这个函数，别在调用点再写一遍候选。
SERVER_EXE_NAMES = ("cecilia.exe", "remielle.exe")


def server_exe_in(root: Path) -> Path | None:
    """服务端 exe 的路径（找不到返回 None）。

    顺序（都是「真实存在才采信」，不猜）：
      ① <root>/zig-out/bin/<name>   源码树
      ② <root>/<name>               整合包/散装（exe 和 cecilia.zon 同目录）
      ③ <root>/cecilia/<name>       包根：<包>/cecilia/cecilia.exe
      ④ <root>/remielle/<name>      旧名包根
    """
    try:
        root = Path(root)
    except (TypeError, ValueError):
        return None
    cands = []
    bindir = root / "zig-out" / "bin"
    for name in SERVER_EXE_NAMES:
        cands.append(bindir / name)
    for name in SERVER_EXE_NAMES:
        cands.append(root / name)
    for sub in NEW_SOURCE_DIR_NAMES:
        for name in SERVER_EXE_NAMES:
            cands.append(root / sub / name)
    for c in cands:
        try:
            if c.is_file():
                return c
        except OSError:
            continue
    return None



# ★ 2026-11-14：两代端并存，目录特征和存档路径都不同。
#   legacy  = 旧端（remielle-legacy，dpsv/sdksv/gamesv/rmctl 多 exe，assets/filecfg/*.zon）
#   remielle2 = 新端（xeon 重写版，单 remielle.exe，assets/TemplateTb/*.bin）
#   判据用「新端独有的文件」，别用名字猜。
EDITION_LEGACY = "legacy"
EDITION_NEW = "cecilia"

# ★★★ 2026-12-06：**新端口径改成 cecilia**（用户问「为啥新端了还用 remielle 识别」）。
#   上游 2026-11-29 就把 remielle 改名成 cecilia 了，这里却还在用 `remielle2`
#   （= 「remielle 第 2 代」），等于把新端的身份绑在旧端的名字上。
#
#   ★ 但 `"remielle2"` **必须继续认**：它被写进**已持久化的东西** ——
#      ① localStorage 草稿（index.html 的 serializeWork 存 format）
#      ② 用户 config.json 里可能留着的 edition 值
#      ③ API 响应里前端读到过的值
#     只认新名会让老草稿被判成旧端 → 音擎/盘的 uid 偏移算错 → 穿戴关系全乱
#     （2026-12-08 真踩过，见 AGENTS.md 里「草稿必须带端版本」那条）。
EDITION_NEW_ALIASES = (EDITION_NEW, "remielle2")


def normalize_edition(v: str) -> str:
    """把端标识规范化成新口径（"cecilia" / "legacy"）。

    ★ 认 `remielle2`（老值）和 `cecilia`（新值）；其他值原样返回（别瞎猜）。
    """
    s = str(v or "").strip().lower()
    if s in EDITION_NEW_ALIASES:
        return EDITION_NEW
    if s == EDITION_LEGACY:
        return EDITION_LEGACY
    return str(v or "")


def is_new_edition_value(v) -> bool:
    """这个值是不是「新端」（不管它写的是 cecilia 还是老名 remielle2）。"""
    return str(v or "").strip().lower() in EDITION_NEW_ALIASES

# ★ 2026-11-29 上游把 remielle 改名成 cecilia：storage 根 / 源码目录两个名字都要认
NEW_STORAGE_DIR_NAMES = ("cecilia-storage", "remielle-storage")
NEW_SOURCE_DIR_NAMES = ("cecilia", "remielle")

NEW_EDITION_MARKERS = (
    ("assets", "TemplateTb", "AvatarBaseTemplateTb.bin"),
    # 2026-11-29 改名后是 cecilia.zon；老的新端装还是 remielle.zon，两个都认
    ("defaults", "cecilia.zon"),
    ("defaults", "remielle.zon"),
    # ★★★ 2026-12-07（下）：**整合包 / standalone 发行版**（朋友发来的那种）
    #   只有编译产物，没有源码 —— 里面躺的是：
    #       cecilia.exe        （服务端，单进程）
    #       cecilia.zon        （配置，**在根目录**，不在 defaults/ 下）
    #       cecilia-storage/players/<uid>.bin
    #   这套布局用上面三条一个都不命中 → 被判成「旧端」→ save_dir_in 推出
    #   `Persistent/LocalStorage`（根本不存在）→ 用户看到「扫到了但用不了」。
    ("cecilia.zon",),
    ("remielle.zon",),
)


def edition_of(p: Path) -> str:
    """目录属于哪一代端。识别不出来时按 legacy 处理（保守：老逻辑不变）。

    ★ 2026-12-07（下）：除了源码树的标志（TemplateTb / defaults/*.zon），还要认
      **standalone 整合包**的布局（cecilia.exe + 根目录 cecilia.zon + cecilia-storage/players）。
      朋友那份 `cecilia-351-standalone.zip` 就是这种：一个都不命中上面三条 →
      被判成旧端 → 存档目录推成 Persistent/LocalStorage（不存在）。
    """
    try:
        if is_kaysan_package(p):
            return EDITION_LEGACY
        for parts in NEW_EDITION_MARKERS:
            if p.joinpath(*parts).exists():
                return EDITION_NEW
        # standalone：存档根就在服务端目录旁边
        for name in NEW_STORAGE_DIR_NAMES:
            if (p / name / "players").is_dir():
                return EDITION_NEW
    except OSError:
        pass
    return EDITION_LEGACY


def edition_of_save_dir(p) -> str:
    """存档目录自己说明它是哪一代（新端 players 目录 / 旧端 LocalStorage）。

    ★ 为什么要它：两代可以同时装在同一个游戏根里（旧端源码留着查旧档，cecilia 在跑）。
      只看 config 的 remielle 会把「存档已经指向 cecilia-storage」的情况判成 legacy，
      然后按 protobuf 去读 v15 → 必然报 USD_<uid>.bin 不存在。
    """
    try:
        p = Path(p)
    except (TypeError, ValueError):
        return ""
    try:
        if not p.is_dir():
            return ""
    except OSError:
        return ""
    low = p.name.lower()
    if low == "players":
        return EDITION_NEW
    if low == "localstorage":
        return EDITION_LEGACY
    try:
        if any(p.glob("USD_*.bin")):
            return EDITION_LEGACY
        if any(x.is_file() and x.suffix == ".bin" and x.stem.isdigit() for x in p.iterdir()):
            return EDITION_NEW
    except OSError:
        pass
    return ""


def save_dir_in(p: Path, edition: str | None = None) -> Path:
    """存档目录。

    legacy : <remielle>/Persistent/LocalStorage/USD_<uid>.bin（protobuf）
    new    : <remielle>/remielle-storage/players/<uid>.bin（自定义二进制）
             ★ 严格说新端的 storage 根是 **remielle.exe 的启动目录**下的
             `remielle-storage`，不一定是源码目录。`resolve_paths` / `locate_from`
             会在附近再找一遍（`find_new_storage`），这里只给默认推导。
    """
    ed = edition or edition_of(p)
    if ed == EDITION_NEW:
        # 2026-11-29 改名后默认根是 cecilia-storage；老装还在用 remielle-storage。
        # 已存在的目录优先（除非两边都在，那就用新的）。
        for name in NEW_STORAGE_DIR_NAMES:
            if (p / name).is_dir():
                return p / name / "players"
            # ★ 2026-12-07（下）：storage 根也可能在**源码目录的上一层**
            #   （cecilia.exe 从游戏根启动 → storage 落在游戏根）。
            if p.parent and (p.parent / name).is_dir():
                return p.parent / name / "players"
        return p / NEW_STORAGE_DIR_NAMES[0] / "players"
    if is_kaysan_package(p):
        return p / "runtime/Persistent/LocalStorage"
    return p / "Persistent" / "LocalStorage"


def find_all_new_storage(*bases: Path) -> list[Path]:
    """**所有**像是新端存档目录的 candidates（去重、保持顺序）。

    ★★★ 2026-12-08（用户报「存档又在偷偷改路径」）：
      机器上完全可能同时存在多个 `cecilia-storage\\players`
      （服务端根一个、`zig-out\\bin` 一个、游戏根一个、整合包里一个）。
      以前 `find_new_storage` 遇到多个时**静默取固定顺序的第一个** —— 哪天真机多出一个
      空目录，工具选中的存档就换了，用户看到的就是「路径自己变了」。
      ⇒ 现在把候选**全部**列出来，由上层明确选择，并在界面上摊开（不再偷偷挑一个）。
    """
    out: list[Path] = []
    seen: set[str] = set()
    for base in bases:
        if not base:
            continue
        try:
            base = Path(base)
        except (TypeError, ValueError):
            continue
        for name in NEW_STORAGE_DIR_NAMES:
            for src in ("", *NEW_SOURCE_DIR_NAMES):
                root = (base / src / name) if src else (base / name)
                players = root / "players"
                try:
                    if not players.is_dir():
                        continue
                    key = str(players.resolve()).lower()
                except OSError:
                    continue
                if key in seen:
                    continue
                seen.add(key)
                out.append(players)
    return out


def pick_new_storage(cands: list[Path]) -> Path | None:
    """从候选里挑一个「最像在用」的存档目录：**有真的 <数字>.bin 档案最多**，其次最新。

    ★ 判据必须可解释，别再用「固定顺序第一个」。空目录（服务端还没建过档）永远排在后面。
    """
    best: tuple[int, float, Path] | None = None
    for c in cands:
        saves = 0
        newest = 0.0
        try:
            for f in c.iterdir():
                if not f.is_file():
                    continue
                stem = f.stem
                if f.suffix.lower() != ".bin" or not stem.isdigit():
                    continue
                saves += 1
                try:
                    newest = max(newest, f.stat().st_mtime)
                except OSError:
                    pass
        except OSError:
            continue
        score = (saves, newest)
        if best is None or score > (best[0], best[1]):
            best = (saves, newest, c)
    return best[2] if best else None


def find_new_storage(*bases: Path) -> Path | None:
    """在若干候选目录里找新端的 players 目录（**有档的优先**，见 pick_new_storage）。

    ★ 2026-11-29 上游改名 cecilia，storage 根从 `remielle-storage` 变成
      `cecilia-storage`；两种都认（老装还在用旧名）。
    ★ 2026-12-08：多个候选时不再「固定顺序取第一个」，改成挑有真档且最新的那个；
      要全部候选看 find_all_new_storage()。
    """
    return pick_new_storage(find_all_new_storage(*bases))
    for base in bases:
        if not base:
            continue
        try:
            base = Path(base)
        except (TypeError, ValueError):
            continue
        for name in NEW_STORAGE_DIR_NAMES:
            for src in ("", *NEW_SOURCE_DIR_NAMES):
                root = (base / src / name) if src else (base / name)
                players = root / "players"
                try:
                    if players.is_dir():
                        return players
                except OSError:
                    continue
    return None


def client_in(game_root: Path) -> Path | None:
    """客户端要执行的文件。

    优先 loader（它会把自己注入游戏本体再拉起）：
      · 新端（改名后）：`cecilia-bootstrap.exe`（harpoon/harp 链），老名 `remielle.exe`；
      · 旧端：`remielle.exe`（thaumiel 链）。
    都没有才回落原版 `ZenlessZoneZeroBeta.exe`（连不上私服，但至少能开）。

    ★★★ 2026-12-07（下）：以前这里**只认 remielle.exe**。用户把旧 loader 改名成
      `remielle.exe.legacy-350` 防误用之后，新版 loader 叫 `cecilia-bootstrap.exe` ——
      于是 client_in() 返回 None → `_scan_roots` 里「只有存档、没有源码」的候选会被
      整条丢弃（那条分支要求 client 非空）→ 用户看到的就是「扫描不到新端」。

    ★★★ 2026-12-06：**返回值可能是补丁包里的 loader，启动会失败**。
      好友包的 `storyteller\cecilia-bootstrap.exe` **必须复制到游戏根**才生效
      （它按「自己在哪」去找加载目标）。所以本函数只负责「找到它」，
      **是否在正确位置由调用方判**：用 `is_client_patch_dir(client.parent)`
      就知道它是不是还躺在补丁包里 —— 那样要提示用户复制，
      或者用 client_patch_hint() 给一句可照做的事。
    """
    for name in ("cecilia-bootstrap.exe", "remielle.exe"):
        loader = game_root / name
        try:
            if loader.is_file():
                return loader
        except OSError:
            pass
    client = game_root / "ZenlessZoneZeroBeta.exe"
    try:
        if client.is_file():
            return client
    except OSError:
        pass
    return None


def client_patch_hint(client: Path | None, game_root: Path | None) -> str:
    """loader 还躺在补丁包里时，给一句**可照做**的说明（否则返回空串）。

    好友包实测：`<包>\storyteller\cecilia-bootstrap.exe` 直接双击能起，
    但**连不上私服** —— 它要按游戏根去找 `ZenlessZoneZeroBeta.exe` 并注入 harp.dll，
    所以 `cecilia-bootstrap.exe` 和 `harp.dll` 必须**复制到游戏根**（和游戏 exe 同层）。
    """
    if client is None or game_root is None:
        return ""
    try:
        client = Path(client)
        game_root = Path(game_root)
    except (TypeError, ValueError):
        return ""
    try:
        if not is_client_patch_dir(client.parent):
            return ""
    except OSError:
        return ""
    names = "、".join(sorted(
        n for n in ("cecilia-bootstrap.exe", "harp.dll")
        if (client.parent / n).is_file()
    )) or client.name
    return (f"客户端补丁还在 {client.parent}，**必须复制到游戏根才生效**："
            f"把 {names} 复制到 {game_root}（和 ZenlessZoneZeroBeta.exe 同层）。"
            "留在补丁包里启动会注入失败、连不上服务端。")


def _looks_like_game_dir(p: Path) -> bool:
    """目录像不像游戏根（exe / version_info / *_Data 目录，任一命中）。

    ★★ 2026-12-06：**客户端补丁目录（storyteller\）不算** —— 详见 is_game_root()。
      漏了这条的话 find_game_root_near() 会把 storyteller 当游戏根返回。
    """
    try:
        if not p.is_dir():
            return False
    except OSError:
        return False
    if is_client_patch_dir(p):
        return False
    for name in GAME_MARKERS:
        try:
            if (p / name).is_file():
                return True
        except OSError:
            pass
    try:
        # 客户端数据目录：ZenlessZoneZeroBeta_Data / 任何 *_Data
        if any(d.is_dir() and d.name.lower().endswith("_data") for d in p.iterdir()):
            return True
    except OSError:
        pass
    return False


def find_game_root_near(anchor: Path, depth: int = 2, max_dirs: int = 4000) -> Path | None:
    """在 anchor **下面**找游戏根（客户端可能在 <游戏>\\3.2 这一层）。

    ★ 2026-11 踩到的真布局：remielle 源码在 D:\\zzz\\remielle，而真正的游戏在
      D:\\zzz\\3.2（客户端 exe 在那）。旧代码只会「游戏根 = remielle 的父目录」，
      于是把 D:\\zzz 当游戏根，报「客户端没找到」。
      这里往下浅扫，优先离 anchor 近的、带客户端 exe 的目录。
    """
    deadline = time.monotonic() + 2.0
    best: tuple[int, int, Path] | None = None   # (排名, 深度, 路径)
    for d, lvl in _walk([anchor], depth=depth, deadline=deadline, max_dirs=max_dirs):
        if d == anchor:
            continue
        if not _looks_like_game_dir(d):
            continue
        # ★★ 2026-12-06：**游戏本体优先于 loader**。
        #   以前「有 remielle.exe 最优先」（rank-2），于是好友包里
        #   storyteller\（只放 loader，没有游戏）会被排在真游戏根前面 —— 但那个
        #   loader 必须复制到游戏根才生效，把它当游戏根 = 起不来。
        #   现在：有 ZenlessZoneZeroBeta.exe（游戏本体）才加分；loader 不加分
        #   （它本来就该在游戏根里，不是「更像游戏根」的证据）。
        rank = 0
        try:
            if (d / "ZenlessZoneZeroBeta.exe").is_file():
                rank -= 2
            elif (d / "version_info").is_file():
                rank -= 1
        except OSError:
            pass
        cand = (rank, lvl, d)
        if best is None or cand[:2] < best[:2]:
            best = cand
    return best[2] if best else None


def game_root_of(remielle: Path, cfg_game_root: str = "") -> Path:
    """remielle 根 → 游戏根。

    顺序（都是「先验证再说」，不猜）：
      ① config 里显式配的 game_root（磁盘上真实存在就采信）
      ② remielle 的父目录本身就是游戏根（标准布局 <游戏>\\remielle）
      ③ 父目录下面某个子目录是游戏根（版本目录布局：remielle 在 D:\\zzz\\remielle，
         客户端在 D:\\zzz\\3.2）—— **先于**「父目录带 remielle 就算游戏根」的判断，
         否则会误认成外层壳目录
      ④ 父目录带 remielle 子目录（客户端没装 exe，但结构对）
      ⑤ 往上找最多 3 层
    """
    if cfg_game_root:
        p = Path(cfg_game_root)
        if p.is_dir():
            return p
    if is_kaysan_package(remielle):
        remembered = _remembered_game(remielle) or _mirror_game(remielle)
        if remembered:
            return remembered
        if is_game_root(remielle):
            return remielle
        # 不向上扫到无关的 _Data 或过期启动器，把它误记为实际客户端。
        parent = remielle.parent
        for game in (parent, *_child_dirs(parent)):
            if (game / "kaysan.exe").is_file() and is_game_root(game):
                return game
        return parent
    parent = remielle.parent
    if is_game_root(parent):
        return parent
    near = find_game_root_near(parent, depth=2)
    if near is not None:
        return near
    if find_remielle_under(parent) is not None:
        return parent
    # ⑤ 往上找
    cur = parent
    for _ in range(3):
        nxt = cur.parent
        if nxt == cur:
            break
        cur = nxt
        if is_game_root(cur):
            return cur
        near = find_game_root_near(cur, depth=2)
        if near is not None:
            return near
    return parent


# ---------------------------------------------------------------- 单个路径识别

def same_install(remielle: Path | None, game: Path | None) -> bool:
    """服务端目录和游戏根是不是**同一套安装**（有物理关系）。

    ★★★ 2026-12-06 真 bug：以前 _make_candidate 只做加权求和，**从不校验这两者
      是不是一回事**。于是 F:\\zzz_upgrade（某次 cwd 设错留下的空 storage）配上了
      隔壁不相干的 F:\\3.2，score 凑到 9 排第一；而好友包真正的那套
      （<包>\\cecilia + <包>\\storyteller）只有 6 分排第 4。

    判据（任一成立才算同一套）：
      ① 同一个目录                  —— 服务端 exe 和游戏 exe 同层
      ② 父子关系                    —— <游戏>\\cecilia 这种
      ③ 兄弟关系（同一个外层壳）    —— <包>\\cecilia + <包>\\storyteller
    """
    if remielle is None or game is None:
        return False
    try:
        r = Path(remielle).resolve()
        g = Path(game).resolve()
    except (OSError, ValueError, RuntimeError):
        return False
    if r == g:
        return True
    # ② 父子
    if r in g.parents or g in r.parents:
        return True
    # ③ 兄弟：同一个外层壳 —— 但**只认包目录那种**，不能什么都算兄弟。
    #   ★★ F:\zzz_upgrade 和 F:\3.2 也是兄弟（同在 F:\ 下），但它们是两个
    #     不相干的目录：一个是工具根、一个是游戏根。以前这里无条件
    #     `r.parent == g.parent` → True → 假配对又能凑分了。
    #   真正的「兄弟」是好友包那种：<包>\cecilia + <包>\storyteller，
    #   特征是**父目录里同时看得见这两者**，而且父目录本身不是盘符根。
    if r.parent == g.parent:
        # 盘符根下当兄弟没意义（F:\a 和 F:\b 是两个独立的东西）
        try:
            if r.parent == r.parent.parent:      # r.parent 就是盘符根
                return False
        except (OSError, ValueError, RuntimeError):
            pass
        return True
    return False


def _describe(remielle: Path | None, game: Path | None) -> dict:
    """把 (remielle, game) 组装成一份可用的路径描述。"""
    out = {"ok": False, "kind": "", "remielle": "", "gameRoot": "", "rmctl": "",
           "saveDir": "", "client": "", "edition": "", "problems": []}
    if remielle is not None:
        remielle = Path(remielle)
        if not is_remielle_root(remielle):
            out["problems"].append(
                f"{remielle} 不像 remielle 目录（缺 zig-out/bin/rmctl.exe、"
                "assets/filecfg 或 assets/TemplateTb 等特征文件）")
            remielle = None
    if game is None and remielle is not None:
        game = game_root_of(remielle)
    if game is not None:
        game = Path(game)
        out["gameRoot"] = str(game)
        if remielle is None:
            sub = find_remielle_under(game)
            if sub is not None:
                remielle = sub
        client = _client_for_install(remielle, game)
        if remielle and is_kaysan_package(remielle) and client is None:
            out["problems"].append("未找到 kaysan.exe，请指定 3.5.2 游戏根，或先用原包 Play.cmd 完成首次启动")
        elif client is None:
            # ★★★ 2026-12-06：好友包布局里客户端补丁在**子目录**（storyteller\），
            #   不在 game_root 本身。以前这里直接报「客户端不在这里」，
            #   而实际上 `<包>\storyteller\cecilia-bootstrap.exe` 就在旁边。
            #   ★ 那个 loader **必须复制到游戏根才生效**（它按自己的位置找游戏本体），
            #     所以这里只**认出来 + 提示**，不当成「能直接启动」。
            patch = find_client_patch_near(game)
            if patch is not None:
                client = client_in(patch)
                if client is not None:
                    out["client"] = str(client)
                    out["clientInPatch"] = str(patch)
                    out.setdefault("notes", []).append(
                        client_patch_hint(client, game))
            else:
                out["problems"].append(
                    f"{game} 里没有 cecilia-bootstrap.exe / ZenlessZoneZeroBeta.exe"
                    "（客户端不在这里？）")
        else:
            out["client"] = str(client)
    if remielle is None:
        # ★★★ 2026-12-07（下）：朋友说「他的版本没办法扫描新端」。
        #   一种很常见的装法是**群友发的整包**：游戏根里只有 `cecilia.exe` / storage，
        #   **根本没有源码目录**（没有 assets/TemplateTb、没有 defaults/cecilia.zon）。
        #   这时 is_remielle_root() 全都不命中 → remielle=None → 以前直接 return，
        #   saveDir 空着 → 界面上就是「扫到了但用不了」。
        #   现在：只要游戏根下能找到一个新端 players 目录，就把它当「只有存档的新端」报出来。
        if game is not None:
            found = find_new_storage(Path(game))
            if found is not None:
                out["ok"] = True
                out["kind"] = "存档目录"
                out["saveDir"] = str(found)
                out["edition"] = EDITION_NEW
                out.setdefault("notes", []).append(
                    f"没找到 remielle 源码目录，但找到了新端存档：{found}。"
                    "只读改存档没问题；要编译/改危局期数还得把 cecilia 源码放进游戏根。")
                return out
        out["ok"] = False
        if not out["problems"]:
            out["problems"].append("这里既不是 remielle 目录，也不是游戏根目录")
        return out

    remielle = Path(remielle)
    out["remielle"] = str(remielle)
    ed = edition_of(remielle)
    if is_kaysan_package(remielle):
        out["package"] = "kaysanrooms"
        out["serviceScript"] = str(remielle / "scripts/Start-Services.ps1")
    out["edition"] = ed
    rmctl = rmctl_in(remielle)
    out["rmctl"] = str(rmctl) if rmctl.is_file() else ""
    if ed == EDITION_NEW:
        # 新端没有 rmctl（整块没搬过来），别再把「缺 rmctl」当问题报给用户
        found = find_new_storage(remielle, game if game is not None else Path(""))
        if found is None and game is not None:
            # ★ 2026-12-07（下）：存档可能在**游戏根**而不是源码目录里
            #   （cecilia.exe 从游戏根启动 → storage 就在游戏根）。以前只找
            #   remielle 下那一处，会报一个**不存在**的路径给用户。
            found = find_new_storage(game)
        sdir = found or save_dir_in(remielle, ed)
        out["saveDir"] = str(sdir)
        if not Path(sdir).is_dir():
            out.setdefault("notes", []).append(
                f"新端存档目录还没生成：{sdir}（进一次游戏让服务端建档，或用「路径」手动指过去）")
        # 这是**说明**不是问题（问题是「你得去修什么」），放 notes 里免得前端标红
        out.setdefault("notes", []).append(
            "识别为新端（xeon 重写版，现名 cecilia）：没有 rmctl，危局期数只能改 "
            "defaults/cecilia.zon 后重编译；存档在 cecilia-storage/players/<uid>.bin")
    else:
        sdir = save_dir_in(remielle, ed)
        # 存档目录允许「还没生成」：内容是 remielle 推导出来的，写盘时会建
        out["saveDir"] = str(sdir) if out.get("package") or sdir.parent.is_dir() or sdir.is_dir() else ""
        if out.get("package") and not rmctl.is_file():
            out["problems"].append("缺少 bin/rmctl.exe，请先用原包 Build.cmd 构建，或补齐运行包")
        elif not rmctl.is_file():
            out["problems"].append("rmctl.exe 还没编译（到 remielle 里跑一次 zig build / 双击 start.bat）")
    if not out["ok"]:
        out["ok"] = True   # 找到 remielle 就算成功，问题放在 problems 里让 UI 提示
    return out


def locate_from(raw: str) -> dict:
    """识别用户粘贴的一个路径，返回 {ok, kind, remielle, gameRoot, rmctl, saveDir, client, candidates}。

    接受：游戏根 / remielle 根 / rmctl.exe / 存档目录（LocalStorage）。
    如果给的是**游戏根的上一层**（例如 D:\\zzz，而实际在 D:\\zzz\\3.2），
    会在它下面浅扫一层，把可能的安装列进 `candidates`。
    """
    text = str(raw or "").strip().strip('"').strip("'")
    res = {"ok": False, "input": text, "kind": "", "remielle": "", "gameRoot": "",
           "rmctl": "", "saveDir": "", "client": "", "problems": [], "candidates": []}
    if not text:
        res["problems"].append("路径是空的")
        return res

    p = Path(text)
    try:
        exists = p.exists()
    except OSError as e:
        res["problems"].append(f"路径读不了：{e}")
        return res
    if not exists:
        res["problems"].append(f"路径不存在：{p}")
        return res

    if p.is_dir():
        package = _package_parent(p)
    elif p.name.lower() in ("rmctl.exe", "remielle-gamesv.exe", "start-services.ps1") or (
            p.name.lower().startswith("usd_") and p.suffix.lower() == ".bin"):
        package = _package_parent(p.parent)
    else:
        package = None
    if package:
        p = package
    # 1) 给的是文件（rmctl.exe / 客户端 exe / 新端存档 <uid>.bin）
    if p.is_file():
        low = p.name.lower()
        if low == "rmctl.exe":
            rem = p.parent.parent.parent          # <remielle>/zig-out/bin/rmctl.exe
            res.update(_describe(rem, None))
            res["kind"] = "rmctl"
            return res
        if low in ("remielle.exe", "zenlesszonezerobeta.exe", "kaysan.exe"):
            game = p.parent
            got = _describe(None, game)
            got["kind"] = "游戏根"
            got["candidates"] = [c for c in _scan_under(game, depth=2) if c["remielle"]]
            res.update(got)
            return res
        # 新端存档：<...>/cecilia-storage|remielle-storage/players/<uid>.bin
        if p.suffix.lower() == ".bin" and p.stem.isdigit() and p.parent.name.lower() == "players":
            players = p.parent
            root = players.parent                    # remielle-storage
            base = root.parent                       # remielle.exe 的启动目录
            got = _describe(base if is_remielle_root(base) else None, base if is_game_root(base) else None)
            got["kind"] = "新端存档"
            got["saveDir"] = str(players)
            got["edition"] = EDITION_NEW
            got["ok"] = True
            got["problems"] = [x for x in (got.get("problems") or [])
                               if "rmctl" not in x]
            res.update(got)
            return res
        res["problems"].append(
            "这个文件不是 rmctl.exe / remielle.exe / ZenlessZoneZeroBeta.exe / 新端存档 <uid>.bin")
        return res

    # 2) 本身就是 remielle 根 / 游戏根
    if is_remielle_root(p):
        got = _describe(p, None)
        got["kind"] = "remielle"
        res.update(got)
        return res
    if is_game_root(p):
        got = _describe(find_remielle_under(p), p)
        got["kind"] = "游戏根"
        res.update(got)
        return res

    # 3) 存档目录（旧端 Persistent/LocalStorage 或新端 remielle-storage/players）
    low_name = p.name.lower()
    try:
        has_bin = any(p.glob("USD_*.bin"))
    except OSError:
        has_bin = False
    if low_name == "localstorage" or has_bin:
        rem = p.parent.parent if p.parent.name.lower() == "persistent" else p
        got = _describe(rem if is_remielle_root(rem) else None, None)
        got["kind"] = "存档目录"
        got["saveDir"] = str(p)
        got["edition"] = EDITION_LEGACY
        got["ok"] = True
        res.update(got)
        return res
    try:
        is_new_players = low_name == "players" or (
            low_name in NEW_STORAGE_DIR_NAMES
            and (p / "players").is_dir())
    except OSError:
        is_new_players = False
    if is_new_players:
        players = p if low_name == "players" else (p / "players")
        base = players.parent.parent           # remielle-storage 的上一层
        got = _describe(base if is_remielle_root(base) else None,
                        base if is_game_root(base) else None)
        got["kind"] = "新端存档目录"
        got["saveDir"] = str(players)
        got["edition"] = EDITION_NEW
        got["ok"] = True
        got["problems"] = [x for x in (got.get("problems") or []) if "rmctl" not in x]
        res.update(got)
        return res

    # 4) 给的可能是「游戏根的上一层」——往下浅扫（正是 D:\zzz → D:\zzz\3.2 那种）
    cands = _scan_under(p, depth=3)
    res["candidates"] = cands
    if cands:
        best = cands[0]
        res.update({k: best.get(k, "") for k in
                    ("ok", "remielle", "gameRoot", "rmctl", "saveDir", "client", "edition", "package", "serviceScript")})
        res["kind"] = best.get("kind", "")
        res["problems"] = list(best.get("problems") or [])
        if not best.get("remielle"):
            res["ok"] = False
        return res

    res["problems"].append(
        "这里既不是 remielle 目录，也不是游戏根目录；在它下面 3 层内也没找到 remielle")
    return res


# ---------------------------------------------------------------- 扫盘

def launcher_hints() -> list[str]:
    """从米哈游启动器（HYP）的注册表里读安装路径，当作探测线索。

    为什么加：用户问过「你这个是根据 zzz 的游戏启动器找的吗」——旧版是**纯扫盘**，
    根本没读启动器。但启动器确实记着游戏装在哪，白给的线索没理由不用：
    读到了就直接去验（验不过自然忽略），读不到也不影响扫盘。

    只读这几个位置（都是 HYP 自己写的，nap_cn = 绝区零的项目代码）：
        HKCU\\Software\\miHoYo\\HYP\\...
        HKCU\\Software\\Cognosphere\\HYP\\...
        HKLM\\SOFTWARE\\WOW6432Node\\Cognosphere\\HYP\\...
    都是 best-effort：任何一步失败就跳过，绝不让探测崩。
    """
    if os.name != "nt":
        return []
    hints: list[str] = []
    try:
        import winreg
    except ImportError:
        return []

    roots = [
        (winreg.HKEY_CURRENT_USER, r"Software\miHoYo\HYP"),
        (winreg.HKEY_CURRENT_USER, r"Software\Cognosphere\HYP"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Cognosphere\HYP"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Cognosphere\HYP"),
    ]
    seen_keys: set[str] = set()

    def walk(hive, sub: str, depth: int) -> None:
        if depth < 0 or len(hints) >= 8 or sub.lower() in seen_keys:
            return
        seen_keys.add(sub.lower())
        try:
            with winreg.OpenKey(hive, sub) as k:
                for value_name in ("GameInstallPath", "InstallPath"):
                    try:
                        v, _ = winreg.QueryValueEx(k, value_name)
                    except OSError:
                        continue
                    low_sub = sub.lower()
                    # 只要**绝区零**（项目代码 nap_cn）的路径：
                    # hk4e_cn = 原神、hkrpg_cn = 星铁，那些路径拿去扫纯属浪费时间。
                    if "nap_cn" not in low_sub:
                        continue
                    v = str(v or "").strip()
                    # InstallPath 是启动器自己的目录（HYP\1_1），只有游戏安装路径才要
                    if value_name == "InstallPath" and not low_sub.endswith("nap_cn"):
                        continue
                    if v and v not in hints:
                        hints.append(v)
                if depth == 0:
                    return
                try:
                    count = winreg.QueryInfoKey(k)[0]
                except OSError:
                    return
                for i in range(min(count, 40)):
                    try:
                        child = winreg.EnumKey(k, i)
                    except OSError:
                        break
                    walk(hive, sub + "\\" + child, depth - 1)
        except OSError:
            return

    for hive, sub in roots:
        walk(hive, sub, 3)
    return hints


def _drives() -> list[Path]:
    """当前存在的盘符根（跳过光驱/网络盘这类没盘的）。"""
    out: list[Path] = []
    if os.name == "nt":
        for letter in string.ascii_uppercase:
            root = Path(f"{letter}:\\")
            try:
                if not root.exists():
                    continue
            except OSError:
                continue
            # 没有根目录列的（空光驱等）直接跳过，避免 scandir 卡住
            try:
                next(os.scandir(root), None)
            except (OSError, StopIteration):
                continue
            out.append(root)
    else:
        out.append(Path("/"))
    return out


def _child_dirs(d: Path) -> list[Path]:
    kids: list[Path] = []
    try:
        with os.scandir(d) as it:
            for e in it:
                try:
                    if not e.is_dir(follow_symlinks=False):
                        continue
                except OSError:
                    continue
                if e.name.lower() in SKIP_DIR_NAMES:
                    continue
                kids.append(Path(e.path))
    except OSError:
        return kids
    return kids


def _make_candidate(remielle: Path | None, game: Path | None, depth: int) -> dict:
    got = _describe(remielle, game)
    got["kind"] = "服务端" if remielle else ("游戏根" if game else "")
    got["depth"] = depth
    # ★★★ 2026-12-06 打分**按端分开**，别再一套加权所有端都套。
    #   旧打分只有旧端那套口径（rmctl +5 / remielle +2），新端（cecilia）
    #   天生少 5 分 → 错的（靠 client+saveDir+remielle+gameRoot 凑 9）排在
    #   对的（好友包 6 分）前面。
    #
    #   ★ 更要紧的：**先判一致性** —— remielle 和 game_root 没有物理关系
    #     （同目录/父子/兄弟）就说明这不是一套安装，直接重罚。
    ed = got.get("edition") or ""
    consistent = same_install(
        Path(got["remielle"]) if got.get("remielle") else None,
        Path(got["gameRoot"]) if got.get("gameRoot") else None,
    )
    if got.get("package") and got.get("client"):
        consistent = True
    score = 0
    if ed == EDITION_NEW:
        # 新端（cecilia）：服务端 exe 是硬证据（取代旧端的 rmctl）
        srv = server_exe_in(Path(got["remielle"])) if got.get("remielle") else None
        if srv is not None:
            score += 5
        if got.get("saveDir") and _has_real_saves(Path(got["saveDir"])):
            score += 3
    else:
        if got.get("rmctl"):
            score += 5
        if got.get("saveDir"):
            score += 3
    if got.get("client"):
        score += 3
    if got.get("gameRoot"):
        score += 1
    # 一致性：配不上就重罚（-8 足以把 9 分压到 1 分）
    if got.get("remielle") and got.get("gameRoot") and not consistent:
        score -= 8
        got.setdefault("problems", []).append(
            f"{got['remielle']} 和 {got['gameRoot']} 不是同一套安装（无物理关系，已忽略配对）")
        # 既然不是一套，就把 gameRoot 置空 —— 别让 UI 显示一个假配对
        got["gameRoot"] = ""
        got["client"] = ""
    got["consistent"] = consistent
    got["score"] = score
    return got


def _walk(roots: list[Path], *, depth: int, deadline: float, max_dirs: int):
    """有预算的广度搜索：名字像 remielle/游戏的目录先出队（更快命中）。"""
    seen: set[str] = set()
    q: deque[tuple[Path, int]] = deque((r, 0) for r in roots)
    n = 0
    while q:
        if time.monotonic() > deadline or n >= max_dirs:
            return
        d, lvl = q.popleft()
        key = str(d).lower()
        if key in seen:
            continue
        seen.add(key)
        n += 1
        yield d, lvl
        if lvl >= depth:
            continue
        kids = _child_dirs(d)
        # 名字命中的排到队首（深度不变式仍成立：只是同一层优先）
        hinted = [k for k in kids if any(w in k.name.lower() for w in HINT_WORDS)]
        rest = [k for k in kids if k not in hinted]
        for k in reversed(hinted):
            q.appendleft((k, lvl + 1))
        for k in rest:
            q.append((k, lvl + 1))


def _scan_under(root: Path, depth: int = 3, deadline_s: float = 6.0,
                max_dirs: int = 20000) -> list[dict]:
    """在指定目录下找（用于「用户给的是上一层」的场景）。"""
    return _scan_roots([root], depth=depth, deadline_s=deadline_s, max_dirs=max_dirs)


def _scan_roots(roots: list[Path], depth: int = 6, deadline_s: float = 8.0,
                max_dirs: int = 60000) -> list[dict]:
    deadline = time.monotonic() + max(0.2, deadline_s)
    out: list[dict] = []
    seen_rem: set[str] = set()
    seen_game: set[str] = set()

    for d, lvl in _walk(roots, depth=depth, deadline=deadline, max_dirs=max_dirs):
        try:
            # a) 本目录就是 remielle 根
            if is_remielle_root(d) and str(d).lower() not in seen_rem:
                seen_rem.add(str(d).lower())
                inst = _make_candidate(d, None, lvl)
                out.append(inst)
            # b) 本目录是游戏根（remielle 在它下面一层）
            if is_game_root(d) and str(d).lower() not in seen_game:
                seen_game.add(str(d).lower())
                sub = find_remielle_under(d)
                if sub is None:
                    # 游戏在、remielle 不在：也列出来，UI 能提示「remielle 没放进来」
                    inst = _make_candidate(None, d, lvl)
                    if inst.get("client"):
                        out.append(inst)
                else:
                    inst = _make_candidate(sub, d, lvl)
                    out.append(inst)
        except OSError:
            continue

    # 去重（同一个 remielle 可能同时从 a/b 两条路命中）
    uniq: dict[str, dict] = {}
    for c in out:
        key = (c.get("remielle") or c.get("gameRoot") or "").lower()
        if not key:
            continue
        old = uniq.get(key)
        if old is None or c.get("score", 0) > old.get("score", 0):
            uniq[key] = c
    res = list(uniq.values())
    res.sort(key=lambda c: (-c.get("score", 0), c.get("depth", 9), c.get("remielle") or c.get("gameRoot")))
    return res


def scan(roots: list[str] | None = None, depth: int = 6, deadline_s: float = 8.0,
         max_dirs: int = 60000) -> list[dict]:
    """扫盘，返回所有候选安装（按可信度排序）。

    roots 可以是盘符列表（默认当前所有盘），测试时可传临时目录。
    """
    if roots:
        rs = [Path(r) for r in roots]
    else:
        rs = _drives()
    active = active_kaysan_root() if not roots else None
    if active:
        rs.insert(0, active)
    rows = _scan_roots(rs, depth=depth, deadline_s=deadline_s, max_dirs=max_dirs)
    if active:
        for row in rows:
            if row.get("remielle") and Path(row["remielle"]) == active:
                row["running"] = True
        rows.sort(key=lambda r: not r.get("running"))
    return rows


# ---------------------------------------------------------------- 缓存

def _cache_path() -> Path:
    return Path(__file__).resolve().parent / CACHE_NAME


def load_cache() -> list[dict]:
    """读上次扫盘结果（路径已失效的条目自动丢掉）。"""
    p = _cache_path()
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return []
    ts = float(data.get("ts") or 0)
    if time.time() - ts > CACHE_TTL:
        return []
    good = []
    for c in data.get("candidates") or []:
        rem = c.get("remielle") or ""
        game = c.get("gameRoot") or ""
        if not rem and not game:
            continue
        if rem and not is_remielle_root(Path(rem)):
            continue
        if game and not Path(game).is_dir():
            continue
        good.append(c)
    return good


def save_cache(cands: list[dict]) -> None:
    try:
        _cache_path().write_text(
            json.dumps({"ts": time.time(), "candidates": cands[:20]},
                       ensure_ascii=False, indent=2),
            encoding="utf-8")
    except OSError:
        pass


# ---------------------------------------------------------------- 解析配置

def find_remielle(extra: list[str] | None = None, roots: list[str] | None = None,
                  use_cache: bool = True, deadline_s: float = 8.0) -> Path | None:
    """返回一个像 remielle 根的目录；找不到返回 None。

    extra 是优先尝试的路径（config 里配的、用户手动指定的），
    可以给游戏根 / remielle / rmctl.exe / 存档目录，都会尝试解释。
    """
    tried: set[str] = set()

    def check(p: Path) -> Path | None:
        key = str(p).lower()
        if key in tried:
            return None
        tried.add(key)
        return p if is_remielle_root(p) else None

    # 1) 显式给的路径（含它的下/上一层：用户可能选到了游戏根/上一层）
    for raw in extra or []:
        if not raw:
            continue
        got = locate_from(raw)
        for k in ("remielle",):
            if got.get(k) and check(Path(got[k])):
                return Path(got["remielle"])
        for c in got.get("candidates") or []:
            if c.get("remielle") and check(Path(c["remielle"])):
                return Path(c["remielle"])
        # 老行为兜底：<raw> 或 <raw>/remielle
        p = Path(raw)
        for cand in (p, p / "remielle"):
            got2 = check(cand)
            if got2:
                return got2

    # 2) 环境变量 / 常见相对位置
    for raw in (os.environ.get("REMEILLE"), os.environ.get("ZZZ_ROOT")):
        if raw:
            got = check(Path(raw))
            if got:
                return got

    # 已选目录优先；只有自动查找才用实际占用控制端口的那份包。
    if not roots:
        active = active_kaysan_root()
        if active:
            return active

    # 3) 缓存（上次扫盘结果，路径仍然有效）
    if use_cache:
        for c in load_cache():
            if c.get("remielle") and check(Path(c["remielle"])):
                return Path(c["remielle"])

    # 3b) 米哈游启动器注册表里的安装路径（白给的线索，验不过就忽略）
    for raw in launcher_hints():
        got = locate_from(raw)
        if got.get("remielle") and check(Path(got["remielle"])):
            return Path(got["remielle"])
        for c in got.get("candidates") or []:
            if c.get("remielle") and check(Path(c["remielle"])):
                return Path(c["remielle"])

    # 4) 扫盘
    cands = scan(roots=roots, deadline_s=deadline_s)
    if cands:
        save_cache(cands)
        for c in cands:
            if c.get("remielle") and check(Path(c["remielle"])):
                return Path(c["remielle"])
    return None


def resolve_paths(cfg: dict) -> dict:
    """把 config.json 的配置 + 自动探测合成一套可用路径。

    返回 {remielle, rmctl, save_dir, game_root, client, detected, reason, cached, problems}。
    config 里配的路径**只有在磁盘上真实存在时才采信**，否则回落到自动探测——
    这样同一份工具复制到别人机器上无需手改配置。

    ★ 支持 config 的 `game_root`：有些人的 remielle 不在游戏根下面，
      或者游戏根根本推不出来，就显式写一条。
    """
    cfg = cfg or {}
    out = {
        "remielle": "",
        "rmctl": "",
        "save_dir": "",
        "game_root": "",
        "client": "",
        "edition": "",
        "cecilia": "",
        "detected": False,
        "reason": "",
        "problems": [],
    }

    # 显式环境变量最优先（保持原有 env > config 的语义）
    env_rem = os.environ.get("REMEILLE") or cfg.get("remielle") or ""
    env_rmctl = os.environ.get("RMCTL") or cfg.get("rmctl") or ""
    env_save = os.environ.get("SAVE_DIR") or cfg.get("save_dir") or ""
    cfg_game = os.environ.get("GAME_ROOT") or cfg.get("game_root") or ""

    # remielle：config 里配的有效就直接用；配的是游戏根/rmctl 也认
    rem: Path | None = None
    if env_rem:
        # 根目录已经有效时不再绕到 UI 的 _describe（它会另行搜索游戏目录）。
        candidate = Path(str(env_rem).strip().strip('"'))
        got = {"remielle": str(candidate)} if is_remielle_root(candidate) else locate_from(env_rem)
        if got.get("remielle"):
            rem = Path(got["remielle"])
            out["reason"] = "config" if cfg.get("remielle") else "env"
        else:
            # 配的路径不认得：明确说一句（别静默换成探测结果，用户会以为配置生效了）
            why = "；".join(got.get("problems") or []) or "不像 remielle 目录"
            src = "config.json 的 remielle" if cfg.get("remielle") else "环境变量 REMEILLE"
            out["problems"].append(f"{src} 不能直接用（{why}），改用自动探测")
    if rem is None and not env_rem and cfg.get("service_script"):
        # 兼容只写旧启动脚本的配置；一旦选了其他服务端，它不能覆盖用户选择。
        start = Path(str(cfg["service_script"]))
        if start.name.lower() == "start-services.ps1" and start.is_file():
            rem = _package_parent(start.parent)
            if rem:
                out["reason"] = "config"
    if rem is None:
        found = find_remielle(extra=[env_rem])
        if found:
            rem = found
            out["detected"] = True
            if not out["reason"]:
                out["reason"] = "自动探测"

    game: Path | None = None
    if rem is not None:
        out["remielle"] = str(rem)
        game = game_root_of(rem, str(cfg_game))
        out["game_root"] = str(game)
        client = _client_for_install(rem, game)
        if client is not None:
            out["client"] = str(client)
        elif is_kaysan_package(rem):
            out["problems"].append("请指定 3.5.2 游戏根；首次安装请先用原包 Play.cmd 安装 kaysan.exe")
        else:
            out["problems"].append(f"游戏根 {game} 里没有 remielle.exe / ZenlessZoneZeroBeta.exe")
    elif cfg_game and Path(cfg_game).is_dir():
        game = Path(cfg_game)
        out["game_root"] = str(game)
        sub = find_remielle_under(game)
        if sub is not None:
            out["remielle"] = str(sub)
            rem = sub
        client = _client_for_install(rem, game)
        if client is not None:
            out["client"] = str(client)

    # rmctl：config 有效就用，否则从 remielle 推
    if rem and is_kaysan_package(rem):
        # 只认选中包自己的控制程序，不能借用另一份源码树。
        cand = rmctl_in(rem)
        out["rmctl"] = str(cand) if cand.is_file() else ""
        out["package"] = "kaysanrooms"
    elif env_rmctl and Path(env_rmctl).is_file():
        out["rmctl"] = env_rmctl
    elif out["remielle"]:
        cand = rmctl_in(Path(out["remielle"]))
        if cand.is_file():
            out["rmctl"] = str(cand)

    # ---- 端版本 + 存档目录 ----
    # ★★ 2026-12-06：新端改名 cecilia 之后，**两代可以同时装在同一个游戏根里**
    #   （旧端源码留着当备份/查旧档，cecilia 才是实际在跑的那个）。这时光看
    #   config 的 remielle 会判成 legacy，而 save_dir 已经指向 cecilia-storage/players
    #   → 工具按 protobuf 去读 v15，必然报「USD_<uid>.bin 不存在」。
    #   所以：**先用 save_dir 自己的特征定版**，再让 remielle 跟着端版本走。
    env_cecilia = os.environ.get("CECILIA") or cfg.get("cecilia") or ""
    cecilia_root: Path | None = None
    if env_cecilia:
        cand = Path(env_cecilia)
        if cand.is_dir() and edition_of(cand) == EDITION_NEW:
            cecilia_root = cand
            out["cecilia"] = str(cand)

    save_edition = edition_of_save_dir(env_save) if env_save else ""

    edition = ""
    if out["remielle"]:
        edition = edition_of(Path(out["remielle"]))
    elif out["game_root"]:
        edition = edition_of(Path(out["game_root"]))
    # save_dir 说的是新端，但 remielle 指向旧端 → 以 save_dir 为准，并切到 cecilia 根
    if save_edition == EDITION_NEW and edition != EDITION_NEW:
        if cecilia_root is not None:
            out["remielle"] = str(cecilia_root)
            out.pop("package", None)
            out["client"] = str(client_in(game) or "") if game else ""
            out["rmctl"] = ""
            rem = cecilia_root
            edition = EDITION_NEW
            out["problems"].append(
                f"config 的 remielle（{cfg.get('remielle') or '?'}）是旧端，"
                f"但存档目录是 cecilia-storage → 已按新端（{cecilia_root}）处理")
        else:
            edition = EDITION_NEW
            out["problems"].append(
                "存档目录是 cecilia-storage（新端），但找不到新端源码目录；"
                "请到「路径」里把 remielle 指到 cecilia 的目录")
    # 反过来：remielle 已是新端，但 config 里另外给了 cecilia 根 —— 无冲突，不动
    out["edition"] = edition

    # 新端（remielle2）和旧端（legacy）的存档路径完全不同，先判版本再推路径。
    if env_save and Path(env_save).is_dir():
        out["save_dir"] = env_save
    elif edition == EDITION_NEW:
        # 新端 storage 根是 remielle.exe 的**启动目录**；优先用已存在的，
        # 找不到再按「源码目录/游戏根下面」推导（首启还没建目录也说得过去）
        # ★★ 2026-12-08：候选顺序改成 **remielle 目录优先**。
        #   朋友包（standalone 整合包）布局是：
        #     <包>\cecilia\   ← 服务端 exe + cecilia.zon + cecilia-storage\players
        #     <包>\storyteller\ ← 客户端补丁（cecilia-bootstrap.exe）
        #   而 game_root 会被判成 storyteller（客户端在那儿），
        #   于是「先找 game_root 下的 storage」会把存档目录推成
        #   storyteller\cecilia-storage\players —— **服务端永远读不到**。
        #   存档跟着**服务端 exe 所在的目录**走，这才是对的。
        # ★ 2026-12-08：把「服务端根」和「游戏根」下的候选**合并**再挑（不是先到先得），
        #   并且把全部候选报给上层 —— 否则多出来的空目录会让选中的存档悄悄换一个。
        _cands = find_all_new_storage(out["remielle"], out["game_root"])
        out["saveDirCandidates"] = [str(c) for c in _cands]
        found = pick_new_storage(_cands)
        if found:
            out["save_dir"] = str(found)
            if len(_cands) > 1:
                out["problems"].append(
                    "发现多个 cecilia-storage/players（" +
                    "、".join(str(c) for c in _cands) +
                    f"），已按「有存档且最新」选了 {found}；如果不是这个，去「路径」里手动指定")
        else:
            base = Path(out["remielle"] or out["game_root"])
            out["save_dir"] = str(base / NEW_STORAGE_DIR_NAMES[0] / "players")
            out["problems"].append(
                "还没找到新端存档目录（cecilia-storage/players）；"
                "第一次启动服务端后它才会生成")
    elif out["remielle"]:
        out["save_dir"] = str(save_dir_in(Path(out["remielle"]), edition or EDITION_LEGACY))
    elif env_save:
        out["problems"].append(f"配置的 save_dir 不存在，已忽略：{env_save}")

    return out


if __name__ == "__main__":  # 手动排查用
    import sys

    argv = sys.argv[1:]
    if argv and argv[0] == "--scan":
        for c in scan():
            print(f"[{c['score']:>2}] {c.get('gameRoot') or '-'}  →  {c.get('remielle') or '(无 remielle)'}")
            for p in c.get("problems") or []:
                print(f"        ! {p}")
        raise SystemExit(0)

    if argv:
        r = locate_from(argv[0])
        print("输入     :", r["input"])
        print("类型     :", r["kind"] or "(不认得)")
        print("游戏根   :", r["gameRoot"] or "(未找到)")
        print("remielle :", r["remielle"] or "(未找到)")
        print("rmctl    :", r["rmctl"] or "(未找到)")
        print("存档目录 :", r["saveDir"] or "(未找到)")
        print("客户端   :", r["client"] or "(未找到)")
        for p in r["problems"]:
            print("! ", p)
        for c in (r.get("candidates") or [])[:8]:
            print("  候选:", c.get("gameRoot") or "-", "→", c.get("remielle") or "(无 remielle)",
                  f"score={c.get('score')}")
        raise SystemExit(0)

    here = Path(__file__).resolve().parent
    cfg_path = here / "config.json"
    cfg = {}
    if cfg_path.exists():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        except Exception as e:  # noqa: BLE001
            print("config.json 读取失败:", e)
    r = resolve_paths(cfg)
    print("游戏根   :", r["game_root"] or "(未找到)")
    print("remielle :", r["remielle"] or "(未找到)")
    print("rmctl    :", r["rmctl"] or "(未找到)")
    print("save_dir :", r["save_dir"] or "(未找到)")
    print("客户端   :", r["client"] or "(未找到)")
    print("来源     :", r["reason"] or "-")
    for p in r["problems"]:
        print("! ", p)
