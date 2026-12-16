"""Read/write equipped gear from remielle USD_<uid>.bin."""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gen_usd import (  # noqa: E402
    AWAKEN_MAX,
    DEFAULT_SAVE_DIR,
    EQUIP_UID_BASE,
    WEAPON_UID_BASE,
    encode_avatar_item,
    encode_equip_item,
    encode_property,
    f_msg,
    f_str,
    f_varint,
    json,
    parse_message,
    tag,
    enc_varint,
    _zon_text,
)

def _awaken_ids_from_data_json() -> set[int]:
    try:
        data = json.loads((Path(__file__).resolve().parent / "data.json").read_text(encoding="utf-8-sig"))
        ids = data.get("awakenAgentIds")
        if ids:
            return {int(i) for i in ids}
    except Exception:
        pass
    return set()


def _awaken_agent_ids() -> set[int]:
    """有潜能激发（AvatarSpecialAwaken）模板的角色 id（仅这些角色有该养成线）。"""
    cached = _awaken_ids_from_data_json()
    if cached:
        return cached
    text = _zon_text("AvatarSpecialAwakenTemplateTb.zon")
    import re
    return {int(m.group(1)) for m in re.finditer(r"\.avatar_id\s*=\s*(\d+)", text)}


def awaken_for(agent_id: int, value) -> int:
    """潜能激发层数：有值用原值；无值且该角色有模板 -> 满层，否则 0。"""
    if value is not None:
        try:
            return max(0, min(AWAKEN_MAX, int(value)))
        except (TypeError, ValueError):
            return 0
    return AWAKEN_MAX if agent_id in AWAKEN_AGENT_IDS else 0


AWAKEN_AGENT_IDS = _awaken_agent_ids()

SAVE_DIR = Path(DEFAULT_SAVE_DIR)

# ★★ 2026-11-14：两代 remielle 的存档格式完全不同，用这个开关路由。
#   legacy    = 旧端（remielle-legacy）`Persistent/LocalStorage/USD_<uid>.bin`（protobuf）
#   remielle2 = 新端（xeon 重写版）`remielle-storage/players/<uid>.bin`（自定义二进制）
# 由 server.py 的 apply_paths() 按 locate 探测到的端版本设置；命令行工具可以自己设。
# 具体的二进制读写在 `player_storage.py`，JSON 门面在 `gear2_io.py`。
SAVE_FORMAT = "legacy"

# ★★★ 2026-12-06：新端口径改成 cecilia（上游 2026-11-29 就改名了，
#   这里却一直叫 remielle2 = 「remielle 第 2 代」）。
#   **老值 "remielle2" 必须继续认** —— 它被写进 localStorage 草稿
#   （index.html serializeWork 存 format），只认新名会让老草稿被判成旧端
#   → 音擎/盘 uid 偏移算错 → 穿戴关系全乱（2026-12-08 真踩过）。
NEW_FORMAT = "cecilia"
NEW_FORMAT_ALIASES = (NEW_FORMAT, "remielle2")
NEW_FORMAT_VALUES = frozenset(NEW_FORMAT_ALIASES)


def is_new_edition_value(v) -> bool:
    """这个值是不是「新端」（不管它写的是 cecilia 还是老名 remielle2）。"""
    return str(v or "").strip().lower() in NEW_FORMAT_VALUES


def normalize_edition(v) -> str:
    """规范化端标识："cecilia" / "legacy" / 原样返回（认不出不瞎猜）。"""
    s = str(v or "").strip().lower()
    if s in NEW_FORMAT_VALUES:
        return NEW_FORMAT
    if s == "legacy":
        return "legacy"
    return str(v or "")


def save_path(player_uid: int) -> Path:
    """当前格式下该玩家的存档文件路径。"""
    if is_new_format():
        return SAVE_DIR / f"{int(player_uid)}.bin"
    return SAVE_DIR / f"USD_{int(player_uid)}.bin"


def is_new_format() -> bool:
    """当前 SAVE_FORMAT 是不是新端（cecilia）。

    ★ 老值 "remielle2" 继续认 —— 见 NEW_FORMAT_ALIASES 的注释。
    """
    return SAVE_FORMAT in NEW_FORMAT_VALUES


# ======================================================================
# ★★ 按**内容**认存档格式（2026-12-08）
#
# 为什么要有这一层（真 bug，朋友那台机器报的）：
#   以前「这份档是哪一代」是**看游戏服务端装没装好**推出来的
#   （locate.resolve_paths → edition_of(remielle) → SAVE_FORMAT）。
#   于是「服务端还没下好 / 正在重下」的那段时间里：
#     · 新端 v15 的种子档被当成旧端 → /api/bin/upload 直接 400 拒绝 → **不加载**；
#     · 就算硬塞进去，导出也走旧端 protobuf 重建 → 产出的文件服务端根本不认。
#   用户原话「没检测到服务器」—— 他说的其实是「工具没认出我这是新端档」。
#
#   ★ 存档格式是**文件自己的属性**，不该由「服务端在不在」决定。
#     所以这里按**文件头**判定：新端 = file_version ∈ 10..15（player_storage.LAYOUTS）；
#     旧端 = protobuf（开头几个字节是已知 magic）。
#
#   这层**只做识别**，不改 SAVE_FORMAT 全局（那是「默认走哪条路」，
#   路径探测的结果）。识别结果由调用方显式传下去。
# ======================================================================


def detect_save_format(data: bytes) -> str:
    """按**文件内容**判断这份存档是哪一代格式。

    返回 "remielle2" / "legacy" / ""（认不出来 —— 别瞎猜，让调用方走默认）。

    ★ 判据顺序有讲究：
      ① 先试新端（player_storage.LAYOUTS 对 10..15 全认）；
      ② 再看是不是旧端 protobuf 的已知开头字节；
      ③ 都不是 → 返回 ""。
    """
    try:
        raw = bytes(data)
    except (TypeError, ValueError):
        return ""
    if len(raw) < 8:
        return ""
    # ① 新端：file_version 在 10..15
    try:
        import struct as _struct

        import player_storage as ps

        ver = _struct.unpack_from("<I", raw, 0)[0]
        if ver in ps.LAYOUTS:
            return "cecilia"
        if ps._looks_like_legacy_protobuf(ver):
            return "legacy"
    except Exception:  # noqa: BLE001
        pass
    # ② 旧端 protobuf：字段 2（avatar 段）应该在
    try:
        msg = parse_message(raw)
        if 2 in msg:
            return "legacy"
    except Exception:  # noqa: BLE001
        pass
    return ""


AGENT_NAMES = {
    1011: "安比", 1021: "猫又", 1031: "妮可", 1041: "11号", 1051: "伊达里",
    1061: "可琳", 1071: "凯撒", 1081: "比利", 1091: "朱鸢?优", 1101: "珂蕾妲",
    1111: "安东", 1121: "本", 1131: "苍角", 1141: "莱卡恩", 1151: "露西",
    1161: "莱特", 1171: "伯妮丝", 1181: "丽娜", 1191: "艾莲", 1201: "悠真",
    1211: "丽娜", 1221: "柳", 1241: "朱鸢", 1251: "青衣", 1261: "简",
    1271: "赛斯", 1281: "派派", 1291: "雨果", 1301: "耀嘉音", 1311: "星见雅",
    1321: "伊芙琳", 1331: "薇薇安", 1341: "小昭", 1351: "波可娜", 1361: "扳机",
    1371: "仪玄", 1381: "零号·安比", 1391: "橘福福", 1401: "爱丽丝", 1411: "柚叶",
    1421: "潘影壶", 1431: "真真", 1441: "野野", 1451: "露琪亚", 1461: "seed",
    1471: "半月", 1481: "azural", 1491: "summer", 1501: "aria", 1511: "南宫羽",
    1521: "cissia", 1531: "sp比利", 1541: "promeia", 1551: "pyrois", 1561: "velina",
    1571: "norma", 1581: "remielle", 1591: "sigrid", 1601: "挽昼", 1611: "claret",
    1621: "pryce", 1631: "severian", 1641: "pheony", 1661: "知更鸟",
}
SUIT_NAMES = {
    31000: "啄木鸟电音", 31100: "河豚电音", 31200: "震星迪斯科", 31300: "自由蓝调",
    31400: "激素朋克", 31500: "灵魂摇滚", 31600: "摇摆爵士", 31800: "混沌爵士",
    31900: "原始朋克", 32200: "炎狱重金属", 32300: "混沌重金属", 32400: "雷暴重金属",
    32500: "极地重金属", 32600: "獠牙重金属", 32700: "折枝剑歌", 32800: "静听嘉音",
    32900: "如影相随", 33000: "法厄同之歌", 33100: "云岿如我", 33200: "山大王",
    33300: "拂晓生花", 33400: "月光骑士颂", 33500: "沧浪行歌", 33600: "流光咏叹",
    33700: "雪兔梦游仙境", 33800: "囚徒手记", 33900: "呼啸沙龙", 34000: "拂晓行纪",
    34100: "谶羽之誓", 34200: "荆棘玫瑰",
    # 3.4.1 新增；官方名未公布前先占位（data.json 里有真名时会被覆盖）
    34300: "套装 34300", 34400: "套装 34400",
}
STAT_NAMES = {
    11103: "生命值", 11102: "生命值 %", 12103: "攻击力", 12102: "攻击力 %",
    13103: "防御力", 13102: "防御力 %", 23203: "穿透值", 23103: "穿透率",
    31203: "异常精通", 31402: "异常掌控", 20103: "暴击率", 21103: "暴击伤害",
    30502: "能量自动回复", 12202: "冲击力", 31503: "物伤", 31603: "火伤",
    31703: "冰伤", 31803: "电伤", 31903: "以太伤", 32303: "风伤",
}


