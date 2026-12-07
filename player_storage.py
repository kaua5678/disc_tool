# -*- coding: utf-8 -*-
"""新端（xeon 重写版，现名 cecilia）存档读写：cecilia-storage/players/<uid>.bin 。

★ 为什么单独一个模块：新端存档是**自定义小端二进制、列存（SoA）**，和旧端的
  USD_<uid>.bin（protobuf）毫无关系。两者只能各写一套读写，再做一层门面
  （gear_io 按 SAVE_FORMAT 分发）。

★★ 2026-12-06：上游 3.5.1 把存档从 **v10 升到 v15**（src/Player/Storage.zig 的
  Header.current_version），中间 v11/v12/v13/v14 各加了一批字段。这是**同一代的
  增量演进，可以互转**（旧档缺的段填默认值，读得回来）；这和「旧端 protobuf 不能
  转新端」是两回事，别混。

    版本  变化
    ----  ------------------------------------------------------------
    10    最初形态（2026-11-14 适配的那版）
    11    avatars.bits u32 -> u64（加 dressed_skin_id）
    12    bits 再加 form_index；尾部加 big_scene(position/rotation/lineup)
    13    big_scene 加 cur_floor_id
    14    header 加 keyboard/mouse keymap count；尾部加两份 keymap
    15    header 同 14；尾部再加 global_flags（3.5.1 写盘版本）

文件布局（v15，唯一事实来源 src/Player/Storage.zig）：

    u32 file_version
    u32 avatar_count
    u32 weapon_count
    u32 weapon_uid_counter
    u32 equipment_count
    u32 equipment_uid_counter
    u32 keyboard_keymap_count        (v14+)
    u32 mouse_keymap_count           (v14+)
    u64 avatars.bits[]               x avatar_count   (v11+；v10 是 u32)
    u32 avatars.id[]                 x avatar_count
    u32 avatars.weapon_uid[]         x avatar_count   (0 = 没戴)
    u32 avatars.dressed[6]           x avatar_count   (0 = 空位；顺序固定 1..6 号)
    u64 weapons.weapon[]             x weapon_count   (id:u32 | refine:u8 | pad:u24)
    u32 weapons.uid[]                x weapon_count
    Equipment equipment[]            x equipment_count (36 字节，见下)
    u32 equipment.uid[]              x equipment_count
    u32 main_city.section
    u32 role.avatar / control_avatar / control_guise
    u8  time                         (day:u3 | period:u2 | pad:u3)
    big_scene                        (v12+: pos[3]i32 + rot[3]i32 + lineup[3]u32；
                                      v13+ 最前面多一个 u32 cur_floor_id)
    keymap.keyboard                  (v14+：先 key[] i32，再 input[] u32)
    keymap.mouse                     (v14+：同上)
    u8  global_flags                 (v15+：bit0 = camera_master_mode)

    Equipment(36B) = id:u32 | main{key:u16, base:u16, add:u16}
                     | subs[4]{key:u16, base:u16, add:u16} | pad:u16
    key == 0 表示该副词条为空（Property.Optional.none）

★ 几条硬规矩（都是实测/源码核对过的，别改）：
- **uid 从 1 开始，0 非法**（Uid.fromInt 里 assert(uid_int != 0)）。
- 词条显示值 = base x add（battle.zig 的 EquipmentConfig.applyProperties），
  add = 1 + 强化次数，和旧端 add_value 同口径。
- **没有 level/star**：Storage.Equipment 里不存在这两个字段，pack.zig 打给客户端时
  写死 15 / 5；音擎同理写死 60 / 5，只有 refine 是真的。
- avatars.bits 位域见 AVATAR_BITS / pack_bits()。**v11+ 有 skin，v12+ 有 form**，
  所以新端**不是**「没有装扮」——2026-11-14 那版结论只对 v10 成立。
- 上限：avatars = 模板条数、weapons = 2000、equipment = 3000；
  文件尾多一个字节都算损坏（file_has_trailing_garbage）。
"""
from __future__ import annotations

import struct
from pathlib import Path

# ★★★ 2026-12-06：新端口径改成 cecilia（上游 2026-11-29 就改名了）。
#   老值 "remielle2" 只在**读**时认（用户草稿/config 里可能还有），写出统一用新名。
NEW_FORMAT_NAME = "cecilia"
NEW_FORMAT_ALIASES = (NEW_FORMAT_NAME, "remielle2")

# 当前写盘版本（cecilia / CNBetaWin3.5.1）。读的时候 10..15 都认。
FILE_VERSION = 15
MIN_VERSION = 10
MAX_WEAPONS = 2000
MAX_EQUIPMENTS = 3000
EQUIP_SIZE = 36

