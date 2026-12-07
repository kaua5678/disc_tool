# -*- coding: utf-8 -*-
"""收藏位（AvatarItemSave field 7）写盘往返测试。

背景：encode_avatar_item 原来把 field 7 写死 False，而 build_bin_from_gear 对
「原档有 + 没标 changedIds」的角色是原样返回原档字节 —— 于是只有「在工具里动过这个角色」
才会触发重编码，正好把收藏抹掉。本测试钉住：
  1. 读：load_gear 读出存档里已有的 favorite（default_save.bin 里本来就有几个收藏）；
  2. 保留：没有显式改动的角色，收藏**原样保留**（不能被重编码抹掉，也不能凭空多出来）；
  3. 写：点收藏 → field 7 = 1；取消收藏 → 回到 0；
  4. 不崩：JSON 里没有 favorite 键时按未收藏处理。
跑法：python favorite_roundtrip_test.py
"""
import base64
import copy
import sys
from pathlib import Path

from gear_io import build_bin_from_gear, load_gear, parse_message, verify_bin

SAVE = Path(__file__).with_name("default_save_legacy.bin")
UID = 666

results = []


def ok(name, cond, extra=""):
    results.append((bool(cond), name, extra))
    print(("PASS  " if cond else "FAIL  ") + name + (f" · {extra}" if extra else ""))


def fav_flags(raw: bytes) -> dict[int, bool]:
    """从 USD bin 里按 avatar id 抓 favorite（AvatarItemSave field 7）。"""
    msg = parse_message(raw)
    out: dict[int, bool] = {}
    if 2 not in msg:
        return out
    for _w, item in parse_message(msg[2][0][1]).get(1, []):
        im = parse_message(item)
        aid = im.get(1, [(0, 0)])[0][1]
        out[aid] = bool(im.get(7, [(0, 0)])[0][1])
    return out


def build(gear, changed_ids, orig_raw):
    return build_bin_from_gear({
        "agents": gear["agents"],
        "weapons": gear["weapons"],
        "bagDiscs": gear["bagDiscs"],
        "origRaw": orig_raw,
        "changedIds": list(changed_ids),
        "changedEquipUids": [],
    })


def main():
    raw = SAVE.read_bytes()
    gear = load_gear(UID, raw=raw)
    ids = [a["id"] for a in gear["agents"]]
    orig_fav = {a["id"]: a["favorite"] for a in gear["agents"]}
    existing = [i for i, v in orig_fav.items() if v]

    ok("读档读出 favorite 字段", all("favorite" in a for a in gear["agents"]),
       f"{len(gear['agents'])} 个角色")
    ok("favorite 是布尔（不是 0/1）", all(isinstance(a["favorite"], bool) for a in gear["agents"]))
    # ★★ 2026-12-06：这里以前要求「默认存档里本来就有收藏」，否则判失败。
    #   那是把**种子档的具体内容**当成了测试前提 —— 换一份种子档（2026-12-06 换成
    #   43 角色那份，里面一个收藏都没有）整条测试就假红。
    #   改成一个**真断言**：先确认读出来的都是布尔，再由测试**自己造**出「有收藏」
    #   的样本（同一次 build 里既加又删），覆盖增加/取消/未改动三种情况。
    #   空收藏的档也是合法输入，不能当成「样本无效」。
    if not existing:
        seed = copy.deepcopy(gear)
        for a in seed["agents"][:2]:
            a["favorite"] = True
        base_raw = build(seed, [a["id"] for a in seed["agents"][:2]], seed["origRaw"])
        gear = load_gear(UID, raw=base_raw)
        orig_fav = {a["id"]: a["favorite"] for a in gear["agents"]}
        existing = [i for i, v in orig_fav.items() if v]
        raw = base_raw
    ok("能构造出「已有收藏」的样本（读回确认）", len(existing) >= 2, f"{len(existing)} 个：{existing}")

    # ---- 1) 只改两个角色的收藏，其余不动 ----
    work = copy.deepcopy(gear)
    add_ids = [i for i in ids if not orig_fav[i]][:2]      # 原本没收藏的
    drop_ids = existing[:1]                               # 原本收藏的，取消
    for a in work["agents"]:
        if a["id"] in add_ids:
            a["favorite"] = True
        if a["id"] in drop_ids:
            a["favorite"] = False
    changed = add_ids + drop_ids
    data = build(work, changed, work["origRaw"])
    flags = fav_flags(data)

    ok("新收藏的两个角色写进 bin（field 7 = 1）", all(flags.get(i) for i in add_ids), add_ids)
    ok("取消收藏的角色写回 0", all(not flags.get(i) for i in drop_ids), drop_ids)
    untouched = [i for i in ids if i not in changed]
    ok("没动过的角色的收藏原样保留（既没被抹也没多发）",
       all(flags.get(i) == orig_fav[i] for i in untouched),
       f"{len(untouched)} 个未改动角色")
    chk = verify_bin(data)
    ok("写出来的 bin 自检通过", chk.get("ok") is True, str(chk.get("problems"))[:80])

    # ---- 2) 读回 ----
    gear2 = load_gear(UID, raw=data)
    f2 = {a["id"]: a["favorite"] for a in gear2["agents"]}
    ok("读回：收藏状态与写入一致", f2 == flags, f"{sum(flags.values())} 个 true")

    # ---- 3) 全部取消收藏 ----
    work2 = copy.deepcopy(gear2)
    for a in work2["agents"]:
        a["favorite"] = False
    data2 = build(work2, ids, base64.b64encode(data).decode("ascii"))
    ok("全部取消收藏能写回去（全 0）", not any(fav_flags(data2).values()))

    # ---- 4) 缺 favorite 键（老草稿 / 新端 JSON）不崩 ----
    work3 = copy.deepcopy(gear)
    for a in work3["agents"]:
        a.pop("favorite", None)
    data3 = build(work3, ids[:1], work3["origRaw"])
    ok("没有 favorite 键也不崩（按未收藏处理）", verify_bin(data3).get("ok") is True)

    # ---- 5) 收藏往返不影响别的字段 ----
    before = {a["id"]: (a.get("skin"), a.get("form"), a.get("level")) for a in gear["agents"]}
    after = {a["id"]: (a.get("skin"), a.get("form"), a.get("level")) for a in gear2["agents"]}
    ok("收藏往返不影响皮肤 / 形态 / 等级", before == after)

    # ---- 6) ★★ 2026-12-04 真事故：payload 不传 extraFields 时不能丢段 ----
    # 手工/脚本 payload 只给 agents/weapons/bagDiscs 时，build_bin_from_gear
    # 曾把 hall(6)/mctime(8)/team(9)/accessory(10) 整块抹掉，而 verify_bin 照样 ok。
    work4 = copy.deepcopy(gear)
    data4 = build_bin_from_gear({
        "agents": work4["agents"],
        "weapons": work4["weapons"],
        "bagDiscs": work4["bagDiscs"],
        "origRaw": work4["origRaw"],
        "changedIds": [],
        "changedEquipUids": [],
        # 故意不传 extraFields
    })
    m4, m0 = parse_message(data4), parse_message(raw)
    lost = sorted(set(m0) - set(m4))
    ok("缺 extraFields 时自动从原档补回（不丢 hall/mctime/team/accessory）",
       not lost, f"丢失字段={lost or '无'}")
    ok("补回后自检仍通过", verify_bin(data4).get("ok") is True)

    print("\n结果：%d/%d 通过" % (sum(1 for r in results if r[0]), len(results)))
    return 0 if all(r[0] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
