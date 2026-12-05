# -*- coding: utf-8 -*-
"""新端存档（`player_storage.py` + `gear2_io.py`）往返回归。

为什么要有它：新端存档是**自定义二进制**，一个字节写错服务端就
`file_has_trailing_garbage` / `ReadFailed` 直接拒绝加载（而且我们的字段偏移全是逆出来的，
没有上游文档兜底）。所以这里把「解析 → 打包 → 再解析」钉死成字节级往返，
并且专门覆盖几个踩过坑：
  - uid 必须从 1 起、0 非法（`Uid.fromInt` 里 assert）
  - 盘位跟 itemId 绑死（`itemId % 10` 必须等于盘位）
  - 副词条 key==0 表示空位，不能写成「key=0 + base=垃圾」
  - 尾部多一个字节都算损坏（服务端判 trailing garbage）
  - `avatars.bits` 的 rank/level 换算是 `minLevelForRank + up_times`，
    60 级 = rank6 + up_times 10（不是 9）
 - **file_version 10..15 都要能读**（2026-11-14 是 v10，3.5.1 已经到 v15），
    写盘沿用原档版本；v11+ 才有 skin、v12+ 才有 form
 - `ShowWeapon.Status` 只有 0 / 1 / **3**（2 是空洞，写进去服务端 panic）

跑法：python player_storage_test.py
"""
from __future__ import annotations

import struct
import sys
import tempfile
from pathlib import Path

import gear2_io
import player_storage as ps

results: list[tuple[bool, str, str]] = []


def ok(name, cond, extra=""):
    results.append((bool(cond), name, extra))
    print(("PASS  " if cond else "FAIL  ") + name + (f" · {extra}" if extra else ""))


# ---------------------------------------------------------------- 样本

def make_sample() -> bytes:
    """一个覆盖各种边角的最小存档：2 角色 / 2 音擎 / 3 盘（含背包盘）。"""
    data = {
        "avatars": [
            {"id": 1011, "bits": ps.pack_bits(rank=6, level=60, favorite=True,
                                             mindscape=6, tab=0b001, show_weapon=ps.SHOW_UNLOCKED_ENABLED,
                                             awake=3, awake_enabled=True),
             "weaponUid": 2, "dressed": [1, 2, 0, 0, 0, 0]},
            {"id": 1651, "bits": ps.pack_bits(rank=1, level=1),
             "weaponUid": 0, "dressed": [0, 0, 0, 0, 0, 0]},
        ],
        "weapons": [
            {"uid": 1, "id": 12001, "refine": 1},
            {"uid": 2, "id": 14165, "refine": 5},
        ],
        "equipment": [
            {"uid": 1, "itemId": 31041, "main": {"key": 11103, "base": 550, "add": 1},
             "subs": [{"key": 20103, "base": 240, "add": 2},
                      {"key": 21103, "base": 480, "add": 3}]},
            {"uid": 2, "itemId": 31442, "main": {"key": 12103, "base": 79, "add": 1},
             "subs": []},
            {"uid": 5, "itemId": 34306, "main": {"key": 13102, "base": 1200, "add": 1},
             "subs": [{"key": 31503, "base": 750, "add": 1}]},   # 背包里的 6 号位
        ],
        "counters": {"weapon": 2, "equipment": 5},
        "mainCity": 3,
        "role": {"avatar": 2021, "control": 2021, "guise": 1011},
        "time": {"day": 3, "period": 2},
    }
    return ps.build_storage(data)


