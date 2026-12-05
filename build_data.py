# build_data.py — 从 remielle 的 assets/filecfg 重新生成 data.json（资源表快照）。
#
# 为什么需要：data.json 是跟着客户端版本走的（角色/套装/武器 id），版本升级后会
# 静默过期。客户端升级后跑一次这个（或点 UI 上的"重生成资源表"）即可。
#
# 用法：
#   python build_data.py                     # assets/out 取 config.json 或默认 F:\3.2
#   python build_data.py --assets <filecfg目录> --out data.json --version CNBetaWinX.Y.Z
#
# 版本号默认自动读 remielle README 的 "Currently supported client version"（读不到才回退
# <游戏目录>\version_info）。别改成只读 version_info：资源跟着 remielle 走，客户端本体可能还没升。

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

# 词条表是手工整理的客户端无关数据（key/主副词条位置/基准值），不随版本变
STATS = [
    {"key": 11103, "id": "HP", "label": "生命值", "mainSlots": [1], "mainBase": 550, "subBase": 112},
    {"key": 11102, "id": "HP%", "label": "生命值 %", "mainSlots": [4, 5, 6], "mainBase": 750, "subBase": 300},
    {"key": 12103, "id": "ATK", "label": "攻击力", "mainSlots": [2], "mainBase": 79, "subBase": 19},
    {"key": 12102, "id": "ATK%", "label": "攻击力 %", "mainSlots": [4, 5, 6], "mainBase": 750, "subBase": 300},
    {"key": 13103, "id": "DEF", "label": "防御力", "mainSlots": [3], "mainBase": 46, "subBase": 15},
    {"key": 13102, "id": "DEF%", "label": "防御力 %", "mainSlots": [4, 5, 6], "mainBase": 1200, "subBase": 480},
    {"key": 23203, "id": "PEN", "label": "穿透值", "mainSlots": [], "mainBase": 0, "subBase": 9},
    {"key": 23103, "id": "PEN%", "label": "穿透率", "mainSlots": [5], "mainBase": 600, "subBase": None},
    {"key": 31203, "id": "AP", "label": "异常精通", "mainSlots": [4], "mainBase": 23, "subBase": 9},
    {"key": 31402, "id": "AM", "label": "异常掌控", "mainSlots": [6], "mainBase": 750, "subBase": None},
    {"key": 20103, "id": "CR", "label": "暴击率", "mainSlots": [4], "mainBase": 600, "subBase": 240},
    {"key": 21103, "id": "CD", "label": "暴击伤害", "mainSlots": [4], "mainBase": 1200, "subBase": 480},
    {"key": 30502, "id": "ER", "label": "能量自动回复", "mainSlots": [6], "mainBase": 1500, "subBase": None},
    {"key": 12202, "id": "Impact", "label": "冲击力", "mainSlots": [6], "mainBase": 450, "subBase": None},
    # ★ 元素伤 id 必须和客户端/服务端枚举一致（别再按「315=以太」那种直觉排）：
    #   remielle gamesv/src/logic/battle.zig 的 Property 枚举
    #     AddedDamageRatioPhysics3 = 31503 / Fire 31603 / Ice 31703 / Elec 31803 /
    #     Ether 31903 / Wind 32303
    #   三方交叉验证：gachabase 中文套装文案 + 客户端 EquipmentSuitTemplateTb.zon
    #     （32600 獠牙=物伤→31503、32200=火→31603、32500=冰→31703、
    #       32400=电→31803、32300=以太→31903、33900 呼啸沙龙=风→32303）
    #   2026-11-04 用户朋友报「选电伤，游戏里是以太伤」就是这里 4 个名字整体错位
    #   （旧表写成 Phys=317 / Ice=318 / Elec=319 / Ether=315）。回归：stat_labels_test.py
    {"key": 31503, "id": "Phys", "label": "物伤", "mainSlots": [5], "mainBase": 750, "subBase": None},
    {"key": 31603, "id": "Fire", "label": "火伤", "mainSlots": [5], "mainBase": 750, "subBase": None},
    {"key": 31703, "id": "Ice", "label": "冰伤", "mainSlots": [5], "mainBase": 750, "subBase": None},
    {"key": 31803, "id": "Elec", "label": "电伤", "mainSlots": [5], "mainBase": 750, "subBase": None},
    {"key": 31903, "id": "Ether", "label": "以太伤", "mainSlots": [5], "mainBase": 750, "subBase": None},
    # 风属性伤害（呼啸沙龙 33900 的 2 件套效果）。remielle: battle.zig AddedDamageRatioWind3 = 32303
    {"key": 32303, "id": "Wind", "label": "风伤", "mainSlots": [5], "mainBase": 750, "subBase": None},
]

