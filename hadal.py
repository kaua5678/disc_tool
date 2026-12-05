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

## CALENDAR.bin 格式（对齐 gamesv/src/logic/Calendar.zig）

    u32  save_version           // 必须等于源码里的 save_version，否则服务端 reset 成默认值
    u32  entrance_zones[20]     // Entrance 枚举下标 → zone_id（0 表示 none）

Entrance 枚举最大值为 19，所以是 20 个槽位；`OptionalZone` 是 `enum(u32)`，
`HadalZone` 是 `extern struct`，无 padding。文件总长 = 4 + 20*4 = **84 字节**。
"""
from __future__ import annotations

import re
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CALENDAR_NAME = "CALENDAR.bin"

# Entrance 枚举里「不对应真实入口」的空位（源码注释写了 12/15 是 spacer）
SPACER_INDEXES = {12, 15}


def _legacy_root() -> Path | None:
    """旧端（remielle-legacy）源码根：**只有它**才有 gamesv / Calendar.zig。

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
    try:
        return not (remielle / "gamesv" / "src" / "logic" / "Calendar.zig").is_file()
    except OSError:
        return False


def _zone_source(remielle: Path) -> tuple[str, Path]:
    """这个 remielle 目录的 zone 表在哪一代、在哪个文件。

    legacy : assets/filecfg/ZoneInfoTemplateTb.zon（文本 zon）
    remielle2（现名 cecilia）: assets/TemplateTb/ZoneInfoTemplateTb.bin（FlatBuffers）
    """
    zon = remielle / "assets" / "filecfg" / "ZoneInfoTemplateTb.zon"
    if zon.is_file():
        return "legacy", zon
    tbin = remielle / "assets" / "TemplateTb" / "ZoneInfoTemplateTb.bin"
    if tbin.is_file():
        return "remielle2", tbin
    return "", zon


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
    if kind == "remielle2":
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
    """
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
    """gamesv 的 ctl 端口（15810/udp）有没有 bind —— 有就是服务端在跑。"""
    import subprocess

    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "if (Get-NetUDPEndpoint -LocalPort 15810 -ErrorAction SilentlyContinue) { 'yes' } else { 'no' }"],
            capture_output=True, text=True, timeout=10,
        ).stdout.strip().lower()
        return "yes" in out
    except Exception:  # noqa: BLE001
        return False


def calendar_path() -> Path | None:
    """CALENDAR.bin 的路径。

    ★ 不要直接拿 config.json 的 save_dir 拼路径：那是「在作者机器上」的绝对路径，
      copy 到别人机器上很可能指向不存在的目录，然后 save_calendar 会在那里
      mkdir 出一棵空树（甚至撞权限 → 拒绝访问）。这里一律走 locate.resolve_paths，
      它对「配的路径是否真实存在」做过校验，不存在就自动扫盘。
    """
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
    path = calendar_path()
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

    ★★★ 2026-12-06：新端（cecilia）没有 gamesv/Calendar.zig，以前这里直接返回 {}，
      于是 `/api/hadal/info` 的 entries 为空、危局面板整块点不了。
      现在：① 先进口**有 gamesv 的那份源码**（两代同装时就是旧端；两端入口下标是同一套）
            ② 没有才用新端自己的 `src/Configuration.zig`
            ③ 都没有才回落到传入的 remielle（老行为，兼容只放了一份源码的机器）。
    """
    base = _legacy_root() or remielle or _remielle_root()
    if base is not None:
        parsed = _parse_calendar_zig(base)
        if parsed:
            # 重新解析一次名字（_parse_calendar_zig 只回传 defaults，名字再抽一遍）
            p = base / "gamesv" / "src" / "logic" / "Calendar.zig"
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            body = re.search(r"pub const Entrance = enum\(u32\) \{(.*?)\n    \};", text, re.S)
            out: dict[int, str] = {}
            if body:
                for em in re.finditer(r"^\s*([a-z_][a-z0-9_]*)\s*=\s*(\d+),", body.group(1), re.M):
                    out[int(em.group(2))] = em.group(1)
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
                    names.append(nm2)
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
    """
    s = str(int(zone_id))
    return s[3:5] if len(s) >= 5 and s.startswith("690") else ""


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
    """**全部绝境候选**，把 4 个 adversity 入口合并成一串（前端只显示一行）。

    ★ 为什么要合并（2026-12-05 用户朋友原话）：「绝境就一个入口，就留一行，
      你弄三个绝境入口没啥用」。游戏里「绝境」就是一处，底下 4 个入口是服务端
      的历史槽位；分开列只会让人对不上。

    ★ 但**提交时仍然写到它自己那个入口**（每项带 `index`）—— 服务端虽然不校验
      「zone 属于哪个 entrance」，客户端渲染是按入口取的，乱写会让副本显示空白。

    返回项：{id, short, index, layers, stages, style, names}
    """
    zones = zones_by_entrance(remielle)
    adv_idx = set(adversity_indexes(remielle))
    out: list[dict] = []
    seen: set[int] = set()

    # ① 主判据：编号种类位 == 2（见 zone_kind 的 docstring，15/15 实测）
    for idx, rows in zones.items():
        for z in rows:
            if z["id"] in seen:
                continue
            if zone_kind(z["id"]) != ZONE_KIND_ADVERSITY:
                continue
            seen.add(z["id"])
            # 写回哪个槽：优先它自己挂的入口；万一它挂在别的 entrance 下（资源表串了），
            # 退回第一个绝境槽（服务端只校验「有层」，不校验属于哪个入口）。
            home = idx if idx in adv_idx else (min(adv_idx) if adv_idx else idx)
            out.append({**z, "index": home, "short": zone_short(z["id"]),
                        "kind": ZONE_KIND_ADVERSITY})

    # ② 兜底：万一哪天编号规则变了，把「挂在绝境入口下、但种类位不是 2」的也收进来，
    #    免得悄悄消失。这类项 `kind` 标成空串，前端会显示出来供核对。
    for idx in sorted(adv_idx):
        for z in zones.get(idx, []):
            if z["id"] in seen:
                continue
            seen.add(z["id"])
            out.append({**z, "index": idx, "short": zone_short(z["id"]), "kind": ""})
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
    short = zone_short(zone_id)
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
    p = remielle / "gamesv" / "src" / "logic" / "Calendar.zig"
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    return _parse_to_entrance_id(text)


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
    """
    if is_new_edition_root(remielle or _remielle_root()):
        raise RuntimeError(
            "新端（cecilia）没有 CALENDAR.bin 这套机制：入口 → 期数是编译期常量"
            "（src/Configuration.zig 的 EntranceId + defaults/cecilia.zon 的 .hadal.zones），"
            "服务端不会读这个文件。要改期数请直接改 defaults/cecilia.zon 再重启服务端。"
        )
    # 入口/默认值优先取**有 gamesv 的那份源码**（新端没有 Calendar.zig，见 _legacy_root）
    base = _legacy_root() or remielle or _remielle_root()
    parsed = _parse_calendar_zig(base) if base else None
    if not parsed:
        raise RuntimeError("读不到 remielle 的 Calendar.zig（找不到 save_version 和默认值）")
    version, defaults = parsed

    path = calendar_path()
    if not path:
        raise RuntimeError("找不到存档目录（config.json 的 save_dir / locate 都没给出）")

    # 当前值 = 磁盘（若可读）→ 默认值
    state = load_current(remielle)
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