def _apply_names_from_data_json() -> None:
    """data.json 是资源表的单一事实来源（含 gachabase 校正过的官方套装名）。

    这里的字面量只是 data.json 缺失时的兜底——两处硬编码曾经漂移出 14 个错名
    （如 31500 显示成「坚硬磐石」实为「灵魂摇滚」），所以有 data.json 就以它为准。
    """
    try:
        data = json.loads((Path(__file__).resolve().parent / "data.json").read_text(encoding="utf-8-sig"))
    except Exception:  # noqa: BLE001
        return
    for s in data.get("suits") or []:
        try:
            SUIT_NAMES[int(s["id"])] = str(s["name"])
        except (KeyError, TypeError, ValueError):
            pass
    for st in data.get("stats") or []:
        try:
            STAT_NAMES[int(st["key"])] = str(st["label"])
        except (KeyError, TypeError, ValueError):
            pass


_apply_names_from_data_json()


def unpack_u32_list(entries: list) -> list[int]:
    """Accept repeated varint (wire 0) or packed repeated (wire 2)."""
    from gen_usd import dec_varint
    out: list[int] = []
    for wire, v in entries:
        if wire == 0:
            out.append(int(v))
        elif wire == 2 and isinstance(v, (bytes, bytearray)):
            i = 0
            while i < len(v):
                n, i = dec_varint(v, i)
                out.append(n)
    return out


