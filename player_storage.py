# -*- coding: utf-8 -*-
"""新端（xeon 重写版 remielle）存档读写：`remielle-storage/players/<uid>.bin`。

★ 为什么单独一个模块：新端存档是**自定义小端二进制、列存（SoA）**，和旧端的
  `USD_<uid>.bin`（protobuf）毫无关系。两者只能各写一套读写，再做一层门面
  （`gear_io` 按 `SAVE_FORMAT` 分发）。

格式（唯一事实来源：`src/Player/Storage.zig`，`Header.current_version = 10`）：

    u32 file_version = 10
    u32 avatar_count
    u32 weapon_count
    u32 weapon_uid_counter
    u32 equipment_count
    u32 equipment_uid_counter
    u32 avatars.bits[]            × avatar_count
    u32 avatars.id[]              × avatar_count
    u32 avatars.weapon_uid[]      × avatar_count      (0 = 没戴)
    u32 avatars.dressed[6]        × avatar_count      (0 = 空位；顺序固定 1..6 号)
    u64 weapons.weapon[]          × weapon_count      (id:u32 | refine:u8 | pad:u24)
    u32 weapons.uid[]             × weapon_count
    Equipment equipment[]         × equipment_count   (36 字节，见下)
    u32 equipment.uid[]           × equipment_count
    u32 main_city.section
    u32 role.avatar / role.control_avatar / role.control_guise
    u8  time                      (day:u3 | period:u2 | pad:u3)

    Equipment(36B) = id:u32 | main{key:u16, base:u16, add:u16}
                     | subs[4]{key:u16, base:u16, add:u16} | pad:u16
    key == 0 表示该副词条为空（Property.Optional.none）

★ 几条硬规矩（都是实测/源码核对过的，别改）：
- **uid 从 1 开始，0 非法**（`Uid.fromInt` 里 `assert(uid_int != 0)`）。
- 词条显示值 = `base × add`（`battle.zig` `EquipmentConfig.applyProperties`），
  `add = 1 + 强化次数`，和旧端 `add_value` 同口径。
- **没有 level/star**：`Storage.Equipment` 里不存在这两个字段，`pack.zig` 打给客户端时
  写死 15 / 5；音擎同理写死 60 / 5，只有 `refine` 是真的。
- `avatars.bits` 位域见 `AVATAR_BITS` / `pack_bits()`。
- 上限：avatars = 模板条数、weapons = 2000、equipment = 3000；
  文件尾多一个字节都算损坏（`file_has_trailing_garbage`）。
"""
from __future__ import annotations

import struct
from pathlib import Path

FILE_VERSION = 10
MAX_WEAPONS = 2000
MAX_EQUIPMENTS = 3000
EQUIP_SIZE = 36

# ---- SectionConfig / Role 默认值（和 Storage.initDefaults 对齐）----
DEFAULT_SECTION = 2          # Video Store
DEFAULT_ROLE_AVATAR = 2011   # Wise
DEFAULT_ROLE_GUISE = 1581
DEFAULT_DAY = 5              # friday
DEFAULT_PERIOD = 0           # morning

# ShowWeapon.Status
SHOW_LOCKED = 0
SHOW_UNLOCKED_DISABLED = 1
SHOW_UNLOCKED_ENABLED = 2


# ---------------------------------------------------------------- bits

def min_level_for_rank(rank: int) -> int:
    """`Avatar.LevelUp.minLevelForRank`：rank 1 → 1，其余 = (rank-1)*10。"""
    rank = max(1, min(6, int(rank)))
    return 1 if rank == 1 else (rank - 1) * 10


def max_level_for_rank(rank: int) -> int:
    return max(1, min(6, int(rank))) * 10


def pack_bits(*, rank: int = 6, level: int = 60, favorite: bool = False,
              mindscape: int = 0, tab: int = 0, show_weapon: int = SHOW_LOCKED,
              awake: int = 0, awake_enabled: bool = False) -> int:
    """Avatar.Bits（u32，见 Storage.zig）。

    rank u3 | up_times u4 | favorite u1 | mindscape.unlocked u3 | tab u6
    | show_weapon u2 | awake u3 | awake_enabled u1 | pad u9
    """
    rank = max(1, min(6, int(rank)))
    level = max(1, min(60, int(level)))
    up = level - min_level_for_rank(rank)
    up = max(0, min(15, up))            # u4
    return (
        (rank & 0x7)
        | ((up & 0xF) << 3)
        | ((1 if favorite else 0) << 7)
        | ((max(0, min(6, int(mindscape))) & 0x7) << 8)
        | ((max(0, min(63, int(tab))) & 0x3F) << 11)
        | ((int(show_weapon) & 0x3) << 17)
        | ((max(0, min(7, int(awake))) & 0x7) << 19)
        | ((1 if awake_enabled else 0) << 22)
    )


