# -*- coding: utf-8 -*-
"""remielle_patch.py —— 给本机 remielle 打「结算 pb 落盘」补丁（盘工具内置，一键）。

## 为什么要它

盘工具的战绩卡要吃 `combat-log.json` / `endbattle_*.pb`。但私服的 remielle
**默认不落盘结算 pb**（`endBattle` 只打日志），所以每次都要玩家手动找 pb。

这个补丁让服务端在每场战斗结束时，把结算 pb 原样写到
`<remielle>/Persistent/LocalStorage/endbattle_<时间戳>.pb`，
盘工具的「战绩卡 → 本次会话 → 出卡」就能直接读到。

## 为什么不用 `git apply`

上游一直在改（版本 commit 一换，行号/上下文全变），`.patch` 很容易打歪；
而且朋友不一定装了 git。这里改成**按源码锚点做文本插入**：

  · 每处改动都是「找到唯一一句已知代码 → 在它旁边插入几行」
  · 锚点找不到就**整份放弃、一个字节都不写**（原子性）
  · 打之前一律备份到 `remielle_patch_backup_<时间戳>/`
  · 打之前先判断「是不是已经打过了」（幂等）

## 打了什么（7 个文件）

| 文件 | 改动 |
|---|---|
| `build.zig` | 补 `b.installArtifact(rmctl);`（上游**本就没有**这行，见下） |
| `gamesv/src/Server.zig` | `Server`/`Frame` 各加一个 `io` 字段（handler 要写文件） |
| `gamesv/src/app.zig` | `Server.init(io, ...)` |
| `gamesv/src/control/calendar.zig` | 构造 `Frame` 时补 `.io` |
| `gamesv/src/control/player.zig` | 同上（3 处） |
| `gamesv/src/messaging/handlers.zig` | 允许 handler 参数接收 `*const Server.Frame` |
| `gamesv/src/messaging/handlers/quest.zig` | `endBattle` 落盘 + `saveBattleLog()` |

> 注意：**只加不改**现有的战斗逻辑（返回值、结算流程一个字没动）。
>
> ★ `build.zig` 那行是**上游的缺漏**（2026-11-01 查证）：上游只
> `installArtifact(dpsv/sdksv/gamesv)`，没有 rmctl —— 所以干净 clone 后
> `zig build` 不产出 `rmctl.exe`，「危局期数」永远报「没找到 rmctl.exe」。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

MARKER = "saveBattleLog"          # 打过补丁的标记（quest.zig）

# ★ 每个目标文件各自的「补丁指纹」（2026-11-02 真事故后加的）。
#   以前只看 quest.zig 里有没有 MARKER，于是「补丁只打了一半」的状态在界面上
#   和「完全没打」长得一模一样 —— 而 git pull 又一直报「有本地改动」，
#   用户只能看见「还原也没用」。
#   这些串只在打过补丁后才出现，用来逐文件判断。
MARKERS = {
    "build.zig": "installArtifact(rmctl)",
    "gamesv/src/Server.zig": "I/O implementation (battle-log persistence)",
    "gamesv/src/app.zig": "Server = .init(\n        io,",
    "gamesv/src/control/calendar.zig": ".io = context.io,",
    "gamesv/src/control/player.zig": ".io = context.io,",
    "gamesv/src/messaging/handlers.zig": "*const Server.Frame => arg.* = frame,",
    "gamesv/src/messaging/handlers/quest.zig": MARKER,
}


def patched_files(root: Path) -> dict[str, bool]:
    """逐文件判断「这一处补丁还在不在」。返回 {相对路径: 是否打补丁}。"""
    out: dict[str, bool] = {}
    for rel, mark in MARKERS.items():
        p = root / rel
        try:
            out[rel] = mark in p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            out[rel] = False
    return out

# ------------------------------------------------------------------ 判断状态

def remielle_root() -> Path | None:
    """用 locate 找 remielle（和工具其它地方同一套规则）。"""
    try:
        import locate
    except Exception:  # noqa: BLE001
        return None
    cfg_path = Path(__file__).resolve().parent / "config.json"
    cfg = {}
    if cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        except Exception:  # noqa: BLE001
            cfg = {}
    try:
        got = locate.resolve_paths(cfg).get("remielle") or ""
    except Exception:  # noqa: BLE001
        got = ""
    return Path(got) if got else None


def quest_zig(root: Path) -> Path:
    return root / "gamesv" / "src" / "messaging" / "handlers" / "quest.zig"


def status(root: Path | None = None) -> dict:
    """返回补丁状态：{ok, patched, root, hasSource, canBuild, detail}"""
    root = root or remielle_root()
    out = {"ok": False, "patched": False, "root": "", "hasSource": False,
           "canBuild": False, "detail": ""}
    if not root:
        out["detail"] = "没找到 remielle 目录（先用「路径」按钮指定）"
        return out
    out["root"] = str(root)
    q = quest_zig(root)
    if not q.is_file():
        # 想清楚再报错：是「纯成品（只有 exe）」还是「路径指错了」。
        #   用户朋友那种「群友发的文件」= 只有编译产物，没有源码树，
        #   这时候说「找不到 quest.zig」会让人以为路径填错了。
        has_build = (root / "build.zig").is_file()
        has_src = (root / "gamesv" / "src").is_dir()
        has_exe = any(p2.is_file() for p2 in [
            root / "zig-out" / "bin" / "remielle-gamesv.exe",
            root / "remielle-gamesv.exe",
            root / "gamesv.exe",
        ])
        out["hasBuildScript"] = has_build
        out["hasGamesvSource"] = has_src
        out["hasExe"] = has_exe
        if has_exe and not (has_build and has_src):
            out["detail"] = ("这是**编译好的成品**（只有 exe，没有 remielle 源码树），"
                             "打补丁和编译都用不了。\n"
                             "战绩表/配盘/导入导出照样能用；"
                             "改危局期数需要真正的 remielle 源码 + 编译。")
        else:
            out["detail"] = f"找不到 {q}（路径不对，或这不是 remielle 源码目录）"
        return out
    out["hasSource"] = True
    try:
        text = q.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        out["detail"] = f"读不了 quest.zig：{e}"
        return out

    # ★ 判断「这份是不是能自己编译的源码树」（2026-11-01 用户问：
    #   「朋友可能用的群友发的文件，没有自己 pull 和编译」）。
    #   只有 .exe 没有源码/构建脚本 → 打补丁和 zig build 都无从谈起，
    #   必须明确告诉他「你拿的是编译好的成品，不是源码」，别让他对着按钮干瞪眼。
    has_build = (root / "build.zig").is_file()
    has_gamesv_src = (root / "gamesv" / "src" / "main.zig").is_file()
    has_exe = any((root / d / f).is_file() for d in
                  ("zig-out/bin", "zig-out", ".") for f in ("remielle-gamesv.exe",))
    out["hasBuildScript"] = has_build
    out["hasGamesvSource"] = has_gamesv_src
    out["hasExe"] = has_exe
    if not (has_build and has_gamesv_src):
        out["ok"] = False
        out["detail"] = ("这不是一份能编译的 remielle 源码树"
                         "（缺 build.zig 或 gamesv/src）。"
                         "你拿到的可能是别人编译好的**成品**——这种情况打补丁/编译都用不了，"
                         "只能用「导入/导出 bin」这些离线功能。")
        return out
    out["patched"] = MARKER in text
    # ★ 逐文件的状态（2026-11-02）：只看 quest.zig 的话，「补丁只打了一半」和
    #   「完全没打」在界面上长得一模一样，而 git 却一直报「有本地改动」。
    files = patched_files(root)
    out["files"] = files
    out["patchedFiles"] = [rel for rel, v in files.items() if v]
    out["partial"] = 0 < len(out["patchedFiles"]) < len(files)
    # ★ rmctl 那一行是 v2026.11.13 才加进补丁的。老用户（11.6~11.12 打的补丁）
    #   quest.zig 有标记、build.zig 却没有 installArtifact(rmctl)，于是「还是没找到
    #   rmctl.exe」。这里单独报一个字段，UI 才能明确告诉他「再点一次打补丁就好」，
    #   而不是显示「已打补丁」让他以为没问题（2026-11-14 真踩到）。
    try:
        bz = (root / "build.zig").read_text(encoding="utf-8", errors="replace")
        out["rmctlInstalled"] = "installArtifact(rmctl)" in bz
    except OSError:
        out["rmctlInstalled"] = False
    out["canBuild"] = shutil.which("zig") is not None or (root / ".direnv").is_dir()
    out["ok"] = True
    out["detail"] = "已打补丁" if out["patched"] else "还没打补丁"
    if out["patched"] and not out["rmctlInstalled"]:
        out["detail"] = ("补丁是老版本打的：build.zig 里还缺 installArtifact(rmctl)，"
                        "所以 zig build 不会产出 rmctl.exe。再点一次「打补丁」即可补上。")
    if out["partial"]:
        out["detail"] = ("补丁只打了一半（" + "、".join(out["patchedFiles"]) +
                         " 有补丁，其余没有）。这会让 git 一直报「有本地改动」。"
                         "点「还原」可一次撤干净，或点「打补丁」补齐。")
    return out


# ------------------------------------------------------------------ 补丁内容

# ★ 2026-11-28 修（3.5.0 上线后暴露的真 bug）：上游 2026-11-08 的
#   `feat(gamesv): Show avatars at battle end...` 给 endBattle 加了个
#   `changes: Changes.Builder(...)` 参数，签名从两行变六行。
#   以前这里写死**旧两行签名**，于是干净源码 / 别人机器上一律报
#   「找不到 endBattle 的签名（版本差异太大）」，补丁根本打不上。
#   现在改成**宽松锚点**：只钉 `pub fn endBattle(` + 第一行 message 参数，
#   反正插入点在"整个签名结束的 )"之前，中间有什么参数都不影响。
END_BATTLE_SIG = """pub fn endBattle(
    message: Message(pb.EndBattleCsReq),"""

SAVE_FN = """/// Persist the end-battle pb to `Persistent/LocalStorage/endbattle_<timestamp>.pb`
/// **and** to `logs/endbattle_<seq>.pb` (both).
///
/// The disc tool turns this into a full battle card (C damage share /
/// D damage sources / E stun timeline) using the same parser as
/// zzz.analytics.moe, without any third-party log mod.
///
/// ★ 为什么写两份（2026-11-10 踩到的坑）：战斗日志版客户端补丁
///   （kaysanrooms 的 zzzanalpromax.dll）只会去 `<服务器>\logs\` 找结算文件
///   （它的 server_find.zig 只认 runtime\\battlestats / logs\\battlestats 等几种布局），
///   而且要的是 `endbattle_<n>.pb`（**递增序号**，不是时间戳）才能把
///   Combat Logs\\<日期>\\Battle <n>\\ 的视频/日志对起来。
///   只写 Persistent/LocalStorage 时它一场都对不上，日志全卡在 .diagnostics 里不发布。
///   所以这里：① 时间戳名照旧写 LocalStorage（盘工具自己的战绩卡吃这份）
///             ② 再写一份 `logs/endbattle_<递增序号>.pb` 给日志版客户端用。
///
/// Stores the `FightResult` itself (same shape as the game's own
/// endbattle_*.pb dump, i.e. the top-level message *is* FightResult).
/// Every error is swallowed: logging must never affect battle settlement.
var battle_log_seq: u64 = 0;

fn saveBattleLog(frame: *const Server.Frame, arena: std.mem.Allocator, fight_result: *const pb.FightResult) void {
    const log = std.log.scoped(.battle);
    const bytes = rmpb.encodeAlloc(.main, arena, fight_result.*) catch |err| {
        log.warn("battle log: encode failed: {t}", .{err});
        return;
    };
    if (bytes.len == 0) return;

    const stamp: u64 = @intCast(@max(0, frame.time.toSeconds()));
    var name_buf: [96]u8 = undefined;
    const name = std.fmt.bufPrint(
        &name_buf,
        "Persistent/LocalStorage/endbattle_{d}.pb",
        .{stamp},
    ) catch return;

    // ① 时间戳那份（盘工具自己的战绩卡用）
    {
        const dir: std.Io.Dir = .cwd();
        if (dir.createFile(frame.io, name, .{})) |file| {
            defer file.close(frame.io);
            var buf: [4096]u8 = undefined;
            var fw = file.writer(frame.io, &buf);
            if (fw.interface.writeAll(bytes)) |_| {
                fw.interface.flush() catch {};
                log.info("battle log saved: {s} ({d} bytes)", .{ name, bytes.len });
            } else |err| {
                log.warn("battle log: write failed: {t}", .{err});
            }
        } else |err| {
            log.warn("battle log: create {s} failed: {t}", .{ name, err });
        }
    }

    // ② 日志版客户端要的 `<服务器>\\logs\\endbattle_<递增序号>.pb`
    battle_log_seq += 1;
    var seq_buf: [64]u8 = undefined;
    const seq_name = std.fmt.bufPrint(&seq_buf, "logs/endbattle_{d}.pb", .{battle_log_seq}) catch return;
    {
        const dir: std.Io.Dir = .cwd();
        dir.createDirPath(frame.io, "logs") catch {};
        if (dir.createFile(frame.io, seq_name, .{})) |file| {
            defer file.close(frame.io);
            var buf: [4096]u8 = undefined;
            var fw = file.writer(frame.io, &buf);
            if (fw.interface.writeAll(bytes)) |_| {
                fw.interface.flush() catch {};
                log.info("battle log (seq) saved: {s} ({d} bytes)", .{ seq_name, bytes.len });
            } else |err| {
                log.warn("battle log (seq): write failed: {t}", .{err});
            }
        } else |err| {
            log.warn("battle log (seq): create {s} failed: {t}", .{ seq_name, err });
        }
    }
}
"""

def _insert_frame_param(text: str) -> str:
    """endBattle 签名里补 `frame: *const Server.Frame,`（插在 ")" 之前）。

    ★ 必须插在**整个签名**的最后，不能紧跟在 message 那行后面：
      上游 3.4.2+ 的签名是 message / changes / response 三个参数，
      跟着 message 插会变成「参数后面还有一个参数」→ 编译不过。
    """
    if "frame: *const Server.Frame" in text:
        return text
    if END_BATTLE_SIG not in text:
        raise PatchError("找不到 endBattle 的签名（版本差异太大）")
    m = re.search(r"pub fn endBattle\([\s\S]{0,600}?\n\) !void \{", text)
    if not m:
        raise PatchError("找不到 endBattle 的签名结尾（版本差异太大）")
    head = m.group(0)
    return text[:m.start()] + head.replace("\n) !void {", "\n    frame: *const Server.Frame,\n) !void {") + text[m.end():]


def _insert_save_call(text: str) -> str:
    """Insert the persistence call at the top of `endBattle`'s body.

    Also drops the upstream `_ = message;` **inside endBattle only** — once we
    read `message` that becomes "pointless discard of function parameter".
    (Blindly removing the first `_ = message;` in the file deletes the one in
    `getHollowData` and breaks compilation — 2026-11-01 real bug.)
    """
    if "saveBattleLog(frame" in text:
        return text
    m = re.search(r"pub fn endBattle\([\s\S]{0,400}?\) !void \{", text)
    if not m:
        raise PatchError("cannot find endBattle signature")
    head = m.group(0)
    call = (
        "\n    // Persist the end-battle pb (disc tool battle card). Errors are ignored.\n"
        "    if (message.data.fight_result) |fight_result| {\n"
        "        saveBattleLog(frame, response.allocator, &fight_result);\n"
        "    }\n"
    )
    out = text[:m.start()] + head + call + text[m.end():]

    # Locate the endBattle body precisely and strip only ITS `_ = message;`
    m2 = re.search(r"pub fn endBattle\([\s\S]{0,600}?\n\}\n", out)
    if m2:
        body = m2.group(0)
        cleaned = re.sub(r"^[ \t]*_ = message;[ \t]*\n", "", body, count=1, flags=re.M)
        out = out[:m2.start()] + cleaned + out[m2.end():]
    return out


def _insert_save_fn(text: str) -> str:
    """把 saveBattleLog() 插到 const templates 之前。

    ★ 幂等 + **能升级**（2026-11-10）：老补丁只写了 `Persistent/LocalStorage`，
    新版要**同时**写 `logs/endbattle_<seq>.pb`（日志版客户端只认这个）。
    所以这里不能只看「有没有 fn saveBattleLog(」就跳过 —— 那会让老用户永远升不上来。
    判据改成「有没有新版特有的 `logs/endbattle_` 字样」：
      · 没有 fn          → 全新插入
      · 有 fn 但没有 logs/endbattle_ → 把**整段旧 saveBattleLog 换掉**（含旧 var 声明）
      · 有 fn 且已有 logs/endbattle_ → 幂等，不动
    """
    anchor = "const templates = Assets.templates;"

    if "fn saveBattleLog(" not in text:
        if anchor not in text:
            raise PatchError("找不到 `const templates = Assets.templates;`（版本差异太大）")
        return text.replace(anchor, SAVE_FN + "\n" + anchor, 1)

    if "logs/endbattle_" in text:
        return text  # 已经是新版

    # 老版：把 saveBattleLog 整段（含可能存在的 var battle_log_seq 声明）换成 SAVE_FN
    m = re.search(
        r"(?:var battle_log_seq: u64 = 0;\s*\n\s*\n)?"
        r"///[^\n]*\n(?:///[^\n]*\n)*"
        r"fn saveBattleLog\([\s\S]*?\n\}\n",
        text,
    )
    if not m:
        raise PatchError("找到 saveBattleLog 但无法定位完整函数体（版本差异太大）")
    return text[: m.start()] + SAVE_FN + text[m.end():]


def _add_imports(text: str) -> str:
    """quest.zig 补 Server / rmpb 的 import。"""
    if "const Server = @import" not in text:
        anchor = 'const handlers = @import("../handlers.zig");'
        if anchor not in text:
            raise PatchError("找不到 handlers import")
        text = text.replace(anchor, anchor + '\nconst Server = @import("../../Server.zig");', 1)
    if 'const rmpb = @import("rmpb")' not in text:
        anchor = 'const std = @import("std");'
        if anchor not in text:
            raise PatchError("找不到 std import")
        text = text.replace(anchor, 'const rmpb = @import("rmpb");\n' + anchor, 1)
    return text


class PatchError(RuntimeError):
    pass


def _patch_server_zig(text: str) -> str:
    """Server.zig：Server / Frame 各加 io 字段 + init 签名 + Frame 字面量。"""
    if re.search(r"^io: Io,$", text, re.M):
        return text          # 已打过
    # 1) Server 字段（persistent 之后）
    m = re.search(r"^(persistent: \*Persistent,)$", text, re.M)
    if not m:
        raise PatchError("Server.zig: 找不到 persistent 字段")
    text = text[:m.end()] + "\n/// I/O implementation (battle-log persistence).\nio: Io," + text[m.end():]
    # 2) init 签名
    m = re.search(r"pub fn init\(\n    gpa: Allocator,", text)
    if not m:
        raise PatchError("Server.zig: 找不到 init 签名")
    text = text[:m.start()] + "pub fn init(\n    io: Io,\n    gpa: Allocator," + text[m.end():]
    # 3) init 赋值
    m = re.search(r"(return \.\{\n        \.resource_arena = \.init\(gpa\),)", text)
    if not m:
        raise PatchError("Server.zig: 找不到 init 返回体")
    text = text[:m.end()] + "\n        .io = io," + text[m.end():]
    # 4) Frame 字段
    m = re.search(r"^(    multi_conversation: \*kcp\.MultiConversation,)$", text, re.M)
    if not m:
        raise PatchError("Server.zig: 找不到 Frame.multi_conversation")
    text = text[:m.end()] + "\n    /// Same as `Server.io` (handlers that write files need it).\n    io: Io," + text[m.end():]
    # 5) Frame 字面量（receiveKcpPacket 里）
    m = re.search(r"(        \.multi_conversation = &server\.multi_conversation,\n)(    \};)", text)
    if not m:
        raise PatchError("Server.zig: 找不到 receiveKcpPacket 的 Frame 字面量")
    text = text[:m.end(1)] + "        .io = server.io,\n" + text[m.end(1):]
    return text


def _patch_app_zig(text: str) -> str:
    if re.search(r"var server: Server = \.init\(\n        io,", text):
        return text
    m = re.search(r"(var server: Server = \.init\(\n)(        gpa,)", text)
    if not m:
        raise PatchError("app.zig: 找不到 Server.init 调用")
    return text[:m.end(1)] + "        io,\n" + text[m.end(1):]


def _patch_frame_literal(text: str, indent: str, label: str) -> str:
    """Give every `Frame` literal in this file an `.io` field.

    player.zig has FOUR of them — patching only the first leaves
    "missing struct field: io" at compile time.
    """
    pat = re.compile(
        r"^(" + indent + r"\.multi_conversation = &server\.multi_conversation,)$",
        re.M,
    )
    matches = list(pat.finditer(text))
    if not matches:
        raise PatchError(f"{label}: no Frame literal found")
    for m in reversed(matches):
        tail = text[m.end():m.end() + 200]
        if re.match(r"\s*" + indent + r"\.io = context\.io,", tail):
            continue
        text = text[:m.end()] + "\n" + indent + ".io = context.io," + text[m.end():]
    return text


def _patch_build_zig(text: str) -> str:
    """让 `zig build` 也安装 rmctl.exe。

    ★ 这是**上游没有的一行**（2026-11-01 查证）：
      上游 `build.zig` 只 installArtifact(dpsv/sdksv/gamesv)，
      **没有 rmctl** —— 所以干净 clone 后 `zig build` 不会产出 rmctl.exe，
      于是盘工具的「危局期数」永远报「没找到 rmctl.exe」。
      这不是用户的问题，是上游没装这个产物。
    """
    # 已经写过就别重复加
    if re.search(r"^\s*b\.installArtifact\(rmctl\);", text, re.M):
        return text
    m = re.search(r"^(\s*)b\.installArtifact\(gamesv\);$", text, re.M)
    if not m:
        raise PatchError("build.zig: 找不到 installArtifact(gamesv)")
    indent = m.group(1)
    return text[:m.end()] + f"\n{indent}b.installArtifact(rmctl);" + text[m.end():]


def _patch_handlers_zig(text: str) -> str:
    if "*const Server.Frame => arg.* = frame," in text:
        return text
    m = re.search(r"^(                        \*const logic\.Calendar => arg\.\* = frame\.calendar,)$", text, re.M)
    if not m:
        raise PatchError("handlers.zig: 找不到参数注入表")
    ins = m.group(0) + "\n                        // Handlers that persist data need the frame's `io`.\n                        *const Server.Frame => arg.* = frame,"
    return text[:m.start()] + ins + text[m.end():]


# ------------------------------------------------------------------ 反向剔除
#
# ★ 为什么需要「反向剔除」（2026-11-02 真事故：用户说「还原也没用」）：
#   「还原」以前只是从**最新那份备份**里把文件拷回来。而 apply() 只备份
#   「这次真正改过」的文件 —— 老补丁用户在（quest.zig 有 saveBattleLog），
#   新版工具只需要补 build.zig，于是新备份里**只有 build.zig**。
#   点「还原」→ 只还原 1 个文件 → quest.zig 等 6 个文件还是补丁态 →
#   git 永远报「有本地改动」→ 用户眼里就是「还原了也 pull 不了」的死循环。
#   所以现在：
#     ① apply 备份的是「还原后应该长什么样」（已打过补丁的文件先反推出干净版）；
#     ② revert 逐文件在**所有**备份里找「干净副本」（不只最新那份）；
#     ③ 备份里压根没有的（用户删过备份 / 拿到的是别人打好的源码），
#        就按我们自己的插入内容**反向剔除**，逐字节回到上游原文。

TARGET_RELS = [
    "build.zig",
    "gamesv/src/Server.zig",
    "gamesv/src/app.zig",
    "gamesv/src/control/calendar.zig",
    "gamesv/src/control/player.zig",
    "gamesv/src/messaging/handlers.zig",
    "gamesv/src/messaging/handlers/quest.zig",
]


def _unpatch_build_zig(text: str) -> str:
    return re.sub(r"^[ \t]*b\.installArtifact\(rmctl\);[ \t]*\n", "", text, flags=re.M)


def _unpatch_server_zig(text: str) -> str:
    """剔除 Server.zig 的补丁（兼容**别的版本**写过的那两句注释）。

    ★ 为什么不能只 replace 当前那句注释：本机实测，真实机器上的注释可能是
      `/// I/O implementation (handlers that write files, e.g. battle logs).`
      —— 那是另一个版本（或手改）留下的。只认当前字面量就会漏剔 → 「还原」撤不干净。
    ★ 但也**不能**只按 `io: Io,` 盲删：上游自己也可能有同名字段。
      判据是「注释 + 字段」这一对同时出现，且注释里带补丁的特征词（I/O / battle log）。
      宁可漏剔（会被 stillPatched 抓住并报错），也不能误删上游代码。
    """
    # ① Server 结构体字段：注释里点明是「I/O / battle log」才算补丁
    text = re.sub(
        r"\n///[^\n]*(?:I/O|battle[- ]log)[^\n]*\n[ \t]*io: Io,",
        "",
        text,
        count=1,
        flags=re.I,
    )
    # ② init 签名补的 io 参数（只在上游 init 第一行不是 io 时才剔）
    text = re.sub(r"pub fn init\(\n[ \t]*io: Io,\n[ \t]*gpa: Allocator,", 
                  "pub fn init(\n    gpa: Allocator,", text, count=1)
    # ③ init 返回体里的 .io = io,（后面紧跟 .resettable_arena 那句才是补丁版）
    text = re.sub(r"^[ \t]*\.io = io,\n(?=[ \t]*\.resettable_arena)", "", text, count=1, flags=re.M)
    # ④ Frame 结构体字段：同样要求注释带特征词
    #   （当前版本写「Same as `Server.io` (handlers that write files need it).」，
    #     另一个版本写「Same as `Server.io`. Handlers that persist data (battle logs) need it.」
    #     —— 共同点是都点了 `Server.io`，所以特征词里必须有它）
    text = re.sub(
        r"\n[ \t]*///[^\n]*(?:I/O|battle[- ]log|Server\.io)[^\n]*\n[ \t]*io: Io,[ \t]*(?=\n)",
        "",
        text,
        count=1,
        flags=re.I,
    )
    # ⑤ Frame 字面量里的 .io = server.io,
    text = re.sub(r"^[ \t]*\.io = server\.io,[ \t]*\n", "", text, flags=re.M)
    return text


def _unpatch_app_zig(text: str) -> str:
    return re.sub(r"(var server: Server = \.init\(\n)        io,\n", r"\1", text)


def _unpatch_frame_literal(text: str) -> str:
    return re.sub(r"^[ \t]*\.io = context\.io,[ \t]*\n", "", text, flags=re.M)


def _unpatch_handlers_zig(text: str) -> str:
    text = text.replace(
        "\n                        // Handlers that persist data need the frame's `io`.\n"
        "                        *const Server.Frame => arg.* = frame,", "")
    return text


def _unpatch_quest_zig(text: str) -> str:
    text = text.replace('const rmpb = @import("rmpb");\n', "")
    text = text.replace('const Server = @import("../../Server.zig");\n', "")
    text = text.replace("\n    frame: *const Server.Frame,", "")
    text = text.replace(
        "\n    // Persist the end-battle pb (disc tool battle card). Errors are ignored.\n"
        "    if (message.data.fight_result) |fight_result| {\n"
        "        saveBattleLog(frame, response.allocator, &fight_result);\n"
        "    }\n", "")
    # 先按当前 SAVE_FN 精确剔除；再兜底剔除任何形态的 saveBattleLog 定义
    # （老版本补丁的 SAVE_FN 文本和现在不一样 —— 2026-11-10 加了 logs/ 那一份，
    #   只认当前常量会让「老补丁用户点还原」还原不干净）。
    before = text
    text = text.replace(SAVE_FN + "\n", "")
    if text == before:
        m_fn = re.search(
            r"(?:var battle_log_seq: u64 = 0;\s*\n\s*\n)?"
            r"///[^\n]*\n(?:///[^\n]*\n)*"
            r"fn saveBattleLog\([\s\S]*?\n\}\n",
            text,
        )
        if m_fn:
            text = text[: m_fn.start()] + text[m_fn.end():]
    # ★ 补丁把 endBattle 里的 `_ = message;` 删了（因为要用 message）。
    #   反剔除时该不该补回去，要看**上游这个版本到底有没有这行**：
    #   - 3.4.1 及更早：endBattle 不读 message → 有 `_ = message;` → 要补回
    #   - 3.4.2+（上游 2026-11-08 `feat(gamesv): Show avatars at battle end` 之后）：
    #     签名多了 changes 参数、函数体已经在读 message → **上游本来就没有这行**，
    #     补回去会让「还原」和 HEAD 差一行（真踩：revert 后 quest.zig +17 字节）。
    #   判据：函数体里还有没有别的地方用 message（有 = 上游不需要那行）。
    m = re.search(r"(pub fn endBattle\([\s\S]{0,600}?\) !void \{\n)", text)
    if m:
        body_start = m.end()
        body_end = text.find("\n}\n", body_start)
        body = text[body_start:body_end if body_end > 0 else len(text)]
        uses_message = re.search(r"\bmessage\b", body) is not None
        if not uses_message and "_ = message;" not in body:
            text = text[:body_start] + "    _ = message;\n" + text[body_start:]
    return text


UNPATCHERS = {
    "build.zig": _unpatch_build_zig,
    "gamesv/src/Server.zig": _unpatch_server_zig,
    "gamesv/src/app.zig": _unpatch_app_zig,
    "gamesv/src/control/calendar.zig": _unpatch_frame_literal,
    "gamesv/src/control/player.zig": _unpatch_frame_literal,
    "gamesv/src/messaging/handlers.zig": _unpatch_handlers_zig,
    "gamesv/src/messaging/handlers/quest.zig": _unpatch_quest_zig,
}


def unpatched_text(rel: str, text: str) -> str:
    """把「打过补丁的」源码反推回上游原文（幂等：没打过的原样返回）。"""
    fn = UNPATCHERS.get(rel)
    if not fn:
        raise PatchError(f"没有 {rel} 的反向剔除规则")
    return fn(text)


# ------------------------------------------------------------------ 执行

TARGETS = [
    ("build.zig", _patch_build_zig),
    ("gamesv/src/Server.zig", _patch_server_zig),
    ("gamesv/src/app.zig", _patch_app_zig),
    ("gamesv/src/control/calendar.zig",
     lambda t: _patch_frame_literal(t, "            ", "control/calendar.zig")),
    ("gamesv/src/control/player.zig",
     lambda t: _patch_frame_literal(t, "        ", "control/player.zig")),
    ("gamesv/src/messaging/handlers.zig", _patch_handlers_zig),
    ("gamesv/src/messaging/handlers/quest.zig",
     lambda t: _insert_save_fn(_insert_save_call(_insert_frame_param(_add_imports(t))))),
]


def apply(root: Path, *, dry: bool = False) -> dict:
    """打补丁。返回 {ok, changed[], backup, error, already}"""
    res = {"ok": False, "changed": [], "backup": "", "error": "", "already": False}
    q = quest_zig(root)
    if not q.is_file():
        res["error"] = f"找不到 {q}"
        return res

    # ★ 不能用「quest.zig 里有 MARKER 就整体返回 already」走捷径（2026-11-14 真 bug）：
    #   v2026.11.6 ~ v2026.11.12 的 TARGETS 只有 6 个文件，**不含 build.zig**。
    #   那批用户的 quest.zig 有 saveBattleLog 标记，但 build.zig 里没有
    #   installArtifact(rmctl) —— 正好是「还是没找到 rmctl.exe」的那批人。
    #   旧逻辑下他们点「一键修复 / 打补丁」直接 already 返回，build.zig 一个字节都没补，
    #   接着 zig build 依旧不产出 rmctl.exe，用户看到的还是「没找到 rmctl」。
    #   现在一律逐文件跑 patcher（7 个 patcher 全部幂等，见 remielle_patch_test.py），
    #   `already` 只在「跑完没有任何文件需要改」时才算真。
    #
    # 先在内存里算完全部结果（任何一处失败就整体放弃，不写半个补丁）
    plans: list[tuple[Path, str]] = []
    for rel, fn in TARGETS:
        p = root / rel
        if not p.is_file():
            res["error"] = f"缺文件：{rel}（这份 remielle 版本可能不一样）"
            return res
        try:
            old = p.read_text(encoding="utf-8", errors="strict")
            new = fn(old)
        except PatchError as e:
            res["error"] = str(e)
            return res
        except UnicodeDecodeError as e:
            res["error"] = f"{rel} 不是 UTF-8：{e}"
            return res
        if new != old:
            plans.append((p, new))

    if not plans:
        res["already"] = True
        res["ok"] = True
        return res
    if dry:
        res["ok"] = True
        res["changed"] = [str(p.relative_to(root)) for p, _ in plans]
        return res

    # 备份
    #
    # ★ 备份的是「还原后应该长什么样」——**不是**「这次要改的文件现在的样子」。
    #   2026-11-02 真事故：老补丁用户在（quest.zig 有 saveBattleLog），新版只需补
    #   build.zig，于是旧逻辑只备份了 build.zig → 点「还原」只倒 1 个文件 →
    #   其余 6 个还是补丁态 → git 永远脏 → 用户看到「还原也没用」。
    #   现在把**全部 7 个目标文件**都进备份；已经打过补丁的那些，先反推出干净版再存，
    #   这样「还原」永远能一次回到上游原文。
    stamp = time.strftime("%Y%m%d_%H%M%S")
    backup = root / f"remielle_patch_backup_{stamp}"
    tmpbak = root / f".remielle_patch_backup_{stamp}.tmp"
    try:
        # ★ 同一秒内连点两次「打补丁」会撞名：以前直接往同名目录里写（互相覆盖），
        #   改成 .tmp → rename 之后 rename 会因目标已存在而失败（WinError 183）。
        #   现在撞名就加 _2 / _3 后缀，一份备份都不丢。
        n = 2
        while backup.exists():
            backup = root / f"remielle_patch_backup_{stamp}_{n}"
            n += 1
        shutil.rmtree(tmpbak, ignore_errors=True)
        for rel in TARGET_RELS:
            p = root / rel
            if not p.is_file():
                res["error"] = f"缺文件：{rel}（这份 remielle 版本可能不一样）"
                shutil.rmtree(tmpbak, ignore_errors=True)
                return res
            clean = unpatched_text(rel, p.read_text(encoding="utf-8", errors="replace"))
            dst = tmpbak / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(clean, encoding="utf-8", newline="\n")
        tmpbak.rename(backup)          # 原子：要么整份备份在，要么没有
    except (OSError, PatchError) as e:
        shutil.rmtree(tmpbak, ignore_errors=True)
        res["error"] = f"备份失败，已放弃（没动源码）：{e}"
        return res
    res["backup"] = str(backup)

    # 写
    done: list[Path] = []
    try:
        for p, new in plans:
            p.write_text(new, encoding="utf-8", newline="\n")
            done.append(p)
    except OSError as e:
        for p in done:            # 回滚
            src = backup / p.relative_to(root)
            if src.is_file():
                shutil.copy2(src, p)
        res["error"] = f"写文件失败，已回滚：{e}"
        return res

    res["ok"] = True
    res["changed"] = [str(p.relative_to(root)) for p, _ in plans]
    return res


def revert(root: Path) -> dict:
    """把补丁撤干净（7 个目标文件全部回到上游原文）。

    ★ 2026-11-02 改：以前只从「最新那份备份」拷，而 apply 只备份「这次改的文件」——
      于是「老补丁 + 新版工具只需补 build.zig」的机器上，点还原只还原 1 个文件，
      另外 6 个还是补丁态 → git 永远报「有本地改动」→ 用户说「还原也没用」。
      现在**逐文件**在所有备份里找干净副本（新→旧），找不到就按补丁内容反向剔除。

    ★ 绝不碰用户自己的改动：只处理 TARGET_RELS 这 7 个文件；
      它们里面**非补丁的**改动（用户手改的）会保留下来，并在返回值里报给 UI。
    """
    cands = sorted(root.glob("remielle_patch_backup_*"), reverse=True)
    before = patched_files(root)
    restored: list[str] = []
    sources: dict[str, str] = {}
    errors: list[str] = []
    kept: list[str] = []      # 有用户自己的改动、且不在补丁区里 → 原样保留

    for rel in TARGET_RELS:
        p = root / rel
        if not p.is_file():
            continue
        # ★ 只处理「确实还带着补丁」的文件：没打补丁的文件一个字节都不碰
        #   （用户自己的改动必须原样留着，AGENTS.md 的规矩）。
        if not before.get(rel):
            continue
        cur = p.read_text(encoding="utf-8", errors="replace")

        # ① 首选「把补丁从**当前文件**里剔掉」：这样补丁区之外的用户改动会保留下来
        #    （例如用户自己往 player.zig 里加了别的代码）。
        best: str | None = None
        src_name = ""
        try:
            stripped = unpatched_text(rel, cur)
            if MARKERS[rel] not in stripped:
                best, src_name = stripped, "（按补丁内容反向剔除）"
        except PatchError:
            stripped = ""
        # ② 反剔除不干净（用户把那几行改得面目全非了）→ 用备份里的干净副本
        if best is None:
            for bk in cands:
                f = bk / rel
                if not f.is_file():
                    continue
                try:
                    txt = f.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                if MARKERS[rel] in txt:
                    continue          # 这份备份里也带着补丁，跳过
                best, src_name = txt, bk.name
                break

        if best is None:
            errors.append(f"{rel}: 找不到干净副本，也没法反推")
            continue
        if cur != best:
            try:
                p.write_text(best, encoding="utf-8", newline="\n")
                restored.append(rel)
                sources[rel] = src_name
            except OSError as e:
                errors.append(f"{rel}: {e}")

    after = patched_files(root)
    still = [rel for rel, v in after.items() if v]
    res = {"ok": not errors and not still, "restored": len(restored),
           "backup": str(cands[0]) if cands else "",
           "files": restored, "sources": sources,
           "stillPatched": still, "errors": errors}
    if errors:
        res["error"] = "；".join(errors)
    elif still:
        res["error"] = "还有文件没还原干净：" + "、".join(still)

    # ★ 还原不等于「git 就干净了」：这台机器上常有**非补丁**的本地改动
    #   （Calendar.zig 的 save_version / rmctl 的 ok: 输出）。必须如实说清楚，
    #   否则用户又会陷入「还原 → pull 失败 → 再还原」的死循环（2026-11-02 现场）。
    gi = git_info(root)
    if gi.get("isRepo"):
        other = [f for f in gi.get("dirtyFiles") or [] if f not in TARGET_RELS]
        res["gitDirty"] = gi.get("dirtyFiles") or []
        res["nonPatchChanges"] = other
    return res


ZIG_VERSION = "0.16.0"   # 必须和 remielle/build.zig.zon 的 minimum_zig_version 一致
ZIG_DIST = f"zig-x86_64-windows-{ZIG_VERSION}"
ZIG_URL = f"https://ziglang.org/download/{ZIG_VERSION}/{ZIG_DIST}.zip"


def find_zig(root: Path) -> str | None:
    """zig 探测：ZIG → PATH → remielle/.direnv → 工具自己的 _cache。"""
    env = os.environ.get("ZIG")
    if env and Path(env).is_file():
        return env
    on_path = shutil.which("zig")
    if on_path:
        return on_path
    for base in (root / ".direnv", Path(__file__).resolve().parent / "_cache" / "zig"):
        if base.is_dir():
            cands = sorted(base.glob("zig-*/zig.exe"), reverse=True)
            if cands:
                return str(cands[0])
    return None


def ensure_zig(root: Path, log=print, timeout: float = 300.0) -> str | None:
    """找不到 zig 就**自动下载**官方 0.16.0 到 `<remielle>/.direnv/`。

    ★ 为什么要内置（2026-11-01 用户问「内置能解决吗」）：
      朋友拿的是群友发的编译产物，没有 zig，``zig build`` 根本跑不起来。
      以前只报「没找到 zig」，用户不知道该干嘛。这里照 remielle 官方
      ``envrc.cmd`` 的做法自动把 zig 下到 ``.direnv``（和官方同一位置、同一版本），
      下完直接能用，不需要用户装任何东西。
    """
    got = find_zig(root)
    if got:
        return got

    direnv = root / ".direnv"
    log(f"[*] 没找到 zig，自动下载官方 {ZIG_VERSION}（约 50 MB，只需一次）…")
    try:
        direnv.mkdir(parents=True, exist_ok=True)
        zp = direnv / f"{ZIG_DIST}.zip"
        req = urllib.request.Request(ZIG_URL, headers={"User-Agent": "disc-tool-patch/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r, open(zp, "wb") as f:
            shutil.copyfileobj(r, f)
        with zipfile.ZipFile(zp) as z:
            z.extractall(direnv)
        zp.unlink(missing_ok=True)
    except Exception as e:  # noqa: BLE001
        log(f"[!] zig 下载/解压失败：{e}")
        log("    可以手动：① 装 zig 加进 PATH；"
            f"② 把 {ZIG_DIST}.zip 解压到 {direnv}")
        return None

    got = find_zig(root)
    if got:
        log(f"[+] zig 就绪：{got}")
    return got


def build(root: Path, timeout: float = 600.0) -> dict:
    """跑 zig build。返回 {ok, zig, output}"""
    zig = ensure_zig(root, log=lambda m: None)     # 没有就自动下载（约 50MB，只需一次）
    if not zig:
        return {"ok": False, "zig": "",
                "output": "没找到 zig，自动下载也失败了。"
                          "请检查网络，或手动装 zig 0.16.0 并加进 PATH。"}
    try:
        p = subprocess.run([zig, "build"], cwd=str(root), capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"ok": False, "zig": zig, "output": f"编译超时（>{timeout:.0f}s）"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "zig": zig, "output": str(e)}
    out = ((p.stdout or "") + (p.stderr or "")).strip()
    ok = p.returncode == 0

    # ★ 光看 returncode 不够（2026-11-01 朋友报「没找到 rmctl.exe」）：
    #   `zig build` 成功 ≠ rmctl.exe 一定在 zig-out\bin 里。要显式核对产物，
    #   不在就把编译输出一起抛给用户，别让人对着一句「没找到 rmctl」发懵。
    rmctl = root / "zig-out" / "bin" / "rmctl.exe"
    produced = rmctl.is_file()
    res = {"ok": ok, "zig": zig, "output": out[-4000:],
           "rmctl": str(rmctl) if produced else "", "rmctlOk": produced}
    if ok and not produced:
        res["ok"] = False
        res["output"] = (out + "\n\n[!] zig build 成功但没产出 rmctl.exe（" + str(rmctl) + "）").strip()
    return res


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="给 remielle 打「结算 pb 落盘」补丁")
    ap.add_argument("--status", action="store_true", help="只看状态")
    ap.add_argument("--dry", action="store_true", help="演练（不写文件）")
    ap.add_argument("--revert", action="store_true", help="从最近备份还原")
    ap.add_argument("--build", action="store_true", help="打完顺带 zig build")
    ap.add_argument("--remielle", default="", help="指定 remielle 目录")
    a = ap.parse_args()

    root = Path(a.remielle) if a.remielle else remielle_root()
    if not root:
        print("没找到 remielle 目录")
        sys.exit(1)
    print(f"remielle: {root}")
    st = status(root)
    print(f"状态: {st['detail']}")
    if a.status:
        sys.exit(0 if st["ok"] else 1)
    if a.revert:
        r = revert(root)
        print(r)
        sys.exit(0 if r["ok"] else 1)
    r = apply(root, dry=a.dry)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    if not r["ok"]:
        sys.exit(1)
    if a.build and not a.dry:
        b = build(root)
        print(f"\nzig build: {'OK' if b['ok'] else 'FAIL'}（{b['zig']}）")
        if not b["ok"]:
            print(b["output"])
            sys.exit(1)


# ------------------------------------------------------------------ 重启服务端

def server_running(root: Path | None = None) -> bool:
    """服务端在不在跑。**委托给 launch.server_running（全工具唯一实现）**。

    ★★ 2026-12-07：这里原来写死「看 UDP 15810」。新端（cecilia）没有 ctl，
      15810 永远不通 → 永远判「没在跑」→ /api/health 的 serverRunning、
      /api/remielle/server/status、重启服务端全都跟着错（还害得 launch.py 每次重编）。
      判端 + 端口口径只留一份：launch.server_running()。
    """
    try:
        from launch import server_running as _sr
        return bool(_sr(root))
    except Exception:  # noqa: BLE001
        return False


def _server_process_names(root: Path | None = None) -> list[str]:
    """这台机器上「服务端进程」叫什么名字（按端）。

    ★★ 2026-12-07：以前这里写死 remielle-gamesv（旧端 zig build serve-all 的产物）。
      新端（cecilia）是**单个 cecilia.exe serve**，进程名就叫 cecilia ——
      按旧名字去杀永远「本来就没在跑」，重启服务端等于没重启。
    """
    try:
        from launch import detect_edition
        ed = detect_edition(root)
    except Exception:  # noqa: BLE001
        ed = "legacy"
    if ed == "remielle2":
        return ["cecilia", "remielle"]
    return ["remielle-gamesv"]


def _running_server_pids(names: list[str]) -> list[str]:
    """这些名字里还有哪些进程活着（判「服务端停了没」用这个，别用端口）。

    ★ 端口判据在「刚 kill 完」那一刻不可靠：进程没了但端口还挂在 TIME_WAIT，
    netstat 里照样看得到 → 会误判成「没停下来」。进程名才是准的。
    """
    try:
        p = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-Process -Name " + ",".join(names) + " -ErrorAction SilentlyContinue | "
             "ForEach-Object { $_.Id }"],
            capture_output=True, text=True, timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return [x.strip() for x in (p.stdout or "").splitlines() if x.strip().isdigit()]
    except Exception:  # noqa: BLE001
        return []

def stop_server(root: Path | None = None) -> dict:
    """停掉服务端进程（按进程名 kill）。

    ★ 为什么用进程名而不是端口：旧端 zig build serve-all 起的 exe 路径在
      .zig-cache 里，每次编译 hash 都可能变，按路径记不准；
      新端虽然路径固定（zig-out/bin/cecilia.exe），但用户也可能从别处起。
    ★ 这是**强制杀**（不走优雅关闭），危局期数之类只存在内存里的东西会丢。
    """
    names = _server_process_names(root)
    try:
        p = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-Process -Name " + ",".join(names) + " -ErrorAction SilentlyContinue | "
             "ForEach-Object { $_.Id }"],
            capture_output=True, text=True, timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        pids = [x.strip() for x in (p.stdout or "").splitlines() if x.strip().isdigit()]
        if not pids:
            return {"ok": not server_running(root), "killed": [],
                    "detail": "服务端本来就没在跑"}
        subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-Process -Name " + ",".join(names) + " -ErrorAction SilentlyContinue | "
             "Stop-Process -Force"],
            capture_output=True, text=True, timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        # ★★ 2026-12-06：判「停了没」要**看进程**，不能看端口。
        #   进程刚 kill 掉，端口还挂在 TIME_WAIT（netstat 里还看得到），
        #   以前用 server_running()（查端口）判 → 误报「没停下来」
        #   → restart_server 直接放弃 → **改了期数却没重启**（用户报的现象）。
        #   正确判据：进程名还在不在。
        left = _running_server_pids(names)
        if left:
            time.sleep(1.5)
            left = _running_server_pids(names)
        return {"ok": not left, "killed": pids,
                "detail": f"已停止 {len(pids)} 个服务端进程（{','.join(names)}）"
                        + (f"（还有 {len(left)} 个没停掉）" if left else "")}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "killed": [], "detail": f"停止失败：{e}"}


def start_server(root: Path, wait_s: float = 90.0) -> dict:
    """起服务端（旧端 zig build serve-all / 新端 cecilia.exe serve），**带可见窗口**。"""
    zig = find_zig(root)
    if not zig:
        return {"ok": False, "detail": "没找到 zig，起不了服务端"}
    try:
        # python.exe + CREATE_NEW_CONSOLE：给用户一个**看得见**的服务端窗口
        #   （战斗伤害占比是打在 stderr 的，藏起来就没法看了）
        py = Path(sys.executable)
        pyc = py.with_name("python.exe")
        exe = str(pyc) if pyc.is_file() else str(py)
        console = Path(__file__).resolve().parent / "server_console.py"
        if console.is_file():
            log = root / f"server_{time.strftime('%Y%m%d_%H%M%S')}.err"
            cmd = [exe, str(console), "--zig", zig, "--remielle", str(root), "--log", str(log)]
        else:
            # 兜底：旧端 zig build serve-all（窗口就是我们自己这个，会跟着工具关掉）
            cmd = [zig, "build", "serve-all"]
        subprocess.Popen(
            cmd, cwd=str(root),
            creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
            close_fds=True,
        )
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": f"启动失败：{e}"}

    deadline = time.time() + wait_s
    while time.time() < deadline:
        time.sleep(2)
        # ★ 2026-12-07：必须带 root（按端挑端口），否则新端永远等不到 15810/udp
        if server_running(root):
            return {"ok": True, "detail": "服务端已就绪"}
    return {"ok": False, "detail": f"{wait_s:.0f} 秒内没等到服务端就绪"}


def restart_server_new_edition(root: Path, wait_s: float = 90.0) -> dict:
    """**新端（cecilia）**重启服务端：停 → 起 → 等就绪。

    ★ 为什么单独写一个：
    ① **zig 版本**：新端要 0.17.1（`build.zig.zon` 的 minimum_zig_version），
      而本机 PATH 上是 0.16.0 —— `find_zig()` 是 PATH 优先，会挑到 0.16.0 编不过。
      所以这里改用 `launch.find_zig()`（按 `build.zig.zon` 的版本挑）。
   ② **启动命令**：新端是单个 exe（`cecilia.exe serve`），没有 `zig build serve-all` 那个 run step。
   ③ **不需要编译**：服务端**就是那个 exe 本身**，改配置（.zon）不需要重新编译 ——
     只需重启进程让它重读配置。exe 不存在时才编。

    ★★ 语义（2026-12-06 用户明确）：**踢在线角色是必然结果，不是可选项**。
      上游 cecilia 没有 reload 命令（`src/commands/` 下 10 个命令文件里没有），
      配置是启动时读一次就常驻内存 → 改期数**必须**重启进程。
      所以这个函数直接重启，不做「要不要踢人」的权衡（那是没有意义的权衡）。

    返回 {ok, stop, start, detail, edition}
    """
    try:
        from launch import detect_edition, find_zig
    except Exception:  # noqa: BLE001
        detect_edition = None
        find_zig = None

    edition = detect_edition(root) if detect_edition else "remielle2"
    if edition != "remielle2":
        # 旧端走原路径（zig build serve-all）
        return dict(restart_server(root, wait_s), edition=edition)

    # ---- 停 ----
    st = stop_server(root)
    if not st.get("ok"):
        return {"ok": False, "stop": st, "start": None, "edition": edition,
                "detail": "停不掉旧服务端，已放弃（别让两个 cecilia 抢端口）"}

    # ---- 起 ----
    exe = root / "zig-out" / "bin" / "cecilia.exe"
    if not exe.is_file():
        alt = root / "zig-out" / "bin" / "remielle.exe"
        if alt.is_file():
            exe = alt
    if not exe.is_file():
        return {"ok": False, "stop": st, "start": None, "edition": edition,
                "detail": f"找不到服务端 exe（{root / 'zig-out' / 'bin'}），先编译一次"}

    # ★ 日志写到**工具自己的** logs 目录，不往 cecilia 源码树里丢文件
    #   （旧端 start_server 是丢在 root 下 —— 那是源码树，会被 git status 看见）。
    try:
        log_dir = Path(__file__).resolve().parent / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
    except Exception:  # noqa: BLE001
        log_dir = root
    log_path = log_dir / f"cecilia_{time.strftime('%Y%m%d_%H%M%S')}.err"
    try:
        # ★ cwd 必须是 root —— cecilia 是按**工作目录**找 cecilia.zon 的！
        #   cwd 不对 → 它读到的是别的目录的配置 → 改的期数不生效（而且不会报错）。
        proc = subprocess.Popen(
            [str(exe), "serve"],
            cwd=str(root),
            stdout=subprocess.DEVNULL,
            stderr=open(log_path, "ab"),
            creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
            close_fds=True,
        )
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "stop": st, "start": None, "edition": edition,
                "detail": f"启动失败：{e}"}

    # ---- 等就绪（按端挑端口）----
    deadline = time.time() + wait_s
    while time.time() < deadline:
        time.sleep(1.5)
        if server_running(root):
            return {"ok": True, "stop": st, "edition": edition,
                    "pid": proc.pid, "log": str(log_path),
                    "detail": "服务端已重启（已重读 cecilia.zon）"}

    try:
        proc.kill()
    except Exception:  # noqa: BLE001
        pass
    return {"ok": False, "stop": st, "start": None, "edition": edition,
            "log": str(log_path),
            "detail": f"{wait_s:.0f} 秒内没等到服务端就绪（看日志 {log_path}）"}

def restart_server(root: Path, wait_s: float = 90.0) -> dict:
    """停 → 起。返回 {ok, stop, start, detail}"""
    st = stop_server(root)
    if not st.get("ok"):
        return {"ok": False, "stop": st, "start": None,
                "detail": "停不掉旧服务端，已放弃（别让两个 gamesv 抢端口）"}
    sr = start_server(root, wait_s)
    return {"ok": bool(sr.get("ok")), "stop": st, "start": sr,
            "detail": sr.get("detail", "")}


# ------------------------------------------------------------------ 源码版本（git）

def git_info(root: Path) -> dict:
    """remielle 源码树的 git 状态：当前 commit / 分支 / 有没有本地改动。

    ★ 为什么需要（2026-11-01 用户问「朋友用的群友发的文件，就算编出来也是旧版」）：
      补丁只是「在现有源码上插入代码」——如果源码本身是旧的（没 pull 到
      对应客户端版本），编出来的服务端也是旧的，补丁跟着白打。
      这里把「你现在是什么版本、落后多少、有没有本地改动」摊开给用户看。
    """
    out = {"ok": False, "isRepo": False, "commit": "", "subject": "", "branch": "",
           "dirty": False, "dirtyFiles": [], "remote": "", "behind": None}
    if not (root / ".git").exists():
        return out
    out["isRepo"] = True

    def run(*args: str) -> str:
        try:
            r = subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=30,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return (r.stdout or "").strip() if r.returncode == 0 else ""
        except Exception:  # noqa: BLE001
            return ""

    def run_raw(*args: str) -> str:
        """不做 strip 的版本 —— `git status --porcelain` 的**首字符可能是空格**
        （` M path` 表示「工作区改动、未暂存」），一 strip 就把第一个字符吃掉，
        路径变成 `amesv/src/Server.zig`（2026-11-02 实测踩到，注释里写过一次
        但没真修：`run()` 的 .strip() 还在）。"""
        try:
            r = subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=30,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return (r.stdout or "") if r.returncode == 0 else ""
        except Exception:  # noqa: BLE001
            return ""

    out["commit"] = run("rev-parse", "--short", "HEAD")
    out["subject"] = run("log", "-1", "--pretty=%s")
    out["branch"] = run("rev-parse", "--abbrev-ref", "HEAD")
    out["remote"] = run("remote", "get-url", "origin")
    # ★ `git status --porcelain` 每行是 "XY<空格><path>"：前 2 字符是状态位，
    #   第 3 字符（索引 2）永远是空格，路径从索引 3 开始。
    #   必须用 run_raw()：整段 strip 会把第一行的状态位空格吃掉。
    st = run_raw("status", "--porcelain")
    files = []
    for ln in st.splitlines():
        if not ln.strip():
            continue
        # 状态位固定 2 字符，第 3 字符是空格，路径从索引 3 开始
        path = ln[3:].strip() if len(ln) > 3 else ln.strip()
        if path:
            files.append(path)
    # 补丁自身的备份目录不算「用户改动」（它只是工具留下的快照，可随时删）
    files = [f for f in files if not f.startswith("remielle_patch_backup_")]
    out["dirtyFiles"] = files[:30]
    out["dirty"] = bool(files)
    out["ok"] = True
    return out


def git_fetch_status(root: Path, timeout: float = 45.0) -> dict:
    """fetch 一下远端，看落后多少个提交（不合并、不改源码）。"""
    info = git_info(root)
    if not info["isRepo"]:
        return {"ok": False, "error": "不是 git 仓库，无法检查更新"}

    def run(*args: str) -> tuple[int, str]:
        try:
            r = subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=timeout,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return r.returncode, ((r.stdout or "") + (r.stderr or "")).strip()
        except Exception as e:  # noqa: BLE001
            return 1, str(e)

    code, msg = run("fetch", "--quiet", "origin")
    if code != 0:
        return {**info, "ok": False, "error": f"连不上远端（{msg[:200]}）—— 离线也能用，只是查不到新版本"}
    behind = run("rev-list", "--count", "HEAD..@{u}")
    if behind[0] == 0 and behind[1].isdigit():
        info["behind"] = int(behind[1])
    info["ok"] = True
    return info


def git_pull(root: Path, timeout: float = 120.0, allow_dirty_after_revert: bool = False) -> dict:
    """`git pull --ff-only`。有本地改动时会失败（这是对的 —— 别把用户改动冲掉）。

    ★ `allow_dirty_after_revert=True` 给 `update_and_build()` 用（2026-11-02 真事故）：
      revert() 只能还原**补丁改过的 7 个文件**，但用户机器上常常还有别的本地改动
      （实测：`gamesv/src/logic/Calendar.zig` 的 save_version/入口 id 修正、
      `rmctl/src/main.zig` 的 `ok:` 输出）。这些永远还原不掉，
      于是 pull 永远报"有本地改动"，用户点了「一键更新并编译」只能看到失败。
      但那个调用点**已经先 revert 过补丁**，剩下的改动就是用户自己的东西，
      这时应该**如实地当作"跳过 pull、继续打补丁+编译"**，而不是整体失败。
      —— 让流程卡死在这里，比"没拉最新"糟糕得多：用户连 rmctl.exe 都编不出来。
    """
    info = git_info(root)
    if not info["isRepo"]:
        return {"ok": False, "error": "不是 git 仓库"}
    if info["dirty"]:
        if allow_dirty_after_revert:
            return {"ok": False, "skipped": True,
                    "error": "", "dirtyFiles": info["dirtyFiles"],
                    "detail": "有非补丁的本地改动，跳过 git pull（不动你的改动），继续打补丁 + 编译。\n"
                              "涉及文件：" + "、".join(info["dirtyFiles"][:8])}
        # ★ 提示必须可执行（2026-11-02 现场）：朋友点了好几次「还原」，每次都
        #   还是这句「先点还原再更新」—— 因为真正卡住的可能是**不是补丁**的改动，
        #   或者还原根本没还原干净。这里把「哪些文件脏、是不是补丁文件」摊开说。
        left = patched_files(root)
        still = [rel for rel, v in left.items() if v]
        others = [f for f in info["dirtyFiles"] if f not in left]
        msg = "有本地改动（%d 个文件），git pull 会拒绝。\n" % len(info["dirtyFiles"])
        if still:
            msg += ("· 补丁还在：" + "、".join(still[:6]) + "\n"
                    "  → 点「还原」把它们撤掉；撤不掉就直接点「一键更新并编译」"
                    "（它会自己先还原，再打补丁 + 编译）。\n")
        if others:
            msg += ("· 不是补丁的改动：" + "、".join(others[:6]) + "\n"
                    "  这些是你（或群友给的源码）自己的改动，工具**不会**动它们；"
                    "它们不影响打补丁和编译，「一键更新并编译」会跳过 pull 继续做。\n")
        return {"ok": False, "error": msg.strip(),
                "dirtyFiles": info["dirtyFiles"],
                "patchedFiles": still, "nonPatchFiles": others}
    try:
        r = subprocess.run(["git", "-C", str(root), "pull", "--ff-only"],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}
    out = ((r.stdout or "") + (r.stderr or "")).strip()
    return {"ok": r.returncode == 0, "output": out[-2000:],
            "error": "" if r.returncode == 0 else out[-500:]}


def update_and_build(root: Path, log=print) -> dict:
    """一次性：还原补丁 → git pull → 重新打补丁 → 编译。

    ★ 这是给「有源码 + 有自己的 zig，但落后几个版本没编译」的朋友用的
      （2026-11-01 用户要求：「能直接读取到位置然后帮他 pull 然后编译吗」）。

    流程说明（顺序不能变）：
      1. 如果打过补丁 → 先从备份还原（否则 git pull 会因为本地改动被拒）
      2. `git pull --ff-only`（快进合并；有非补丁的本地改动会失败并原样报出来）
      3. 重新打补丁（新版本源码上重打；锚点变了会整体放弃，绝不写坏）
      4. `zig build`（zig 找不到会自动下载）
    """
    steps: list[dict] = []
    out = {"ok": False, "steps": steps, "error": ""}

    # 0) 前置
    st = status(root)
    if not st.get("hasBuildScript") or not st.get("hasGamesvSource"):
        out["error"] = st.get("detail") or "这不是能编译的 remielle 源码树"
        return out
    if not st.get("hasSource"):
        out["error"] = "找不到 quest.zig，无法确认是不是源码树"
        return out

    # 1) 只要还有补丁残留就先还原（不然 pull 会被本地改动挡住）
    #
    #    ★ 不能只判断 quest.zig 那一个标记（2026-11-02 现场）：
    #      「补丁只打了一半」时 st["patched"] 可能是 True 也可能 False，
    #      而真正的判据是 7 个文件里**有没有任何一个**带着补丁。
    if st.get("patchedFiles"):
        log("[1/4] 先还原补丁（否则 git pull 会被本地改动拒绝）…")
        rv = revert(root)
        steps.append({"step": "revert", **rv})
        if not rv.get("ok"):
            out["error"] = "还原补丁失败：" + str(rv.get("error"))
            return out
    else:
        steps.append({"step": "revert", "ok": True, "note": "没打过补丁，跳过"})

    # 2) pull
    # ★ 注意：revert 只能还原补丁改的那 7 个文件。用户机器上常有别的本地改动
    #   （Calendar.zig 的 save_version、rmctl 的 ok: 输出……），它们还原不掉，
    #   所以这里必须允许"脏也继续往下走"，否则整条链路必然卡死在 pull 上，
    #   而**补丁已经被撤掉了** —— 用户最后拿到的是"没补丁 + 没编译"的裸源码
    #   （2026-11-02 朋友实测：rmctl 用不了、战绩也没有，卡了两天）。
    log("[2/4] git pull …")
    pu = git_pull(root, allow_dirty_after_revert=True)
    steps.append({"step": "pull", **pu})
    pulled = bool(pu.get("ok"))
    if pu.get("skipped"):
        log("[2/4] 跳过 pull：" + str(pu.get("detail") or ""))
    elif not pulled:
        # 真失败（不是"有本地改动"）：也不许中断 —— 打补丁和编译跟 pull 无关，
        # 用户要的是"能用"，不是"必须最新"。pull 的失败原样记在 steps 里给人看。
        log("[2/4] pull 失败（继续打补丁 + 编译）：" + str(pu.get("error") or "")[:200])

    # 3) 重新打补丁
    log("[3/4] 在新源码上重新打补丁 …")
    ap = apply(root)
    steps.append({"step": "patch", **ap})
    if not ap.get("ok"):
        out["error"] = "补丁没打上：" + str(ap.get("error")) + \
                       "（源码可能改动较大，需要我适配这个版本）"
        return out

    # 4) 编译
    log("[4/4] zig build …")
    bd = build(root)
    steps.append({"step": "build", **bd})
    if not bd.get("ok"):
        out["error"] = "编译失败（见 build.output）"
        return out

    out["ok"] = True
    out["pulled"] = pulled
    if not pulled:
        out["note"] = ("没有拉取最新源码（" +
                       ("有非补丁的本地改动" if pu.get("skipped") else "pull 失败") +
                       "），但补丁和编译已经完成 —— 现在能用了。")
    out["info"] = git_info(root)
    return out