# ---- SectionConfig / Role 默认值（和 Storage.initDefaults 对齐）----
DEFAULT_SECTION = 2          # Video Store
DEFAULT_ROLE_AVATAR = 2011   # Wise
DEFAULT_ROLE_GUISE = 1671    # 3.5.1 的默认化身（v10 时期是 1581）
DEFAULT_DAY = 5              # friday
DEFAULT_PERIOD = 0           # morning

# ShowWeapon.Status —— 值是 packed struct(u2){unlock, enable} 的位模式，**不是** 0/1/2：
#   locked            = unlock 0, enable 0 = 0
#   unlocked_disabled = unlock 1, enable 0 = 1
#   unlocked_enabled  = unlock 1, enable 1 = **3**
# ★ 2026-12-06 踩到：这里以前写成 2，写出来的档会让 print-player / 服务端
#   `switch (bits.show_weapon_status)` 直接 panic: switch on corrupt value。
SHOW_LOCKED = 0
SHOW_UNLOCKED_DISABLED = 1
SHOW_UNLOCKED_ENABLED = 3
SHOW_MAX = 3

KEYBOARD_KEYMAP_MAX = 111    # client.KeyboardKey 枚举条数
MOUSE_KEYMAP_MAX = 5         # client.MouseButton 枚举条数


# ---------------------------------------------------------------- 版本布局

class Layout:
    """某个 file_version 的文件布局参数。

    bits_size / big_scene / keymaps / global_flags 都是上游逐个版本加出来的，
    读旧档时按它自己的版本解释；写盘默认写 FILE_VERSION（也可以沿用原档版本）。
    """

    __slots__ = ("version", "header_words", "bits_size", "big_scene", "keymaps",
                 "global_flags")

    def __init__(self, version: int, header_words: int, bits_size: int,
                 big_scene: int, keymaps: bool, global_flags: bool):
        self.version = version
        self.header_words = header_words      # 6 或 8
        self.bits_size = bits_size            # 4 或 8
        self.big_scene = big_scene            # 0 / 36 / 40
        self.keymaps = keymaps
        self.global_flags = global_flags

    @property
    def header_size(self) -> int:
        return self.header_words * 4


LAYOUTS: dict[int, Layout] = {
    10: Layout(10, 6, 4, 0, False, False),
    11: Layout(11, 6, 8, 0, False, False),
    12: Layout(12, 6, 8, 36, False, False),
    13: Layout(13, 6, 8, 40, False, False),
    14: Layout(14, 8, 8, 40, True, False),
    15: Layout(15, 8, 8, 40, True, True),
}


# 旧端 protobuf 存档的开头几个字节（实测 USD_666.bin 前 4 字节 = 0x3C080C0A = 1007160330）。
#   用来把「版本不符」这条报错变得可操作：分清「版本太老」和「这根本是旧端档」。
LEGACY_PROTOBUF_MAGICS = (1007160330, 0x0A0C083C, 888345210, 1045348498)


def _looks_like_legacy_protobuf(version: int) -> bool:
    """这个「版本号」其实是旧端 protobuf 的开头字节吗？

    ★ 2026-12-08（现象 C）：朋友把旧端 USD_666.bin 直接改名成
      `cecilia-storage/players/1.bin`，服务端读它时报
      「save file version mismatch, expected: 15, got: 1007160330」，
      客户端反复重试登录 —— 用户看着像「死锁」。
      工具这边要能一眼看出「这是旧端档，不是新端档」。
    """
    return int(version) in LEGACY_PROTOBUF_MAGICS


def layout_of(version: int) -> "Layout":
    lay = LAYOUTS.get(int(version))
    if lay is None:
        if _looks_like_legacy_protobuf(version):
            raise StorageError(
                f"这不是新端存档：文件开头是旧端 protobuf 的字节（{version}）。"
                f"新端存档的 file_version 应该是 10..{FILE_VERSION} 之一。"
                "旧端档（USD_*.bin）请用工具的「导入 bin」自动转换，"
                "或者直接删掉这个文件、让服务端自己造一份新档。")
        raise StorageError(
            f"存档版本不符：期望 10..{FILE_VERSION} 之一，实际 {version}"
            "（这是旧端 USD_*.bin？那要用旧格式读）")
    return lay

# ---------------------------------------------------------------- bits

def min_level_for_rank(rank: int) -> int:
    """Avatar.LevelUp.minLevelForRank：rank 1 -> 1，其余 = (rank-1)*10。"""
    rank = max(1, min(6, int(rank)))
    return 1 if rank == 1 else (rank - 1) * 10


