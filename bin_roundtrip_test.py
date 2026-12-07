"""写盘往返回归测试：新建 / 改过的驱动盘必须真的落进 bin，且不牵连别的盘。

背景（2026-10-02 抓到的真实 bug）：前端表单建的盘没有 uid，后端 `ensure_uid` 会从 0 往上
分配第一个空号；而原档的 equip uid 本来就是从 0 连续排的，于是新盘撞上原档某个 uid，被
`encode_disc` 的「原档有 + 没标改动 → 原样返回旧字节」捷径悄悄换成了那件旧盘
（症状：改完导出/部署，游戏里盘子没变 / 多出一件仓库旧盘）。
本测试同时钉住两件事：
  1. 改盘：uid 继承下来 + 进 changedEquipUids → 内容真的被重编码到同一个 uid 上；
  2. 新盘：没有 uid → 分配一个原档没用过的号，内容完整。
跑法：python bin_roundtrip_test.py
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


def orig_uid_bytes(payload):
    """原档 equip 列表：uid -> 原始 Item 字节"""
    msg = parse_message(base64.b64decode(payload["origRaw"]))
    out = {}
    for _w, item in parse_message(msg[4][0][1]).get(1, []):
        im = parse_message(item)
        out[im.get(1, [(0, 0)])[0][1]] = item
    return out


def mk_disc(slot, item_id, suit_id, suit_name, main_key, main_base, sub_key, sub_base, sub_add):
    """等价于 index.html 的 discFromForm：不带 uid（uid 由调用方决定）"""
    return {
        "slot": slot, "itemId": item_id, "level": 15, "star": 5,
        "suitId": suit_id, "suitName": suit_name,
        "main": {"key": main_key, "base": main_base, "add": 1, "name": "m"},
        "subs": [{"key": sub_key, "base": sub_base, "add": sub_add, "name": "s"}]
                + [{"key": 0, "base": 0, "add": 0, "name": ""} for _ in range(3)],
        "isNew": True,
    }


def disc_fingerprint(d):
    if not d:
        return None
    return {
        "uid": d.get("uid"), "slot": d.get("slot"), "itemId": d.get("itemId"),
        "main": (d["main"]["key"], d["main"]["base"], d["main"]["add"]),
        "subs": sorted((s["key"], s["base"], s["add"]) for s in (d.get("subs") or []) if s and s.get("key")),
    }


def snapshot(gear):
    return {a["id"]: [disc_fingerprint(d) for d in (a.get("discs") or [])] for a in gear["agents"]}


def main():
    raw = SAVE.read_bytes()
    gear = load_gear(UID, raw=raw)
    reserved = set(orig_uid_bytes({"origRaw": gear.get("origRaw")}))
    ok("原档 equip uid 从 0 起（这正是撞号 bug 的土壤）", 0 in reserved and len(reserved) > 10,
       f"{len(reserved)} 个 uid，含 0")

    before = snapshot(gear)
    work = copy.deepcopy(gear)

    # ① 改盘：拿一件戴着 6 号位盘的角色的 6 号位 → 换成「6 号位 穿透率 + 副词条 12% 掌控」
    #    （无限制模式的组合，顺带钉住新功能能写进存档），uid 继承 + 标改动 = 前端 commitForm 现在的行为
    holder = next(a for a in work["agents"] if (a.get("discs") or [None] * 6)[5])
    old_uid = holder["discs"][5]["uid"]
    # 主词条 base 也故意改成非标准值（600 → 900），顺带钉住「主词条初始值可改」能写进存档
    edited = mk_disc(6, 31146, 31100, "河豚电音", 23103, 900, 31402, 240, 5)
    edited["uid"] = old_uid
    holder["discs"][5] = edited

    # ② 新盘：找一个空位，塞一件「6 号位 穿透率 + 12% 掌控」的月光骑士颂（不带 uid）
    empty_agent, empty_idx = next(
        (a, i) for a in work["agents"] for i in range(6) if not (a.get("discs") or [None] * 6)[i]
    )
    fresh = mk_disc(empty_idx + 1, 33440 + (empty_idx + 1), 33400, "月光骑士颂", 23103, 600, 31402, 240, 5)
    discs = list(empty_agent.get("discs") or [None] * 6)
    while len(discs) < 6:
        discs.append(None)
    discs[empty_idx] = fresh
    empty_agent["discs"] = discs

    payload = {
        "playerUid": UID, "agents": work["agents"], "weapons": work["weapons"],
        "bagDiscs": work["bagDiscs"], "extraFields": work.get("extraFields") or {},
        "origRaw": work.get("origRaw"),
        "changedIds": [holder["id"], empty_agent["id"]],
        "changedEquipUids": [old_uid],
        "changedWeapons": False,
    }
    data = build_bin_from_gear(payload)
    check = verify_bin(data)
    ok("导出 bin 结构自检", check.get("ok") and not check.get("missing"), str(check.get("fields")))
    ok("导出 bin 一致性自检无 problems（部署前的硬闸）", not check.get("problems"), str(check.get("problems")))

    after_gear = load_gear(UID, raw=data)
    after = snapshot(after_gear)

    d1 = next(a for a in after_gear["agents"] if a["id"] == holder["id"])["discs"][5]
    ok("改盘：内容落到同一个 uid 上", d1 and d1["uid"] == old_uid and d1["itemId"] == 31146,
       f"uid={d1 and d1['uid']} item={d1 and d1['itemId']}")
    ok("改盘：主词条 6 号位穿透率写进去了（含自定义 base 900）",
       d1 and d1["main"]["key"] == 23103 and d1["main"]["base"] == 900, str(d1 and d1["main"]))
    sub1 = next((s for s in d1["subs"] if s and s["key"] == 31402), None)
    ok("改盘：副词条异常掌控 240×5（=12%）写进去了", sub1 and sub1["base"] == 240 and sub1["add"] == 5, str(sub1))

    d2 = next(a for a in after_gear["agents"] if a["id"] == empty_agent["id"])["discs"][empty_idx]
    ok("新盘：内容写进去了", d2 and d2["itemId"] == fresh["itemId"] and d2["main"]["key"] == 23103,
       f"uid={d2 and d2['uid']} item={d2 and d2['itemId']}")
    ok("新盘：分配到的 uid 没占用原档 uid（不撞号）", d2 and d2["uid"] not in reserved, f"uid={d2 and d2['uid']}")

    # ④ 新版本套装（3.4.1 的 34300 / 34400）也要能写进去、读回来 —— 这两个套装还没有官方中文名，
    #    最容易在「名字/资源表」这一层出岔子（itemId = 套装 id + 40 + 位置，别写成 34300 + 位置）。
    gear3 = copy.deepcopy(load_gear(UID, raw=raw))
    new_suit = 34300
    host = next(a for a in gear3["agents"] if (a.get("discs") or [None] * 6)[5])
    slot5 = 5
    nd = mk_disc(slot5 + 1, new_suit + 40 + (slot5 + 1), new_suit, "套装 34300", 13102, 1200, 20103, 240, 2)
    nd["uid"] = host["discs"][slot5]["uid"]
    host["discs"][slot5] = nd
    data3 = build_bin_from_gear({
        "playerUid": UID, "agents": gear3["agents"], "weapons": gear3["weapons"],
        "bagDiscs": gear3["bagDiscs"], "extraFields": gear3.get("extraFields") or {},
        "origRaw": gear3.get("origRaw"), "changedIds": [host["id"]],
        "changedEquipUids": [nd["uid"]], "changedWeapons": False,
    })
    check3 = verify_bin(data3)
    ok("新套装 34300：写盘自检无 problems", check3.get("ok") and not check3.get("problems"), str(check3.get("problems")))
    back3 = next(a for a in load_gear(UID, raw=data3)["agents"] if a["id"] == host["id"])["discs"][slot5]
    ok("新套装 34300：itemId = 套装 id + 40 + 位置，读回来对得上",
       back3 and back3["itemId"] == new_suit + 40 + 6 and back3["suitId"] == new_suit,
       f"item={back3 and back3['itemId']} suit={back3 and back3['suitId']}")

    # ⑤ 「改当前盘子（只换套装）」：模拟前端 applyRetrofit —— 同一件盘只改 suitId/itemId，
    #    uid / 主词条 / 副词条 / 等级原样保留，并把 uid 标进 changedEquipUids。
    #    这里要钉住的是：写进 bin 后套装真的变了、词条一个没漂、uid 没变（背包数量不能变）。
    gear4 = copy.deepcopy(load_gear(UID, raw=raw))
    host4 = next(a for a in gear4["agents"] if len([d for d in (a.get("discs") or []) if d]) >= 2)
    si = next(i for i, d in enumerate(host4["discs"]) if d)
    old4 = host4["discs"][si]
    old_suit, old_uid = old4["suitId"], old4["uid"]
    new_suit4 = 33200 if old_suit != 33200 else 33100
    swapped = copy.deepcopy(old4)
    swapped["suitId"] = new_suit4
    swapped["itemId"] = new_suit4 + 40 + (si + 1)
    host4["discs"][si] = swapped
    data4 = build_bin_from_gear({
        "playerUid": UID, "agents": gear4["agents"], "weapons": gear4["weapons"],
        "bagDiscs": gear4["bagDiscs"], "extraFields": gear4.get("extraFields") or {},
        "origRaw": gear4.get("origRaw"), "changedIds": [host4["id"]],
        "changedEquipUids": [old_uid], "changedWeapons": False,
    })
    check4 = verify_bin(data4)
    ok("只换套装：写盘自检无 problems", check4.get("ok") and not check4.get("problems"), str(check4.get("problems")))
    back4 = next(a for a in load_gear(UID, raw=data4)["agents"] if a["id"] == host4["id"])["discs"][si]
    ok("只换套装：套装/itemId 变了、uid 没变",
       back4 and back4["suitId"] == new_suit4 and back4["itemId"] == new_suit4 + 40 + (si + 1)
       and back4["uid"] == old_uid,
       f"suit {old_suit}->{back4 and back4['suitId']} item={back4 and back4['itemId']} uid={back4 and back4['uid']}")
    ok("只换套装：主词条 / 副词条 / 等级 一个没漂",
       back4
       and (back4["main"]["key"], back4["main"]["base"], back4["main"]["add"])
           == (old4["main"]["key"], old4["main"]["base"], old4["main"]["add"])
       and sorted((s["key"], s["base"], s["add"]) for s in back4["subs"] if s and s["key"])
           == sorted((s["key"], s["base"], s["add"]) for s in old4["subs"] if s and s["key"])
       and back4["level"] == old4["level"] and back4["star"] == old4["star"],
       f"main={back4 and back4['main']}")

    # ⑥ 兜底：就算前端把同一件盘（同一个 uid）塞给两个角色的盘位，也不能写出「一件盘被两处引用」
    #    —— 这正是「改什么套装都变成同一件盘」的病根，后端必须自己兜住。
    gear2 = copy.deepcopy(load_gear(UID, raw=raw))
    a1 = next(a for a in gear2["agents"] if (a.get("discs") or [None] * 6)[0])
    a2 = next(a for a in gear2["agents"] if a["id"] != a1["id"] and (a.get("discs") or [None] * 6)[0])
    shared = mk_disc(1, 31141, 31100, "河豚电音", 23103, 600, 31402, 240, 5)
    shared["uid"] = 300000            # 故意指定同一个（用不着的）uid
    a1["discs"][0] = dict(shared)
    a2["discs"][0] = dict(shared)
    data2 = build_bin_from_gear({
        "playerUid": UID, "agents": gear2["agents"], "weapons": gear2["weapons"],
        "bagDiscs": gear2["bagDiscs"], "extraFields": gear2.get("extraFields") or {},
        "origRaw": gear2.get("origRaw"), "changedIds": [a1["id"], a2["id"]],
        "changedEquipUids": [300000], "changedWeapons": False,
    })
    check2 = verify_bin(data2)
    ok("共用一件盘被后端拆成两件", check2.get("ok") and not check2.get("problems"), str(check2.get("problems")))
    after2 = load_gear(UID, raw=data2)
    u1 = next(a for a in after2["agents"] if a["id"] == a1["id"])["discs"][0]["uid"]
    u2 = next(a for a in after2["agents"] if a["id"] == a2["id"])["discs"][0]["uid"]
    ok("两个盘位拿到各自的 uid（不再共用）", u1 != u2, f"{u1} vs {u2}")

    # ③ 没动过的盘一件都不许变
    changed_slots = {(holder["id"], 5), (empty_agent["id"], empty_idx)}
    drift = []
    for aid, slots in before.items():
        now = after.get(aid) or []
        for i, fp in enumerate(slots):
            if (aid, i) in changed_slots:
                continue
            if (now[i] if i < len(now) else None) != fp:
                drift.append(f"{aid}位{i + 1}")
    ok("其余盘一件未变（无连带损伤）", not drift, "、".join(drift[:8]) or "0 处漂移")

    bad = [r for r in results if not r[0]]
    print(f"\n结果：{len(results) - len(bad)}/{len(results)} 通过")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
