# -*- coding: utf-8 -*-
"""新端（remielle2）目录探测 + 存档格式路由的回归。

覆盖：
  - `locate.edition_of` 能按 `assets/TemplateTb/*.bin` / `defaults/remielle.zon`
    认出**新端**，按 `assets/filecfg` / `gamesv/config.zon` 认出**旧端**，
    两边都不像时回落到 legacy（保守）
  - `locate.save_dir_in` 两代给不同目录（旧端 Persistent/LocalStorage、新端 remielle-storage/players）
  - `locate.find_new_storage` 认「remielle-storage 在游戏根」和「在 remielle 源码目录」两种布局
  - `locate_from` 接受：新端源码根 / remielle-storage\players / <uid>.bin 文件
  - `resolve_paths` 对新端**不再**把「缺 rmctl」当问题，并且给出 players 目录

跑法：python locate_new_test.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

import locate

results = []


def ok(name, cond, extra=""):
    results.append((bool(cond), name, extra))
    print(("PASS  " if cond else "FAIL  ") + name + (f" · {extra}" if extra else ""))


def mk_legacy(root: Path) -> Path:
    rem = root / "remielle"
    (rem / "zig-out" / "bin").mkdir(parents=True)
    (rem / "zig-out" / "bin" / "rmctl.exe").write_bytes(b"MZ")
    (rem / "assets" / "filecfg").mkdir(parents=True)
    (rem / "assets" / "filecfg" / "AvatarBaseTemplateTb.zon").write_text(".{}", encoding="utf-8")
    (rem / "Persistent" / "LocalStorage").mkdir(parents=True)
    (rem / "Persistent" / "LocalStorage" / "USD_666.bin").write_bytes(b"\x00")
    (root / "ZenlessZoneZeroBeta.exe").write_bytes(b"MZ")
    return rem


def mk_new(root: Path, storage_at_game_root: bool = True) -> Path:
    """新端源码根（assets/TemplateTb + defaults/remielle.zon，没有 zig-out / filecfg）。"""
    rem = root / "remielle"
    (rem / "assets" / "TemplateTb").mkdir(parents=True)
    (rem / "assets" / "TemplateTb" / "AvatarBaseTemplateTb.bin").write_bytes(b"\x00" * 8)
    (rem / "defaults").mkdir(parents=True)
    (rem / "defaults" / "remielle.zon").write_text(".{}", encoding="utf-8")
    (rem / "src").mkdir(parents=True)
    (rem / "src" / "Player").mkdir(parents=True)
    (rem / "src" / "Player" / "Storage.zig").write_text("// stub", encoding="utf-8")
    base = root if storage_at_game_root else rem
    players = base / "remielle-storage" / "players"
    players.mkdir(parents=True)
    (players / "1.bin").write_bytes(b"\x00")
    (root / "remielle.exe").write_bytes(b"MZ")
    return rem


def main() -> int:  # noqa: C901
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        lg_root = tmp / "legacy_game"
        lg_root.mkdir()
        lg_rem = mk_legacy(lg_root)
        nw_root = tmp / "new_game"
        nw_root.mkdir()
        nw_rem = mk_new(nw_root, storage_at_game_root=True)

        # ---- 1. edition_of ----
        ok("旧端目录 → edition=legacy", locate.edition_of(lg_rem) == locate.EDITION_LEGACY)
        ok("新端目录 → edition=remielle2", locate.edition_of(nw_rem) == locate.EDITION_NEW)
        empty = tmp / "empty"
        empty.mkdir()
        ok("认不出的目录 → 回落 legacy（保守）", locate.edition_of(empty) == locate.EDITION_LEGACY)

        # ---- 2. is_remielle_root 认两代 ----
        ok("is_remielle_root(旧端)", locate.is_remielle_root(lg_rem))
        ok("is_remielle_root(新端：TemplateTb + defaults/remielle.zon)",
           locate.is_remielle_root(nw_rem))
        ok("新端目录**没有** rmctl / filecfg（确认样本是对的）",
           not (nw_rem / "zig-out").exists()
           and not (nw_rem / "assets" / "filecfg").exists())

        # ---- 3. save_dir_in ----
        ok("旧端存档目录 = Persistent/LocalStorage",
           locate.save_dir_in(lg_rem) == lg_rem / "Persistent" / "LocalStorage")
        ok("新端存档目录 = remielle-storage/players",
           locate.save_dir_in(nw_rem) == nw_rem / "remielle-storage" / "players")
        ok("save_dir_in 可显式指定版本",
           locate.save_dir_in(nw_rem, locate.EDITION_LEGACY) == nw_rem / "Persistent" / "LocalStorage")

        # ---- 4. find_new_storage：两种布局 ----
        got = locate.find_new_storage(nw_rem, nw_root)
        ok("find_new_storage 认游戏根下的 remielle-storage",
           got == nw_root / "remielle-storage" / "players", str(got))
        nw2 = tmp / "new_game2"
        nw2.mkdir()
        nw_rem2 = mk_new(nw2, storage_at_game_root=False)   # storage 在源码目录里
        got2 = locate.find_new_storage(nw_rem2, nw2)
        ok("find_new_storage 认源码目录里的 remielle-storage",
           got2 == nw_rem2 / "remielle-storage" / "players", str(got2))
        ok("find_new_storage 找不到时返回 None", locate.find_new_storage(empty) is None)

        # ---- 5. locate_from：新端源码根 ----
        r = locate.locate_from(str(nw_rem))
        ok("locate_from(新端源码根) → ok", r.get("ok"), str(r.get("problems"))[:120])
        ok("locate_from(新端) → edition=remielle2", r.get("edition") == locate.EDITION_NEW,
           str(r.get("edition")))
        ok("locate_from(新端) → saveDir 指到 players",
           Path(r.get("saveDir") or "").name.lower() == "players", r.get("saveDir"))
        ok("locate_from(新端) → 不再拿「缺 rmctl」当问题",
           not any("rmctl" in p for p in (r.get("problems") or [])),
           str(r.get("problems"))[:120])

        # ---- 6. locate_from：remielle-storage/players 目录 ----
        r2 = locate.locate_from(str(nw_root / "remielle-storage" / "players"))
        ok("locate_from(players 目录) → ok 且 saveDir 就是它",
           r2.get("ok") and Path(r2.get("saveDir") or "") == nw_root / "remielle-storage" / "players")
        ok("locate_from(players 目录) → kind 标成新端", "新端" in (r2.get("kind") or ""),
           r2.get("kind"))

        # ---- 7. locate_from：<uid>.bin 文件 ----
        r3 = locate.locate_from(str(nw_root / "remielle-storage" / "players" / "1.bin"))
        ok("locate_from(<uid>.bin) → ok 且认得 players",
           r3.get("ok") and Path(r3.get("saveDir") or "").name.lower() == "players",
           str(r3.get("problems"))[:100])

        # ---- 8. 旧端不被新逻辑带偏 ----
        r4 = locate.locate_from(str(lg_rem))
        ok("旧端 locate_from → edition=legacy", r4.get("edition") == locate.EDITION_LEGACY,
           str(r4.get("edition")))
        ok("旧端 locate_from → saveDir 仍是 LocalStorage",
           Path(r4.get("saveDir") or "").name.lower() == "localstorage", r4.get("saveDir"))
        ok("旧端 locate_from → rmctl 仍被识别", bool(r4.get("rmctl")))

        # ---- 9. resolve_paths（config 指向新端） ----
        cfg = {"remielle": str(nw_rem)}
        rp = locate.resolve_paths(cfg)
        ok("resolve_paths(新端) → edition=remielle2", rp.get("edition") == locate.EDITION_NEW,
           str(rp.get("edition")))
        ok("resolve_paths(新端) → save_dir 指向 players",
           Path(rp.get("save_dir") or "").name.lower() == "players", rp.get("save_dir"))
        ok("resolve_paths(新端) → rmctl 为空（新端没有）", not rp.get("rmctl"), rp.get("rmctl"))

        # ---- 10. resolve_paths（旧端不受影响） ----
        rp2 = locate.resolve_paths({"remielle": str(lg_rem)})
        ok("resolve_paths(旧端) → edition=legacy", rp2.get("edition") == locate.EDITION_LEGACY)
        ok("resolve_paths(旧端) → save_dir 仍是 LocalStorage",
           Path(rp2.get("save_dir") or "").name.lower() == "localstorage", rp2.get("save_dir"))
        ok("resolve_paths(旧端) → rmctl 有值", bool(rp2.get("rmctl")))

        # ---- 11. SAVE_DIR 环境变量仍然最优先（两代都认） ----
        old_env = os.environ.get("SAVE_DIR")
        try:
            sandbox = tmp / "sandbox_players"
            sandbox.mkdir()
            os.environ["SAVE_DIR"] = str(sandbox)
            rp3 = locate.resolve_paths({"remielle": str(nw_rem)})
            ok("SAVE_DIR 环境变量优先于自动推导", rp3.get("save_dir") == str(sandbox),
               rp3.get("save_dir"))
        finally:
            if old_env is None:
                os.environ.pop("SAVE_DIR", None)
            else:
                os.environ["SAVE_DIR"] = old_env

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