def max_level_for_rank(rank: int) -> int:
    return max(1, min(6, int(rank))) * 10


# v11+ 的 bits 位域（u64）：
#   rank u3 | up_times u4 | favorite u1 | mindscape.unlocked u3 | tab u6
#   | show_weapon u2 | awake u3 | awake_enabled u1
#   | dressed_skin_id u32 | form_index u2 | pad u7
AVATAR_BITS = {
    "rank": (0, 3),
    "up_times": (3, 4),
    "favorite": (7, 1),
    "mindscape": (8, 3),
    "tab": (11, 6),
    "show_weapon": (17, 2),
    "awake": (19, 3),
    "awake_enabled": (22, 1),
    "skin": (23, 32),
    "form_index": (55, 2),
}


def _show_weapon_bits(v: int) -> int:
    """ShowWeapon.Status 只有 0 / 1 / 3 三个合法值；2 是空洞。

    ★ 上游 `switch (bits.show_weapon_status)` 遇到 2 会 panic: switch on corrupt value
      （2026-12-06 用 print-player 实测过）。所以写盘时把 2 收敛到 1（= 已解锁但不展示），
      宁可少一个展示开关，也不给服务端塞一个会崩的值。
    """
    v = int(v or 0)
    if v in (SHOW_LOCKED, SHOW_UNLOCKED_DISABLED, SHOW_UNLOCKED_ENABLED):
        return v
    # 旧版工具写过 2（本意是「已解锁且展示」，位模式非法）：按原意收敛到 3，
    # 而不是清零 —— 用户选过的展示开关不该被我们悄悄关掉。
    if v == 2:
        return SHOW_UNLOCKED_ENABLED
    return SHOW_LOCKED


def pack_bits(*, rank: int = 6, level: int = 60, favorite: bool = False,
              mindscape: int = 0, tab: int = 0, show_weapon: int = SHOW_LOCKED,
              awake: int = 0, awake_enabled: bool = False,
              skin: int = 0, form_index: int = 0, version: int = FILE_VERSION) -> int:
    """Avatar.Bits（v10 = u32，v11+ = u64，见 Storage.zig）。

    写 v10 时 skin/form 会被丢掉（那个版本根本没这两段）。
    """
    rank = max(1, min(6, int(rank)))
    level = max(1, min(60, int(level)))
    up = level - min_level_for_rank(rank)
    up = max(0, min(15, up))            # u4
    bits = (
        (rank & 0x7)
        | ((up & 0xF) << 3)
        | ((1 if favorite else 0) << 7)
        | ((max(0, min(6, int(mindscape))) & 0x7) << 8)
        | ((max(0, min(63, int(tab))) & 0x3F) << 11)
        | ((_show_weapon_bits(int(show_weapon)) & 0x3) << 17)
        | ((max(0, min(7, int(awake))) & 0x7) << 19)
        | ((1 if awake_enabled else 0) << 22)
    )
    if int(version) >= 11:
        bits |= (int(skin or 0) & 0xFFFFFFFF) << 23
        bits |= (int(form_index or 0) & 0x3) << 55
    return bits


def unpack_bits(bits: int, version: int = FILE_VERSION) -> dict:
    bits = int(bits)
    rank = bits & 0x7
    up = (bits >> 3) & 0xF
    out = {
        "rank": rank or 1,
        "level": min_level_for_rank(rank or 1) + up,
        "favorite": bool((bits >> 7) & 1),
        "mindscape": (bits >> 8) & 0x7,
        "tab": (bits >> 11) & 0x3F,
        # 注意：Storage 的 ShowWeapon.Status 和 Player.WeaponShow 是**反的**
        #   （Storage: 1 = unlocked_disabled、2 = unlocked_enabled；
        #    Player: unlocked_show <- 1、unlocked_hidden <- 2）。这里统一回 Storage 口径。
        "show_weapon": (bits >> 17) & 0x3,
        "awake": (bits >> 19) & 0x7,
        "awake_enabled": bool((bits >> 22) & 1),
    }
    if int(version) >= 11:
        out["skin"] = (bits >> 23) & 0xFFFFFFFF
    else:
        out["skin"] = 0
    if int(version) >= 12:
        out["form_index"] = (bits >> 55) & 0x3
    else:
        out["form_index"] = 0
    return out


# ---------------------------------------------------------------- 解析

class StorageError(ValueError):
    """存档结构不对（版本不符 / 长度不符 / 尾部多余字节 / 超限）。"""


