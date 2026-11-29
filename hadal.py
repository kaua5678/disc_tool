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
    remielle = remielle or _remielle_root()
    parsed = _parse_calendar_zig(remielle) if remielle else None
    if not parsed:
        return {}
    # 重新解析一次名字（_parse_calendar_zig 只回传 defaults，名字再抽一遍）
    p = remielle / "gamesv" / "src" / "logic" / "Calendar.zig"
    text = p.read_text(encoding="utf-8", errors="replace")
    body = re.search(r"pub const Entrance = enum\(u32\) \{(.*?)\n    \};", text, re.S)
    out: dict[int, str] = {}
    if body:
        for em in re.finditer(r"^\s*([a-z_][a-z0-9_]*)\s*=\s*(\d+),", body.group(1), re.M):
            out[int(em.group(2))] = em.group(1)
    return out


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
      工具的下拉只列「本入口下的 zone」，而服务端 `modHadalZoneSchedule` 只校验
      `zone 在 ZoneInfoTemplateTb 里有层`，**根本不校验它属于哪个 entrance**
      （gamesv/src/control/calendar.zig 里那两个条件：entrance 合法 + layer_count > 0）。
      所以官服新一期出来、而 CNBeta 资源表还没跟上的时候，
      用户只能眼看着「表里其实有这个 zone（挂在别的入口下）」却选不到。
      这个函数给前端做「手填 zone_id」的合法性参考：能查到就是服务端会接受的。
    """
    remielle = remielle or _remielle_root()
    if not remielle:
        return {}
    zon = remielle / "assets" / "filecfg" / "ZoneInfoTemplateTb.zon"
    try:
        text = zon.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}

    out: dict[int, dict] = {}
    for chunk in re.split(r"\n\s*\.\{", text)[1:]:
        z = re.search(r"\.zone_id\s*=\s*(\d+)", chunk)
        if not z:
            continue
        zone_id = int(z.group(1))
        e = re.search(r"\.entrance_id\s*=\s*(\d+)", chunk)
        n = re.search(r'\.name\s*=\s*"([^"]+)"', chunk)
        li = re.search(r"\.layer_index\s*=\s*(\d+)", chunk)
        slot = out.setdefault(zone_id, {"id": zone_id, "layers": 0,
                                        "entrances": set(), "names": [], "indexes": set()})
        slot["layers"] += 1
        if e:
            slot["entrances"].add(int(e.group(1)))
        if li:
            slot["indexes"].add(int(li.group(1)))
        name = n.group(1) if n else ""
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
    """从 ZoneInfoTemplateTb.zon 按入口列出所有可选 zone。

    ★ 返回的 key 是 **Entrance 枚举下标**（= /api/hadal/* 里用的 index），
      不是 `entrance_id`。两者对 `free_training` 不同（下标 0 / entrance_id 901），
      以前直接拿 entrance_id 当 key，导致木桩那一项 options 为空、改不了。

    remielle 的 mod-hadal-entrance 只校验「这个 zone 在 ZoneInfoTemplateTb 里有层」，
    所以这里就是它的全部合法取值范围。
    """
    remielle = remielle or _remielle_root()
    if not remielle:
        return {}
    zon = remielle / "assets" / "filecfg" / "ZoneInfoTemplateTb.zon"
    try:
        text = zon.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}

    grouped: dict[int, dict[int, dict]] = {}
    for chunk in re.split(r"\n\s*\.\{", text)[1:]:
        z = re.search(r"\.zone_id\s*=\s*(\d+)", chunk)
        if not z:
            continue
        zone_id = int(z.group(1))
        e = re.search(r"\.entrance_id\s*=\s*(\d+)", chunk)
        n = re.search(r'\.name\s*=\s*"([^"]+)"', chunk)
        li = re.search(r"\.layer_index\s*=\s*(\d+)", chunk)
        if not e:
            continue
        ent = int(e.group(1))
        slot = grouped.setdefault(
            ent, {}
        ).setdefault(zone_id, {"id": zone_id, "layers": 0, "names": [], "indexes": set()})
        slot["layers"] += 1
        if li:
            slot["indexes"].add(int(li.group(1)))
        name = n.group(1) if n else ""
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
    """
    remielle = remielle or _remielle_root()
    parsed = _parse_calendar_zig(remielle) if remielle else None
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