SLOT_HINTS = [
    {"n": 1, "hint": "生命 / 生命%"},
    {"n": 2, "hint": "攻击 / 攻击%"},
    {"n": 3, "hint": "防御 / 防御%"},
    {"n": 4, "hint": "生命% 攻击% 防御% 异常精通 暴击率 暴击伤害"},
    {"n": 5, "hint": "生命% 攻击% 防御% 穿透率 属性伤"},
    {"n": 6, "hint": "生命% 攻击% 防御% 异常掌控 能量 冲击"},
]

# 邦布中文名（2026-10-31 从 nanoka `bangboo.json` + gachabase `/bangboo/beta` 抓，两边 42 条完全一致）。
# ★ 别凭印象编：模板里 50001/50002/54024 之外，55001/55002/56001 这几个 id
#   在**两个源里都没有名字**（是特殊/占位模板），回退成 "#id" 是预期状态。
BUDDY_NAMES = {
    53001: "企鹅布", 53002: "招财布", 53003: "寻宝布", 53004: "扑击布", 53005: "纸壳布",
    53006: "纸袋布", 53007: "泪眼布", 53008: "果核布", 53009: "飞靶布", 53010: "电击布",
    53011: "磁力布", 53012: "气压布", 53013: "不良布", 53014: "加班布", 53015: "格斗布",
    53016: "圣剑布", 53017: "骑士布", 53019: "乐玩布", 53021: "幽浮布",
    54001: "鲨牙布", 54002: "阿全", 54003: "恶魔布", 54004: "巴特勒", 54005: "艾米莉安",
    54006: "飚速布", 54008: "插头布", 54009: "共鸣布", 54010: "阿饭", 54011: "赤红莫库斯",
    54012: "阿崔巡查", 54013: "左轮布", 54014: "格列佛探员", 54015: "咔嚓仔", 54016: "罗宾",
    54017: "狮耶", 54018: "艾丝弥小姐", 54019: "「墨丘利」", 54020: "比克布利克",
    54021: "芽芽", 54022: "超极杰克", 54023: "艾瑞儿",
    # 2026-10-31 新增：挽昼的专属邦布（gachabase /bangboo/beta 的 name.text = 梦游布）
    54024: "梦游布",
    # 2026-11-07 新增：3.4.3 的「帕姆」（gachabase `Bangboo_Name_54025.text` 原文带书名号，
    #   codename/slug 都是 `pam`，rarity 3；nanoka 3.4.2 快照里还没有它 → 只有 gachabase 一个源）。
    #   ★ 书名号是官方写法，别"顺手"去掉 —— 和 `「墨丘利」`/`「扳机」` 同一个规矩。
    54025: "「帕姆」",
    55098: "伊埃斯",
}

# ======================================================================
# ★ 预览垫片（PREVIEW_*）：卡池/客户端已经有、但服务端模板还没跟上的内容
# ======================================================================
#
# 为什么要这么干（2026-12-05 用户原话）：
#   「新版本更了，我们也跟进」「我朋友要捏新角色的装备，你非得等到服务器更新才让他捏吗」
#
# data.json 的用途是让**工具**认识 id：显示名字、找头像、认专武归属、填装扮下拉。
# 它该跟着**游戏/卡池**走，而不是跟着**私服模板**走 —— 私服落后是常态（上游
# remielle-legacy 的 0.1.x 要等作者合资源），让人干等没有道理。
#
# ★★ 合并规则：**服务端模板里有 → 用模板的；模板里没有 → 才用这里的**。
#    所以私服一更新（0.1.x 合进来、重跑 build_data），这几条自动失效，
#    **不用回来删任何东西**。别改成「无条件覆盖」——那会在上游改名后把名字顶成旧的。
#
# ★ 这里只放**已经从可靠来源确认过**的东西，不要凭编号猜：
#   · 角色/音擎来自 gachabase（first_seen.version = 3.5.1）
#   · 装扮 id 是按「31 + 角色id + 变体号」从现有 120 条装扮里反推的
#     （66/66 个角色都有变体 0 = 原始装扮，规则 100% 命中）

