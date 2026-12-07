# -*- coding: utf-8 -*-
"""migrate_legacy.py —— 旧端（USD_<uid>.bin，protobuf）→ 新端（cecilia <uid>.bin）转换器。

## 为什么要有它

2026-12-06 之前的结论是「旧端存档不能转新端，字段对不上」——
但那是把「**有些字段新端没有**」说成了「**整份档转不了**」。
用户的原话：「你把旧格式改成新格式啊。转不了的就丢了，难道新端玩不了装备命座武器自定义吗」。

事实上**能搬的东西大部分都在**：

| 旧端 AvatarItemSave | 新端 Storage.Avatar | 说明 |
|---|---|---|
| id (1) | id | 角色 id |
| level (2) | bits.level（反推 up_times） | 等级 |
| rank (4) | bits.rank | 阶（1..6） |
| **talents (5)** | **bits.mindscape** | ★ 就是命座（旧端叫 talents，新端叫 mindscape） |
| fav (7) | bits.favorite | 收藏 |
| skin (9) | bits.dressed_skin_id | 装扮（v11+） |
| form_id (17) | bits.form_index | 形态（v12+） |
| awake_avail (12) / awake_en (13) | bits.awake_enabled | 潜能激发开关 |
| show_weapon (16) | bits.show_weapon | 展示音擎（0/1/3，2 收敛） |
| weapon_uid (10) | weaponUid | 戴哪把音擎 |
| equipment_uids (11) | dressed[6] | 六个盘位 |

| 旧端 WeaponItemSave | 新端 weapons |
|---|---|
| uid / id / refine | uid / id / refine |
| level / star | **新端没有**（服务端写死 60 / 5）→ 丢 |

| 旧端 EquipItemSave | 新端 equipment |
|---|---|
| uid / id(itemId) / properties | uid / itemId / main+subs（key/base/add 完全同构） |
| level / star | **新端没有**（写死 15 / 5）→ 丢 |

**真正转不了、只能丢的**（新端存储里根本没这些字段，不是我们不想转）：
角色的 skills[7]（技能等级）、buddy（邦布养成）、hall/mctime/team/accessory 四个段、
驱动盘/音擎的 level+star。

## uid 怎么处理

旧端 uid 是「背包 uid + 基址」：音擎 +0x010000、驱动盘 +0x020000。
新端要求音擎 uid 与盘 uid **各自从 1 起、不能是 0、各自唯一**。
所以转换时**按原顺序重新编号**（保持稳定顺序），角色身上的引用同步改。
这样「谁戴着哪把/哪件」的关系完整保留 —— 这才是用户在意的。

## 用法

    python migrate_legacy.py <旧档.bin> --uid 666              # 预览（不写盘）
    python migrate_legacy.py <旧档.bin> --uid 666 --write      # 写到存档目录 <uid>.bin
    python migrate_legacy.py <旧档.bin> --uid 666 --out x.bin  # 写到指定文件

写盘前会先跑一遍 player_storage.verify()；新端服务端认不认另说，**结构坏了一定先拦**。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import gen_usd
import player_storage as ps

_AWAKE_CACHE: dict = {}

WEAPON_UID_BASE = gen_usd.WEAPON_UID_BASE
EQUIP_UID_BASE = gen_usd.EQUIP_UID_BASE


def _first(msg: dict, field: int, default=0):
    """取第一个值。

    ★★ 2026-12-06 踩到：旧端**背包 uid 是从 0 开始的**（0..366 / 0..69），
      而角色引用里 0 就代表「这一位没穿东西」。所以绝对不能把 0 当成「没读到」
      —— 我第一版用 `v or default` 的写法，把所有 uid=0 的条目都映射成了 0，
      结果 43 个角色的盘位全变成 1（最后一件）。
      这里严格区分「字段不存在」和「字段值是 0」。
    """
    vals = msg.get(field)
    if not vals:
        return default
    v = vals[0][1]
    return v if isinstance(v, (int, bool)) else default


def _entries(msg: dict, field: int) -> list[dict]:
    """旧端的 repeated 段是「套了一层 wrapper」。

    ★ 2026-12-06 踩到：直接遍历 msg[2] 只拿到 0 个角色 —— 因为
      PlayerSave.avatar(field 2) 里还有一层 wrapper（field 1 = repeated AvatarItemSave），
      跟 gear_io 里 \`parse_message(msg[2][0][1]).get(1, [])\` 一个写法。
      音擎/驱动盘同理。这里统一收口，别在调用点各写一遍。
    """
    out = []
    for _wire, raw in msg.get(field) or []:
        if not isinstance(raw, (bytes, bytearray)):
            continue
        inner = gen_usd.parse_message(bytes(raw))
        rows = inner.get(1)
        if rows is None:
            # 有的段直接把条目平铺在这一层
            out.append(inner)
            continue
        for _w2, item in rows:
            if isinstance(item, (bytes, bytearray)):
                out.append(gen_usd.parse_message(bytes(item)))
    return out


def _props(entry: dict) -> list[tuple[int, int, int]]:
    """EquipProperty 列表 → [(key, base, add)]。"""
    out = []
    rows = entry.get(5)
    if not isinstance(rows, list):
        return out
    for _wire, raw in rows:
        if not isinstance(raw, (bytes, bytearray)):
            continue
        m = gen_usd.parse_message(bytes(raw))
        out.append((_first(m, 1), _first(m, 2), _first(m, 3)))
    return out


def _awaken_avatars() -> set[int]:
    """**新端** AvatarSpecialAwakenTemplateTb 里有哪些角色（只有这些允许有潜能激发层数）。

    ★ 2026-12-07：cecilia 的 Zon.zig 会校验 `getByAvatarIdAndIndex(avatar, level) != null`，
      没有模板还带层数 = avatar_awake_level_invalid，整档读不进去。
      优先读新端模板；读不到才退回 data.json 的 awakenAgentIds（旧端口径）。
    """
    cached = _AWAKE_CACHE.get("ids")
    if cached is not None:
        return cached
    ids: set[int] = set()
    try:
        import template_tb
        cfg_path = ROOT / "config.json"
        root = ""
        if cfg_path.is_file():
            root = json.loads(cfg_path.read_text(encoding="utf-8-sig")).get("cecilia") or ""
        if root:
            tb = Path(root) / "assets" / "TemplateTb" / "AvatarSpecialAwakenTemplateTb.bin"
            if tb.is_file():
                ids = {int(r["avatarId"]) for r in template_tb.avatar_special_awaken(tb.parent)}
    except Exception:  # noqa: BLE001
        ids = set()
    if not ids:
        try:
            ids = {int(x) for x in (json.loads(
                (ROOT / "data.json").read_text(encoding="utf-8-sig")).get("awakenAgentIds") or [])}
        except Exception:  # noqa: BLE001
            ids = set()
    _AWAKE_CACHE["ids"] = ids
    return ids

def convert(legacy_raw: bytes, player_uid: int = 666) -> tuple[dict, dict]:
    """旧端 protobuf → 新端 build_storage 的 data 结构。"""
    msg = gen_usd.parse_message(legacy_raw)
    if 2 not in msg:
        raise ValueError("这不像旧端存档：没有 avatar 段（field 2）")

    weapons = []
    w_old_to_new: dict[int, int] = {}
    for w in _entries(msg, 3):
        old_uid = _first(w, 1)
        new_uid = len(weapons) + 1
        w_old_to_new[old_uid] = new_uid
        weapons.append({
            "uid": new_uid,
            "id": _first(w, 2),
            "refine": max(1, min(5, _first(w, 5, 1) or 1)),
        })

    equips = []
    e_old_to_new: dict[int, int] = {}
    dropped_disc_star = 0
    for e in _entries(msg, 4):
        old_uid = _first(e, 1)
        item_id = _first(e, 2)
        new_uid = len(equips) + 1
        e_old_to_new[old_uid] = new_uid
        props = _props(e)
        if _first(e, 4):
            dropped_disc_star += 1
        def _as_dict(t):
            k, b, ad = t
            return {"key": int(k), "base": int(b), "add": int(ad)}
        equips.append({
            "uid": new_uid,
            "itemId": item_id,
            "main": _as_dict(props[0]) if props else {"key": 0, "base": 0, "add": 0},
            "subs": [_as_dict(t) for t in props[1:5]],
        })

    avatars = []
    dropped = {"skills": 0, "buddy": bool(msg.get(5)), "extra_sections": []}
    for fid in (6, 8, 9, 10):
        if msg.get(fid):
            dropped["extra_sections"].append(fid)
    unmapped_weapon = unmapped_equip = 0
    for a in _entries(msg, 2):
        aid = _first(a, 1)
        if not aid:
            continue
        if a.get(8):
            dropped["skills"] += 1
        level = _first(a, 2) or 1
        rank = _first(a, 4) or 1
        mindscape = _first(a, 5)
        # 潜能激发层数：优先 awake_material_count(15)，回退 awake_id(14) 的低两位+1
        #   （和 gear_io.load_gear 同一套口径，别在两边写出不同结果）
        awake_level_raw = _first(a, 15)
        if not isinstance(awake_level_raw, int) or awake_level_raw == 0:
            aid14 = _first(a, 14)
            if isinstance(aid14, int) and aid14:
                awake_level_raw = (aid14 % 100) + 1
        # ★ 角色身上存的是**协议 uid** = 背包 uid + 基址（音擎 +0x010000 / 盘 +0x020000），
        #   而音擎/驱动盘自己的 uid 是 0 起的背包序号 —— 必须先减基址再查表。
        #   （2026-12-06 实测：43 个音擎引用、236 个盘引用，减基址后 100% 命中。）
        raw_w = _first(a, 10)
        if raw_w == 0:
            wu = 0                      # 没戴音擎
        else:
            old_w = raw_w - WEAPON_UID_BASE if raw_w >= WEAPON_UID_BASE else raw_w
            wu = w_old_to_new.get(old_w, 0)
            if not wu:
                unmapped_weapon += 1
        slots = []
        for _w2, v in (a.get(11) or [])[:6]:
            if not isinstance(v, int):
                continue
            # ★ 协议 uid 0 也可能合法？不 —— 角色盘位 0 表示空格；但"背包 uid 0"的盘
            #   在旧端是真实存在的（uid 从 0 起），它的协议 uid 是 EQUIP_UID_BASE+0。
            #   所以判空要看**原始值是否为 0**，不能看减基址后的结果。
            if v == 0:
                slots.append(0)
                continue
            old_e = v - EQUIP_UID_BASE if v >= EQUIP_UID_BASE else v
            nu = e_old_to_new.get(old_e, 0)
            if not nu:
                unmapped_equip += 1
            slots.append(nu)
        while len(slots) < 6:
            slots.append(0)
        # ★★★ 2026-12-07 真 bug（做「新端种子档」时被 cecilia 当场抓出来）：
        #   旧端的 awake_enabled(field 13) 在**没有 awake 模板的角色**上也可能为 true
        #   （老存档里 8 个角色的 f13=1、f14/f15=0 → 潜能激发「已启用但 0 层」）。
        #   而新端 `Player/Zon.zig` 明确拒绝这种状态：
        #       if (avatar_zon.awake.enabled and avatar_zon.awake.level == 0)
        #           return diag.fail(.avatar_awake_enable_invalid, ...)
        #   实测 `cecilia.exe pack-player` 报：avatar "Koleda" awake cannot be enabled。
        #   → 转出来这种档**服务端根本读不进去**。所以：没层数就一并把开关关掉，
        #     并且只对有模板的角色的 field 12/13 才认（新端也是按模板判断能不能激发）。
        awake_level = max(0, min(6, int(awake_level_raw or 0)))
        want_awake = bool(_first(a, 13) or _first(a, 12))
        # ★ 还要过一遍**新端模板**：cecilia 的 Zon.zig 会拒绝「有层数但模板里没有」的角色
        #   （avatar_awake_level_invalid）。旧端存档里有 6 个角色记着 6 层，而新端
        #   AvatarSpecialAwakenTemplateTb 里根本没有它们（1341/1441/1471/1551/1651/1671）——
        #   原样搬过去 = 服务端读档失败。这条只能丢，并且如实报出来。
        if awake_level and int(aid) not in _awaken_avatars():
            dropped["awake_no_template"] = dropped.get("awake_no_template", 0) + 1
            awake_level = 0
        awake_enabled = bool(want_awake and awake_level > 0)
        if want_awake and not awake_enabled:
            dropped["awake_switch"] = dropped.get("awake_switch", 0) + 1
        avatars.append({
            "id": int(aid),
            "bits": {
                "rank": max(1, min(6, int(rank))),
                "level": max(1, min(60, int(level))),
                "favorite": bool(_first(a, 7)),
                "mindscape": max(0, min(6, int(mindscape))),
                # ★ 旧端潜能激发层数在 field 15（awake_material_count）/ 14（awake_id）
                "awake": awake_level,
                "awake_enabled": awake_enabled,
                "show_weapon": int(_first(a, 16) or 0),
                "skin": int(_first(a, 9) or 0),
                "form_index": int(_first(a, 17) or 0),
            },
            "weaponUid": wu,
            "dressed": slots,
        })

    slot_mismatch = []
    by_uid = {e["uid"]: e for e in equips}
    for av in avatars:
        for idx, su in enumerate(av["dressed"], start=1):
            if not su:
                continue
            iid = by_uid[su]["itemId"]
            if iid % 10 != idx:
                slot_mismatch.append((av["id"], idx, iid))

    data = {
        "version": ps.FILE_VERSION,
        "avatars": avatars,
        "weapons": weapons,
        "equipment": equips,
        "counters": {"weapon": len(weapons), "equipment": len(equips)},
    }
    report = {
        "avatars": len(avatars),
        "weapons": len(weapons),
        "equipment": len(equips),
        "mindscape_migrated": sum(1 for a in avatars if a["bits"]["mindscape"]),
        "favorite_migrated": sum(1 for a in avatars if a["bits"]["favorite"]),
        "skin_migrated": sum(1 for a in avatars if a["bits"]["skin"]),
        "form_migrated": sum(1 for a in avatars if a["bits"]["form_index"]),
        "unmapped_weapon_refs": unmapped_weapon,
        "unmapped_equip_refs": unmapped_equip,
        "dropped": dropped,
        "dropped_disc_star": dropped_disc_star,
        "slot_mismatch": slot_mismatch,
    }
    return data, report


def main() -> int:
    ap = argparse.ArgumentParser(description="旧端 USD_*.bin → 新端 cecilia <uid>.bin")
    ap.add_argument("src", help="旧端存档路径")
    ap.add_argument("--uid", type=int, default=666, help="目标玩家 uid（新端从 1 起）")
    ap.add_argument("--out", default="", help="输出文件（不给就只预览）")
    ap.add_argument("--write", action="store_true",
                    help="写到存档目录的 <uid>.bin（会先备份已有同名档）")
    a = ap.parse_args()

    src = Path(a.src)
    raw = src.read_bytes()
    data, report = convert(raw, a.uid)
    out_bytes = ps.build_storage(data)

    chk = ps.verify(out_bytes)
    print(f"源文件   : {src.name}  ({len(raw)} 字节)")
    print(f"目标 uid : {a.uid}   新档 {len(out_bytes)} 字节  v{data['version']}")
    print(f"角色 {report['avatars']} · 音擎 {report['weapons']} · 驱动盘 {report['equipment']}")
    print(f"搬过来的: 命座 {report['mindscape_migrated']} 个角色 · "
          f"收藏 {report['favorite_migrated']} · 装扮 {report['skin_migrated']} · "
          f"形态 {report['form_migrated']}")
    d = report["dropped"]
    print(f"丢掉的  : 技能等级 {d['skills']} 个角色 · 邦布 {'有' if d['buddy'] else '无'} · "
          f"额外段 {d['extra_sections'] or '无'} · 盘星级 {report['dropped_disc_star']} 件")
    if report["unmapped_weapon_refs"] or report["unmapped_equip_refs"]:
        print(f"[!] 引用没对上：音擎 {report['unmapped_weapon_refs']} · "
              f"驱动盘 {report['unmapped_equip_refs']}")
    if report["slot_mismatch"]:
        print(f"[!] 有 {len(report['slot_mismatch'])} 处盘位与 itemId 不符（旧档本来就有的）："
              f"{report['slot_mismatch'][:4]}")
    print(f"结构自检 : {'OK' if chk.get('ok') else 'FAIL ' + str(chk.get('problems'))}")
    if not chk.get("ok"):
        print("  —— 结构不过就不写盘（这是真会把服务端搞崩的错误）")
        return 2

    if a.write:
        import locate
        cfg = {}
        cp = ROOT / "config.json"
        if cp.is_file():
            cfg = json.loads(cp.read_text(encoding="utf-8-sig"))
        target = Path(locate.resolve_paths(cfg)["save_dir"])
        dst = Path(target) / f"{int(a.uid)}.bin"
        if dst.exists():
            bak = dst.with_suffix(dst.suffix + ".bak")
            bak.write_bytes(dst.read_bytes())
            print(f"已备份原档 → {bak.name}")
        dst.write_bytes(out_bytes)
        print(f"已写入   : {dst}")
    elif a.out:
        Path(a.out).write_bytes(out_bytes)
        print(f"已写入   : {a.out}")
    else:
        print("（预览模式，没写盘。要写加 --write 或 --out）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
