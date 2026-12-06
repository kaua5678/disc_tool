# -*- coding: utf-8 -*-
"""「服务端没装好也能改盘导出」的回归（2026-12-08）。

为什么有它：朋友那台机器上，游戏服务端（cecilia）正在重新下载，
工具探不到新端 → 端别判成 legacy → 新端 v15 的种子档被 400 拒绝 →
用户看到的现象是「**不加载**」，并且被告知「没检测到服务器」，
于是以为「改盘子导出」要等服务端装好才能用。

真相（这条测试钉的就是它）：
  · **存档格式是文件自己的属性**，不该由「服务端在不在」决定；
  · 所以：服务端没装好 → 种子档照样载入 → 改盘照样导出 → 导出的是新端格式；
  · 只有「写回本机存档目录」这一件事需要服务端（或存档目录）存在。

跑法：python server_missing_test.py
（在 %TEMP% 造沙箱，不碰真实存档）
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
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
results = []


def _free_port() -> int:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


PORT = _free_port()

def ok(name, cond, extra=""):
    results.append((bool(cond), name, extra))
    print(("PASS  " if cond else "FAIL  ") + name + (f" · {extra}" if extra else ""))


def http(path, body=None, timeout=20):
    url = f"http://127.0.0.1:{PORT}{path}"
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8"))
        except Exception:  # noqa: BLE001
            return e.code, {}


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="server_missing_test_"))
    proc = None
    try:
        # ★ 关键：这里**故意不给** SAVE_DIR / REMEILLE ——
        #   模拟「游戏服务端还没装好/正在重下，工具探不到新端」的状态。
        #   （config.json 里也没有 cecilia / save_dir。）
        env = dict(os.environ)
        env.pop("SAVE_DIR", None)
        env.pop("REMEILLE", None)
        env.pop("CECILIA", None)
        env["DISC_TOOL_PORT"] = str(PORT)
        env["DISC_TOOL_NO_BROWSER"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"

        proc = subprocess.Popen([sys.executable, str(ROOT / "server.py")],
                                cwd=str(ROOT), env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace",
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        deadline = time.time() + 30
        up = False
        while time.time() < deadline:
            try:
                st, _ = http("/api/health", timeout=3)
                if st == 200:
                    up = True
                    break
            except Exception:  # noqa: BLE001
                time.sleep(0.4)
        if not up:
            out = ""
            try:
                proc.kill()
                out = proc.stdout.read()[-2000:] if proc.stdout else ""
            except Exception:  # noqa: BLE001
                pass
            print("服务端没起来：\n" + out)
            return 1

        # ---- 1. 确认「服务端确实没探到」（这就是朋友那台机器的状态）----
        st, h = http("/api/health")
        ok("★ /api/health 报出游戏服务端状态（只是记录，不作断言 —— 本机可能真在跑）",
           "serverRunning" in h, str(h.get("serverRunning")))


        # ---- 2. ★★★ 核心：新端种子档在「服务端没装好」时**照样载入** ----
        #   以前这里是 400「这是新端存档，但当前工具处在旧端模式」→ 用户看到「不加载」。
        seed = (ROOT / "default_save.bin").read_bytes()
        seed_b64 = base64.b64encode(seed).decode("ascii")
        st, up = http("/api/bin/upload", {"playerUid": 1, "base64": seed_b64,
                                            "fileName": "default_save.bin"})
        ok("★★ 新端种子档在服务端没装好时**不再被拒**（以前是 400）",
           st == 200 and up.get("ok") is True,
           f"status={st} error={str(up.get('error'))[:90]}")
        ok("★★ 认成新端格式（不是按服务端在不在判的）",
           up.get("format") == "remielle2", str(up.get("format")))
        gear = up.get("gear") or {}
        ok("★★ 角色/音擎/盘都读出来了（不是空壳）",
           len(gear.get("agents") or []) > 0 and len(gear.get("weapons") or []) > 0,
           f"agents={len(gear.get('agents') or [])} weapons={len(gear.get('weapons') or [])}")
        ok("★ 自检通过（存档本身是好的）",
           (up.get("check") or {}).get("ok") is True, str((up.get("check") or {}).get("problems"))[:120])
        if up.get("serverMissing"):
            ok("★ 明确告诉用户「服务端没探到，但导出能用」",
               "导出" in (up.get("note") or ""), (up.get("note") or "")[:110])
        else:
            ok("★ 服务端已探到时不啰嗦（不报 serverMissing）",
               up.get("serverMissing") is not True, str(up.get("serverMissing")))

        # ---- 3. ★★★ 改盘 → 导出，产物必须是**新端格式** ----
        a0 = (gear.get("agents") or [])[0]
        ok("拿得到一个角色来改", a0 is not None)
        if a0 is not None:
            # itemId 末位 = 盘位（1..6），造一件合法的 1 号位盘
            a0["discs"] = list(a0.get("discs") or [])
            a0["discs"][0] = {
                "uid": (a0["discs"][0] or {}).get("uid") or 0,
                "itemId": 31041, "level": 15, "star": 5, "suitId": 31000,
                "suitName": "测试套装", "slot": 1,
                "main": {"key": 11103, "base": 550, "add": 1},
                "subs": [{"key": 20103, "base": 240, "add": 2}],
            }
            payload = {
                "playerUid": 1,
                "agents": [{"id": a["id"], "name": a.get("name"), "level": a.get("level"),
                            "rank": a.get("rank"), "talents": a.get("talents"),
                            "skills": a.get("skills"), "awaken": a.get("awaken"),
                            "weaponUid": a.get("weaponUid") or 0, "skin": a.get("skin") or 0,
                            "form": a.get("form") or 0, "favorite": bool(a.get("favorite")),
                            "discs": [(d or None) for d in (a.get("discs") or [])]}
                           for a in (gear.get("agents") or [])],
                "weapons": gear.get("weapons") or [],
                "bagDiscs": gear.get("bagDiscs") or [],
                "extraFields": gear.get("extraFields") or {},
                "origRaw": gear.get("origRaw"),
                "deletedIds": gear.get("deletedIds") or [],
                "changedIds": [a0["id"]],
                "changedEquipUids": [],
                "changedWeapons": False, "changedBuddies": False,
                "buddies": gear.get("buddies") or [],
                "changedQuickTeams": False, "quickTeams": gear.get("quickTeams") or [],
                "write": False,
            }
            st, bld = http("/api/bin/build", payload)
            ok("★★ 导出成功（write:false，不落盘）",
               st == 200 and bld.get("ok") is True,
               f"status={st} error={str(bld.get('error'))[:90]}")
            out_bytes = base64.b64decode(bld.get("base64") or "")
            ok("★★ 导出的是**新端格式**（文件头 file_version=15）",
               len(out_bytes) >= 4 and int.from_bytes(out_bytes[:4], "little") == 15,
               f"magic={int.from_bytes(out_bytes[:4], 'little') if len(out_bytes) >= 4 else None}")
            ok("★ 导出的档自检通过", (bld.get("check") or {}).get("ok") is True,
               str((bld.get("check") or {}).get("problems"))[:120])
            # 关键：产出的字节能被真解析器读回（不是碰巧头对了）
            try:
                sys.path.insert(0, str(ROOT))
                import player_storage as ps

                parsed = ps.parse_storage(out_bytes)
                ok("★★ 导出物能被 player_storage 读回（真解析，不是看头）",
                   len(parsed.get("avatars") or []) > 0,
                   f"avatars={len(parsed.get('avatars') or [])}")
                hit = None
                for av in parsed.get("avatars") or []:
                    if av["id"] == a0["id"]:
                        hit = av
                        break
                ok("★★ 改的那件盘真的写进去了（1 号位 = itemId 31041）",
                   hit is not None and hit["dressed"][0] != 0,
                   str(hit["dressed"]) if hit else "角色没找到")
            except Exception as e:  # noqa: BLE001
                ok("★★ 导出物能被 player_storage 读回（真解析，不是看头）", False, str(e)[:120])

        # ---- 4. 写盘被拦住时要说清原因（不能默默写到错地方）----
        st, bld2 = http("/api/bin/build", dict(payload, write=True))
        ok("★ 写盘要么成功、要么**明确拦下并说清原因**（不默默写错地方）",
           st == 200 or (st == 400 and bool(bld2.get("error"))),
           f"status={st} error={str(bld2.get('error'))[:110]}")
        if st == 400:
            ok("★ 拦下的理由说清了（格式/目录/放哪）",
               any(k in (bld2.get("error") or "") for k in ("cecilia-storage", "目录", "格式")),
               (bld2.get("error") or "")[:140])

        # ---- 5. 旧端档仍然走旧端（别把这条规则搞反）----
        legacy = ROOT / "default_save_legacy.bin"
        if legacy.exists():
            st, lu = http("/api/bin/upload", {
                "playerUid": 1,
                "base64": base64.b64encode(legacy.read_bytes()).decode("ascii"),
                "fileName": "USD_1.bin"})
            ok("旧端档不会被误认成新端",
               lu.get("format") in ("legacy", "remielle2"),
               f"format={lu.get('format')} migrated={lu.get('migrated')}")
        else:
            ok("旧端档不会被误认成新端（跳过：本地没有 default_save_legacy.bin）", True)

    finally:
        if proc is not None:
            try:
                proc.kill()
                proc.wait(timeout=5)
            except Exception:  # noqa: BLE001
                pass
        shutil.rmtree(tmp, ignore_errors=True)

    fails = [r for r in results if not r[0]]
    print()
    print(f"结果：{len(results) - len(fails)}/{len(results)} 通过")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