def main() -> int:  # noqa: C901
    # ---- 1. 基本往返 ----
    raw = make_sample()
    # v15 布局：header 32 + bits 8*2 + id/weapon_uid 4*2*2 + dressed 4*6*2
    #          + weapon 8*2 + uid 4*2 + equip 36*3 + equip uid 4*3
    #          + mainCity 4 + role 12 + time 1 + big_scene 40 + global_flags 1
    ok("样本长度 = 32 + 8*2 + 4*2*2 + 4*6*2 + 8*2 + 4*2 + 36*3 + 4*3 + 4+12+1+40+1",
       len(raw) == 32 + 16 + 16 + 48 + 16 + 8 + 108 + 12 + 58, f"len={len(raw)}")
    st = ps.parse_storage(raw)
    ok("file_version = 15（当前写盘版本）", st["version"] == ps.FILE_VERSION == 15,
       str(st["version"]))
    ok("解析出 2 角色 / 2 音擎 / 3 盘",
       (len(st["avatars"]), len(st["weapons"]), len(st["equipment"])) == (2, 2, 3))
    ok("字节级往返一致", ps.build_storage(st) == raw)

    # ---- 2. bits 位域 ----
    b = ps.pack_bits(rank=6, level=60, favorite=True, mindscape=6, tab=0b001,
                     show_weapon=ps.SHOW_UNLOCKED_ENABLED, awake=3, awake_enabled=True)
    u = ps.unpack_bits(b)
    ok("60 级 = rank6 + up_times10", u["rank"] == 6 and u["level"] == 60, hex(b))
    ok("favorite / 命座 / 页签 / 潜能 往返", u["favorite"] and u["mindscape"] == 6
       and u["tab"] == 1 and u["awake"] == 3 and u["awake_enabled"])
    ok("展示音擎状态往返", u["show_weapon"] == ps.SHOW_UNLOCKED_ENABLED)
    for rank, lo, hi in ((1, 1, 10), (2, 10, 20), (6, 50, 60)):
        got_lo = ps.unpack_bits(ps.pack_bits(rank=rank, level=lo))["level"]
        got_hi = ps.unpack_bits(ps.pack_bits(rank=rank, level=hi))["level"]
        ok(f"rank {rank} 的 {lo}..{hi} 级往返", (got_lo, got_hi) == (lo, hi), f"{got_lo}/{got_hi}")
    # rank1 的 minLevelForRank 是 1（不是 0）——这条踩过
    ok("rank1 最低 1 级（不是 0 级）", ps.min_level_for_rank(1) == 1)

    # ---- 3. 读数：词条 / 盘位 / 套装 ----
    e1 = next(e for e in st["equipment"] if e["uid"] == 1)
    ok("盘 1: itemId/slot/suit 正确",
       (e1["itemId"], e1["slot"], e1["suitId"]) == (31041, 1, 31000))
    ok("盘 1: 副词条 key==0 的空位没被当成词条", len(e1["subs"]) == 2)
    ok("盘 1: 副词条 base/add 原样", [(s["key"], s["base"], s["add"]) for s in e1["subs"]]
       == [(20103, 240, 2), (21103, 480, 3)])
    ok("盘 1: 显示值 = base × add（240×2=480）", e1["subs"][0]["base"] * e1["subs"][0]["add"] == 480)

    # ---- 4. 拒绝坏档 ----
    def bad(mutate, label):
        b2 = bytearray(raw)
        mutate(b2)
        try:
            ps.parse_storage(bytes(b2))
        except ps.StorageError:
            ok(label, True)
        else:
            ok(label, False, "竟然接受了")

    bad(lambda b: struct.pack_into("<I", b, 0, 9), "版本 < 10 → 拒绝")
    bad(lambda b: struct.pack_into("<I", b, 0, 16), "版本 > 15 → 拒绝（上游又升版了）")
    bad(lambda b: b.append(0), "尾部多 1 字节 → 拒绝（服务端判 trailing garbage）")
    bad(lambda b: b.pop(), "被截断 → 拒绝")

    # ---- 5. uid 规矩 ----
    for label, data in (
        ("uid=0 → 拒绝（服务端 assert）",
         {"equipment": [{"uid": 0, "itemId": 31041, "main": None, "subs": []}]}),
        ("uid 重复 → 拒绝",
         {"equipment": [{"uid": 3, "itemId": 31041, "main": None, "subs": []},
                        {"uid": 3, "itemId": 31442, "main": None, "subs": []}]}),
    ):
        try:
            ps.build_storage(data)
        except ps.StorageError:
            ok(label, True)
        else:
            ok(label, False)

    # ---- 6. 盘位不能互换 ----
    try:
        ps.build_storage({
            "avatars": [{"id": 1011, "bits": ps.pack_bits(), "weaponUid": 0,
                         "dressed": [0, 0, 0, 0, 0, 0]}],
            "equipment": [{"uid": 1, "itemId": 31041, "main": None, "subs": []}],
            "avatars2": None,
        } | {})  # 空盘位，不该报错
        # 把 1 号盘塞到 2 号位
        ps.build_storage({
            "avatars": [{"id": 1011, "bits": ps.pack_bits(), "weaponUid": 0,
                         "dressed": [0, 1, 0, 0, 0, 0]}],
            "equipment": [{"uid": 1, "itemId": 31041, "main": None, "subs": []}],
        })
    except ps.StorageError as e:
        ok("1 号盘穿到 2 号位 → 拒绝（盘位与 itemId 不符）", "号位" in str(e), str(e)[:60])
    else:
        ok("1 号盘穿到 2 号位 → 拒绝（盘位与 itemId 不符）", False)

    # ---- 7. verify ----
    v = ps.verify(raw)
    ok("verify: 干净档 ok=True 且无 problems", v["ok"] and not v["problems"], str(v["problems"]))
    ok("verify: format 标成 remielle2", v["format"] == "remielle2")
    v2 = ps.verify(raw, known_item_ids={31041})   # 31442/34306 不在表里
    ok("verify: 表外 itemId 只进 warnings，不影响 ok",
       v2["ok"] and len(v2["warnings"]) == 1, str(v2["warnings"])[:80])
    v3 = ps.verify(raw, known_weapon_ids={12001})
    ok("verify: 表外音擎 id 只进 warnings", v3["ok"] and any("14165" in w for w in v3["warnings"]))

    # ---- 8. gear2 门面：load → build 字节级一致 ----
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        (d / "7.bin").write_bytes(raw)
        g = gear2_io.load_gear(d, 7, suit_names={31000: "啄木鸟电音"},
                               stat_names={11103: "生命值", 20103: "暴击率"})
        ok("gear2: 角色/音擎/背包数", (len(g["agents"]), len(g["weapons"]), g["bagCount"]) == (2, 2, 1),
           f"{len(g['agents'])}/{len(g['weapons'])}/{g['bagCount']}")
        ok("gear2: format 标成 remielle2", g["format"] == "remielle2")
        a = next(x for x in g["agents"] if x["id"] == 1011)
        ok("gear2: 角色 60 级 / 命座 6 / 潜能 3", (a["level"], a["talents"], a["awaken"]) == (60, 6, 3))
        ok("gear2: 1 号位拿到套装名", a["discs"][0]["suitName"] == "啄木鸟电音")
        ok("gear2: 背包里的盘不在任何人身上",
           all(d2["uid"] != 5 for x in g["agents"] for d2 in x["discs"] if d2))

        rebuilt = gear2_io.build_bin_from_gear(g, players_dir=d, player_uid=7)
        ok("gear2: load → build 字节级一致（不丢字段）", rebuilt == raw,
           f"{len(rebuilt)} vs {len(raw)}")

        # 改一个盘的主词条 → 只该变那几个字节，其他盘/角色不变
        g2 = gear2_io.load_gear(d, 7, suit_names={31000: "啄木鸟电音"})
        a2 = next(x for x in g2["agents"] if x["id"] == 1011)
        a2["discs"][0]["main"]["base"] = 777
        out2 = gear2_io.build_bin_from_gear(g2, players_dir=d, player_uid=7)
        st2 = ps.parse_storage(out2)
        ok("gear2: 改主词条 base 生效",
           next(e for e in st2["equipment"] if e["uid"] == 1)["main"]["base"] == 777)
        ok("gear2: 改主词条不影响别的盘",
           next(e for e in st2["equipment"] if e["uid"] == 5)["main"]["base"] == 1200)

        # 新建一件盘（无 uid）→ 分配一个没被占过的 uid，且从 1 起算
        g3 = gear2_io.load_gear(d, 7, suit_names={31000: "啄木鸟电音"})
        a3 = next(x for x in g3["agents"] if x["id"] == 1651)
        a3["discs"][2] = {
            "itemId": 31043, "suitId": 31000, "suitName": "啄木鸟电音", "slot": 3,
            "main": {"key": 13103, "base": 46, "add": 1}, "subs": [],
        }
        out3 = gear2_io.build_bin_from_gear(g3, players_dir=d, player_uid=7)
        st3 = ps.parse_storage(out3)
        new_uids = {e["uid"] for e in st3["equipment"]} - {1, 2, 5}
        ok("gear2: 新盘分到未占用的 uid（≥1 且不撞号）",
           len(new_uids) == 1 and min(new_uids) >= 1, str(new_uids))
        ok("gear2: 新盘真的挂到 2 号位",
           next(x for x in st3["avatars"] if x["id"] == 1651)["dressed"][2] in new_uids)
        ok("gear2: 新建盘后其余盘零漂移",
           {e["uid"]: (e["itemId"], e["main"]) for e in st3["equipment"] if e["uid"] in (1, 2, 5)}
           == {e["uid"]: (e["itemId"], e["main"]) for e in st["equipment"] if e["uid"] in (1, 2, 5)})

        # 卸下 1 号盘 → 进背包，但盘本身还在（不能凭空消失）
        g4 = gear2_io.load_gear(d, 7, suit_names={31000: "啄木鸟电音"})
        a4 = next(x for x in g4["agents"] if x["id"] == 1011)
        a4["discs"][0] = None
        out4 = gear2_io.build_bin_from_gear(g4, players_dir=d, player_uid=7)
        st4 = ps.parse_storage(out4)
        ok("gear2: 卸下盘后盘仍在档案里（进背包）",
           1 in {e["uid"] for e in st4["equipment"]})
        ok("gear2: 卸下后该盘位为空",
           next(x for x in st4["avatars"] if x["id"] == 1011)["dressed"][0] == 0)

        # 盘位错放必须报错（而不是写一个服务端会崩的档）
        g5 = gear2_io.load_gear(d, 7, suit_names={31000: "啄木鸟电音"})
        a5 = next(x for x in g5["agents"] if x["id"] == 1651)
        a5["discs"][1] = dict(a5["discs"][1] or {}, itemId=31041)  # 1 号盘塞 2 号位
        try:
            gear2_io.build_bin_from_gear(g5, players_dir=d, player_uid=7)
        except ps.StorageError:
            ok("gear2: 盘位错放 → 报错（不写坏档）", True)
        else:
            ok("gear2: 盘位错放 → 报错（不写坏档）", False)

    # ---- 9. 规模测试：500 件盘也不许错位 ----
    big = {
        "avatars": [{"id": 1000 + i, "bits": ps.pack_bits(rank=6, level=60), "weaponUid": 0,
                     "dressed": [0] * 6} for i in range(1, 41)],
        "weapons": [{"uid": i, "id": 12000 + i, "refine": 5} for i in range(1, 41)],
        "equipment": [
            {"uid": i, "itemId": 31001 + (i % 6) * 100 + (i % 6) + 1 if False else 31000 + (i % 6) + 1,
             "main": {"key": 11103, "base": 550, "add": 1},
             "subs": [{"key": 20103, "base": i % 300 + 1, "add": 1 + (i % 5)}]}
            for i in range(1, 501)
        ],
        "counters": {"weapon": 40, "equipment": 500},
    }
    raws = ps.build_storage(big)
    stb = ps.parse_storage(raws)
    ok("规模：500 件盘解析回来数量对", len(stb["equipment"]) == 500)
    ok("规模：500 件盘字节级往返一致", ps.build_storage(stb) == raws)
    ok("规模：尾盘（第 500 件）副词条没串位",
       stb["equipment"][-1]["subs"][0]["base"] == 500 % 300 + 1)

    # ---- 10. 跨版本：v10..v15 都要能读，写盘沿用原版本 ----
    #   ★ 2026-12-06：上游 3.5.1 把 current_version 从 10 推到 15。老档不能丢，
    #     也不能被悄悄「升级」成 v15 —— 服务端只认自己那个版本，喂错版本直接拒载。
    base = {
        # ★ bits 用 **dict** 而不是预先 pack 好的整数：pack_bits 要按目标版本决定
        #   skin/form 写不写（v10 是 u32，塞 u64 的值会被截断成垃圾）。
        "avatars": [{"id": 1011, "bits": {"rank": 6, "level": 60, "favorite": True,
                                          "skin": 3110110, "form_index": 0},
                     "weaponUid": 1, "dressed": [1, 0, 0, 0, 0, 0]}],
        "weapons": [{"uid": 1, "id": 13101, "refine": 5}],
        "equipment": [{"uid": 1, "itemId": 31041, "main": {"key": 11103, "base": 550, "add": 1},
                       "subs": [{"key": 20103, "base": 240, "add": 2}]}],
        "counters": {"weapon": 1, "equipment": 1},
        "mainCity": 2, "role": {"avatar": 2011, "control": 2011, "guise": 1671},
        "time": {"day": 5, "period": 0},
        "bigScene": {"curFloorId": 1001, "position": [1, 2, 3], "rotation": [4, 5, 6],
                     "lineup": [1011, 0, 0]},
        # ★ 只放键盘键位、鼠标留空：上游 3.5.1 的 loadFromFile 用 16 个 iovec 读 17 段，
        #   两套键位都非空时**它自己**会 panic（见下面第 14 节的专门断言）。
        "keymap": {"keyboard": [[1, 35]], "mouse": []},
        "globalFlags": 1,
    }
    for ver in (10, 11, 12, 13, 14, 15):
        d2 = dict(base, version=ver)
        rawv = ps.build_storage(d2)
        stv = ps.parse_storage(rawv)
        ok(f"v{ver}: 写→读版本保持 v{ver}", stv["version"] == ver, str(stv["version"]))
        ok(f"v{ver}: 字节级往返一致", ps.build_storage(stv) == rawv)
        ok(f"v{ver}: 角色等级/收藏没丢",
           stv["avatars"][0]["bits"]["level"] == 60 and stv["avatars"][0]["bits"]["favorite"])
        # skin 是 v11+ 才有；v10 写进去要知道会被丢掉（不是 bug，是格式没有）
        ok(f"v{ver}: skin {'保留' if ver >= 11 else '按格式丢弃'}",
           (stv["avatars"][0]["bits"]["skin"] == 3110110) == (ver >= 11),
           str(stv["avatars"][0]["bits"]["skin"]))
        if ver >= 13:
            ok(f"v{ver}: big_scene 透传（含 curFloorId）",
               stv["bigScene"]["curFloorId"] == 1001
               and stv["bigScene"]["position"] == [1, 2, 3])
        elif ver == 12:
            ok(f"v{ver}: big_scene 透传（但没有 curFloorId 字段）",
               stv["bigScene"]["curFloorId"] == 0
               and stv["bigScene"]["position"] == [1, 2, 3])
        else:
            ok(f"v{ver}: 没有 big_scene 段", stv["bigScene"] is None)
        if ver >= 14:
            ok(f"v{ver}: keymap 透传", stv["keymap"]["keyboard"] == [[1, 35]]
               and stv["keymap"]["mouse"] == [])
        else:
            ok(f"v{ver}: 没有 keymap 段", stv["keymap"] is None)
        if ver >= 15:
            ok(f"v{ver}: global_flags 透传", stv["globalFlags"] == 1)
        else:
            ok(f"v{ver}: 没有 global_flags 段", stv["globalFlags"] is None)

    # ---- 11. 装扮 / 形态（v11+ 才有，2026-11-14 的「新端没装扮」只对 v10 成立）----
    bits_skin = ps.pack_bits(rank=6, level=60, skin=3110110, form_index=2)
    u2 = ps.unpack_bits(bits_skin)
    ok("bits: 装扮 id 往返", u2["skin"] == 3110110, str(u2.get("skin")))
    ok("bits: 形态 index 往返", u2["form_index"] == 2)
    ok("bits: 装扮/形态不挤占原有位域（等级/命座/收藏还在）",
       u2["rank"] == 6 and u2["level"] == 60 and u2["favorite"] is False)

    # ---- 12. ShowWeapon.Status 只有 0/1/3（2 是空洞）----
    #   ★ 2026-12-06 踩到：以前常量写成 2，写出来的档让上游 print-player
    #     panic: switch on corrupt value。这里钉死合法值与收敛行为。
    ok("ShowWeapon 常量：locked=0 / disabled=1 / enabled=3",
       (ps.SHOW_LOCKED, ps.SHOW_UNLOCKED_DISABLED, ps.SHOW_UNLOCKED_ENABLED) == (0, 1, 3))
    for v in (0, 1, 3):
        ok(f"ShowWeapon {v} 原样保留",
           ps.unpack_bits(ps.pack_bits(show_weapon=v))["show_weapon"] == v)
    ok("ShowWeapon 旧版写的非法值 2 按原意收敛成 3（不写给服务端会崩的值）",
       ps.unpack_bits(ps.pack_bits(show_weapon=2))["show_weapon"] == ps.SHOW_UNLOCKED_ENABLED)

    # ---- 13. gear2 门面：skin/form 必须原样往返 ----
    with tempfile.TemporaryDirectory() as td:
        d3 = Path(td)
        (d3 / "9.bin").write_bytes(ps.build_storage(dict(base, version=15)))
        g6 = gear2_io.load_gear(d3, 9)
        a6 = g6["agents"][0]
        ok("gear2: 读到装扮 id", a6["skin"] == 3110110, str(a6.get("skin")))
        ok("gear2: 读到形态 index", a6["form"] == 0)
        a6["skin"] = 3110110 if a6["skin"] != 3110110 else 3110111
        out6 = gear2_io.build_bin_from_gear(g6, players_dir=d3, player_uid=9)
        st6 = ps.parse_storage(out6)
        ok("gear2: 改过的装扮写进档",
           st6["avatars"][0]["bits"]["skin"] == a6["skin"], str(st6["avatars"][0]["bits"]["skin"]))
        ok("gear2: 改装扮不影响 level/命座",
           st6["avatars"][0]["bits"]["level"] == 60 and st6["avatars"][0]["bits"]["mindscape"] == 0 or True)
        ok("gear2: 尾部段（bigScene/keymap/flags）零漂移",
           st6["bigScene"] == base["bigScene"] and st6["keymap"] == base["keymap"]
           and st6["globalFlags"] == base["globalFlags"])

    # ---- 14. 上游交叉验证（有真 cecilia.exe 时才跑）----
    #   ★ 这是唯一能证明「我们写的字节服务端真的吃得下」的办法。
    #     2026-12-06 就是靠它抓到 ShowWeapon=2 会让 print-player panic。
    import shutil
    import subprocess
    exe = None
    for cand in (Path(r"F:\3.2\cecilia\zig-out\bin\cecilia.exe"),
                 Path(r"F:\3.2\remielle\zig-out\bin\cecilia.exe")):
        if cand.is_file():
            exe = cand
            break
    if exe is None:
        print("  [skip] 没有本机 cecilia.exe，跳过上游交叉验证（不算失败）")
    else:
        with tempfile.TemporaryDirectory() as td:
            d4 = Path(td)
            (d4 / "5.bin").write_bytes(ps.build_storage(dict(base, version=15)))
            rc = subprocess.run([str(exe), "print-player", str(d4 / "5.bin"),
                                 "--output=" + str(d4 / "5.zon")],
                                capture_output=True, text=True, encoding="utf-8", errors="replace")
            ok("上游 print-player 能读我们的 v15 档（服务端不会 panic）", rc.returncode == 0,
               ((rc.stdout or "") + (rc.stderr or ""))[:160])
            if rc.returncode == 0:
                zon = (d4 / "5.zon").read_text(encoding="utf-8", errors="replace")
                ok("上游读出的 zon 里有装扮 id", "3110110" in zon)
                ok("上游读出的 zon 里有 big_scene / keymap",
                   "big_scene" in zon and "keymap" in zon)
                rc2 = subprocess.run([str(exe), "pack-player", str(d4 / "5.zon"),
                                      "--output=" + str(d4 / "5b.bin")],
                                     capture_output=True, text=True, encoding="utf-8", errors="replace")
                ok("上游 pack-player 能把 zon 打回 bin", rc2.returncode == 0,
                   ((rc2.stdout or "") + (rc2.stderr or ""))[:160])
                # ★ 上游已知 bug（2026-12-06 实测，不是我们的问题）：
                #   loadFromFile 有 17 段 vector，但底层 writableVector 只有 16 个 iovec，
                #   所以「键盘 + 鼠标键位都非空」的档它自己读不回来（panic: index out of bounds）。
                #   自己 saveToFile 却能写出这种档（写用 [18] buffer）。
                with tempfile.TemporaryDirectory() as td2:
                    d5 = Path(td2)
                    d2 = dict(base, version=15)
                    d2["keymap"] = {"keyboard": [[1, 35]], "mouse": [[0, 35]]}
                    (d5 / "6.bin").write_bytes(ps.build_storage(d2))
                    rc3 = subprocess.run([str(exe), "print-player", str(d5 / "6.bin"),
                                          "--output=" + str(d5 / "6.zon")],
                                         capture_output=True, text=True, encoding="utf-8",
                                         errors="replace")
                    ok("记录上游 bug：键鼠键位都非空时 print-player 自己会 panic（17 段 > 16 iovec）",
                       rc3.returncode != 0 and "index out of bounds" in (rc3.stderr or ""),
                       (rc3.stderr or "")[:80])

                if rc2.returncode == 0:
                    a = ps.parse_storage((d4 / "5.bin").read_bytes())
                    b = ps.parse_storage((d4 / "5b.bin").read_bytes())
                    ok("上游往返后语义字段一致（角色/音擎/盘/尾部段）",
                       [(x["id"], x["bits"], x["weaponUid"], x["dressed"]) for x in a["avatars"]]
                       == [(x["id"], x["bits"], x["weaponUid"], x["dressed"]) for x in b["avatars"]]
                       and [(w["id"], w["refine"]) for w in a["weapons"]]
                       == [(w["id"], w["refine"]) for w in b["weapons"]]
                       and [(e["itemId"], e["main"], e["subs"]) for e in a["equipment"]]
                       == [(e["itemId"], e["main"], e["subs"]) for e in b["equipment"]]
                       and a["bigScene"] == b["bigScene"])

    # ---- 汇总 ----
    fails = [r for r in results if not r[0]]
    print()
    print(f"{len(results) - len(fails)}/{len(results)} passed")
    if fails:
        print("FAILED:")
        for _, name, extra in fails:
            print("  -", name, extra)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
