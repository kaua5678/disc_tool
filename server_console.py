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
    """决定用哪条命令起服务端。

    旧端（remielle-legacy）：`zig build serve-all`（run step，不产出 exe）。
    新端（xeon 重写版）     ：`zig-out/bin/<exe> serve`（单 exe；没编译就先 build）。

    ★★★ 2026-12-06 用户报「启动游戏怎么启动不了」的真因：
      上游改名 remielle → **cecilia**，产物也从 `remielle.exe` 变成 **`cecilia.exe`**
      （`F:\3.2\cecilia\zig-out\bin\` 里只有 cecilia.exe / cecilia.pdb）。
      这里以前**写死** `zig-out/bin/remielle.exe` → 永远 is_file()=False →
      退到 `zig build`（**没有 serve 参数，只编译不启动**）→ 20 秒后退出码 0 →
      客户端连不上服务端 → 「启动不了」。日志里只剩 `start` / `exit 0` 两行。
      → 现在按「新端可能的 exe 名」逐个找（cecilia.exe 优先，remielle.exe 兼容老装），
        一个都没有才回退 zig build，并**明确喊出来**（别再静默退化成「只编译不启动」）。
    """
    try:
        import locate
        is_new = locate.edition_of(remielle) == locate.EDITION_NEW
    except Exception:  # noqa: BLE001
        is_new = False
    if is_new:
        # ★★★ 2026-12-06：**别在这写候选列表** —— 服务端 exe 的三种布局
        #   （源码树 zig-out/bin / 整合包 exe 直接在服务端目录 / 包根散放）
        #   统一由 locate.server_exe_in() 判。以前这里只认 zig-out\bin\
        #   → 好友那种包（<包>\cecilia\cecilia.exe）永远找不到 →
        #   退化成 zig build（只编译不启动）→ 客户端连不上。
        exe = None
        try:
            import locate
            exe = locate.server_exe_in(remielle)
        except Exception:  # noqa: BLE001
            exe = None
        if exe is not None:
            return [str(exe), "serve"]
        print(f"[!] {remielle} 下没找到 cecilia.exe（找过 zig-out/bin、包根、包根/cecilia）"
              " —— 先 zig build 编译。")
        print("    （编译完还要再启动一次；这条命令只编译，不会把服务端起起来）")
        return [str(zig), "build"]
    return [str(zig), "build", "serve-all"]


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
            # ★ 2026-11-14：新端（xeon 重写版）是**单个 remielle.exe**，
            #   没有 serve-all 这个 run step；旧端才需要 `zig build serve-all`。
            #   新端直接跑 zig-out\bin\remielle.exe serve（没编译时先 zig build）。
            cmd = build_server_cmd(Path(args.zig), Path(args.remielle))
            print(" 命令     : " + " ".join(str(x) for x in cmd))
            sys.stdout.flush()
            proc = subprocess.Popen(
                cmd,
                cwd=args.remielle,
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