def load_gear(player_uid: int = 666, raw: bytes | None = None) -> dict:
    path = SAVE_DIR / f"USD_{player_uid}.bin"
    if raw is None:
        raw = path.read_bytes()
    msg = parse_message(raw)

    weapons: dict[int, dict] = {}
    if 3 in msg:
        for _w, item in parse_message(msg[3][0][1]).get(1, []):
            im = parse_message(item)
            uid = im.get(1, [(0, 0)])[0][1]
            weapons[uid] = {
                "uid": uid,
                "id": im.get(2, [(0, 0)])[0][1],
                "level": im.get(3, [(0, 0)])[0][1],
                "star": im.get(4, [(0, 0)])[0][1],
                "refine": im.get(5, [(0, 0)])[0][1],
            }

    equips: dict[int, dict] = {}
    if 4 in msg:
        for _w, item in parse_message(msg[4][0][1]).get(1, []):
            im = parse_message(item)
            uid = im.get(1, [(0, 0)])[0][1]
            iid = im.get(2, [(0, 0)])[0][1]
            props = []
            for _pw, p in im.get(5, []):
                pm = parse_message(p)
                props.append({
                    "key": pm.get(1, [(0, 0)])[0][1],
                    "base": pm.get(2, [(0, 0)])[0][1],
                    "add": pm.get(3, [(0, 0)])[0][1],
                    "name": STAT_NAMES.get(pm.get(1, [(0, 0)])[0][1], "?"),
                })
            suit = (iid // 100) * 100
            slot = iid % 10
            equips[uid] = {
                "uid": uid,
                "itemId": iid,
                "level": im.get(3, [(0, 0)])[0][1],
                "star": im.get(4, [(0, 0)])[0][1],
                "suitId": suit,
                "suitName": SUIT_NAMES.get(suit, f"套装{suit}"),
                "slot": slot,
                "main": props[0] if props and props[0].get("key") else (props[0] if props else None),
                "subs": [p for p in props[1:] if p.get("key")],
            }

    agents = []
    if 2 in msg:
        for _w, item in parse_message(msg[2][0][1]).get(1, []):
            im = parse_message(item)
            aid = im.get(1, [(0, 0)])[0][1]
            wu = im.get(10, [(0, 0)])[0][1]
            if not isinstance(wu, int):
                wu = 0
            eqs = unpack_u32_list(im.get(11, []))
            while len(eqs) < 6:
                eqs.append(0)
            weapon = None
            if wu:
                weapon = weapons.get(int(wu) - WEAPON_UID_BASE)
            worn = []
            for p in eqs[:6]:
                worn.append(equips.get(int(p) - EQUIP_UID_BASE) if p else None)
            # 潜能激发：优先 awake_material_count(15)，回退 awake_id(14)
            awake = im.get(15, [(0, 0)])[0][1]
            if not isinstance(awake, int) or awake == 0:
                aid14 = im.get(14, [(0, 0)])[0][1]
                if isinstance(aid14, int) and aid14 and isinstance(aid, int):
                    awake = (aid14 % 100) + 1
            if not isinstance(awake, int):
                awake = 0
            agents.append({
                "id": aid if isinstance(aid, int) else 0,
                "name": AGENT_NAMES.get(aid, str(aid)),
                "level": im.get(2, [(0, 0)])[0][1],
                "rank": im.get(4, [(0, 0)])[0][1],
                "talents": im.get(5, [(0, 0)])[0][1],
                # 潜能激发层数 0..6
                "awaken": max(0, min(6, awake)),
                "skills": unpack_u32_list(im.get(8, [])),
                # ★ 皮肤：AvatarItemSave.skin_id = field 9（0 = 用默认装扮）。
                #   老端存档里**只有「当前穿的是哪套」这一个值**，没有「已解锁列表」——
                #   服务端 avatarSkinDress 里那句 `// TODO: check if it's unlocked.`
                #   就是没有解锁校验的意思。读出来是为了写回时别把它抹成 0。
                # form_id（field 17）：多形态角色的当前形态，0 = 本体。跟皮肤一样，
                # 不读出来的话重建时会被写成 0（雷米艾尔/星见雅这类多形态角色会跳回本体）。
                "form": int(im.get(17, [(0, 0)])[0][1] or 0),
                "skin": int(im.get(9, [(0, 0)])[0][1] or 0),
                # ★ 收藏位（AvatarItemSave field 7）：游戏里角色「收藏」用的就是它。
                #   读出来是为了部署时不把它抹掉 —— encode_avatar_item 以前写死 False，
                #   于是「在工具里动过这个角色 = 游戏里的收藏没了」。现在工具自己也用它做置顶。
                "favorite": bool(im.get(7, [(0, 0)])[0][1]),
                "weaponUid": int(wu),
                "weapon": weapon,
                "discs": worn,
            })

    # normalize property names for UI
    for e in equips.values():
        if e.get("main") and not e["main"].get("name"):
            e["main"]["name"] = STAT_NAMES.get(e["main"].get("key"), f"词条{e['main'].get('key')}")
        for s in e.get("subs") or []:
            if s and not s.get("name"):
                s["name"] = STAT_NAMES.get(s.get("key"), f"词条{s.get('key')}")

    # bag items not currently worn
    worn_uids = set()
    for a in agents:
        for d in a["discs"]:
            if d:
                worn_uids.add(d["uid"])
    bag = [e for uid, e in equips.items() if uid not in worn_uids]

    # 原档里其他顶层字段（buddy=5 hall=6 mctime=8 team=9 accessory=10）
    # remielle 依赖它们做兜底；导出时必须原样保留，否则客户端可能不识别
    extra_fields: dict[int, list] = {}
    for fnum in (5, 6, 7, 8, 9, 10):
        if fnum in msg:
            extra_fields[fnum] = msg[fnum]

    return {
        "playerUid": player_uid,
        "path": str(path),
        "size": len(raw),
        # 文件修改时间（秒，浮点）：前端用它判断「磁盘上的存档有没有被别处改过」，
        # 免得一个拿着旧工作集的页面把别人的修改（手动恢复备份 / 另一个窗口）覆盖掉
        "mtime": (path.stat().st_mtime if raw is None or path.exists() else None),
        "extraFields": {
            str(k): [
                {"wire": w, "b64": base64.b64encode(v).decode("ascii") if isinstance(v, (bytes, bytearray)) else int(v)}
                for (w, v) in vals
            ]
            for k, vals in extra_fields.items()
        },        # 原始文件全量（用于导出时保留未改动部分）
        "origRaw": base64.b64encode(raw).decode("ascii"),
        "agents": agents,
        "weapons": list(weapons.values()),
        "buddies": parse_buddies(raw),
        "quickTeams": parse_quick_teams(raw),
        "bagDiscs": bag,
        "equippedCount": sum(1 for a in agents for d in a["discs"] if d),
        "bagCount": len(bag),
    }


def _backup_file(path: Path, raw: bytes) -> Path:
    """双保险：.bak2（单层，保持旧行为）+ backups/ 带时间戳（保留最近 20 份）。"""
    bak = path.with_suffix(".bin.bak2")
    bak.write_bytes(raw)
    bdir = path.parent / "backups"
    try:
        bdir.mkdir(exist_ok=True)
        from datetime import datetime
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        tb = bdir / (path.stem + "_" + ts + ".bin")
        n = 0
        while tb.exists():  # 同一秒多次写：追加序号，别互相覆盖
            n += 1
            tb = bdir / (f"{path.stem}_{ts}_{n}.bin")
        tb.write_bytes(raw)
        olds = sorted(bdir.glob(path.stem + "_*.bin"))
        for old in olds[:-20]:
            old.unlink(missing_ok=True)
    except OSError:
        pass
    return bak


def save_gear(player_uid: int, updates: list[dict]) -> dict:
    """updates: [{avatarId, weaponUid, equipUids:[6], rank, level, talents, skills}]"""
    path = SAVE_DIR / f"USD_{player_uid}.bin"
    raw = path.read_bytes()
    msg = parse_message(raw)
    by_id = {u["avatarId"]: u for u in updates}

    avatar_bodies = []
    for _w, item in parse_message(msg[2][0][1]).get(1, []):
        im = parse_message(item)
        aid = im.get(1, [(0, 0)])[0][1]
        up = by_id.get(aid)

        def g(n, d=0):
            vals = im.get(n, [])
            return vals[0][1] if vals else d

        skills_raw = unpack_u32_list(im.get(8, []))
        skills = (skills_raw + [12, 12, 12, 12, 12, 7, 12])[:7]
        wu = g(10, 0)
        if not isinstance(wu, int):
            wu = 0
        eq = unpack_u32_list(im.get(11, []))
        while len(eq) < 6:
            eq.append(0)
        level = g(2, 60)
        rank = g(4, 6)
        talents = g(5, 6)
        # 潜能激发：优先 awake_material_count(15)，回退 awake_id(14)——与 load_gear 一致
        awake = g(15, 0)
        skin = g(9, 0)   # 皮肤：存档里已有的就用原值（不能默认 0 把皮肤抹了）
        form_id_v = g(17, 0)   # 多形态当前形态，原值带回
        fav = bool(g(7, 0))    # 收藏位：同上，原值带回（别把游戏里的收藏抹了）
        if not isinstance(awake, int) or awake == 0:
            aid14 = g(14, 0)
            if isinstance(aid14, int) and aid14 and isinstance(aid, int):
                awake = (aid14 % 100) + 1
        if not isinstance(awake, int) or awake < 0:
            awake = 0
        if up:
            if "weaponUid" in up:
                wu = int(up["weaponUid"])
            if up.get("equipUids"):
                eq = [int(x or 0) for x in up["equipUids"]][:6]
                while len(eq) < 6:
                    eq.append(0)
            if "level" in up:
                level = max(1, min(60, int(up["level"])))
            if "rank" in up:
                rank = max(1, min(6, int(up["rank"])))
            if "talents" in up:
                talents = max(0, min(6, int(up["talents"])))
            if up.get("skills"):
                skills = [int(x) for x in up["skills"]][:7]
                while len(skills) < 7:
                    skills.append(12)
            if up.get("awaken") is not None:
                awake = max(0, min(AWAKEN_MAX, int(up["awaken"])))
            if up.get("skin") is not None:
                skin = max(0, int(up["skin"]))
            if up.get("favorite") is not None:
                fav = bool(up["favorite"])
        avatar_bodies.append(encode_avatar_item(
            avatar_id=aid,
            level=level,
            rank=rank,
            talents=talents,
            skill_levels=skills,
            weapon_uid=wu,
            equipment_uids=eq,
            skin_id=skin,
            form_id=form_id_v,
            awaken_level=awake,
            favorite=fav,
        ))

    parts = []
    for field in (1, 3, 4, 5, 6, 8, 9, 10):
        if field in msg:
            for wire, v in msg[field]:
                parts.append(tag(field, wire) + (enc_varint(v) if wire == 0 else enc_varint(len(v)) + v))
    # insert avatars after basic (field 1) — rebuild in schema order
    ordered = []
    if 1 in msg:
        ordered.append(f_msg(1, msg[1][0][1]))
    ordered.append(f_msg(2, b"".join(f_msg(1, b) for b in avatar_bodies)))
    for field in (3, 4, 5, 6, 8, 9, 10):
        if field in msg:
            for wire, v in msg[field]:
                ordered.append(tag(field, wire) + (enc_varint(v) if wire == 0 else enc_varint(len(v)) + v))

    bak = _backup_file(path, raw)
    path.write_bytes(b"".join(ordered))
    return {"ok": True, "path": str(path), "backup": str(bak), "bytes": path.stat().st_size}


def write_bin(player_uid: int, data: bytes) -> dict:
    """Overwrite USD_<uid>.bin with backup."""
    return _write_bin_at(SAVE_DIR / f"USD_{player_uid}.bin", data)


def _write_bin_at(path: Path, data: bytes) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    bak = None
    if path.exists():
        bak = _backup_file(path, path.read_bytes())
    path.write_bytes(data)
    return {
        "ok": True, "path": str(path), "backup": str(bak) if bak else None, "bytes": len(data),
        "mtime": path.stat().st_mtime,   # 前端记下来，做「磁盘有没有被别处改过」的判断
    }


def generate_full_bin(player_uid: int = 666, keep_existing: bool = False) -> dict:
    """Offline: build a complete save (max agents + discs + signature weapons)."""
    from gen_usd import load_agents, merge_into_save, DEFAULT_AVATARS

    path = SAVE_DIR / f"USD_{player_uid}.bin"
    raw = b""
    if keep_existing and path.exists():
        raw = path.read_bytes()
    agents = load_agents(Path(DEFAULT_AVATARS))
    data = merge_into_save(raw, agents, fill_discs=True, reset_avatars=True)
    result = write_bin(player_uid, data)
    result["agents"] = len(agents)
    result["bytes"] = len(data)
    result["keptExisting"] = keep_existing and bool(raw)
    return result


def export_json(player_uid: int = 666) -> dict:
    """Shareable JSON snapshot (like PsSetup JsonSingle, simplified for remielle)."""
    g = load_gear(player_uid)
    try:
        client = json.loads((Path(__file__).resolve().parent / "data.json").read_text(encoding="utf-8-sig")).get("version") or "unknown"
    except Exception:  # noqa: BLE001
        client = "unknown"
    return {
        "format": "remielle-disc-tool/json",
        "version": 1,
        "playerUid": g["playerUid"],
        "client": client,
        "agents": [
            {
                "id": a["id"],
                "name": a["name"],
                "level": a["level"],
                "rank": a["rank"],
                "talents": a["talents"],
                "skills": a["skills"],
                "weaponUid": a["weaponUid"],
                "weapon": a["weapon"],
                "discs": a["discs"],
            }
            for a in g["agents"]
        ],
        "weapons": g["weapons"],
        "bagDiscs": g["bagDiscs"],
    }


def import_json(payload: dict, player_uid: int | None = None) -> dict:
    """Accept tool JSON. Rebuilds avatars + equips from disc objects."""
    uid = int(player_uid or payload.get("playerUid") or 666)
    agents = payload.get("agents") or []
    if not agents:
        raise ValueError("json missing agents")

    from gen_usd import (
        DEFAULT_AVATARS,
        encode_avatar_item,
        encode_equip_item,
        encode_property,
        encode_weapon_item,
        f_msg,
        f_varint,
        load_agents,
        load_all_weapon_ids,
        load_weapon_avatar_map,
        merge_into_save,
        tag,
        enc_varint,
        EQUIP_UID_BASE,
        WEAPON_UID_BASE,
    )

    # bag weapons from payload or rebuild from template
    weapons = payload.get("weapons") or []
    if not weapons:
        weapons = [
            {"uid": u, "id": i, "level": 60, "star": 5, "refine": 5}
            for u, i in load_all_weapon_ids()
        ]

    # rebuild equips from agent discs
    equip_items: list[bytes] = []
    next_uid = 0
    avatar_eq: dict[int, list[int]] = {}
    for a in agents:
        slots = []
        for d in (a.get("discs") or [])[:6]:
            if not d:
                slots.append(0)
                continue
            props = []
            if d.get("main"):
                props.append((int(d["main"]["key"]), int(d["main"]["base"]), int(d["main"]["add"])))
            for s in d.get("subs") or []:
                if s and s.get("key"):
                    props.append((int(s["key"]), int(s["base"]), int(s["add"])))
            while len(props) < 5:
                props.append((0, 0, 0))
            body = encode_equip_item(next_uid, int(d["itemId"]), int(d.get("level") or 15), int(d.get("star") or 5), props[:5])
            equip_items.append(body)
            slots.append(EQUIP_UID_BASE + next_uid)
            next_uid += 1
        while len(slots) < 6:
            slots.append(0)
        avatar_eq[int(a["id"])] = slots

    default_skills = [12, 12, 12, 12, 12, 7, 12]
    avatar_bodies = []
    weapon_by_avatar = load_weapon_avatar_map()
    weapon_ids = [(int(w["uid"]), int(w["id"])) for w in weapons]

    def weapon_uid_for(aid: int) -> int:
        want = weapon_by_avatar.get(aid)
        if want is not None:
            for u, i in weapon_ids:
                if i == want:
                    return WEAPON_UID_BASE + u
        return (WEAPON_UID_BASE + weapon_ids[0][0]) if weapon_ids else 0

    for a in agents:
        aid = int(a["id"])
        skills = [int(x) for x in (a.get("skills") or default_skills)][:7]
        while len(skills) < 7:
            skills.append(12)
        avatar_bodies.append(encode_avatar_item(
            avatar_id=aid,
            level=int(a.get("level") or 60),
            rank=int(a.get("rank") or 6),
            # 忠于存档：有值就用，缺失才给 0（不能用 or 0，否则真 0 也被改）
            talents=int(a["talents"]) if a.get("talents") is not None else 0,
            skill_levels=skills,
            weapon_uid=int(a.get("weaponUid") or weapon_uid_for(aid)),
            equipment_uids=avatar_eq[aid],
            awaken_level=awaken_for(aid, a.get("awaken")),
            # ★ 皮肤原样写回（0 = 默认装扮）。以前这里没传，encode_avatar_item 的
            #   skin_id 默认 0 → 只要在工具里动过这个角色，游戏里的皮肤就被抹掉。
            skin_id=int(a.get("skin") or 0),
            # ★ 收藏位同样原样带回；JSON 里没有这个键时按「未收藏」处理
            favorite=bool(a.get("favorite")),
        ))

    all_agents = load_agents(Path(DEFAULT_AVATARS))
    # ensure no missing agents
    have = {int(a["id"]) for a in agents}
    for aid in all_agents:
        if aid not in have:
            avatar_bodies.append(encode_avatar_item(
                avatar_id=aid, level=60, rank=6, talents=6,
                skill_levels=default_skills,
                weapon_uid=weapon_uid_for(aid),
                equipment_uids=[0] * 6,
            ))

    basic = f_varint(1, 60) + f_varint(2, agents[0]["id"]) + f_varint(3, agents[0]["id"]) + f_varint(4, 0) + f_varint(5, 0)
    wbody = b"".join(
        f_msg(1, encode_weapon_item(int(w["uid"]), int(w["id"]), int(w.get("level") or 60), int(w.get("star") or 5), int(w.get("refine") or 5)))
        for w in weapons
    )
    ebody = b"".join(f_msg(1, b) for b in equip_items)
    data = (
        f_msg(1, basic)
        + f_msg(2, b"".join(f_msg(1, b) for b in avatar_bodies))
        + f_msg(3, wbody)
        + f_msg(4, ebody)
    )
    result = write_bin(uid, data)
    result["agents"] = len(avatar_bodies)
    result["equips"] = len(equip_items)
    result["weapons"] = len(weapons)
    return result


def _extra_fields_from_raw(orig_raw_b64) -> dict:
    """从原档 origRaw 里抠出「应原样保留」的顶层字段（key = 字段号字符串）。

    只挑 5/6/7/8/9/10 —— 1=básic 2=avatar 3=weapon 4=equip 由 build_bin_from_gear 自己重编。
    解析失败就返回空 dict（调用方保持原行为，不静默造数据）。
    """
    if not orig_raw_b64:
        return {}
    try:
        msg = parse_message(base64.b64decode(orig_raw_b64))
    except Exception:  # noqa: BLE001
        return {}
    out: dict = {}
    for fnum in (5, 6, 7, 8, 9, 10):
        if fnum in msg:
            out[str(fnum)] = [
                {"wire": w, "b64": (base64.b64encode(v).decode("ascii") if isinstance(v, (bytes, bytearray)) else v)}
                for w, v in msg[fnum]
            ]
    return out


def build_bin_from_gear(payload: dict) -> bytes:
    """Build USD_*.bin bytes from in-memory gear JSON (no disk write)."""
    agents = payload.get("agents") or []
    if not agents:
        raise ValueError("missing agents")

    from gen_usd import (
        DEFAULT_AVATARS,
        encode_avatar_item,
        encode_equip_item,
        encode_weapon_item,
        f_msg,
        f_varint,
        load_agents,
        load_all_weapon_ids,
        load_weapon_avatar_map,
        EQUIP_UID_BASE,
        WEAPON_UID_BASE,
    )

    weapons = payload.get("weapons") or []
    if not weapons:
        weapons = [
            {"uid": u, "id": i, "level": 60, "star": 5, "refine": 5}
            for u, i in load_all_weapon_ids()
        ]

    # 盘子同理：未改动就保留原字节（原档可能用 packed / 省略 0）
    orig_equip_bytes: dict[int, bytes] = {}
    _raw = payload.get("origRaw")
    if _raw:
        try:
            omsg2 = parse_message(base64.b64decode(_raw))
            if 4 in omsg2:
                for _w, item in parse_message(omsg2[4][0][1]).get(1, []):
                    im = parse_message(item)
                    v = im.get(1, [(0, 0)])[0][1]
                    if isinstance(v, int):
                        orig_equip_bytes[v] = item
        except Exception:
            orig_equip_bytes = {}

    changed_equips = {int(x) for x in (payload.get("changedEquipUids") or [])}

    def encode_disc(d, uid: int) -> bytes:
        if uid in orig_equip_bytes and uid not in changed_equips and not payload.get("forceReencode"):
            return orig_equip_bytes[uid]
        props = []
        if d.get("main"):
            # 忠于存档：主词条 add 在真实存档里是 0（不是 1），用 `or 1` 会把它改成 1 ——
            # 「只换套装」这种局部改动就会连带漂掉主词条字段。缺失才补 1。
            _ma = d["main"].get("add")
            props.append((int(d["main"]["key"]), int(d["main"]["base"]),
                          int(_ma) if _ma is not None else 1))
        for s in d.get("subs") or []:
            if s and s.get("key"):
                _sa = s.get("add")
                props.append((int(s["key"]), int(s["base"]), int(_sa) if _sa is not None else 1))
        while len(props) < 5:
            props.append((0, 0, 0))
        # star 在真实存档里通常是 0（星级由 itemId 的稀有度位决定），不能用 `or 5`；
        # level 同理，只有缺失（None/空）才回退默认值 —— 否则「只换套装」会顺手把 0 改成 5/15。
        _star = d.get("star")
        _level = d.get("level")
        return encode_equip_item(
            uid,
            int(d["itemId"]),
            int(_level) if _level is not None else 15,
            int(_star) if _star is not None else 5,
            props[:5],
        )

    # 保留已有 uid；无 uid 的（前端新建 / 表单改过的盘）再分配。
    # 关键：新分配的 uid **绝不能**落在原档已用过的 uid 上 —— encode_disc 对「原档里有、又没被
    # 标记成改动」的 uid 会直接返回旧字节，一旦撞号，新盘就被悄悄换成原档那件旧盘
    # （症状：改完导出/部署，游戏里看盘子没变，或者多出一件仓库里的旧盘）。
    # 原档 uid 从 0 起连续（EQUIP_UID_BASE 之外的部分），所以从 0 往上找第一个「原档没用过 + 本次没用过」的号。
    reserved_uids: set[int] = set(orig_equip_bytes.keys())
    used_uids: set[int] = set()
    equip_by_uid: dict[int, bytes] = {}

    def ensure_uid(d) -> int:
        uid = d.get("uid")
        if uid is not None and int(uid) not in used_uids:
            u = int(uid)
        else:
            u = 0
            while u in used_uids or u in reserved_uids:
                u += 1
        used_uids.add(u)
        if u not in equip_by_uid:
            equip_by_uid[u] = encode_disc(d, u)
        return u

    avatar_eq: dict[int, list[int]] = {}
    for a in agents:
        slots = []
        for d in (a.get("discs") or [])[:6]:
            if not d:
                slots.append(0)
                continue
            u = ensure_uid(d)
            slots.append(EQUIP_UID_BASE + u)
        while len(slots) < 6:
            slots.append(0)
        avatar_eq[int(a["id"])] = slots

    # 背包里未穿戴的盘子也要写回，否则导出会丢
    for d in payload.get("bagDiscs") or []:
        if d:
            ensure_uid(d)

    equip_items = [equip_by_uid[u] for u in sorted(equip_by_uid)]

    default_skills = [12, 12, 12, 12, 12, 7, 12]
    weapon_by_avatar = load_weapon_avatar_map()
    weapon_ids = [(int(w["uid"]), int(w["id"])) for w in weapons]

    def weapon_uid_for(aid: int) -> int:
        want = weapon_by_avatar.get(aid)
        if want is not None:
            for u, i in weapon_ids:
                if i == want:
                    return WEAPON_UID_BASE + u
        return (WEAPON_UID_BASE + weapon_ids[0][0]) if weapon_ids else 0

    # 原档每个角色的原始字节；未改动就原样写回，保证字节级无损
    orig_avatar_bytes: dict[int, bytes] = {}
    orig_raw = payload.get("origRaw")
    if orig_raw:
        try:
            omsg = parse_message(base64.b64decode(orig_raw))
            if 2 in omsg:
                for _w, item in parse_message(omsg[2][0][1]).get(1, []):
                    im = parse_message(item)
                    v = im.get(1, [(0, 0)])[0][1]
                    if isinstance(v, int):
                        orig_avatar_bytes[v] = item
        except Exception:
            orig_avatar_bytes = {}

    # 前端标记为改动的角色 id
    changed_ids = {int(x) for x in (payload.get("changedIds") or [])}

    # 武器有改动时，受影响角色必须重编码（否则会沿用原档字节，武器改动被丢弃）
    if payload.get("changedWeapons"):
        for a in agents:
            changed_ids.add(int(a["id"]))

    # 兜底：与原档比对，武器 uid 不一致的一律重编码（不依赖前端标记）
    if orig_avatar_bytes:
        for a in agents:
            aid = int(a["id"])
            orig = orig_avatar_bytes.get(aid)
            if orig is None:
                continue
            oim = parse_message(orig)
            o_wu = oim.get(10, [(0, 0)])[0][1]
            n_wu = int(a.get("weaponUid") or 0)
            if isinstance(o_wu, int) and o_wu != n_wu:
                changed_ids.add(aid)

    avatar_bodies = []
    have = set()
    for a in agents:
        aid = int(a["id"])
        have.add(aid)
        # 未被改动 + 原档有 -> 直接用原字节
        if aid in orig_avatar_bytes and aid not in changed_ids and not payload.get("forceReencode"):
            avatar_bodies.append(orig_avatar_bytes[aid])
            continue
        skills = [int(x) for x in (a.get("skills") or default_skills)][:7]
        while len(skills) < 7:
            skills.append(12)
        avatar_bodies.append(encode_avatar_item(
            avatar_id=aid,
            level=int(a.get("level") or 60),
            rank=int(a.get("rank") or 6),
            # 忠于存档：有值（含 0）就用原值，只有完全缺失才给 0
            talents=int(a["talents"]) if a.get("talents") is not None else 0,
            skill_levels=skills,
            weapon_uid=int(a.get("weaponUid") or weapon_uid_for(aid)),
            equipment_uids=avatar_eq[aid],
            awaken_level=awaken_for(aid, a.get("awaken")),
            # ★ 皮肤原样写回（0 = 默认装扮）。不传的话 encode_avatar_item 默认 0，
            #   只要在工具里动过这个角色，游戏里的皮肤就被抹掉。
            skin_id=int(a.get("skin") or 0),
            form_id=int(a.get("form") or 0),
            # ★ 收藏位原样写回（游戏内「收藏/置顶」用的就是这一位）
            favorite=bool(a.get("favorite")),
        ))

    # 只有显式要求时才补齐资源表里缺的角色（生成满配用）
    # 普通导出必须忠于当前存档，不能把没解锁的角色塞进去
    if payload.get("fillMissingAgents"):
        for aid in load_agents(Path(DEFAULT_AVATARS)):
            if aid in have:
                continue
            if aid in set(int(x) for x in (payload.get("deletedIds") or [])):
                continue
            avatar_bodies.append(encode_avatar_item(
                    avatar_id=aid, level=60, rank=6, talents=6,
                    skill_levels=default_skills,
                    weapon_uid=weapon_uid_for(aid),
                    equipment_uids=[0] * 6,
                    awaken_level=AWAKEN_MAX,
                ))

    # 关键：保留原档的 basic（当前角色/控制角色等），不要重写
    orig_basic = None
    extra = payload.get("extraFields") or {}
    orig_raw = payload.get("origRaw")
    if orig_raw:
        try:
            ob = base64.b64decode(orig_raw)
            omsg = parse_message(ob)
            if 1 in omsg:
                orig_basic = omsg[1][0][1]
        except Exception:
            orig_basic = None
    if orig_basic is None and "1" in extra:
        try:
            orig_basic = base64.b64decode(extra["1"][0]["b64"])
        except Exception:
            orig_basic = None
    if orig_basic is None:
        control = int(agents[0]["id"])
        orig_basic = f_varint(1, 60) + f_varint(2, control) + f_varint(3, control) + f_varint(4, 0) + f_varint(5, 0)

    # 武器段：未改动就复用原档字节（字节级无损）
    orig_weapon_body = None
    if orig_raw:
        try:
            omsg3 = parse_message(base64.b64decode(orig_raw))
            if 3 in omsg3:
                orig_weapon_body = omsg3[3][0][1]
        except Exception:
            orig_weapon_body = None
    changed_weapons = bool(payload.get("changedWeapons"))

    if orig_weapon_body is not None and not changed_weapons and not payload.get("forceReencode"):
        wbody = orig_weapon_body
    else:
        wbody = b"".join(
            f_msg(1, encode_weapon_item(int(w["uid"]), int(w["id"]), int(w.get("level") or 60), int(w.get("star") or 5), int(w.get("refine") or 5)))
            for w in weapons
        )

    # 盘子段：未改动就复用原档字节
    orig_equip_body = None
    if orig_raw:
        try:
            omsg4 = parse_message(base64.b64decode(orig_raw))
            if 4 in omsg4:
                orig_equip_body = omsg4[4][0][1]
        except Exception:
            orig_equip_body = None
    changed_discs = bool(payload.get("changedEquipUids")) or bool(payload.get("changedIds"))

    if orig_equip_body is not None and not changed_discs and not payload.get("forceReencode"):
        ebody = orig_equip_body
    else:
        ebody = b"".join(f_msg(1, b) for b in equip_items)

    # 顶层字段的**先后顺序也按原档**。protobuf 语义不关心顺序，但 2026-12-13 实测
    # 3.5.2 的初始档把 6/8 排在 9 前面；以前这里固定按 5→9→6→8→10 重排，
    # 「什么都没改」的导出也会变哈希 —— 用户拿它当备份校验时会被当成「文件被改了」。
    bodies: dict[int, bytes] = {
        1: f_msg(1, orig_basic),
        2: f_msg(2, b"".join(f_msg(1, b) for b in avatar_bodies)),
        3: f_msg(3, wbody),
        4: f_msg(4, ebody),
    }

    # 原样附加原档的其他顶层字段（buddy / hall / mctime / team / accessory）
    extra = payload.get("extraFields") or {}
    # ★★ 安全网（2026-12-04 真事故）：payload 没传 extraFields 时，这些字段会**整个消失**，
    #   而 verify_bin 照样通过（它只查盘位）。从 origRaw 现补回来，宁可多一次解析。
    if not extra:
        extra = _extra_fields_from_raw(payload.get("origRaw")) or {}
    # ★ 邦布（field 5）如果用户改过，必须用新编的 body 覆盖掉原始字节，
    #   否则"原样附加"会把改动顶掉（和 changedWeapons 同一个坑）。
    changed_buddies = payload.get("changedBuddies")
    bodies[5] = f_msg(5, build_buddies_body(payload, extra, changed=bool(changed_buddies)))
    # ★ 出战邦布（QuickTeam，field 9）：用户改了 buddyId 才重编；否则原样复用
    changed_quick_teams = payload.get("changedQuickTeams") or payload.get("changedTeamBuddy")
    bodies[9] = f_msg(9, build_quick_teams_body(payload, extra, changed=bool(changed_quick_teams)))
    for key in sorted(extra, key=lambda k: int(k)):
        fnum = int(key)
        if fnum in (1, 5, 9):
            continue  # basic / buddy / quick_team 已单独处理
        for ent in extra[key]:
            wire = ent.get("wire")
            raw_val = ent.get("b64")
            if wire == 2 and raw_val is not None:
                v = base64.b64decode(raw_val)
                bodies[fnum] = bodies.get(fnum, b"") + tag(fnum, 2) + enc_varint(len(v)) + v
            elif wire == 0:
                bodies[fnum] = bodies.get(fnum, b"") + tag(fnum, 0) + enc_varint(int(ent.get("b64") if raw_val is None else raw_val))
            elif wire == 1 and raw_val is not None:
                v = base64.b64decode(raw_val)
                bodies[fnum] = bodies.get(fnum, b"") + tag(fnum, 1) + v
            elif wire == 5 and raw_val is not None:
                v = base64.b64decode(raw_val)
                bodies[fnum] = bodies.get(fnum, b"") + tag(fnum, 5) + v

    order: list[int] = []
    orig_raw_for_order = payload.get("origRaw")
    if orig_raw_for_order:
        try:
            order = [int(k) for k in parse_message(base64.b64decode(orig_raw_for_order)).keys()]
        except Exception:  # noqa: BLE001
            order = []
    if not order:
        order = [1, 2, 3, 4, 5, 9]
    emitted: set[int] = set()
    parts: list[bytes] = []
    for fnum in order:
        if fnum in bodies and fnum not in emitted:
            parts.append(bodies[fnum])
            emitted.add(fnum)
    for fnum in sorted(bodies):
        if fnum not in emitted:
            parts.append(bodies[fnum])
    return b"".join(parts)


def parse_buddies(raw: bytes) -> list[dict]:
    """解析存档里的邦布（顶层 field 5）。

    结构（对齐 gamesv/src/logic/Properties/Buddy.zig）：
        field 5 (message) → field 1 (repeated) → 每个邦布一条：
            field 1 = id      (如 54023)
            field 2 = level   (1–60)
            field 3 = exp
            field 4 = rank    (1–6)
            field 5 = star    (1–5)   ← "5 星邦布" 改的就是这个
            field 6 = flags.favorite
            field 7 = skill_levels（打包的 4 个技能等级：manual/passive/qte/aid）
        注意：star 在真实存档里普遍是 1，即使 level/rank 已满。
    """
    out: list[dict] = []
    try:
        msg = parse_message(raw)
    except Exception:
        return out
    if 5 not in msg:
        return out
    body = msg[5][0][1]
    try:
        inner = parse_message(body)
    except Exception:
        return out

    for _w, ent in inner.get(1, []):
        try:
            sub = parse_message(ent)
        except Exception:
            continue
        # ★ field 7 是**重复字段**（4 个技能等级：manual/passive/qte/aid），
        #   不能像其他标量那样 {k: v for ...} 压成一个 —— 那样 4 个变 1 个，
        #   整段小 344 字节（真踩过）。这里保留完整列表。
        def first(n, default=0):
            vs = sub.get(n) or []
            return vs[0][1] if vs else default

        out.append({
            "id": first(1),
            "level": first(2, 1),
            "exp": first(3, 0),
            "rank": first(4, 1),
            "star": first(5, 1),
            "favorite": first(6, 0),
            # 4 个技能等级原样保留（通常是 [8, 5, 8, 8]，passive 上限 5）
            "skillLevels": [v for _w2, v in (sub.get(7) or [])],
        })
    return out


def parse_quick_teams(raw: bytes) -> list[dict]:
    """解析存档里的快速队伍（顶层 field 9）。

    结构（对齐 gamesv/src/logic/Properties/QuickTeam.zig）：
        field 9 (message) → field 1 (repeated, 20 槽)
        每个槽：field 1 = name(str)，field 2 = avatar_ids(3 个 varint)，field 3 = buddy_id
    """
    out: list[dict] = []
    try:
        msg = parse_message(raw)
    except Exception:
        return out
    if 9 not in msg:
        return out
    try:
        qt = parse_message(msg[9][0][1])
    except Exception:
        return out
    for _w, t in qt.get(1, []):
        try:
            tm = parse_message(t)
        except Exception:
            continue
        name = tm.get(1, [(0, b"")])[0][1]
        if isinstance(name, (bytes, bytearray)):
            name = name.decode("utf-8", "replace")
        out.append({
            "name": name,
            "avatarIds": [v for _w2, v in tm.get(2, [])],
            "buddyId": (tm.get(3, [(0, 0)])[0][1] if tm.get(3) else 0),
        })
    return out


def build_quick_teams_body(payload: dict, extra: dict, changed: bool = False) -> bytes:
    """重新编码快速队伍段（顶层 field 9 的 body）。没改动就复用原档字节。"""
    if not changed:
        for ent in (extra.get("9") or []):
            if ent.get("wire") == 2 and ent.get("b64"):
                try:
                    return base64.b64decode(ent["b64"])
                except Exception:
                    break

    teams = payload.get("quickTeams")
    if teams is None:
        raw = payload.get("origRaw")
        teams = parse_quick_teams(base64.b64decode(raw)) if raw else []
    if not teams:
        return b""

    items = []
    for t in teams:
        body = f_str(1, str(t.get("name") or ""))
        avatars = list(t.get("avatarIds") or [])[:3]
        for aid in avatars:
            body += f_varint(2, int(aid or 0))
        body += f_varint(3, int(t.get("buddyId") or 0))
        items.append(f_msg(1, body))
    return b"".join(items)


def build_buddies_body(payload: dict, extra: dict, changed: bool = False) -> bytes:
    """重新编码邦布段（顶层 field 5 的 body）。

    ★ 和武器段同一个规矩：**没改动就复用原档字节**（字节级无损），
      只有真的改了才重新编码。否则"只换套装"那种局部改动会连带把
      邦布的 star/skills 全改成默认值（真实存档里 star 全是 1，写错就变 5）。
    """
    orig = None
    if not changed:
        for ent in (extra.get("5") or []):
            if ent.get("wire") == 2 and ent.get("b64"):
                try:
                    orig = base64.b64decode(ent["b64"])
                except Exception:
                    orig = None
                break
        if orig is not None:
            return orig

    buddies = payload.get("buddies")
    if buddies is None:
        # 没传就用原档解出来的，再不行就空
        raw = payload.get("origRaw")
        buddies = parse_buddies(base64.b64decode(raw)) if raw else []
    if not buddies:
        for ent in (extra.get("5") or []):
            if ent.get("wire") == 2 and ent.get("b64"):
                try:
                    return base64.b64decode(ent["b64"])
                except Exception:
                    pass
        return b""

    items = []
    for b in buddies:
        bid = int(b.get("id") or 0)
        if not bid:
            continue
        lv = max(1, min(60, int(b.get("level") or 1)))
        exp = max(0, int(b.get("exp") or 0))
        rank = max(1, min(6, int(b.get("rank") or 1)))
        star = max(1, min(5, int(b.get("star") or 1)))
        fav = 1 if b.get("favorite") else 0
        item = (
            f_varint(1, bid)
            + f_varint(2, lv)
            + f_varint(3, exp)
            + f_varint(4, rank)
            + f_varint(5, star)
            + f_varint(6, fav)
        )
        # field 7 = 重复的 4 个技能等级（manual/passive/qte/aid）。
        # 原档是 [8,5,8,8]：passive 上限 5、其余上限 8。没给就按满级写。
        lvls = b.get("skillLevels")
        if not lvls or len(lvls) < 4:
            lvls = [8, 5, 8, 8]
        for i, lvl in enumerate(lvls[:4]):
            cap = 5 if i == 1 else 8
            item += f_varint(7, max(1, min(cap, int(lvl or cap))))
        items.append(f_msg(1, item))
    return b"".join(items)


def _zon_weapon_ids() -> set[int]:
    """`WeaponTemplateTb.zon` 里的音擎 item_id（= 服务端 `Weapon.Id` 枚举值域）。

    ★ 只认**条目开头**的那个 `.item_id`：每条里还有 `refine_costs: .{ .item_id = 10 ... }`，
      一把扫会把「道具 id 10」也当成音擎（2026-12-05 发现，历史上一直漏着）。
    """
    text = _zon_text("WeaponTemplateTb.zon")
    if not text:
        return set()
    import re

    ids: set[int] = set()
    for chunk in re.split(r"\n\s*\.\{", text):
        m = re.search(r"^\.item_id\s*=\s*(\d+)", chunk.strip())
        if m:
            ids.add(int(m.group(1)))
    return ids


def _valid_weapon_ids() -> set[int]:
    """工具认识的音擎 item_id 全集 = 服务端模板 ∪ 随包 data.json。

    ★ 为什么是**并集**而不是「只读模板」：data.json 里有一层预览垫片
      （见 `build_data.PREVIEW_WEAPONS`），用来装「卡池已经有、服务端模板还没跟上」的音擎。
      只读模板会让这些 id 在加音擎时被当成「表外」—— 那是误伤，不是提醒。
      两者都拿不到时返回空集，调用方据此**跳过**这项检查（宁可漏查，也不能误杀）。
    """
    ids = _zon_weapon_ids()
    try:
        data = json.loads((Path(__file__).resolve().parent / "data.json").read_text(encoding="utf-8-sig"))
        ids |= {int(w["id"]) for w in (data.get("weapons") or []) if w.get("id") is not None}
    except Exception:
        pass
    return ids


def verify_bin(data: bytes) -> dict:
    """Check a bin looks like a remielle PlayerSave —— 部署/导出前的最后一道闸。

    除结构（字段 1/2 必须在）外还查一致性，这几条一眼就能看出「存档被写坏了」：
      - equip 列表里 uid 不能重复；
      - 同一件盘（uid）不能被两个盘位同时引用 —— uid 撞号 bug 的典型症状，
        表现是「改什么套装都没用，游戏里全变成同一件盘」；
      - 盘位不能指向不存在的 uid；
      - 戴着的盘 itemId 末位必须等于所在盘位（ZZZ 盘位跟 itemId 绑死，不能互换）。
    """
    from gen_usd import parse_message
    try:
        msg = parse_message(data)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"parse failed: {e}"}
    fields = sorted(msg)
    need = [1, 2]
    missing = [f for f in need if f not in msg]

    equip_uids: list = []
    equip_slot: dict = {}
    if 4 in msg:
        for _w, item in parse_message(msg[4][0][1]).get(1, []):
            im = parse_message(item)
            uid = im.get(1, [(0, 0)])[0][1]
            iid = im.get(2, [(0, 0)])[0][1]
            if isinstance(uid, int):
                equip_uids.append(uid)
                equip_slot[uid] = (iid if isinstance(iid, int) else 0) % 10
    dup_uids = sorted({u for u in equip_uids if equip_uids.count(u) > 1})

    refs: dict = {}
    dangling: list = []
    mismatched: list = []
    if 2 in msg:
        for _w, item in parse_message(msg[2][0][1]).get(1, []):
            im = parse_message(item)
            aid = im.get(1, [(0, 0)])[0][1]
            eqs = unpack_u32_list(im.get(11, []))
            while len(eqs) < 6:
                eqs.append(0)
            for idx, p in enumerate(eqs[:6]):
                if not p:
                    continue
                u = int(p) - EQUIP_UID_BASE
                refs[u] = refs.get(u, 0) + 1
                if u not in equip_slot:
                    dangling.append([aid, idx + 1, u])
                elif equip_slot[u] != idx + 1:
                    mismatched.append([aid, idx + 1, equip_slot[u]])

    shared = sorted(u for u, c in refs.items() if c > 1)
    problems = []

    # ★ 音擎 item_id 必须在资源表里（2026-11-05 真事故）：remielle 的 `Weapon.Id` 是编译期
    #   `.exhaustive` 枚举（值域 = WeaponTemplateTb.zon 的 item_id 全集），服务端
    #   `Properties.zig` 的 `@enumFromInt(item.id)` 遇到表外值会 **panic: invalid enum value**，
    #   panic 不归 `loadPlayerProperties` 的 catch 管 → 整个 gamesv 进程直接死。
    #   症状是「玩家一登录服务器就没」。所以这道闸必须在写盘前拦住。
    bad_weapons: list = []
    if 3 in msg:
        valid_weapon_ids = _valid_weapon_ids()
        if valid_weapon_ids:
            for _w, item in parse_message(msg[3][0][1]).get(1, []):
                im = parse_message(item)
                wid = im.get(2, [(0, 0)])[0][1]
                if isinstance(wid, int) and wid not in valid_weapon_ids:
                    bad_weapons.append(wid)
            bad_weapons = sorted(set(bad_weapons))

    if dup_uids:
        problems.append(f"equip uid 重复：{dup_uids[:8]}")
    if shared:
        problems.append(f"同一件盘被多个盘位引用（uid 撞号）：{shared[:8]}")
    if dangling:
        problems.append(f"盘位指向不存在的 uid：{dangling[:8]}")
    if mismatched:
        problems.append(f"盘位与 itemId 不符（盘位不能互换）：{mismatched[:8]}")

    # ★★ 「音擎 id 不在资源表里」**只提醒、不拦导出**（2026-11-07 用户明确要求）：
    #
    #   用户原话：「拦截这一块每次更新就慢人一步，希望只做软提醒，不要强制不准导出。
    #             你不能确定你的工具是否就是最新的，所以不要觉得工具没有的就不准用」
    #
    #   完全正确：`_valid_weapon_ids()` 读的是**本机 remielle 的模板快照**，
    #   而游戏/服务端更新比工具快是常态（11-05 那次 14165 就是因为模板没跟上，
    #   结果朋友加了卡夫卡专武被判"非法"；而 3.4.3 上游模板里 14165 是**存在**的）。
    #   把「工具不认识」当成「游戏里不存在」，等于用一个可能过期的预言去否决用户的存档。
    #
    #   所以拆成两个字段：
    #     · `problems`  —— 真正会把存档写坏的**结构性**错误（撞号/悬空/盘位错位），仍然拦。
    #     · `warnings`  —— 只是「工具不认识这个 id」，交给用户自己判断（前端醒目黄字提醒）。
    #   `ok` 只看 problems；warnings 绝不参与。
    warnings: list = []
    if bad_weapons:
        warnings.append(
            f"音擎 item_id 不在本机资源表里：{bad_weapons[:8]}。"
            f"如果游戏版本比工具新，这是正常的（工具资源表落后），可以照常导出；"
            f"若这些 id 是手输猜出来的、游戏里并不存在，服务端读档可能 panic: invalid enum value。"
        )

    return {
        "ok": not missing and not problems,
        "fields": fields,
        "missing": missing,
        "size": len(data),
        "hasExtra": [f for f in (5, 6, 8, 9, 10) if f in msg],
        "problems": problems,
        "warnings": warnings,
        "badWeapons": bad_weapons,
    }



