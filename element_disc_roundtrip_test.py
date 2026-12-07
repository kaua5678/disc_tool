# -*- coding: utf-8 -*-
"""element_disc_roundtrip_test.py —— 「选电伤 → 写盘 → 读回」整条链路必须都是电伤。

2026-11-04 用户朋友报的 bug：盘子编辑里选「电伤」主词条，游戏里显示以太伤。
根因是 STATS 表把元素 id 的**中文名**标错位了（315/316/317/318/319 整体错开一位），
写盘时用的是错位后的 key，所以游戏按 key 解释就成了另一个元素。

这条测试直接走真实编码/解码（不碰玩家存档）：
  1. 造一件 5 号位主词条 = 31803 的盘 → encode → decode，key 必须还是 31803；
  2. 读回来的 name 必须是「电伤」；
  3. 六个元素逐个走一遍，key → name → key 必须闭合（防再次漂移）；
  4. 用户症状级断言：编辑器里「电伤」对应的 key 送进写盘，读回来不是「以太伤」。

用法：python element_disc_roundtrip_test.py
"""
from __future__ import annotations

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


ELEMENTS = {
    31503: "物伤",
    31603: "火伤",
    31703: "冰伤",
    31803: "电伤",
    31903: "以太伤",
    32303: "风伤",
}


def main() -> int:
    import copy

    import gear_io

    SAVE = ROOT / "default_save_legacy.bin"
    base_gear = gear_io.load_gear(666, raw=SAVE.read_bytes())
    print(f"基准存档：{SAVE.name}（{len(base_gear.get('agents') or [])} 个角色）\n")

    def build_with(main_key: int) -> dict:
        """把基准档里第一个 5 号位盘的主词条换成 main_key，走真实 build_bin_from_gear。"""
        work = copy.deepcopy(base_gear)
        holder = None
        for a in work["agents"]:
            discs = a.get("discs") or [None] * 6
            if len(discs) >= 5 and discs[4]:
                holder = (a, 4)
                break
        if holder is None:
            raise SystemExit("基准存档里没有 5 号位盘，换一份再跑")
        ag, idx = holder
        d = dict(ag["discs"][idx])
        d["main"] = {"key": main_key, "base": 750, "add": 0}
        ag["discs"][idx] = d
        work.setdefault("changedIds", []).append(ag["id"])
        work.setdefault("changedEquipUids", []).append(d["uid"])
        work["forceReencode"] = True
        blob = gear_io.build_bin_from_gear(work)
        back = gear_io.load_gear(666, raw=blob)
        got = next(x for x in back["agents"] if x["id"] == ag["id"])["discs"][idx]
        return got

    # 1) 六个元素：写盘读回后 key 与名字都要对（旧代码在这里全错位）
    for key, label in ELEMENTS.items():
        got = build_with(key)
        main = got.get("main") or {}
        ok(f"{key} 写盘读回 key 不变", main.get("key") == key, f"实际 {main.get('key')}")
        ok(f"{key} 写盘读回叫「{label}」", main.get("name") == label, f"实际 {main.get('name')}")

    # 2) 用户症状级断言：选「电伤」，游戏侧读出来绝不能是以太伤
    got = build_with(31803)
    name = (got.get("main") or {}).get("name")
    ok("★ 选「电伤」→ 存档读回是电伤（不是以太伤）", name == "电伤", f"实际 {name}")

    # 3) 六个名字两两不同：曾经 5 个整体错位，光看「每 key 都有名字」发现不了
    labels = [gear_io.STAT_NAMES[k] for k in ELEMENTS]
    ok("六个元素名互不相同", len(set(labels)) == len(labels), ",".join(labels))

    # 4) data.json 与 gear_io 兜底表口径一致
    import json

    data = json.loads((ROOT / "data.json").read_text(encoding="utf-8-sig"))
    by_key = {int(s["key"]): s["label"] for s in data["stats"]}
    for key, label in ELEMENTS.items():
        ok(f"data.json 与 gear_io 对 {key} 口径一致",
           by_key.get(key) == label and gear_io.STAT_NAMES.get(key) == label,
           f"data={by_key.get(key)} gear_io={gear_io.STAT_NAMES.get(key)}")

    # 5) 本机真实档案做旁证（只读，不写盘）。
    #
    # ★★★ 2026-12-06 订正：这条以前断言「**每件**元素盘都必须等于角色自身元素」，
    #   把玩家自己的配装选择当成了硬规律。换种子档后立刻假红：
    #     · 1371（电）戴着 以太伤 盘、1601（电）戴着 火伤 盘 ——
    #       这不是存档损坏，是玩家**故意**这么配（击破/异常手给别的元素打工很常见）。
    #   真正的规律只有一条、而且是**有方向的**：
    #     「元素盘 key 对应的元素，必须和 data.json / gear_io 里的口径一致」——
    #     这条上面的 1)~4) 已经用**所有六个元素**逐条钉死了（写盘→读回→标签）。
    #   存档旁证能提供的额外价值只剩：**大多数**元素盘确实是本元素（说明口径不是反的）。
    #   所以这里改成「多数一致」的弱断言 + 把不一致的明细打出来（不当失败），
    #   这样换任何人的存档都不会假红，但一旦口径整体接反（全都不一致）仍然会炸。
    elem_of = load_agent_elements()
    if elem_of:
        expect_key = {"Electric": 31803, "Ether": 31903, "Physical": 31503,
                      "Ice": 31703, "Fire": 31603, "Wind": 32303}
        checked = match = 0
        mismatches = []
        for ag in base_gear.get("agents") or []:
            want = expect_key.get(elem_of.get(ag.get("id"), ""))
            if not want:
                continue
            for d in ag.get("discs") or []:
                if not d or not d.get("main"):
                    continue
                k = d["main"].get("key")
                if k not in ELEMENTS:
                    continue
                checked += 1
                if k == want:
                    match += 1
                else:
                    mismatches.append(f"{ag['id']}/{d.get('slot')}号位={ELEMENTS[k]}(应是{ELEMENTS[want]})")
        # 「多数」而不是「全部」：配装是玩家自由，不是格式规律
        ok("本机存档旁证：多数元素盘与角色元素一致（口径没接反）",
           checked > 0 and match * 2 > checked,
           f"核了 {checked} 件，一致 {match} 件"
           + (f"；玩家自定义的 {len(mismatches)} 件：{', '.join(mismatches[:4])}" if mismatches else ""))
        if mismatches:
            print(f"   （以下 {len(mismatches)} 件是玩家自己的配装选择，不算错：{', '.join(mismatches[:6])}）")
    else:
        print("SKIP  没有 agent_names.js，跳过真实存档旁证")

    print(f"\n{'全部通过' if not fails else '失败'}：{n - len(fails)}/{n}")
    if fails:
        print("失败项：" + "；".join(fails))
    return 0 if not fails else 1


def load_agent_elements() -> dict:
    """从 analytics/agent_names.js（自动生成的角色表）读 id → 元素英文名。"""
    import re

    f = ROOT / "analytics" / "agent_names.js"
    if not f.is_file():
        return {}
    text = f.read_text(encoding="utf-8", errors="replace")
    rows = re.findall(r'"id":\s*(\d+),[\s\S]{0,400}?"element":\s*"(\w+)"', text)
    return {int(k): v for k, v in rows}


if __name__ == "__main__":
    raise SystemExit(main())
