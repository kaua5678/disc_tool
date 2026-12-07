# -*- coding: utf-8 -*-
"""新端（cecilia）全链路回归：真 HTTP → 服务器 → 写盘 → 读回。

为什么要有它：`player_storage_test.py` 只测二进制读写；这一层测的是
「server.py 真的能按新端格式读写」——包括路径注入（`SAVE_FORMAT`）、
端版本识别、`/api/gear`、`/api/bin/build`、`/api/save/meta`、`/api/health`。

跑法：python server_new_test.py
（会在 %TEMP% 造一个假的新端目录 + 沙箱存档，不碰真实存档）
"""
from __future__ import annotations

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
    """挑一个**空闲**端口。

    ★ 以前这里写死 8815（= config.json 的默认端口），于是用户自己开着配盘工具时，
      本测试起的 server 绑不上端口 → 测试连到的是**用户那个实例**（legacy 路径），
      整片 FAIL 且看起来像"新端支持坏了"（2026-11-29 真踩到）。
      现在绑 0 让系统分配，绝不和真实例撞。
    """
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


def make_new_install(tmp: Path) -> Path:
    """假的新端目录：assets/TemplateTb + defaults/cecilia.zon + cecilia-storage/players/<uid>.bin"""
    import player_storage as ps

    rem = tmp / "remielle"
    (rem / "assets" / "TemplateTb").mkdir(parents=True)
    (rem / "assets" / "TemplateTb" / "AvatarBaseTemplateTb.bin").write_bytes(b"\x00" * 16)
    (rem / "defaults").mkdir(parents=True)
    (rem / "defaults" / "cecilia.zon").write_text(".{}", encoding="utf-8")
    (rem / "src" / "Player").mkdir(parents=True)
    (rem / "src" / "Player" / "Storage.zig").write_text("// stub", encoding="utf-8")

    players = tmp / "cecilia-storage" / "players"
    players.mkdir(parents=True)
    # 造一份真实结构的新端存档：2 角色 / 2 音擎 / 3 盘
    data = {
        "avatars": [
            {"id": 1011, "bits": ps.pack_bits(rank=6, level=60, mindscape=6),
             "weaponUid": 1, "dressed": [1, 2, 0, 0, 0, 0]},
            {"id": 1651, "bits": ps.pack_bits(rank=1, level=1),
             "weaponUid": 0, "dressed": [0, 0, 0, 0, 0, 0]},
        ],
        "weapons": [
            {"uid": 1, "id": 14165, "refine": 5},
            {"uid": 2, "id": 12001, "refine": 1},
        ],
        "equipment": [
            {"uid": 1, "itemId": 31041, "main": {"key": 11103, "base": 550, "add": 1},
             "subs": [{"key": 20103, "base": 240, "add": 2}]},
            {"uid": 2, "itemId": 31442, "main": {"key": 12103, "base": 79, "add": 1}, "subs": []},
            {"uid": 3, "itemId": 34306, "main": {"key": 13102, "base": 1200, "add": 1}, "subs": []},
        ],
        "counters": {"weapon": 2, "equipment": 3},
        "mainCity": 2,
        "role": {"avatar": 2011, "control": 2011, "guise": 1581},
        "time": {"day": 5, "period": 0},
    }
    (players / "1.bin").write_bytes(ps.build_storage(data))
    return tmp


