# -*- coding: utf-8 -*-
"""server_console.py —— 带窗口的 remielle 服务端控制台（给 launch.py 用）。

## 为什么需要它

remielle 的 gamesv 会在**每场战斗结束**往 stderr 打一份结算报告（伤害占比等）：

    === Battle Result ===
    Agent  1621: [ DMG  10.05% | Daze  69.56% | Anomaly  45.80% | Heal 0.00% | Shield 0.00% ]
    Agent  1211: [ DMG   2.39% | Daze   4.12% | Anomaly   9.59% | Heal 0.00% | Shield 0.00% ]

（源码：`gamesv/src/messaging/handlers/quest.zig` 的 `endBattle`）

如果服务端起在**隐藏窗口 + stderr 重定向**里，这份报告就没人看得见了。
但如果只是开个窗口、不重定向，工具又拿不到日志（`/api/log`、`/api/battle/last` 都要读文件）。

所以这个脚本负责**同时做两件事**：把每一行打到窗口里（你能实时看），
同时追加进日志文件（工具能读）。等价于 `tee`。

用法（launch.py 自动调用，一般不用手跑）：
    python server_console.py --zig <zig.exe> --remielle <remielle目录> --log <日志路径>
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path


def build_server_cmd(zig: Path, remielle: Path) -> list:
    """按源码能力启动服务端。新端运行编译产物；旧端由 `serve-all` run step 拉起多进程服务。

    cecilia 的 build.zig 没有 `serve-all`，旧端也没有单体服务端 exe，必须按实际源码布局选择。
    """
    exe = None
    try:
        import locate
        exe = locate.server_exe_in(remielle)
    except Exception:  # noqa: BLE001
        exe = None
    try:
        import locate
        is_new = locate.edition_of(Path(remielle)) == locate.EDITION_NEW
    except Exception:  # noqa: BLE001
        is_new = False
    root = Path(remielle)
    if is_new and exe is not None:
        return [str(exe), "serve"]
    if (root / "build.zig").is_file() and not is_new and (root / "gamesv").is_dir():
        return [str(zig), "build", "serve-all"]
    if (root / "build.zig").is_file():
        print(f"[!] {remielle} 下没有可启动的服务端 exe —— 先 zig build 编译，再启动。")
        return [str(zig), "build"]
    print(f"[!] {remielle} 里没有服务端 exe 或 build.zig —— 这个目录不是可启动的服务端。")
    return [str(zig), "build"]


def main() -> int:
    ap = argparse.ArgumentParser(description="remielle 服务端控制台（窗口 + 日志双写）")
    ap.add_argument("--zig", required=True)
    ap.add_argument("--remielle", required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--wait", action="store_true",
                    help="跑完不要立刻关窗口（默认会停一下让你看完报错）")
    args = ap.parse_args()

    log_path = Path(args.log)
    log_path.parent.mkdir(parents=True, exist_ok=True)

    # 窗口标题：一眼能认出这是服务端
    try:
        import ctypes

        ctypes.windll.kernel32.SetConsoleTitleW("remielle 服务端 · 战斗结算会打在这里")
    except Exception:  # noqa: BLE001
        pass

    print("=" * 68)
    print(" remielle 服务端")
    print(f" remielle : {args.remielle}")
    print(f" 日志     : {log_path}")
    print(" 每场战斗结束会打一段 [ DMG / Daze / Anomaly / Heal / Shield ] 占比")
    print(" 关这个窗口 = 停服务端（也可以用 zzz_server.ps1 stop）")
    print("=" * 68)
    sys.stdout.flush()

    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    # 让 zig 的输出保持彩色关闭，日志文件里才不会夹一大堆 ANSI 转义
    env.setdefault("NO_COLOR", "1")

    with open(log_path, "ab") as logf:
        logf.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} start ===\n".encode("utf-8"))
        logf.flush()

        try:
            # ★★★ 2026-12-09（三）：起服务端只有一条路 —— 有 exe 就直接
            #   `<exe> serve`，没有就 `zig build`（只编译）。不再按「第几代」分支，
            #   见 build_server_cmd() 的说明。
            cmd = build_server_cmd(Path(args.zig), Path(args.remielle))
            print(" 命令     : " + " ".join(str(x) for x in cmd))
            # ★★★ 2026-12-09（三）：cwd 必须和「工坊改 zon 的那个目录」是同一个 ——
            #   cecilia 只读**工作目录**下的 cecilia.zon（src/main.zig:184-190）。
            #   以前一律 cwd=args.remielle：如果服务端平时是从 zig-out\bin 起的，
            #   存档根就落在那里（save_dir = cwd/cecilia-storage/players），
            #   而这里却拿根目录当 cwd → 读的是根目录那份 zon → 「改了不生效」。
            #   统一走 hadal.new_edition_run_dir()（按存档根反推工作目录），口径只有一份。
            _cwd = Path(args.remielle)
            try:
                import locate as _loc
                if _loc.edition_of(Path(args.remielle)) == _loc.EDITION_NEW:
                    import hadal as _hd
                    _cwd = _hd.new_edition_run_dir(Path(args.remielle))
            except Exception:  # noqa: BLE001
                _cwd = Path(args.remielle)
            print(f" 工作目录 : {_cwd}")
            sys.stdout.flush()
            proc = subprocess.Popen(
                cmd,
                cwd=str(_cwd),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,   # 合并：报告走 stderr，混在一起按顺序看
                env=env,
                bufsize=1,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except Exception as e:  # noqa: BLE001
            print(f"[!] 起不来：{e}")
            return 1

        assert proc.stdout is not None
        try:
            for line in proc.stdout:
                # 1) 打到窗口（实时可见）
                try:
                    sys.stdout.write(line)
                    sys.stdout.flush()
                except Exception:  # noqa: BLE001
                    pass
                # 2) 追加进日志（工具要读）
                try:
                    logf.write(line.encode("utf-8"))
                    logf.flush()
                except Exception:  # noqa: BLE001
                    pass
        except KeyboardInterrupt:
            print("\n[*] 收到 Ctrl+C，正在停服务端…")
            proc.terminate()
        finally:
            code = proc.wait()

        logf.write(f"=== {time.strftime('%Y-%m-%d %H:%M:%S')} exit {code} ===\n".encode("utf-8"))

    if code != 0:
        print(f"\n[!] 服务端退出码 {code}（上面是它的输出）")
        if not args.wait:
            print("    窗口 10 秒后关闭…")
            time.sleep(10)
    return code


if __name__ == "__main__":
    sys.exit(main())
