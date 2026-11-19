# -*- coding: utf-8 -*-
"""locate.py 回归：目录布局识别 + 扫盘预算 + 手动路径识别。

背景（2026-11 用户报的真问题）：朋友的包在 `D:\\zzz\\3.2`，工具却只认 `D:\\zzz`。
根因是旧 locate 只扫「盘符 → 命中名字的第 1 层 → 直接子目录」（最深 2 层），
而 `D:\\zzz\\3.2\\remielle` 在第 3 层；而且它从不检查候选目录下的 remielle 子目录。

本测试用**临时目录**造出各种布局（不碰真实磁盘），断言：
  1. 3 层深（zzz\\3.2\\remielle）能被扫到
  2. 4~5 层深也能（有预算的广度搜索）
  3. 游戏根（exe 层）能被认出来，remielle 在它下面也能带出来
  4. locate_from 接受：游戏根 / remielle / rmctl.exe / 存档目录 / 游戏根的上一层
  5. 不存在 / 空 / 乱七八糟的路径给出明确 problems，不抛异常
  6. 扫盘有预算（depth / max_dirs）不会无限跑

用法：python locate_test.py
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, OSError):
    pass

import locate  # noqa: E402

results: list[tuple[str, bool, str]] = []


def ok(name: str, cond: bool, extra: str = "") -> None:
    results.append((name, bool(cond), extra))


def mk_remielle(root: Path, *, rmctl: bool = True, save: bool = True) -> Path:
    """造一个像 remielle 的目录。"""
    root.mkdir(parents=True, exist_ok=True)
    (root / "assets" / "filecfg").mkdir(parents=True, exist_ok=True)
    (root / "assets" / "filecfg" / "AvatarBaseTemplateTb.zon").write_text("x", encoding="utf-8")
    (root / "gamesv").mkdir(parents=True, exist_ok=True)
    (root / "gamesv" / "config.zon").write_text("x", encoding="utf-8")
    if rmctl:
        (root / "zig-out" / "bin").mkdir(parents=True, exist_ok=True)
        (root / "zig-out" / "bin" / "rmctl.exe").write_bytes(b"MZ")
    if save:
        (root / "Persistent" / "LocalStorage").mkdir(parents=True, exist_ok=True)
    return root


def mk_game(root: Path, *, loader: bool = True) -> Path:
    """造一个像游戏根的目录。"""
    root.mkdir(parents=True, exist_ok=True)
    (root / "version_info").write_text("CNBetaWin3.4.1", encoding="utf-8")
    (root / "ZenlessZoneZeroBeta_Data").mkdir(parents=True, exist_ok=True)
    if loader:
        (root / "remielle.exe").write_bytes(b"MZ")
    return root


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="locate_test_"))
    try:
        # ---- 布局 A：D:\zzz\3.2\remielle（用户朋友那种，3 层）----
        zzz = tmp / "zzz"
        g32 = mk_game(zzz / "3.2")
        rem32 = mk_remielle(g32 / "remielle")
        cands = locate.scan(roots=[str(tmp)], deadline_s=10)
        got = [c for c in cands if str(c.get("remielle", "")).lower() == str(rem32).lower()]
        ok("3 层深布局 zzz\\3.2\\remielle 能被扫到", bool(got),
           f"扫到 {[c.get('remielle') for c in cands]}")
        if got:
            ok("带上了游戏根 3.2", got[0].get("gameRoot", "").lower() == str(g32).lower(),
               got[0].get("gameRoot", ""))
            ok("认出了客户端 remielle.exe", "remielle.exe" in (got[0].get("client") or "").lower(),
               got[0].get("client") or "(无)")
            ok("rmctl / 存档目录都在", bool(got[0].get("rmctl")) and bool(got[0].get("saveDir")))

        # ---- 布局 B：再深两层（games\zzz\3.4.1\src\remielle）----
        deep = mk_game(tmp / "games" / "zzz" / "3.4.1")
        rem_deep = mk_remielle(deep / "src" / "remielle")
        cands = locate.scan(roots=[str(tmp)], deadline_s=10)
        got_deep = [c for c in cands if str(c.get("remielle", "")).lower() == str(rem_deep).lower()]
        ok("5 层深布局也能扫到", bool(got_deep),
           f"扫到 {len(cands)} 个候选")

        # ---- 布局 C：remielle 单独放（没有游戏根）----
        solo = mk_remielle(tmp / "srv" / "remielle-src")
        cands = locate.scan(roots=[str(tmp)], deadline_s=10)
        ok("没有游戏根时仍然认 remielle",
           any(str(c.get("remielle", "")).lower() == str(solo).lower() for c in cands))

        # ---- 假阳性：客户端数据目录不能被当成 remielle ----
        fake_data = mk_game(tmp / "zzz3" / "3.3") / "ZenlessZoneZeroBeta_Data"
        (fake_data / "Persistent" / "LocalStorage").mkdir(parents=True, exist_ok=True)
        (fake_data / "il2cpp_data").mkdir(parents=True, exist_ok=True)
        ok("客户端数据目录（*_Data，含 Persistent/LocalStorage）不被当成 remielle",
           locate.is_remielle_root(fake_data) is False)
        r = locate.locate_from(str(tmp / "zzz3"))
        ok("扫到 *游戏*_Data 时仍认对真正的游戏根",
           r.get("gameRoot", "").lower() == str(tmp / "zzz3" / "3.3").lower(),
           str(r.get("gameRoot")))

        # ---- 布局 D：remielle 在 zzz 下，客户端在 zzz\3.2（版本目录）----
        # 也就是「朋友说包在 D:\zzz\3.2，而 remielle 在 D:\zzz\remielle」那种
        zzz2 = tmp / "zzz2"
        rem_sib = mk_remielle(zzz2 / "remielle")
        game_sib = mk_game(zzz2 / "3.2")
        r = locate.locate_from(str(rem_sib))
        ok("remielle 的同级版本目录（zzz\\3.2）被认成游戏根",
           r.get("gameRoot", "").lower() == str(game_sib).lower(), str(r.get("gameRoot")))
        ok("同级版本目录里能找到客户端 exe",
           "remielle.exe" in (r.get("client") or "").lower(), str(r.get("client")))

        # ---- locate_from：各种粘贴形式 ----
        r = locate.locate_from(str(g32))
        ok("locate_from(游戏根) → 认出 remielle",
           r.get("remielle", "").lower() == str(rem32).lower(), str(r.get("problems")))
        ok("locate_from(游戏根) 认出了客户端",
           "remielle.exe" in (r.get("client") or "").lower())

        r = locate.locate_from(str(rem32))
        ok("locate_from(remielle) → kind=remielle 且有 rmctl",
           r.get("kind") == "remielle" and bool(r.get("rmctl")), r.get("kind", ""))

        r = locate.locate_from(str(rem32 / "zig-out" / "bin" / "rmctl.exe"))
        ok("locate_from(rmctl.exe) → 反推出 remielle",
           r.get("remielle", "").lower() == str(rem32).lower())

        r = locate.locate_from(str(rem32 / "Persistent" / "LocalStorage"))
        ok("locate_from(存档目录) → 认出来",
           r.get("ok") and r.get("saveDir", "").lower() == str(rem32 / "Persistent" / "LocalStorage").lower(),
           str(r.get("problems")))

        # 用户最容易踩的：粘的是「游戏根的上一层」
        r = locate.locate_from(str(zzz))
        ok("locate_from(上一层 zzz) → 往下找到 3.2 里的 remielle",
           r.get("remielle", "").lower() == str(rem32).lower(),
           f"candidates={[c.get('remielle') for c in r.get('candidates') or []]}")
        ok("上一层识别时把候选列出来（UI 可让用户选）",
           bool(r.get("candidates")))

        # ---- 坏路径不能抛异常 ----
        r = locate.locate_from("")
        ok("空路径 → ok=False + 有说明", (not r.get("ok")) and bool(r.get("problems")))
        r = locate.locate_from(r"Z:\definitely\not\here_12345")
        ok("不存在的盘 → ok=False + 有说明", (not r.get("ok")) and bool(r.get("problems")))
        empty = tmp / "empty_dir"
        empty.mkdir(exist_ok=True)
        r = locate.locate_from(str(empty))
        ok("普通目录（没 remielle）→ ok=False 但不崩", isinstance(r, dict) and not r.get("ok"),
           str(r.get("problems"))[:120])
        r = locate.locate_from(str(rem32 / "assets" / "filecfg" / "AvatarBaseTemplateTb.zon"))
        ok("不认识的文件 → 明确报错不崩", (not r.get("ok")) and bool(r.get("problems")))

        # ---- 启动器注册表线索（只读、best-effort，不能崩也不能返回别的游戏）----
        hints = locate.launcher_hints()
        ok("launcher_hints 不崩且返回 list", isinstance(hints, list), str(hints)[:80])
        ok("不会把原神/星铁的安装路径当成绝区零线索",
           all("genshin" not in h.lower() and "star rail" not in h.lower() for h in hints), str(hints)[:120])

        # ---- 扫盘预算生效（别把全盘扫成卡死）----
        many = tmp / "many"
        for i in range(60):
            (many / f"d{i}" / "sub").mkdir(parents=True, exist_ok=True)
        t0 = __import__("time").monotonic()
        locate.scan(roots=[str(many)], depth=2, deadline_s=0.05, max_dirs=40)
        dt = __import__("time").monotonic() - t0
        ok("扫盘预算生效（max_dirs / deadline 不超时太多）", dt < 3.0, f"{dt:.2f}s")

        # ---- resolve_paths：config 里配坏的路径不能把好探测挡掉 ----
        cfg = {"remielle": str(tmp / "nope" / "remielle")}
        rp = locate.resolve_paths(cfg)
        ok("config 配了不存在的路径 → 回落到探测/不报错",
           isinstance(rp, dict) and "remielle" in rp)
        ok("config 坏路径会给出 problems（前端能提示）",
           any("config" in p for p in (rp.get("problems") or [])), str(rp.get("problems"))[:120])

        # 显式 game_root（remielle 在别的盘，游戏在另一个目录）
        cfg = {"remielle": str(solo), "game_root": str(g32)}
        rp = locate.resolve_paths(cfg)
        ok("config 的 game_root 被采信", rp.get("game_root", "").lower() == str(g32).lower(),
           rp.get("game_root", ""))
        ok("game_root 里能找到客户端", "remielle.exe" in (rp.get("client") or "").lower())

    finally:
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
