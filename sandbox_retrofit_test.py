"""沙箱全链路验证「改当前盘子（只换套装）」：真实 HTTP → 服务端写盘 → 读回比对。

不碰玩家存档：SAVE_DIR 指向临时沙箱（locate.resolve_paths 认这个环境变量）。
步骤：起一个沙箱 server（8799）→ 读档 → 模拟前端 applyRetrofit 改 4 件套 → 走
/api/bin/build?write=1 → 读回 → 逐盘位比对（除被换的 4 件，其余必须 0 漂移）。

★ server.py 启动会把实际端口写回 config.json（AGENTS.md 记过这个坑），
  所以本脚本跑完**自动把 config.json 的 port 还原**成跑之前的值。
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "config.json"
UID = 666
PORT = 8799


def http(path: str, data: dict | None = None):
    url = f"http://127.0.0.1:{PORT}{path}"
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="disc_sandbox_"))
    # server.py 启动会把端口写回 config.json；这里先记住原值，跑完还原。
    cfg_before = CONFIG.read_text(encoding="utf-8") if CONFIG.exists() else None
    # 沙箱用的基准存档（**旧端 protobuf**，本测试验的是旧端口径）：
    #   default_save_legacy.bin 是旧端样本；没有才用本机 USD_666.bin 的**副本**。
    #   ★ 2026-12-07：`default_save.bin` 已经换成**新端 v15**（用户要求「默认直接就是新端」），
    #     所以这里不能再用它当旧端基准。
    seed = ROOT / "default_save_legacy.bin"
    if not seed.exists():
        seed = Path(r"F:\3.2\remielle\Persistent\LocalStorage\USD_666.bin")
    shutil.copy2(seed, tmp / "USD_666.bin")
    # ★★ 2026-12-06：种子档可能带 Windows **只读**属性（用户给的那份就是），
    #   copy2 会把它带进沙箱 → 后面写盘报 PermissionError，长得像「存档坏了」。
    #   复制完必须补回写权限（沙箱里要能改它）。
    try:
        _dst = tmp / "USD_666.bin"
        _dst.chmod(_dst.stat().st_mode | 0o200)
    except OSError:
        pass
    print(f"沙箱基准存档：{seed}")
    env = dict(os.environ)
    env["SAVE_DIR"] = str(tmp)
    env["DISC_TOOL_PORT"] = str(PORT)
    env["REMEILLE"] = str(ROOT.parent.parent / "3.2" / "remielle")
    # ★ 2026-12-06：测试起 server.py 必须关掉自动开浏览器 + 不开控制台窗口
    #   （用户报「每次测试都弹 4 个窗口还把我拉到前台」）
    env["DISC_TOOL_NO_BROWSER"] = "1"

    proc = subprocess.Popen(
        [sys.executable, "server.py"], cwd=str(ROOT), env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    results = []
    try:
        health = {}
        for _ in range(40):
            try:
                health = http("/api/health")
                if health.get("ok"):
                    break
            except Exception:
                time.sleep(0.25)
        else:
            print("服务没能起来")
            return 1

        # 回归：显式 SAVE_DIR 里的 USD_*.bin 是旧端档；不能被自动探测到的
        # cecilia 根覆盖成新端，否则首个 /api/gear 会去读不存在的 666.bin。
        if health.get("saveFormat") != "legacy":
            raise AssertionError(
                f"沙箱 USD_666.bin 应按 legacy 读取，实际 saveFormat={health.get('saveFormat')!r}"
            )

        gear = http(f"/api/gear?uid={UID}")
        agents = gear["agents"]
        host = next(a for a in agents if len([d for d in a.get("discs") or [] if d]) >= 4)
        print(f"角色 {host['id']} 穿 {len([d for d in host['discs'] if d])} 件")

        # 统计换之前的状态（深拷贝！后面会原地改 agents，浅引用会被一起改掉）
        before = {(a["id"], i): json.loads(json.dumps(d))
                  for a in agents for i, d in enumerate(a.get("discs") or []) if d}
        bag_before = len([d for d in (gear.get("bagDiscs") or []) if d])

        # 模拟前端 currentSuitLayout：件数最多的当 4 件套
        cnt = {}
        for d in host["discs"]:
            if d:
                cnt[d["suitId"]] = cnt.get(d["suitId"], 0) + 1
        suit4 = max(cnt.items(), key=lambda kv: (kv[1], -kv[0]))[0]
        new_suit = 33200 if suit4 != 33200 else 33100
        print(f"4 件套 {suit4} -> {new_suit}")

        changed_uids = []
        n = 0
        for i, d in enumerate(host["discs"]):
            if not d or d["suitId"] != suit4:
                continue
            d["suitId"] = new_suit
            d["itemId"] = new_suit + 40 + (i + 1)
            d["isNew"] = True
            changed_uids.append(d["uid"])
            n += 1
        print(f"改了 {n} 件")

        payload = {
            "playerUid": UID,
            "agents": agents,
            "weapons": gear["weapons"],
            "bagDiscs": gear["bagDiscs"],
            "extraFields": gear.get("extraFields") or {},
            "origRaw": gear.get("origRaw"),
            "changedIds": [host["id"]],
            "changedEquipUids": changed_uids,
            "changedWeapons": False,
            "write": True,          # 真的写沙箱里的 USD_666.bin（不碰玩家存档）
        }
        res = http("/api/bin/build", payload)
        results.append(("服务端写盘返回 written=True", res.get("written") is True, str(res)[:200]))
        results.append(("写盘自检 ok（无 problems）", (res.get("check") or {}).get("ok") is True
                        and not (res.get("check") or {}).get("problems"), str((res.get("check") or {}).get("problems"))))

        # 读回
        back_gear = http(f"/api/gear?uid={UID}")
        after = {(a["id"], i): d for a in back_gear["agents"] for i, d in enumerate(a.get("discs") or []) if d}

        # 被换的 4 件：套装变了、uid 没变、词条没变
        swapped_slots = [(host["id"], i) for i in range(6)
                         if before.get((host["id"], i)) and before[(host["id"], i)]["suitId"] == suit4]
        swapped_ok, words_ok = True, True
        for key in swapped_slots:
            b, a = before[key], after.get(key)
            if not a or a["uid"] != b["uid"] or a["suitId"] != new_suit or a["itemId"] != new_suit + 40 + (key[1] + 1):
                swapped_ok = False
            if a and (json.dumps(a["main"], sort_keys=True) != json.dumps(b["main"], sort_keys=True)
                      or json.dumps(a["subs"], sort_keys=True) != json.dumps(b["subs"], sort_keys=True)
                      or a["level"] != b["level"] or a["star"] != b["star"]):
                words_ok = False
        results.append((f"{len(swapped_slots)} 件换成新套装、uid 不变、itemId 跟随盘位", swapped_ok, ""))
        results.append(("主词条/副词条/强化/等级/星级 一件都没漂", words_ok, ""))

        # 其余盘位必须零漂移
        drift = []
        for key, b in before.items():
            if key in swapped_slots:
                continue
            a = after.get(key)
            if not a or json.dumps(a, sort_keys=True, ensure_ascii=False) != json.dumps(b, sort_keys=True, ensure_ascii=False):
                drift.append(key)
        results.append((f"其余 {len(before) - len(swapped_slots)} 件零漂移", not drift, str(drift[:5])))
        results.append(("背包数量不变", len([d for d in (back_gear.get("bagDiscs") or []) if d]) == bag_before,
                        f"{bag_before} -> {len([d for d in (back_gear.get('bagDiscs') or []) if d])}"))

        # ---------------- ② 改词条（重配主词条 + 重排副词条）：还是同一批盘 ----------------
        # 走的是前端 applyRetrofit(ag, rows, stat) 的产物：uid / 等级 / 星级不动，
        # 只换 main/subs。验证「改词条也能真的写进 bin 并读回来」。
        gear2 = http(f"/api/gear?uid={UID}")
        agents2 = gear2["agents"]
        host2 = next(a for a in agents2 if a["id"] == host["id"])
        before2 = {(a["id"], i): json.loads(json.dumps(d))
                   for a in agents2 for i, d in enumerate(a.get("discs") or []) if d}
        new_subs = [
            {"key": 12102, "base": 300, "add": 4, "name": "攻击力 %"},
            {"key": 11102, "base": 300, "add": 2, "name": "生命值 %"},
            {"key": 0, "base": 0, "add": 0, "name": ""},
            {"key": 0, "base": 0, "add": 0, "name": ""},
        ]
        changed2, main_slot, other_slot = [], None, None
        for i, d in enumerate(host2["discs"]):
            if not d:
                continue
            d["subs"] = [dict(s) for s in new_subs]          # 重排副词条：6 个盘位全改
            if (d.get("slot") or (i + 1)) == 4:              # 重配主词条：只动 4 号位
                d["main"] = {"key": 21103, "base": 1200, "add": 1, "name": "暴击伤害"}
                main_slot = i
            elif other_slot is None:
                other_slot = i
            d["isNew"] = True
            changed2.append(d["uid"])
        print(f"② 重排 {len(changed2)} 件盘的副词条，4 号位主词条换成暴击伤害")

        payload2 = dict(payload)
        payload2.update({
            "agents": agents2,
            "weapons": gear2["weapons"],
            "bagDiscs": gear2["bagDiscs"],
            "extraFields": gear2.get("extraFields") or {},
            "origRaw": gear2.get("origRaw"),
            "changedEquipUids": changed2,
            "write": True,
        })
        res2 = http("/api/bin/build", payload2)
        results.append(("② 改词条：服务端写盘 written=True", res2.get("written") is True, str(res2)[:150]))
        results.append(("② 写盘自检 ok（无 problems）",
                        (res2.get("check") or {}).get("ok") is True
                        and not (res2.get("check") or {}).get("problems"),
                        str((res2.get("check") or {}).get("problems"))))

        back2 = http(f"/api/gear?uid={UID}")
        after2 = {(a["id"], i): d for a in back2["agents"] for i, d in enumerate(a.get("discs") or []) if d}
        host_keys = [(host["id"], i) for i, d in enumerate(host2["discs"]) if d]
        subs_ok = all(
            [(s["key"], s["base"], s["add"]) for s in (after2[k].get("subs") or [])]
            == [(12102, 300, 4), (11102, 300, 2)]
            for k in host_keys)
        main_ok = (after2[(host["id"], main_slot)]["main"]["key"] == 21103
                   and after2[(host["id"], main_slot)]["main"]["base"] == 1200
                   and after2[(host["id"], other_slot)]["main"]["key"]
                   == before2[(host["id"], other_slot)]["main"]["key"])
        keep_ok = all(after2[k]["uid"] == before2[k]["uid"]
                      and after2[k]["suitId"] == before2[k]["suitId"]
                      and after2[k]["itemId"] == before2[k]["itemId"]
                      and after2[k]["level"] == before2[k]["level"]
                      and after2[k]["star"] == before2[k]["star"] for k in host_keys)
        drift2 = [k for k, b in before2.items() if k not in host_keys
                  and json.dumps(after2.get(k) or {}, sort_keys=True, ensure_ascii=False)
                  != json.dumps(b, sort_keys=True, ensure_ascii=False)]
        results.append((f"② {len(host_keys)} 件盘的副词条真写进去了（攻击力%+4 / 生命值%+2）", subs_ok, ""))
        results.append(("② 只有 4 号位主词条变了（暴击伤害 / base 1200），其它盘位主词条没动", main_ok, ""))
        results.append(("② uid / 套装 / itemId / 等级 / 星级 一件都没动", keep_ok, ""))
        results.append((f"② 其余 {len(before2) - len(host_keys)} 件零漂移", not drift2, str(drift2[:5])))
        results.append(("② 背包数量不变",
                        len([d for d in (back2.get("bagDiscs") or []) if d])
                        == len([d for d in (gear2.get("bagDiscs") or []) if d]), ""))

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        # 还原 config.json 的 port（server.py 启动时把它改成沙箱端口了）
        if cfg_before is not None:
            try:
                now = CONFIG.read_text(encoding="utf-8")
                if now != cfg_before:
                    CONFIG.write_text(cfg_before, encoding="utf-8")
                    print("已还原 config.json（沙箱端口不留在配置里）")
            except OSError:
                pass

    print()
    bad = 0
    for name, cond, extra in results:
        print(("PASS  " if cond else "FAIL  ") + name + (f" · {extra}" if extra else ""))
        if not cond:
            bad += 1
    print(f"\n{len(results) - bad}/{len(results)} 通过")
    shutil.rmtree(tmp, ignore_errors=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
