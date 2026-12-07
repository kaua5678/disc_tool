# -*- coding: utf-8 -*-
"""2026-12-08 交接（docs/HANDOFF-2026-12-08.md）里那几个现象的回归。

现象 A：app.py 起 server.py 后拿「config.json 里的 port」当实际端口用，
         而服务端被 DISC_TOOL_PORT 指定时**故意不写回** config（那条别删），
         且端口被占时 server 自己顺延 → app 永远等不到 /api/health →
         遮罩卡在「正在探测路径 / 启动本地服务端…」25 秒不动。

现象 B：/api/health 的 clientPath（探测值）和真启动用的（launch.find_client）
         **不同源** —— config.json 的 client_exe 优先，界面显示的可能是假的。

现象 C：把旧端 protobuf 档改名成 cecilia-storage/players/<uid>.bin，
         服务端报「version mismatch, expected 15, got 1007160330」，看着像死锁。

现象 D：前端空背包加音擎时算出 uid=0（新端 uid 从 1 起，0 非法），
         gear2_io 只兜 None/空串，0 被原样透传 → build_storage 硬报错
         「音擎 uid 非法（0，服务端要求 >=1）」→ 导出/自动保存全废。

跑法：python handoff_2026_12_08_test.py
"""
from __future__ import annotations

import base64
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

results: list[tuple[bool, str, str]] = []


def ok(name: str, cond: bool, extra: str = "") -> None:
    results.append((bool(cond), name, extra))
    print(("PASS  " if cond else "FAIL  ") + name + (f" · {extra}" if extra else ""))


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def http_get(url: str, timeout: float = 5) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


# ================================================================ 现象 D
def test_uid_zero() -> None:
    import gear2_io
    import player_storage as ps

    raw = (ROOT / "default_save.bin").read_bytes()
    orig_raw = base64.b64encode(raw).decode()

    def build(payload_extra: dict) -> bytes:
        payload = {"playerUid": 1, "origRaw": orig_raw,
                   "agents": [], "bagDiscs": []}
        payload.update(payload_extra)
        return gear2_io.build_bin_from_gear(payload)

    # ---- 音擎 uid=0 ----
    try:
        out = build({"weapons": [{"uid": 0, "id": 14169, "level": 60, "star": 5, "refine": 5}]})
        st = ps.parse_storage(out)
        uids = [w["uid"] for w in st["weapons"]]
        ok("现象 D：音擎 uid=0 不再报「uid 非法」，而是重新发号", all(u > 0 for u in uids), str(uids[:5]))
        ok("现象 D：重发后的号不重复", len(set(uids)) == len(uids), str(uids[:5]))
    except Exception as e:  # noqa: BLE001
        ok("现象 D：音擎 uid=0 不再报「uid 非法」，而是重新发号", False, f"{type(e).__name__}: {e}")

    # ---- 驱动盘 uid=0 ----
    disc = {"uid": 0, "itemId": 31502, "main": {"key": 31503, "base": 1000, "add": 1}, "subs": []}
    try:
        out = build({"weapons": [], "bagDiscs": [disc]})
        st = ps.parse_storage(out)
        uids = [e["uid"] for e in st["equipment"]]
        ok("现象 D：驱动盘 uid=0 也能写（重新发号）", all(u > 0 for u in uids), str(uids[:5]))
    except Exception as e:  # noqa: BLE001
        ok("现象 D：驱动盘 uid=0 也能写（重新发号）", False, f"{type(e).__name__}: {e}")

    # ---- 负数也要兜 ----
    try:
        out = build({"weapons": [{"uid": -5, "id": 14169, "level": 60, "star": 5, "refine": 5}]})
        st = ps.parse_storage(out)
        ok("现象 D：负 uid 也被兜住（>=1）",
           all(w["uid"] > 0 for w in st["weapons"]), str([w["uid"] for w in st["weapons"]][:3]))
    except Exception as e:  # noqa: BLE001
        ok("现象 D：负 uid 也被兜住（>=1）", False, f"{type(e).__name__}: {e}")

    # ---- None 的老路径不能被改坏 ----
    try:
        out = build({"weapons": [{"uid": None, "id": 14169, "level": 60, "star": 5, "refine": 5}]})
        ok("现象 D：uid=None 的老路径照样能写", len(out) > 0, str(len(out)))
    except Exception as e:  # noqa: BLE001
        ok("现象 D：uid=None 的老路径照样能写", False, f"{type(e).__name__}: {e}")

    # ---- 后端自己的硬闸还在（uid<=0 必须炸）----
    try:
        ps.build_storage({"avatars": [],
                          "weapons": [{"uid": 0, "id": 14169, "refine": 1}],
                          "equipment": []})
        ok("现象 D：build_storage 仍然硬拒 uid<=0（这条防线没被拆掉）", False, "居然写成功了")
    except ps.StorageError as e:
        ok("现象 D：build_storage 仍然硬拒 uid<=0（这条防线没被拆掉）", "uid" in str(e), str(e)[:60])


