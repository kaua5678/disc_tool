# -*- coding: utf-8 -*-
"""新端（remielle2）目录探测 + 存档格式路由的回归。

覆盖：
  - `locate.edition_of` 能按 `assets/TemplateTb/*.bin` / `defaults/remielle.zon`
    认出**新端**，按 `assets/filecfg` / `gamesv/config.zon` 认出**旧端**，
    两边都不像时回落到 legacy（保守）
  - `locate.save_dir_in` 两代给不同目录（旧端 Persistent/LocalStorage、新端 cecilia-storage/players）
  - `locate.find_new_storage` 认「cecilia-storage 在游戏根」和「在源码目录」两种布局，并兼容老名字
  - `locate_from` 接受：新端源码根 / cecilia-storage\players / <uid>.bin 文件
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


def mk_new(root: Path, storage_at_game_root: bool = True,
           storage_name: str = "cecilia-storage") -> Path:
    """新端源码根（assets/TemplateTb + defaults/cecilia.zon，没有 zig-out / filecfg）。

    ★ 2026-11-29 上游改名：defaults/remielle.zon -> defaults/cecilia.zon，
      存档根 remielle-storage -> cecilia-storage。两种都要能认出（老装还在用旧名）。
    """
    rem = root / "remielle"
    (rem / "assets" / "TemplateTb").mkdir(parents=True)
    (rem / "assets" / "TemplateTb" / "AvatarBaseTemplateTb.bin").write_bytes(b"\x00" * 8)
    (rem / "defaults").mkdir(parents=True)
    (rem / "defaults" / "cecilia.zon").write_text(".{}", encoding="utf-8")
    (rem / "src").mkdir(parents=True)
    (rem / "src" / "Player").mkdir(parents=True)
    (rem / "src" / "Player" / "Storage.zig").write_text("// stub", encoding="utf-8")
    base = root if storage_at_game_root else rem
    players = base / storage_name / "players"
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
        ok("is_remielle_root(新端：TemplateTb + defaults/cecilia.zon)",
           locate.is_remielle_root(nw_rem))
        ok("新端目录**没有** rmctl / filecfg（确认样本是对的）",
           not (nw_rem / "zig-out").exists()
           and not (nw_rem / "assets" / "filecfg").exists())

        # ---- 3. save_dir_in ----
        ok("旧端存档目录 = Persistent/LocalStorage",
           locate.save_dir_in(lg_rem) == lg_rem / "Persistent" / "LocalStorage")
        ok("新端存档目录 = cecilia-storage/players（改名后的默认）",
           locate.save_dir_in(nw_rem) == nw_rem / "cecilia-storage" / "players",
           str(locate.save_dir_in(nw_rem)))
        ok("save_dir_in 可显式指定版本",
           locate.save_dir_in(nw_rem, locate.EDITION_LEGACY) == nw_rem / "Persistent" / "LocalStorage")

        # ---- 4. find_new_storage：两种布局 ----
        got = locate.find_new_storage(nw_rem, nw_root)
        ok("find_new_storage 认游戏根下的 cecilia-storage",
           got == nw_root / "cecilia-storage" / "players", str(got))
        nw2 = tmp / "new_game2"
        nw2.mkdir()
        nw_rem2 = mk_new(nw2, storage_at_game_root=False)   # storage 在源码目录里
        got2 = locate.find_new_storage(nw_rem2, nw2)
        ok("find_new_storage 认源码目录里的 cecilia-storage",
           got2 == nw_rem2 / "cecilia-storage" / "players", str(got2))
        # ★ 老的新端装还在用 remielle-storage 这个名字，必须继续认
        nw3 = tmp / "new_game3"
        nw3.mkdir()
        nw_rem3 = mk_new(nw3, storage_at_game_root=True, storage_name="remielle-storage")
        got3 = locate.find_new_storage(nw_rem3, nw3)
        ok("find_new_storage 仍然认老名字 remielle-storage",
           got3 == nw3 / "remielle-storage" / "players", str(got3))
        ok("edition_of 认老名字的 defaults/remielle.zon",
           locate.edition_of(nw_rem3) == locate.EDITION_NEW)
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

        # ---- 6. locate_from：cecilia-storage/players 目录 ----
        r2 = locate.locate_from(str(nw_root / "cecilia-storage" / "players"))
        ok("locate_from(players 目录) → ok 且 saveDir 就是它",
           r2.get("ok") and Path(r2.get("saveDir") or "") == nw_root / "cecilia-storage" / "players")
        ok("locate_from(players 目录) → kind 标成新端", "新端" in (r2.get("kind") or ""),
           r2.get("kind"))

        # ---- 7. locate_from：<uid>.bin 文件 ----
        r3 = locate.locate_from(str(nw_root / "cecilia-storage" / "players" / "1.bin"))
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

    # ---- 9. 两代同时装着（新端改名 cecilia 后的真实布局）----
    #   ★ 2026-12-06 本机实测：F:\\3.2 下面同时有 remielle（旧端源码，留着查旧档）
    #     和 cecilia（新端，实际在跑）。config 的 remielle 还指着旧端时，
    #     如果只看它会判成 legacy，然后按 protobuf 去读 cecilia 的 v15 → 必炸。
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "ZenlessZoneZeroBeta.exe").write_bytes(b"MZ")
        (root / "cecilia-bootstrap.exe").write_bytes(b"MZ")
        # 旧端（有 gamesv + filecfg）
        lg = root / "remielle"
        (lg / "assets" / "filecfg").mkdir(parents=True)
        (lg / "assets" / "filecfg" / "AvatarBaseTemplateTb.zon").write_text("", encoding="utf-8")
        (lg / "gamesv").mkdir()
        # 新端 cecilia
        nw = root / "cecilia"
        (nw / "assets" / "TemplateTb").mkdir(parents=True)
        (nw / "assets" / "TemplateTb" / "AvatarBaseTemplateTb.bin").write_bytes(b"\x00" * 8)
        (nw / "defaults").mkdir()
        (nw / "defaults" / "cecilia.zon").write_text(".{}", encoding="utf-8")
        players = root / "cecilia-storage" / "players"
        players.mkdir(parents=True)
        (players / "1.bin").write_bytes(b"\x00" * 4)

        ok("两代同装：edition_of(cecilia) = remielle2",
           locate.edition_of(nw) == locate.EDITION_NEW)
        ok("两代同装：edition_of(remielle) = legacy",
           locate.edition_of(lg) == locate.EDITION_LEGACY)
        ok("edition_of_save_dir(players) = remielle2",
           locate.edition_of_save_dir(players) == locate.EDITION_NEW)
        legacy_dir = lg / "Persistent" / "LocalStorage"
        legacy_dir.mkdir(parents=True)
        (legacy_dir / "USD_1.bin").write_bytes(b"\x00")
        ok("edition_of_save_dir(LocalStorage) = legacy",
           locate.edition_of_save_dir(legacy_dir) == locate.EDITION_LEGACY)
        ok("edition_of_save_dir(空字符串) = 空", locate.edition_of_save_dir("") == "")

        # ★ 核心：remielle 指旧端 + save_dir 指新端 → 必须以 save_dir 为准
        cfg = {"remielle": str(lg), "game_root": str(root),
               "save_dir": str(players), "cecilia": str(nw)}
        got = locate.resolve_paths(cfg)
        ok("★ 混搭配置：edition 按 save_dir 定成 remielle2（不是被 remielle 拖成 legacy）",
           got.get("edition") == locate.EDITION_NEW, str(got.get("edition")))
        ok("★ 混搭配置：remielle 自动切到 cecilia 根",
           Path(got.get("remielle") or "") == nw, str(got.get("remielle")))
        ok("混搭配置：新端没有 rmctl（别把旧端的 rmctl 塞过来）",
           not got.get("rmctl"), str(got.get("rmctl")))
        ok("混搭配置：有说明问题的 notes/problems（如实告诉用户做了切换）",
           any("cecilia" in p for p in (got.get("problems") or [])),
           str(got.get("problems"))[:120])

        # 反过来：remielle 就是新端 → 一切正常，没有多余告警
        cfg2 = {"remielle": str(nw), "game_root": str(root), "save_dir": str(players)}
        got2 = locate.resolve_paths(cfg2)
        ok("纯新端配置：edition=remielle2 且无 rmctl 相关告警",
           got2.get("edition") == locate.EDITION_NEW
           and not any("rmctl" in p for p in (got2.get("problems") or [])),
           str(got2.get("problems"))[:120])
        ok("纯新端配置：save_dir 就是 cecilia-storage/players",
           Path(got2.get("save_dir") or "") == players, str(got2.get("save_dir")))

        # 游戏根识别：cecilia-bootstrap.exe 在 = 游戏根（remielle.exe 已被改名 .legacy-350）
        ok("cecilia-bootstrap.exe 让目录算游戏根（remielle.exe 改名后仍认得出）",
           locate.is_game_root(root))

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