def parse_storage(raw: bytes) -> dict:
    """把新端存档解析成普通 dict。结构不对一律抛 StorageError（别静默吞）。"""
    raw = bytes(raw)
    if len(raw) < 24:
        raise StorageError(f"文件太短（{len(raw)} 字节），不是新端存档")
    ver = struct.unpack_from("<I", raw, 0)[0]
    lay = layout_of(ver)

    ac, wc, wuc, ec, euc = struct.unpack_from("<5I", raw, 4)
    kb = ms = 0
    if lay.header_words == 8:
        kb, ms = struct.unpack_from("<2I", raw, 24)

    if ac > 4096 or wc > MAX_WEAPONS or ec > MAX_EQUIPMENTS:
        raise StorageError(f"数量超限：avatars={ac} weapons={wc} equipment={ec}")
    if kb > KEYBOARD_KEYMAP_MAX or ms > MOUSE_KEYMAP_MAX:
        raise StorageError(f"keymap 数量超限：keyboard={kb} mouse={ms}")

    need = (
        lay.header_size
        + ac * lay.bits_size
        + ac * 4 * 2          # avatars.id + avatars.weapon_uid
        + ac * 4 * 6          # avatars.dressed[6]
        + wc * 8
        + wc * 4
        + ec * EQUIP_SIZE
        + ec * 4
        + 4
        + 12
        + 1
        + lay.big_scene
        + ((kb + ms) * 8 if lay.keymaps else 0)
        + (1 if lay.global_flags else 0)
    )
    if len(raw) < need:
        raise StorageError(f"文件被截断：需要 {need} 字节，实际 {len(raw)}")
    if len(raw) > need:
        raise StorageError(f"文件尾部多出 {len(raw) - need} 字节（服务端会判损坏）")

    o = lay.header_size
    bits_fmt = "I" if lay.bits_size == 4 else "Q"
    bits = list(struct.unpack_from(f"<{ac}{bits_fmt}", raw, o)); o += ac * lay.bits_size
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

    big_scene = None
    if lay.big_scene == 36:
        pos = struct.unpack_from("<3i", raw, o); o += 12
        rot = struct.unpack_from("<3i", raw, o); o += 12
        lineup = struct.unpack_from("<3I", raw, o); o += 12
        big_scene = {"curFloorId": 0, "position": list(pos), "rotation": list(rot),
                     "lineup": list(lineup)}
    elif lay.big_scene == 40:
        floor_id = struct.unpack_from("<I", raw, o)[0]; o += 4
        pos = struct.unpack_from("<3i", raw, o); o += 12
        rot = struct.unpack_from("<3i", raw, o); o += 12
        lineup = struct.unpack_from("<3I", raw, o); o += 12
        big_scene = {"curFloorId": int(floor_id), "position": list(pos),
                     "rotation": list(rot), "lineup": list(lineup)}

    keymap = None
    if lay.keymaps:
        kb_keys = struct.unpack_from(f"<{kb}i", raw, o); o += kb * 4
        kb_inputs = struct.unpack_from(f"<{kb}I", raw, o); o += kb * 4
        ms_keys = struct.unpack_from(f"<{ms}i", raw, o); o += ms * 4
        ms_inputs = struct.unpack_from(f"<{ms}I", raw, o); o += ms * 4
        keymap = {
            "keyboard": [[int(k), int(i)] for k, i in zip(kb_keys, kb_inputs)],
            "mouse": [[int(k), int(i)] for k, i in zip(ms_keys, ms_inputs)],
        }

    global_flags = None
    if lay.global_flags:
        global_flags = int(raw[o]); o += 1

    if o != need:
        raise StorageError(f"内部解析偏移对不上：{o} != {need}")

    avatars = []
    for i in range(ac):
        avatars.append({
            "id": int(ids[i]),
            "bits": unpack_bits(bits[i], ver),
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
        "bigScene": big_scene,
        "keymap": keymap,
        "globalFlags": global_flags,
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
    """按 parse_storage 的逆过程打包。data 用 parse_storage 的形状（可缺省）。

    写盘版本 = data["version"]（原档是什么版本就写回什么版本，服务端只认自己那个
    current_version）；没给就是 FILE_VERSION（15）。
    """
    version = int(data.get("version") or FILE_VERSION)
    lay = layout_of(version)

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
                raise StorageError(f"{label} uid 非法（{u}，服务端要求 >=1）")
            if u in seen:
                raise StorageError(f"{label} uid 重复（{u}）")
            seen.add(u)

    eq_by_uid = {int(e["uid"]): e for e in equips}
    wp_by_uid = {int(w["uid"]): w for w in weapons}

    km = data.get("keymap") or {}
    kb_rows = list(km.get("keyboard") or [])
    ms_rows = list(km.get("mouse") or [])
    if lay.keymaps:
        if len(kb_rows) > KEYBOARD_KEYMAP_MAX:
            raise StorageError(f"键盘键位超过上限 {KEYBOARD_KEYMAP_MAX}（{len(kb_rows)}）")
        if len(ms_rows) > MOUSE_KEYMAP_MAX:
            raise StorageError(f"鼠标键位超过上限 {MOUSE_KEYMAP_MAX}（{len(ms_rows)}）")
    else:
        kb_rows, ms_rows = [], []

    out = bytearray()
    out += struct.pack("<6I", version, len(avatars), len(weapons),
                       int(data.get("counters", {}).get("weapon") or (max(wp_by_uid) if wp_by_uid else 0)),
                       len(equips),
                       int(data.get("counters", {}).get("equipment") or (max(eq_by_uid) if eq_by_uid else 0)))
    if lay.header_words == 8:
        out += struct.pack("<2I", len(kb_rows), len(ms_rows))

    bits_col, id_col, wu_col, dressed_col = [], [], [], []
    for a in avatars:
        b = a.get("bits")
        if isinstance(b, dict):
            b = pack_bits(**{k: b[k] for k in (
                "rank", "level", "favorite", "mindscape", "tab",
                "show_weapon", "awake", "awake_enabled",
                "skin", "form_index") if k in b}, version=version)
        if lay.bits_size == 4:
            # v10 的 bits 是 u32；传进来的整数可能是按 v15 打包的 u64，截掉高位即可
            # （v10 本来就没有 skin/form，截断等于「这个版本没有这两项」）。
            bits_col.append(int(b or 0) & 0xFFFFFFFF)
        else:
            bits_col.append(int(b or 0) & 0xFFFFFFFFFFFFFFFF)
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

    bits_fmt = "I" if lay.bits_size == 4 else "Q"
    out += struct.pack(f"<{len(bits_col)}{bits_fmt}", *bits_col)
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

    if lay.big_scene:
        bs = data.get("bigScene") or {}
        if lay.big_scene == 40:
            out += struct.pack("<I", int(bs.get("curFloorId") or 0))
        pos = [int(x) for x in (list(bs.get("position") or []) + [0, 0, 0])[:3]]
        rot = [int(x) for x in (list(bs.get("rotation") or []) + [0, 0, 0])[:3]]
        lineup = [int(x) for x in (list(bs.get("lineup") or []) + [0, 0, 0])[:3]]
        out += struct.pack("<3i", *pos)
        out += struct.pack("<3i", *rot)
        out += struct.pack("<3I", *lineup)

    if lay.keymaps:
        for rows in (kb_rows, ms_rows):
            out += struct.pack(f"<{len(rows)}i", *[int(r[0]) for r in rows])
            out += struct.pack(f"<{len(rows)}I", *[int(r[1]) for r in rows])

    if lay.global_flags:
        out += struct.pack("<B", int(data.get("globalFlags") or 0) & 0xFF)

    return bytes(out)


# ---------------------------------------------------------------- 校验

def verify(data: bytes, known_item_ids: set[int] | None = None,
           known_weapon_ids: set[int] | None = None) -> dict:
    """结构自检。problems 是真会写坏的硬错误；warnings 只提醒（表外 id）。"""
    problems: list[str] = []
    warnings: list[str] = []
    try:
        st = parse_storage(data)
    except StorageError as e:
        return {"ok": False, "problems": [str(e)], "warnings": [], "format": NEW_FORMAT_NAME}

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
            "format": NEW_FORMAT_NAME, "version": st["version"],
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


# ★ 2026-11-29 上游把项目从 remielle 改名成 cecilia，storage 根也跟着从
#   remielle-storage 变成 cecilia-storage。两个名字都要认（老装还在用旧名）。
STORAGE_DIR_NAMES = ("cecilia-storage", "remielle-storage")
SOURCE_DIR_NAMES = ("cecilia", "remielle")


def storage_root_candidates(base: Path) -> list[Path]:
    """新端 storage 根可能在 <启动目录>/<storage> 或 <源码目录>/<storage>。"""
    out: list[Path] = []
    base = Path(base)
    for name in STORAGE_DIR_NAMES:
        out.append(base / name)
        for src in SOURCE_DIR_NAMES:
            out.append(base / src / name)
    return out


def find_players_dir(*bases: Path) -> Path | None:
    for base in bases:
        if base is None:
            continue
        for root in storage_root_candidates(Path(base)):
            players = root / "players"
            if is_new_save_dir(players):
                return players
    return None
