# -*- coding: utf-8 -*-
"""skin_test.py —— 皮肤（装扮）读写回归（2026-11-23 用户：「一键解锁所有皮肤」）。

## 这个文件守的是什么

老端（remielle legacy）存档里跟皮肤有关的**只有两处**：
  - `AvatarItemSave.skin_id`（protobuf field 9）= 这个角色**当前穿着**哪一套；
  - `BasicSave.control_guise_avatar_skin_id`（field 10）= 大世界控制角色穿的那套。
**没有「已解锁皮肤列表」**这种东西 —— 服务端 `avatarSkinDress` 里就一句
`// TODO: check if it's unlocked.`，根本不校验。所以「解锁全部皮肤」= 给每个角色穿上。

锁三件事：
  1. `load_gear()` 必须把 skin_id 读出来，`build_bin_from_gear()` 必须原样写回 ——
     以前 builder 没传 skin_id，**只要在工具里动过这个角色，游戏里的皮肤就被抹成 0**（真 bug）；
  2. data.json 里有皮肤表（id + avatarId），且每个 id 都属于对的那个角色；
  3. 一键换肤不会串角色（不会把 A 的皮肤塞给 B），没有皮肤的角色保持 0。

用法：python skin_test.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, OSError):
    pass

import gear_io  # noqa: E402
from gen_usd import enc_varint, f_msg, f_varint, parse_message, tag  # noqa: E402

results: list[tuple[str, bool, str]] = []


def ok(name: str, cond: bool, extra: str = "") -> None:
    results.append((name, bool(cond), extra))


def _with_skin(raw: bytes, skin_id: int) -> bytes:
    """把 raw 里**所有**角色的 field 9 改成 skin_id，返回新档（不动别的字段）。"""
    msg = parse_message(raw)
    bodies = []
    for _w, item in parse_message(msg[2][0][1])[1]:
        im = parse_message(item)
        new = bytearray()
        for field in sorted(im):
            for wire, v in im[field]:
                if field == 9:
                    new += f_varint(9, skin_id)
                else:
                    new += tag(field, wire) + (
                        enc_varint(v) if wire == 0 else enc_varint(len(v)) + v)
        bodies.append(bytes(new))
    ordered = [f_msg(1, msg[1][0][1]),
               f_msg(2, b"".join(f_msg(1, b) for b in bodies))]
    for field in (3, 4, 5, 6, 8, 9, 10):
        if field in msg:
            for wire, v in msg[field]:
                ordered.append(tag(field, wire) + (
                    enc_varint(v) if wire == 0 else enc_varint(len(v)) + v))
    return b"".join(ordered)


def _skins(body: bytes, n: int = 1) -> list[int]:
    msg = parse_message(body)
    out = []
    for _w, item in parse_message(msg[2][0][1])[1][:n]:
        out.append(parse_message(item).get(9, [(0, 0)])[0][1])
    return out


def main() -> int:
    # 用生成档当基准（不碰玩家真实存档）
    sys.path.insert(0, str(ROOT))
    from gen_usd import DEFAULT_AVATARS, load_agents, merge_into_save
    agents = load_agents(Path(DEFAULT_AVATARS))
    base = merge_into_save(b"", agents, fill_discs=False, reset_avatars=True)

    # ---- 1) 空皮肤档：读出来是 0，写回去还是 0 ----
    g0 = gear_io.load_gear(raw=base)
    ok("load_gear 读得到 skin 字段", all("skin" in a for a in g0["agents"]))
    ok("默认档全员 skin=0", all(int(a.get("skin") or 0) == 0 for a in g0["agents"]))
    ok("skin=0 的档重建后仍然是 0", set(_skins(gear_io.build_bin_from_gear(g0), 5)) == {0})

    # ---- 2) ★ 核心：带皮肤的档，改角色后皮肤不能被抹 ----
    patched = _with_skin(base, 3110110)
    g1 = gear_io.load_gear(raw=patched)
    ok("★ load_gear 把 skin_id 读出来了", int(g1["agents"][0].get("skin") or 0) == 3110110,
       str(g1["agents"][0].get("skin")))

    g1["changedIds"] = [g1["agents"][0]["id"]]
    out1 = gear_io.build_bin_from_gear(g1)
    ok("★ 改过这个角色之后，皮肤仍然在（以前会被抹成 0）",
       _skins(out1)[0] == 3110110, str(_skins(out1)[0]))

    g1b = gear_io.load_gear(raw=patched)
    g1b["changedIds"] = []
    ok("没改动的角色走原字节，皮肤当然还在", _skins(gear_io.build_bin_from_gear(g1b))[0] == 3110110)

    # ---- 3) 一键换肤：按 data.json 给每个角色挑自己的皮肤 ----
    data = json.loads((ROOT / "data.json").read_text(encoding="utf-8"))
    skins = data.get("skins") or []
    ok("data.json 有皮肤表", len(skins) > 100, f"{len(skins)} 条")
    ok("皮肤表每条都有 id + avatarId", all("id" in s and "avatarId" in s for s in skins))

    by_avatar: dict[int, list[int]] = {}
    for s in skins:
        by_avatar.setdefault(int(s["avatarId"]), []).append(int(s["id"]))

    g2 = gear_io.load_gear(raw=base)
    changed = 0
    for a in g2["agents"]:
        lst = sorted(by_avatar.get(int(a["id"])) or [])
        if lst:
            a["skin"] = lst[0]
            changed += 1
    g2["changedIds"] = [a["id"] for a in g2["agents"] if a.get("skin")]
    out2 = gear_io.build_bin_from_gear(g2)
    g3 = gear_io.load_gear(raw=out2)

    ok("一键换肤：该换的角色都换了", changed > 10, f"{changed} 个")
    ok("一键换肤：读回来都还在",
       sum(1 for a in g3["agents"] if int(a.get("skin") or 0)) == changed)
    bad = [(a["id"], a.get("skin")) for a in g3["agents"]
           if a.get("skin") and int(a["skin"]) not in by_avatar.get(int(a["id"]), [])]
    ok("★ 没有串角色（每个角色的皮肤都属于它自己）", not bad, str(bad[:3]))
    ok("没有皮肤的角色保持 0",
       all(int(a.get("skin") or 0) == 0 for a in g3["agents"]
           if int(a["id"]) not in by_avatar))

    # ---- 3b) 多皮肤角色：每套 id 都合法、都能写进去并被读回 ----
    multi = {av: sorted(ids) for av, ids in by_avatar.items() if len(ids) > 1}
    ok("资源表里有多套装扮的角色", len(multi) >= 20, f"{len(multi)} 个")
    ok("变体号 = id 末位，且每个角色都从 0 开始连续",
       all([int(str(i)[-1]) for i in ids] == list(range(len(ids)))
           for ids in by_avatar.values()))

    # 挑一个 3 套以上的角色，逐套写进去读回
    av3 = next(av for av, ids in multi.items() if len(ids) >= 3 and av >= 1000)
    ok(f"（用例）角色 {av3} 有 {len(multi[av3])} 套", len(multi[av3]) >= 3)
    all_ok = True
    for sid in multi[av3]:
        g4 = gear_io.load_gear(raw=base)
        target = next(x for x in g4["agents"] if int(x["id"]) == av3)
        target["skin"] = sid
        g4["changedIds"] = [av3]
        back = gear_io.load_gear(raw=gear_io.build_bin_from_gear(g4))
        got = next(int(x.get("skin") or 0) for x in back["agents"] if int(x["id"]) == av3)
        if got != sid:
            all_ok = False
    ok("★ 多套角色的每一套都能写进去、读回来一致（换装扮不丢）", all_ok)

    # 换成另一套（不是第一套）也不能被改回第一套
    g5 = gear_io.load_gear(raw=base)
    t5 = next(x for x in g5["agents"] if int(x["id"]) == av3)
    t5["skin"] = multi[av3][-1]
    g5["changedIds"] = [av3]
    back5 = gear_io.load_gear(raw=gear_io.build_bin_from_gear(g5))
    ok("★ 选非首套装扮不会被悄悄改回首套",
       next(int(x.get("skin") or 0) for x in back5["agents"] if int(x["id"]) == av3) == multi[av3][-1])

    # ---- 3c) form_id（field 17）也要保真（多形态角色） ----
    from gen_usd import f_varint as _fv, f_msg as _fm, tag as _tag, enc_varint as _ev, parse_message as _pm
    def _set_field(raw, field, value):
        msg = _pm(raw)
        bodies = []
        for _w, item in _pm(msg[2][0][1])[1]:
            im = _pm(item)
            new = bytearray()
            for f2 in sorted(im):
                for wire, v in im[f2]:
                    if f2 == field:
                        new += _fv(field, value)
                    else:
                        new += _tag(f2, wire) + (_ev(v) if wire == 0 else _ev(len(v)) + v)
            bodies.append(bytes(new))
        ordered = [_fm(1, msg[1][0][1]),
                   _fm(2, b"".join(_fm(1, b) for b in bodies))]
        for f3 in (3, 4, 5, 6, 8, 9, 10):
            if f3 in msg:
                for wire, v in msg[f3]:
                    ordered.append(_tag(f3, wire) + (_ev(v) if wire == 0 else _ev(len(v)) + v))
        return b"".join(ordered)

    # 造一份 form_id=1582 的档，走一遍改角色流程，确认 form 不丢
    patched_form = _set_field(base, 17, 1582)
    gf = gear_io.load_gear(raw=patched_form)
    ok("load_gear 读得到 form（field 17）", int(gf["agents"][0].get("form") or 0) == 1582,
       str(gf["agents"][0].get("form")))
    gf["changedIds"] = [gf["agents"][0]["id"]]
    out_f = gear_io.build_bin_from_gear(gf)
    fm0 = _pm(_pm(_pm(out_f)[2][0][1])[1][0][1])
    ok("★ 改过角色之后 form_id 仍然在（不会被抹成 0）",
       fm0.get(17, [(0, 0)])[0][1] == 1582, str(fm0.get(17)))

    # ---- 4) 写盘不破坏其它数据 ----
    ok("角色数不变", len(g3["agents"]) == len(g0["agents"]))
    ok("武器数不变", len(g3["weapons"]) == len(g0["weapons"]))
    d0 = sum(1 for a in g0["agents"] for x in a["discs"] if x)
    d3 = sum(1 for a in g3["agents"] for x in a["discs"] if x)
    ok("盘位占用不变", d0 == d3, f"{d0} -> {d3}")
    v = gear_io.verify_bin(out2)
    ok("verify_bin 通过", bool(v.get("ok")), str(v.get("problems") or "")[:80])

    # ---- 5) 结构：build 之后 field 9 仍然只有一份（没被重复写） ----
    msg = parse_message(out2)
    one = parse_message(parse_message(msg[2][0][1])[1][0][1])
    ok("field 9 只出现一次（不写重复字段）", len(one.get(9, [])) == 1, str(one.get(9)))

    passed = sum(1 for _, c, _ in results if c)
    for name, cond, extra in results:
        print(("PASS  " if cond else "FAIL  ") + name + (f" · {extra}" if extra else ""))
    print(f"\n{passed}/{len(results)} 通过")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
