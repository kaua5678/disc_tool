# -*- coding: utf-8 -*-
"""remielle_patch.py 回归：给 remielle 打「结算 pb 落盘」补丁。

为什么这么测：这个补丁要改**别人机器上的服务端源码**，打歪一次朋友就编译不过。
所以每一条都在**临时副本**上跑（从 git HEAD 导出干净源码），不碰真实仓库。

覆盖（都是真踩过的坑）：
  1. 干净副本 → status 说「还没打」→ apply → status 说「已打」
  2. 幂等：再打一次 must be `already`，不改任何字节
  3. dry 模式不写文件
  4. **打完能编译**（最关键；之前踩过 3 个编译错误）
  5. 只删 endBattle 里的 `_ = message;`，不能误删 getHollowData 的
  6. player.zig 的 **4 处** Frame 都要补 `.io`（只补第一处会 "missing struct field"）
  7. revert 能完整还原，且还原后和 HEAD 逐字节一致
  8. 源码不是 UTF-8 / 缺文件 → 报错且**一个字节都不写**

用法：python remielle_patch_test.py
      （需要本机能找到 remielle 源码 + git + zig；缺 zig 时跳过编译那条）
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, OSError):
    pass

import remielle_patch as rp  # noqa: E402

results: list[tuple[str, bool, str]] = []
_FULL_TARGETS: list = []      # rp.TARGETS 的原始副本（6.6 那条会临时改它）


def ok(name: str, cond: bool, extra: str = "") -> None:
    results.append((name, bool(cond), extra))


PATCHED_FILES = [
    "build.zig",
    "gamesv/src/Server.zig",
    "gamesv/src/app.zig",
    "gamesv/src/control/calendar.zig",
    "gamesv/src/control/player.zig",
    "gamesv/src/messaging/handlers.zig",
    "gamesv/src/messaging/handlers/quest.zig",
]


def legacy_root() -> Path | None:
    """**旧端**源码根（remielle-legacy）。

    ★ 别用 legacy_root()：它走 locate.resolve_paths，而那套逻辑会
    「按 save_dir 定版」—— 本机 save_dir 指向 cecilia-storage/players 时，
    它返回的是 **cecilia**（新端），新端没有 gamesv/ → 补丁测试整个没法跑。
    本测试是**旧端专属**的（补丁机制只在旧端有），所以要显式找旧端。
    """
    import json

    cfg_path = rp.Path(__file__).resolve().parent / "config.json"
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    except Exception:  # noqa: BLE001
        cfg = {}
    cands = []
    for key in ("remielle", "cecilia"):
        v = str(cfg.get(key) or "").strip()
        if v:
            cands.append(rp.Path(v))
    for c in cands:
        if (c / "gamesv" / "src" / "logic" / "Calendar.zig").is_file():
            return c
    # 兜底：在 config 指的目录旁边找兄弟目录
    for c in cands:
        for sib in (c.parent / "remielle", c.parent / "cecilia"):
            if (sib / "gamesv" / "src" / "logic" / "Calendar.zig").is_file():
                return sib
    return None


def make_clean_copy(dest: Path) -> Path:
    """从 git HEAD 导出干净源码（模拟「朋友那份没打过补丁的 remielle」）。"""
    src = legacy_root()
    if not src:
        raise RuntimeError("本机找不到**旧端** remielle 源码树")
    # 先整树复制（要 assets / build.zig 等），再把这 6 个文件覆盖回 HEAD 版本
    subprocess.run(
        ["robocopy", str(src), str(dest), "/E", "/XD", ".git", ".zig-cache",
         "zig-out", ".direnv", "/NFL", "/NDL", "/NJH", "/NJS", "/NC", "/NS", "/NP"],
        capture_output=True,
    )
    for f in PATCHED_FILES:
        r = subprocess.run(["git", "-C", str(src), "show", f"HEAD:{f}"], capture_output=True)
        if r.returncode != 0:
            raise RuntimeError(f"git show HEAD:{f} 失败")
        (dest / f).parent.mkdir(parents=True, exist_ok=True)
        (dest / f).write_bytes(r.stdout)
    return dest


def main() -> int:
    src = legacy_root()
    if not src:
        print("本机找不到旧端 remielle，跳过")
        return 0
    tmp = Path(tempfile.mkdtemp(prefix="rp_test_"))
    work = tmp / "remielle"
    # 6.6 那条要临时改 rp.TARGETS 模拟老版本，先留一份完整清单回头还原
    global _FULL_TARGETS
    _FULL_TARGETS = list(rp.TARGETS)
    try:
        make_clean_copy(work)

        # ---- 1) 初始状态 ----
        st = rp.status(work)
        ok("干净副本识别为「还没打补丁」", st["ok"] and not st["patched"], st.get("detail", ""))
        q = work / "gamesv/src/messaging/handlers/quest.zig"
        before_bytes = q.read_bytes()
        ok("干净副本里没有 saveBattleLog", "saveBattleLog" not in before_bytes.decode("utf-8"))

        # ---- 2) dry 不写文件 ----
        d = rp.apply(work, dry=True)
        ok("dry 模式成功且列出 7 个文件", d["ok"] and len(d.get("changed") or []) == 7,
           str(d.get("changed")))
        ok("dry 模式一个字节都没写", q.read_bytes() == before_bytes)

        # ---- 3) 真打 ----
        r = rp.apply(work)
        ok("apply 成功", r["ok"] and not r.get("error"), str(r.get("error")))
        ok("改了 7 个文件（含 build.zig）",
           len(r.get("changed") or []) == 7 and "build.zig" in (r.get("changed") or []),
           str(r.get("changed")))
        ok("生成了源码备份目录", bool(r.get("backup")) and Path(r["backup"]).is_dir(), str(r.get("backup")))
        after = q.read_text(encoding="utf-8")
        ok("quest.zig 里有 saveBattleLog", "saveBattleLog" in after)

        # ---- 4) 关键：别误删**别人**的 `_ = message;` ----
        #   ★ 2026-11-28 改口径：上游 2026-11-08 起 endBattle 已经在读 message
        #     （签名多了 changes 参数），**本来就没有** `_ = message;` 这行。
        #     所以「打完后剩 2 个」只对老版本成立；现在的正确断言是
        #     「打完补丁后，其它函数里的 `_ = message;` 一个都没少」。
        before_discards = before_bytes.decode("utf-8").count("_ = message;")
        n_discard = after.count("_ = message;")
        endb_before = before_bytes.decode("utf-8")
        _i = endb_before.find("pub fn endBattle")
        _j = endb_before.find("\n}\n", _i)
        had_in_endbattle = "_ = message;" in endb_before[_i:_j]
        expect = before_discards - (1 if had_in_endbattle else 0)
        ok(f"只删掉了 endBattle 里那处 `_ = message;`（{before_discards} → {expect}）",
           n_discard == expect,
           f"打完剩 {n_discard}（上游 endBattle 里" + ("有" if had_in_endbattle else "没有") + "这行）")
        # getHollowData 的那处必须还在
        gh = after.find("pub fn getHollowData")
        gh_end = after.find("pub fn getArchiveData")
        ok("getHollowData 的 `_ = message;` 没被误删",
           gh > 0 and "_ = message;" in after[gh:gh_end],
           "getHollowData 段里找不到 _ = message;")

        # ---- 5) player.zig 的 4 处 Frame 都要有 .io ----
        pl = (work / "gamesv/src/control/player.zig").read_text(encoding="utf-8")
        ok("player.zig 每处 Frame 都补了 .io", pl.count(".io = context.io,") == pl.count("Frame = .{"),
           f".io={pl.count('.io = context.io,')} / Frame={pl.count('Frame = .{')}")
        n_frame = pl.count("Frame = .{")
        ok("player.zig 的 Frame 全部补到（HEAD 是 3 处，用户改过可能更多）", n_frame >= 3, f"{n_frame} 处")

        # ---- 6) 幂等 ----
        saved = {f: (work / f).read_bytes() for f in PATCHED_FILES}
        r2 = rp.apply(work)
        ok("重复打补丁返回 already", r2["ok"] and r2.get("already") is True)
        ok("重复打补丁不改任何文件",
           all((work / f).read_bytes() == saved[f] for f in PATCHED_FILES))

        # ---- 6.5) build.zig 必须补上 installArtifact(rmctl) ----
        # 上游没有这一行 → 干净 clone 编译不出 rmctl.exe → 「危局期数」永远报没找到
        bz = (work / "build.zig").read_text(encoding="utf-8")
        ok("build.zig 补上了 installArtifact(rmctl)", "installArtifact(rmctl)" in bz)

        # ---- 6.6) ★ 老版本补丁用户点「一键修复」必须真能补上 build.zig ----
        #   2026-11-14 真 bug：v2026.11.6~11.12 的 TARGETS 只有 6 个文件（不含 build.zig），
        #   那批用户的 quest.zig 已有 saveBattleLog 标记 → 旧的 apply() 开头一句
        #   `if MARKER in quest.zig: return already` 直接短路，build.zig 一个字节都没补，
        #   于是 zig build 依旧不产出 rmctl.exe —— 这正是「还是没找到 rmctl」的那批人。
        #   这里精确复刻那个状态：先按老 TARGETS（6 个文件）打一遍，再用当前 TARGETS 打。
        old = tmp / "oldpatch"
        make_clean_copy(old)
        rp.TARGETS = [t for t in rp.TARGETS if t[0] != "build.zig"]
        r_old = rp.apply(old)
        rp.TARGETS = _FULL_TARGETS
        ok("（前置）老版本补丁状态：quest.zig 有标记、build.zig 没有 installArtifact(rmctl)",
           "saveBattleLog" in (old / "gamesv/src/messaging/handlers/quest.zig").read_text(encoding="utf-8")
           and "installArtifact(rmctl)" not in (old / "build.zig").read_text(encoding="utf-8"),
           str(r_old.get("changed")))
        r_fix = rp.apply(old)
        ok("老补丁用户再点一次 → 不是 already 短路，真的补了 build.zig",
           r_fix["ok"] and not r_fix.get("already")
           and "build.zig" in (r_fix.get("changed") or []),
           str(r_fix.get("changed")))
        ok("老补丁用户修完 build.zig 里就有 installArtifact(rmctl) 了",
           "installArtifact(rmctl)" in (old / "build.zig").read_text(encoding="utf-8"))
        ok("老补丁用户修完后 quest.zig 没被重复插一遍（幂等）",
           (old / "gamesv/src/messaging/handlers/quest.zig").read_text(encoding="utf-8").count(
               "fn saveBattleLog(") == 1)
        r_fix2 = rp.apply(old)
        ok("修完之后再点就是 already（不重复写盘）", r_fix2["ok"] and r_fix2.get("already") is True)

        # ---- 7) 能编译（最关键）----
        zig = rp.find_zig(work)
        if zig:
            b = rp.build(work, timeout=900)
            ok("打完补丁能 zig build 通过", b["ok"],
               "OK" if b["ok"] else (b["output"] or "")[-400:])
            ok("编译真的产出了 rmctl.exe", (work / "zig-out/bin/rmctl.exe").is_file())
        else:
            print("[i] 没找到 zig，跳过编译检查")

        # ---- 8) revert 还原 ----
        rv = rp.revert(work)
        ok("revert 报告还原成功", rv["ok"], str(rv.get("error")))
        ok("revert 后 quest.zig 和 HEAD 逐字节一致", q.read_bytes() == before_bytes)
        ok("revert 后 status 回到「还没打」", not rp.status(work)["patched"])

        # ---- 9) 识别「群友发的成品」：只有 exe、没有源码树 ----
        #    用户朋友那种：拿的是编译好的文件，不是 remielle 源码。
        #    这时候必须明确告诉他「这是成品」，不能只报「找不到 quest.zig」。
        exeonly = tmp / "exeonly"
        (exeonly / "zig-out" / "bin").mkdir(parents=True)
        (exeonly / "zig-out" / "bin" / "remielle-gamesv.exe").write_bytes(b"MZ")
        st2 = rp.status(exeonly)
        ok("成品（只有 exe）被识别出来", st2["ok"] is False and st2.get("hasExe") is True,
           str(st2.get("detail"))[:60])
        ok("成品时提示「编译好的成品」而不是「找不到 quest.zig」",
           "成品" in (st2.get("detail") or ""), str(st2.get("detail"))[:60])
        ok("成品时 hasBuildScript=False", st2.get("hasBuildScript") is False)
        r2 = rp.apply(exeonly)
        ok("对成品打补丁会失败（不是静默成功）", r2["ok"] is False and bool(r2.get("error")))

        # ---- 10) 坏环境：缺文件要整体放弃 ----
        broken = tmp / "broken"
        broken.mkdir()
        (broken / "gamesv/src/messaging/handlers").mkdir(parents=True)
        (broken / "gamesv/src/messaging/handlers/quest.zig").write_text("// x", encoding="utf-8")
        rb = rp.apply(broken)
        ok("缺文件时报错且 ok=False", not rb["ok"] and bool(rb.get("error")), str(rb.get("error")))
        ok("缺文件时没写任何文件",
           (broken / "gamesv/src/messaging/handlers/quest.zig").read_text(encoding="utf-8") == "// x")

        # ---- 10.5) ★★ 2026-11-02 现场：「还原也没用」----
        #   朋友截图：界面是 11.18（有「⑤ 清理」），但日志还是 11.15 的
        #   「✗ git pull 有本地改动 → 先点还原再更新」，于是反复点还原也没用。
        #   两个独立的 bug 叠在一起：
        #     ① apply() 只备份「这次改的文件」 → 老补丁用户只备份了 build.zig
        #        → 「还原」只还原 1 个文件，其余 6 个还是补丁态 → git 永远脏。
        #     ② 增量更新包不累积 → 跨版本直跳的人拿到「新 index.html + 旧
        #        remielle_patch.py」的混合版本（旧代码 pull 失败就硬中断）。
        #   这里先锁死 ①：还原必须把 7 个文件全部回到上游、逐字节一致。
        part = tmp / "partial"
        make_clean_copy(part)
        full_targets = list(rp.TARGETS)
        rp.TARGETS = [t for t in full_targets if t[0] != "build.zig"]
        rp.apply(part)                     # 老版本补丁（6 个文件）
        rp.TARGETS = full_targets
        import time as _t
        _t.sleep(1.05)                     # 让两次备份目录名不同
        r_new = rp.apply(part)             # 新版：只需要补 build.zig
        bak_n = len([x for x in Path(r_new["backup"]).rglob("*") if x.is_file()])
        ok("第二次补丁（只补 build.zig）的备份仍然包含全部 7 个文件",
           bak_n == 7, f"{bak_n} 个")
        rv_part = rp.revert(part)
        ok("★ 老补丁 + 新补丁之后点「还原」：7 个文件全部还原（不是 1 个）",
           rv_part.get("restored") == 7 and not rv_part.get("stillPatched"),
           f"restored={rv_part.get('restored')} still={rv_part.get('stillPatched')}")
        ok("★ 还原后 7 个文件与上游 HEAD 逐字节一致（git 不会再报脏）",
           all((part / f).read_bytes() == subprocess.run(
               ["git", "-C", str(legacy_root()), "show", f"HEAD:{f}"],
               capture_output=True).stdout for f in PATCHED_FILES))

        # 备份被「⑤ 清理」删掉 / 拿到别人打好的源码 → 也得能还原（反向剔除）
        nobak = tmp / "nobak"
        make_clean_copy(nobak)
        rp.apply(nobak)
        for b in nobak.glob("remielle_patch_backup_*"):
            shutil.rmtree(b)
        rv_nb = rp.revert(nobak)
        ok("没有备份时也能还原（按补丁内容反向剔除）",
           rv_nb["ok"] and not rv_nb.get("stillPatched") and rv_nb.get("restored") == 7,
           f"restored={rv_nb.get('restored')} err={rv_nb.get('error')}")
        ok("反向剔除后和 HEAD 逐字节一致",
           all((nobak / f).read_bytes() == subprocess.run(
               ["git", "-C", str(legacy_root()), "show", f"HEAD:{f}"],
               capture_output=True).stdout for f in PATCHED_FILES))

        # ★ 反向剔除最容易漏的是 Server.zig 的 Frame.io 那两行（注释文字在不同
        #   版本里不一样），漏了就编译报 missing struct field。
        #   注意：上游自己就有好几处 `io: Io,`（函数参数），所以只能比**总数**与 HEAD。
        head_server = subprocess.run(
            ["git", "-C", str(legacy_root()), "show", "HEAD:gamesv/src/Server.zig"],
            capture_output=True).stdout.decode("utf-8")
        server_now = (nobak / "gamesv/src/Server.zig").read_text(encoding="utf-8")
        ok("反向剔除后 Server.zig 的 io 字段数量和上游一致",
           server_now.count("io: Io,") == head_server.count("io: Io,"),
           f"now={server_now.count('io: Io,')} head={head_server.count('io: Io,')}")
        ok("反向剔除把 Frame 字面量的 .io = server.io 剔干净",
           ".io = server.io," not in server_now)

        # 用户在补丁文件里加了自己的代码 → 还原只剔补丁，不许吞掉他的改动
        ue = tmp / "useredit"
        make_clean_copy(ue)
        rp.apply(ue)
        uc = ue / "gamesv/src/control/player.zig"
        uc.write_text(uc.read_text(encoding="utf-8") + "\n// USER-OWN-LINE\n", encoding="utf-8")
        rp.revert(ue)
        ok("还原只剔补丁，保留用户在同一个文件里的改动",
           "USER-OWN-LINE" in uc.read_text(encoding="utf-8"))

        # 连点两次还原：第二次不该再写盘
        rv_again = rp.revert(part)
        ok("连点两次「还原」不会重复写盘", rv_again["ok"] and rv_again["restored"] == 0,
           f"restored={rv_again.get('restored')}")

        # 半打状态要能被 status 认出来（以前只看 quest.zig，长得和「没打」一样）
        half = tmp / "half"
        make_clean_copy(half)
        rp.TARGETS = [t for t in full_targets if t[0] != "build.zig"]
        rp.apply(half)
        rp.TARGETS = full_targets
        st_half = rp.status(half)
        ok("「补丁只打了一半」被 status 认出来（partial=True）",
           st_half.get("partial") is True and len(st_half.get("patchedFiles") or []) == 6,
           f"partial={st_half.get('partial')} n={len(st_half.get('patchedFiles') or [])}")
        ok("半打状态的 detail 说清楚「只打了一半」",
           "一半" in (st_half.get("detail") or ""), str(st_half.get("detail"))[:80])

        # ---- 11) ★ 2026-11-02 真事故：非补丁的本地改动把「一键更新并编译」卡死 ----
        #   朋友现场：补丁已打 + 有 2 个非补丁改动（logic/Calendar.zig、rmctl/main.zig）
        #   → revert 只能还原补丁那 7 个文件 → git pull 永远报"有本地改动"→
        #   旧代码直接 return，**补丁已被撤掉**，3/4 打补丁和 4/4 编译根本没跑，
        #   于是他拿到"没补丁 + 没 rmctl.exe"的裸源码（ctl 用不了、战绩也没有）。
        #   断言：路过 pull 必须能继续（skipped 不算失败）。
        gitdir = tmp / "gitrepo"
        gitdir.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=str(gitdir), capture_output=True)
        subprocess.run(["git", "-C", str(gitdir), "config", "user.email", "t@t.t"], capture_output=True)
        subprocess.run(["git", "-C", str(gitdir), "config", "user.name", "t"], capture_output=True)
        for name, _fn in rp.TARGETS:
            p = gitdir / name
            p.parent.mkdir(parents=True, exist_ok=True)
            # 用**真实干净源码**（含每个文件自己的补丁锚点），否则 patcher 找不到锚点，
            # 「补丁还在」的分支永远走不到（第一版测试就是假的：写 "// orig"）。
            real = subprocess.run(["git", "-C", str(legacy_root()), "show", f"HEAD:{name}"],
                                  capture_output=True).stdout
            p.write_bytes(real)
        nonpatch = gitdir / "gamesv/src/logic/Calendar.zig"
        nonpatch.parent.mkdir(parents=True, exist_ok=True)
        nonpatch.write_text("// orig calendar\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(gitdir), "add", "-A"], capture_output=True)
        subprocess.run(["git", "-C", str(gitdir), "commit", "-qm", "init"], capture_output=True)
        # 补丁已打（真打一遍，别造假文件）+ 用户自己的非补丁改动
        rp.apply(gitdir)
        nonpatch.write_text("// user tweak\n", encoding="utf-8")

        gi = rp.git_info(gitdir)
        ok("git_info 认出本地改动", gi["dirty"] is True, str(gi["dirtyFiles"]))
        # ★ 这条是回归中的回归：strip 会把首行状态位空格吃掉 → 路径首字母丢失
        # ★ 这条仓库里只改了 gamesv/src/logic/Calendar.zig（非补丁文件），
        #   所以断言它**原样**出现、且路径首字母没被 strip 吃掉。
        ok("git_info 的 dirtyFiles 路径完整（不丢首字母）",
           "gamesv/src/logic/Calendar.zig" in gi["dirtyFiles"]
           and not any(f.startswith("amesv/") for f in gi["dirtyFiles"]),
           str(gi["dirtyFiles"]))

        pu_old = rp.git_pull(gitdir)
        ok("（旧行为）普通 pull 在有本地改动时失败", pu_old["ok"] is False)
        pu_new = rp.git_pull(gitdir, allow_dirty_after_revert=True)
        ok("一键更新里的 pull：有本地改动 → 标记 skipped 而不是硬失败",
           pu_new.get("skipped") is True, str(pu_new.get("detail") or "")[:80])
        ok("skipped 时说明「跳过 pull，继续打补丁+编译」",
           "继续打补丁" in (pu_new.get("detail") or ""), str(pu_new.get("detail") or "")[:80])
        ok("skipped 时列出涉及的本地改动文件",
           "Calendar.zig" in (pu_new.get("detail") or ""))

        # ---- 12) ★ pull 被拒时的话必须「可执行」----
        #   旧文案只有一句「先点还原再更新」。朋友照着点了好几次还原，
        #   每次都还是这句 —— 因为真正卡住的是**不是补丁**的改动，
        #   或者还原根本没还原干净。现在必须分开说清楚。
        msg = pu_old.get("error") or ""
        ok("pull 被拒时列出「还在的补丁文件」", "Server.zig" in msg or "补丁还在" in msg,
           msg[:100])
        ok("pull 被拒时列出「不是补丁的改动」", "Calendar.zig" in msg, msg[:100])
        ok("pull 被拒时给出出路（一键更新并编译会跳过 pull 继续）",
           "一键更新" in msg or "跳过 pull" in msg, msg[:100])

    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # ---- 13) ★ 结算 pb 要写两份：LocalStorage（时间戳）+ logs/（递增序号）----
    #   2026-11-10 真事故：战斗日志版客户端（kaysanrooms 的 zzzanalpromax.dll）
    #   只去 `<服务器>\logs\` 找 `endbattle_<n>.pb`（递增序号）。只写 LocalStorage
    #   时它一场都对不上，8 场日志全卡在 .diagnostics 里不发布。
    ok("SAVE_FN 里同时写 logs/endbattle_", "logs/endbattle_" in rp.SAVE_FN)
    ok("SAVE_FN 保留 Persistent/LocalStorage 那份（盘工具战绩卡吃）",
       "Persistent/LocalStorage/endbattle_" in rp.SAVE_FN)
    ok("SAVE_FN 用递增序号变量（不是时间戳）",
       "battle_log_seq" in rp.SAVE_FN and ".{battle_log_seq}" in rp.SAVE_FN)
    ok("SAVE_FN 会 createDirPath 建 logs/", "createDirPath" in rp.SAVE_FN)

    # ---- 14) ★ 老补丁能被「升级」而不是被幂等地忽略 ----
    #   老版本 SAVE_FN 只写 LocalStorage。如果 _insert_save_fn 只看「有没有
    #   fn saveBattleLog(」就 return，老用户永远升不上来（日志版客户端永远拿不到 pb）。
    old_fn = (
        "/// old\n"
        "fn saveBattleLog(frame: *const Server.Frame, arena: std.mem.Allocator, "
        "fight_result: *const pb.FightResult) void {\n"
        "    const log = std.log.scoped(.battle);\n"
        "    log.info(\"old\", .{});\n"
        "}\n"
    )
    old_text = "pub fn endBattle() !void {\n}\n\n" + old_fn + "\nconst templates = Assets.templates;\n"
    upgraded = rp._insert_save_fn(old_text)
    ok("老补丁（只写 LocalStorage）会被升级成新版",
       "logs/endbattle_" in upgraded, upgraded[:60].replace("\n", " "))
    ok("升级后旧的 saveBattleLog 体被替换掉（不留两段）",
       upgraded.count("fn saveBattleLog(") == 1)
    fresh = rp._insert_save_fn(
        "pub fn endBattle() !void {\n}\n\nconst templates = Assets.templates;\n")
    ok("全新文件插入 SAVE_FN", "logs/endbattle_" in fresh and fresh.count("fn saveBattleLog(") == 1)
    ok("已是最新时幂等（再跑不变）", rp._insert_save_fn(fresh) == fresh)
    ok("revert 能剔除新版 SAVE_FN（含 logs 那份）",
       "fn saveBattleLog(" not in rp.unpatched_text(
           "gamesv/src/messaging/handlers/quest.zig", fresh))
    ok("revert 能剔除旧版 SAVE_FN（文本和现在不一样也要干净）",
       "fn saveBattleLog(" not in rp.unpatched_text(
           "gamesv/src/messaging/handlers/quest.zig", old_fn))

    bad = 0
    for name, cond, extra in results:
        print(("PASS  " if cond else "FAIL  ") + name + (f" · {extra}" if extra else ""))
        if not cond:
            bad += 1
    print(f"\n{len(results) - bad}/{len(results)} 通过")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
