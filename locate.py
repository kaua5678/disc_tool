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
)
WEAK_MARKERS = (
    ("Persistent", "LocalStorage"),
    # 新端的存档根（<启动目录>/remielle-storage/players/<uid>.bin）；
    # 本身也可能是「只有存档没有源码」的目录，所以算弱特征。
    ("cecilia-storage", "players"),
    ("remielle-storage", "players"),
)
# 兼容旧代码引用
MARKERS = STRONG_MARKERS + WEAK_MARKERS

# 游戏根（客户端所在层）的特征文件
# ★ 2026-12-06：新端客户端补丁改名 harp，loader 是 cecilia-bootstrap.exe；
#   旧的 remielle.exe 已被用户改名成 remielle.exe.legacy-350（防误用）。
GAME_MARKERS = ("cecilia-bootstrap.exe", "remielle.exe", "harp.dll",
                "ZenlessZoneZeroBeta.exe", "version_info")

# remielle 可能要往下找的子目录名（游戏根下常见写法）
# 2026-11-29 上游改名 cecilia；两代可能同时装着（旧端当备份），都要认
REMIELLE_SUBDIRS = ("cecilia", "remielle", "cecilia-src", "remielle-src",
                    "remielle_master", "Remielle")

# 扫盘时优先看的目录名（小写匹配，含子串即算候选）
HINT_WORDS = ("cecilia", "remielle", "zzz", "zenless", "绝区零", "3.", "game", "mihoyo",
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


def is_remielle_root(p: Path) -> bool:
    """目录是否像 remielle 根。

    强特征（rmctl / 资源表 / gamesv 源码）命中任意一条即可；
    只有「Persistent/LocalStorage」这个弱特征时，还要求它**不是**客户端数据目录
    （客户端也有同样的目录，见 _is_client_data_dir）。
    """
    try:
        if not p.is_dir():
            return False
    except OSError:
        return False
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
            if p.joinpath(*parts).exists():
                return True
        except OSError:
            continue
    return False


def is_game_root(p: Path) -> bool:
    """目录是否像游戏根（客户端 exe / version_info 所在层）。"""
    try:
        if not p.is_dir():
            return False
    except OSError:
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
    for name in REMIELLE_SUBDIRS:
        cand = p / name
        if is_remielle_root(cand):
            return cand
    return None


def rmctl_in(p: Path) -> Path:
    return p / "zig-out" / "bin" / "rmctl.exe"


# ★ 2026-11-14：两代端并存，目录特征和存档路径都不同。
#   legacy  = 旧端（remielle-legacy，dpsv/sdksv/gamesv/rmctl 多 exe，assets/filecfg/*.zon）
#   remielle2 = 新端（xeon 重写版，单 remielle.exe，assets/TemplateTb/*.bin）
#   判据用「新端独有的文件」，别用名字猜。
EDITION_LEGACY = "legacy"
EDITION_NEW = "remielle2"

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
    return p / "Persistent" / "LocalStorage"


def find_new_storage(*bases: Path) -> Path | None:
    """在若干候选目录里找新端的 players 目录。

    ★ 2026-11-29 上游改名 cecilia，storage 根从 `remielle-storage` 变成
      `cecilia-storage`；两种都认（老装还在用旧名）。
    """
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


def _looks_like_game_dir(p: Path) -> bool:
    """目录像不像游戏根（exe / version_info / *_Data 目录，任一命中）。"""
    try:
        if not p.is_dir():
            return False
    except OSError:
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
        rank = 0
        try:
            if (d / "remielle.exe").is_file():
                rank -= 2          # 有 loader 最优先
        except OSError:
            pass
        try:
            if (d / "ZenlessZoneZeroBeta.exe").is_file():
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
        client = client_in(game)
        if client is None:
            out["problems"].append(
                f"{game} 里没有 remielle.exe / ZenlessZoneZeroBeta.exe（客户端不在这里？）")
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
        out["saveDir"] = str(sdir) if sdir.parent.is_dir() or sdir.is_dir() else ""
        if not rmctl.is_file():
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

    # 1) 给的是文件（rmctl.exe / 客户端 exe / 新端存档 <uid>.bin）
    if p.is_file():
        low = p.name.lower()
        if low == "rmctl.exe":
            rem = p.parent.parent.parent          # <remielle>/zig-out/bin/rmctl.exe
            res.update(_describe(rem, None))
            res["kind"] = "rmctl"
            return res
        if low in ("remielle.exe", "zenlesszonezerobeta.exe"):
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
                    ("ok", "remielle", "gameRoot", "rmctl", "saveDir", "client", "edition")})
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
    got["kind"] = "remielle" if remielle else ("游戏根" if game else "")
    got["depth"] = depth
    # 打分：装了 rmctl 的最优先，其次有存档/客户端/资源表
    score = 0
    if got.get("rmctl"):
        score += 5
    if got.get("saveDir"):
        score += 3
    if got.get("client"):
        score += 3
    if got.get("remielle"):
        score += 2
    if got.get("gameRoot"):
        score += 1
    if "remielle.exe" in (got.get("client") or "").lower():
        score += 2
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
    return _scan_roots(rs, depth=depth, deadline_s=deadline_s, max_dirs=max_dirs)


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
        got = locate_from(env_rem)
        if got.get("remielle"):
            rem = Path(got["remielle"])
            out["reason"] = "config" if cfg.get("remielle") else "env"
        else:
            # 配的路径不认得：明确说一句（别静默换成探测结果，用户会以为配置生效了）
            why = "；".join(got.get("problems") or []) or "不像 remielle 目录"
            src = "config.json 的 remielle" if cfg.get("remielle") else "环境变量 REMEILLE"
            out["problems"].append(f"{src} 不能直接用（{why}），改用自动探测")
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
        client = client_in(game)
        if client is not None:
            out["client"] = str(client)
        else:
            out["problems"].append(f"游戏根 {game} 里没有 remielle.exe / ZenlessZoneZeroBeta.exe")
    elif cfg_game and Path(cfg_game).is_dir():
        game = Path(cfg_game)
        out["game_root"] = str(game)
        sub = find_remielle_under(game)
        if sub is not None:
            out["remielle"] = str(sub)
            rem = sub
        client = client_in(game)
        if client is not None:
            out["client"] = str(client)

    # rmctl：config 有效就用，否则从 remielle 推
    if env_rmctl and Path(env_rmctl).is_file():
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
        found = find_new_storage(out["remielle"])
        if found is None:
            found = find_new_storage(out["game_root"])
        if found:
            out["save_dir"] = str(found)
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