# 角色 id → audio_event_replace_param（= data.json 的 agents[].name 代号）。
# 1691：gachabase internal_name = "Hugie"（和 1671 的 "Secilia" 是同一个字段），
#       中文名 name.text = "(Test1)休琪" → 按既有规矩去掉 (Test1) 前缀，见 index.html 的 AGENT_CN。
PREVIEW_AGENTS = {
    1691: "hugie",
}

# 音擎 item_id → {avatarId, name}。
# 14169：gachabase Item_Weapon_S_1691_Name（文本还是 "..."，官方没填），
#       signature_agent_id = 1691、rarity 4 → S 级专武。
#       名字按既有命名规律补成 Weapon_S_1691（和 14167=Weapon_S_1671 一致）。
#       UI 对 S 级只显示「专属音擎·角色名」，不显示这个名字。
PREVIEW_WEAPONS = {
    14169: {"avatarId": 1691, "name": "Weapon_S_1691"},
}


def preview_skin_id(avatar_id: int) -> int:
    """皮肤 id：31 + 角色id + 变体号（变体 0 = 原始装扮，每个角色都有）。"""
    return int("31" + str(int(avatar_id)) + "0")


def merge_preview(raw: dict) -> dict:
    """把 PREVIEW_* 并进从模板解析出来的结果里。

    ★ 只有**模板里没有**的才补，模板有的原样保留（见本节开头的合并规则）。
    """
    agents = list(raw["agents"])
    have_a = {a["id"] for a in agents}
    added_agents = []
    for aid, code in sorted(PREVIEW_AGENTS.items()):
        if aid in have_a:
            continue
        agents.append({"id": aid, "name": code})
        added_agents.append(aid)
    agents.sort(key=lambda a: a["id"])

    weapons = list(raw["weapons"])
    have_w = {w["id"] for w in weapons}
    added_weapons = []
    for wid, meta in sorted(PREVIEW_WEAPONS.items()):
        if wid in have_w:
            continue
        weapons.append({"id": wid, "avatarId": int(meta["avatarId"]), "name": meta["name"]})
        added_weapons.append(wid)
    weapons.sort(key=lambda w: w["id"])

    skins = list(raw.get("skins") or [])
    have_s = {s["id"] for s in skins}
    for aid in PREVIEW_AGENTS:
        sid = preview_skin_id(aid)
        if sid in have_s:
            continue
        skins.append({"id": sid, "avatarId": int(aid)})
    skins.sort(key=lambda s: (s["avatarId"], s["id"]))

    out = dict(raw)
    out["agents"] = agents
    out["weapons"] = weapons
    out["skins"] = skins
    out["_previewAgents"] = added_agents
    out["_previewWeapons"] = added_weapons
    return out



def default_assets() -> Path:
    """资源表目录：走 locate 探测（config 的路径真实存在才采信，否则扫盘），
    不再回退到写死的 F:\\3.2\\remielle —— 那份路径只对作者这台机器成立。

    ★ 2026-11-14：新端把资源表换成了 `assets/TemplateTb`（客户端原始 FlatBuffers），
      旧端才是 `assets/filecfg`。这里两代都找，谁在就用谁——`build_data()` 自己会按
      目录名分辨。
    """
    here = Path(__file__).resolve().parent
    cfg: dict = {}
    cfg_path = here / "config.json"
    if cfg_path.exists():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            cfg = {}
    try:
        import locate

        rem = locate.resolve_paths(cfg).get("remielle") or ""
    except Exception:  # noqa: BLE001
        rem = cfg.get("remielle") or ""
    if rem:
        for sub in ("filecfg", "TemplateTb"):
            p = Path(rem) / "assets" / sub
            if p.is_dir():
                return p
        return Path(rem) / "assets" / "filecfg"     # 都没有：报错时给出旧端路径
    raise RuntimeError(
        "找不到 remielle（assets/filecfg 或 assets/TemplateTb）。"
        "请确认 config.json 的 remielle 在这台机器上真实存在，或删掉该字段让工具自动扫盘。"
    )


def is_new_assets(assets: Path) -> bool:
    """资源目录是不是新端那套（TemplateTb/*.bin）。"""
    p = Path(assets)
    if (p / "AvatarBaseTemplateTb.bin").is_file():
        return True
    return p.name.lower() == "templatetb" and (p / "EquipmentSuitTemplateTb.bin").is_file()