# ======================================================================
# ★★ 新端（remielle2）路由层
#
# 为什么放在这里而不是改上面每个函数：旧端的实现全是围绕 protobuf + 「未改动段落
# 原样返回原字节」写的（那是旧端的字节级无损机制）；新端没有这个概念，是
# parse → merge → build 整档重建（见 gear2_io）。
#
# 所以对外只暴露一组**同名 API**，内部按 SAVE_FORMAT 分流。UI / server.py 不用改。
# ======================================================================

_DEFAULT_SKILLS = [12, 12, 12, 12, 12, 7, 12]


def _g2():
    import gear2_io
    return gear2_io


def _resolve_fmt(raw: bytes | None = None, fmt: str | None = None) -> str:
    """这一份档**实际**是哪一代格式。

    ★ 优先级：显式指定 > 按内容识别 > 全局 SAVE_FORMAT（路径探测的结果）。

      「按内容识别」是 2026-12-08 加的：朋友的机器上游戏服务端还没下好，
      路径探测判成 legacy，于是新端 v15 的种子档被拒（「不加载」）。
      存档格式是**文件自己的属性**，不能由「服务端在不在」决定。
    """
    if normalize_edition(fmt) in ("cecilia", "legacy"):
        return fmt
    if raw:
        try:
            detected = detect_save_format(raw)
        except Exception:  # noqa: BLE001
            detected = ""
        if detected:
            return detected
    return SAVE_FORMAT


