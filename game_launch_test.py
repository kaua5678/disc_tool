# -*- coding: utf-8 -*-
"""「随启动游戏 / ▶ 启动游戏」回归（2026-11-19 用户要求）。

覆盖三层：
  ① 纯函数：launch.want_launch_game / app.decide_launch_game 的迁移与优先级
  ② 服务端启动时的迁移落盘（config.json 里没有 launch_game 时补一个显式布尔值）
  ③ 真 HTTP：/api/game/status、/api/game/setting、/api/game/launch（dry，绝不真启动游戏）

不碰玩家存档（SAVE_DIR 指向临时沙箱），也不留配置改动（config.json 原样还原）。
★ dry=true 是这条测试的关键：它只返回「会执行的命令」，不会真的起客户端。
"""
from __future__ import annotations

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
CFG = ROOT / "config.json"
PORT = 8797
results: list[tuple[str, bool, str]] = []


def ok(name: str, cond: bool, extra: str = "") -> None:
    results.append((name, bool(cond), extra))


def http(path: str, data: dict | None = None):
    url = f"http://127.0.0.1:{PORT}{path}"
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def read_cfg() -> dict:
    try:
        return json.loads(CFG.read_text(encoding="utf-8-sig"))
    except Exception:  # noqa: BLE001
        return {}