def unpack_bits(bits: int) -> dict:
    bits = int(bits) & 0xFFFFFFFF
    rank = bits & 0x7
    up = (bits >> 3) & 0xF
    return {
        "rank": rank or 1,
        "level": min_level_for_rank(rank or 1) + up,
        "favorite": bool((bits >> 7) & 1),
        "mindscape": (bits >> 8) & 0x7,
        "tab": (bits >> 11) & 0x3F,
        # 注意：Storage 的 ShowWeapon.Status 和 Player.WeaponShow 是**反的**
        #   （Storage: 1 = unlocked_disabled、2 = unlocked_enabled；
        #    Player: unlocked_show ← 1、unlocked_hidden ← 2）。这里统一回 Storage 口径。
        "show_weapon": (bits >> 17) & 0x3,
        "awake": (bits >> 19) & 0x7,
        "awake_enabled": bool((bits >> 22) & 1),
    }


# ---------------------------------------------------------------- 解析

class StorageError(ValueError):
    """存档结构不对（版本不符 / 长度不符 / 尾部多余字节 / 超限）。"""


def parse_storage(raw: bytes) -> dict:
    """把新端存档解析成普通 dict。结构不对一律抛 StorageError（别静默吞）。"""
    raw = bytes(raw)
    if len(raw) < 24:
        raise StorageError(f"文件太短（{len(raw)} 字节），不是新端存档")
    (ver, ac, wc, wuc, ec, euc) = struct.unpack_from("<6I", raw, 0)
    if ver != FILE_VERSION:
        raise StorageError(
            f"存档版本不符：期望 {FILE_VERSION}，实际 {ver}"
            "（这是旧端 USD_*.bin？那要用旧格式读）"
        )
    if ac > 4096 or wc > MAX_WEAPONS or ec > MAX_EQUIPMENTS:
        raise StorageError(f"数量超限：avatars={ac} weapons={wc} equipment={ec}")

    need = 24 + ac * 4 * 3 + ac * 4 * 6 + wc * 8 + wc * 4 + ec * EQUIP_SIZE + ec * 4 + 4 + 12 + 1
    if len(raw) < need:
        raise StorageError(f"文件被截断：需要 {need} 字节，实际 {len(raw)}")
    if len(raw) > need:
        raise StorageError(f"文件尾部多出 {len(raw) - need} 字节（服务端会判损坏）")

    o = 24
    bits = list(struct.unpack_from(f"<{ac}I", raw, o)); o += ac * 4
    ids = list(struct.unpack_from(f"<{ac}I", raw, o)); o += ac * 4
    weapon_uid = list(struct.unpack_from(f"<{ac}I", raw, o)); o += ac * 4
    dressed = list(struct.unpack_from(f"<{ac * 6}I", raw, o)); o += ac * 24

    weapons = []
    wpacked = struct.unpack_from(f"<{wc}Q", raw, o); o += wc * 8
    wuids = struct.unpack_from(f"<{wc}I", raw, o); o += wc * 4
    for uid, packed in zip(wuids, wpacked):
        weapons.append({
            "uid": int(uid),
            "id": int(packed & 0xFFFFFFFF),
            "refine": int((packed >> 32) & 0xFF),
            # 服务端不存这两项（pack.zig 写死 60 / 5），这里给常量只为 UI 显示
            "level": 60,
            "star": 5,
        })

    equips = []
    euid_off = o + ec * EQUIP_SIZE
    for i in range(ec):
        base = o + i * EQUIP_SIZE
        eid = struct.unpack_from("<I", raw, base)[0]
        mk, mb, ma = struct.unpack_from("<HHH", raw, base + 4)
        subs = [struct.unpack_from("<HHH", raw, base + 10 + 6 * k) for k in range(4)]
        item = {
            "uid": int(struct.unpack_from("<I", raw, euid_off + i * 4)[0]),
            "itemId": int(eid),
            "level": 15,     # 服务端写死
            "star": 5,       # 服务端写死
            "main": {"key": int(mk), "base": int(mb), "add": int(ma)} if mk else None,
            "subs": [{"key": int(k), "base": int(b), "add": int(a)}
                     for (k, b, a) in subs if k],
        }
        item["suitId"] = (eid // 100) * 100
        item["slot"] = eid % 10
        equips.append(item)
    o = euid_off + ec * 4

    main_city = struct.unpack_from("<I", raw, o)[0]; o += 4
    role = struct.unpack_from("<3I", raw, o); o += 12
    t = raw[o]; o += 1
    assert o == need

    avatars = []
    for i in range(ac):
        avatars.append({
            "id": int(ids[i]),
            "bits": unpack_bits(bits[i]),
            "weaponUid": int(weapon_uid[i]),
            "dressed": [int(x) for x in dressed[i * 6:(i + 1) * 6]],
        })

    return {
        "version": ver,
        "avatars": avatars,
        "weapons": weapons,
        "equipment": equips,
        "counters": {"weapon": int(wuc), "equipment": int(euc)},
        "mainCity": int(main_city),
        "role": {"avatar": int(role[0]), "control": int(role[1]), "guise": int(role[2])},
        "time": {"day": t & 0x7, "period": (t >> 3) & 0x3},
    }


# ---------------------------------------------------------------- 生成

def _prop(p) -> tuple[int, int, int]:
    if not p:
        return (0, 0, 0)
    key = int(p.get("key") or 0)
    if not key:
        return (0, 0, 0)
    return (key, max(0, min(65535, int(p.get("base") or 0))),
            max(0, min(65535, int(p.get("add") or 1))))


def build_storage(data: dict) -> bytes:
    """按 parse_storage 的逆过程打包。data 用 parse_storage 的形状（可缺省）。"""
    avatars = list(data.get("avatars") or [])
    weapons = list(data.get("weapons") or [])
    equips = list(data.get("equipment") or [])
    if len(weapons) > MAX_WEAPONS:
        raise StorageError(f"音擎超过上限 {MAX_WEAPONS}（{len(weapons)}）")
    if len(equips) > MAX_EQUIPMENTS:
        raise StorageError(f"驱动盘超过上限 {MAX_EQUIPMENTS}（{len(equips)}）")

    # uid 去重 + 0 非法：这类错误必须在这里就炸，别写出服务端会 panic 的档
    for label, rows in (("音擎", weapons), ("驱动盘", equips)):
        seen = set()
        for r in rows:
            u = int(r.get("uid") or 0)
            if u <= 0:
                raise StorageError(f"{label} uid 非法（{u}，服务端要求 ≥1）")
            if u in seen:
                raise StorageError(f"{label} uid 重复（{u}）")
            seen.add(u)

    eq_by_uid = {int(e["uid"]): e for e in equips}
    wp_by_uid = {int(w["uid"]): w for w in weapons}

    out = bytearray()
    out += struct.pack("<6I", FILE_VERSION, len(avatars), len(weapons),
                       int(data.get("counters", {}).get("weapon") or (max(wp_by_uid) if wp_by_uid else 0)),
                       len(equips),
                       int(data.get("counters", {}).get("equipment") or (max(eq_by_uid) if eq_by_uid else 0)))

    bits_col, id_col, wu_col, dressed_col = [], [], [], []
    for a in avatars:
        b = a.get("bits")
        if isinstance(b, dict):
            b = pack_bits(**{k: b[k] for k in (
                "rank", "level", "favorite", "mindscape", "tab",
                "show_weapon", "awake", "awake_enabled") if k in b})
        bits_col.append(int(b or 0) & 0xFFFFFFFF)
        id_col.append(int(a.get("id") or 0))
        wu = int(a.get("weaponUid") or 0)
        if wu and wu not in wp_by_uid:
            raise StorageError(f"角色 {a.get('id')} 的 weaponUid={wu} 在音擎表里不存在")
        wu_col.append(wu if wu else 0)
        slots = [int(x or 0) for x in (a.get("dressed") or [])][:6]
        while len(slots) < 6:
            slots.append(0)
        for idx, su in enumerate(slots, start=1):
            if su and su not in eq_by_uid:
                raise StorageError(f"角色 {a.get('id')} 的 {idx} 号位指向不存在的驱动盘 uid={su}")
            if su:
                item_id = int(eq_by_uid[su]["itemId"])
                if item_id % 10 != idx:
                    raise StorageError(
                        f"驱动盘 uid={su} 的 itemId={item_id} 属于 {item_id % 10} 号位，"
                        f"却穿在 {idx} 号位（盘位不能互换）")
        dressed_col.extend(slots)

    out += struct.pack(f"<{len(bits_col)}I", *bits_col)
    out += struct.pack(f"<{len(id_col)}I", *id_col)
    out += struct.pack(f"<{len(wu_col)}I", *wu_col)
    out += struct.pack(f"<{len(dressed_col)}I", *dressed_col)

    for w in weapons:
        packed = (int(w.get("id") or 0) & 0xFFFFFFFF) | ((int(w.get("refine") or 1) & 0xFF) << 32)
        out += struct.pack("<Q", packed)
    for w in weapons:
        out += struct.pack("<I", int(w["uid"]))

    for e in equips:
        mk, mb, ma = _prop(e.get("main"))
        subs = [_prop(s) for s in (e.get("subs") or [])][:4]
        while len(subs) < 4:
            subs.append((0, 0, 0))
        out += struct.pack("<I", int(e.get("itemId") or 0))
        out += struct.pack("<HHH", mk, mb, ma)
        for (k, b_, a_) in subs:
            out += struct.pack("<HHH", k, b_, a_)
        out += struct.pack("<H", 0)
    for e in equips:
        out += struct.pack("<I", int(e["uid"]))

    mc = int(data.get("mainCity") or DEFAULT_SECTION)
    role = data.get("role") or {}
    out += struct.pack("<I", mc)
    out += struct.pack("<3I", int(role.get("avatar") or DEFAULT_ROLE_AVATAR),
                       int(role.get("control") or DEFAULT_ROLE_AVATAR),
                       int(role.get("guise") or DEFAULT_ROLE_GUISE))
    t = data.get("time") or {}
    out += struct.pack("<B", ((int(t.get("day", DEFAULT_DAY)) & 0x7)
                              | ((int(t.get("period", DEFAULT_PERIOD)) & 0x3) << 3)))
    return bytes(out)


# ---------------------------------------------------------------- 校验

def verify(data: bytes, known_item_ids: set[int] | None = None,
           known_weapon_ids: set[int] | None = None) -> dict:
    """结构自检。`problems` 是真会写坏的硬错误；`warnings` 只提醒（表外 id）。"""
    problems: list[str] = []
    warnings: list[str] = []
    try:
        st = parse_storage(data)
    except StorageError as e:
        return {"ok": False, "problems": [str(e)], "warnings": [], "format": "remielle2"}

    eq = {e["uid"]: e for e in st["equipment"]}
    wp = {w["uid"]: w for w in st["weapons"]}

    if len(eq) != len(st["equipment"]):
        problems.append("驱动盘 uid 重复")
    if len(wp) != len(st["weapons"]):
        problems.append("音擎 uid 重复")

    used_slots: dict[int, list[str]] = {}
    for a in st["avatars"]:
        for idx, su in enumerate(a["dressed"], start=1):
            if not su:
                continue
            used_slots.setdefault(su, []).append(f"{a['id']}#{idx}")
            if su not in eq:
                problems.append(f"角色 {a['id']} 的 {idx} 号位指向不存在的盘 uid={su}")
                continue
            iid = eq[su]["itemId"]
            if iid % 10 != idx:
                problems.append(f"驱动盘 uid={su} itemId={iid} 与 {idx} 号位不符")
        wu = a["weaponUid"]
        if wu and wu not in wp:
            problems.append(f"角色 {a['id']} 的 weaponUid={wu} 不存在")

    for su, who in used_slots.items():
        if len(who) > 1:
            problems.append(f"驱动盘 uid={su} 被多个位置共用：{'、'.join(who)}")

    if known_item_ids:
        bad = sorted({e["itemId"] for e in st["equipment"] if e["itemId"] not in known_item_ids})
        if bad:
            warnings.append(f"驱动盘 itemId 不在本机资源表：{bad}（可能只是工具旧了，照常导出；"
                            "若是手输猜的 id，服务端读档可能 panic）")
    if known_weapon_ids:
        bad = sorted({w["id"] for w in st["weapons"] if w["id"] not in known_weapon_ids})
        if bad:
            warnings.append(f"音擎 id 不在本机资源表：{bad}（可能只是工具旧了，照常导出；"
                            "若是手输猜的 id，服务端读档可能 panic）")

    return {"ok": not problems, "problems": problems, "warnings": warnings,
            "format": "remielle2",
            "avatars": len(st["avatars"]), "weapons": len(st["weapons"]),
            "equipment": len(st["equipment"])}


# ---------------------------------------------------------------- 路径

def is_new_save_dir(p: Path) -> bool:
    """目录像不像新端的 players 目录（有 <数字>.bin 或干脆是空的 players 目录）。"""
    try:
        if not p.is_dir():
            return False
        if p.name.lower() == "players":
            return True
        return any(x.is_file() and x.suffix == ".bin" and x.stem.isdigit() for x in p.iterdir())
    except OSError:
        return False


def storage_root_candidates(base: Path) -> list[Path]:
    """新端 storage 根可能在 <remielle>/remielle-storage 或 <game_root>/remielle-storage。"""
    return [base / "remielle-storage", base / "remielle" / "remielle-storage"]


def find_players_dir(*bases: Path) -> Path | None:
    for base in bases:
        if base is None:
            continue
        for root in storage_root_candidates(Path(base)):
            players = root / "players"
            if is_new_save_dir(players):
                return players
    return None
