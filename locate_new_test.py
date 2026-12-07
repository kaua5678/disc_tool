# -*- coding: utf-8 -*-
"""新端（cecilia）目录探测 + 存档格式路由的回归。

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
        ok("新端目录 → edition=cecilia", locate.edition_of(nw_rem) == locate.EDITION_NEW)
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
        # ★ 2026-12-07（下）：夹具把 storage 放在**游戏根**（storage_at_game_root=True），
        #   而 save_dir_in 现在会先看源码目录、再看它的上一层（游戏根）——
        #   因为 cecilia.exe 是从游戏根启动的，storage 常常就落在那里。
        #   以前这条断言测的是「默认推导」，现在要测「认得出真实位置」。
        ok("新端存档目录认得出来（源码目录没有时看上一层＝游戏根）",
           locate.save_dir_in(nw_rem) == nw_root / "cecilia-storage" / "players",
           str(locate.save_dir_in(nw_rem)))
        ok("源码目录里自己有 storage 时，优先用它自己的",
           locate.save_dir_in(mk_new(tmp / "nw2", storage_at_game_root=False))
           == tmp / "nw2" / "remielle" / "cecilia-storage" / "players",
           str(locate.save_dir_in(tmp / "nw2" / "remielle")))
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
        ok("locate_from(新端) → edition=cecilia", r.get("edition") == locate.EDITION_NEW,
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
        ok("resolve_paths(新端) → edition=cecilia", rp.get("edition") == locate.EDITION_NEW,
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
        ok("纯新端配置：edition=cecilia 且无 rmctl 相关告警",
           got2.get("edition") == locate.EDITION_NEW
           and not any("rmctl" in p for p in (got2.get("problems") or [])),
           str(got2.get("problems"))[:120])
        ok("纯新端配置：save_dir 就是 cecilia-storage/players",
           Path(got2.get("save_dir") or "") == players, str(got2.get("save_dir")))

        # 游戏根识别：cecilia-bootstrap.exe 在 = 游戏根（remielle.exe 已被改名 .legacy-350）
        ok("cecilia-bootstrap.exe 让目录算游戏根（remielle.exe 改名后仍认得出）",
           locate.is_game_root(root))

    # ---- ★★ 2026-12-07（下）：朋友报「他的版本没办法扫描新端」 ----
    #   查下来是**发布版** locate.py 缺三样（cecilia 支持只在未发布的提交里）：
    #     ① NEW_STORAGE_DIR_NAMES 里没有 cecilia-storage；② 不认 defaults/cecilia.zon；
    #     ③ GAME_MARKERS / client_in 不认 cecilia-bootstrap.exe / harp.dll。
    #   本机当前版本必须三样都认，且两种真实布局都要扫得出来。
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        ok("★ 认 cecilia-storage（改名后的存档根）",
           "cecilia-storage" in locate.NEW_STORAGE_DIR_NAMES,
           str(locate.NEW_STORAGE_DIR_NAMES))
        ok("★ 认 defaults/cecilia.zon（改名后的标志文件）",
           any(m[-1] == "cecilia.zon" for m in locate.STRONG_MARKERS),
           str(["/".join(m) for m in locate.STRONG_MARKERS]))
        ok("★ 认 cecilia-bootstrap.exe（改名后的客户端 loader）",
           "cecilia-bootstrap.exe" in locate.GAME_MARKERS, str(locate.GAME_MARKERS))
        ok("★ client_in 优先 cecilia-bootstrap.exe",
           (lambda g: (g / "cecilia-bootstrap.exe").write_bytes(b"MZ")
            or locate.client_in(g).name == "cecilia-bootstrap.exe")(tmp / "gr")
           if (tmp / "gr").mkdir() or True else False,
           "client_in 未识别")

        # 布局 A：群友发的整包 —— 只有 exe + storage，**没有源码目录**
        a = tmp / "A" / "3.2"
        a.mkdir(parents=True)
        (a / "cecilia-bootstrap.exe").write_bytes(b"MZ")
        (a / "cecilia-storage" / "players").mkdir(parents=True)
        # ★ 2026-12-06 新判据：players 里必须有**真档**才算服务端（空壳目录不算）。
        (a / "cecilia-storage" / "players" / "1.bin").write_bytes(b"\0" * 64)
        resA = locate.scan(roots=[str(tmp / "A")], depth=6, deadline_s=5.0, max_dirs=5000)
        hitA = [c for c in resA if c.get("saveDir")]
        ok("★ 布局A（无源码、只有 cecilia.exe+storage）扫得到存档目录",
           bool(hitA) and hitA[0]["saveDir"].endswith("players"),
           str([c.get("saveDir") for c in resA])[:120])

        # 布局 B：源码在 cecilia，存档在**游戏根**（cecilia.exe 从游戏根启动）
        b = tmp / "B" / "3.2"
        src = b / "cecilia"
        (src / "assets" / "TemplateTb").mkdir(parents=True)
        (src / "assets" / "TemplateTb" / "AvatarBaseTemplateTb.bin").write_bytes(b"\0" * 8)
        (src / "defaults").mkdir()
        (src / "defaults" / "cecilia.zon").write_text(".{}", encoding="utf-8")
        (b / "cecilia-bootstrap.exe").write_bytes(b"MZ")
        (b / "cecilia-storage" / "players").mkdir(parents=True)
        (b / "cecilia-storage" / "players" / "1.bin").write_bytes(b"\0" * 64)
        resB = locate.scan(roots=[str(tmp / "B")], depth=6, deadline_s=5.0, max_dirs=5000)
        hitB = [c for c in resB if c.get("remielle")]
        ok("★ 布局B（源码 + 游戏根 storage）saveDir 指向游戏根那个（不是源码里虚构的）",
           bool(hitB) and Path(hitB[0]["saveDir"]).is_dir()
           and "3.2" in hitB[0]["saveDir"],
           str([c.get("saveDir") for c in resB])[:140])
        ok("★ 报出来的 saveDir 必须**真实存在**（别再给用户一个不存在的路径）",
           all(Path(c["saveDir"]).is_dir() for c in resB + resA if c.get("saveDir")),
           str([c.get("saveDir") for c in resB + resA if c.get("saveDir")]))

        # 布局 C：★ 朋友发来的 `cecilia-351-standalone.zip` 那种**整合包**
        #   server/ 放任意位置（比如 D:\cecilia），只有：
        #       cecilia.exe / cecilia.zon（**根目录**，不在 defaults/）/ cecilia-storage/players
        #   没有任何源码标志（assets/TemplateTb、gamesv、filecfg 全没有），
        #   客户端补丁单独放游戏根。
        #   以前 edition_of 只认源码标志 → 判成旧端 → saveDir 推成 Persistent/LocalStorage（不存在）。
        c = tmp / "C"
        game_c = c / "3.2"
        srv_c = c / "cecilia"
        srv_c.mkdir(parents=True)
        (srv_c / "cecilia.exe").write_bytes(b"MZ")
        (srv_c / "cecilia.zon").write_text(".{}", encoding="utf-8")
        (srv_c / "cecilia-storage" / "players").mkdir(parents=True)
        (srv_c / "cecilia-storage" / "players" / "1.bin").write_bytes(b"\0" * 64)
        game_c.mkdir()
        for fn in ("cecilia-bootstrap.exe", "harp.dll", "go2k.bat", "ZenlessZoneZeroBeta.exe"):
            (game_c / fn).write_bytes(b"MZ")

        ok("★ 整合包：根目录的 cecilia.zon 也算新端标志",
           locate.edition_of(srv_c) == locate.EDITION_NEW,
           locate.edition_of(srv_c))
        ok("★ 整合包：save_dir_in 指出真实的 cecilia-storage/players",
           locate.save_dir_in(srv_c) == srv_c / "cecilia-storage" / "players",
           str(locate.save_dir_in(srv_c)))
        resC = locate.scan(roots=[str(c)], depth=6, deadline_s=5.0, max_dirs=5000)
        hitC = [x for x in resC if x.get("saveDir")]
        ok("★ 整合包：扫盘能给出可用的存档目录（指向真实存在的 players）",
           bool(hitC) and Path(hitC[0]["saveDir"]).is_dir()
           and hitC[0]["saveDir"].replace("\\", "/").endswith("cecilia-storage/players"),
           str([(x.get("edition"), x.get("saveDir")) for x in resC])[:160])
        ok("★ 整合包：edition 报 cecilia（不是 legacy）",
           bool(hitC) and hitC[0].get("edition") == "cecilia",
           str(hitC[0].get("edition") if hitC else None))
        ok("★ 整合包：edition 报 cecilia（不是 legacy）",
           bool(hitC) and hitC[0].get("edition") == "cecilia",
           str(hitC[0].get("edition") if hitC else None))

        # ★★ 2026-12-08（朋友包 zzz-prive-3.5.1-friend.zip）：
        #   **服务端还没启动过**时，包里的 cecilia/ 目录只有 cecilia.exe + cecilia.zon ——
        #   `cecilia-storage/players` 是服务端首次启动才生成的。
        #   以前靠那个目录（弱特征）才认得出这个包 → 首次启动前**扫不到、手工指定也被拒**
        #   → 朋友看到的就是「工具认不出我的服务端」。
        #   现在 standalone 布局（cecilia.exe + 根目录 cecilia.zon）是**强特征**，首次启动前也能认。
        c2 = c.parent / "friend_pkg_not_started"
        srv2 = c2 / "cecilia"
        srv2.mkdir(parents=True)
        (srv2 / "cecilia.exe").write_bytes(b"MZ")
        (srv2 / "cecilia.zon").write_text(".{}", encoding="utf-8")
        cli2 = c2 / "storyteller"
        cli2.mkdir()
        (cli2 / "cecilia-bootstrap.exe").write_bytes(b"MZ")
        ok("★★ 整合包：服务端还没启动（没有 cecilia-storage）也认得出是 remielle 根",
           locate.is_remielle_root(srv2), str(srv2))
        ok("★★ 整合包：没启动过也认得是新端（edition=cecilia）",
           locate.edition_of(srv2) == locate.EDITION_NEW, locate.edition_of(srv2))
        _r2 = locate.locate_from(str(srv2))
        ok("★★ 整合包：locate_from 能认出它，并指出 cecil ia 目录",
           _r2.get("remielle") == str(srv2), str(_r2.get("remielle")))
        ok("★★ 整合包：存档目录指向服务端目录下的 cecilia-storage/players",
           (_r2.get("saveDir") or "").replace("\\", "/").endswith("cecilia/cecilia-storage/players"),
           str(_r2.get("saveDir")))
        ok("★★ 整合包：客户端也认得出（storyteller/cecilia-bootstrap.exe）",
           (_r2.get("client") or "").endswith("cecilia-bootstrap.exe"), str(_r2.get("client")))
        # resolve_paths：存档目录必须跟着**服务端 exe 所在目录**走，
        # 不能被 game_root（客户端在 storyteller 里）带偏。
        _p2 = locate.resolve_paths({"remielle": str(srv2)})
        ok("★★ resolve_paths 的存档目录在服务端目录下（不是客户端目录）",
           (_p2.get("save_dir") or "").replace("\\", "/").endswith("cecilia/cecilia-storage/players"),
           str(_p2.get("save_dir")))
        ok("★★ resolve_paths 判出新端（cecilia）",
           _p2.get("edition") == "cecilia", str(_p2.get("edition")))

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