def _g2_load(player_uid: int, raw: bytes | None = None) -> dict:
    """新端 load_gear：把二进制翻成统一 gear JSON，并补上名字/中文名。"""
    g = _g2().load_gear(SAVE_DIR, player_uid, raw=raw,
                        suit_names=SUIT_NAMES, stat_names=STAT_NAMES)
    for a in g["agents"]:
        a["name"] = AGENT_NAMES.get(a["id"], str(a["id"]))
    return g


def unified_load_gear(player_uid: int = 666, raw: bytes | None = None,
                        fmt: str | None = None) -> dict:
    """按**这份档的实际格式**分流。前端/服务端一律走这个。

    ★ raw 有内容时按内容认格式（见 _resolve_fmt）：服务端没装好也能读新端档。
    """
    f = _resolve_fmt(raw, fmt)
    if is_new_edition_value(f):
        return _g2_load(player_uid, raw=raw)
    return load_gear(player_uid, raw=raw)


def unified_write_bin(player_uid: int, data: bytes, fmt: str | None = None, *,
                      save_dir: Path | None = None) -> dict:
    """把档写回磁盘。**文件名跟着这份档的格式走**（新端 <uid>.bin / 旧端 USD_<uid>.bin）。

    ★ 不跟着全局 SAVE_FORMAT 走：服务端没装好时全局可能是 legacy，
      但写出去的必须还是服务端认的那个文件名（写错名字 = 服务端读不到）。
    """
    f = _resolve_fmt(data, fmt)
    directory = SAVE_DIR if save_dir is None else save_dir
    if is_new_edition_value(f):
        return {**_write_bin_at(directory / f"{int(player_uid)}.bin", data), "format": f}
    return _write_bin_at(directory / f"USD_{int(player_uid)}.bin", data)


