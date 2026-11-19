# -*- coding: utf-8 -*-
"""读新端（remielle2）的 `assets/TemplateTb/*.bin`（客户端原始 FlatBuffers）。

为什么需要：新端不再有 `assets/filecfg/*.zon`，资源表是客户端原样拷来的
`TemplateTb/*.bin`（build.zig 用 `remielle-convert-templatetb` 在编译期转成
自己那套 struct-of-arrays 格式，**但这套转换产物是编译期 embed 的，磁盘上没有**）。
所以要读资源表，只能自己解析这些原始 FlatBuffers。

解析规则照抄 `build/convert-templatetb.zig`（那才是唯一事实来源）：
    root_offset      = u32 @ 0
    root_vtable      = root_offset - i32 @ root_offset
    first_field_off  = u16 @ root_vtable+2      ← 这个表的根只有一个字段（元素 vector）
    item_count       = u32 @ (root_offset + first_field_off)
    items_base       = 上面 + 4
    item_slot        = items_base + i*4
    item.base        = item_slot + u32 @ item_slot
    item.vtable      = item.base - i32 @ item.base
    vtable_size      = u16 @ item.vtable
    field i 的偏移   = u16 @ (vtable + 4 + i*2)，0 表示缺省
字符串 = 相对 base 的 offset → 指向 `[len u32][bytes]`

★ 各表的字段顺序必须和 `build/convert-templatetb.zig` 的 `Fbs` 结构**逐字对齐**
  （vtable 里是按声明顺序排的，错一个位置就全错）。别照 Zon 版的字段顺序抄。
"""
from __future__ import annotations

import struct
from pathlib import Path


class TbError(ValueError):
    pass


class _Item:
    __slots__ = ("b", "base", "vtable", "vt_size")

    def __init__(self, b: bytes, base: int):
        if base + 4 > len(b):
            raise TbError(f"item base {base} 越界")
        self.b = b
        self.base = base
        self.vtable = base - struct.unpack_from("<i", b, base)[0]
        if self.vtable < 0 or self.vtable + 4 > len(b):
            raise TbError(f"vtable {self.vtable} 越界")
        self.vt_size = struct.unpack_from("<H", b, self.vtable)[0]

    def _field(self, index: int) -> int | None:
        pos = 4 + index * 2
        if pos + 2 > self.vt_size:
            return None
        off = struct.unpack_from("<H", self.b, self.vtable + pos)[0]
        return (self.base + off) if off else None

    def int_(self, index: int, size: int = 4, signed: bool = False) -> int:
        p = self._field(index)
        if p is None:
            return 0
        try:
            return struct.unpack_from("<" + {1: "b", 2: "h", 4: "i", 8: "q"}[size], self.b, p)[0] \
                if signed else struct.unpack_from("<" + {1: "B", 2: "H", 4: "I", 8: "Q"}[size], self.b, p)[0]
        except struct.error:
            return 0

    def string(self, index: int) -> str:
        p = self._field(index)
        if p is None:
            return ""
        try:
            s = p + struct.unpack_from("<I", self.b, p)[0]
            n = struct.unpack_from("<I", self.b, s)[0]
            return self.b[s + 4:s + 4 + n].decode("utf-8", "replace")
        except struct.error:
            return ""

    def table(self, index: int) -> "_Item | None":
        p = self._field(index)
        if p is None:
            return None
        return _Item(self.b, p + struct.unpack_from("<I", self.b, p)[0])


def read_table(path: Path) -> list[_Item]:
    b = Path(path).read_bytes()
    if len(b) < 8:
        raise TbError(f"{path} 太小（{len(b)} 字节）")
    root = struct.unpack_from("<I", b, 0)[0]
    if root + 8 > len(b):
        raise TbError(f"{path} root_offset={root} 越界")
    vt = root - struct.unpack_from("<i", b, root)[0]
    first = struct.unpack_from("<H", b, vt + 2)[0]
    count_off = root + first
    n = struct.unpack_from("<I", b, count_off)[0]
    if n > 1_000_000:
        raise TbError(f"{path} 条目数异常：{n}")
    base = count_off + 4
    out = []
    for i in range(n):
        slot = base + i * 4
        out.append(_Item(b, slot + struct.unpack_from("<I", b, slot)[0]))
    return out


# ---------------------------------------------------------------- 各表（字段顺序照 convert-templatetb.zig）

def avatar_base(root: Path) -> list[dict]:
    """AvatarBaseTemplateTb。

    ★ 注意字段序号是**扁平化后的 Fbs 声明顺序**（`name`/`full_name` 是 Discard，
      但 vtable 里仍占位，所以不能跳过）：
        0 id | 1 code_name | 2 name | 3 full_name | 4 audio_event_replace_param
        ... | 18 unlockable
    """
    out = []
    for it in read_table(Path(root) / "AvatarBaseTemplateTb.bin"):
        out.append({
            "id": it.int_(0),
            "codeName": it.string(1),
            "audioEventReplaceParam": it.string(4),
            "unlockable": bool(it.int_(18, 1)),
        })
    return out