def detect_version(assets: Path) -> str:
    """资源表版本 = 这些资源是给哪个客户端版本的。

    优先读 remielle README 的 "Currently supported client version"：资源表是跟着
    remielle 的版本 commit 走的，而 <游戏>\\version_info 是客户端本体——两者会短暂错开
    （2026-10-24 就是服务端资源已到 3.4.1、客户端本体还停在 3.3.4，只生成了配件）。
    读不到 README 才回退 version_info。
    """
    assets = Path(assets)
    # 新端是 <remielle>/assets/TemplateTb，旧端是 <remielle>/assets/filecfg —— 层级一样
    remielle = assets.parents[1] if assets.name.lower() in ("filecfg", "templatetb") else assets.parent
    try:
        readme = (remielle / "README.md").read_text(encoding="utf-8", errors="replace")
        m = re.search(r"Currently supported client version:\s*`?([\w.]+)`?", readme)
        if m:
            return m.group(1)
    except OSError:
        pass
    vi = assets.parents[2] / "version_info"  # <游戏>\version_info
    try:
        return vi.read_text(encoding="utf-8", errors="replace").strip() or "unknown"
    except OSError:
        return "unknown"


def _build_from_zon(root: Path) -> dict:
    """旧端：assets/filecfg/*.zon。"""
    text = (root / "AvatarBaseTemplateTb.zon").read_text(encoding="utf-8", errors="replace")
    chunks = re.split(r"\n\s*\.\{", text)
    agents = []
    for ch in chunks:
        mid = re.search(r"\.id\s*=\s*(\d+)", ch)
        camp = re.search(r"\.camp\s*=\s*(\d+)", ch)
        name = re.search(r"\.audio_event_replace_param\s*=\s*\"([^\"]+)\"", ch)
        if not (mid and camp):
            continue
        i = int(mid.group(1))
        if not (1000 <= i < 2000 and i % 10 == 1 and int(camp.group(1)) != 0):
            continue
        agents.append({"id": i, "name": name.group(1) if name else str(i)})
    agents.sort(key=lambda a: a["id"])

    szon = (root / "EquipmentSuitTemplateTb.zon").read_text(encoding="utf-8", errors="replace")
    suit_ids = [int(x) for x in re.findall(r"\.id\s*=\s*(\d+)", szon)]

    ezon = (root / "EquipmentTemplateTb.zon").read_text(encoding="utf-8", errors="replace")
    item_ids = set(int(x) for x in re.findall(r"\.item_id\s*=\s*(\d+)", ezon))

    wzon = (root / "WeaponTemplateTb.zon").read_text(encoding="utf-8", errors="replace")
    weapons = []
    seen_w = set()
    for ch in re.split(r"\n\s*\.\{", wzon):
        mid = re.search(r"\.item_id\s*=\s*(\d+)", ch)
        avid = re.search(r"\.avatar_id\s*=\s*(\d+)", ch)
        wname = re.search(r"\.weapon_name\s*=\s*\"([^\"]+)\"", ch)
        if not mid:
            continue
        iid = int(mid.group(1))
        if iid in seen_w:
            continue
        seen_w.add(iid)
        weapons.append({
            "id": iid,
            "avatarId": int(avid.group(1)) if avid else 0,
            "name": wname.group(1) if wname else "",
        })
    weapons.sort(key=lambda w: w["id"])

    azon = (root / "AvatarSpecialAwakenTemplateTb.zon").read_text(encoding="utf-8", errors="replace")
    awaken_ids = sorted({int(m.group(1)) for m in re.finditer(r"\.avatar_id\s*=\s*(\d+)", azon)})

    # 皮肤：AvatarSkinBaseTemplateTb.zon —— {皮肤id, avatar_id}。
    #   老端存档里只有「当前穿哪套」（AvatarItemSave.skin_id / field 9），没有已解锁列表；
    #   服务端 avatarSkinDress 也没有解锁校验（源码里就一句 TODO），所以这里只是「可选集合」。
    skzon = root / "AvatarSkinBaseTemplateTb.zon"
    skins: list[dict] = []
    if skzon.is_file():
        stxt = skzon.read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r"\.id\s*=\s*(\d+)\s*,\s*\.avatar_id\s*=\s*(\d+)", stxt):
            skins.append({"id": int(m.group(1)), "avatarId": int(m.group(2))})
        skins.sort(key=lambda s: (s["avatarId"], s["id"]))

    # 邦布中文名：模板里的 id 全量 + 已知中文名（未知的留空，UI 回退成 #id）
    bzon = root / "BuddyBaseTemplateTb.zon"
    buddy_ids: list[int] = []
    if bzon.is_file():
        btxt = bzon.read_text(encoding="utf-8", errors="replace")
        buddy_ids = sorted({int(m.group(1)) for m in re.finditer(r"\.id\s*=\s*(\d+)", btxt)})

    return {"agents": agents, "suitIds": suit_ids, "itemIds": item_ids,
            "weapons": weapons, "awakenIds": awaken_ids, "buddyIds": buddy_ids,
            "skins": skins}


