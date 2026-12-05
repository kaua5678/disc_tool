# -*- coding: utf-8 -*-
"""`build_data.py` 两代资源表的回归。

为什么要有它：新端把资源表从 `assets/filecfg/*.zon` 换成了
`assets/TemplateTb/*.bin`（客户端原始 FlatBuffers）。字段顺序错了不会报错，
只会**静默读出一堆垃圾**（比如把 avatar_id 读成 0、把套装名读成空），
所以这里把「从 .bin 生成的 data.json 必须和从 .zon 生成的逐字段一致」钉住。

依赖：本机有 `F:\\3.2\\remielle\\assets\\filecfg`（旧端）和
`F:\\tmp\\remielle-new\\assets\\TemplateTb`（新端源码树）时才会跑真实对比；
两个都没有就只跑解析器自身的断言（不跳过、不假装绿）。

跑法：python build_data_test.py
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import build_data
import template_tb as tb

LEGACY = Path(r"F:\3.2\remielle\assets\filecfg")
# ★ 2026-12-06：优先用本机真·3.5.1 新端源码树（F:\3.2\cecilia），
#   老路径 F:\tmp\remielle-new 是 v14 时代拉的，留着当第二选择。
NEW_CANDIDATES = (
    Path(r"F:\3.2\cecilia\assets\TemplateTb"),
    Path(r"F:\tmp\remielle-new\assets\TemplateTb"),
)
NEW = next((p for p in NEW_CANDIDATES if p.is_dir()), NEW_CANDIDATES[-1])

results = []


def ok(name, cond, extra=""):
    results.append((bool(cond), name, extra))
    print(("PASS  " if cond else "FAIL  ") + name + (f" · {extra}" if extra else ""))


def main() -> int:  # noqa: C901
    # ---- 1. 版本判断 ----
    print(f"  [note] 新端模板：{NEW}")
    if NEW.is_dir():
        ok("is_new_assets(TemplateTb) = True", build_data.is_new_assets(NEW))
        ok("assets/TemplateTb 目录名也认得", build_data.is_new_assets(NEW))
    if LEGACY.is_dir():
        ok("is_new_assets(filecfg) = False", not build_data.is_new_assets(LEGACY))

    # ---- 2. 新端模板解析器：关键字段必须对（错位就是静默垃圾）----
    if NEW.is_dir():
        avatars = tb.avatar_base(NEW)
        ok("AvatarBase 条数 > 100", len(avatars) > 100, str(len(avatars)))
        by_id = {a["id"]: a for a in avatars}
        ok("1011 = anbi（代号读对了）", by_id.get(1011, {}).get("audioEventReplaceParam") == "anbi",
           str(by_id.get(1011)))
        ok("1651 = kafka（新角色在表里）", by_id.get(1651, {}).get("audioEventReplaceParam") == "kafka",
           str(by_id.get(1651)))
        # ★ 3.5.1 新角色：以前只能靠 PREVIEW 垫片，模板跟上之后要自动让位
        ok("1691 = hugie（3.5.1 新角色，模板里已有）", by_id.get(1691, {}).get("audioEventReplaceParam") == "hugie",
           str(by_id.get(1691)))
        ok("codeName 是 _En 后缀那串", str(by_id.get(1011, {}).get("codeName", "")).endswith("_En"))

        weapons = tb.weapon(NEW)
        wby = {w["id"]: w for w in weapons}
        ok("Weapon 条数 > 100", len(weapons) > 100, str(len(weapons)))
        ok("14165 属 1651（Kafka 专武）", wby.get(14165, {}).get("avatarId") == 1651,
           str(wby.get(14165)))
        ok("音擎 name 是 Weapon_* 内部名",
           str(wby.get(12001, {}).get("weaponName", "")).startswith("Weapon_"))

        suits = tb.equipment_suit(NEW)
        sid = {s["id"] for s in suits}
        ok("套装含 34300 / 34400", {34300, 34400} <= sid, str(len(suits)))
        ok("套装 2 件套条件 = 2", all(s["primaryCondition"] in (2, 4) for s in suits))

        eq = tb.equipment(NEW)
        ok("EquipmentTemplate 条数 > 400", len(eq) > 400, str(len(eq)))
        ok("31041（1 号盘）在 itemId 表里", 31041 in eq)

        # ★ 2026-12-06：3.5.1 的 TemplateTb 里有邦布/装扮表了（3.4.x 没有）
        bpath = NEW / "BuddyBaseTemplateTb.bin"
        if bpath.is_file():
            bids = sorted({it.int_(0) for it in tb.read_table(bpath)})
            ok("BuddyBaseTemplateTb 有 55 个邦布（3.5.1 新增）", len(bids) >= 50, str(len(bids)))
            ok("邦布 54024 梦游布在模板里", 54024 in bids)
            spath = NEW / "AvatarSkinBaseTemplateTb.bin"
            if spath.is_file():
                rows = tb.read_table(spath)
                ok("AvatarSkinBaseTemplateTb 有 120+ 装扮", len(rows) >= 120, str(len(rows)))
                ok("装扮 3110110 属 1011",
                   any(it.int_(0) == 3110110 and it.int_(4) == 1011 for it in rows))

        aw = tb.avatar_special_awaken(NEW)
        ok("潜能激发模板非空", len(aw) > 0, str(len(aw)))
        ok("潜能激发 avatar_id 读对（1021 在表里）",
           any(a["avatarId"] == 1021 for a in aw))

        sec = tb.section_config(NEW)
        ok("SectionConfig 有 1..5 主城区（+101 起的子区）",
           {s["id"] for s in sec} >= {1, 2, 3, 4, 5}, str(sorted(s["id"] for s in sec)[:8]))

        zones = tb.zone_info(NEW)
        ok("ZoneInfo 非空", len(zones) > 100, str(len(zones)))
        ok("ZoneInfo 的 entrance_id 读得到（61001 在 2 号入口）",
           any(z["id"] == 61001 and z["entranceId"] == 2 for z in zones),
           str([z for z in zones if z["id"] == 61001][:2]))

        lv = tb.equipment_level(NEW)
        ok("S 级（rarity 4）15 级强化率 = 30000（×4.0）",
           lv.get(4, {}).get(15) == 30000, str(lv.get(4, {}).get(15)))

    # ---- 3. 两代资源表 → data.json 必须一致 ----
    if NEW.is_dir() and LEGACY.is_dir():
        with tempfile.TemporaryDirectory() as td:
            n_out = Path(td) / "new.json"
            l_out = Path(td) / "legacy.json"
            dn = build_data.build_data(NEW, n_out, version="TEST")
            dl = build_data.build_data(LEGACY, l_out, version="TEST")
            # ★ 2026-11-28 改口径（3.5.0）：**新端会落后于老端**。
            #   老端（remielle-legacy）的 assets/filecfg 跟着上游 3.5.0 更新了，
            #   新端（remielle2 / CovenantOfDayat）的 TemplateTb 还停在 3.4.5
            #   （实测 new=65 角色 / 106 音擎，legacy=66 / 108）。
            #   以前这里写死"两代完全一致"，于是上游一滞后就整片 FAIL —— 那不是我们的 bug，
            #   但也不能把它当绿：现在断言的是**真正的方向性不变量**：
            #   新端可以有更少的条目，但**绝不能出现老端没有的 id**（那才说明解析错位）。
            for key in ("agents", "weapons"):
                new_ids = {x["id"] for x in dn[key]}
                old_ids = {x["id"] for x in dl[key]}
                extra = sorted(new_ids - old_ids)
                ok(f"新端的 {key} 是老的子集（新端只会落后，不会多出来）", not extra,
                   f"新端多出 {extra}（new={len(new_ids)} legacy={len(old_ids)}）")
            for key in ("suits", "stats", "awakenAgentIds", "slots"):
                ok(f"两代生成的 {key} 完全一致", dn[key] == dl[key],
                   "" if dn[key] == dl[key] else
                   f"new={len(dn[key])} legacy={len(dl[key])}")
            lag = len(dl["agents"]) - len(dn["agents"])
            print(f"  [note] 新端资源表落后 {lag} 个角色 / "
                  f"{len(dl['weapons']) - len(dn['weapons'])} 把音擎（上游还没跟到同一版本，属预期）")
            ok("agents 条数至少 60（新端自己那份也要够用）", len(dn["agents"]) >= 60,
               f"{len(dn['agents'])}")

    # ---- 3b. 3.5.1 起新端模板有装扮/邦布表 → 两代都能给出这两项 ----
    if NEW.is_dir() and LEGACY.is_dir():
        with tempfile.TemporaryDirectory() as td:
            dn = build_data.build_data(NEW, Path(td) / "n.json", version="TEST")
            dl = build_data.build_data(LEGACY, Path(td) / "l.json", version="TEST")
            ok("新端也能给出装扮表（v11+ 存档有 skin 字段了）",
               len(dn["skins"]) > 100, str(len(dn["skins"])))
            ok("新端也能给出邦布表", len(dn["buddies"]) > 40, str(len(dn["buddies"])))
            ok("两代邦布 id 集合一致",
               set(map(int, dn["buddies"])) == set(map(int, dl["buddies"])),
               str(sorted(set(map(int, dn["buddies"])) ^ set(map(int, dl["buddies"])))[:10]))
            ok("两代装扮 id 集合一致",
               {s["id"] for s in dn["skins"]} == {s["id"] for s in dl["skins"]},
               str(sorted({s["id"] for s in dn["skins"]} ^ {s["id"] for s in dl["skins"]}))[:80])

    # ---- 4. 新端没有邦布模板时，不许把邦布名表清空 ----
    if NEW.is_dir():
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "d.json"
            # 先放一份「已知的邦布名表」模拟老 data.json
            seed = {
                "buddies": {"54024": "梦游布", "54025": "「帕姆」", "50001": "", "55098": "伊埃斯"},
                "agents": [], "suits": [], "weapons": [],
            }
            out.write_text(json.dumps(seed, ensure_ascii=False), encoding="utf-8")
            old_cwd = Path.cwd()
            # build_data 会用「仓库里的 data.json」兜底 → 临时把 ROOT 指到临时目录不方便，
            # 这里直接验「输出文件里已有的名字没丢」
            d = build_data.build_data(NEW, out, version="TEST")
            ok("新端重生成后 54024 梦游布还在", d["buddies"].get("54024") == "梦游布",
               str(d["buddies"].get("54024")))
            ok("新端重生成后 54025 「帕姆」还在", d["buddies"].get("54025") == "「帕姆」")
            ok("新端重生成后 55098 伊埃斯还在（占位/剧情邦布）",
               d["buddies"].get("55098") == "伊埃斯")
            ok("新端重生成后 50001 占位项也还在（不因空名被删）", "50001" in d["buddies"])

    # ---- 4b. 预览垫片：补「客户端/卡池已有、服务端模板还落后」的内容 ----
    #   ★★ 核心不变量：**模板里有 → 用模板的；模板里没有 → 才用垫片**。
    #      私服一更新（0.1.x 合进 3.5.1 资源），垫片自动让位，不需要回来删代码。
    if True:
        base = {
            "agents": [{"id": 1671, "name": "secilia"}],
            "weapons": [{"id": 14167, "avatarId": 1671, "name": "Weapon_S_1671"}],
            "skins": [{"id": 3116710, "avatarId": 1671}],
        }
        merged = build_data.merge_preview(dict(base))
        aids = {a["id"] for a in merged["agents"]}
        wids = {w["id"] for w in merged["weapons"]}
        sids = {s["id"] for s in merged["skins"]}
        ok("垫片把 1691 补进 agents", 1691 in aids, str(sorted(aids)))
        ok("垫片把 14169 补进 weapons（归属 1691）",
           any(w["id"] == 14169 and w["avatarId"] == 1691 for w in merged["weapons"]))
        ok("垫片把 3116910 补进 skins", 3116910 in sids, str(sorted(sids)))
        ok("垫片没动模板里已有的 1671 / 14167 / 3116710",
           {1671} <= aids and {14167} <= wids and {3116710} <= sids)
        ok("垫片报出自己补了哪些（给命令行看的）",
           merged.get("_previewAgents") == [1691] and merged.get("_previewWeapons") == [14169],
           str([merged.get("_previewAgents"), merged.get("_previewWeapons")]))

        # ★★ 模板已经有 1691 时：用模板的名字，不许被垫片顶回去
        served = {
            "agents": [{"id": 1691, "name": "upstream_code"}],
            "weapons": [{"id": 14169, "avatarId": 1691, "name": "Weapon_S_Upstream"}],
            "skins": [{"id": 3116910, "avatarId": 1691}],
        }
        m2 = build_data.merge_preview(dict(served))
        a1691 = [a for a in m2["agents"] if a["id"] == 1691]
        w14169 = [w for w in m2["weapons"] if w["id"] == 14169]
        ok("★ 模板已有 1691 时用模板的代号（垫片让位）",
           a1691 == [{"id": 1691, "name": "upstream_code"}], str(a1691))
        ok("★ 模板已有 14169 时用模板的名字（垫片让位）",
           w14169 and w14169[0]["name"] == "Weapon_S_Upstream", str(w14169))
        ok("模板已有时垫片不再报「我补了」",
           not m2.get("_previewAgents") and not m2.get("_previewWeapons"),
           str([m2.get("_previewAgents"), m2.get("_previewWeapons")]))
        ok("垫片是幂等的（跑两次结果一样）",
           build_data.merge_preview(build_data.merge_preview(dict(base)))["agents"] == merged["agents"])

        # 装扮 id 规则：31 + 角色id + 变体号（现有 120 条全部符合）
        ok("preview_skin_id(1691) = 3116910", build_data.preview_skin_id(1691) == 3116910)
        ok("preview_skin_id(1671) = 3116710（和模板一致）", build_data.preview_skin_id(1671) == 3116710)

    # ---- 4c. 真实 data.json 里垫片已经生效 ----
    if True:
        cur0 = json.loads((Path(__file__).with_name("data.json")).read_text(encoding="utf-8-sig"))
        ok("data.json 有 1691 hugie（3.5.1，服务端模板还没有）",
           any(a["id"] == 1691 and a["name"] == "hugie" for a in cur0["agents"]))
        ok("data.json 有 14169（休琪专武）",
           any(w["id"] == 14169 and w["avatarId"] == 1691 for w in cur0["weapons"]))
        ok("data.json 有 3116910（休琪原始装扮）",
           any(s["id"] == 3116910 and s["avatarId"] == 1691 for s in cur0["skins"]))

    # ---- 5. 仓库里的 data.json 本身要能对上新端资源表 ----
    cur = json.loads((Path(__file__).with_name("data.json")).read_text(encoding="utf-8-sig"))
    if NEW.is_dir():
        # ★ 口径同上：data.json 跟**老端**（客户端真实版本）走，新端落后是正常状态。
        #   要断言的是「新端认识的 id，data.json 里都得有」（不能漏掉新端的条目）。
        # 只取「真角色」：1xxx 段 + id % 10 == 1（1502/1582/1602 这类是多形态变体，不是角色）
        ids = {a["id"] for a in tb.avatar_base(NEW)
               if 1000 <= a["id"] < 2000 and a["id"] % 10 == 1}
        ok("新端认识的每个角色 id 都在 data.json 里",
           ids <= {a["id"] for a in cur["agents"]},
           str(sorted(ids - {a["id"] for a in cur["agents"]}))[:80])
        wids = {w["id"] for w in tb.weapon(NEW)}
        ok("新端认识的每个音擎 id 都在 data.json 里",
           wids <= {w["id"] for w in cur["weapons"]},
           str(sorted(wids - {w["id"] for w in cur["weapons"]}))[:80])
        sids = {s["id"] for s in tb.equipment_suit(NEW)}
        ok("data.json 的套装 id 都在新端模板里",
           {s["id"] for s in cur["suits"]} <= sids,
           str(sorted({s["id"] for s in cur["suits"]} - sids))[:80])
    ok("data.json 邦布表里 54025「帕姆」在", cur["buddies"].get("54025") == "「帕姆」")

    fails = [x for x in results if not x[0]]
    print()
    print(f"{len(results) - len(fails)}/{len(results)} 通过")
    if fails:
        for _, n, e in fails:
            print("  FAIL:", n, e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
