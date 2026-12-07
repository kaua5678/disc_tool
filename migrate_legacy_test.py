# -*- coding: utf-8 -*-
"""migrate_legacy_test.py —— 旧端 protobuf → 新端 v15 转换器回归（2026-12-06）。

## 守的是什么

用户原话：「你把旧格式改成新格式啊。转不了的就丢了，难道新端玩不了装备命座武器自定义吗」。

之前工具直接拒绝旧端存档（400「字段对不上」），把「有些字段新端没有」说成了「整份档转不了」。
这个测试钉住「**能搬的必须真的搬过去**」，以及「不能搬的必须如实说」：

  1. 命座（旧端 talents → 新端 bits.mindscape）—— 最容易被搞错的一项
  2. 等级 / 阶 / 收藏 / 装扮 / 形态
  3. 音擎与驱动盘：uid 重新编号后，**谁戴着哪把/哪件**必须一条不差
  4. 结构自检必须过（不过就是服务端会 panic 的档，绝不能写出去）
  5. 丢掉的字段要**报出来**，不能假装都转了

★ 不依赖真实玩家存档：这里**用新旧两边的编码器各造一份**（同一套数据先写成旧端 protobuf，
  再转成新端），所以换种子档/换机器都不会假红。

用法：python migrate_legacy_test.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import gen_usd
import migrate_legacy
import player_storage as ps

results: list[tuple[str, bool, str]] = []


def ok(name: str, cond: bool, extra: str = "") -> None:
    results.append((name, bool(cond), extra))


def build_legacy_fixture() -> bytes:
    """造一份**旧端**存档：3 个角色 / 4 把音擎 / 7 件盘。"""
    # 音擎 uid 0..3（旧端从 0 起），角色引用时 +0x010000
    weapons = [
        (0, 13101, 60, 5, 1),
        (1, 14141, 60, 5, 3),
        (2, 13001, 60, 5, 5),
        (3, 14164, 60, 5, 2),
    ]
    # 盘 uid 0..6，itemId 末位决定盘位
    discs = [
        (0, 31341, [(11103, 550, 1), (20103, 600, 3)]),
        (1, 31342, [(12102, 750, 2), (21103, 1200, 2)]),
        (2, 31343, [(13103, 46, 1), (31103, 23, 1)]),
        (3, 31344, [(20103, 600, 4), (21103, 1200, 4)]),
        (4, 31345, [(31803, 750, 0), (30502, 1500, 0)]),
        (5, 31346, [(11102, 750, 2), (20103, 600, 2)]),
        (6, 31341, [(23203, 0, 9), (31203, 23, 2)]),
    ]

    body = b""
    for (uid, iid, props) in discs:
        body += gen_usd.f_msg(1, gen_usd.encode_equip_item(uid, iid, 15, 5, props))

    wbody = b""
    for (uid, iid, lvl, star, refine) in weapons:
        wbody += gen_usd.f_msg(1, gen_usd.encode_weapon_item(uid, iid, lvl, star, refine))

    # 角色：注意 equipment_uids 是「协议 uid」= 背包 uid + 0x020000
    E = gen_usd.EQUIP_UID_BASE
    W = gen_usd.WEAPON_UID_BASE
    avatars = [
        # id, level, rank, talents(命座), fav, skin, form, weapon, discs
        (1061, 60, 6, 6, True, 0, 0, W + 0, [E + 0, E + 1, E + 2, E + 3, E + 4, E + 5]),
        (1171, 55, 5, 3, False, 3111711, 0, W + 1, [E + 6, 0, 0, 0, 0, 0]),
        (1371, 1, 1, 0, False, 0, 1, 0, [0] * 6),
        # ★ 2026-12-07：两个**潜能激发**的坏情况样本（做新端种子时 cecilia 当场抓出来的）
        #   1651：旧端记着 6 层，但新端 AvatarSpecialAwakenTemplateTb 里**没有这个角色**
        #         → 原样搬 = `avatar_awake_level_invalid`，整档读不进去
        #   1341：旧端 awake_enabled=true 但层数 0
        #         → `avatar_awake_enable_invalid`（pack-player 实测报的就是这句）
        (1651, 60, 6, 0, False, 0, 0, 0, [0] * 6),
        (1341, 60, 6, 0, False, 0, 0, 0, [0] * 6),
    ]
    # ★ 潜能激发：1651 记 6 层（新端无模板）；1341 只把开关打开、层数 0
    awake_by_id = {1651: 6, 1341: 0}
    abody = b""
    for (aid, lvl, rank, ms, fav, skin, form, wu, eqs) in avatars:
        abody += gen_usd.f_msg(1, gen_usd.encode_avatar_item(
            avatar_id=aid, level=lvl, rank=rank, talents=ms,
            skill_levels=[12, 12, 12, 12, 12, 7, 12],
            weapon_uid=wu, equipment_uids=eqs,
            skin_id=skin, form_id=form, favorite=fav,
            awaken_level=awake_by_id.get(aid, 0),
        ))

    # ★ 外层 wrapper：PlayerSave 的每个 repeated 段里还套一层 field 1
    #   （旧端就是这种结构；直接遍历 msg[2] 会拿到 0 个角色 —— 2026-12-06 踩过）
    msg = b""
    msg += gen_usd.f_msg(2, abody)
    msg += gen_usd.f_msg(3, wbody)
    msg += gen_usd.f_msg(4, body)
    return msg


def main() -> int:
    legacy = build_legacy_fixture()
    data, rep = migrate_legacy.convert(legacy, player_uid=666)
    raw = ps.build_storage(data)
    st = ps.parse_storage(raw)

    # ---- 1) 数量 ----
    ok("角色数量对", len(st["avatars"]) == 5, str(len(st["avatars"])))
    ok("音擎数量对", len(st["weapons"]) == 4, str(len(st["weapons"])))
    ok("驱动盘数量对", len(st["equipment"]) == 7, str(len(st["equipment"])))

    # ---- 2) ★★ 命座（最容易错的一项） ----
    byid = {a["id"]: a for a in st["avatars"]}
    ok("★ 命座搬过来了（1061 = 6 命）", byid[1061]["bits"]["mindscape"] == 6,
       str(byid[1061]["bits"]["mindscape"]))
    ok("★ 命座没串号（1171 = 3 命）", byid[1171]["bits"]["mindscape"] == 3,
       str(byid[1171]["bits"]["mindscape"]))
    ok("0 命保持 0", byid[1371]["bits"]["mindscape"] == 0, str(byid[1371]["bits"]["mindscape"]))

    # ---- 3) 等级 / 阶 / 收藏 / 装扮 / 形态 ----
    b = byid[1061]["bits"]
    ok("等级搬过来（60）", b["level"] == 60, str(b["level"]))
    ok("阶搬过来（6）", b["rank"] == 6, str(b["rank"]))
    ok("收藏搬过来（true）", b["favorite"] is True, str(b["favorite"]))
    ok("55 级 / 5 阶也对", byid[1171]["bits"]["level"] == 55 and byid[1171]["bits"]["rank"] == 5,
       f"{byid[1171]['bits']['level']}/{byid[1171]['bits']['rank']}")
    ok("装扮搬过来（3111711）", byid[1171]["bits"]["skin"] == 3111711,
       str(byid[1171]["bits"]["skin"]))
    ok("形态搬过来（1371 = 1）", byid[1371]["bits"]["form_index"] == 1,
       str(byid[1371]["bits"]["form_index"]))

    # ---- 4) ★ 音擎 / 盘位：谁戴着哪把、哪件，一条不差 ----
    wp = {w["uid"]: w["id"] for w in st["weapons"]}
    eq = {e["uid"]: e["itemId"] for e in st["equipment"]}
    ok("★ 1061 戴的是 13101（原 uid 0，重新编号后仍指对）",
       wp.get(byid[1061]["weaponUid"]) == 13101, str(wp.get(byid[1061]["weaponUid"])))
    ok("★ 1171 戴的是 14141", wp.get(byid[1171]["weaponUid"]) == 14141,
       str(wp.get(byid[1171]["weaponUid"])))
    ok("没戴音擎的角色 weaponUid=0", byid[1371]["weaponUid"] == 0,
       str(byid[1371]["weaponUid"]))
    worn = [eq.get(u) for u in byid[1061]["dressed"]]
    ok("★ 1061 六件盘按原顺序搬对", worn == [31341, 31342, 31343, 31344, 31345, 31346], str(worn))
    ok("1171 只戴着 1 号位那件（31341）",
       eq.get(byid[1171]["dressed"][0]) == 31341 and not any(byid[1171]["dressed"][1:]),
       str([eq.get(u) for u in byid[1171]["dressed"]]))

    # ---- 5) 结构自检 ----
    chk = ps.verify(raw)
    ok("★ 转出来的档结构自检通过（服务端不会 panic）", chk.get("ok") is True,
       str(chk.get("problems"))[:120])
    ok("没有悬空引用（report 里 unmapped 全 0）",
       rep["unmapped_weapon_refs"] == 0 and rep["unmapped_equip_refs"] == 0,
       f"{rep['unmapped_weapon_refs']}/{rep['unmapped_equip_refs']}")

    # ---- 5b) ★★ 潜能激发：不能写出「服务端读档就失败」的状态 ----
    #   cecilia 的 Player/Zon.zig 两条硬校验（2026-12-07 做新端种子档时被 print-player 抓到）：
    #     ① enabled 但 level == 0        → avatar_awake_enable_invalid
    #     ② level != 0 但模板里没这个角色 → avatar_awake_level_invalid
    #   以前这里 awake 写死 0、awake_enabled 原样搬 → 老档里「开关开、层数 0」的角色
    #   会让整个档读不进去（实测报 avatar "Koleda" awake cannot be enabled）。
    ok("★ 开关打开但层数 0 → 一并关掉（否则 pack-player 报 awake cannot be enabled）",
       byid[1341]["bits"]["awake"] == 0 and byid[1341]["bits"]["awake_enabled"] is False,
       str((byid[1341]["bits"]["awake"], byid[1341]["bits"]["awake_enabled"])))
    ok("★ 有层数但新端没模板 → 层数丢掉（否则 avatar_awake_level_invalid）",
       byid[1651]["bits"]["awake"] == 0 and byid[1651]["bits"]["awake_enabled"] is False,
       str((byid[1651]["bits"]["awake"], byid[1651]["bits"]["awake_enabled"])))
    ok("丢掉的两类都在 report 里如实报出来",
       rep["dropped"].get("awake_no_template", 0) == 1
       and rep["dropped"].get("awake_switch", 0) >= 1, str(rep["dropped"]))

    # ---- 6) 丢掉的字段要如实报出来 ----
    ok("★ 技能等级被如实标为「丢了」（新端没有这个字段）",
       rep["dropped"]["skills"] == 5, str(rep["dropped"]["skills"]))
    ok("命座统计正确（2 个角色有命座）", rep["mindscape_migrated"] == 2,
       str(rep["mindscape_migrated"]))

    # ---- 7) ★ 往返：转出来的档能被新端自己的 load 读回去，字段不漂 ----
    import gear2_io
    g = gear2_io.load_gear(Path("."), 666, raw=raw)
    ag = {a["id"]: a for a in g["agents"]}
    ok("★ 新端 load_gear 读得出来（工具界面能显示）", len(g["agents"]) == 5, str(len(g["agents"])))
    ok("★ 读出来命座还是 6（talents 字段）", ag[1061]["talents"] == 6, str(ag[1061]["talents"]))
    ok("读出来装扮还在", ag[1171]["skin"] == 3111711, str(ag[1171]["skin"]))
    ok("读出来 6 个盘位都在", sum(1 for d in ag[1061]["discs"] if d) == 6,
       str(sum(1 for d in ag[1061]["discs"] if d)))

    print()
    bad = 0
    for name, cond, extra in results:
        print(("PASS  " if cond else "FAIL  ") + name + (f" · {extra}" if extra and not cond else ""))
        if not cond:
            bad += 1
    print(f"\n{len(results) - bad}/{len(results)} 通过")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