def _build_from_tb(root: Path) -> dict:
    """新端：assets/TemplateTb/*.bin（客户端原始 FlatBuffers，见 template_tb.py）。"""
    import template_tb as tb

    agents = []
    for a in tb.avatar_base(root):
        i = int(a["id"])
        # 旧端的过滤口径：1xxx 段、camp != 0、id % 10 == 1。
        # 新端模板没有 camp 字段了，只能靠 unlockable + id 形状（实测：122 条全 unlockable）。
        if not (1000 <= i < 2000 and i % 10 == 1):
            continue
        if not a.get("unlockable", True):
            continue
        agents.append({"id": i, "name": a.get("audioEventReplaceParam") or str(i)})
    agents.sort(key=lambda x: x["id"])

    suit_ids = sorted({int(s["id"]) for s in tb.equipment_suit(root)})
    item_ids = set(tb.equipment(root))
    weapons = [{"id": int(w["id"]), "avatarId": int(w.get("avatarId") or 0),
                "name": w.get("weaponName") or ""} for w in tb.weapon(root)]
    weapons.sort(key=lambda w: w["id"])
    awaken_ids = sorted({int(a["avatarId"]) for a in tb.avatar_special_awaken(root)})

    # ★ 2026-12-06（3.5.1）：新端模板里**已经有** BuddyBaseTemplateTb 和
    #   AvatarSkinBaseTemplateTb 了（3.4.x 那会儿确实没有）。有就读，没有就给空 ——
    #   老的新端源码树（v14 及以前）仍然没有这两张表，不能假设一定存在。
    buddy_ids: list[int] = []
    bpath = root / "BuddyBaseTemplateTb.bin"
    if bpath.is_file():
        buddy_ids = sorted({int(it.int_(0)) for it in tb.read_table(bpath)})

    skins: list[dict] = []
    spath = root / "AvatarSkinBaseTemplateTb.bin"
    if spath.is_file():
        # 字段见 build/convert-templatetb.zig 的 AvatarSkinBaseTemplate：
        #   0 id | 1..3 unk | 4 avatar_id | 5..7 unk | 8 name
        for it in tb.read_table(spath):
            sid, aid = int(it.int_(0)), int(it.int_(4))
            if sid and aid:
                skins.append({"id": sid, "avatarId": aid})
        skins.sort(key=lambda x: (x["avatarId"], x["id"]))

    return {"agents": agents, "suitIds": suit_ids, "itemIds": item_ids,
            "weapons": weapons, "awakenIds": awaken_ids, "buddyIds": buddy_ids,
            "skins": skins}


