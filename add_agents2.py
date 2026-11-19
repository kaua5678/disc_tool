"""Add agents to a USD_*.bin; optionally clone another agent's disc set onto one.

用法:
  python add_agents2.py <src.bin> <dst.bin> <ids> [refine] --clone-discs <from_id> --to <to_id>
例:
  python add_agents2.py A.bin B.bin 1631,1641 1 --clone-discs 1171 --to 1641
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gen_usd import (  # noqa: E402
    DEFAULT_AVATARS,
    EQUIP_UID_BASE,
    WEAPON_UID_BASE,
    encode_avatar_item,
    encode_equip_item,
    encode_weapon_item,
    f_msg,
    f_varint,
    load_agents,
    load_weapon_avatar_map,
    parse_message,
    tag,
    enc_varint,
)
from gear_io import awaken_for, unpack_u32_list  # noqa: E402


def add_agents(
    src: bytes,
    agent_ids: list[int],
    weapon_refine: int = 1,
    agent_rank: int = 1,
    talents: int = 0,
    level: int = 60,
    clone_from: int | None = None,
    clone_to: int | None = None,
) -> tuple[bytes, dict]:
    msg = parse_message(src)

    # 已有角色
    have: set[int] = set()
    avatar_items: list[tuple[int, bytes]] = []   # (aid, raw bytes)
    if 2 in msg:
        for _w, item in parse_message(msg[2][0][1]).get(1, []):
            im = parse_message(item)
            v = im.get(1, [(0, 0)])[0][1]
            if isinstance(v, int):
                have.add(v)
                avatar_items.append((v, item))

    # 武器包
    bag: dict[int, int] = {}
    weapon_items: list[bytes] = []
    if 3 in msg:
        for _w, item in parse_message(msg[3][0][1]).get(1, []):
            im = parse_message(item)
            uid = im.get(1, [(0, 0)])[0][1]
            wid = im.get(2, [(0, 0)])[0][1]
            if isinstance(uid, int) and isinstance(wid, int):
                bag[uid] = wid
                weapon_items.append(item)

    # 盘子池：协议 uid(0x20000 + 存储uid) -> raw bytes（与 avatar 的 field11 对齐）
    equip_items: dict[int, bytes] = {}
    if 4 in msg:
        for _w, item in parse_message(msg[4][0][1]).get(1, []):
            im = parse_message(item)
            v = im.get(1, [(0, 0)])[0][1]
            if isinstance(v, int):
                equip_items[EQUIP_UID_BASE + v] = item

    sig = load_weapon_avatar_map()
    all_ids = load_agents(Path(DEFAULT_AVATARS))
    targets = [i for i in agent_ids if i in all_ids and i not in have]

    # 1) 补专武
    add_weapons: list[tuple[int, int]] = []
    next_uid = (max(bag) + 1) if bag else 0
    for aid in targets:
        witem = sig.get(aid)
        if witem is None or witem in bag.values():
            continue
        bag[next_uid] = witem
        add_weapons.append((next_uid, witem))
        weapon_items.append(
            encode_weapon_item(next_uid, witem, level, 5, weapon_refine)
        )
        next_uid += 1

    wid_to_uid: dict[int, int] = {}
    for u, w in bag.items():
        wid_to_uid.setdefault(w, u)

    default_skills = [12, 12, 12, 12, 12, 7, 12]

    # 2) 克隆盘子（复制一套新的，不动原主人的）
    cloned_uids: list[int] = []
    clone_src_uids: list[int] = []
    if clone_from is not None and clone_to is not None:
        src_avatar = next((it for aid, it in avatar_items if aid == clone_from), None)
        if src_avatar is not None:
            im = parse_message(src_avatar)
            clone_src_uids = unpack_u32_list(im.get(11, []))
        # 新存储 uid 起点
        next_euid = (max(equip_items) - EQUIP_UID_BASE + 1) if equip_items else 0
        # 找 clone_to 的 avatar item（若已存在则更新，否则后面新建时会用）
        for suid in clone_src_uids:
            if suid == 0 or suid not in equip_items:
                cloned_uids.append(0)
                continue
            raw = equip_items[suid]
            # 改 uid 字段为新的
            eim = parse_message(raw)
            new_eid = next_euid
            # 重建：替换 field 1
            body = f_varint(1, new_eid)
            for fnum in sorted(eim):
                if fnum == 1:
                    continue
                for w2, v2 in eim[fnum]:
                    if w2 == 0:
                        body += f_varint(fnum, int(v2))
                    else:
                        body += tag(fnum, w2) + enc_varint(len(v2)) + v2
            equip_items[EQUIP_UID_BASE + new_eid] = body
            cloned_uids.append(EQUIP_UID_BASE + new_eid)
            next_euid += 1
        while len(cloned_uids) < 6:
            cloned_uids.append(0)

    # 3) 新角色
    new_avatars: list[tuple[int, bytes]] = []
    for aid in targets:
        witem = sig.get(aid)
        wuid = (WEAPON_UID_BASE + wid_to_uid[witem]) if (witem and witem in wid_to_uid) else 0
        equids = cloned_uids if (clone_to is not None and aid == clone_to) else [0] * 6
        awk = awaken_for(aid, None)
        new_avatars.append((aid, encode_avatar_item(
            avatar_id=aid,
            level=level,
            rank=agent_rank,
            talents=talents,
            skill_levels=default_skills,
            weapon_uid=wuid,
            equipment_uids=[u if u else 0 for u in equids],
            awaken_level=awk,
        )))

    # 4) 若 clone_to 已存在，改它的装备 uid
    if clone_to is not None and clone_to in have and cloned_uids:
        for idx, (aid, it) in enumerate(avatar_items):
            if aid != clone_to:
                continue
            im = parse_message(it)
            body = b""
            for fnum in sorted(im):
                if fnum == 11:
                    for u in cloned_uids:
                        body += f_varint(11, u if u else 0)
                    continue
                for w2, v2 in im[fnum]:
                    if w2 == 0:
                        body += f_varint(fnum, int(v2))
                    else:
                        body += tag(fnum, w2) + enc_varint(len(v2)) + v2
            avatar_items[idx] = (aid, body)

    # 组装
    all_avatar_bodies = [it for _a, it in avatar_items] + [it for _a, it in new_avatars]
    wbody = b"".join(f_msg(1, b) for b in weapon_items)
    ebody = b"".join(f_msg(1, equip_items[u]) for u in sorted(equip_items))

    out = (
        f_msg(2, b"".join(f_msg(1, b) for b in all_avatar_bodies))
        + f_msg(3, wbody)
        + f_msg(4, ebody)
    )
    # 保留原档其它顶层字段（1 basic, 6 hall, 8 mctime, 5 buddy, 9 team, 10 accessory）
    for fnum in sorted(msg):
        if fnum in (2, 3, 4):
            continue
        for w, v in msg[fnum]:
            if w == 2:
                out += tag(fnum, 2) + enc_varint(len(v)) + v
            elif w == 0:
                out += tag(fnum, 0) + enc_varint(int(v))
            else:
                out += tag(fnum, w) + v
    # 顺序：basic 放最前更好，但 remielle 不要求顺序；保持 2,3,4 + 其余
    return out, {
        "addedAgents": targets,
        "addedWeapons": [w for _u, w in add_weapons],
        "refine": weapon_refine,
        "rank": agent_rank,
        "talents": talents,
        "cloneFrom": clone_from,
        "cloneTo": clone_to,
        "clonedDiscs": [u for u in cloned_uids if u],
    }


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    kv = {}
    it = iter(sys.argv[1:])
    for a in it:
        if a == "--clone-discs":
            kv["clone_from"] = int(next(it))
        elif a == "--to":
            kv["clone_to"] = int(next(it))
    src_p, dst_p = Path(args[0]), Path(args[1])
    ids = [int(x) for x in args[2].split(",")]
    refine = int(args[3]) if len(args) > 3 else 1
    src = src_p.read_bytes()
    out, info = add_agents(
        src, ids, weapon_refine=refine, agent_rank=1, talents=0,
        clone_from=kv.get("clone_from"), clone_to=kv.get("clone_to"),
    )
    dst_p.write_bytes(out)
    print(json.dumps(info, ensure_ascii=False))
    print(f"{src_p} ({len(src)}) -> {dst_p} ({len(out)})")


if __name__ == "__main__":
    main()