def weapon(root: Path) -> list[dict]:
    """WeaponTemplateTb：0 id | 1 weapon_name | 3 base_property | 4 rand_property | 23 avatar_id。"""
    out = []
    for it in read_table(Path(root) / "WeaponTemplateTb.bin"):
        out.append({
            "id": it.int_(0),
            "weaponName": it.string(1),
            "avatarId": it.int_(23),
        })
    return out


def equipment(root: Path) -> list[int]:
    """EquipmentTemplateTb：只有 id。"""
    return sorted({it.int_(0) for it in read_table(Path(root) / "EquipmentTemplateTb.bin")})


def equipment_suit(root: Path) -> list[dict]:
    """EquipmentSuitTemplateTb：0 id | 1 name | 2 primary_condition ...

    `name` 是内部名（`EquipmentSuit_3440` 这种），中文名要靠 gachabase 补，
    所以这里只取 id 和 primary_condition（2 件套触发件数）。
    """
    out = []
    for it in read_table(Path(root) / "EquipmentSuitTemplateTb.bin"):
        out.append({"id": it.int_(0), "name": it.string(1),
                    "primaryCondition": it.int_(2)})
    return out


def avatar_special_awaken(root: Path) -> list[dict]:
    """AvatarSpecialAwakenTemplateTb：0 id | 1 skill_ids | 2 avatar_id | 3 unk | 4 index。"""
    out = []
    for it in read_table(Path(root) / "AvatarSpecialAwakenTemplateTb.bin"):
        out.append({"id": it.int_(0), "avatarId": it.int_(2), "index": it.int_(4)})
    return out


def section_config(root: Path) -> list[dict]:
    """SectionConfigTemplateTb：0 id | 1 photo_name | 2 tag_name | 3 default_transform
    | 4 alternative_transform | 5 unk | 6 display_name。"""
    out = []
    for it in read_table(Path(root) / "SectionConfigTemplateTb.bin"):
        out.append({"id": it.int_(0), "displayName": it.string(6)})
    return out


def zone_info(root: Path) -> list[dict]:
    """ZoneInfoTemplateTb：0 id | 1 friendly_name | 2 on_schedule | 3 name | 4 layer_id
    | 5 layer_index | 6..8 unk | 9 group_id | 10 base_zone_id | 11 entrance_id。"""
    out = []
    for it in read_table(Path(root) / "ZoneInfoTemplateTb.bin"):
        out.append({
            "id": it.int_(0),
            "name": it.string(3),
            "friendlyName": it.string(1),
            "layerId": it.int_(4),
            "layerIndex": it.int_(5),
            "groupId": it.int_(9),
            "entranceId": it.int_(11),
        })
    return out


def equipment_level(root: Path) -> dict[int, dict[int, int]]:
    """EquipmentLevelTemplateTb：rarity → {level: enhance_rate}（万分比）。

    为什么要它：词条显示值 = `base × (1 + rate/10000)`（S 级 15 级 = 30000 → ×4.0）。
    新端不存驱动盘等级（写死 15），但 UI 算「显示值」时要用 30000 这个数，
    所以从模板里读，别硬编码。
    """
    out: dict[int, dict[int, int]] = {}
    for it in read_table(Path(root) / "EquipmentLevelTemplateTb.bin"):
        out.setdefault(it.int_(0), {})[it.int_(1)] = it.int_(2, signed=True)
    return out


def textmap(root: Path) -> dict[str, str]:
    """`assets/textmap.bin`：key → 本地化文本（新端已转好，是普通 struct-of-arrays 格式）。"""
    path = Path(root).parent / "textmap.bin"
    b = path.read_bytes()
    n = struct.unpack_from("<I", b, 0)[0]
    # header: u32 count + u32 key_off + u32 value_off, 然后 4 字节对齐
    key_off, val_off = struct.unpack_from("<2I", b, 4)
    data_start = 12
    keys = [struct.unpack_from("<I", b, data_start + key_off + i * 4)[0] for i in range(n)]
    vals = [struct.unpack_from("<I", b, data_start + val_off + i * 4)[0] for i in range(n)]
    strtab = b[data_start + vals[-1] + 4 * n:] if n else b""

    def s(idx: int) -> str:
        if idx == 0xFFFFFFFF:
            return ""
        end = strtab.find(b"\x00", idx)
        return strtab[idx:end if end >= 0 else len(strtab)].decode("utf-8", "replace")

    return {s(k): s(v) for k, v in zip(keys, vals)}