def start_server(tmp: Path) -> subprocess.Popen:
    env = dict(os.environ)
    env["SAVE_DIR"] = str(tmp)
    env["DISC_TOOL_PORT"] = str(PORT)
    env["PYTHONIOENCODING"] = "utf-8"
    p = subprocess.Popen([sys.executable, "server.py"], cwd=str(ROOT), env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(120):
        try:
            if http("/api/health").get("ok"):
                return p
        except Exception:  # noqa: BLE001
            time.sleep(0.25)
    p.terminate()
    raise RuntimeError("沙箱服务端没起来")


def stop_server(p: subprocess.Popen) -> None:
    p.terminate()
    try:
        p.wait(timeout=10)
    except subprocess.TimeoutExpired:
        p.kill()


def main() -> int:
    sys.path.insert(0, str(ROOT))
    import app as app_mod  # noqa: E402
    import launch  # noqa: E402

    # ---------------- ① 纯函数 ----------------
    ok("新装（config 里没有游戏路径）默认**不**随启动开游戏",
       launch.want_launch_game({}) is False)
    ok("老安装（config 里已有游戏路径）迁移默认**开**",
       launch.want_launch_game({"save_dir": r"F:\x\LocalStorage"}) is True)
    ok("用户在界面上关掉之后，老安装也不再开（显式值优先）",
       launch.want_launch_game({"save_dir": "x", "launch_game": False}) is False)
    ok("显式开：launch_game=True 生效",
       launch.want_launch_game({"launch_game": True}) is True)
    ok("命令行 --client / --no-client 能强制覆盖配置",
       launch.want_launch_game({"launch_game": False}, True) is True
       and launch.want_launch_game({"launch_game": True}, False) is False)

    ok("老快捷方式带 --game、配置里没有开关 → 仍然开（老用户无感）",
       app_mod.decide_launch_game({}, cli_game=True) is True)
    ok("★ 老快捷方式带 --game 也压不住 launch_game:false（开关真的关得掉）",
       app_mod.decide_launch_game({"launch_game": False}, cli_game=True) is False)
    ok("--no-game / --no-client 强制关",
       app_mod.decide_launch_game({"launch_game": True}, cli_no_game=True) is False
       and app_mod.decide_launch_game({}, cli_no_client=True) is False)
    ok("什么都不给 + 老安装 → 开（迁移）",
       app_mod.decide_launch_game({"game_root": r"F:\3.2"}) is True)

    # ---------------- ①b 两条启动链（2026-12-06 用户说明） ----------------
    #   kaysan.exe  → 注入 zzzanalpromax.dll（战斗日志）
    #   go2k.bat / cecilia-bootstrap.exe → 注入 harp.dll（连 cecilia）
    #   **两者不能同时用**，所以「自动挑哪个 loader」必须按端版本走。
    with tempfile.TemporaryDirectory() as td:
        g = Path(td)
        (g / "ZenlessZoneZeroBeta.exe").write_bytes(b"MZ")
        (g / "cecilia-bootstrap.exe").write_bytes(b"MZ")
        (g / "kaysan.exe").write_bytes(b"MZ")
        nm = g / "remielle"
        (nm / "assets" / "TemplateTb").mkdir(parents=True)
        (nm / "assets" / "TemplateTb" / "AvatarBaseTemplateTb.bin").write_bytes(b"\x00" * 8)
        (nm / "defaults").mkdir(parents=True)
        (nm / "defaults" / "cecilia.zon").write_text(".{}", encoding="utf-8")
        (nm / "build.zig.zon").write_text('.{ .minimum_zig_version = "0.17.1", }', encoding="utf-8")

        got, why = launch.find_client(g, {"cecilia": str(nm)})
        ok("★ 新端：自动选 cecilia-bootstrap.exe（harp 链），不选 kaysan（战斗日志链）",
           got is not None and got.name == "cecilia-bootstrap.exe", f"{got} / {why}")
        ok("新端：所需 zig 从 build.zig.zon 读（0.17.1，不是写死的 0.17.0）",
           launch.zig_version_for(nm) == "0.17.1", launch.zig_version_for(nm))

        # 旧端目录：没有 TemplateTb，应该走 remielle.exe / kaysan
        lg = Path(td) / "legacy"
        (lg / "assets" / "filecfg").mkdir(parents=True)
        (lg / "assets" / "filecfg" / "AvatarBaseTemplateTb.zon").write_text("", encoding="utf-8")
        ok("旧端：所需 zig 仍是 0.16.0", launch.zig_version_for(lg) == "0.16.0",
           launch.zig_version_for(lg))
        # 旧端 loader 是 remielle.exe（这台机器上用户把它改名成 .legacy-350 了，
        # 所以测试样本里自己造一个；真实环境里「没有 remielle.exe」会回落到 kaysan）
        (g / "remielle.exe").write_bytes(b"MZ")
        got2, why2 = launch.find_client(g, {})
        ok("★ 旧端：自动选 remielle.exe（thaumiel 链）", got2 is not None
           and got2.name == "remielle.exe", f"{got2} / {why2}")

        # 没有 remielle.exe（用户把它改名 .legacy-350 防误用）→ 回落到 kaysan，并说明它不连私服
        (g / "remielle.exe").unlink()
        got2b, why2b = launch.find_client(g, {})
        ok("旧端没有 remielle.exe 时回落 kaysan，且提示它不连私服",
           got2b is not None and got2b.name == "kaysan.exe" and "不连私服" in why2b,
           f"{got2b} / {why2b}")

        # 显式 client_exe 仍然最高优先（用户可能就是想开战斗日志那条去录数据）
        got3, why3 = launch.find_client(g, {"cecilia": str(nm), "client_exe": "kaysan.exe"})
        ok("★ client_exe 显式指定时压过自动探测（要开战斗日志链时用）",
           got3 is not None and got3.name == "kaysan.exe", f"{got3} / {why3}")

    # ---------------- ②③ 真 HTTP（沙箱） ----------------
    bak = CFG.read_bytes() if CFG.exists() else None
    tmp = Path(tempfile.mkdtemp(prefix="game_launch_"))
    seed = ROOT / "default_save.bin"
    if seed.exists():
        shutil.copy2(seed, tmp / "USD_666.bin")
    proc = None
    try:
        # 清掉 launch_game，模拟「老用户第一次跑新版本」
        cfg = read_cfg()
        cfg.pop("launch_game", None)
        cfg["port"] = PORT
        CFG.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

        proc = start_server(tmp)
        migrated = read_cfg().get("launch_game")
        ok("老用户第一次启动：服务端把 launch_game 落成显式 true（迁移只做一次）",
           migrated is True, f"config.launch_game={migrated}")

        st = http("/api/game/status?server=0")
        ok("status（fast）返回控件需要的字段",
           st.get("ok") is True and "launchGame" in st and "canLaunch" in st
           and st.get("serverRunning") is None, str(st)[:160])

        r = http("/api/game/setting", {"launch_game": False})
        ok("改开关：接口返回 launchGame=False 且写进 config.json",
           r.get("launchGame") is False and read_cfg().get("launch_game") is False,
           f"resp={r.get('launchGame')} cfg={read_cfg().get('launch_game')}")
        st2 = http("/api/game/status?server=0")
        ok("改完再查 status 也是 false（前端徽章靠它）", st2.get("launchGame") is False)

        d = http("/api/game/launch", {"dry": True})
        cmd = " ".join(d.get("cmd") or [])
        ok("★ 「▶ 启动游戏」走 launch.py 且带 --client（dry：只回命令，不真启动）",
           d.get("ok") is True and d.get("dry") is True
           and "launch.py" in cmd and "--client" in cmd, cmd[-90:])
        ok("启动命令没带 --no-client（别自己把自己关掉）", "--no-client" not in cmd, cmd[-90:])

        stop_server(proc)
        proc = None

        # ③ 显式 false 时重启：不能再被迁移成 true
        proc = start_server(tmp)
        st3 = http("/api/game/status?server=0")
        ok("显式 launch_game=false 重启后仍是 false（迁移不覆盖用户选择）",
           st3.get("launchGame") is False and read_cfg().get("launch_game") is False,
           f"status={st3.get('launchGame')} cfg={read_cfg().get('launch_game')}")
    finally:
        if proc is not None:
            stop_server(proc)
        if bak is not None:
            CFG.write_bytes(bak)
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    bad = 0
    for name, cond, extra in results:
        print(("PASS  " if cond else "FAIL  ") + name + (f" · {extra}" if extra and not cond else ""))
        if not cond:
            bad += 1
    print(f"\n{len(results) - bad}/{len(results)} 通过")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