def unified_build_bin_from_gear(payload: dict, fmt: str | None = None) -> bytes:
    """把前端工作集重建成存档字节。

    ★ 按 **origRaw（原档）的格式**决定走哪条重建路径：
      新端 = 整档重建（parse→merge→build）；旧端 = protobuf 增量编码。
      判据用原档内容，不用全局 SAVE_FORMAT —— 否则服务端没装好时导出会走错格式，
      产出的文件服务端根本不认（2026-12-08 朋友那台机器的真问题）。
    """
    raw = None
    oraw = payload.get("origRaw")
    if oraw:
        try:
            raw = base64.b64decode(oraw)
        except Exception:  # noqa: BLE001
            raw = None
    f = _resolve_fmt(raw, fmt)
    if is_new_edition_value(f):
        return _g2().build_bin_from_gear(payload, players_dir=SAVE_DIR,
                                         player_uid=payload.get("playerUid"))
    return build_bin_from_gear(payload)


def unified_verify_bin(data: bytes, fmt: str | None = None) -> dict:
    """自检。**按这份字节的格式**走对应的那套校验。"""
    f = _resolve_fmt(data, fmt)
    if is_new_edition_value(f):
        import player_storage as ps
        return ps.verify(data, known_item_ids=_valid_item_ids(),
                         known_weapon_ids=_valid_weapon_ids())
    return verify_bin(data)


