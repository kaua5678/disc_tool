"""Generate / rewrite remielle USD_<uid>.bin with full-unlock defaults + filled discs.

Standard protobuf wire format (rmpb stable descriptors, all xor=0).
"""
from __future__ import annotations

import argparse
import json
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def load_cfg() -> dict:
    p = ROOT / "config.json"
    if p.exists():
        try:
            # utf-8-sig：兼容记事本保存出的 BOM
            return json.loads(p.read_text(encoding="utf-8-sig"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}
    return {}


CFG = load_cfg()

# 路径解析与 server.py 共用 locate.resolve_paths：config 里配的路径只在真实存在时
# 才采信，否则扫盘探测。两处各自算一遍曾经导致 env 覆盖只对部分端点生效（实测踩过）。
try:
    from locate import resolve_paths as _resolve_paths

    _P = _resolve_paths(CFG)
except Exception:  # noqa: BLE001
    _P = {"remielle": "", "rmctl": "", "save_dir": ""}

DEFAULT_REMIELLE = _P.get("remielle") or ""
DEFAULT_SAVE_DIR = _P.get("save_dir") or (
    str(Path(DEFAULT_REMIELLE) / "Persistent" / "LocalStorage") if DEFAULT_REMIELLE else ""
)
DEFAULT_AVATARS = (
    str(Path(DEFAULT_REMIELLE) / "assets" / "filecfg" / "AvatarBaseTemplateTb.zon")
    if DEFAULT_REMIELLE else ""
)

# 潜能激发（awakening / AvatarSpecialAwaken）最大层数
AWAKEN_MAX = 6

# --- protobuf helpers ---

def enc_varint(n: int) -> bytes:
    if n < 0:
        n &= (1 << 64) - 1
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def dec_varint(data: bytes, i: int) -> tuple[int, int]:
    shift = 0
    val = 0
    while True:
        if i >= len(data):
            raise ValueError("truncated varint")
        b = data[i]
        i += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            return val, i
        shift += 7


def tag(field: int, wire: int) -> bytes:
    return enc_varint((field << 3) | wire)


def f_varint(field: int, value: int) -> bytes:
    return tag(field, 0) + enc_varint(value)


def f_bool(field: int, value: bool) -> bytes:
    return f_varint(field, 1 if value else 0)


def f_bytes(field: int, data: bytes) -> bytes:
    return tag(field, 2) + enc_varint(len(data)) + data


def f_msg(field: int, body: bytes) -> bytes:
    return f_bytes(field, body)


def f_str(field: int, s: str) -> bytes:
    return f_bytes(field, s.encode("utf-8"))


def f_fixed64(field: int, value: float) -> bytes:
    return tag(field, 1) + struct.pack("<d", value)


def skip_field(data: bytes, i: int, wire: int) -> int:
    if wire == 0:
        _, i = dec_varint(data, i)
        return i
    if wire == 1:
        return i + 8
    if wire == 2:
        n, i = dec_varint(data, i)
        return i + n
    if wire == 5:
        return i + 4
    raise ValueError(f"wire {wire}")


def parse_message(data: bytes) -> dict[int, list]:
    """field_number -> list of (wire, value) where value is int or bytes."""
    out: dict[int, list] = {}
    i = 0
    while i < len(data):
        t, i = dec_varint(data, i)
        field, wire = t >> 3, t & 7
        if wire == 0:
            v, i = dec_varint(data, i)
            out.setdefault(field, []).append((0, v))
        elif wire == 2:
            n, i = dec_varint(data, i)
            out.setdefault(field, []).append((2, data[i:i + n]))
            i += n
        elif wire == 1:
            out.setdefault(field, []).append((1, data[i:i + 8]))
            i += 8
        elif wire == 5:
            out.setdefault(field, []).append((5, data[i:i + 4]))
            i += 4
        else:
            i = skip_field(data, i, wire)
    return out


# --- remielle PlayerSave field numbers (pb.stable.zig) ---
# PlayerSave: basic=1 avatar=2 weapon=3 equip=4 buddy=5 hall=6 mctime=8 team=9 accessory=10
# EquipItemSave: uid=1 id=2 level=3 star=4 properties=5
# EquipProperty: key=1 base=2 add=3
# AvatarItemSave: id=1 level=2 exp=3 rank=4 talents=5 mindscape=6 fav=7 skills=8 skin=9
#                 weapon_uid=10 equipment_uids=11 awake_avail=12 awake_en=13 awake_id=14
#                 awake_mat=15 show_weapon=16

EQUIP_UID_BASE = 0x020000
WEAPON_UID_BASE = 0x010000

# property keys from rand_properties.zig
P = {
    "HP": (11103, 550, 112),
    "HP%": (11102, 750, 300),
    "ATK": (12103, 79, 19),
    "ATK%": (12102, 750, 300),
    "DEF": (13103, 46, 15),
    "DEF%": (13102, 1200, 480),
    "PEN": (23203, 0, 9),
    "CR": (20103, 600, 240),
    "CD": (21103, 1200, 480),
    "AP": (31203, 23, 9),
    "ER": (30502, 1500, None),
    "AM": (31402, 750, None),
    "Impact": (12202, 450, None),
    "PEN%": (23103, 600, None),
    # 元素伤 key 必须和客户端/服务端枚举一致（见 build_data.py STATS 的注释）
    "Phys": (31503, 750, None),
    "Fire": (31603, 750, None),
    "Ice": (31703, 750, None),
    "Elec": (31803, 750, None),
    "Ether": (31903, 750, None),
    "Wind": (32303, 750, None),
}


def encode_property(key: int, base: int, add: int) -> bytes:
    return f_varint(1, key) + f_varint(2, base) + f_varint(3, add)


def encode_equip_item(uid: int, item_id: int, level: int, star: int, props: list[tuple[int, int, int]]) -> bytes:
    body = f_varint(1, uid) + f_varint(2, item_id) + f_varint(3, level) + f_varint(4, star)
    for k, b, a in props:
        body += f_msg(5, encode_property(k, b, a))
    return body


def encode_avatar_item(
    avatar_id: int,
    level: int,
    rank: int,
    talents: int,
    skill_levels: list[int],
    weapon_uid: int,
    equipment_uids: list[int],
    skin_id: int = 0,
    awaken_level: int = AWAKEN_MAX,
    form_id: int = 0,
    favorite: bool = False,
) -> bytes:
    """awaken_level: 潜能激发层数 0..6（0=未激发）。

    协议字段：14 awake_id, 15 awake_material_count。
    remielle 侧 awake_material_counts 由 AvatarSpecialAwakenTemplateTb
    逐条累加得到（见 Properties.zig unlockAllAvatars），每层 +1。
    对没有 awaken 模板的角色（资源表仅 11 个角色有），仍写入层数但
    awake_id=0，客户端按可用层数显示。
    """
    awaken_level = max(0, min(AWAKEN_MAX, int(awaken_level or 0)))
    # 有 awaken 模板时 awake_id = avatar_id*100 + (层-1)，否则 0
    awake_id = (avatar_id * 100 + awaken_level - 1) if awaken_level > 0 else 0

    body = b""
    body += f_varint(1, avatar_id)
    body += f_varint(2, level)
    body += f_varint(3, 0)  # exp
    body += f_varint(4, rank)
    body += f_varint(5, talents)
    body += f_varint(6, 0)  # mindscape
    # ★ 收藏位（AvatarItemSave field 7）：游戏里点角色「收藏」就是这一位。
    #   以前这里写死 False —— 只要工具重编码过这个角色，游戏里的收藏就被清掉。
    body += f_bool(7, bool(favorite))
    for s in skill_levels:
        body += f_varint(8, s)
    body += f_varint(9, skin_id)
    body += f_varint(10, weapon_uid)
    for e in equipment_uids:
        body += f_varint(11, e)
    body += f_bool(12, awaken_level > 0)  # awake_available
    body += f_bool(13, awaken_level > 0)  # awake_enabled
    body += f_varint(14, awake_id)
    body += f_varint(15, awaken_level)    # awake_material_count = 已激发层数
    body += f_varint(16, 0)  # show_weapon
    body += f_varint(17, form_id)  # form_id（多形态角色的当前形态；0 = 本体）
    return body


def encode_weapon_item(uid: int, item_id: int, level: int, star: int, refine: int) -> bytes:
    return (
        f_varint(1, uid)
        + f_varint(2, item_id)
        + f_varint(3, level)
        + f_varint(4, star)
        + f_varint(5, refine)
    )


def _weapon_map_from_data_json() -> dict[int, int]:
    """专武映射优先取随包 data.json，不依赖对方 remielle 路径。"""
    try:
        data = json.loads((ROOT / "data.json").read_text(encoding="utf-8-sig"))
        out: dict[int, int] = {}
        for w in data.get("weapons") or []:
            aid = w.get("avatarId")
            wid = w.get("id")
            if aid and wid is not None:
                out[int(aid)] = int(wid)
        if out:
            return out
    except Exception:
        pass
    return {}


def _zon_text(name: str) -> str:
    """读 remielle 的 zon；读不到返回空串，不抛异常。"""
    base = Path(CFG.get("remielle") or DEFAULT_REMIELLE)
    path = base / "assets" / "filecfg" / name
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def load_weapon_avatar_map(zon_path: str | None = None) -> dict[int, int]:
    """avatar_id -> signature weapon item_id."""
    cached = _weapon_map_from_data_json()
    if cached:
        return cached
    if zon_path:
        try:
            text = Path(zon_path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
    else:
        text = _zon_text("WeaponTemplateTb.zon")
    if not text:
        return {}
    import re
    out: dict[int, int] = {}
    for ch in re.split(r"\n\s*\.\{", text):
        mid = re.search(r"\.item_id\s*=\s*(\d+)", ch)
        avid = re.search(r"\.avatar_id\s*=\s*(\d+)", ch)
        if mid and avid and int(avid.group(1)) != 0:
            out[int(avid.group(1))] = int(mid.group(1))
    return out


def _weapon_ids_from_data_json() -> list[int]:
    """武器 id 优先取随包 data.json，不依赖对方 remielle 路径。"""
    try:
        data = json.loads((ROOT / "data.json").read_text(encoding="utf-8"))
        ws = data.get("weapons") or []
        ids = [int(w["id"]) for w in ws if w.get("id") is not None]
        if ids:
            return ids
    except Exception:
        pass
    return []


def load_all_weapon_ids(zon_path: str | None = None) -> list[tuple[int, int]]:
    """[(storage_uid, item_id), ...]. 读不到 zon 时退回 data.json / 空列表，不抛异常。"""
    ids = _weapon_ids_from_data_json()
    if ids:
        return [(n, i) for n, i in enumerate(ids)]

    path = Path(zon_path or (Path(CFG.get("remielle") or DEFAULT_REMIELLE) / "assets" / "filecfg" / "WeaponTemplateTb.zon"))
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    import re
    seen = set()
    out = []
    for m in re.finditer(r"\.item_id\s*=\s*(\d+)", text):
        i = int(m.group(1))
        if i not in seen:
            seen.add(i)
            out.append(i)
    return [(n, i) for n, i in enumerate(out)]


def encode_basic(level: int, avatar_id: int) -> bytes:
    return (
        f_varint(1, level)
        + f_varint(2, avatar_id)
        + f_varint(3, avatar_id)
        + f_varint(4, 0)
        + f_varint(5, 0)
    )


# Woodpecker 4pc + Hormone Punk 2pc generic DPS kit
# slot mains: 1 HP, 2 ATK, 3 DEF, 4 CR, 5 ATK%, 6 ATK%
DEFAULT_4PC = 31000  # 啄木鸟
DEFAULT_2PC = 31400  # 激素朋克


def disc_for_slot(suit_id: int, slot: int, uid: int) -> tuple[bytes, int]:
    """Return (encoded EquipItemSave, protocol equip uid)."""
    item_id = suit_id + 40 + slot
    if slot == 1:
        main = (P["HP"][0], P["HP"][1], 1)
    elif slot == 2:
        main = (P["ATK"][0], P["ATK"][1], 1)
    elif slot == 3:
        main = (P["DEF"][0], P["DEF"][1], 1)
    elif slot == 4:
        main = (P["CR"][0], P["CR"][1], 1)
    elif slot == 5:
        main = (P["ATK%"][0], P["ATK%"][1], 1)
    else:
        main = (P["ATK%"][0], P["ATK%"][1], 1)
    subs = [
        (P["CD"][0], P["CD"][2], 4),
        (P["ATK%"][0], P["ATK%"][2], 4),
        (P["ATK"][0], P["ATK"][2], 3),
        (P["CR"][0], P["CR"][2], 3),
    ]
    # don't duplicate main as sub if same key
    props = [main] + [s for s in subs if s[0] != main[0]]
    while len(props) < 5:
        props.append((0, 0, 0))
    props = props[:5]
    proto_uid = EQUIP_UID_BASE + uid
    return encode_equip_item(uid, item_id, 15, 5, props), proto_uid


def _agents_from_data_json() -> list[int]:
    try:
        data = json.loads((ROOT / "data.json").read_text(encoding="utf-8-sig"))
        ids = [int(a["id"]) for a in (data.get("agents") or []) if a.get("id") is not None]
        if ids:
            return ids
    except Exception:
        pass
    return []


def load_agents(path: Path) -> list[int]:
    cached = _agents_from_data_json()
    if cached:
        return cached
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    import re
    ids = []
    for m in re.finditer(r"\.id\s*=\s*(\d+)", text):
        i = int(m.group(1))
        if 1000 <= i < 2000 and i % 10 == 1:
            ids.append(i)
    # unique keep order
    seen = set()
    out = []
    for i in ids:
        if i not in seen:
            seen.add(i)
            out.append(i)
    return out


def merge_into_save(raw: bytes, agents: list[int], fill_discs: bool, reset_avatars: bool) -> bytes:
    parsed = parse_message(raw) if raw else {}

    # keep unknown top-level fields as raw
    preserved = b""
    for field, entries in parsed.items():
        if field in (1, 2, 3, 4, 6):  # basic, avatar, weapon, equip, hall — we rewrite some
            if field == 1 and not reset_avatars:
                for wire, v in entries:
                    preserved += tag(field, wire) + (enc_varint(v) if wire == 0 else enc_varint(len(v)) + v)
            if field == 3:  # keep weapons as-is if present
                for wire, v in entries:
                    preserved += tag(field, wire) + (enc_varint(v) if wire == 0 else enc_varint(len(v)) + v)
            if field == 6:  # hall
                for wire, v in entries:
                    preserved += tag(field, wire) + (enc_varint(v) if wire == 0 else enc_varint(len(v)) + v)
            continue
        for wire, v in entries:
            preserved += tag(field, wire) + (enc_varint(v) if wire == 0 else enc_varint(len(v)) + v)

    # basic
    if 1 not in parsed or reset_avatars:
        preserved = f_msg(1, encode_basic(60, agents[0] if agents else 1011)) + preserved
    elif 1 in parsed:
        pass  # already preserved above when not reset

    # weapons: rebuild full bag from template on reset, else keep existing
    weapon_ids = []
    weapon_by_avatar: dict[int, int] = {}
    weapon_by_avatar = load_weapon_avatar_map()
    if reset_avatars:
        weapon_ids = load_all_weapon_ids()
    elif 3 in parsed:
        wbody = parsed[3][0][1]
        wmsg = parse_message(wbody)
        for wire, item in wmsg.get(1, []):
            im = parse_message(item)
            uid = im.get(1, [(0, 0)])[0][1]
            wid = im.get(2, [(0, 0)])[0][1]
            weapon_ids.append((uid, wid))

    def weapon_uid_for(agent_id: int) -> int:
        """Prefer this agent's signature weapon (protocol uid 0x010000+index)."""
        WEAPON_UID_BASE = 0x010000
        if agent_id in weapon_by_avatar:
            want = weapon_by_avatar[agent_id]
            for uid, wid in weapon_ids:
                if wid == want:
                    return WEAPON_UID_BASE + uid
        return (WEAPON_UID_BASE + weapon_ids[0][0]) if weapon_ids else 0


    # equip items
    equip_items: list[bytes] = []
    next_uid = 0
    if 4 in parsed and not reset_avatars:
        ebody = parsed[4][0][1]
        emsg = parse_message(ebody)
        for wire, item in emsg.get(1, []):
            equip_items.append(item)
            im = parse_message(item)
            u = im.get(1, [(0, 0)])[0][1]
            if u >= next_uid:
                next_uid = u + 1

    avatar_equip_map: dict[int, list[int]] = {}

    if fill_discs:
        for agent in agents:
            slots = []
            for slot in range(1, 7):
                suit = DEFAULT_4PC if slot <= 4 else DEFAULT_2PC
                body, proto = disc_for_slot(suit, slot, next_uid)
                equip_items.append(body)
                slots.append(proto)
                next_uid += 1
            avatar_equip_map[agent] = slots

    # avatars
    avatar_bodies = []
    existing_avatars = {}
    if 2 in parsed and not reset_avatars:
        abody = parsed[2][0][1]
        amsg = parse_message(abody)
        for wire, item in amsg.get(1, []):
            im = parse_message(item)
            aid = im.get(1, [(0, 0)])[0][1]
            existing_avatars[aid] = item

    # Avatar.Skill.count = 7; core_skill max=7, others max=12
    default_skills = [12, 12, 12, 12, 12, 7, 12]
    for aid in agents or list(existing_avatars):
        if aid in existing_avatars and not reset_avatars and not fill_discs:
            avatar_bodies.append(existing_avatars[aid])
            continue
        if aid in existing_avatars and not reset_avatars and fill_discs:
            # rebuild with new equip uids, keep rest
            im = parse_message(existing_avatars[aid])
            def g(n, d=0):
                vals = im.get(n, [])
                return vals[0][1] if vals else d
            skills_raw = [v for (_w, v) in im.get(8, [])]
            skills = (skills_raw + default_skills)[:7]
            eq = avatar_equip_map.get(aid, [0] * 6)
            avatar_bodies.append(encode_avatar_item(
                avatar_id=aid,
                level=g(2, 60),
                rank=g(4, 6),
                talents=g(5, 6),
                skill_levels=skills,
                weapon_uid=g(10, 0) or weapon_uid_for(aid),
                equipment_uids=eq,
                skin_id=g(9, 0),
                favorite=bool(g(7, 0)),
            ))
            continue
        # fresh maxed avatar
        wuid = 0
        for wu, _wid in weapon_ids:
            wuid = wu
            break
        avatar_bodies.append(encode_avatar_item(
            avatar_id=aid,
            level=60,
            rank=6,
            talents=6,
            skill_levels=default_skills,
            weapon_uid=weapon_uid_for(aid),
            equipment_uids=avatar_equip_map.get(aid, [0] * 6),
        ))

    out = b""
    # order roughly matching schema: basic avatar weapon equip ...
    # rebuild cleanly
    parts = []
    if 1 in parsed and not reset_avatars:
        parts.append(f_msg(1, parsed[1][0][1]))
    else:
        parts.append(f_msg(1, encode_basic(60, agents[0] if agents else 1011)))
    parts.append(f_msg(2, b"".join(f_msg(1, b) for b in avatar_bodies)))
    if reset_avatars and weapon_ids:
        wbody = b"".join(
            f_msg(1, encode_weapon_item(uid, wid, 60, 5, 5))
            for uid, wid in weapon_ids
        )
        parts.append(f_msg(3, wbody))
    elif 3 in parsed:
        parts.append(f_msg(3, parsed[3][0][1]))
    if equip_items:
        parts.append(f_msg(4, b"".join(f_msg(1, b) for b in equip_items)))
    # copy remaining fields (buddy, hall, mctime, team, accessory) from original
    for field in (5, 6, 8, 9, 10):
        if field in parsed:
            for wire, v in parsed[field]:
                parts.append(tag(field, wire) + (enc_varint(v) if wire == 0 else enc_varint(len(v)) + v))
    return b"".join(parts)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--uid", type=int, default=666)
    ap.add_argument("--root", default=DEFAULT_SAVE_DIR)
    ap.add_argument("--avatars-zon", default=DEFAULT_AVATARS)
    ap.add_argument("--fill-discs", action="store_true", help="为每个角色生成 4+2 盘子并挂上")
    ap.add_argument("--reset-avatars", action="store_true", help="用当前资源重建满配角色列表")
    ap.add_argument("--backup", action="store_true", default=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    root = Path(args.root)
    path = root / f"USD_{args.uid}.bin"
    agents = load_agents(Path(args.avatars_zon))
    print(f"agents from resources: {len(agents)}")

    raw = path.read_bytes() if path.exists() else b""
    print(f"existing save: {path} {len(raw)} bytes")

    new = merge_into_save(raw, agents, fill_discs=args.fill_discs, reset_avatars=args.reset_avatars)
    print(f"new save: {len(new)} bytes")

    if args.dry_run:
        print("dry-run, not writing")
        return

    if args.backup and path.exists():
        bak = path.with_suffix(".bin.bak")
        bak.write_bytes(raw)
        print(f"backup -> {bak}")

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(new)
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
