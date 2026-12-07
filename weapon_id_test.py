"""音擎 id 自检回归：**软提醒，不拦导出**（2026-11-07 用户定）。

## 语义（重要，别改回硬拦）

用户原话：「拦截这一块每次更新就慢人一步，希望只做软提醒，不要强制不准导出。
          你不能确定你的工具是否就是最新的，所以不要觉得工具没有的就不准用」

背景：`_valid_weapon_ids()` 读的是**本机 remielle 的模板快照**，
而游戏更新比工具快是常态。2026-11-05 那次 `14165` 就是模板没跟上 → 朋友加了卡夫卡专武
被判「非法」；而 3.4.3 上游模板里 **14165 是存在的**（`Weapon_S_1651`，avatar_id 1651）。
把「工具不认识」当成「游戏里不存在」，等于用可能过期的预言否决用户的存档。

所以：
  · `problems` = 真会把存档写坏的结构性错误（uid 撞号 / 悬空引用 / 盘位错位）→ 仍然拦。
  · `warnings` = 只是「工具不认识这个 id」→ 只提醒，`ok` 不受影响。
  · `badWeapons` = 名单本身，给前端/命令行展示用。

## 钉住这几件事

  ① 干净档 ok、无 warning、无 badWeapons（122 条无关项全绿）；
  ② **表外 id 不再让 ok=False**（软提醒），但必须进 `warnings` + `badWeapons`；
  ③ warnings 文案要同时说清「可能是工具旧了，照常导出」和「可能是猜的 id，服务端会崩」；
  ④ 结构性错误（uid 撞号）**依然要拦** —— 改软不能把真硬闸也放松了；
  ⑤ 真·卡夫卡专武 14165 现在被认作合法（3.4.3 起）。
  ⑥ 删掉表外音擎后自检恢复完全干净。

跑法：python weapon_id_test.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gear_io import (  # noqa: E402
    WEAPON_UID_BASE,
    _valid_weapon_ids,
    build_bin_from_gear,
    load_gear,
    verify_bin,
)

SAVE = Path(__file__).with_name("default_save_legacy.bin")
UID = 666

results = []


def ok(name, cond, extra=""):
    results.append((bool(cond), name, extra))
    print(("PASS  " if cond else "FAIL  ") + name + (f" · {extra}" if extra else ""))


def main() -> int:
    raw = SAVE.read_bytes()
    g = load_gear(UID, raw=raw)
    valid = _valid_weapon_ids()

    ok("拿到音擎 id 全集（模板或 data.json）", len(valid) > 50, f"{len(valid)} 条")

    # ★ 3.4.3 起 14165 = Weapon_S_1651（卡夫卡专武）真的在模板里
    ok("卡夫卡专武 14165 在资源表里（3.4.3）", 14165 in valid,
       "不在的话说明用的还是 3.4.2 的模板快照")

    payload = {
        "agents": g["agents"],
        "weapons": g["weapons"],
        "bagDiscs": g["bagDiscs"],
        "origRaw": g["origRaw"],
        "extraFields": g["extraFields"],
        "changedEquipUids": [],
        "changedWeapons": True,
    }
    clean = build_bin_from_gear(payload)
    chk = verify_bin(clean)
    ok("干净档 verify_bin ok", chk.get("ok") and not chk.get("problems"), str(chk.get("problems")))
    ok("干净档没有误报表外音擎", chk.get("badWeapons") == [], str(chk.get("badWeapons")))
    ok("干净档没有软提醒", chk.get("warnings") == [], str(chk.get("warnings")))

    # ② 一个**真的不存在**的 id（用 14999，避开任何真实专武编号段）
    GHOST = 14999
    ok("（前提）14999 确实不在资源表里", GHOST not in valid)
    ghost = {"uid": 9999, "id": GHOST, "level": 60, "star": 5, "refine": 1}
    broken_payload = dict(payload)
    broken_payload["weapons"] = g["weapons"] + [ghost]
    broken = build_bin_from_gear(broken_payload)
    chk2 = verify_bin(broken)

    ok(f"★ 表外音擎 #{GHOST} 不再让 ok=False（软提醒，不拦导出）",
       chk2.get("ok") is True and not chk2.get("problems"),
       f"ok={chk2.get('ok')} problems={chk2.get('problems')}")
    ok(f"★ 但必须进 warnings 并点名 #{GHOST}",
       GHOST in (chk2.get("badWeapons") or []),
       str(chk2.get("badWeapons")))
    ok("warnings 里给出「可能是工具旧了，照常导出」",
       any("工具" in w and ("照常导出" in w or "落后" in w) for w in (chk2.get("warnings") or [])),
       str(chk2.get("warnings"))[:120])
    ok("warnings 里也提醒「手输猜的 id 可能让服务端崩」",
       any("invalid enum value" in w or "panic" in w for w in (chk2.get("warnings") or [])),
       str(chk2.get("warnings"))[:120])

    # ④ 结构性错误仍然硬拦（改软不能把真硬闸放松）
    #   直接改「已构建好、本身合法」的 bin 里的一个盘位引用，让它指向不存在的 uid。
    #   这正是 verify_bin 存在的意义：能吃下从别处拿来的坏档。
    from gen_usd import EQUIP_UID_BASE, f_bytes, f_varint, parse_message, tag  # noqa: E402

    def repack(d: dict) -> bytes:
        """把 parse_message 的结果写回去（保持字段顺序）。"""
        out = b""
        for k, vals in d.items():
            for wire, v in vals:
                if wire == 0:
                    out += f_varint(k, int(v))
                elif wire == 2:
                    out += f_bytes(k, v)
                else:
                    out += tag(k, wire) + v      # 1/5 定长，原样带过
        return out

    msg = parse_message(clean)
    corrupted = False
    if 2 in msg:
        agents_blk = parse_message(msg[2][0][1])
        items = list(agents_blk.get(1, []))
        if items:
            _w, first = items[0]
            aim = parse_message(first)
            uids = list(aim.get(11, []))
            if uids:
                orig_field_wire, _orig = uids[0]
                uids[0] = (orig_field_wire, EQUIP_UID_BASE + 999999)   # 悬空引用
                aim[11] = uids
                items[0] = (_w, repack(aim))
                agents_blk[1] = items
                msg[2] = [(msg[2][0][0], repack(agents_blk))]
                chk_d = verify_bin(repack(msg))
                corrupted = True
                ok("★ 盘位指向不存在的 uid（结构性错误）仍然硬拦 ok=False",
                   chk_d.get("ok") is False and bool(chk_d.get("problems")),
                   str(chk_d.get("problems"))[:100])
    if not corrupted:
        ok("（跳过）没能构造出悬空引用样本", True, "存档结构不符预期")

    # ③ 删掉之后必须完全恢复干净
    kept = [w for w in g["weapons"] if int(w["id"]) != GHOST]
    fixed_payload = dict(payload)
    fixed_payload["weapons"] = kept
    fixed = build_bin_from_gear(fixed_payload)
    chk3 = verify_bin(fixed)
    ok("删掉表外音擎后 verify_bin 完全干净",
       chk3.get("ok") and not chk3.get("problems") and not chk3.get("warnings"),
       f"{chk3.get('problems')} / {chk3.get('warnings')}")

    back = load_gear(UID, raw=fixed)
    ok("读回来确实没有表外音擎了",
       not [w for w in back["weapons"] if int(w["id"]) not in valid],
       f"{len(back['weapons'])} 把")
    ok("删武器不牵连角色数量", len(back["agents"]) == len(g["agents"]), f"{len(back['agents'])}")

    # ④ 戴着表外音擎：也只是提醒（不是拦），解绑后完全干净
    bound_payload = dict(payload)
    bound_payload["weapons"] = g["weapons"] + [ghost]
    agents = [dict(a) for a in g["agents"]]
    target = agents[0]
    target["weaponUid"] = WEAPON_UID_BASE + ghost["uid"]
    target["weapon"] = ghost
    bound_payload["agents"] = agents
    bound = build_bin_from_gear(bound_payload)
    chk_bound = verify_bin(bound)
    ok("戴着表外音擎也照样能导出（只提醒）",
       chk_bound.get("ok") is True, str(chk_bound.get("problems")))
    ok("戴着的情况 warnings 里也点名了",
       GHOST in (chk_bound.get("badWeapons") or []), str(chk_bound.get("badWeapons")))

    agents2 = [dict(a) for a in agents]
    agents2[0]["weaponUid"] = 0
    agents2[0]["weapon"] = None
    unbound_payload = dict(payload)
    unbound_payload["agents"] = agents2
    unbound_payload["weapons"] = kept
    unbound = build_bin_from_gear(unbound_payload)
    chk_un = verify_bin(unbound)
    ok("解绑 + 删除后完全干净",
       chk_un.get("ok") and not chk_un.get("warnings"),
       f"{chk_un.get('problems')} / {chk_un.get('warnings')}")

    bad = [r for r in results if not r[0]]
    print(f"\n结果：{len(results) - len(bad)}/{len(results)} 通过")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