def build_data(assets: Path, out_path: Path, version: str | None = None) -> dict:
    root = Path(assets)
    new_edition = is_new_assets(root)
    raw = _build_from_tb(root) if new_edition else _build_from_zon(root)
    # ★ 补上「客户端/卡池已有、服务端模板还落后」的预览内容（见 PREVIEW_* 那节）
    raw = merge_preview(raw)

    agents = raw["agents"]
    suit_ids = raw["suitIds"]
    item_ids = raw["itemIds"]
    weapons = raw["weapons"]
    awaken_ids = raw["awakenIds"]

    # 已知套装中文名；新版本出现未知 id 时回退成 "套装 <id>"，UI 里仍可选
    suit_names = {
        31000: "啄木鸟电音",
        31100: "河豚电音",
        31200: "震星迪斯科",
        31300: "自由蓝调",
        31400: "激素朋克",
        31500: "灵魂摇滚",
        31600: "摇摆爵士",
        31800: "混沌爵士",
        31900: "原始朋克",
        32200: "炎狱重金属",
        32300: "混沌重金属",
        32400: "雷暴重金属",
        32500: "极地重金属",
        32600: "獠牙重金属",
        32700: "折枝剑歌",
        32800: "静听嘉音",
        32900: "如影相随",
        33000: "法厄同之歌",
        33100: "云岿如我",
        33200: "山大王",
        33300: "拂晓生花",
        33400: "月光骑士颂",
        33500: "沧浪行歌",
        33600: "流光咏叹",
        33700: "雪兔梦游仙境",
        33800: "囚徒手记",
        33900: "呼啸沙龙",
        34000: "拂晓行纪",
        34100: "谶羽之誓",
        34200: "荆棘玫瑰",
        # 2026-10-30 从 gachabase /drive-discs/beta 拿到的真名（曾经是「套装 34300」占位）。
        # ★ 重生成 data.json 时**必须**带上这两个，否则真名会被占位符覆盖（2026-10-31 踩过）。
        34300: "星之碑",
        34400: "赤翼夜曲",
    }
    suits = []
    for sid in suit_ids:
        suits.append({
            "id": sid,
            "type": sid // 100,
            "name": suit_names.get(sid, f"套装 {sid}"),
            "itemBase": sid + 40,
        })
    suits.sort(key=lambda s: s["id"])

    skin_rows = raw.get("skins") or []
    buddy_ids = raw["buddyIds"]
    buddy_names: dict[str, str] = {}
    if buddy_ids:
        for bid in buddy_ids:
            buddy_names[str(bid)] = BUDDY_NAMES.get(bid, "")
    else:
        # 新端模板里没有邦布表 → **原样保留**已知的邦布名表：
        #   ① 先读输出文件（覆盖写时它是上一版）
        #   ② 再读仓库里那份 data.json（输出到别的路径时，靠它兜住 50001/55001 这类占位 id）
        # 绝不能因为「这次没读到邦布模板」就把整张表删掉。
        buddy_names: dict[str, str] = {}
        for src in (Path(out_path), Path(__file__).resolve().parent / "data.json"):
            try:
                old = json.loads(src.read_text(encoding="utf-8-sig"))
            except (OSError, json.JSONDecodeError, UnicodeDecodeError):
                continue
            for k, v in (old.get("buddies") or {}).items():
                buddy_names.setdefault(str(k), str(v or ""))
        # 再把 BUDDY_NAMES 里新增的（data.json 可能落后）并进去，且**不覆盖已有非空名**
        for bid, name in BUDDY_NAMES.items():
            key = str(bid)
            if name and not buddy_names.get(key):
                buddy_names[key] = name
            else:
                buddy_names.setdefault(key, name or "")

    data = {
        "version": version or detect_version(root),
        "agents": agents,
        "suits": suits,
        "stats": STATS,
        "weapons": weapons,
        # 有潜能激发（AvatarSpecialAwaken）养成线的角色
        "awakenAgentIds": awaken_ids,
        "slots": SLOT_HINTS,
        # 邦布：模板 id → 中文名（nanoka/gachabase 抓；模板里有但两边都没名字的保持空）
        # 为什么要进 data.json：editor 的邦布下拉以前只显示 "#54023"，认不出是哪个。
        "buddies": {k: buddy_names[k] for k in sorted(buddy_names, key=int)},
        # 皮肤：{皮肤 id, 所属角色}。老端存档只有一个「当前穿哪套」，没有解锁列表；
        # 服务端 avatarSkinDress 也没有解锁校验（源码里就一句 TODO），所以这里只是可选集合。
        "skins": skin_rows,
    }
    Path(out_path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print("edition:", "remielle2(TemplateTb)" if new_edition else "legacy(filecfg)")
    print("version:", data["version"])
    print("agents", len(agents), "suits", len(suits), "weapons", len(weapons),
          "itemIds", len(item_ids), "buddies", len(buddy_names))
    if raw.get("_previewAgents") or raw.get("_previewWeapons"):
        print("preview shim:", raw.get("_previewAgents"), raw.get("_previewWeapons"),
              "(服务端模板里还没有，私服更新后自动让位)")
    return data


def main() -> None:
    here = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser(description="重新生成 data.json（资源表快照）")
    ap.add_argument("--assets", type=Path, default=default_assets(),
                    help="remielle 的 assets/filecfg 目录")
    ap.add_argument("--out", type=Path, default=here / "data.json")
    ap.add_argument("--version", default=None, help="不填则自动读 version_info")
    args = ap.parse_args()
    build_data(args.assets, args.out, args.version)


if __name__ == "__main__":
    main()
