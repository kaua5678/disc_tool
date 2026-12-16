# -*- coding: utf-8 -*-
"""危局 / 深渊 / 试炼的「入口 → 副本期数」配置（remielle 的 hadal_zone）。

## 为什么需要单独一个模块

remielle 把「某个入口当前指向哪个副本 zone」存在 **`Persistent/LocalStorage/CALENDAR.bin`**，
和角色存档 `USD_<uid>.bin` 是**两个完全独立的文件**：

- 改盘走 `/api/bin/build` → 写 `USD_<uid>.bin`；角色**下线那一刻** gamesv 会用内存档覆盖它。
- 改期数走 rmctl `mod-hadal-entrance` → 改的是 gamesv **内存里**的 calendar，只在下线/重启时
  才可能落到 `CALENDAR.bin`（`app.zig` 的优雅关闭分支 `persistent.saveCalendar(io)`）。

所以「改完期数不会被角色退出覆写」是**正常的**——那条覆写路径只针对 USD_*.bin。
但反过来也有坑：`zzz_server.ps1 stop` 是 `Stop-Process -Force` 直接杀，
**不会走优雅关闭**，于是内存里的改动**重启就没了**。所以这里除了调 rmctl 改内存，
还会把同样的值写进 `CALENDAR.bin`，保证重启后仍然生效。

## ★★ 2026-12-06：新端（cecilia）走的是**完全另一套**机制 —— 改 .zon，不用重编译

旧端上面那套（rmctl 改内存 + CALENDAR.bin 持久化）在**新端不适用**：
新端没有 rmctl、没有 CALENDAR.bin（源码里 0 处引用）。

但新端**能改**，而且**不用重编译** —— 关键在这一行：

    src/main.zig:184-190
        var conf: Configuration = .defaults;          // 编译期内嵌的默认值
        try conf.updateFromFileOrExit(io, .{            // ← 运行时再读一次文件
            .path_cwd_relative = config_path_maybe orelse "cecilia.zon",
            .exit_if_not_found = config_path_maybe != null,
        });

也就是说：**每次启动服务端都会重新读工作目录里的 `cecilia.zon`**，
它覆盖编译期内嵌的 `defaults/cecilia.zon`（后者只是兜底默认值）。

★ **实测确证（2026-12-06，别再改回「必须重编译」的说法）**：
  ① 把 cwd 的 `cecilia.zon` 写成语法错误 → 服务端立刻
     `error: cecilia.zon:1:8: error: expected 'EOF', found '='` 退出（证明每次启动都重读）；
  ② 把 cwd 那份的 `.tag` 改成 `CNBetaWin9.9.9` → **运行中**的服务端
     `/query_dispatch?version=BOGUS` 立刻回 `Supported version: CNBetaWin9.9.9`
     （证明运行时配置真的驱动服务端行为，不只是「读了不报错」）；
  ③ `updateFromSlice` 对 slice 字段是**整体替换**语义（std 文档原文：
     "Slices and untagged unions are replaced in their entirey when specified"）
     → 只写 `.hadal` 不行，但**就地改一行 `.id = N` 是安全的**（不碰别的字段）。

★ 顺带纠正两个流传的错误说法：
  · standalone 整合包 README 里写「cecilia.zon 是编译期内嵌，改了必须重编译」—— **错的**，
    包里 `server\cecilia.zon` 就是运行时配置。
  · AGENTS.md 原来写「新端危局只能改 defaults/cecilia.zon 再重启服务端」——
    `defaults/cecilia.zon` 才是编译期内嵌的那份（改了**要**重编译）；
    运行时该改的是**工作目录根下那份** `cecilia.zon`（改了**不用**重编译）。

新端的做法：改 cwd 的 `cecilia.zon` → 重启服务端 → 生效。

## CALENDAR.bin 格式（对齐 gamesv/src/logic/Calendar.zig）

    u32  save_version           // 必须等于源码里的 save_version，否则服务端 reset 成默认值
    u32  entrance_zones[20]     // Entrance 枚举下标 → zone_id（0 表示 none）

Entrance 枚举最大值为 19，所以是 20 个槽位；`OptionalZone` 是 `enum(u32)`，
`HadalZone` 是 `extern struct`，无 padding。文件总长 = 4 + 20*4 = **84 字节**。
"""
from __future__ import annotations

import json
import re
import struct
from pathlib import Path

def decode_runtime_log(raw: bytes) -> tuple[str, str, float]:
    nul_density = raw.count(bytes([0])) / max(1, len(raw))
    if raw.startswith(bytes([239, 187, 191])):
        encoding = "utf-8-sig"
    elif raw.startswith(bytes([254, 255])):
        encoding = "utf-16-be"
    elif raw.startswith(bytes([255, 254])) or nul_density > 0.2:
        encoding = "utf-16-le"
    else:
        encoding = "utf-8"
    text = raw.decode(encoding, errors="replace").replace(chr(0), "")
    if text.startswith(chr(0xFEFF)):
        text = text[1:]
    return text, encoding, nul_density

def decode_hadal_battle_body(raw: bytes) -> dict:
    """Decode StartHadalZoneBattleCsReq using client352 descriptor fields and XORs."""
    from pb import decode_fields
    fields = {no: value for no, wire, value in decode_fields(raw) if wire == 0}
    required = (2, 5, 6)
    if not all(no in fields for no in required):
        raise ValueError("missing required client352 fields")
    return {"zoneId": int(fields[5]) ^ 12931, "layerIndex": int(fields[2]) ^ 12927, "layerItemId": int(fields[6]) ^ 13499}


def parse_live_hadal_log(text: str, runtime_dir: Path | None = None) -> dict:
    reconcile_re = re.compile(r"calendar entrance (\d+): unavailable zone (\d+) -> (\d+)")
    capture_re = re.compile(r"battle capture StartHadalZoneBattleCsReq cmd=8746 bytes=(\d+): (\S+)")
    reconcile, captures, records = [], [], []
    for line_no, line in enumerate(text.splitlines(), 1):
        m = reconcile_re.search(line)
        if m:
            reconcile.append({"kind": "启动reconcile", "line": line_no, "entrance": int(m.group(1)), "fromZone": int(m.group(2)), "toZone": int(m.group(3))})
        c = capture_re.search(line)
        if c:
            item = {"line": line_no, "bytes": int(c.group(1)), "path": c.group(2), "decoded": False}
            if runtime_dir is not None:
                try:
                    body = decode_hadal_battle_body((Path(runtime_dir) / c.group(2) / "body.pb").read_bytes())
                    if len((Path(runtime_dir) / c.group(2) / "body.pb").read_bytes()) == item["bytes"]:
                        item.update(body, decoded=True)
                except (OSError, ValueError, ImportError):
                    pass
            captures.append(item)
    for item in captures:
        if item.get("decoded"):
            records.append({"kind": "开战请求", **{k: item[k] for k in ("zoneId", "layerIndex", "layerItemId")}, "line": item["line"], "capture": item["path"]})
    return {"readable": True, "reconcile": reconcile, "captures": captures, "records": records}


