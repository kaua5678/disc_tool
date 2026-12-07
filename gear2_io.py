# -*- coding: utf-8 -*-
"""新端（remielle 重写版）存档的“配装 JSON”门面。

把 `player_storage.py` 的二进制结构翻译成前端已经认识的那套 gear JSON
（agents / weapons / bagDiscs / disc.main / disc.subs ...），
这样 `index.html` 不用为两套格式写两份 UI。

★ 和旧端（`gear_io.build_bin_from_gear`）的**根本区别**：
  旧端可以“没改动的段落原样返回原字节”，新端**没有这种概念**——服务端每次
  改数据都整档重写，格式里的每个字段我们都知道。所以这里一律 **parse → merge → build**，
  只要 merge 阶段不丢字段，往返就是字节级无损的（`test_player_storage.py` 守着这条）。

★ 新端**没有**的东西（别在 UI 里假装有）：
  - 驱动盘 / 音擎的 level、star（服务端 `pack.zig` 写死 15/5、60/5）
  - 角色的技能等级 skills（服务端写死 12/12/12/12/12/7/12）
  - 邦布（整个 Buddy 模块没搬过来）
"""
from __future__ import annotations

import base64
from pathlib import Path

import player_storage as ps

# ★★★ 2026-12-06：新端口径改成 cecilia（上游 2026-11-29 就改名了）。
#   老值 "remielle2" 只在**读**时认（用户草稿/config 里可能还有），写出统一用新名。
NEW_FORMAT_NAME = "cecilia"
NEW_FORMAT_ALIASES = (NEW_FORMAT_NAME, "remielle2")

# 服务端写死的常量，只为让 UI 显示得和游戏里一致
DISC_LEVEL = 15
DISC_STAR = 5
WEAPON_LEVEL = 60
WEAPON_STAR = 5
DEFAULT_SKILLS = [12, 12, 12, 12, 12, 7, 12]


def _bits_to_agent_fields(bits: dict) -> dict:
    return {
        "level": bits["level"],
        "rank": bits["rank"],
        "favorite": bits["favorite"],
        "talents": bits["mindscape"],     # 旧端叫 talents，其实是命座
        "awaken": bits["awake"],
        "awakeEnabled": bits["awake_enabled"],
        "showWeapon": bits["show_weapon"],
        "mindscapeTab": bits["tab"],
        # ★ v11+ 才有：装扮 / 形态。v10 的档读出来恒为 0，写回也写 0。
        "skin": bits.get("skin", 0),
        "form": bits.get("form_index", 0),
    }


def load_gear(players_dir: Path, player_uid: int, raw: bytes | None = None,
              suit_names: dict | None = None, stat_names: dict | None = None) -> dict:
    path = Path(players_dir) / f"{int(player_uid)}.bin"
    if raw is None:
        raw = path.read_bytes()
    st = ps.parse_storage(raw)

    suit_names = suit_names or {}
    stat_names = stat_names or {}

    weapons = []
    for w in st["weapons"]:
        weapons.append({
            "uid": w["uid"], "id": w["id"],
            "level": w["level"], "star": w["star"], "refine": w["refine"],
        })
    wmap = {w["uid"]: w for w in weapons}

    discs = {}
    for e in st["equipment"]:
        item_id = e["itemId"]
        suit = e["suitId"]
        main = e["main"]
        if main:
            main = dict(main)
            main["name"] = stat_names.get(main["key"], f"词条{main['key']}")
        subs = []
        for s in e["subs"]:
            s = dict(s)
            s["name"] = stat_names.get(s["key"], f"词条{s['key']}")
            subs.append(s)
        discs[e["uid"]] = {
            "uid": e["uid"],
            "itemId": item_id,
            "level": e["level"], "star": e["star"],
            "suitId": suit,
            "suitName": suit_names.get(suit, f"套装{suit}"),
            "slot": e["slot"],
            "main": main,
            "subs": subs,
        }

    agents = []
    worn = set()
    for a in st["avatars"]:
        slots = []
        for i, su in enumerate(a["dressed"], start=1):
            d = discs.get(su)
            if d:
                worn.add(su)
            slots.append(d)
        agents.append({
            "id": a["id"],
            "name": str(a["id"]),
            "weaponUid": a["weaponUid"],
            "weapon": wmap.get(a["weaponUid"]),
            "discs": slots,
            # 新端没有技能等级；给默认值只为让 UI 有东西显示
            "skills": list(DEFAULT_SKILLS),
            "_bits": a["bits"],
            **_bits_to_agent_fields(a["bits"]),
        })

    bag = [d for uid, d in discs.items() if uid not in worn]

    return {
        "playerUid": player_uid,
        "path": str(path),
        "size": len(raw),
        "mtime": (path.stat().st_mtime if path.exists() else None),
        "format": NEW_FORMAT_NAME,
        # 新端格式没有“未知顶层字段”，也没有邦布；这两个字段保留成空壳，
        # 让前端的老代码路径不至于报错（但 UI 里应隐藏对应面板）
        "extraFields": {},
        "origRaw": base64.b64encode(raw).decode("ascii"),
        "agents": agents,
        "weapons": weapons,
        "buddies": [],
        "bagDiscs": bag,
        "equippedCount": sum(1 for a in agents for d in a["discs"] if d),
        "bagCount": len(bag),
        "mainCity": st["mainCity"],
        "role": st["role"],
        "time": st["time"],
        # ★ 2026-12-06：v12+ 的 big_scene / v14+ 的 keymap / v15 的 global_flags，
        #   以及原档的 file_version。整块透传，build 时原样写回 —— 少带一个，
        #   整档重建就会把那一段清成默认值（和旧端 extraFields 同一个坑）。
        "version": st["version"],
        "bigScene": st["bigScene"],
        "keymap": st["keymap"],
        "globalFlags": st["globalFlags"],
    }


