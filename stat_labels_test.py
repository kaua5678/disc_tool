# -*- coding: utf-8 -*-
"""stat_labels_test.py —— 元素伤词条的 key ↔ 中文名必须和服务端枚举一致。

★ 这条测试来自 2026-11-04 用户朋友报的真 bug：
  「盘子编辑里选的电伤主词条，游戏里显示成以太伤」。

根因：`build_data.py` 的 STATS 把 315/316/317/318/319 这 5 个元素 id 的中文名
写错位了（写成了 Ice=318 / Elec=319 / Phys=317 / Ether=315），而客户端与服务端
的枚举是：

    AddedDamageRatioPhysics3 = 31503   Phys   物理伤
    AddedDamageRatioFire3    = 31603   Fire   火伤
    AddedDamageRatioIce3     = 31703   Ice    冰伤
    AddedDamageRatioElec3    = 31803   Elec   电伤
    AddedDamageRatioEther3   = 31903   Ether  以太伤
    AddedDamageRatioWind3    = 32303   Wind   风伤

（依据：remielle `gamesv/src/logic/battle.zig` 的 Property 枚举 + gachabase 官方
套装效果文案 + 客户端 `EquipmentSuitTemplateTb.zon` 的三方交叉验证。）

因为「电伤」被绑到 31903（其实是以太），写盘后游戏里就显示成以太伤。
**这是标签错误，不是编码错误**——存档里存的只有 key，所以修标签不会改坏已有存档。

用法：python stat_labels_test.py
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

fails: list[str] = []
n = 0


def ok(name: str, cond: bool, detail: str = "") -> None:
    global n
    n += 1
    if cond:
        print(f"PASS  {name}" + (f" · {detail}" if detail else ""))
    else:
        print(f"FAIL  {name}" + (f" · {detail}" if detail else ""))
        fails.append(name)


# 客户端 Property 枚举里的元素 id → 中文名（唯一事实来源）
ELEMENTS = {
    31503: ("Phys", "物伤"),
    31603: ("Fire", "火伤"),
    31703: ("Ice", "冰伤"),
    31803: ("Elec", "电伤"),
    31903: ("Ether", "以太伤"),
    32303: ("Wind", "风伤"),
}


def load_data() -> dict:
    return json.loads((ROOT / "data.json").read_text(encoding="utf-8-sig"))


def check_server_enum_agrees() -> None:
    """拿 remielle 源码复核上面这张表，防止表本身写错。"""
    try:
        import locate

        rem = locate.resolve_paths({}).get("remielle") or ""
    except Exception:  # noqa: BLE001
        rem = ""
    zig = Path(rem) / "gamesv" / "src" / "logic" / "battle.zig" if rem else None
    if not zig or not zig.is_file():
        print("SKIP  服务端源码不在本机，跳过 battle.zig 复核（其余断言照常）")
        return
    text = zig.read_text(encoding="utf-8", errors="replace")
    # 源码里物理叫 Physics（枚举名 AddedDamageRatioPhysics3），其余是 Fire/Ice/Elec/Ether/Wind
    src_ident = {"Phys": "Physics"}
    for key, (ident, label) in ELEMENTS.items():
        name = src_ident.get(ident, ident)
        m = re.search(rf"\.?AddedDamageRatio{name}3 = (\d+)", text)
        ok(f"battle.zig 的 {name}3 = {key}", bool(m) and int(m.group(1)) == key,
           f"源码是 {m.group(1) if m else '缺'}")


def check_suit_template_agrees() -> None:
    """套装 2 件套属性也带元素 id：32600 獠牙重金属(物理) 必须指向 31503 这类交叉验证。

    只信一个源容易重犯同样的错，所以拿模板再对一遍。
    """
    try:
        import locate

        rem = locate.resolve_paths({}).get("remielle") or ""
    except Exception:  # noqa: BLE001
        rem = ""
    zon = Path(rem) / "assets" / "filecfg" / "EquipmentSuitTemplateTb.zon" if rem else None
    if not zon or not zon.is_file():
        print("SKIP  套装模板不在本机，跳过交叉验证")
        return
    text = zon.read_text(encoding="utf-8", errors="replace")
    # 已知套装 → 它 2 件套的元素（官方文案，gachabase 核对过）
    expect = {32600: 31503, 32200: 31603, 32500: 31703, 32400: 31803, 32300: 31903}
    for sid, key in expect.items():
        m = re.search(
            rf"\.id = {sid},(?:.|\n)*?\.primary_suit_propertys = \.\{{\.\{{ \.property = (\d+)",
            text,
        )
        ok(f"套装 {sid} 的 2 件套属性是 {key}", bool(m) and int(m.group(1)) == key,
           f"模板是 {m.group(1) if m else '缺'}")


def main() -> int:
    data = load_data()
    by_key = {int(s["key"]): s for s in data.get("stats") or []}

    # 1) data.json（UI 的单一事实来源）里，每个元素 key 的中文名必须对
    for key, (ident, label) in ELEMENTS.items():
        st = by_key.get(key)
        ok(f"data.json {key} 是 {label}", bool(st) and st.get("label") == label,
           f"实际 {st.get('label') if st else '缺'}")

    # 2) data.json 的英文 id 也要对（gen_usd / 历史脚本按名字索引）
    for key, (ident, _label) in ELEMENTS.items():
        st = by_key.get(key) or {}
        ok(f"data.json {key} 的 id 是 {ident}", st.get("id") == ident, f"实际 {st.get('id')}")

    # 3) 用户症状回归：编辑器里「电伤」这一项必须对应 31803，不能是 31903
    dian = [k for k, s in by_key.items() if (s.get("label") or "") == "电伤"]
    ok("「电伤」只对应一个 key", len(dian) == 1, f"命中 {dian}")
    ok("★ 选「电伤」写进存档的是 31803（否则游戏里显示成以太伤）",
       dian == [31803], f"实际 {dian}")

    # 4) 兜底表不许漂移：gear_io.STAT_NAMES 与 gen_usd.P
    import gear_io

    for key, (ident, label) in ELEMENTS.items():
        ok(f"gear_io.STAT_NAMES[{key}] = {label}", gear_io.STAT_NAMES.get(key) == label,
           f"实际 {gear_io.STAT_NAMES.get(key)}")

    import gen_usd

    for key, (ident, label) in ELEMENTS.items():
        got = gen_usd.P.get(ident)
        ok(f"gen_usd.P['{ident}'][0] = {key}", bool(got) and got[0] == key,
           f"实际 {got[0] if got else '缺'}")

    # 5) 与服务端枚举 / 客户端模板交叉验证（本机有源码时）
    check_server_enum_agrees()
    check_suit_template_agrees()

    # 6) 主词条位置：元素伤只能出在 5 号位（顺手守住，别把 6 号位放开）
    for key in ELEMENTS:
        st = by_key.get(key) or {}
        ok(f"{key} 只允许 5 号位", st.get("mainSlots") == [5], f"实际 {st.get('mainSlots')}")

    print(f"\n{'全部通过' if not fails else '失败'}：{n - len(fails)}/{n}")
    if fails:
        print("失败项：" + "；".join(fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    raise SystemExit(main())
