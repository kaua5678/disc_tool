"""Minimal protobuf (wire) codec for remielle PlayerSave (rmpb.stable)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


def encode_varint(n: int) -> bytes:
    if n < 0:
        n &= (1 << 64) - 1
    out = bytearray()
    while n > 0x7F:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    out.append(n & 0x7F)
    return bytes(out)


def encode_key(field_no: int, wire: int) -> bytes:
    return encode_varint((field_no << 3) | wire)


def encode_int(field_no: int, value: int) -> bytes:
    if value == 0:
        return b""
    return encode_key(field_no, 0) + encode_varint(value)


def encode_bool(field_no: int, value: bool) -> bytes:
    return encode_int(field_no, 1 if value else 0)


def encode_bytes(field_no: int, data: bytes) -> bytes:
    return encode_key(field_no, 2) + encode_varint(len(data)) + data


def encode_msg(field_no: int, body: bytes) -> bytes:
    return encode_bytes(field_no, body)


def encode_str(field_no: int, s: str) -> bytes:
    return encode_bytes(field_no, s.encode("utf-8"))


def decode_varint(buf: bytes, i: int) -> tuple[int, int]:
    shift = 0
    n = 0
    while True:
        if i >= len(buf):
            raise ValueError("truncated varint")
        b = buf[i]
        i += 1
        n |= (b & 0x7F) << shift
        if not (b & 0x80):
            return n, i
        shift += 7
        if shift > 63:
            raise ValueError("varint too long")


def decode_fields(buf: bytes) -> list[tuple[int, int, Any]]:
    """Return list of (field_no, wire, value). value is int or bytes."""
    out: list[tuple[int, int, Any]] = []
    i = 0
    while i < len(buf):
        key, i = decode_varint(buf, i)
        field_no = key >> 3
        wire = key & 7
        if wire == 0:
            val, i = decode_varint(buf, i)
            out.append((field_no, wire, val))
        elif wire == 2:
            ln, i = decode_varint(buf, i)
            out.append((field_no, wire, buf[i : i + ln]))
            i += ln
        elif wire == 1:
            out.append((field_no, wire, int.from_bytes(buf[i : i + 8], "little")))
            i += 8
        elif wire == 5:
            out.append((field_no, wire, int.from_bytes(buf[i : i + 4], "little")))
            i += 4
        else:
            raise ValueError(f"unsupported wire {wire}")
    return out


@dataclass
class EquipProp:
    key: int = 0
    base_value: int = 0
    add_value: int = 0


@dataclass
class EquipItem:
    uid: int = 0
    id: int = 0
    level: int = 15
    star: int = 5
    properties: list[EquipProp] = field(default_factory=list)

    def encode(self) -> bytes:
        body = b""
        body += encode_int(1, self.uid)
        body += encode_int(2, self.id)
        body += encode_int(3, self.level)
        body += encode_int(4, self.star)
        for p in self.properties:
            pb = encode_int(1, p.key) + encode_int(2, p.base_value) + encode_int(3, p.add_value)
            body += encode_msg(5, pb)
        return body


def encode_equip_save(items: list[EquipItem]) -> bytes:
    body = b""
    for it in items:
        body += encode_msg(1, it.encode())  # repeated EquipItemSave items = field 1
    return body


def encode_basic(level: int = 60, avatar_id: int = 1011) -> bytes:
    # BasicSave fields 1-5
    return (
        encode_int(1, level)
        + encode_int(2, avatar_id)
        + encode_int(3, avatar_id)
        + encode_int(4, avatar_id)
        + encode_int(5, 0)
    )


def encode_main_city_time(minutes: int = 8 * 60, dow: int = 1) -> bytes:
    return encode_int(1, minutes) + encode_int(2, dow)


def encode_player_save(
    equip_items: list[EquipItem],
    level: int = 60,
    avatar_id: int = 1011,
    include_unlock_hints: bool = True,
) -> bytes:
    """Build PlayerSave.

    Deliberately omits avatar/weapon/buddy sections so remielle's
    fromPlayerSave falls through to unlockAllAvatars/Weapons/Buddies
    (3.3.2 template, max level/skills).
    """
    body = b""
    body += encode_msg(1, encode_basic(level, avatar_id))
    # 2 avatar — omitted on purpose
    # 3 weapon — omitted
    body += encode_msg(4, encode_equip_save(equip_items))
    # 5 buddy — omitted
    body += encode_msg(8, encode_main_city_time())
    return body


def parse_player_save(buf: bytes) -> dict:
    """Best-effort decode for debugging."""
    top = decode_fields(buf)
    out: dict[str, Any] = {}
    for no, wire, val in top:
        if wire != 2:
            out[f"f{no}"] = val
            continue
        if no == 4:  # equip
            items = []
            for ino, iwire, ival in decode_fields(val):
                if ino != 1 or iwire != 2:
                    continue
                item: dict[str, Any] = {}
                props = []
                for jno, jwire, jval in decode_fields(ival):
                    if jwire != 2:
                        item[f"f{jno}"] = jval
                    elif jno == 5:
                        prop = {}
                        for k, w, v in decode_fields(jval):
                            prop[f"f{k}"] = v
                        props.append(prop)
                item["properties"] = props
                items.append(item)
            out["equip"] = items
        else:
            out[f"f{no}_len"] = len(val)
    return out
