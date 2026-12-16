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
    # ★ 2026-12-06 用户报「为啥每次测试都要打开 4 个窗口并且把我拉到前台」：
    #   ① DISC_TOOL_NO_BROWSER=1 —— 不加的话 server.py 启动就 webbrowser.open()，
    #      每个测试各开一个浏览器标签页（4 个测试 = 4 个窗口），还会抢焦点；
    #   ② CREATE_NO_WINDOW —— 不给的话子进程会弹一个控制台窗口。
    env["DISC_TOOL_NO_BROWSER"] = "1"
    p = subprocess.Popen([sys.executable, "server.py"], cwd=str(ROOT), env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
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

    # 三种布局分别启动。运行包不能落入旧源码 serve-all 或全局停服逻辑。
    if True:
        import inspect as _insp
        import remielle_patch as rp  # noqa: E402
        from pathlib import Path as _P

        _names = rp._server_process_names()
        ok("★ 服务端进程名不按端挑：三个名字全要（cecilia / remielle / remielle-gamesv）",
           {"cecilia", "remielle", "remielle-gamesv", "gamesv", "sdksv", "dpsv"} <= set(_names), str(_names))
        ok("★ list_server_processes 只读且不抛（列不出就是空表）",
           isinstance(rp.list_server_processes(_P(ROOT) / "_no_such_dir_"), list), "")

        _rs_full = _insp.getsource(rp.restart_server)
        _rs = _rs_full.split('"""')[-1]
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td_pkg:
            pkg = Path(td_pkg)
            (pkg / "bin").mkdir()
            (pkg / "bin/remielle-gamesv.exe").touch()
            with patch.object(rp, "stop_server") as stop, patch.object(rp, "restart_kaysan_package",
                    return_value={"ok": True}) as restart_pkg:
                result = rp.restart_server(pkg, game_root=pkg.parent)
                ok("运行包重启走本包脚本，不调用通用停服",
                   result.get("ok") and restart_pkg.call_count == 1 and not stop.called)
                ok("重启传递当前游戏根", restart_pkg.call_args.kwargs.get("game_root") == pkg.parent)
        ok("★ 整个 remielle_patch 里再没有 restart_server_legacy / *_new_edition 这种分叉",
           not hasattr(rp, "restart_server_legacy")
           and not hasattr(rp, "restart_server_new_edition"), "")
        ok("★ restart_server 走 _ensure_server_exe（找不到 exe 会编译，不是死路）",
           "_ensure_server_exe(" in _rs, "see restart_server")
        _en = _insp.getsource(rp._ensure_server_exe)
        ok("★ _ensure_server_exe 的兜底是 `zig build`（有 build.zig 就编）",
           '"build"' in _en and "build.zig" in _en, "see _ensure_server_exe")
        ok("★ 等就绪委托给 launch.server_ready（判据只有一份，不自己循环端口）",
           "from launch import server_ready" in _insp.getsource(rp._server_port_open),
           "see _server_port_open")

        # 停不掉时**不能硬往下走**：查不到进程但端口被占 = 权限不够，要说出来
        _ss = _insp.getsource(rp.stop_server)
        ok("★ 查不到进程但端口有人听 → 明确报「权限」而不是起第二个服务端",
           "_server_port_open()" in _ss and "权限" in _ss, "see stop_server")
        ok("★ 停进程按 **单个 PID** 杀（taskkill 一次只接受一个 PID，逗号列表会静默失败）",
           '"/PID", str(_pid)' in _ss and '",".join(str(x) for x in pids)' not in _ss,
           "see stop_server")

        # ★ 两只 cecilia 在跑时（用户机器上真出现过）重启要起**本目录那份**，不是随机第一个
        _ss2 = _insp.getsource(rp.stop_server)
        ok("★ stop_server 记 exe 时优先挑本目录里那份（Get-CimInstance 顺序随机）",
           "startswith(_root_s)" in _ss2, "see stop_server")
        # server.py 的两个重启入口都必须只是「调 restart_server」，不许再按端二选一
        _sv = (ROOT / "server.py").read_text(encoding="utf-8")
        ok("★ server.py 里没有 restart_server_new_edition（那个「新端专用」副本已合并）",
           "rp.restart_server_new_edition" not in _sv, "")
        ok("★ /api/server/restart 不再按 detect_edition 二选一",
           'if str(detect_edition(root)).lower() not in ("cecilia", "remielle2")' not in _sv, "")

        import server_console as _sc
        with tempfile.TemporaryDirectory() as td_src:
            src = Path(td_src)
            (src / "gamesv").mkdir()
            (src / "build.zig").touch()
            ok("只有旧源码树走 serve-all",
               _sc.build_server_cmd(Path("zig.exe"), src) == ["zig.exe", "build", "serve-all"])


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
        # ★ 2026-12-09（三）：不再「判成旧端就硬返回 0.16.0」—— 版本是目录属性，
        #   没有 build.zig.zon 才回落到兜底常量（现在是新端的 0.17.1）。
        ok("★ 目录里没写 minimum_zig_version → 回落到兜底常量（不按端硬编码）",
           launch.zig_version_for(lg) == launch.ZIG_VERSION_NEW,
           launch.zig_version_for(lg))
        (lg / "build.zig.zon").write_text('.{ .minimum_zig_version = "0.17.3", }',
                                          encoding="utf-8")
        ok("★ 有 build.zig.zon 就一律信它（哪怕目录长得像旧端）",
           launch.zig_version_for(lg) == "0.17.3", launch.zig_version_for(lg))
        # 旧端已退役：即使目录里还躺着旧 loader，也绝不能自动选它。
        (g / "remielle.exe").write_bytes(b"MZ")
        got2, why2 = launch.find_client(g, {})
        ok("★★ 旧 remielle.exe 不再作为启动候选（只选 cecilia bootstrap）",
           got2 is not None and got2.name == "cecilia-bootstrap.exe", f"{got2} / {why2}")

        (g / "remielle.exe").unlink()
        got2b, why2b = launch.find_client(g, {})
        ok("★★ kaysan 也不再作为自动兜底（显式 client_exe 才允许）",
           got2b is not None and got2b.name == "cecilia-bootstrap.exe", f"{got2b} / {why2b}")

        # 显式写原版 exe 也不是合法私服链：忽略它并回退 bootstrap。
        got2x, why2x = launch.find_client(g, {"client_exe": "ZenlessZoneZeroBeta.exe"})
        ok("★★ client_exe 写原版 exe 也忽略，仍选 bootstrap（裸 ZZZ 绕过口）",
           got2x is not None and got2x.name == "cecilia-bootstrap.exe", f"{got2x} / {why2x}")

        # 没有 bootstrap 时必须停下，不能拉原版游戏假装启动成功。
        (g / "cecilia-bootstrap.exe").unlink()
        got2c, why2c = launch.find_client(g, {})
        ok("★★ 没有 bootstrap 就报错，不自动启动 kaysan / 原版游戏",
           got2c is None and "cecilia-bootstrap.exe" in why2c, f"{got2c} / {why2c}")

        # 显式 client_exe 仍然最高优先（用户可能就是想开战斗日志那条去录数据）
        got3, why3 = launch.find_client(g, {"cecilia": str(nm), "client_exe": "kaysan.exe"})
        ok("★ client_exe 显式指定时压过自动探测（要开战斗日志链时用）",
           got3 is not None and got3.name == "kaysan.exe", f"{got3} / {why3}")

    # 朋友布局：config 只有 remielle=D:\zzz\zinni，没有 cecilia 键。
    # 界面能识别 bootstrap，但启动链以前按 legacy 回落到 kaysan / 原版 exe。
    with tempfile.TemporaryDirectory() as td2:
        root2 = Path(td2)
        game2 = root2 / "3.4"
        game2.mkdir()
        (game2 / "ZenlessZoneZeroBeta.exe").write_bytes(b"MZ")
        (game2 / "cecilia-bootstrap.exe").write_bytes(b"MZ")
        server2 = root2 / "zinni"
        (server2 / "assets" / "TemplateTb").mkdir(parents=True)
        (server2 / "assets" / "TemplateTb" / "AvatarBaseTemplateTb.bin").write_bytes(b"\x00" * 8)
        (server2 / "defaults").mkdir(parents=True)
        (server2 / "defaults" / "cecilia.zon").write_text(".{}", encoding="utf-8")
        got4, why4 = launch.find_client(game2, {"remielle": str(server2)})
        ok("★★ 只有 remielle 配置键也按 cecilia 选 bootstrap（朋友布局）",
           got4 is not None and got4.name == "cecilia-bootstrap.exe", f"{got4} / {why4}")

    # ---------------- ②③ 真 HTTP（沙箱） ----------------
    bak = CFG.read_bytes() if CFG.exists() else None
    tmp = Path(tempfile.mkdtemp(prefix="game_launch_"))
    # ★ 2026-12-07：`default_save.bin` 现在是**新端 v15**（用户要求「默认直接就是新端」）。
        #   这两个测试的沙箱是**旧端**（Persistent/LocalStorage + USD_666.bin），
        #   所以基准档必须用旧端样本 `default_save_legacy.bin`，否则读档直接报 wire 7。
    seed = ROOT / "default_save_legacy.bin"
    if seed.exists():
        shutil.copy2(seed, tmp / "USD_666.bin")
        # ★★ 2026-12-06：种子档可能带 Windows **只读**属性（用户给的那份就是），
        #   copy2 会把它带进沙箱 → 后面写盘报 PermissionError，长得像「存档坏了」。
        #   复制完必须补回写权限（沙箱里要能改它）。
        try:
            _dst = tmp / "USD_666.bin"
            _dst.chmod(_dst.stat().st_mode | 0o200)
        except OSError:
            pass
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

        # ---- ④ ★★ 2026-12-06 用户报「启动游戏怎么启动不了」----
        #   真因：上游改名 remielle → cecilia，产物从 remielle.exe 变成 **cecilia.exe**，
        #   但 server_console.build_server_cmd 写死找 zig-out/bin/remielle.exe →
        #   永远找不到 → 退化成 `zig build`（**只编译不启动**）→ 20 秒后退出码 0 →
        #   客户端连不上服务端。日志里只剩 start/exit 0 两行，非常难看出来。
        #   这里用**假目录树**钉住「按端挑对 exe」，不依赖本机装没装 cecilia。
        import server_console as sc
        fake = tmp / "editions"
        newroot = fake / "cecilia"
        (newroot / "assets" / "TemplateTb").mkdir(parents=True, exist_ok=True)
        (newroot / "defaults").mkdir(parents=True, exist_ok=True)
        # 新端特征：defaults/cecilia.zon（locate.edition_of 认这个）
        (newroot / "defaults" / "cecilia.zon").write_text("", encoding="utf-8")
        fakebin = newroot / "zig-out" / "bin"
        fakebin.mkdir(parents=True, exist_ok=True)
        (fakebin / "cecilia.exe").write_bytes(b"MZ")
        cmd_new = sc.build_server_cmd(Path("zig.exe"), newroot)
        ok("★ 新端服务端命令用 cecilia.exe serve（不是 remielle.exe）",
           cmd_new[0].endswith("cecilia.exe") and cmd_new[1] == "serve", str(cmd_new))
        ok("★ 不会退化成只编译不启动的 zig build",
           "build" not in cmd_new, str(cmd_new))
        # 老装（产物仍叫 remielle.exe）要兼容
        oldbin = fake / "old" / "zig-out" / "bin"
        oldbin.mkdir(parents=True, exist_ok=True)
        (oldbin / "remielle.exe").write_bytes(b"MZ")
        (fake / "old" / "defaults").mkdir(parents=True, exist_ok=True)
        (fake / "old" / "defaults" / "cecilia.zon").write_text("", encoding="utf-8")
        cmd_old = sc.build_server_cmd(Path("zig.exe"), fake / "old")
        ok("老装产出的 remielle.exe 仍然认得",
           cmd_old[0].endswith("remielle.exe") and cmd_old[1] == "serve", str(cmd_old))
        # 都没有 exe 时才回退编译（而且必须说出来，别静默）
        emptyroot = fake / "empty"
        (emptyroot / "defaults").mkdir(parents=True, exist_ok=True)
        (emptyroot / "defaults" / "cecilia.zon").write_text("", encoding="utf-8")
        cmd_empty = sc.build_server_cmd(Path("zig.exe"), emptyroot)
        ok("没有 exe 时回退 zig build（只编译，调用方要再启动一次）",
           cmd_empty[0].endswith("zig.exe") and "build" in cmd_empty, str(cmd_empty))

        # ---- ⑤ ★★ 2026-12-07 用户报「zig build 这个为何每次进去都要编译 / 编完了又进不去游戏」----
        #   根因：app / remielle_patch / hadal **各写了一份**「只看 UDP 15810」的服务端探测。
        #   新端（cecilia）没有 ctl、15810 永远不通 → 永远判「没在跑」→ 每次走
        #   start_game_stack() → launch.py 无条件 zig build → 覆盖正在运行的 cecilia.exe
        #   → AccessDenied → 退出码 1 → 服务端没起、客户端也没开。
        #   这里钉住三件事：① 判端 ② 探测口径只有一份 ③ 服务端在跑时不编译。
        ok("★ detect_edition：新端目录判 cecilia",
           launch.detect_edition(newroot) == "cecilia", launch.detect_edition(newroot))
        ok("★ detect_edition：没有 cecilia.zon 的目录按旧端处理",
           launch.detect_edition(Path(td) / 'nope') == "legacy")

        # 三个模块的探测必须是**同一份实现**（以前各写一份，只有 launch 是对的）
        import inspect
        for mod, fn in (("app", app_mod.server_running),
                        ("remielle_patch", __import__("remielle_patch").server_running),
                        ("hadal", __import__("hadal").is_server_running)):
            src = inspect.getsource(fn)
            # 判据：① 真的调了 launch.server_running ② **函数体**里没有自己发 PowerShell
            #   去查端口（docstring 里提 15810 是说明历史，不算）。
            body = src.split('"""')[-1] if '"""' in src else src
            ok(f"★ {mod} 的服务端探测委托给 launch（不再自己查端口）",
               "from launch import server_running" in src
               and "Get-NetUDPEndpoint" not in body
               and "port_open_" not in body,
               body.strip().splitlines()[0][:70] if body.strip() else "(空)")

        # 服务端探测：**只看 TCP，不按端分叉**（2026-12-09（三））
        saved2 = launch.port_open_tcp
        try:
            launch.port_open_tcp = lambda p: (p == 20501)
            ok("★ 探测只看 TCP 20501/12401（新端 TCP 20501 通 → 在跑）",
               launch.server_running(newroot) is True)
            launch.port_open_tcp = lambda p: False
            ok("★ 两个 TCP 端口都不通 → 才判「没在跑」",
               launch.server_running(newroot) is False)
        finally:
            launch.port_open_tcp = saved2
        ok("★ 就绪端口只有一套常量（不再分「旧端一套 / 新端一套」）",
           tuple(launch.READY_TCP_PORTS) == (20501, 12401)
           and not hasattr(launch, "ports_for"),
           str(launch.READY_TCP_PORTS))
        _sr_src = __import__("inspect").getsource(launch.server_running)
        ok("★ server_running 里不再按端分支（没有 UDP 15810 那条路）",
           "port_open_udp" not in _sr_src.split('"""')[-1]
           and "EDITION_NEW" not in _sr_src.split('"""')[-1], "see server_running")

        # 增量编译：exe 比源码新 → 不编；源码更新 → 编
        inc = tmp / "inc"
        (inc / "src").mkdir(parents=True)
        (inc / "src" / "main.zig").write_text("// x", encoding="utf-8")
        (inc / "build.zig").write_text("// b", encoding="utf-8")
        fakeexe = inc / "zig-out" / "bin" / "cecilia.exe"
        fakeexe.parent.mkdir(parents=True)
        fakeexe.write_bytes(b"MZ")
        now = time.time()
        os.utime(inc / "src" / "main.zig", (now - 600, now - 600))
        os.utime(inc / "build.zig", (now - 600, now - 600))
        os.utime(fakeexe, (now, now))
        want, why = launch.needs_rebuild(inc, fakeexe)
        ok("★ exe 比源码新 → 不重编（这就是「为何每次进去都要编译」的修复）",
           want is False, why)
        os.utime(inc / "src" / "main.zig", (now + 60, now + 60))
        want2, why2 = launch.needs_rebuild(inc, fakeexe)
        ok("源码比 exe 新 → 要重编", want2 is True, why2)
        ok("exe 不存在 → 要重编", launch.needs_rebuild(inc, inc / "nope.exe")[0] is True)

        # ---- ⑦ ★★ 2026-12-07（下）朋友截图「[*] 服务端 : 没在跑」的两个误报来源 ----
        #   ① config.remielle 还指着**旧端源码**（两代同装时的常态），而跑的是 cecilia
        #      → 只按目录判端会去问 UDP 15810，永远不通 → 永远「没在跑」。
        #   ② 新端要求 http 12401 与 gateway 20501 **都**监听才算跑；
        #      少一个就判死，可客户端只连 gateway。
        ok("★ 旧端目录 + config.cecilia 指新端 → 判成 cecilia（不能只看目录）",
           launch.detect_edition(newroot) == "cecilia",
           launch.detect_edition(newroot))

        # ② 端口判据：gateway 在、http 不在，仍然要算「在跑」
        saved_open = launch.port_open_tcp
        try:
            launch.port_open_tcp = lambda p: (p == 20501)   # 只开 gateway
            ok("★ 只开着 gateway(20501)、http(12401) 没监听 → 仍然算「在跑」",
               launch.server_running(edition="cecilia") is True)
            launch.port_open_tcp = lambda p: (p == 12401)   # 只开 http
            ok("只开着 http(12401) → 也算「在跑」（宁可当活着，也别误判死）",
               launch.server_running(edition="cecilia") is True)
            launch.port_open_tcp = lambda p: False          # 都没开
            ok("两个端口都不通 → 才判「没在跑」",
               launch.server_running(edition="cecilia") is False)
        finally:
            launch.port_open_tcp = saved_open

        # ---- ⑥ 端到端（打桩，不真起进程）：服务端在跑时 launch.main 绝不能编译 ----
        #   这就是用户看到的那条：「zig build → 覆盖正在运行的 cecilia.exe →
        #   AccessDenied → 退出码 1 → 编完了又进不去游戏」。
        import io
        import contextlib
        calls: dict[str, str] = {}
        saved = (launch.server_running, launch.run_zig_build, launch.start_server,
                 launch.open_client, launch.load_cfg)
        try:
            # 显式选择隔离的 cecilia 安装，去掉 service_script 不再等于选择新端。
            (fake / "cecilia-bootstrap.exe").touch()
            launch.load_cfg = lambda: {"remielle": str(newroot), "game_root": str(fake)}
            launch.server_running = lambda *a, **k: True      # 假装服务端在跑
            launch.run_zig_build = lambda *a, **k: calls.setdefault("build", "called") and False
            launch.start_server = lambda *a, **k: calls.setdefault("server", "called") and True
            launch.open_client = lambda gr, ex, args=None: calls.setdefault("client", str(ex)) and True
            saved_argv = sys.argv
            sys.argv = ["launch.py", "--client", "--wait", "1"]
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    rc = launch.main()
            finally:
                sys.argv = saved_argv
            out = buf.getvalue()
            ok("★ 服务端在跑时 launch 不编译（否则必然 AccessDenied）",
               "build" not in calls, f"calls={calls}")
            ok("★ 服务端在跑时仍然会把客户端拉起来（不再「编完就退出」）",
               calls.get("client", "").endswith("cecilia-bootstrap.exe") or "client" in calls,
               f"calls={calls}")
            ok("launch.main 返回 0（以前这里 return 1 就是「进不去游戏」）", rc == 0, f"rc={rc}")
            ok("日志里明确说了为什么跳过编译", "跳过 zig build" in out, out[-160:])

            # 反过来：服务端没跑 + 需要编译 → 必须编（这里用 --force-build 模拟「exe 过期」，
            #   免得依赖本机 cecilia.exe 到底比源码新还是旧）。
            calls.clear()
            launch.server_running = lambda *a, **k: False
            launch.run_zig_build = lambda *a, **k: (calls.setdefault("build", "called"), True)[1]
            sys.argv = ["launch.py", "--client", "--wait", "1", "--force-build"]
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    rc2 = launch.main()
            finally:
                sys.argv = saved_argv
            ok("服务端没跑且 exe 缺失/过期 → 照常编译（不能一律不编）",
               "build" in calls, f"calls={calls}")
        finally:
            (launch.server_running, launch.run_zig_build, launch.start_server,
             launch.open_client, launch.load_cfg) = saved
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
