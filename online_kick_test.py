# -*- coding: utf-8 -*-
"""online_kick_test.py —— 「部署前先踢掉在线会话」这条链（2026-12-01）。

## 守的是什么

用户报「**每次开局前点部署都无效，必须进去再退再部署再进去**」。

真因（源码 + 日志双向确认）：
  gamesv 在**登录**时先把同 uid 的旧会话 kick 掉（`apps.zig:225-226`），
  而 `Server.kick()` 第一件事就是 `savePlayer()`（`Server.zig:415`）——
  把**内存里的旧档**写回磁盘。于是「角色还挂着会话时部署」= 白改：
      部署（写新档）→ 登录 → 踢旧会话 → 内存旧档覆盖回去 → 进游戏还是老的
  实证：`server_20261130_161342.err` 里有 7 次「没有 disconnect 的连续 login」。

现在的规矩（用户拍板）：
  「A 但是说明一下要踢人。你修改本来就得退出才能加载，踢人也是省时间了。」
  「不是说正在打，而是你在线要踢人就提醒一下弹窗就行了，检查在不在打成本高了。」
  → 部署前查在线；在线就**弹窗明说要踢**→ 踢 → 复核 → 再写盘。
  → **不做「是不是在战斗中」的检测**（用户明确说成本高、不需要）。

测什么：
  1. online_uids / online_state 能把日志里的登录 / 断开序列读对
  2. 读不到日志时 known=False（**不能**断言「没人在线」）
  3. kick_player 对 no_entry 要当成「本来就不在线」，不算失败
  4. /api/health 必须带 serverRunning（曾经漏了 → 前端那个确认框从来没弹过）
  5. 两个接口的 HTTP 行为（真起一个 server，SAVE_DIR 指沙箱）

用法：python online_kick_test.py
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


LOG_LOGIN = "debug(remielle-gamesv): player from 127.0.0.1:11111 has logged in into account with uid 666"
LOG_DISC = "debug(remielle-gamesv): player from 127.0.0.1:11111 disconnected"
LOG_OTHER_LOGIN = "debug(remielle-gamesv): player from 127.0.0.1:22222 has logged in into account with uid 777"


def use_log(server, path: Path) -> None:
    """把 server 的日志来源指到临时文件（不碰真实日志目录）。"""
    server.SERVER_ERR_RAW = str(path)
    server.SERVER_ERR = path
    server.LOG_DIRS = []


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="online_kick_test_"))
    os.environ["SAVE_DIR"] = str(tmp / "saves")
    (tmp / "saves").mkdir()
    os.environ["RMCTL"] = str(tmp / "no_rmctl_here.bat")
    # 固定走旧端 rmctl 分流：否则本机当前是 cecilia 时会提前返回 noCtl，
    # 下面的 no_entry / rc=0 断言根本碰不到假 rmctl；HTTP 子进程也继承这个夹具。
    legacy_root = tmp / "legacy_root"
    (legacy_root / "gamesv").mkdir(parents=True)
    (legacy_root / "gamesv" / "config.zon").write_text("", encoding="ascii")
    os.environ["REMEILLE"] = str(legacy_root)

    import server

    log = tmp / "fake.err"

    # --- 1) 登录 / 断开解析 ---
    log.write_text(LOG_LOGIN + "\n", encoding="utf-8")
    use_log(server, log)
    ok("登录后 online_uids 包含该 uid", server.online_uids() == {666}, str(server.online_uids()))

    log.write_text(LOG_LOGIN + "\n" + LOG_OTHER_LOGIN + "\n", encoding="utf-8")
    ok("两个 uid 同时在线都读得到", server.online_uids() == {666, 777}, str(server.online_uids()))

    log.write_text(LOG_LOGIN + "\n" + LOG_OTHER_LOGIN + "\n" + LOG_DISC + "\n", encoding="utf-8")
    ok("断开只清掉对应地址那个 uid（777 还在）",
       server.online_uids() == {777}, str(server.online_uids()))

    log.write_text(LOG_LOGIN + "\n" + LOG_DISC + "\n" + LOG_LOGIN + "\n", encoding="utf-8")
    ok("断开后又登录 → 又算在线", server.online_uids() == {666}, str(server.online_uids()))

    # --- 1b) ★★ "假在线"（2026-12-01 用户报「我说你这个不让改啊」）---
    # 日志里出现过：error(...::control): kick-player: player uid 666 is not online
    # 服务端明确说这人不在线，旧逻辑照样判在线 → 每次部署白弹踢人确认，
    # 踢完复核又判定还在线 → 永远改不了。现在把这条 error 当成"服务端亲口说没有会话"。
    K = "error(remielle-gamesv::control): kick-player: player uid 666 is not online"
    L2 = "debug(remielle-gamesv): player from 127.0.0.1:22222 has logged in into account with uid 666"

    log.write_text(LOG_LOGIN + "\n" + K + "\n", encoding="utf-8")
    ok("★★ 服务端说「kick-player ... is not online」→ 必须判离线（别假在线）",
       server.online_uids() == set(), str(server.online_uids()))

    log.write_text(LOG_LOGIN + "\n" + K + "\n" + L2 + "\n", encoding="utf-8")
    ok("★★ 踢失败之后又登录 → 必须重新判在线（不能把后面的登录一起抹掉）",
       server.online_uids() == {666}, str(server.online_uids()))

    log.write_text(LOG_LOGIN + "\n" + LOG_DISC + "\n" + K + "\n" + L2 + "\n", encoding="utf-8")
    ok("断开→kick失败→重连 的序列仍然判在线", server.online_uids() == {666},
       str(server.online_uids()))

    log.write_text(LOG_LOGIN + "\n" + LOG_OTHER_LOGIN + "\n" + K + "\n", encoding="utf-8")
    ok("kick 只影响它点名的 uid（777 不受牵连）",
       server.online_uids() == {777}, str(server.online_uids()))

    # --- 1c) ★★ 2026-12-04：日志不新鲜 = 那些 login 是残留，不能判在线 ---
    # 用户报「我都没在线你也要花那么多时间」：日志停在 09:16，18:47 仍判 uid 666 在线
    # → 每次部署白弹踢人确认 + 等落定。客户端在线时会持续打 KeepAliveNotify，
    #   所以「日志很久没动」本身就是「没人连着」的证据。
    import os as _os
    import time as _time
    log.write_text(LOG_LOGIN + "\n", encoding="utf-8")
    old = _time.time() - (server.LOG_FRESH_WINDOW + 60)
    _os.utime(log, (old, old))
    ok("★★ 日志超过新鲜窗口没动 → 判离线（残留 login 不算在线）",
       server.online_uids() == set(), str(server.online_uids()))
    st_stale = server.online_state(666)
    ok("★★ 陈旧日志时 online=False 且 reason 说明是残留",
       st_stale["online"] is False and "残留" in st_stale["reason"], st_stale["reason"])
    ok("陈旧日志时 logFresh=False（排障能看出来判据）", st_stale["logFresh"] is False)

    _os.utime(log, None)          # 恢复成「刚写过」
    ok("日志重新变新鲜 → 又按 login 判在线", server.online_uids() == {666},
       str(server.online_uids()))

    # --- 1d) 2026-12-04：fast 路径（部署前用）必须快，且结论不乱 ---
    import os as _os2
    import time as _t2
    log.write_text(LOG_LOGIN + "\n", encoding="utf-8")
    _os2.utime(log, None)
    st_full = server.online_state(666, fast=False)
    st_fast = server.online_state(666, fast=True)
    ok("★ fast 与 full 对「有没有人在线」结论一致",
       st_fast["online"] == st_full["online"], f"fast={st_fast['online']} full={st_full['online']}")
    ok("★ fast 模式下 serverRunning 用日志新鲜度近似（日志新鲜 → True）",
       st_fast["serverRunning"] is True, str(st_fast["serverRunning"]))

    old = _t2.time() - (server.LOG_FRESH_WINDOW + 60)
    _os2.utime(log, (old, old))
    _t3 = _t2.time()
    st_fast_stale = server.online_state(666, fast=True)
    dt = _t2.time() - _t3
    ok("★★ 日志陈旧时 fast 立即判离线（不花时间查端口）",
       st_fast_stale["online"] is False, st_fast_stale["reason"])
    ok("★★ fast 陈旧路径耗时 < 0.5 s（不跑 PowerShell）", dt < 0.5, "%.3f s" % dt)
    _os2.utime(log, None)

    # --- 2) online_state 的三态 ---
    log.write_text(LOG_LOGIN + "\n", encoding="utf-8")
    st = server.online_state(666)
    ok("在线时 online=True", st["online"] is True, str(st))
    ok("在线时 reason 说明「有在线会话」", "在线会话" in st["reason"], st["reason"])
    ok("★ online_state 不再返回 inBattle（用户说那项成本高、不要）",
       "inBattle" not in st, str(list(st)))
    st2 = server.online_state(777)
    ok("别的 uid 不算在线", st2["online"] is False, str(st2))

    # --- 3) 读不到日志 → known=False，不能假装安全 ---
    log.unlink()
    server._remielle_server_running = lambda: True   # 假装服务端在跑
    st3 = server.online_state(666)
    ok("★ 读不到日志时 known=False（不断言「没人在线」）", st3["known"] is False, str(st3))
    ok("★ 读不到日志时给出人话原因", "读不到它的日志" in st3["reason"], st3["reason"])
    server._remielle_server_running = lambda: False
    st4 = server.online_state(666)
    ok("服务端没跑时 known=True 且不在线（没人会覆盖）",
       st4["known"] is True and st4["online"] is False, str(st4))

    # --- 4) kick_player：no_entry 当成「本来就不在线」---
    import server as srv2
    fake = tmp / "rmctl_noentry.bat"
    # ★ 必须 .bat：Windows 上 subprocess 认不出无扩展名/ .py 脚本（会 WinError 193）
    fake.write_text("@echo off\r\necho error: no_entry (0) 1>&2\r\nexit /b 1\r\n", encoding="ascii")
    srv2.RMCTL_RAW = str(fake)
    srv2.RMCTL = fake
    r = srv2.kick_player(666)
    ok("★ no_entry 当成「本来就不在线」，不算失败", r["ok"] is True and r["kicked"] is False, str(r))

    good = tmp / "rmctl_ok.bat"
    good.write_text("@echo off\r\nexit /b 0\r\n", encoding="ascii")
    srv2.RMCTL_RAW = str(good)
    srv2.RMCTL = good
    r2 = srv2.kick_player(666)
    ok("kick 成功（rc=0 静默）判成功", r2["ok"] is True and r2["kicked"] is True, str(r2))
    ok("kick 成功的提示里明说「客户端会掉线」", "掉线" in r2["detail"], r2["detail"])

    # --- 5) 真 HTTP：health 必须带 serverRunning + 两个接口 ---
    port = _free_port()
    env = dict(os.environ, SAVE_DIR=str(tmp / "saves"), DISC_TOOL_PORT=str(port),
               PYTHONIOENCODING="utf-8", RMCTL=str(good),
               # ★ 测试起 server.py 必须关掉自动开浏览器 + 不开控制台窗口
               #   （2026-12-06 用户报「每次测试都弹 4 个窗口还抢焦点」）
               DISC_TOOL_NO_BROWSER="1")
    proc = subprocess.Popen([sys.executable, str(ROOT / "server.py")], cwd=str(ROOT), env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        base = f"http://127.0.0.1:{port}"

        def http(path, body=None):
            data = json.dumps(body).encode() if body is not None else None
            req = urllib.request.Request(base + path, data=data,
                                         method="POST" if body is not None else "GET",
                                         headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return r.status, json.loads(r.read().decode())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read().decode())

        h = None
        for _ in range(50):
            time.sleep(0.3)
            try:
                _s, h = http("/api/health")
                break
            except Exception:  # noqa: BLE001
                continue
        ok("server 起来了", h is not None)
        if h:
            ok("★★ /api/health 带 serverRunning（以前漏了 → 前端确认框从没弹过）",
               "serverRunning" in h, str(list(h))[:120])
            ok("/api/health 带 online 列表", "online" in h, str(h.get("online")))
            ok("/api/health 不再带 inBattle", "inBattle" not in h)

        st, o = http("/api/remielle/online?uid=666")
        ok("GET /api/remielle/online 返回 200", st == 200, f"HTTP {st}")
        ok("online 接口回 known/online/reason 三件套",
           all(k in o for k in ("known", "online", "reason")), str(o)[:150])

        st, bad = http("/api/remielle/online?uid=abc")
        ok("uid 非法 → 400", st == 400, f"HTTP {st} {bad}")

        st, k = http("/api/remielle/kick", {"uid": 666})
        ok("POST /api/remielle/kick 走通", st == 200 and k.get("ok") is True, f"HTTP {st} {k}")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:  # noqa: BLE001
            proc.kill()

    shutil.rmtree(tmp, ignore_errors=True)

    print()
    if fails:
        print("失败：" + "、".join(fails))
        return 1
    print(f"全部通过：{n}/{n}")
    return 0


def _free_port() -> int:
    """★ 别写死端口：用户自己开着配盘工具时会占用（2026-11-29 真踩过）。"""
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


if __name__ == "__main__":
    sys.exit(main())
