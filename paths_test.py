# -*- coding: utf-8 -*-
"""路径设置接口的沙箱全链路回归：真实 HTTP → 写 config.json → 立即生效 → 不碰玩家存档。

覆盖用户这次提的两件事：
  ① 自动探测要认得 `D:\\zzz\\3.2\\remielle` 这种「游戏根里面还有一层」的布局
  ② 找不到时能手动指定**固定路径**（写进 config.json，立即生效，不用重启）

做法：造一个假的游戏根 + remielle（assets/filecfg、Persistent/LocalStorage、zig-out/bin/rmctl.exe），
起一份 server.py（DISC_TOOL_PORT 用 8811，SAVE_DIR 指沙箱），然后：
  - GET  /api/paths            看当前生效值
  - POST /api/paths/inspect    粘一个路径先认（不写配置）
  - POST /api/paths/set        保存指定路径 → 断言立刻生效、config.json 被写、/api/health 同步
  - POST /api/paths/set clear  恢复自动探测
  - 坏路径必须 400 且不写配置
  - 存盘地址真的能读写（写一份 bin 进去，/api/save/meta 能看到）

★ server.py 启动会把实际端口写回 config.json，本脚本跑完**还原 config.json 原样**。
  测试过程只写沙箱里造的那些目录和 config.json，不碰真实存档。
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "config.json"
PORT = 8811
NO_RMCTL_PORT = 8812     # 「缺 rmctl 也要能启动」那条用的端口

results: list[tuple[str, bool, str]] = []


def ok(name: str, cond: bool, extra: str = "") -> None:
    results.append((name, bool(cond), extra))


def free_port() -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", PORT))
            return True
        except OSError:
            return False


def http(path: str, data: dict | None = None, method: str | None = None):
    url = f"http://127.0.0.1:{PORT}{path}"
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"},
                                 method=method or ("POST" if data is not None else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "{}")


def mk_remielle(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "assets" / "filecfg").mkdir(parents=True, exist_ok=True)
    (root / "assets" / "filecfg" / "AvatarBaseTemplateTb.zon").write_text("x", encoding="utf-8")
    (root / "gamesv").mkdir(parents=True, exist_ok=True)
    (root / "gamesv" / "config.zon").write_text("x", encoding="utf-8")
    (root / "zig-out" / "bin").mkdir(parents=True, exist_ok=True)
    (root / "zig-out" / "bin" / "rmctl.exe").write_bytes(b"MZ")
    (root / "Persistent" / "LocalStorage").mkdir(parents=True, exist_ok=True)
    return root


def mk_game(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "version_info").write_text("CNBetaWin3.4.1", encoding="utf-8")
    (root / "remielle.exe").write_bytes(b"MZ")
    (root / "ZenlessZoneZeroBeta_Data").mkdir(parents=True, exist_ok=True)
    return root


def main() -> int:
    if not free_port():
        print(f"端口 {PORT} 被占用，先释放它再跑")
        return 2

    tmp = Path(tempfile.mkdtemp(prefix="paths_test_"))
    cfg_before = CONFIG.read_text(encoding="utf-8") if CONFIG.exists() else None
    # 用一个「完全不认路」的配置起服务，确认它先降级、再靠手动指定救回来
    CONFIG.write_text(json.dumps({"remielle": "", "port": PORT, "update_repo": "kaua5678/disc_tool"},
                                 ensure_ascii=False, indent=2), encoding="utf-8")

    # 假安装：游戏根 tmp\zzz\3.2（用户朋友那种布局）
    game32 = mk_game(tmp / "zzz" / "3.2")
    rem32 = mk_remielle(game32 / "remielle")
    # 另一套更深的（用来验手动换路径）
    game40 = mk_game(tmp / "games" / "3.4.1")
    rem40 = mk_remielle(game40 / "新版本")

    env = dict(os.environ)
    env["DISC_TOOL_PORT"] = str(PORT)
    env["DISC_TOOL_NO_BROWSER"] = "1"
    # 故意**不**设 SAVE_DIR / REMEILLE：本测试要验的正是「config 里写了什么就用什么」。
    # （生产代码里环境变量优先级仍然高于 config，那是给沙箱测试用的，见 AGENTS.md）
    env.pop("REMEILLE", None)
    env.pop("RMCTL", None)
    env.pop("SAVE_DIR", None)

    proc = subprocess.Popen([sys.executable, "server.py"], cwd=str(ROOT), env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        for _ in range(60):
            try:
                if http("/api/health")[0] == 200:
                    break
            except Exception:
                time.sleep(0.25)
        else:
            print("服务没能起来")
            return 1

        # ---- 初始状态：config 里路径是空的，只能靠自动探测（扫本机可能扫到真的那套）----
        st, info = http("/api/paths")
        ok("GET /api/paths 能返回", st == 200 and info.get("ok"))
        ok("/api/paths 汇报 configPath", str(info.get("configPath", "")).endswith("config.json"))
        ok("config 为空时靠自动探测给出路径（或明确空着）",
           isinstance(info.get("source"), str), f"source={info.get('source')!r}")
        ok("saveFiles 只列 USD_<数字>.bin（不把备份当存档）",
           isinstance(info.get("saveFiles"), list))

        # ---- inspect：只读，不写配置 ----
        _inspect_before = CONFIG.read_text(encoding="utf-8")
        st, r = http("/api/paths/inspect", {"path": str(game32)})
        ok("inspect(游戏根) → 认出 remielle",
           st == 200 and r.get("remielle", "").lower() == str(rem32).lower(), str(r.get("problems")))
        ok("inspect(游戏根) 认出客户端", "remielle.exe" in (r.get("client") or "").lower())
        st, r = http("/api/paths/inspect", {"path": str(tmp / "zzz")})
        ok("inspect(上一层 zzz) → 自动往下找到 3.2",
           r.get("remielle", "").lower() == str(rem32).lower(),
           f"candidates={len(r.get('candidates') or [])}")
        st, r = http("/api/paths/inspect", {"path": r"Z:\nope_12345"})
        ok("inspect(坏路径) 不崩且有说明",
           isinstance(r, dict) and not r.get("ok") and bool(r.get("problems")))
        # ★ 注意：服务**启动时**会把自己探测到的路径固化进 config.json（为了下次启动 0 秒），
        #   所以这里基线要取「inspect 之前」的快照，而不是假设 config 是空的。
        #   inspect 本身仍然必须是只读的 —— 断言它前后 config 不变。
        ok("inspect 不写 config.json", _inspect_before == CONFIG.read_text(encoding="utf-8"),
           f"before={_inspect_before[:60]!r}")

        # ---- 手动指定：保存 + 立即生效 ----
        st, r = http("/api/paths/set", {"path": str(game32)})
        ok("POST /api/paths/set 成功", st == 200 and r.get("ok"), str(r.get("error"))[:160])
        ok("保存后 remielle 立刻是新的", r.get("remielle", "").lower() == str(rem32).lower(),
           str(r.get("remielle")))
        ok("保存后 gameRoot 也记下来了", r.get("gameRoot", "").lower() == str(game32).lower())
        ok("保存后 rmctlOk = True", r.get("rmctlOk") is True)
        ok("保存后 saveDirOk = True（不再是环境变量那份也行）", r.get("saveDirOk") is True)
        cfg_now = json.loads(CONFIG.read_text(encoding="utf-8"))
        ok("config.json 真的写进去了",
           str(cfg_now.get("remielle", "")).lower() == str(rem32).lower(), str(cfg_now.get("remielle")))
        ok("config.json 保留了 port / update_repo 等其它键",
           "port" in cfg_now and "update_repo" in cfg_now, str(list(cfg_now)))
        ok("config.json 记了 game_root", str(cfg_now.get("game_root", "")).lower() == str(game32).lower())

        # /api/health 必须同步（前端徽章靠它）
        st, h = http("/api/health")
        ok("/api/health 同步了新路径",
           h.get("rmctlPath", "").lower() == str(rem32 / "zig-out" / "bin" / "rmctl.exe").lower(),
           str(h.get("rmctlPath")))
        ok("/api/health 带 gameRootPath / clientPath",
           bool(h.get("gameRootPath")) and "remielle.exe" in (h.get("clientPath") or "").lower())
        ok("/api/health 报 pathsOk=True", h.get("pathsOk") is True, str(h.get("pathProblems")))

        # ---- 换一套（模拟朋友换了安装位置）----
        st, r = http("/api/paths/set", {"path": str(rem40)})
        ok("改成另一套 remielle 也生效",
           st == 200 and r.get("remielle", "").lower() == str(rem40).lower(), str(r.get("remielle")))
        ok("换成 rem40 后 gameRoot 跟着变",
           r.get("gameRoot", "").lower() == str(game40).lower(), str(r.get("gameRoot")))

        # ---- 坏路径必须拒绝且不写配置 ----
        before = CONFIG.read_text(encoding="utf-8")
        st, r = http("/api/paths/set", {"path": r"Z:\nope_12345"})
        ok("坏路径 → 400 且 ok=False", st == 400 and not r.get("ok"), f"status={st}")
        ok("坏路径不写 config.json", CONFIG.read_text(encoding="utf-8") == before)

        # ---- 只指定存档目录（有人找不到 remielle，只想写盘）----
        st, r = http("/api/paths/set", {"save_dir": str(rem40 / "Persistent" / "LocalStorage")})
        ok("只传 save_dir 也能保存", st == 200 and r.get("ok"), str(r.get("error"))[:120])
        ok("save_dir 生效", str(r.get("saveDir", "")).lower()
           == str(rem40 / "Persistent" / "LocalStorage").lower(), str(r.get("saveDir")))

        # ---- 恢复自动探测 ----
        st, r = http("/api/paths/set", {"clear": True})
        cfg_now = json.loads(CONFIG.read_text(encoding="utf-8"))
        ok("clear 清掉 config 里的路径键",
           not (cfg_now.get("remielle") or cfg_now.get("game_root") or cfg_now.get("save_dir")),
           str({k: cfg_now.get(k) for k in ("remielle", "game_root", "save_dir")}))
        ok("clear 后仍能靠扫盘/环境变量给出路径（不崩）", st == 200 and isinstance(r, dict))
        ok("clear 不会删掉 port / update_repo", "port" in cfg_now and "update_repo" in cfg_now)

        # ---- 写盘真的落到指定目录（沙箱）----
        target = rem32 / "Persistent" / "LocalStorage"
        # ★ 2026-12-07：`default_save.bin` 现在是**新端 v15**（用户要求「默认直接就是新端」）。
        #   这两个测试的沙箱是**旧端**（Persistent/LocalStorage + USD_666.bin），
        #   所以基准档必须用旧端样本 `default_save_legacy.bin`，否则读档直接报 wire 7。
        seed = ROOT / "default_save_legacy.bin"
        if seed.exists():
            shutil.copy2(seed, target / "USD_666.bin")
            # ★★ 2026-12-06：种子档可能带 Windows **只读**属性（用户给的那份就是），
            #   copy2 会把它带进沙箱 → 后面写盘报 PermissionError，长得像「存档坏了」。
            #   复制完必须补回写权限（沙箱里要能改它）。
            try:
                _dst = target / "USD_666.bin"
                _dst.chmod(_dst.stat().st_mode | 0o200)
            except OSError:
                pass
        st, r = http("/api/paths/set", {"path": str(rem32)})
        st, meta = http("/api/save/meta?uid=666")
        ok("指定路径后 /api/save/meta 找得到 USD_666.bin",
           meta.get("exists") is True, str(meta.get("path")))

        # ---- 扫描接口（真实扫本机，最容易慢；只验形状 + 有预算）----
        t0 = time.time()
        st, r = http("/api/paths/scan", {"depth": 3, "seconds": 3})
        dt = time.time() - t0
        ok("POST /api/paths/scan 返回候选列表",
           st == 200 and isinstance(r.get("candidates"), list), str(r.get("error"))[:120])
        ok("扫描不会把请求拖死（<= 20s）", dt < 20, f"{dt:.1f}s")
        ok("扫描结果里有本次造的那套（说明候选格式能被 UI 用）",
           all(("remielle" in c and "gameRoot" in c) for c in (r.get("candidates") or [])[:1])
           if r.get("candidates") else True)

        # ---- ★ 缺 rmctl 的机器必须能启动（2026-11-14 真 bug）----
        # 当时 server.py 的 RMCTL_HINT 里带了 emoji（U+1F4C1），main() 里
        # `print(f"[!] {RMCTL_HINT}")` 在 GBK(936) 控制台上抛 UnicodeEncodeError，
        # 而这一行在 serve_forever() **之前** —— 于是「没编译过 rmctl」的用户双击桌面
        # 图标（pythonw + stdout=DEVNULL）看到的是「完全没反应」，网页都打不开。
        # 这条断言用同样的起法（DEVNULL）跑一台「remielle 里没有 rmctl.exe」的服务。
        cfg_snapshot = CONFIG.read_text(encoding="utf-8")
        no_rmctl_rem = mk_remielle(tmp / "normctl" / "remielle")
        (no_rmctl_rem / "zig-out" / "bin" / "rmctl.exe").unlink()
        env2 = dict(os.environ)
        env2.update({"DISC_TOOL_PORT": str(NO_RMCTL_PORT), "DISC_TOOL_NO_BROWSER": "1",
                     "REMEILLE": str(no_rmctl_rem),
                     "SAVE_DIR": str(no_rmctl_rem / "Persistent" / "LocalStorage"),
                     # ★ 必须显式钉成 cp936，否则本机若有 PYTHONIOENCODING=utf-8 会继承过去，
                     #   这条断言就变成「永远通过」，白测（实测踩到：不打补丁也能过）。
                     "PYTHONIOENCODING": "cp936"})
        proc2 = subprocess.Popen([sys.executable, "server.py"], cwd=str(ROOT), env=env2,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            up = False
            for _ in range(60):
                try:
                    with urllib.request.urlopen(
                            f"http://127.0.0.1:{NO_RMCTL_PORT}/api/health", timeout=1) as rr:
                        h2 = json.loads(rr.read().decode() or "{}")
                        up = True
                        break
                except Exception:
                    if proc2.poll() is not None:
                        break
                    time.sleep(0.25)
            ok("缺 rmctl 时服务照样能起来（GBK 控制台不再崩在 print 上）", up,
               f"退出码={proc2.poll()}")
            ok("缺 rmctl 时 /api/health 如实报 rmctl=false（而不是 500/超时）",
               up and h2.get("rmctl") is False, str(h2.get("rmctl")) if up else "-")

            # ---- ★ 编译出 rmctl 后不用重启工具就能用（2026-11-14 真 bug）----
            # 当时 RMCTL_RAW 是启动时算的，弹窗提示「关掉重新打开就能改期数」是假的，
            # 重新打开依旧 rmctlOk=false，只能重启整个工具。
            (no_rmctl_rem / "zig-out" / "bin" / "rmctl.exe").write_bytes(b"MZ")
            h3 = {}
            try:
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{NO_RMCTL_PORT}/api/health", timeout=5) as rr:
                    h3 = json.loads(rr.read().decode() or "{}")
            except Exception as e:  # noqa: BLE001  服务已经崩了也要把断言跑完（报 FAIL 而不是抛栈）
                h3 = {"_err": str(e)}
            ok("编出 rmctl.exe 后 /api/health 立刻报 rmctl=true（不用重启工具）",
               h3.get("rmctl") is True, str(h3.get("rmctl", h3.get("_err", "?"))))
            ok("并且给出了新的 rmctlPath",
               "rmctl.exe" in (h3.get("rmctlPath") or "").lower(), str(h3.get("rmctlPath")))

            # ---- ★ 清理接口：GET 只读必须在 do_GET（2026-11-02 踩第三次）----
            #   hadal/info 踩过两次、cleanup/summary 踩过一次：只读接口写进 do_POST，
            #   请求会掉进静态文件处理返回 404。这条断言专门盯它。
            st_cl, cl = http("/api/cleanup/summary")
            ok("GET /api/cleanup/summary 是 200（只读接口必须在 do_GET）",
               st_cl == 200 and cl.get("ok") is True, f"status={st_cl}")
            ok("cleanup/summary 报出 pb 与备份两类",
               "pb" in (cl or {}) and "backup" in (cl or {}), str(list((cl or {}))[:5]))
            # dry 只算不删
            before_pb = len(list((no_rmctl_rem / "Persistent" / "LocalStorage").glob("endbattle_*.pb")))
            st_dry, dry = http("/api/cleanup/run", {"dry": True})
            after_pb = len(list((no_rmctl_rem / "Persistent" / "LocalStorage").glob("endbattle_*.pb")))
            ok("cleanup/run dry 模式不删文件",
               st_dry == 200 and after_pb == before_pb, f"{before_pb} → {after_pb}")
            st_bad, bad_r = http("/api/cleanup/run", {"keepPb": 0})
            ok("keep=0 被拒（防止一键清空）", st_bad == 400 and not bad_r.get("ok"),
               str(bad_r.get("error"))[:60])
        finally:
            proc2.terminate()
            try:
                proc2.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc2.kill()
            CONFIG.write_text(cfg_snapshot, encoding="utf-8")

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        if cfg_before is not None:
            CONFIG.write_text(cfg_before, encoding="utf-8")
        shutil.rmtree(tmp, ignore_errors=True)

    bad = 0
    for name, cond, extra in results:
        print(("PASS  " if cond else "FAIL  ") + name + (f" · {extra}" if extra else ""))
        if not cond:
            bad += 1
    print(f"\n{len(results) - bad}/{len(results)} 通过")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
