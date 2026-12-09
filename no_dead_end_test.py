# -*- coding: utf-8 -*-
"""「别再走进死胡同」回归（2026-12-09（三）用户拍板）。

用户原话：
    咋还有旧端分支啊，你告诉我分支的意义是什么，
    你没有兜底也没有适配，为什么要走进死胡同美其名曰备选方案？

这条规矩落到代码上是三件事，本测试逐条钉死：

  ① **判端只能决定「怎么理解数据」，不能决定「做不做这件事」**
     旧实现：if detect_edition(root) != cecilia: return restart_server_legacy(root)，
     而那条 legacy 分支只会 `zig build serve-all` —— cecilia 的 build.zig 里没有这个
     step，走进去必然失败，还报不出人话。重启 / 起服务端 / 判活着 现在都不判端。

  ② **每一条路都必须真的能走通（有兜底）**
     exe 找不到 → 编译一次再找；编不了 → 明确说「指到 exe 所在目录」。
     不许出现「返回一句 detail 让用户自己去猜」。

  ③ **不许有只写了一半的备选方案**
     没有 restart_server_legacy / restart_server_new_edition 这种平行函数，
     没有 `zig build serve-all` 这种只对某一代成立的命令。

跑法：python no_dead_end_test.py
"""
from __future__ import annotations

import ast
import inspect
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

results: list[tuple[bool, str, str]] = []


def ok(name: str, cond: bool, extra: str = "") -> None:
    results.append((bool(cond), name, extra))
    print(("PASS  " if cond else "FAIL  ") + name + (f" · {extra}" if extra else ""))


def _body(fn) -> str:
    """函数体（去掉 docstring —— 注释里讲历史不算数）。"""
    src = inspect.getsource(fn)
    if '"""' in src:
        return src.split('"""')[-1]
    return src


def main() -> int:
    import launch
    import remielle_patch as rp
    import server_console as sc

    # ---------------- ① 重启：一条路 ----------------
    rs = _body(rp.restart_server)
    ok("★ 重启不判端（函数体里没有 detect_edition / EDITION_NEW）",
       "detect_edition" not in rs and "EDITION_NEW" not in rs)
    ok("★ 重启里没有 serve-all（cecilia 的 build.zig 根本没这个 step）",
       "serve-all" not in rs)
    ok("★ 重启没有平行分叉（restart_server_legacy / *_new_edition 都不存在）",
       not hasattr(rp, "restart_server_legacy")
       and not hasattr(rp, "restart_server_new_edition"))
    ok("★ 重启按**事实**找 exe（_ensure_server_exe），不按代次挑产物",
       "_ensure_server_exe(" in rs)

    # ---------------- ② exe 兜底：真能编一次 ----------------
    en = _body(rp._ensure_server_exe)
    ok("★ 找不到 exe 时真的会 zig build（不是丢一句报错给用户）",
       '"build"' in en and "build.zig" in en, "see _ensure_server_exe")
    ok("★ 编完会重新找一遍（不是编完就结束）",
       en.count("server_exe_in") >= 2, "see _ensure_server_exe")
    ok("★ 连 build.zig 都没有时说清该怎么改（指到 exe 所在目录）",
       "路径" in en and "cecilia.exe" in en)

    # ---------------- ③ 起服务端：命令只有一种 ----------------
    bsc = _body(sc.build_server_cmd)
    ok("★★ server_console 里没有 serve-all 分支",
       "serve-all" not in bsc, "see build_server_cmd")
    ok("★ server_console 也不再判端（不 import locate.edition_of 去挑命令）",
       "edition_of" not in bsc, "see build_server_cmd")

    # ---------------- ④ 判活着：只有一份实现、只看 TCP ----------------
    sr = _body(launch.server_running)
    ok("★ server_running 不按端分支（没有 UDP / 15810 那条老路）",
       "port_open_udp" not in sr and "EDITION_NEW" not in sr, "see server_running")
    ok("★ server_running 委托给 server_ready()（判据只有一份）",
       "server_ready()" in sr)
    ok("★ server_ready 只看 TCP 那两个端口",
       "port_open_tcp" in _body(launch.server_ready)
       and tuple(launch.READY_TCP_PORTS) == (20501, 12401),
       str(launch.READY_TCP_PORTS))
    ok("★ 旧的 ports_for(edition) 已经删掉（不许「先判端再挑端口」）",
       not hasattr(launch, "ports_for"))
    ok("★ remielle_patch 的就绪判断也只是转发（不再自己循环端口）",
       "server_ready" in _body(rp._server_port_open))

    # ---------------- ⑤ launch.start_server 等就绪也不按端 ----------------
    ss = _body(launch.start_server)
    ok("★ launch.start_server 等就绪用 server_ready()（不再按端挑端口）",
       "server_ready()" in ss and "ports_for" not in ss
       and "NEW_UDP_PORTS" not in ss)
    ok("★ launch.py 里没有「新端一套端口 / 旧端一套端口」的常量了",
       not hasattr(launch, "NEW_UDP_PORTS") and not hasattr(launch, "UDP_PORTS")
       and not hasattr(launch, "TCP_PORTS"))

    # ---------------- ⑥ zig 版本：读属性，不按端猜 ----------------
    zv = _body(launch.zig_version_for)
    ok("★ zig 版本读 build.zig.zon，不再「判成旧端就硬返回 0.16.0」",
       "minimum_zig_version" in zv and "EDITION_NEW" not in zv, "see zig_version_for")

    # ---------------- ⑦ 静态扫描：全仓库不许再真的跑 serve-all ----------------
    offenders = []
    for py in ROOT.glob("*.py"):
        # 测试文件里「断言这个串不存在」是合法的；本文件自己也算测试。
        if py.name.endswith("_test.py"):
            continue
        try:
            tree = ast.parse(py.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            # 只看**字符串常量**：注释 / docstring 里讲历史可以留着
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                v = node.value
                if v == "serve-all" or v.endswith("serve-all"):
                    offenders.append(f"{py.name}:{node.lineno}")
    ok("★★ 全仓库没有一个地方会真的去跑 zig build serve-all",
       not offenders, str(offenders))

    # ---------------- ⑧ 端判定只留给「怎么理解数据」 ----------------
    bad = []
    for name in ("restart_server", "start_server", "build_server_cmd", "zig_version_for"):
        mod = rp if hasattr(rp, name) else (sc if hasattr(sc, name) else launch)
        fn = getattr(mod, name, None)
        if fn is None:
            continue
        body = _body(fn)
        if "edition_of(" in body or "detect_edition(" in body:
            bad.append(name)
    ok("★★ 重启 / 起服务端 / 挑命令 / 挑 zig 都不再用判端做开关",
       not bad, str(bad))

    bad_n = 0
    for c, n, e in results:
        if not c:
            bad_n += 1
            print("  FAIL:", n, e)
    print()
    print(f"{len(results) - bad_n}/{len(results)} 通过")
    return 1 if bad_n else 0


if __name__ == "__main__":
    sys.exit(main())