def _uid_allocator(used: set[int]):
    """从 1 往上找没被占的 uid（新端 0 非法，所以从 1 起）。"""
    n = 1

    def alloc() -> int:
        nonlocal n
        while n in used:
            n += 1
        used.add(n)
        return n
    return alloc


def build_bin_from_gear(payload: dict, players_dir: Path | None = None,
                        player_uid: int | None = None) -> bytes:
    """把前端 payload 合成新端存档。会**整档重建**（新端没有增量字节这回事）。

    保留原档里 payload 没提到的角色/盘/音擎：前端只提交它载入过的东西，
    所以正常不会丢；但为了保险，`origRaw` 存在时先解析出来做基底。
    """
    uid = int(player_uid if player_uid is not None else (payload.get("playerUid") or 1))

    base: dict = {}
    orig_raw = payload.get("origRaw")
    if orig_raw:
        try:
            base = ps.parse_storage(base64.b64decode(orig_raw))
        except Exception:  # noqa: BLE001
            base = {}
    elif players_dir is not None:
        p = Path(players_dir) / f"{uid}.bin"
        if p.is_file():
            try:
                base = ps.parse_storage(p.read_bytes())
            except Exception:  # noqa: BLE001
                base = {}

    base_agents = {a["id"]: a for a in base.get("avatars", [])}
    base_equips = {e["uid"]: e for e in base.get("equipment", [])}
    base_weapons = {w["uid"]: w for w in base.get("weapons", [])}

    used_eq = set(base_equips)
    used_wp = set(base_weapons)
    alloc_eq = _uid_allocator(used_eq)
    alloc_wp = _uid_allocator(used_wp)

    deleted = {int(x) for x in (payload.get("deletedIds") or [])}

    # ---- 盘：先收所有出现的盘（身上的 + 背包的）----
    equip_rows: dict[int, dict] = {}

    def put_disc(d) -> int | None:
        if not d:
            return None
        item_id = int(d.get("itemId") or 0)
        if not item_id:
            return None
        su = d.get("uid")
        su = int(su) if su not in (None, "") else None
        # ★★★ 2026-12-08（真 bug，用户报「音擎 uid 非法（0）」）：
        #   uid=0 必须和「没有 uid」同等对待 —— 新端 uid 从 1 起，0 非法。
        #   前端在空背包时加东西算出来的就是 uid=0（maxUid 初始 -1 → 0），
        #   老草稿里也存着 uid 0 的条目。以前这里只兜 None/空串，
        #   0 被原样透传到 build_storage → 报「驱动盘 uid 非法（0）」，导出/自动保存全废。
        if su is not None and su <= 0:
            su = None
        if su is not None and su in equip_rows:
            return su
        if su is None:
            # 前端新建的盘没有 uid → 分配一个新号（新端 uid 从 1 起，0 非法）
            su = alloc_eq()
        used_eq.add(su)
        main = d.get("main") or {}
        subs = []
        for s in (d.get("subs") or []):
            if s and s.get("key"):
                subs.append({
                    "key": int(s["key"]),
                    "base": int(s.get("base") or 0),
                    "add": int(s.get("add") if s.get("add") is not None else 1),
                })
        equip_rows[su] = {
            "uid": su,
            "itemId": item_id,
            "main": {
                "key": int(main["key"]),
                "base": int(main.get("base") or 0),
                "add": int(main.get("add") if main.get("add") is not None else 1),
            } if main and main.get("key") else None,
            "subs": subs,
        }
        return su

    avatar_rows = []
    for a in (payload.get("agents") or []):
        aid = int(a["id"])
        if aid in deleted:
            continue
        slots = []
        for i, d in enumerate((a.get("discs") or [])[:6], start=1):
            su = put_disc(d)
            if su is not None:
                item_id = equip_rows[su]["itemId"]
                if item_id % 10 != i:
                    # 盘位写死：宁可报错也不写出服务端会拒绝的档
                    raise ps.StorageError(
                        f"角色 {aid} 的 {i} 号位放了 itemId={item_id} 的盘"
                        f"（那是 {item_id % 10} 号位的盘，盘位不能互换）")
            slots.append(su or 0)
        while len(slots) < 6:
            slots.append(0)

        prev = base_agents.get(aid)
        bits = prev["bits"] if prev else {}
        merged = dict(bits)
        for k_src, k_dst in (("level", "level"), ("rank", "rank"),
                             ("favorite", "favorite"), ("talents", "mindscape"),
                             ("awaken", "awake"), ("awakeEnabled", "awake_enabled"),
                             ("showWeapon", "show_weapon"), ("mindscapeTab", "tab"),
                             # ★ 装扮 / 形态：漏了它们 = 在工具里改过任何字段，
                             #   游戏里的装扮就被重置成默认（和旧端 skin 同一个坑）。
                             ("skin", "skin"), ("form", "form_index")):
            if a.get(k_src) is not None:
                merged[k_dst] = a[k_src]
        merged.setdefault("rank", 1)
        merged.setdefault("level", 1)

        wu = int(a.get("weaponUid") or 0)
        avatar_rows.append({
            "id": aid,
            "bits": ps.pack_bits(**{k: merged[k] for k in (
                "rank", "level", "favorite", "mindscape", "tab",
                "show_weapon", "awake", "awake_enabled",
                "skin", "form_index") if k in merged}),
            "weaponUid": wu,
            "dressed": slots,
        })

    for d in (payload.get("bagDiscs") or []):
        put_disc(d)

    # 原档里存在、但 payload 完全没提到的盘/音擎/角色一律保留（防丢档）
    keep_ids = {a["id"] for a in avatar_rows}
    for aid, a in base_agents.items():
        if aid not in keep_ids and aid not in deleted:
            avatar_rows.append(a)

    for su, e in base_equips.items():
        equip_rows.setdefault(su, e)

    # ---- 音擎 ----
    weapon_rows: dict[int, dict] = {}
    for w in (payload.get("weapons") or []):
        wid = int(w.get("id") or 0)
        if not wid:
            continue
        wu = w.get("uid")
        wu = int(wu) if wu not in (None, "") else None
        # ★ 同上：uid=0 视为「没有 uid」（新端 uid 从 1 起）。
        #   不这么兜的话，前端空背包加出来的 uid=0 会一路透传到 build_storage 硬报错。
        if wu is not None and wu <= 0:
            wu = None
        if wu is None or (wu in weapon_rows):
            wu = alloc_wp()
        used_wp.add(wu)
        weapon_rows[wu] = {
            "uid": wu, "id": wid,
            "refine": int(w.get("refine") if w.get("refine") is not None else 1),
        }
    for wu, w in base_weapons.items():
        weapon_rows.setdefault(wu, w)

    # 角色指向的音擎必须存在，否则清零（服务端会 unwrap 崩）
    for a in avatar_rows:
        if a["weaponUid"] and a["weaponUid"] not in weapon_rows:
            a["weaponUid"] = 0

    counters = base.get("counters") or {}
    data = {
        # ★ 写盘版本：优先「原档的 file_version」，其次 payload 显式给的，最后才是当前默认。
        #   服务端只认自己那个 Header.current_version，拿 v15 的档喂 v10 的服务端会被直接拒绝。
        "version": (base.get("version") or payload.get("version") or ps.FILE_VERSION),
        "avatars": avatar_rows,
        "weapons": sorted(weapon_rows.values(), key=lambda x: x["uid"]),
        "equipment": sorted(equip_rows.values(), key=lambda x: x["uid"]),
        "counters": {
            "weapon": max([counters.get("weapon") or 0] + list(weapon_rows)),
            "equipment": max([counters.get("equipment") or 0] + list(equip_rows)),
        },
        "mainCity": payload.get("mainCity") or base.get("mainCity") or ps.DEFAULT_SECTION,
        "role": payload.get("role") or base.get("role") or {},
        "time": payload.get("time") or base.get("time") or {},
        # 整块透传（见 load_gear 的注释）：payload 有就用 payload，否则用原档
        "bigScene": payload.get("bigScene") or base.get("bigScene"),
        "keymap": payload.get("keymap") or base.get("keymap"),
        "globalFlags": (payload.get("globalFlags") if payload.get("globalFlags") is not None
                        else base.get("globalFlags")),
    }
    return ps.build_storage(data)