def live_hadal_log_info(runtime_dir: Path | None = None) -> dict:
    if runtime_dir is None:
        root = _remielle_root()
        runtime_dir = (root / "runtime") if root else Path(__file__).resolve().parent.parent / "_scratch" / "client-352" / "our-run" / "runtime"
    runtime_dir = Path(runtime_dir)
    for path in sorted(runtime_dir.glob("game-*.err.log"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            text, encoding, nul_density = decode_runtime_log(path.read_bytes())
        except OSError:
            continue
        parsed = parse_live_hadal_log(text, runtime_dir)
        if parsed["reconcile"] or parsed["captures"]:
            return {**parsed, "path": str(path), "encoding": encoding, "nulDensity": nul_density, "runtimeEvidence": "启动日志reconcile可能被运行期ModHadalZoneSchedule改变；battle capture是实际请求"}
    return {"readable": False, "records": [], "reconcile": [], "captures": [], "reason": "现役 gamesv 日志读不到入口同步/开战 zone 与 layer；不能用磁盘值代替内存值。"}


ROOT = Path(__file__).resolve().parent
CALENDAR_NAME = "CALENDAR.bin"

# Nanoka 中文危局：按 modes[].id + stage_num 对齐 ZoneInfo 的怪物键，不能按短号映射。
# 01–53 取计算器 data/raw/bosses/zh；54–57 取 static.nanoka.cc/zzz/3.5.2+21242081/zh/boss/{id}.json。
# 6905411 第一关 name 是占位符，取 monster_list 中 40020 的本体名。保留异构后缀。
BOSS_NAMES_ZH = {
    "Awakener": "魇缚者·叶释渊",
    "ClonedBlackWolf": "复写体·猎血清道夫",
    "ComplexCorrupted": "未知复合侵蚀体",
    "Cottus": "初生死路屠夫",
    "CottusGrey": "死路屠夫",
    "GirReborn": "基塔布鲁·滞变畸兽",
    "GirReborn_HC": "异构·基塔布鲁·滞变畸兽",
    "Girtablu": "基塔布鲁",
    "Girtablu_HC": "异构·基塔布鲁",
    "GraymaneCenturion": "猎血清道夫",
    "HollowHeretics": "异构·以太异体·特里薇亚",
    "HollowVenger": "以太异体·特里薇亚",
    "IsoldetheDefiler": "「亵渎者」",
    "Larval": "库萨里库",
    "Larval_EX": "异构·库萨里库",
    "MentorMevorakh": "秽息司祭",
    "Mutant": "焚昼余火·法厄同",
    "Mutant_HC": "异构·焚昼余火·法厄同",
    "NamelessOne": "秽息妖鬼·名可名",
    "NotoriousCottus": "恶名·死路屠夫",
    "NotoriousMarionette": "恶名·冥宁芙",
    "NotoriousPompey": "恶名·庞培",
    "SacrificeBringer": "牲鬼·布林格",
    "SymbioticEtherealSinner": "熔狱行赭",
    "Transgressor": "新生之结·无名容盏",
    "TyphonDestroyer": "自律强袭单位·「提丰·破坏者型」",
    "TyrantPompey": "「霸主侵蚀体·庞培」",
    "VeritasPress": "「真理号」",
    "Vesper": "叛律孤歌·薇斯珀",
    "Vessel": "太初梦魇·「始主」",
    "WanderingHunter": "彷徨猎手",
}

# Entrance 枚举里「不对应真实入口」的空位（源码注释写了 12/15 是 spacer）
SPACER_INDEXES = {12, 15}

# ★★ 2026-12-13：kaysanrooms 3.5.2 运行包（our-run）只有 bin/defaults/runtime/scripts，
#   **没有源码和 assets**。入口枚举 / Calendar 默认值 / ZoneInfoTemplateTb 全都被编进
#   remielle-gamesv.exe，运行包里读不到 —— hadal 面板会整块空掉。
#   这份 JSON 是从上游 server/ 源码逐项抽出来的真实 3.5.2 数据（599 行 / 200 个 zone），
#   由打包流程随 hadal.py 一起发出去；数据来源与哈希也写在文件里。
KAYSAN_DATA_NAME = "kaysan_hadal_352.json"
_KAYSAN_DATA_CACHE: dict | None = None


def _is_kaysan_root(p: Path | None) -> bool:
    import locate
    return p is not None and locate.is_kaysan_package(Path(p))


def _kaysan_data() -> dict:
    """加载 `kaysan_hadal_352.json`（静态 3.5.2 数据）。失败返回 {}。"""
    global _KAYSAN_DATA_CACHE
    if _KAYSAN_DATA_CACHE is not None:
        return _KAYSAN_DATA_CACHE
    p = ROOT / KAYSAN_DATA_NAME
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        data = {}
    _KAYSAN_DATA_CACHE = data if isinstance(data, dict) else {}
    return _KAYSAN_DATA_CACHE



def _kaysan_zone_rows_from_json() -> list[dict]:
    data = _kaysan_data()
    pool = data.get("namePool") or []
    out: list[dict] = []
    for item in (data.get("zones") or []):
        try:
            zid, eid, layer = int(item[0]), int(item[1]), int(item[2])
            ni = int(item[3]) if len(item) > 3 else -1
            name = str(pool[ni]) if 0 <= ni < len(pool) else ""
        except (TypeError, ValueError, IndexError):
            continue
        out.append({"id": zid, "name": name, "layerIndex": layer,
                    "entranceId": eid, "baseZoneId": 0})
    return out


def _parse_entrance_enum(text: str) -> dict[int, str]:
    """从 Calendar.zig 文本里抽 Entrance 枚举（name = index）。"""
    body = re.search(r"pub const Entrance = enum\(u32\) \{(.*?)\n    \};", text, re.S)
    out: dict[int, str] = {}
    if body:
        for em in re.finditer(r"^\s*([a-z_][a-z0-9_]*)\s*=\s*(\d+),", body.group(1), re.M):
            out[int(em.group(2))] = em.group(1)
    return out


def _kaysan_calendar_meta(remielle: Path | None) -> tuple[int, dict[int, str], dict[int, int], dict[str, int]] | None:
    """kaysan 的 (save_version, {下标: 入口名}, {下标: 默认 zone}, {入口名: entrance_id})。

    有源码就解析源码（上游包 / 开发树，跟随上游更新）；只有运行包就回落到静态 JSON。
    两者都缺 → None。
    """
    if not _is_kaysan_root(remielle):
        return None
    cal = _kaysan_data().get("calendar") or {}
    src = remielle / "server"
    if src.is_dir():
        p = src / "gamesv" / "src" / "logic" / "Calendar.zig"
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        if text:
            m = re.search(r"const save_version: u32 = (\d+);", text)
            if m:
                names = _parse_entrance_enum(text)
                defaults: dict[int, int] = {}
                name_to_idx = {nm: i for i, nm in names.items()}
                for dm in re.finditer(
                    r"ez\[Entrance\.([a-z_][a-z0-9_]*)\.toIndex\(\)\]\s*=\s*@enumFromInt\((\d+)\);",
                    text,
                ):
                    idx = name_to_idx.get(dm.group(1))
                    if idx is not None:
                        defaults[idx] = int(dm.group(2))
                # 仅当源码与快照匹配时采用上游首次启动修正后的默认值。
                if defaults == dict(cal.get("rawDefaults", [])) and cal.get("defaults"):
                    defaults = dict(cal["defaults"])
                return int(m.group(1)), names, defaults, _parse_to_entrance_id(text)
    if not cal.get("entrances"):
        return None
    names = {slot: name for name, slot, eid in cal["entrances"]}
    ids = {name: eid for name, slot, eid in cal["entrances"]}
    return int(cal["saveVersion"]), names, dict(cal["defaults"]), ids



def _legacy_root() -> Path | None:
    """旧端根（remielle-legacy / kaysanrooms 3.5.2 都算旧端）。

    旧端才有 gamesv / Calendar.zig / rmctl / CALENDAR.bin；kaysanrooms 的**运行包**
    不带源码，但仍按旧端处理（判据见 `_is_kaysan_root`）。

    ★★★ 2026-12-06 用户报的 bug：「危局面板整块是空的 / 选不了期数」。
      根因：新端（cecilia）**没有 gamesv 目录**，也就没有 Calendar.zig —— 入口枚举和
      默认值都改由 `src/Configuration.zig` + `defaults/cecilia.zon` 提供，
      而 `_remielle_root()` 现在（两代同装时）返回的是 cecilia。
      于是 `entrance_names()` / `_parse_calendar_zig()` 读不到文件 → 空表 →
      `/api/hadal/info` 的 entries 为空 → 前端「没有可改的入口」。
      更要命的是**两端的入口下标是同一套**（free_training=901、adversity=16..19…），
      所以入口名可以从旧端源码安全地取；zone 表则新端自己也有（TemplateTb），不受影响。

    → 现在的口径：**入口枚举/默认值 = 优先找有 gamesv 的那份源码**（旧端），
      找不到才回落到当前根；一个都找不到时再走 `_new_edition_entrances()`（cecilia 自己的配置）。
    """
    import json

    cfg_path = ROOT / "config.json"
    cfg = {}
    if cfg_path.exists():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        except (json.JSONDecodeError, UnicodeDecodeError, OSError):
            cfg = {}
    cands: list[Path] = []
    cfg_rem = str(cfg.get("remielle") or "").strip()
    if cfg_rem:
        cands.append(Path(cfg_rem))
    cur = _remielle_root()
    if cur is not None:
        # 两代常常是同一个游戏根下的兄弟目录（F:\3.2\cecilia 与 F:\3.2\remielle）
        cands.append(cur.parent / "remielle")
        cands.append(cur)
    for p in cands:
        try:
            if (p / "gamesv" / "src" / "logic" / "Calendar.zig").is_file():
                return p
            # ★ 2026-12-13：kaysanrooms 运行包没有源码，但它**是旧端（gamesv/rmctl/CALENDAR.bin）**，
            #   不能因为读不到 Calendar.zig 就当成“没有旧端”。上游包则源码在 <包>/server 下。
            if _is_kaysan_root(p):
                return p
        except OSError:
            continue
    return None


# ceciia（新端）的入口枚举在 src/Configuration.zig，默认在 defaults/cecilia.zon；
# ⚠ 这两处都是**新端专有**，旧端没有，别在别的模块里乱读。
_NEW_CONFIG_ZIG = ("src", "Configuration.zig")
_NEW_DEFAULTS_ZON = ("defaults", "cecilia.zon")
_NEW_DEFAULTS_ZON_OLDNAME = ("defaults", "remielle.zon")


def _new_edition_entrances(remielle: Path) -> tuple[int, dict[int, str], dict[int, int]]:
    """新端（cecilia）的 (save_version, {下标: 入口名}, {下标: 默认 zone})。

    ★ 新端**根本没有 CALENDAR.bin 这套**（源码里 0 处引用，入口表是编译期/celila.zon 常量），
      所以这里没有 save_version —— 返回 0，调用方据此知道「新端不可写盘」。
    入口枚举：`src/Configuration.zig` 的 `pub const EntranceId = enum(u32) { ... }`
    默认值：  `defaults/cecilia.zon` 的 `.hadal = .{ .zones = .{ .{ .entrance = .x, .id = N }, ... } }`
    解析失败返回 (0, {}, {})，调用方继续按「读不到」处理。
    """
    out_names: dict[int, str] = {}
    cfg = remielle / _NEW_CONFIG_ZIG[0] / _NEW_CONFIG_ZIG[1]
    try:
        text = cfg.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return 0, {}, {}
    # 枚举体里还嵌着一行 `pub const count = @typeInfo(...);`，不能非贪婪到第一个 `};`：
    # 按「缩进 4 空格的 `};`」收尾（enum 自己的结束行，见 Configuration.zig:103）。
    m = re.search(r"^ {4}pub const EntranceId = enum\(u32\) \{", text, re.M)
    if not m:
        return 0, {}, {}
    end = re.search(r"^ {4}\};", text[m.end():], re.M)
    if not end:
        return 0, {}, {}
    body = text[m.end():m.end() + end.start()]
    for em in re.finditer(r"^\s*([a-z_][a-z0-9_]*)\s*=\s*(\d+),", body, re.M):
        out_names[int(em.group(2))] = em.group(1)

    zon = remielle / _NEW_DEFAULTS_ZON[0] / _NEW_DEFAULTS_ZON[1]
    if not zon.is_file():
        zon = remielle / _NEW_DEFAULTS_ZON_OLDNAME[0] / _NEW_DEFAULTS_ZON_OLDNAME[1]
    out_defaults: dict[int, int] = {}
    try:
        ztext = zon.read_text(encoding="utf-8", errors="replace")
    except OSError:
        ztext = ""
    name_to_idx = {nm: i for i, nm in out_names.items()}
    for dm in re.finditer(
        r"\{\s*\.entrance\s*=\s*\.([a-z_][a-z0-9_]*)\s*,\s*\.id\s*=\s*(\d+)\s*\}",
        ztext,
    ):
        idx = name_to_idx.get(dm.group(1))
        if idx is not None:
            out_defaults[idx] = int(dm.group(2))
    return 0, out_names, out_defaults


def _remielle_root() -> Path | None:
    """remielle 根目录（和 server.py 走同一套 locate 校验，不盲信 config 里的绝对路径）。"""
    import json
    import os

    cfg_path = ROOT / "config.json"
    cfg = {}
    if cfg_path.exists():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        except (json.JSONDecodeError, UnicodeDecodeError, OSError):
            cfg = {}

    # locate.resolve_paths 已经做了「config 路径真实存在才采信 → 否则扫盘」的校验
    try:
        import locate

        got = locate.resolve_paths(cfg).get("remielle")
        if got:
            return Path(got)
    except Exception:  # noqa: BLE001
        pass

    # 兜底：环境变量 / config 显式给的（仍要求目录真实存在）
    rem = os.environ.get("REMEILLE") or cfg.get("remielle") or ""
    if rem and Path(rem).is_dir():
        p = Path(rem)
        return p if (p / "gamesv").exists() else (p / "remielle" if (p / "remielle").exists() else p)
    return None

# ---------------------------------------------------------------- 两代的资源表

def is_new_edition_root(remielle: Path | None) -> bool:
    """这个 remielle/cecilia 根是不是**新端**（没有 gamesv、用 TemplateTb）。

    ★ 判据看「有没有 gamesv/Calendar.zig」而不是看目录名：两代同装时目录名可能是
      cecilia / remielle 任意一个，名字不可靠（用户还会手动改名）。
    """
    if remielle is None:
        return False
    # ★★★ kaysanrooms 3.5.2 是**旧端**（gamesv + rmctl + CALENDAR.bin），只是运行包不带源码。
    #   以前这里只看 gamesv/Calendar.zig → our-run 被判成新端 → save_calendar 直接拒绝、
    #   entrance_names 也去读 cecilia 的 Configuration.zig（根本没有）→ 危局面板整块空。
    if _is_kaysan_root(remielle):
        return False
    try:
        return not (remielle / "gamesv" / "src" / "logic" / "Calendar.zig").is_file()
    except OSError:
        return False


def _zone_source(remielle: Path) -> tuple[str, Path]:
    """这个 remielle 目录的 zone 表在哪一代、在哪个文件。

    legacy : assets/filecfg/ZoneInfoTemplateTb.zon（文本 zon；kaysan 上游包在 <包>/server 下）
    kaysan-static : 运行包没有 assets → 随包的 kaysan_hadal_352.json
    remielle2（现名 cecilia）: assets/TemplateTb/ZoneInfoTemplateTb.bin（FlatBuffers）
    """
    # kaysan 上游包 / 直接指到 server/：源码树用 filecfg/*.zon
    for cand in (remielle, remielle / "server"):
        zon = cand / "assets" / "filecfg" / "ZoneInfoTemplateTb.zon"
        if zon.is_file():
            return "legacy", zon
    # kaysan 运行包（our-run，没有 assets）：用随包发布的静态 3.5.2 数据
    if _is_kaysan_root(remielle) and _kaysan_data().get("zones"):
        return "kaysan-static", ROOT / KAYSAN_DATA_NAME
    tbin = remielle / "assets" / "TemplateTb" / "ZoneInfoTemplateTb.bin"
    if tbin.is_file():
        return "cecilia", tbin
    return "", remielle / "assets" / "filecfg" / "ZoneInfoTemplateTb.zon"


def _zone_rows(remielle: Path) -> list[dict]:
    """统一的 zone 行：{id, name, layerIndex, entranceId, baseZoneId}。

    ★ 两代走同一个出口，别在调用点各写一遍——以前 hadal 只认 .zon，
      新端（3.5.1 起有 TemplateTb）会静默读到空表，UI 里整块危局都点不了。
    """
    kind, path = _zone_source(remielle)
    if kind == "legacy":
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return []
        out = []
        for chunk in re.split(r"\n\s*\.\{", text)[1:]:
            z = re.search(r"\.zone_id\s*=\s*(\d+)", chunk)
            if not z:
                continue
            e = re.search(r"\.entrance_id\s*=\s*(\d+)", chunk)
            n = re.search(r'\.name\s*=\s*"([^"]+)"', chunk)
            li = re.search(r"\.layer_index\s*=\s*(\d+)", chunk)
            bz = re.search(r"\.base_zone_id\s*=\s*(\d+)", chunk)
            out.append({
                "id": int(z.group(1)),
                "name": n.group(1) if n else "",
                "layerIndex": int(li.group(1)) if li else 0,
                "entranceId": int(e.group(1)) if e else 0,
                "baseZoneId": int(bz.group(1)) if bz else 0,
            })
        return out
    if kind == "kaysan-static":
        # 运行包（our-run）没有 assets：用随包发布的真实 3.5.2 静态数据。
        return _kaysan_zone_rows_from_json()
    if kind == "cecilia":
        try:
            import template_tb as tb
        except Exception:  # noqa: BLE001
            return []
        try:
            rows = tb.zone_info(path.parent)
        except Exception:  # noqa: BLE001
            return []
        return [{
            "id": int(r["id"]),
            "name": r.get("name") or "",
            "layerIndex": int(r.get("layerIndex") or 0),
            "entranceId": int(r.get("entranceId") or 0),
            "baseZoneId": int(r.get("baseZoneId") or 0),
        } for r in rows]
    return []


def _parse_to_entrance_id(text: str) -> dict[str, int]:
    """解析 `Entrance.toEntranceId()` 里的「入口名 → entrance_id」特例。

    ★ 为什么必须有（2026-11-02 真 bug）：`ZoneInfoTemplateTb.zon` 是按
      **entrance_id** 分组的，而 Calendar.zig 的 `Entrance` 枚举用的是**下标**，
      两者对 `free_training` 不一样：

          free_training = 0,   // 下标
          pub fn toEntranceId(e: Entrance) u32 {
              .free_training => 901,   // ← entrance_id 是 901！
              else => @intFromEnum(e),
          }

      只按下标分组的话，木桩（死路屠夫 890011）会挂在键 901 下、下标 0 拿不到 options，
      前端就显示「此入口无可选项」——**用户根本改不了木桩那一项**。
    """
    out: dict[str, int] = {}
    m = re.search(r"pub fn toEntranceId\(e: Entrance\) u32 \{(.*?)\n    \}", text, re.S)
    if not m:
        return out
    for em in re.finditer(r"\.([a-z_][a-z0-9_]*)\s*=>\s*(\d+),", m.group(1)):
        out[em.group(1)] = int(em.group(2))
    return out


def _parse_calendar_zig(remielle: Path) -> tuple[int, dict[int, int]] | None:
    """从 Calendar.zig 解析 save_version、Entrance 枚举名和默认 entrance_zones。

    直接读源码而不是硬编码：版本升级时上游会平移这些 id（3.3.4→3.4.1 就整体挪过），
    硬编码必然过期。解析失败返回 None，由调用方降级。

    ★ kaysanrooms 运行包没有源码 → 回落到随包的 `kaysan_hadal_352.json`（真实 3.5.2 数据）。
    """
    meta = _kaysan_calendar_meta(remielle) if _is_kaysan_root(remielle) else None
    if meta is not None:
        return int(meta[0]), dict(meta[2])
    p = remielle / "gamesv" / "src" / "logic" / "Calendar.zig"
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None

    m = re.search(r"const save_version: u32 = (\d+);", text)
    if not m:
        return None
    version = int(m.group(1))

    # Entrance 枚举： name = index,
    enum_body = re.search(r"pub const Entrance = enum\(u32\) \{(.*?)\n    \};", text, re.S)
    names: dict[int, str] = {}
    if enum_body:
        for em in re.finditer(r"^\s*([a-z_][a-z0-9_]*)\s*=\s*(\d+),", enum_body.group(1), re.M):
            names[int(em.group(2))] = em.group(1)

    # 默认值： ez[Entrance.xxx.toIndex()] = @enumFromInt(12345);
    defaults: dict[int, int] = {}
    for dm in re.finditer(
        r"ez\[Entrance\.([a-z_][a-z0-9_]*)\.toIndex\(\)\]\s*=\s*@enumFromInt\((\d+)\);", text
    ):
        name, zone = dm.group(1), int(dm.group(2))
        for idx, nm in names.items():
            if nm == name:
                defaults[idx] = zone
                break

    return version, defaults


def is_server_running(log_dir: Path | None = None) -> bool:
    """服务端在不在跑。**委托给 launch.server_running（全工具唯一实现）**。

    ★★ 2026-12-07：这里原来写死「看 gamesv 的 ctl 端口 15810/udp」。
      新端（cecilia）没有 ctl，那条端口永远不通 → 危局面板/战绩诊断里的
      serverRunning 恒为 False（前端据此禁用「改期数」按钮、提示「服务端没在跑」）。
      判端 + 端口口径只有一份：launch.server_running() 会按端挑
      （新端 TCP 12401+20501 / 旧端 UDP 20501+15810）。
    """
    try:
        from launch import server_running
        return server_running(_remielle_root())
    except (ImportError, OSError):
        return False


def calendar_path(remielle: Path | None = None) -> Path | None:
    """CALENDAR.bin 的路径。

    ★ 不要直接拿 config.json 的 save_dir 拼路径：那是「在作者机器上」的绝对路径，
      copy 到别人机器上很可能指向不存在的目录，然后 save_calendar 会在那里
      mkdir 出一棵空树（甚至撞权限 → 拒绝访问）。这里一律走 locate.resolve_paths，
      它对「配的路径是否真实存在」做过校验，不存在就自动扫盘。

    显式选中的 kaysan 包必须使用本包 runtime，不能被全局 SAVE_DIR 带偏。
    """
    if remielle is not None:
        root = Path(remielle)
        if _is_kaysan_root(root):
            return root / "runtime" / "Persistent" / "LocalStorage" / CALENDAR_NAME
        # 非 kaysan 的显式根保持旧行为（继续走下面的全局 SAVE_DIR / locate 解析）。

    import json
    import os

    save_dir = os.environ.get("SAVE_DIR") or ""
    if not save_dir:
        cfg_path = ROOT / "config.json"
        cfg: dict = {}
        if cfg_path.exists():
            try:
                cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
            except (json.JSONDecodeError, UnicodeDecodeError, OSError):
                cfg = {}
        try:
            import locate

            save_dir = locate.resolve_paths(cfg).get("save_dir") or ""
        except Exception:  # noqa: BLE001
            save_dir = ""
    if not save_dir:
        rem = _remielle_root()
        if rem:
            if _is_kaysan_root(rem):
                save_dir = str(rem / "runtime" / "Persistent" / "LocalStorage")
            else:
                save_dir = str(rem / "Persistent" / "LocalStorage")
    return Path(save_dir) / CALENDAR_NAME if save_dir else None


def load_current(remielle: Path | None = None) -> dict:
    """当前生效的入口 → zone 映射。

    优先级：CALENDAR.bin（磁盘）→ Calendar.zig 默认值。
    注意服务端在跑时，**内存里的值才是真正生效的**，磁盘可能落后；这个差异在返回值里标出来。
    """
    remielle = remielle or _remielle_root()
    parsed = _parse_calendar_zig(remielle) if remielle else None
    version, defaults = parsed if parsed else (None, {})

    disk: dict[int, int] = {}
    disk_ok = False
    # ★ 显式根优先（kaysan：<pkg>/runtime/Persistent/LocalStorage；不让全局 config 带偏）
    path = calendar_path(remielle)
    if path and path.exists():
        try:
            raw = path.read_bytes()
            if len(raw) >= 4:
                v = struct.unpack("<I", raw[:4])[0]
                if version is None or v == version:
                    count = (len(raw) - 4) // 4
                    vals = struct.unpack(f"<{count}I", raw[4:4 + count * 4])
                    disk = {i: z for i, z in enumerate(vals) if z}
                    disk_ok = True
        except (OSError, struct.error):
            disk_ok = False

    current = dict(defaults)
    current.update(disk)      # 磁盘值覆盖默认值
    return {
        "version": version,
        "defaults": defaults,
        "disk": disk,
        "diskOk": disk_ok,
        "current": current,
        "calendarPath": str(path) if path else "",
        "calendarExists": bool(path and path.exists()),
        # ★ 关键：rmctl / ctl 协议**没有任何读取命令**（只有 mod-* 写操作），所以
        #   「服务端内存里现在到底是多少」从外部拿不到。服务端在跑时，磁盘 CALENDAR.bin
        #   可能是旧的、甚至是默认值——它**不代表**当前生效值。界面必须据此如实标注。
        "truthSource": "disk" if disk_ok else "default",
    }


def entrance_names(remielle: Path | None = None) -> dict[int, str]:
    """入口下标 → 入口名（如 16 = boss_challenge_adversity_1）。

    入口枚举必须跟随显式选择的端：新端的 `free_training` 是 901，旧端是 0。
    两端并存时先按传入/解析出的当前端取枚举，再用另一端作为缺失源码时的补充。
    """
    selected = remielle or _remielle_root()
    # kaysanrooms（旧端，但运行包不带源码）：源码枚举或静态 JSON 二选一。
    if selected is not None and _is_kaysan_root(selected):
        meta = _kaysan_calendar_meta(selected)
        if meta is not None and meta[1]:
            return dict(meta[1])
    if selected is not None and is_new_edition_root(selected):
        _, names, _defaults = _new_edition_entrances(selected)
        if names:
            return names
    base = _legacy_root() or selected
    if base is not None:
        parsed = _parse_calendar_zig(base)
        if parsed:
            # 重新解析一次名字（_parse_calendar_zig 只回传 defaults，名字再抽一遍）
            p = base / "gamesv" / "src" / "logic" / "Calendar.zig"
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            out = _parse_entrance_enum(text) if text else {}
            if out:
                return out

    # 新端：入口枚举在 src/Configuration.zig（下标与旧端一致，free_training 仍是 901）
    for cand in (remielle, _remielle_root()):
        if cand is None:
            continue
        _, names, _defaults = _new_edition_entrances(cand)
        if names:
            return names
    return {}


def _zone_style(ent: int, stages: int) -> str:
    """式舆（深渊周期）这一期是「老式舆 7 间」还是「新式舆 5 间」。

    ★ 2026-11-13 用户指出的口径：「第一间的式舆是老式舆的7间，新式舆是5间」。
      起因是 2.0 改版：剧变节点从 7 道防线改成 4 道 + 第 5 道（3 个挑战关卡）。
      判据用**表里的关数**（`layer_index` 去重），不要用 id 大小：
      `620011`/`620021` 这两个 6 位 id 数值上比 62038 大，但它们其实是 62001/62002 的变体、仍是 7 间。
      只有 `hadal_zone_scheduled_*` 三个入口打这个标；危局/稳定/伏击那些入口不打。
    """
    if ent not in (1, 13, 14):
        return ""
    if stages == 7:
        return "old"
    if stages == 5:
        return "new"
    return ""


def all_zones(remielle: Path | None = None) -> dict[int, list[dict]]:
    """**全部** zone（不按入口过滤）：{zone_id: [{entranceId, layers, names}]}。

    ★ 为什么需要它（2026-11-28 用户报「危局更新了，但我们没对应选项」）：
      工具的下拉只列「本入口下的 zone」，而服务端 modHadalZoneSchedule 只校验
      「zone 在 ZoneInfoTemplateTb 里有层」，**根本不校验它属于哪个 entrance**
      （旧端是 gamesv/src/control/calendar.zig 那两个条件；新端在 cecilia 的命令里）。
      所以官服新一期出来、而 CNBeta 资源表还没跟上的时候，
      用户只能眼看着「表里其实有这个 zone（挂在别的入口下）」却选不到。
      这个函数给前端做「手填 zone_id」的合法性参考：能查到就是服务端会接受的。

    ★ 2026-12-06：数据来源改走 _zone_rows()，两代（.zon / TemplateTb.bin）都认。
    """
    remielle = remielle or _remielle_root()
    if not remielle:
        return {}

    out: dict[int, dict] = {}
    for row in _zone_rows(remielle):
        zone_id = row["id"]
        if not zone_id:
            continue
        slot = out.setdefault(zone_id, {"id": zone_id, "layers": 0,
                                        "entrances": set(), "names": [], "indexes": set()})
        slot["layers"] += 1
        if row["entranceId"]:
            slot["entrances"].add(row["entranceId"])
        if row["layerIndex"]:
            slot["indexes"].add(row["layerIndex"])
        name = row["name"]
        if name and name not in slot["names"] and len(slot["names"]) < 3:
            slot["names"].append(name)

    for v in out.values():
        v["entrances"] = sorted(v["entrances"])
        v["stages"] = len(v["indexes"]) or v["layers"]
        v.pop("indexes", None)
        v["names"] = [re.sub(r"^OfficialName_", "", re.sub(r"^Monster_", "", nm))
                      for nm in v["names"]
                      if not re.fullmatch(r"\d+_(Impact)?LayerName_?\d+", nm)]
    return out


def entrance_names_for_zone(zone_id: int, remielle: Path | None = None) -> list[str]:
    """这个 zone 挂在**哪些入口**下（返回入口名，如 hadal_zone_scheduled_1）。

    ★ 别用 `entrance_ids()` 反查（2026-11-28 踩到）：那个函数只返回**特例**
      （现在只有 free_training → 901），默认恒等的那十几个入口不在里面，
      于是反查出来全是「未知入口」。正确的做法是拿 `entrance_names()`（下标 → 名）
      逐个比 zone 上记的 entrance_id。
    """
    info = zone_known(zone_id, remielle)
    if not info:
        return []
    names = entrance_names(remielle)
    to_id = entrance_ids(remielle)
    out = []
    for idx, name in sorted(names.items()):
        if to_id.get(name, idx) in (info.get("entrances") or []):
            out.append(name)
    return out


def zone_known(zone_id: int, remielle: Path | None = None) -> dict | None:
    """这个 zone 在本机服务端表里存在吗？存在则返回它的信息（层数 / 挂在哪几个入口）。"""
    return all_zones(remielle).get(int(zone_id))


def zones_without_entrance(remielle: Path | None = None) -> list[dict]:
    """List template zones whose entrance id is absent from Calendar's entrance table."""
    names = entrance_names(remielle)
    to_id = entrance_ids(remielle)
    entrance_ids_set = {to_id.get(name, index) for index, name in names.items()}
    grouped: dict[tuple[int, int], int] = {}
    for row in _zone_rows(remielle or _remielle_root()):
        eid = int(row["entranceId"])
        if eid not in entrance_ids_set:
            key = (int(row["id"]), eid)
            grouped[key] = grouped.get(key, 0) + 1
    return [{"id": zid, "entranceId": eid, "layers": layers, "stages": layers}
            for (zid, eid), layers in sorted(grouped.items())]


def _zone_family(zone_id: int) -> int:
    """Calendar.zig:33-37 的 zoneFamily：反复除 10 直到 < 100。"""
    family = int(zone_id)
    while family >= 100:
        family //= 10
    return family


def _decimal_digits(zone_id: int) -> int:
    """Calendar.zig:39-44 的 decimalDigits：十进制位数（0 算 1 位）。"""
    digits = 1
    remaining = int(zone_id)
    while remaining >= 10:
        remaining //= 10
        digits += 1
    return digits


def reconcile_warnings(remielle: Path | None = None) -> dict[str, dict[str, int]]:
    """Map selectable zones to the value Calendar.reconcileWithTemplates() would substitute.

    ★ 2026-12-13（y160）：以前拿 defaults[index] 当所有非法候选 zone 的替换值，
      entrance 16 的 100 个键因此全错。规则必须以 Calendar.zig:8-31 为准，
      **逐 previous zone 重算**（不能拿「默认值」反推）：

      1. 该 entrance 下存在 zone_id == previous 的模板行 → found，不预警；
      2. 否则替换值 = 同 entrance_id + 同 zoneFamily + 同 decimalDigits
         的表项里 max(zone_id)；
      3. 没有候选 → replacement == 0，不预警（不是回落到 defaults）。
    """
    if not _is_kaysan_root(remielle):
        return {}
    data = _kaysan_data().get("calendar") or {}
    if not data.get("reconcile"):
        return {}
    names = entrance_names(remielle)
    ids = entrance_ids(remielle)
    all_rows = _zone_rows(remielle)
    by_entrance: dict[int, list[int]] = {}
    for row in all_rows:
        by_entrance.setdefault(int(row["entranceId"]), []).append(int(row["id"]))
    # 候选 previous：资源表里的全部 zone（任何一期的旧存档都可能留在槽里），
    # 外加 Calendar.init 的历史默认值（rawDefaults，可能已不在表里）。
    candidate_zones = sorted({int(row["id"]) for row in all_rows})
    raw_defaults = dict(data.get("rawDefaults") or [])
    warnings: dict[str, dict[str, int]] = {}
    for index, entrance_name in names.items():
        if not entrance_name.startswith("boss_challenge_"):
            continue
        entrance_id = ids.get(entrance_name, index)
        rows = by_entrance.get(entrance_id, [])
        if not rows:
            continue
        valid = set(rows)
        candidates = list(candidate_zones)
        raw = int(raw_defaults.get(index, 0) or 0)
        if raw:
            candidates.append(raw)
        for previous in sorted(set(candidates)):
            if previous in valid:
                continue  # found = true → Calendar.zig 保持原值
            family = _zone_family(previous)
            digits = _decimal_digits(previous)
            replacements = [z for z in rows
                            if _zone_family(z) == family and _decimal_digits(z) == digits]
            if not replacements:
                continue  # 没有候选 → replacement = 0，不产生预警
            replacement = max(replacements)
            if replacement:
                warnings.setdefault(str(index), {})[str(previous)] = int(replacement)
    return warnings


def zones_by_entrance(remielle: Path | None = None) -> dict[int, list[dict]]:
    """按入口列出所有可选 zone。

    ★ 数据来源：_zone_rows()（旧端 assets/filecfg/*.zon、新端 assets/TemplateTb/*.bin
      都认）。2026-12-06 之前这里直接读 .zon，新端会静默读到空表。

    ★ 返回的 key 是 **Entrance 枚举下标**（= /api/hadal/* 里用的 index），
      不是 entrance_id。两者对 free_training 不同（下标 0 / entrance_id 901），
      以前直接拿 entrance_id 当 key，导致木桩那一项 options 为空、改不了。

    服务端只校验「这个 zone 在 ZoneInfoTemplateTb 里有层」，
    所以这里就是它的全部合法取值范围。
    """
    remielle = remielle or _remielle_root()
    if not remielle:
        return {}

    grouped: dict[int, dict[int, dict]] = {}
    for row in _zone_rows(remielle):
        zone_id = row["id"]
        if not zone_id or not row["entranceId"]:
            continue
        ent = row["entranceId"]
        slot = grouped.setdefault(
            ent, {}
        ).setdefault(zone_id, {"id": zone_id, "layers": 0, "names": [], "indexes": set()})
        slot["layers"] += 1
        if row["layerIndex"]:
            slot["indexes"].add(row["layerIndex"])
        name = row["name"]
        if name and name not in slot["names"] and len(slot["names"]) < 3:
            slot["names"].append(name)

    out: dict[int, list[dict]] = {}
    for ent, zones in grouped.items():
        rows = []
        for zid in sorted(zones):
            v = zones[zid]
            # `62001_LayerName1` / `62001_ImpactLayerName_1` 只是内部占位名，不是真实关卡名，
            # 当成名字显示只会让下拉变成「620631 · 62001_LayerName1 · 5 关」这种噪音。
            names = []
            for nm in v["names"]:
                if re.fullmatch(r"\d+_(Impact)?LayerName_?\d+", nm):
                    continue
                nm2 = re.sub(r"^OfficialName_", "", nm)
                nm2 = re.sub(r"^Monster_", "", nm2)
                nm2 = re.sub(r"^LayerName\d+$", "", nm2)
                if nm2:
                    names.append(BOSS_NAMES_ZH.get(nm2, nm2))
            # ★ layers = 表里的行数；stages = 真正有几「关」（layer_index 去重）。
            #   2026-11-13 用户指出「老式舆 7 间、新式舆 5 间」：新式舆的第 5 关下面还挂 3 个
            #   冲击子场，所以行数是 8 而关数是 5。只显示「8 层」会让人误以为期数是 8 关。
            stages = len(v["indexes"]) or v["layers"]
            rows.append({
                "id": zid,
                "layers": v["layers"],
                "stages": stages,
                # 式舆（深渊周期）1~3 号入口里：7 关 = 老式舆，5 关 = 新式舆（2.0 改版后的口径）。
                # 判据用关数而不是 id 大小 —— `620011`/`620021` 是两个 7 间变体，编号却比 62038 大。
                "style": _zone_style(ent, stages),
                "names": names,
            })
        out[ent] = rows

    # entrance_id → 枚举下标（默认恒等，Calendar.zig 的特例以源码为准）
    to_id = entrance_ids(remielle)
    names = entrance_names(remielle)
    by_index: dict[int, list[dict]] = {}
    consumed: set[int] = set()
    for idx, name in names.items():
        eid = to_id.get(name, idx)
        rows = out.get(eid)
        if rows:
            by_index[idx] = rows
            consumed.add(eid)
    # 认不出名字的 entrance_id 仍然保留（按原键），别静默丢数据
    for ent, rows in out.items():
        if ent not in consumed:
            by_index.setdefault(ent, rows)
    return by_index


ADVERSITY_PREFIX = "boss_challenge_adversity_"
TRIAL_PREFIX = "boss_challenge_trial_"






def trial_indexes(remielle: Path | None = None) -> list[int]:
    """普通危局的入口下标（trial_1/2/3/4 → 9/10/11/21），从小到大。

    ★ 和绝境同理（2026-12-06 用户实测「普通的我改了没用」）：
      游戏里普通危局也只显示一处，客户端认某个 entrance_id。
      资源表里 42~54 期全挂 entrance 9（trial_1），55→10、56→11、57→21，
      而上游 3.4.x 只配了 trial_1 一个（`git show 5af610b:defaults/cecilia.zon`）。
      → 改普通危局时**全部 trial 入口都写**，不管客户端认哪个都生效。
    """
    names = entrance_names(remielle)
    return sorted(i for i, n in names.items() if n.startswith(TRIAL_PREFIX))

def adversity_indexes(remielle: Path | None = None) -> list[int]:
    """绝境的 4 个入口下标（16/17/18/19），从小到大。"""
    names = entrance_names(remielle)
    return sorted(i for i, n in names.items() if n.startswith(ADVERSITY_PREFIX))


def zone_short(zone_id: int) -> str:
    """期数短号 = `zone_id` 的**第 4、5 位**（跳过 `690` 前缀）。

    ★ 这是用户朋友定的口径（2026-12-05）：「690522 / 690521 只有 52 是有用的」
      —— 同一期的「普通」和「绝境」共用同一个短号，绝境那个（尾号 2）才是有用的。

        690422  -> "42"      690432 -> "43"  ...  690532 -> "53"
        6905421 -> "54"      6905521 -> "55"     6905621 -> "56"

    ★ 所以短号**只在绝境候选内唯一**，别拿它做全表查表（690521/690522 都是 "52"）。
      绝境候选（entrance 16~19 合并）实测 42..56 共 15 个、0 冲突。
    非 690 段返回空串。

    ★★ 2026-12-06：**`zone_short_for_entry()` 已合并到这里**（用户指出
      「这个搜索只从 4 号位开始搜索不就行了」—— 三种长度的分支产物其实完全一致，
      200 个 zone 实测 0 差别）。保留 `zone_short_for_entry` 这个名字是给调用点用的别名，
      实现只有这一份，别在别处再切一次字符串。
    """
    s = str(int(zone_id))
    return s[3:5] if len(s) >= 5 and s.startswith("690") else ""


def zone_short_for_entry(zone_id: int) -> str:
    """**别名** —— 就是 `zone_short()`。

    ★★★ 2026-12-06：**一条规则就够了**（用户原话：「这个搜索只从 4 号位开始搜索
      不就行了」）。以前按长度分三种分支，那不是三条规则 ——
      5 位时 `s[3:]` 和 `s[3:5]` 是**同一个结果**（后面没字符了），
      所以三个分支的产物**完全一致**。实测本机全部 200 个 zone：**0 处差别**。

    ★ 我原先把 docstring 写成「5 位老格式一律取第 4、5 位会让 69001~69009 全撞成 00」
      —— **那是错的**。`69001` 的第 4、5 位是 `01`、`69009` 是 `09`，根本不撞。
      （错因：把「去掉 690 取后两位」和「取第 4、5 位」数错了位。）
      实测：`69001 69002 69003 69009` → `01 02 03 09`。

    ★ 唯一的真冲突是 **6 位 vs 5 位**：`69003`(5位) 和 `690031`(6位) 都是 `03`
      —— 但那是 6 位格式 `690 + 短号2 + 种类位1` **本来就设计成同短号**
      （和绝境的 `690521`/`690522` 同理），不是取位取错。
      所以 `resolve_zone_short()` 用 `ambiguous` 表达「同一短号有多个候选」，
      **不算错误、不禁用按钮**。

    ★ 短号**只在本入口内唯一**，解析必须限定在本入口候选里找，别做全局查表。
    """
    return zone_short(zone_id)

ZONE_KIND_TRIAL = "trial"
ZONE_KIND_ADVERSITY = "adversity"


def zone_kind(zone_id: int) -> str:
    """这个 zone 是「普通」还是「绝境」——**看编号里的种类位**。

    ★ 2026-12-05 用户朋友指出、我拿全部 76 个 690 段 zone 验过的规律：

        690 + 短号(2位) + 种类位(1位) + 其余
                          ↑ 1 = 普通  2 = 绝境

        690421 = 普通   /  690422 = 绝境     （同属短号 42）
        690521 = 普通   /  690522 = 绝境     （同属短号 52）
        6905411 = 普通  /  6905421 = 绝境    （同属短号 54）

      实测：绝境 15/15 全部是 2，普通（6/7 位那批）17/17 全部是 1，**0 例外**。
      ★ 用户原话「690522 690521 只有 52 是有用的」= 只有尾号 2 那个是绝境，
        普通那个（尾号 1）对这个功能没用。

    ★ 5 位老格式（69001~69041）没有种类位，返回空串 —— 那是早期危局，全挂在
      `boss_challenge_trial_1` 下，不是绝境。

    ★ 别改成「按 entrance 判」：entrance 只是服务端的槽位编号（16~19 还是历史平移过的），
      编号本身的种类位才是**数据自己**说的；而且 private server 换版本时 entrance 会挪，
      编号规律不会（用户原话「我不知道私服咋写的」→ 所以两处都算、不一致就报警）。
    """
    s = str(int(zone_id))
    if not s.startswith("690") or len(s) < 6:
        return ""
    kind = s[5]
    if kind == "1":
        return ZONE_KIND_TRIAL
    if kind == "2":
        return ZONE_KIND_ADVERSITY
    return ""


def adversity_options(remielle: Path | None = None) -> list[dict]:
    """**全部绝境候选**（15 个：42~56 期），**一律归到客户端唯一读的那一格**。

    ★ 为什么要合并成一行（2026-12-05 用户朋友原话）：「绝境就一个入口，就留一行，
      你弄三个绝境入口没啥用」。游戏里「绝境」就是一处。

    ★★★ 2026-12-06 **最终定论**（用户实测「只渲染 1 个啊」+ 资源表 + 服务端源码，别再推翻）：

      · 客户端危局入口清单是**它自己资源表写死的**（用户截图）：
        「危局强袭战·试炼·第1/2/3期」+「木桩本」+「危局强袭战·绝境·第1期」+「关闭」
        → **试炼 3 个位置、绝境 1 个位置**。用户实测确认：**绝境只渲染 1 个**。

      · 客户端那唯一一格读的是 **entrance_id = 16（boss_challenge_adversity_1）**。
        服务端 .zon 里配的另外 3 个绝境入口（ent17/18/19）**客户端压根不发请求**，
        配什么都看不见（上游默认配了 4 个绝境入口也只显示 1 个，就是这个原因）。

      · ★★ **那一格不校验 zone 自己的 entrance 归属** —— 决定性证据（用户实测）：
        给 7 个入口配**名字互不相同**的 zone 后，客户端绝境那格显示的是
        「异构·库萨里库」= 配给 **adversity_1（ent16）** 的 690512 ——
        **客户端只按「这一格的 entrance_id」取 zone_id，不看 zone 归属哪个入口。**

        ⇒ **54/55/56「困难」期（6905421/6905521/6905621，归属 ent17/18/19）
        直接配到 ent16 那一格就能显示** —— 这是本函数存在的全部意义。

      · ★ 撤回 2026-12-06 早先那条错结论：「客户端要求 zone 的 entrance 归属匹配，
        归属对不上就丢掉」。**那是错的** —— 客户端只有一格，ent17/18/19 那三项
        **根本没人去取**，「看不见」和「归属校验」在现象上完全一样，
        当时的探针区分不了。服务端侧也没有这个校验：
        `src/commands/quest.zig:127` 的 BeginHadalBattleCsReq 只用 zone_id 查表，
        `src/templates.zig:399` 的 isFreeTraining 只看 entrance_id==901。

    返回项：{id, short, index, layers, stages, style, names, indexes}
      · `index` 一律 = **客户端唯一读的那一格**（ent16 / adversity_1），
        `indexes` = **只有 [16]** —— 客户端只读这一格，ent17/18/19 没人去取。
        （旧的「返回全部绝境入口」语义来自「归属校验」那个错结论，已作废。）
    """
    zones = zones_by_entrance(remielle)
    adv_idx = sorted(adversity_indexes(remielle))
    if not adv_idx:
        return []
    # ★ 客户端只读这一格（ent16 / adversity_1）。取**最小下标**作为「那一格」——
    #   资源表里绝境入口是 16/17/18/19，客户端认的是 16。
    primary = adv_idx[0]
    out: list[dict] = []
    seen: set[int] = set()

    # 绝境候选 = **所有绝境入口下的 zone**（ent16 有 42~53，ent17/18/19 各 1 个困难期）。
    #   ★ 一律 `index = primary`（客户端唯一读的那格）——
    #     54/55/56 困难期就是靠这个才能生效。
    for idx in adv_idx:
        for z in zones.get(idx, []):
            if z["id"] in seen:
                continue
            seen.add(z["id"])
            kind = ZONE_KIND_ADVERSITY if zone_kind(z["id"]) == ZONE_KIND_ADVERSITY else ""
            out.append({**z, "index": primary, "indexes": [primary],
                        "short": zone_short(z["id"]), "kind": kind})

    # 按短号排（42,43,…,56）；没有短号的排最后
    out.sort(key=lambda x: (x["short"] or "99", x["id"]))
    return out

def suggest_adversity_for(zone_id: int, remielle: Path | None = None) -> dict | None:
    """输了一个**普通**的 zone_id 时，给出同短号的那个绝境。

    ★ 用户朋友原话：「690522 690521 只有 52 是有用的」。人很容易把普通那个
      （尾号 1）抄进来 —— 这时别只说「找不到」，直接告诉他尾号 2 的那个是哪个。
    """
    if zone_kind(zone_id) != ZONE_KIND_TRIAL:
        return None
    # ★ 用**按入口口径**的短号（和普通危局候选表一致）：
    #   绝境口径（zone_short）取第 4、5 位，对 5 位老格式的普通 id 不适用。
    short = zone_short_for_entry(zone_id)
    if not short:
        return None
    for o in adversity_options(remielle):
        if o["short"] == short:
            return o
    return None


def resolve_zone_short(short_or_id: str | int, remielle: Path | None = None) -> dict | None:
    """把「用户输的东西」解析成一条绝境候选。

    接受三种写法，省得人记 7 位数字：
      · 短号       "54"      → 6905421
      · 完整 id     "6905421" → 6905421
      · 带前缀      "6905 54" / "54 " 的空白由调用方 strip

    ★ 只认**绝境**候选（种类位 = 2）。输成普通那个（690521）会返回 None，
      调用方可以再用 `suggest_adversity_for()` 告诉用户正确的那个。

    找不到返回 None。
    """
    raw = str(short_or_id).strip()
    if not raw:
        return None
    opts = adversity_options(remielle)
    # 完整 id 优先（避免 "54" 和某个 6 位 id 撞）
    try:
        n = int(raw)
    except ValueError:
        return None
    for o in opts:
        if o["id"] == n:
            return o
    # 再按短号（允许 "054" 这种带前导零的写法）
    key = raw.lstrip("0") or "0"
    for o in opts:
        if o["short"] == key:
            return o
    return None


def entrance_ids(remielle: Path | None = None) -> dict[str, int]:
    """入口名 → entrance_id（ZoneInfoTemplateTb 里用的那个 id）。

    默认和枚举下标相同，只有 Calendar.zig 的 `toEntranceId()` 写了特例的才不同
    （当前只有 `free_training => 901`）。
    """
    remielle = remielle or _remielle_root()
    if not remielle:
        return {}
    if _is_kaysan_root(remielle):
        meta = _kaysan_calendar_meta(remielle)
        if meta is not None:
            return dict(meta[3])
    p = remielle / "gamesv" / "src" / "logic" / "Calendar.zig"
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    return _parse_to_entrance_id(text)


# ================================================================ 新端（cecilia）：改 .zon
#
# ★★ 2026-12-06：口径订正（实测确证，详见本文件顶部 docstring）
#   新端**能改危局，而且不用重编译** —— 运行时读的是**工作目录根下**的 cecilia.zon。
#   「defaults/cecilia.zon」才是编译期内嵌的那份（改了要重编译）。
#
# 下面这几个函数是**唯一**写新端配置的地方，调用点别自己再写一遍 .zon 的正则。

# 新端运行时配置的文件名（cwd 根下）。旧名 remielle.zon 是 3.4.x 时代的，也认。
_NEW_RUNTIME_ZON_NAMES = ("cecilia.zon", "remielle.zon")


# ★★★ 2026-12-08：根目录**没有** cecilia.zon 时，服务端**不报错**，而是静默用编译期内嵌的
#   defaults/cecilia.zon 那份（main.zig:188-190，exit_if_not_found = config_path_maybe != null，
#   没显式 --config-path 就是 false → FileNotFound 直接 return，conf 保持 .defaults）。
#   ⇒ 这时「改哪份都不生效」，而且服务端日志一个字都不说。朋友的机器就是这种（真实报告：
#     D:\zzz\zinni 根下没有 cecilia.zon，只有 defaults\cecilia.zon 和 zig-out\bin\cecilia.zon）。
#   ⇒ 现在的口径：**从 defaults 复制一份到根目录**再改（内容 = 服务端本来就在用的那套默认值，
#     多出来的只有我们改的那一行），这样「工坊重启服务端（cwd=根）」就真的读到它。
#   ⚠ 仍然**绝不写** defaults/cecilia.zon 本身 —— 那是编译期默认值，写了要重编译。
_NEW_RUN_DIR_HINTS = (("zig-out", "bin"), ("out", "bin"))
# 新端存档根目录名（cecilia 把 <storage>/players 建在**工作目录**下）
_NEW_STORAGE_DIR_NAMES = ("cecilia-storage", "remielle-storage")


def new_edition_run_dir(remielle: Path | None = None, save_dir=None) -> Path:
    """服务端**真实的工作目录**（cwd）—— cecilia 只读这个目录下的 cecilia.zon。

    ★★★ 2026-12-08（第二版，真 bug）：以前一律当成 `<remielle>`（服务端根），
      但服务端完全可能是**从 `zig-out\bin` 直接双击/启动**的 —— 那时 cwd=`zig-out\bin`，
      它读的是那里那份 cecilia.zon；我们改根目录那份**一点用都没有，而且不报错**。
      朋友的机器就是两个 zon（根目录一份、zig-out\bin 一份），改了根目录没生效。

    ★ 判据（唯一的硬证据）：**存档根 cecilia-storage 永远建在 cwd 下**
      （实测：cwd=某目录 → `<cwd>/cecilia-storage` 出现；exe 在 zig-out\bin 不影响）。
      所以 `save_dir = <cwd>/cecilia-storage/players` → `cwd = save_dir.parent.parent`。
      没有 save_dir 线索时，再去找哪一层下面真有 `cecilia-storage/players`（取最新的），
      实在没有才退回 `<remielle>`。
    """
    root = remielle or _remielle_root()
    root = Path(root) if root is not None else None

    sd = save_dir
    if sd is None and remielle is None:
        # ★★★ 只有「按全局配置解析」时才看 server.SAVE_DIR。
        #   **显式传了 remielle（尤其测试/沙箱）绝不能读全局** —— 2026-12-08 踩过：
        #   测试传沙箱根、这里却读到真机的 SAVE_DIR → 工作目录被判成真机 →
        #   测试真的改写了真机的 cecilia.zon（adversity_1 被写成别的期数）。
        try:
            import server as _srv  # noqa: PLC0415

            sd = str(getattr(_srv, "SAVE_DIR", "") or "")
        except Exception:  # noqa: BLE001
            sd = ""
    try:
        p = Path(str(sd)) if sd else None
    except (TypeError, ValueError):
        p = None
    if p is not None:
        # <cwd>/cecilia-storage/players
        if p.name.lower() == "players" and p.parent.name.lower() in _NEW_STORAGE_DIR_NAMES:
            cwd = p.parent.parent
            try:
                if cwd.is_dir():
                    return cwd
            except OSError:
                pass

    # 没有存档线索：看哪一层下面真的有 cecilia-storage/players（多个取最新）
    cands: list[Path] = []
    if root is not None:
        cands.append(root)
        for parts in _NEW_RUN_DIR_HINTS:
            cands.append(root.joinpath(*parts))
    best: tuple[float, Path] | None = None
    for c in cands:
        for name in _NEW_STORAGE_DIR_NAMES:
            players = c / name / "players"
            try:
                if players.is_dir():
                    mt = players.stat().st_mtime
                    if best is None or mt > best[0]:
                        best = (mt, c)
            except OSError:
                continue
    if best is not None:
        return best[1]
    return root if root is not None else Path()


def new_edition_config_info(remielle: Path | None = None, save_dir=None) -> dict:
    """新端运行时配置的**真相**：要写哪份、在哪、需不需要补一份。

    返回 {root, runDir, path, source, exists, needsCreate, seed, candidates, note}
      runDir   = 服务端真实工作目录（cwd）—— 它只读这里的 cecilia.zon
      source   = "rundir"     那个目录本来就有（正常）
               = "created"    根目录没有、但能从 defaults 补（写盘时补）
               = ""           连 defaults 都没有（安装不完整）
      candidates = [{path, exists, mtime}] —— 所有候选位置（含不生效的那些），界面/排障要用
    """
    out = {
        "root": "", "runDir": "", "path": "", "source": "", "exists": False,
        "needsCreate": False, "seed": "", "candidates": [], "note": "",
    }
    root = remielle or _remielle_root()
    if root is None:
        out["note"] = "没找到服务端目录（先用「路径」按钮指定）"
        return out
    root = Path(root)
    out["root"] = str(root)

    run_dir = new_edition_run_dir(root, save_dir)
    out["runDir"] = str(run_dir)

    # 所有候选位置都列出来（排障时一眼看清「两个 zon」分别是啥）
    seen: set[str] = set()
    for d in (run_dir, root, *(root.joinpath(*p) for p in _NEW_RUN_DIR_HINTS)):
        try:
            key = str(d.resolve()).lower()
        except OSError:
            key = str(d).lower()
        if key in seen:
            continue
        seen.add(key)
        for name in _NEW_RUNTIME_ZON_NAMES:
            fp = d / name
            try:
                if fp.is_file():
                    out["candidates"].append({
                        "path": str(fp), "exists": True,
                        "mtime": int(fp.stat().st_mtime),
                        "effective": str(fp.parent) == str(run_dir),
                    })
            except OSError:
                continue

    for name in _NEW_RUNTIME_ZON_NAMES:
        fp = run_dir / name
        if fp.is_file():
            out.update(path=str(fp), source="rundir", exists=True)
            return out

    # 目标目录没有 → 找种子（编译期内嵌那份），没有就退而用别的候选（内容通常等价）
    seed = None
    for name in _NEW_RUNTIME_ZON_NAMES:
        cand = root / "defaults" / name
        if cand.is_file():
            seed = cand
            break
    if seed is None and out["candidates"]:
        seed = Path(out["candidates"][0]["path"])

    target = run_dir / "cecilia.zon"
    out.update(path=str(target), exists=False)
    if seed is not None:
        out.update(source="created", needsCreate=True, seed=str(seed),
                   note=("服务端的工作目录（" + str(run_dir) + "）下没有 cecilia.zon。"
                         "服务端这时**不会报错**，而是静默使用编译期内嵌的 defaults 值，"
                         "所以改别处的 .zon 都不生效。写盘前会先把 defaults 那份复制到这里，"
                         "再改目标入口那一行。"))
    else:
        out["note"] = "工作目录和 defaults/ 里都没有 cecilia.zon —— 这份安装不完整。"
    return out


def new_edition_config_path(remielle: Path | None = None) -> Path | None:
    """新端**运行时**配置（cwd 根下的 cecilia.zon）的路径 —— **只返回已存在的**。

    ★ 找**第一个存在的**：
      ① <remielle>/cecilia.zon            —— 源码树 / standalone 整合包都长这样
      ② <remielle>/remielle.zon          —— 3.4.x 时代的老名字
      ③ <remielle>/defaults/cecilia.zon   —— **兜底**：编译期内嵌那份
         ⚠ 写到这一份等于改了**编译期默认值**，要重编译才生效 —— 所以只读不写，
           写入时直接报错（别让用户以为改了就生效）。

    ★ 根目录一份都没有时返回 None；**能不能补一份**看 new_edition_config_info() 的 needsCreate。

    ★★ 为什么要「就地在原文件上改」而不是「重新生成一份」：
      cecilia 的 .zon 里除了 .hadal 还有 .version.hotfix（base_url / md5_files 等，
      客户端热更靠它），**重新生成会把这些冲掉**（客户端会开始重复下载几个 GB）。
      所以只做**定点替换**：把目标入口那一行的 .id 换掉，其余字节一个不动。
    """
    info = new_edition_config_info(remielle)
    return Path(info["path"]) if info.get("exists") and info.get("path") else None


def new_edition_zones(remielle: Path | None = None) -> dict[int, int]:
    """新端**运行时**配置里 .hadal.zones 的当前值：{入口下标: zone_id}。

    ★ 读的是 cwd 根下那份（= 实际生效的那份），不是 defaults/ 里的编译期默认值。
    """
    root = remielle or _remielle_root()
    # ★ 读的必须是**服务端实际会读**的那份（runDir 里的），不是随便哪个候选
    path = new_edition_config_path(root)
    if path is None:
        return {}
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    _ver, names, _defaults = _new_edition_entrances(root or Path())
    name_to_idx = {nm: i for i, nm in names.items()}
    out: dict[int, int] = {}
    _seen: set[int] = set()
    for dm in re.finditer(
        r"\{\s*\.entrance\s*=\s*\.([a-z_][a-z0-9_]*)\s*,\s*\.id\s*=\s*(\d+)\s*\}",
        text,
    ):
        idx = name_to_idx.get(dm.group(1))
        if idx is None:
            continue
        # ★★ 2026-12-06 **first-wins**：同一入口出现多行时，读**第一行**。
        #   以前是 out[idx] = ...（last-wins）→ 和写入口（pat.search 改第一行）**口径相反**：
        #   写的是第一行，读回来却是最后一行 → 界面显示「没变」→ 用户报「改了没用」。
        #   写侧本来就改第一行，所以读侧必须同口径。
        if idx in _seen:
            continue
        _seen.add(idx)
        out[idx] = int(dm.group(2))
    return out



def _dedupe_zone_lines(text: str) -> tuple[str, dict[str, int]]:
    """把 .hadal.zones 里**重复的 entrance** 收敛成一行（保留第一行）。

    ★★ 2026-12-06：为什么必须去重 ——
      ① 客户端每个 entrance 只渲染**一格**，重复行的第 2、3 行**永远不会显示**，
         留着只会让人以为「改了这条应该生效」；实测用户就因此报「改了没用」。
      ② `HadalEntranceList` 是**定长** `count=14` 的 Bounded 数组（pack.zig:264），
         `hadal_zone.zig:13` 用 `addOneAssumeCapacity()` 逐条塞 —— **超过 14 条 = 越界**，
         直接内存损坏、服务端一开危局就炸。
      ③ 那个 count 来自 `Configuration.Hadal.EntranceId.count`，是**枚举数量**（14 个入口），
         不是「能配几条」——所以重复写同一入口纯属白占额度。

    返回 (新文本, {入口名: 删掉的行数})。没重复就原样返回、零字节改动。
    """
    names_hit: dict[str, int] = {}
    kept: set[str] = set()
    dropped = 0
    # 只处理 `.hadal.zones` 里的 `.{ .entrance = .x, .id = N },` 行；
    # 单行正则、逐行判定 —— 避免跨行匹配把别的表也卷进来。
    line_pat = re.compile(
        r"^(\s*)\.\{\s*\.entrance\s*=\s*\.([a-z_][a-z0-9_]*)\s*,\s*\.id\s*=\s*\d+\s*\},?\s*$"
    )
    out_lines: list[str] = []
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        m = line_pat.match(body)
        if not m:
            out_lines.append(line)
            continue
        name = m.group(2)
        if name in kept:
            names_hit[name] = names_hit.get(name, 0) + 1
            dropped += 1
            continue
        kept.add(name)
        out_lines.append(line)
    if not dropped:
        return text, {}
    return "".join(out_lines), names_hit

def save_new_edition_zones(updates: dict[int, int], remielle: Path | None = None,
                           save_dir=None) -> dict:
    """把若干「入口下标 → zone_id」写进新端的**运行时** cecilia.zon（先备份）。

    ★ save_dir：服务端实际用的存档目录（`<cwd>/cecilia-storage/players`）。给了就能
      精确反推出服务端的**工作目录** —— 那才是它读 .zon 的地方（见 new_edition_run_dir）。

    ★★★ 2026-12-06 新增（这是新端唯一能改危局的路径）：
      新端没有 rmctl / CALENDAR.bin，入口 → 期数只存在于 cecilia.zon 的
      .hadal.zones 里，而**运行时读的是工作目录根下那份**（见本文件顶部 docstring
      的实测记录）。所以：改文件 → 重启服务端 → 生效。

    ★ 为什么**就地定点替换**、不重新生成整个文件：
      .zon 里还有 .version.hotfix（base_url / md5_files / revisions）——客户端热更全靠它，
      重新生成会把这些冲掉，客户端就会开始重复下载几个 GB。
      所以只把目标那一行的 .id 换掉，**其余字节一个不动**。

    ★ 写完必须重启服务端才生效（配置是启动时读的，进程里没有热重载）。
      调用方负责重启 —— 见 server.py 的 /api/hadal/set。

    返回 {ok, path, backup, changes: {入口名: {from, to}}, bytes}
    """
    if not updates:
        raise RuntimeError("没有要改的入口")

    root = Path(remielle) if remielle else _remielle_root()
    # ★★★ 2026-12-06 **保险丝**：测试模式下一律**拒绝写真机配置**。
    #   起因：探针/脚本调 save_new_edition_zones() 时忘了传 remielle=沙箱根 →
    #   直接改掉了**真机**的 cecilia.zon（把 trial_1 改成 690421、
    #   adversity_1 写成三行重复 —— 服务端会收到两条同 entrance_id 的记录）。
    #   → 设了 DISC_TOOL_SANDBOX=1 就只认沙箱目录，不碰真机。
    #   （测试文件自己会建沙箱并传 remielle=root，不受影响。）
    import os as _os
    if _os.environ.get("DISC_TOOL_SANDBOX") == "1":
        try:
            _rp = str(Path(root).resolve())
        except Exception:  # noqa: BLE001
            _rp = str(root)
        if "temp" not in _rp.lower() and "tmp" not in _rp.lower() and "test" not in _rp.lower():
            raise RuntimeError(
                f"拒绝写真机配置（DISC_TOOL_SANDBOX=1）：{_rp}\n"
                "测试请显式传 remielle=<沙箱根>。"
            )

    info = new_edition_config_info(root, save_dir=save_dir)
    created = False
    if info.get("needsCreate"):
        # ★★★ 2026-12-08：根目录没有运行时配置 → **自动补一份**（从 defaults 复制）。
        #   以前这里直接报错，把用户的活堵死；而真实成因是「服务端没报错、静默用了
        #   编译期内嵌默认值」，用户看到的现象是「改了没反应」，不是「配置缺失」。
        #   复制出来的这份内容 = 服务端本来就在用的那套默认值，只多我们改的那一行。
        seed = Path(str(info["seed"]))
        target = Path(str(info["path"]))
        try:
            raw = seed.read_bytes()
        except OSError as e:
            raise RuntimeError(f"读到编译期默认配置 {seed} 失败：{e}") from e
        try:
            target.write_bytes(raw)
        except OSError as e:
            raise RuntimeError(f"在服务端工作目录创建运行时 cecilia.zon 失败：{e}") from e
        created = True
        info["exists"] = True
        info["source"] = "created"
    path = Path(str(info["path"])) if info.get("path") else None
    if path is None or not path.is_file():
        raise RuntimeError(
            "新端（cecilia）没找到运行时的 cecilia.zon。\n"
            f"服务端根目录（它的**工作目录**）：{info.get('root') or root}\n"
            "把 cecilia.zon 放到这个工作目录下（服务端从哪个目录启动就读那里的，"
            "不一定是 exe 所在目录）；defaults/ 里那份是编译期默认值，不能直接写。\n"
            f"{info.get('note') or ''}"
        )

    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise RuntimeError(f"读不到 {path}：{e}") from e

    _ver, names, _defaults = _new_edition_entrances(root or Path())
    idx_to_name = {i: nm for i, nm in names.items()}

    def _apply(text_in: str, fname: str, strict: bool = True):
        """把 updates 里的入口改到 text_in 上，返回 (新文本, 改动字典)。

        ★ 只换 .id，别的字段（.entrance）和其余字节一个都不动。
        strict=False 时「找不到某入口那一行」跳过而不是抛错（用于顺带同步的其它副本：
        有的副本可能是简版配置，缺某个入口不算错误）。
        """
        _ch: dict[str, dict] = {}
        out_s = text_in
        for idx, zone_id in updates.items():
            idx = int(idx)
            zone_id = int(zone_id)
            name = idx_to_name.get(idx)
            if not name:
                raise RuntimeError(f"没有下标 {idx} 这个入口（不认识它是哪个入口）")
            pat = re.compile(
                r"(\.\{\s*\.entrance\s*=\s*\." + re.escape(name) +
                r"\s*,\s*\.id\s*=\s*)(\d+)(\s*\})"
            )
            m = pat.search(out_s)
            if not m:
                if not strict:
                    continue
                raise RuntimeError(
                    f"{fname} 里找不到入口 {name} 那一行 —— "
                    f"这份配置可能不是新端格式（缺 .hadal.zones？），别乱改。"
                )
            old_v = int(m.group(2))
            if old_v == zone_id:
                continue
            out_s = pat.sub(
                lambda mm: mm.group(1) + str(zone_id) + mm.group(3), out_s, count=1
            )
            _ch[name] = {"from": old_v, "to": zone_id, "index": idx}
        return out_s, _ch

    changes: dict[str, dict] = {}
    out_text, changes = _apply(text, path.name)

    # ★★ 2026-12-06 **去重**（真 bug，用户报「改了没用」的第三种成因）：
    #   同一个 entrance 出现多行时（比如配置里塞了 4 条 adversity_1 做实验），
    #   客户端只渲染**其中一格**，到底是第几行从协议层无法观测。
    #   留着多行 = 我们改的那一行可能根本不是客户端显示的那条 → 用户看到「改了没用」。
    #   而且 HadalEntranceList 是**定长 count=14** 的 Bounded 数组（pack.zig:264），
    #   hadal_zone.zig:13 的 addOneAssumeCapacity 越界 = **内存损坏**
    #   （同事第一版写了 16 行 → 服务端一开危局就炸）。
    #   ⇒ 写入时把重复行收敛成一行：保留**第一行**（就是我们刚改过那行）。
    out_text, deduped = _dedupe_zone_lines(out_text)

    # 值没变、也没有重复行要清 → 真的什么都不用写
    if not changes and not deduped:
        return {
            "ok": True, "path": str(path), "backup": None, "changes": {},
            "bytes": len(text.encode("utf-8")), "noop": True,
            "created": created, "configInfo": info,
            "detail": ("根目录原本没有 cecilia.zon，已从 defaults 复制一份（值没变，没写盘）"
                       if created else "值没变，没写盘"),
        }

    backup = None
    try:
        # 刚补出来的那份没有「上一版」可回滚 —— 不写 .bak（否则用户以为原来就有）
        if created:
            raise OSError("created")
        bak = path.with_suffix(path.suffix + ".bak")
        bak.write_bytes(path.read_bytes())
        backup = str(bak)
    except OSError:
        backup = None

    # ★ 原子写：先写临时文件再替换，避免写到一半掉电/被杀留下半截配置
    #   （半截配置会让服务端启动直接 fatal —— 实测过：语法错 = 立刻退出）。
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        tmp.write_text(out_text, encoding="utf-8")
        tmp.replace(path)
    except OSError as e:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise RuntimeError(f"写 {path} 失败：{e}") from e

    # ★★★ 2026-12-09（用户朋友要求）：**别让人猜哪份生效 —— 其它副本一起改**。
    #   机器上常有 2 份 cecilia.zon（服务端根 / zig-out\bin / 别的候选）。以前只改
    #   「判定生效」那一份，用户看到两份内容不一样就以为「错位了」。
    #   现在：剩下的候选副本也同步成同样的值（各自先备份 .bak），并在结果里如实列出。
    synced: list[dict] = []
    for cand in (info.get("candidates") or []):
        try:
            cp = Path(str(cand.get("path") or ""))
        except (TypeError, ValueError):
            continue
        if not cp.is_file():
            continue
        try:
            if cp.resolve() == path.resolve():
                continue
        except OSError:
            if str(cp) == str(path):
                continue
        try:
            _c_text = cp.read_text(encoding="utf-8")
        except OSError as e:
            synced.append({"path": str(cp), "ok": False, "error": str(e)})
            continue
        _c_out, _c_ch = _apply(_c_text, cp.name, strict=False)
        if not _c_ch:
            synced.append({"path": str(cp), "ok": True, "changes": {}})
            continue
        _c_out, _c_dedup = _dedupe_zone_lines(_c_out)
        try:
            _c_bak = cp.with_suffix(cp.suffix + ".bak")
            _c_bak.write_bytes(cp.read_bytes())
        except OSError:
            pass
        _c_tmp = cp.with_suffix(cp.suffix + ".tmp")
        try:
            _c_tmp.write_text(_c_out, encoding="utf-8")
            _c_tmp.replace(cp)
            synced.append({"path": str(cp), "ok": True, "changes": _c_ch, "deduped": _c_dedup})
        except OSError as e:
            try:
                _c_tmp.unlink()
            except OSError:
                pass
            synced.append({"path": str(cp), "ok": False, "error": str(e)})

    _det = ""
    if changes:
        _det = "已写入 " + "、".join(
            f"{k} {v['from']}→{v['to']}" for k, v in changes.items()
        )
    if deduped:
        _d = "；去掉重复行 " + "、".join(f"{k}×{n}" for k, n in sorted(deduped.items()))
        _det = (_det + "（重启服务端后生效）" + _d) if _det else ("已清掉重复行" + _d + "（重启服务端后生效）")
    elif _det:
        _det += "（重启服务端后生效）"
    return {
        "ok": True,
        "path": str(path),
        "backup": backup,
        "changes": changes,
        "deduped": deduped,
        "created": created,
        "configInfo": info,
        "synced": synced,
        "bytes": len(out_text.encode("utf-8")),
        "detail": _det,
    }

def save_calendar(updates: dict[int, int], remielle: Path | None = None) -> dict:
    """把若干「入口下标 → zone_id」写进 CALENDAR.bin（先备份）。

    ★ 只覆盖 updates 里点名的槽位；其余槽位保持**磁盘原值**（没有才用 Calendar.zig 默认值）。
      **不要**用「当前内存值」来拼整张表 —— ctl 协议没有读命令，拿不到内存值，
      拿默认值拼会把用户在别处用 rmctl 改过的入口全部冲掉。
    ★ 服务端在跑时磁盘文件不代表内存现状，所以这次写盘的意义是「为重启后保留」，
      不能当成「告诉用户现在生效的是什么」。

    ★★★ 2026-12-06：**新端（cecilia）根本没有 CALENDAR.bin 这套**（源码里 0 处引用），
      入口表是编译期常量（`src/Configuration.zig`）+ `defaults/cecilia.zon`。
      所以这里直接**拒绝写盘并说清怎么做**，别默默写一个新端不认的 84 字节文件 ——
      那会让用户以为「已经改好、重启就生效」，实际新端重启后读的是它自己的 .zon，白改。
      （旧端仍然照原样写 CALENDAR.bin。）

    ★★★ kaysanrooms 3.5.2（旧端，第三方分支）：
      · 文件在 `<pkg>/runtime/Persistent/LocalStorage/CALENDAR.bin`（显式根优先，绝不读全局）；
      · 格式 = u32 save_version(0) + 20 × u32（Entrance 下标 0..19）= 84 字节；
      · `defaults` 用 JSON 里「上游首次 reconcileWithTemplates() 后」的真实值；
      · 磁盘值原样保留、跨入口值照写（重启后的重放由 server.py 负责，工具不在这里重算/拒绝）。
    """
    if is_new_edition_root(remielle or _remielle_root()):
        raise RuntimeError(
            "新端（cecilia）没有 CALENDAR.bin 这套机制：入口 → 期数是编译期常量"
            "（src/Configuration.zig 的 EntranceId + defaults/cecilia.zon 的 .hadal.zones），"
            "服务端不会读这个文件。要改期数请改工作目录的 cecilia.zon 再重启服务端。"
        )
    # 显式传入的端根优先；未指定时才从配置中发现旧端源码。
    base = remielle or _remielle_root() or _legacy_root()
    parsed = _parse_calendar_zig(base) if base else None
    if not parsed:
        raise RuntimeError("读不到 remielle 的 Calendar.zig（找不到 save_version 和默认值）")
    version, defaults = parsed

    # ★ 显式根优先：kaysan 的 CALENDAR.bin 固定在 <pkg>/runtime/Persistent/LocalStorage，
    # 不受全局配置影响。
    path = calendar_path(base)
    if not path:
        raise RuntimeError("找不到存档目录（config.json 的 save_dir / locate 都没给出）")

    # 当前值 = 磁盘（若可读）→ 默认值
    state = load_current(base)
    zones = dict(state["defaults"])
    zones.update(state["disk"])
    zones.update({int(k): int(v) for k, v in updates.items()})

    # Entrance.count = 最大下标 + 1；从枚举和默认值里取最大，兜底 20
    max_idx = max(list(zones.keys()) + list(defaults.keys()) + [19])
    count = max_idx + 1

    buf = bytearray(struct.pack("<I", version))
    for i in range(count):
        buf += struct.pack("<I", int(zones.get(i, 0)))
    data = bytes(buf)

    # ★ 不 mkdir 出一棵空树：save_dir 是错的时候，静默创建目录会让人以为"写成功了"，
    #   其实写到了别的地方。父目录不存在 = 路径不对，直接报错让人看清楚。
    if not path.parent.is_dir():
        raise RuntimeError(
            f"存档目录不存在：{path.parent}\n"
            "（CALENDAR.bin 必须和 USD_*.bin 在同一个 Persistent\\LocalStorage 下；"
            "先启动一次服务端让它建出来，或用 SAVE_DIR 指定正确目录）"
        )
    backup = None
    if path.exists():
        try:
            bak = path.with_suffix(path.suffix + ".bak")
            bak.write_bytes(path.read_bytes())
            backup = str(bak)
        except OSError:
            backup = None
    path.write_bytes(data)

    return {
        "path": str(path),
        "bytes": len(data),
        "count": count,
        "version": version,
        "backup": backup,
        "zones": {str(i): zones[i] for i in sorted(zones) if zones.get(i)},
    }