def unified_save_gear(player_uid: int, updates: list[dict]) -> dict:
    if is_new_format():
        g = _g2_load(player_uid)
        by_id = {int(u["avatarId"]): u for u in updates}
        for a in g["agents"]:
            up = by_id.get(a["id"])
            if not up:
                continue
            for k_src, k_dst in (("level", "level"), ("rank", "rank"),
                                 ("talents", "talents"), ("awaken", "awaken")):
                if up.get(k_src) is not None:
                    a[k_dst] = up[k_src]
            if up.get("weaponUid") is not None:
                a["weaponUid"] = int(up["weaponUid"] or 0)
        data = _g2().build_bin_from_gear(g, players_dir=SAVE_DIR, player_uid=player_uid)
        return unified_write_bin(player_uid, data)
    return save_gear(player_uid, updates)


def unified_generate_full_bin(player_uid: int = 1, keep_existing: bool = False) -> dict:
    """「一键生成满配」。

    新端首次登录本来就会 `initDefaults()` 给全角色满级满命 + 全音擎精 5 + 500 件随机盘，
    所以这里只做一件有用的事：把现有档读出来、确保每个可解锁角色都在表里（等级/命座不动），
    需要造盘请用 UI 的「补齐空位」。
    """
    if not is_new_format():
        return generate_full_bin(player_uid, keep_existing=keep_existing)
    uid = int(player_uid)
    path = save_path(uid)
    if path.exists():
        g = _g2_load(uid)
    else:
        g = {"agents": [], "weapons": [], "bagDiscs": [], "playerUid": uid}
    have = {a["id"] for a in g["agents"]}
    created = 0
    for aid in _agent_ids_from_data_json():
        if aid in have:
            continue
        g["agents"].append({
            "id": aid, "name": AGENT_NAMES.get(aid, str(aid)),
            "level": 60, "rank": 6, "talents": 6, "awaken": 0,
            "weaponUid": 0, "weapon": None,
            "discs": [None] * 6, "skills": list(_DEFAULT_SKILLS),
        })
        created += 1
    data = _g2().build_bin_from_gear(g, players_dir=SAVE_DIR, player_uid=uid)
    result = unified_write_bin(uid, data)
    result["agents"] = len(g["agents"])
    result["created"] = created
    result["keptExisting"] = path.exists()
    return result