def main() -> int:  # noqa: C901
    tmp = Path(tempfile.mkdtemp(prefix="server_new_test_"))
    proc = None
    try:
        make_new_install(tmp)
        players = tmp / "cecilia-storage" / "players"
        orig = (players / "1.bin").read_bytes()

        env = dict(os.environ)
        env["SAVE_DIR"] = str(players)
        env["REMEILLE"] = str(tmp / "remielle")
        env["DISC_TOOL_PORT"] = str(PORT)
        env["DISC_TOOL_NO_BROWSER"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"

        proc = subprocess.Popen([sys.executable, str(ROOT / "server.py")],
                                cwd=str(ROOT), env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace",
                                # ★ 2026-12-06：测试不许弹控制台窗口
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        # 等端口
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

        # ---- 1. health：认出新端 ----
        st, h = http("/api/health")
        ok("GET /api/health 200", st == 200)
        ok("health 报 edition=cecilia", (h.get("edition") or h.get("saveFormat")) in ("cecilia",),
           str({k: h.get(k) for k in ("edition", "saveFormat", "saveDir")}))
        ok("health 的 saveDir 指向 players",
           Path(h.get("saveDir") or "").name.lower() == "players", h.get("saveDir"))

        # ---- 1b. ★★★ /api/saves：前端启动要靠它知道「真实 uid 是几」 ----
        #   2026-12-07 用户报「我已经转化过了，为什么不直接加载默认新端」：
        #   前端启动时写死按 666 去读，而新端存档叫 1.bin → 404 → 一路回退到旧端种子档。
        st, sv = http("/api/saves")
        ok("GET /api/saves 200", st == 200, str(st))
        ok("★ /api/saves 列出真实存档（1.bin，uid=1）",
           [x.get("uid") for x in (sv.get("saves") or [])] == [1],
           str(sv.get("saves"))[:160])
        ok("★ /api/saves 报出文件名模式和格式（新端 <uid>.bin）",
           sv.get("fileNamePattern") == "<uid>.bin" and sv.get("format") == "cecilia",
           f"{sv.get('fileNamePattern')} / {sv.get('format')}")
        ok("★ 存档列表里没有 666（前端必须按这个列表挑 uid，不能猜）",
           all(x.get("uid") != 666 for x in (sv.get("saves") or [])),
           str([x.get("name") for x in (sv.get("saves") or [])]))

        # ---- 2. 读档 ----
        st, g = http("/api/gear?uid=1")
        ok("GET /api/gear 200", st == 200, str(g.get("error"))[:100] if isinstance(g, dict) else "")
        ok("读档 format=cecilia", g.get("format") == "cecilia", str(g.get("format")))
        ok("读档 2 角色 / 2 音擎", (len(g.get("agents") or []), len(g.get("weapons") or [])) == (2, 2),
           f"{len(g.get('agents') or [])}/{len(g.get('weapons') or [])}")
        ok("读档背包 1 件", g.get("bagCount") == 1, str(g.get("bagCount")))
        a1011 = next((x for x in (g.get("agents") or []) if x["id"] == 1011), None)
        ok("角色 1011 60 级 / 命座 6", a1011 and a1011["level"] == 60 and a1011["talents"] == 6)
        ok("角色 1011 的 1 号位有盘", bool(a1011 and a1011["discs"][0]))
        ok("新端 buddies 是空数组（不假装有）", g.get("buddies") == [], str(g.get("buddies")))

        # ---- 3. 原样导出 → 字节级一致（不丢字段）----
        payload = {
            "playerUid": 1,
            "agents": g["agents"],
            "weapons": g["weapons"],
            "bagDiscs": g["bagDiscs"],
            "origRaw": g["origRaw"],
        }
        st, r = http("/api/bin/build", {**payload, "write": False})
        ok("POST /api/bin/build 200", st == 200, str(r.get("error"))[:100])
        ok("build 自检通过", (r.get("check") or {}).get("ok") is True, str(r.get("check"))[:150])
        import base64
        built = base64.b64decode(r.get("base64") or "")
        ok("原样导出与磁盘字节级一致", built == orig, f"{len(built)} vs {len(orig)}")

        # ---- 4. 改一个主词条 → 只有那一处变 ----
        g2 = json.loads(json.dumps(g))
        a2 = next(x for x in g2["agents"] if x["id"] == 1011)
        a2["discs"][0]["main"]["base"] = 777
        st, r2 = http("/api/bin/build", {**payload, "agents": g2["agents"], "write": True})
        ok("改主词条后写盘成功", r2.get("written") is True, str(r2)[:150])
        import player_storage as ps
        stp = ps.parse_storage((players / "1.bin").read_bytes())
        ok("写盘后主词条 base=777",
           next(e for e in stp["equipment"] if e["uid"] == 1)["main"]["base"] == 777)
        ok("写盘后其他盘零漂移（uid=3 仍是 1200）",
           next(e for e in stp["equipment"] if e["uid"] == 3)["main"]["base"] == 1200)
        ok("写盘后角色数不变（没丢 1651）",
           {a["id"] for a in stp["avatars"]} == {1011, 1651})
        ok("写盘留了 .bak2 备份", (players / "1.bin.bak2").is_file())

        # ---- 5. save/meta ----
        st, m = http("/api/save/meta?uid=1")
        ok("GET /api/save/meta 指向 <uid>.bin", st == 200 and m.get("exists") is True
           and Path(m.get("path") or "").name == "1.bin", str(m.get("path")))

        # ---- 6. 盘位错放必须被拒 ----
        g3 = json.loads(json.dumps(g))
        a3 = next(x for x in g3["agents"] if x["id"] == 1651)
        a3["discs"][1] = {"itemId": 31041, "uid": 99, "main": {"key": 11103, "base": 550, "add": 1},
                          "subs": [], "suitId": 31000, "slot": 1}
        st, r3 = http("/api/bin/build", {**payload, "agents": g3["agents"], "write": True})
        ok("1 号盘塞 2 号位 → 400/500 且不写盘",
           (not r3.get("ok")) or r3.get("written") is False, str(r3.get("error"))[:120])

        # ---- 7. 邦布接口：明说新端不支持 ----
        st, b = http("/api/buddy/info?uid=1")
        ok("GET /api/buddy/info 标 unsupported=True", b.get("unsupported") is True, str(b)[:120])
        ok("并且带 reason（不是静默空）", bool(b.get("reason")))

        # ---- 8. 上传：认格式 ----
        # 造一份**真的旧端 protobuf 档**（3 角色 / 2 音擎 / 6 盘），给第 9 节的转换用
        import gen_usd as _gu
        _ab = b""
        # 盘 uid _j 的 itemId 末位 = (_j % 5) + 2 → 它只能穿在 (_j%5)+2 号位。
        #   所以按「号位 → 该号位的盘 uid」建表，别按顺序塞。
        _by_slot = {}
        for _j in range(12):
            _by_slot.setdefault((_j % 5) + 2, []).append(_j)
        for _i, _aid in enumerate((1061, 1171, 1371)):
            _eq = [0] * 6
            for _slot in (2, 3, 4, 5, 6):
                _pool = _by_slot.get(_slot) or []
                if _pool:
                    _eq[_slot - 1] = _gu.EQUIP_UID_BASE + _pool[0]
            _ab += _gu.f_msg(1, _gu.encode_avatar_item(
                avatar_id=_aid, level=60, rank=6, talents=3 + _i,
                skill_levels=[12, 12, 12, 12, 12, 7, 12],
                weapon_uid=_gu.WEAPON_UID_BASE + (_i if _i < 2 else 0),
                equipment_uids=_eq,
                skin_id=0, form_id=0, favorite=False))
        _wb = b""
        for _i in range(8):
            _wb += _gu.f_msg(1, _gu.encode_weapon_item(_i, 13101 + _i, 60, 5, 1))
        _eb = b""
        # ★ itemId 末位 = 盘位（2..6），造数据时按位置取，别随手 31341+i（会盘位不符）
        for _j in range(12):
            _slot = (_j % 5) + 2          # 2..6
            _eb += _gu.f_msg(1, _gu.encode_equip_item(
                _j, 31340 + _slot, 15, 5, [(11103, 550, 1), (20103, 600, 2)]))
        _legacy = _gu.f_msg(2, _ab) + _gu.f_msg(3, _wb) + _gu.f_msg(4, _eb)
        legacy_b64 = base64.b64encode(_legacy).decode()

        st, u = http("/api/bin/upload", {"playerUid": 1, "base64": g["origRaw"],
                                         "fileName": "1.bin"})
        ok("上传新端存档 → 认得 format=cecilia", u.get("format") == "cecilia", str(u)[:150])

        # ---- 9. 旧端存档喂给新端模式 → **自动转换**（2026-12-06 用户改口径）----
        #   用户原话：「你把旧格式改成新格式啊。转不了的就丢了，难道新端玩不了装备命座武器自定义吗」。
        #   以前这里断言「必须拒绝」，那是把「有些字段新端没有」说成了「整份档转不了」。
        #   现在：能搬的（装备/命座/音擎/装扮/收藏）真的搬，搬不了的（技能/邦布/盘星级）如实报。
        #   ★ 用一个**真的旧端档**（不是随手编的字节），否则区分不出「转换成功」和「碰巧解析不炸」。
        st, u2 = http("/api/bin/upload", {"playerUid": 1, "base64": legacy_b64,
                                          "fileName": "USD_1.bin"})
        ok("旧端 protobuf 喂新端模式 → 自动转换成功（不再拒绝）",
           u2.get("ok") is True and u2.get("migrated") is True, str(u2)[:160])
        ok("转换后格式标成 cecilia", u2.get("format") == "cecilia", str(u2.get("format")))
        _rep = u2.get("report") or {}
        ok("转换报告里有角色/音擎/盘数量",
           _rep.get("avatars", 0) > 0 and _rep.get("weapons", 0) > 0,
           str({k: _rep.get(k) for k in ("avatars", "weapons", "equipment")}))
        ok("★ 丢掉的字段被如实说出来（技能/邦布/盘星级）",
           (u2.get("note") or "").find("技能") >= 0, (u2.get("note") or "")[:80])

        # ---- 10. 清空/导出 JSON ----
        st, ex = http("/api/bin/export-json?uid=1")
        ok("导出 JSON 带 saveFormat=cecilia", ex.get("saveFormat") == "cecilia", str(ex)[:100])

        # ---- 8b. 新端 kick：必须 200 + noCtl（不能 500，前端才好提示）----
        #   ★ 2026-12-06 用户报「[02:21:01] 部署已中止：无法确认服务端会话状态（HTTP 500）难用」
        #     根因：新端没有 ctl，旧代码把「踢不了」当成失败回了 500。
        st, kk = http("/api/remielle/kick", {"uid": 1})
        ok("新端 kick 返回 200（不是 500）", st == 200, f"{st}")
        ok("新端 kick 带 noCtl=True（前端据此弹「先退角色」）",
           kk.get("noCtl") is True, str(kk)[:120])
        ok("新端 kick 的 detail 说清「没有 ctl / 先退角色」",
           "ctl" in str(kk.get("detail") or ""), str(kk.get("detail"))[:90])
        # ---- 9b. 备份目录只读（独立实例，SAVE_DIR 指到 _pre_351_legacy_*）----
        #   ★ 2026-12-06：旧端备份是唯一的回滚点，写坏了就没了。哪怕 force 也不放行。
        bkdir = tmp / "_pre_351_legacy_20261206" / "Persistent" / "LocalStorage"
        bkdir.mkdir(parents=True)
        (bkdir / "USD_1.bin").write_bytes(orig)
        bkproc = None
        try:
            env_b = dict(env)
            env_b["SAVE_DIR"] = str(bkdir)
            env_b["DISC_TOOL_PORT"] = str(PORT + 1)
            bkproc = subprocess.Popen([sys.executable, str(ROOT / "server.py")],
                                      cwd=str(ROOT), env=env_b,
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                      text=True, encoding="utf-8", errors="replace",
                                      # ★ 2026-12-06：测试不许弹控制台窗口（用户报「每次测试弹几个窗口抢焦点」）
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            up_b = False
            for _ in range(80):
                try:
                    with urllib.request.urlopen(
                            f"http://127.0.0.1:{PORT + 1}/api/health", timeout=3) as rr:
                        if json.loads(rr.read().decode()).get("ok"):
                            up_b = True
                            break
                except Exception:  # noqa: BLE001
                    time.sleep(0.3)
            ok("备份目录实例能起来（只读查看旧档用）", up_b)
            if up_b:
                req_b = urllib.request.Request(
                    f"http://127.0.0.1:{PORT + 1}/api/bin/build",
                    data=json.dumps({"write": True, "force": True,
                                     "playerUid": 1, "agents": [],
                                     "weapons": [], "bagDiscs": []}).encode(),
                    headers={"Content-Type": "application/json"}, method="POST")
                try:
                    with urllib.request.urlopen(req_b, timeout=30) as rr:
                        st_b = rr.status
                        body_b = json.loads(rr.read().decode())
                except urllib.error.HTTPError as e:
                    st_b = e.code
                    body_b = json.loads(e.read().decode())
                ok("★ 备份目录写盘被拒（400），force 也不放行",
                   st_b == 400 and body_b.get("written") is False, f"{st_b} / {body_b}"[:120])
                ok("拒绝理由说清了「备份」和该指到哪",
                   "备份" in str(body_b.get("error") or "")
                   and "cecilia-storage" in str(body_b.get("error") or ""),
                   str(body_b.get("error"))[:110])
                ok("备份文件一个字节都没变", (bkdir / "USD_1.bin").read_bytes() == orig)
        finally:
            if bkproc is not None:
                try:
                    bkproc.terminate()
                    bkproc.wait(timeout=10)
                except Exception:  # noqa: BLE001
                    try:
                        bkproc.kill()
                    except Exception:  # noqa: BLE001
                        pass

    finally:
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=10)
            except Exception:  # noqa: BLE001
                try:
                    proc.kill()
                except Exception:  # noqa: BLE001
                    pass
        # 恢复 config.json 的 port（server 启动会写回实际端口）
        shutil.rmtree(tmp, ignore_errors=True)

    fails = [x for x in results if not x[0]]
    print()
    print(f"{len(results) - len(fails)}/{len(results)} 通过")
    if fails:
        for _, n, e in fails:
            print("  FAIL:", n, e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