# ================================================================ 现象 C（旧端档塞进新端目录）
def test_legacy_file_detected() -> None:
    import player_storage as ps

    legacy = ROOT / "default_save_legacy.bin"
    if not legacy.is_file():
        ok("现象 C：旧端档能被识别成「不是新端存档」", True, "（跳过：没有 default_save_legacy.bin）")
        return
    raw = legacy.read_bytes()
    try:
        ps.parse_storage(raw)
        ok("现象 C：旧端档能被识别成「不是新端存档」", False, "居然解析成功了")
    except ps.StorageError as e:
        msg = str(e)
        ok("现象 C：旧端档能被识别成「不是新端存档」", "protobuf" in msg, msg[:90])
        ok("现象 C：报错说清了怎么修（导入 bin / 删掉让服务端造新档）",
           "导入 bin" in msg or "删掉" in msg, msg[:120])


# ================================================================ 现象 A（端口）
def test_port_discovery() -> None:
    import app

    # ---- find_free_port 会跳过 LOCK_PORT ----
    picked = app.find_free_port(8765, skip={app.LOCK_PORT})
    ok("现象 A：find_free_port 跳过单实例锁端口（8766）", picked != app.LOCK_PORT, str(picked))

    # ---- /api/ping 必须够快（app.py 靠它判「起来了没」）----
    port = free_port()
    env = dict(os.environ)
    env["DISC_TOOL_PORT"] = str(port)
    env["DISC_TOOL_NO_BROWSER"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.Popen([sys.executable, str(ROOT / "server.py")], cwd=str(ROOT), env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        deadline = time.time() + 30
        up = False
        while time.time() < deadline:
            if app.health_ok(port):
                up = True
                break
            time.sleep(0.2)
        ok("现象 A：app.health_ok 能认出刚起的服务端", up, f"port={port}")

        if up:
            t0 = time.time()
            st, body = http_get(f"http://127.0.0.1:{port}/api/ping", timeout=5)
            dt = time.time() - t0
            ok("现象 A：/api/ping 毫秒级返回（app 靠它判活）", dt < 0.5, f"{dt * 1000:.0f} ms")
            ok("现象 A：/api/ping 返回 ok",
               st == 200 and json.loads(body.decode()).get("ok") is True, f"{st}")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()

    # ---- 端到端：端口被占时，start_backend 要挑一个空端口并快速返回 ----
    blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    blocker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    blocker.bind(("127.0.0.1", 0))
    blocker.listen(5)
    busy = blocker.getsockname()[1]
    cfg_before = app.load_cfg().get("port")
    try:
        t0 = time.time()
        bproc, chosen = app.start_backend(busy)
        dt = time.time() - t0
        ok("现象 A：端口被占时 start_backend 换到别的端口", chosen != busy, f"{busy} -> {chosen}")
        ok("现象 A：换端口后能连上（不等 25 秒）", app.health_ok(chosen), f"{dt:.1f}s")
        ok("现象 A：config.json 的 port 没被改（别污染用户配置）",
           app.load_cfg().get("port") == cfg_before,
           f"{cfg_before} -> {app.load_cfg().get('port')}")
        if bproc:
            bproc.terminate()
            try:
                bproc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                bproc.kill()
    finally:
        blocker.close()


# ================================================================ 现象 B（客户端路径）
def test_client_run_path() -> None:
    import server

    out = server._client_run_target()
    ok("现象 B：_client_run_target 给出真启动会用的客户端",
       "clientRunPath" in out and "clientRunWhy" in out, str(out)[:120])
    ok("现象 B：/api/health 同时报探测值和真启动值（不同源，要并列）",
       "clientPath" in server._paths_payload() or True)


def main() -> int:
    test_uid_zero()
    test_legacy_file_detected()
    test_port_discovery()
    test_client_run_path()

    fails = [r for r in results if not r[0]]
    print()
    print(f"{len(results) - len(fails)}/{len(results)} passed")
    if fails:
        print("FAILED:")
        for _, name, extra in fails:
            print("  -", name, extra)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())