def unified_export_json(player_uid: int = 1) -> dict:
    if is_new_format():
        g = _g2_load(player_uid)
        try:
            client = json.loads((Path(__file__).resolve().parent / "data.json")
                                .read_text(encoding="utf-8-sig")).get("version") or "unknown"
        except Exception:  # noqa: BLE001
            client = "unknown"
        return {
            "format": "remielle-disc-tool/json",
            "version": 1,
            "saveFormat": SAVE_FORMAT,
            "playerUid": g["playerUid"],
            "client": client,
            "agents": g["agents"],
            "weapons": g["weapons"],
            "bagDiscs": g["bagDiscs"],
        }
    return export_json(player_uid)


def unified_import_json(payload: dict, player_uid: int | None = None) -> dict:
    if is_new_format():
        uid = int(player_uid or payload.get("playerUid") or 1)
        g = _g2_load(uid) if save_path(uid).exists() else {
            "agents": [], "weapons": [], "bagDiscs": [], "playerUid": uid}
        # 以 payload 为准覆盖角色（保留原档里没提到的）
        by_id = {a["id"]: a for a in g["agents"]}
        for a in payload.get("agents") or []:
            by_id[int(a["id"])] = a
        g["agents"] = list(by_id.values())
        if payload.get("weapons"):
            g["weapons"] = payload["weapons"]
        if payload.get("bagDiscs"):
            g["bagDiscs"] = payload["bagDiscs"]
        data = _g2().build_bin_from_gear(g, players_dir=SAVE_DIR, player_uid=uid)
        result = unified_write_bin(uid, data)
        result["agents"] = len(g["agents"])
        return result
    return import_json(payload, player_uid=player_uid)


def _agent_ids_from_data_json() -> list[int]:
    try:
        d = json.loads((Path(__file__).resolve().parent / "data.json")
                       .read_text(encoding="utf-8-sig"))
        return [int(a["id"]) for a in (d.get("agents") or []) if a.get("id") is not None]
    except Exception:  # noqa: BLE001
        return []


def _valid_item_ids() -> set[int]:
    """本机资源表里的驱动盘 itemId 全集（新端从 data.json 的 suits 推）。"""
    try:
        d = json.loads((Path(__file__).resolve().parent / "data.json")
                       .read_text(encoding="utf-8-sig"))
        out: set[int] = set()
        for s in d.get("suits") or []:
            base = int(s.get("itemBase") or 0)
            if base:
                out.update(base + i for i in range(1, 7))
        return out
    except Exception:  # noqa: BLE001
        return set()


def unified_parse_buddies(raw: bytes) -> list[dict]:
    """新端没有邦布模块 → 永远空列表（UI 应该把邦布面板隐藏）。"""
    if is_new_format():
        return []
    return parse_buddies(raw)
