"""Append agents+weapons to a USD_*.bin while preserving everything else byte-for-byte."""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gen_usd import (  # noqa: E402
    AWAKEN_MAX,
    DEFAULT_AVATARS,
    EQUIP_UID_BASE,
    WEAPON_UID_BASE,
    encode_avatar_item,
    encode_weapon_item,
    f_msg,
    f_varint,
    load_agents,
    load_weapon_avatar_map,
    parse_message,
    tag,
    enc_varint,
)
from gear_io import awaken_for  # noqa: E402


def add_agents(
    src: bytes,
    agent_ids: list[int],
    weapon_refine: int = 1,
    agent_rank: int = 1,
    talents: int = 0,
    level: int = 60,
    awaken_level: int | None = None,
) -> tuple[bytes, dict]:
    """Append agents and their signature weapons. Everything else preserved."""
    msg = parse_message(src)

    # existing avatar ids & weapon (uid,id)
    have: set[int] = set()
    if 2 in msg:
        for _w, item in parse_message(msg[2][0][1]).get(1, []):
            im = parse_message(item)
            v = im.get(1, [(0, 0)])[0][1]
            if isinstance(v, int):
                have.add(v)
    bag: dict[int, int] = {}
    if 3 in msg:
        for _w, item in parse_message(msg[3][0][1]).get(1, []):
            im = parse_message(item)
            uid = im.get(1, [(0, 0)])[0][1]
            wid = im.get(2, [(0, 0)])[0][1]
            if isinstance(uid, int) and isinstance(wid, int):
                bag[uid] = wid

    sig = load_weapon_avatar_map()
    all_ids = load_agents(Path(DEFAULT_AVATARS))
    targets = [i for i in agent_ids if i in all_ids and i not in have]

    # ensure signature weapons exist in bag (refine=weapon_refine)
    add_weapons: list[tuple[int, int]] = []
    next_uid = (max(bag) + 1) if bag else 0
    for aid in targets:
        witem = sig.get(aid)
        if witem is None:
            continue
        if witem in bag.values():
            continue
        bag[next_uid] = witem
        add_weapons.append((next_uid, witem))
        next_uid += 1

    # build weapon->uid map for equipping
    wid_to_uid: dict[int, int] = {}
    for u, w in bag.items():
        wid_to_uid.setdefault(w, u)

    default_skills = [12, 12, 12, 12, 12, 7, 12]
    new_avatars = []
    for aid in targets:
        witem = sig.get(aid)
        wuid = (WEAPON_UID_BASE + wid_to_uid[witem]) if (witem and witem in wid_to_uid) else 0
        # 潜能激发：指定值优先；否则仅对有模板的角色给满层
        awk = awaken_level if awaken_level is not None else awaken_for(aid, None)
        new_avatars.append(encode_avatar_item(
            avatar_id=aid,
            level=level,
            rank=agent_rank,
            talents=talents,
            skill_levels=default_skills,
            weapon_uid=wuid,
            equipment_uids=[0] * 6,
            awaken_level=awk,
        ))

    # append into field 2 / 3 without touching other bytes
    out = src
    if new_avatars:
        # insert just before end is wrong for length-delimited; rebuild only 2 and 3
        av_body = msg[2][0][1] if 2 in msg else b""
        av_body += b"".join(f_msg(1, b) for b in new_avatars)
        new2 = f_msg(2, av_body)
        if 2 in msg:
            # replace existing field 2 occurrence
            old2 = tag(2, 2) + enc_varint(len(msg[2][0][1])) + msg[2][0][1]
            out = out.replace(old2, new2, 1)
        else:
            out += new2
    if add_weapons:
        msg2 = parse_message(out)
        w_body = msg2[3][0][1] if 3 in msg2 else b""
        w_body += b"".join(
            f_msg(1, encode_weapon_item(u, w, level, 5, weapon_refine))
            for u, w in add_weapons
        )
        new3 = f_msg(3, w_body)
        if 3 in msg2:
            old3 = tag(3, 2) + enc_varint(len(msg2[3][0][1])) + msg2[3][0][1]
            out = out.replace(old3, new3, 1)
        else:
            out += new3

    # refresh refine for the newly added weapons (they were added with refine already)
    info = {
        "addedAgents": targets,
        "addedWeapons": [w for _u, w in add_weapons],
        "refine": weapon_refine,
        "rank": agent_rank,
        "talents": talents,
        "awaken": awaken_level,
    }
    return out, info


def main() -> None:
    src_p = Path(sys.argv[1])
    dst_p = Path(sys.argv[2])
    ids = [int(x) for x in sys.argv[3].split(",")] if len(sys.argv) > 3 else [1631, 1641]
    refine = int(sys.argv[4]) if len(sys.argv) > 4 else 1
    src = src_p.read_bytes()
    out, info = add_agents(src, ids, weapon_refine=refine, agent_rank=1, talents=0)
    dst_p.write_bytes(out)
    print(json.dumps(info, ensure_ascii=False))
    print(f"{src_p} ({len(src)}) -> {dst_p} ({len(out)})")


if __name__ == "__main__":
    main()
