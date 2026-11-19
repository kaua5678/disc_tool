"""Replace an agent's slot-5/6 discs with 法厄同之歌 (33000); slot6 main = 异常掌控(31402)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gen_usd import (  # noqa: E402
    EQUIP_UID_BASE,
    encode_equip_item,
    f_msg,
    f_varint,
    parse_message,
    tag,
    enc_varint,
)
from gear_io import parse_message as pm, unpack_u32_list  # noqa: E402

PH = 33000          # 法厄同之歌
AM_KEY = 31402      # 异常掌控
AM_BASE = 750


def set_slots56(
    src: bytes,
    agent_id: int,
    suit_id: int = PH,
    slot6_main_key: int = AM_KEY,
    slot6_main_base: int = AM_BASE,
) -> tuple[bytes, dict]:
    msg = parse_message(src)

    # 盘子池：协议 uid -> raw
    pool: dict[int, bytes] = {}
    if 4 in msg:
        for _w, item in parse_message(msg[4][0][1]).get(1, []):
            im = parse_message(item)
            v = im.get(1, [(0, 0)])[0][1]
            if isinstance(v, int):
                pool[EQUIP_UID_BASE + v] = item

    avatars: list[tuple[int, bytes]] = []
    target_uids: list[int] = []
    if 2 in msg:
        for _w, item in parse_message(msg[2][0][1]).get(1, []):
            im = parse_message(item)
            v = im.get(1, [(0, 0)])[0][1]
            if isinstance(v, int):
                avatars.append((v, item))
                if v == agent_id:
                    target_uids = unpack_u32_list(im.get(11, []))
    while len(target_uids) < 6:
        target_uids.append(0)

    changed: list[str] = []
    next_euid = (max(pool) - EQUIP_UID_BASE + 1) if pool else 0

    for slot_no in (5, 6):
        idx = slot_no - 1
        old = target_uids[idx]
        # 取旧盘子的副词条（若有）保留
        subs: list[tuple[int, int, int]] = []
        if old and old in pool:
            eim = parse_message(pool[old])
            props = []
            for _w2, pv in eim.get(5, []):
                pim = parse_message(pv)
                props.append((
                    int(pim.get(1, [(0, 0)])[0][1]),
                    int(pim.get(2, [(0, 0)])[0][1]),
                    int(pim.get(3, [(0, 0)])[0][1]),
                ))
            # 第一个是主词条，其余是副词条
            subs = props[1:]

        if slot_no == 6:
            main_prop = (slot6_main_key, slot6_main_base, 1)
        else:
            # 5 号位：保留原主词条；没有就用攻击%
            mk, mb = 12102, 750
            if old and old in pool:
                eim = parse_message(pool[old])
                f5 = eim.get(5, [])
                if f5:
                    pim = parse_message(f5[0][1])
                    mk = int(pim.get(1, [(0, 0)])[0][1])
                    mb = int(pim.get(2, [(0, 0)])[0][1])
            main_prop = (mk, mb, 1)

        all_props = [main_prop] + subs
        while len(all_props) < 5:
            all_props.append((0, 0, 0))
        all_props = all_props[:5]

        new_item = encode_equip_item(
            next_euid,
            suit_id + 40 + slot_no,   # 法厄同 slot5 = 33045, slot6 = 33046
            15, 5, all_props,
        )
        pool[EQUIP_UID_BASE + next_euid] = new_item
        target_uids[idx] = EQUIP_UID_BASE + next_euid
        changed.append(f"slot{slot_no}: uid{next_euid} id={suit_id + 40 + slot_no}")
        next_euid += 1

    # 回写 avatar 的 field11
    for i, (aid, it) in enumerate(avatars):
        if aid != agent_id:
            continue
        im = parse_message(it)
        body = b""
        for fnum in sorted(im):
            if fnum == 11:
                for u in target_uids:
                    body += f_varint(11, u if u else 0)
                continue
            for w2, v2 in im[fnum]:
                if w2 == 0:
                    body += f_varint(fnum, int(v2))
                else:
                    body += tag(fnum, w2) + enc_varint(len(v2)) + v2
        avatars[i] = (aid, body)

    wbody = msg[3][0][1] if 3 in msg else b""
    ebody = b"".join(f_msg(1, pool[u]) for u in sorted(pool))
    out = (
        f_msg(2, b"".join(f_msg(1, b) for _a, b in avatars))
        + f_msg(3, wbody)
        + f_msg(4, ebody)
    )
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
    return out, {"agent": agent_id, "changed": changed}


def main() -> None:
    src_p, dst_p = Path(sys.argv[1]), Path(sys.argv[2])
    agent_id = int(sys.argv[3])
    suit_id = int(sys.argv[4]) if len(sys.argv) > 4 else PH
    src = src_p.read_bytes()
    out, info = set_slots56(src, agent_id, suit_id=suit_id)
    dst_p.write_bytes(out)
    print(json.dumps(info, ensure_ascii=False))
    print(f"{src_p} ({len(src)}) -> {dst_p} ({len(out)})")


if __name__ == "__main__":
    main()
