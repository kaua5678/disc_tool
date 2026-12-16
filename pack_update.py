# -*- coding: utf-8 -*-
"""pack_update.py —— 打「增量更新包」并写 version.json（给 GitHub Release 用）。

## 两个产物，分工不同

    首次安装：disc_tool_portable_<ver>.zip   ← 46 MB，含 Python runtime（发一次就够）
    之后更新：update_<ver>.zip                ← 几百 KB，只含改动过的代码文件

用户机器上已经有 `runtime\`（Python 解释器），更新时**绝不能再下 46MB**。
所以更新包只装代码：.py / .html / .json / 图标等，不含 runtime / node_modules / 存档。

## version.json 长什么样

    {
      "version": "2026.11.01",
      "notes": "修了 xxx",
      "published": "2026-11-01T12:00:00",
      "file": "update_2026.11.01.zip",
      "sha256": "…",              ← 客户端校验，防止下到半截/被篡改
      "size": 123456,
      "minVersion": "0"           ← 低于这个版本的必须先装完整包
    }

客户端（`updater.py`）拉这个 json → 比版本 → 下载 zip → 校验 sha256 → 解压覆盖。

## 增量怎么算

对比 `_release/state.json`（上次发布时各文件的 sha256）与当前文件：
  - 新增 / 改动的 → 打包
  - 删掉的 → 记进 `removed` 列表，客户端解压后删掉
`--full` 可强制打包全部（第一次发布或改动太多时用）。

## 用法

    python pack_update.py                     # 打增量包（自动递增 patch 版本）
    python pack_update.py --version 2026.11.2 # 指定版本号
    python pack_update.py --full              # 全量（第一次发布用）
    python pack_update.py --notes "修了xx"    # 更新说明（会显示在客户端）
    python pack_update.py --publish           # 打完顺便 gh release 上传（需 gh CLI）
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RELEASE_DIR = ROOT / "_release"
STATE_PATH = RELEASE_DIR / "state.json"
VERSION_PATH = ROOT / "version.json"
CHANGELOG = RELEASE_DIR / "CHANGELOG.md"

# 更新包要包含的东西（代码 + 静态资源）
INCLUDE_FILES = [
    "index.html",
    "server.py",
    "server_console.py",
    "app.py",
    "updater.py",
    "create_shortcut.py",
    "launch.py",
    "locate.py",
    "remielle_patch.py",
    "remielle_patch_test.py",
    "stat_labels_test.py",
    "element_disc_roundtrip_test.py",
    "update_chain_test.py",
    "gear_io.py",
    # ★ 2026-11-19 补：11-14 那批「同时支持两代 remielle」的运行时模块以前**从来没进过**
    #   这个白名单 —— 打包发出去用户拿到新 server.py / gear_io.py，却没有这几个模块，
    #   新端读档、战绩包（/api/battle/pack/*）、重生成资源表全报 ModuleNotFoundError。
    "player_storage.py",
    "gear2_io.py",
    # 3.5.2 服务端战斗配装侧车（endbattle_*_loadout.json）只读解析
    "battlestats_io.py",
    # ★★ 2026-12-07：`migrate_legacy.py` 漏在白名单外了 —— server.py 的 /api/bin/upload
    #   会 `import migrate_legacy`（旧端档自动转新端）。用户装完增量包后点「导入 bin」
    #   就会 ModuleNotFoundError。**新增任何被 server 直接 import 的模块都要加进来**，
    #   `update_chain_test.py` 里有条静态扫描守着这条（别再漏）。
    "migrate_legacy.py",
    "template_tb.py",
    "battle_pack.py",
    "gen_usd.py",
    "build_data.py",
    "check_save.py",
    # 表外音擎 id 修复（2026-11-05）：服务端读档 panic 的兜底工具
    "fix_weapon.py",
    "weapon_id_test.py",
    "online_kick_test.py",
    "skin_test.py",
    "hadal.py",
    "kaysan_hadal_352.json",  # 无 server/ 源码的 3.5.2 运行包也需要入口及副本表
    # ★ 2026-12-06：新端危局改 .zon 的回归（新端能改危局、只改一行、defaults/ 不写）
    "hadal_new_edition_test.py",
    # ★ 2026-12-09（三）：防「走进死胡同」的回归（重启 / 起服务端 / 判活着 都不许按端分叉）
    "no_dead_end_test.py",
    "battle_store.py",
    "cleanup.py",
    "pb.py",
    "pack_portable.py",
    "pack_update.py",
    "fetch_weapon_names.py",
    "data.json",
    "version.json",
    "start.bat",
    "play.bat",
    "create_icon.bat",
    "README.md",
    "make_shortcut.bat",
    # ★ 2026-12-07：`default_save.bin` 已换成**新端 v15**；旧端样本另放 `default_save_legacy.bin`
    #   （只给旧端测试/沙箱用，别当种子档发出去 —— 用户要求「默认直接就是新端」）。
    "default_save.bin",
    # ★ 2026-12-08：交接里的四个现象（启动卡死 / uid 非法 / exe 认错 / 旧端档）的回归。
    #   它用到 `default_save_legacy.bin`（旧端样本）—— 那个文件**故意不在包里**（本地测试夹具）。
    #   所以这个测试在**没装 default_save_legacy.bin 的机器上**会自动跳过那条断言（它自己判）。
    "handoff_2026_12_08_test.py",
    # ★ 2026-12-08：「服务端没装好也能改盘导出」的回归。
    #   它用到 `default_save_legacy.bin`（旧端样本）—— 那个文件**故意不在包里**（本地夹具），
    #   所以在**没装它的机器上**会自动跳过那条断言（它自己判）。
    "server_missing_test.py",
]
INCLUDE_DIRS = ["assets", "docs", "analytics"]
# ★ 增量包排除这些大体积静态资源（头像图集 24MB / 旧图备份 13MB）。
#   它们只在「新增角色」时才变，而且**完整包**里已经带了。
#   增量包里带它们会让每次小改动都变成 39MB —— 完全违背"增量"的意义。
#   真要更新图片：发一次完整包，或用 --with-assets 强制带。
BIG_ASSET_DIRS = {"avatars"}
# 这些是历史遗留的旧图备份，任何包都不该带（白占 13MB）
DEAD_DIRS = {"_old_avatars_wiki", "_old_avatars_wrongsize", "_old_avatars", "_backup"}
# 这些永远不进更新包
SKIP_NAMES = {"__pycache__", "node_modules", ".git", ".workbuddy", "_release",
              "_cache", "_portable_staging", ".app_profile", "backups",
              # 自动探测出来的路径缓存（本机相关，绝不能发给别人）
              ".locate_cache.json", "locate_test.py", "paths_test.py"}
SKIP_SUFFIX = {".pyc", ".pyo", ".tmp", ".log"}

# ★★ 私人物件：**永远不进包**（2026-11-19 作者明确要求）
#   这些是开发过程记录，发给用户没用，还带着本机绝对路径和内部结论。
#   pack_portable.py 里有一份**同名同内容**的常量 —— 改这里必须同步改那边
#   （两个脚本各有自己的白名单，历史上就因为漏同步踩过）。
PRIVATE_FILES = {
    "AGENTS.md",                                  # 给后续 agent 的内部约定（含本机路径）
    "docs/RELEASE.md",                            # 发版流程
    "docs/HANDOFF-combat-analysis-project.md",    # 交接提示词
    "docs/reshade-dlss.md",                       # 本机 ReShade / DLSS 折腾笔记
    "docs/battle-stage-buffs.md",                 # 战斗阶段 buff 研究笔记
    "docs/sunbringer_parryaid_gash.md",           # 别人的数据源上扒的残痕值研究
    "docs/sunbringer_parryaid_gash.csv",
}
PRIVATE_PREFIXES = ("docs/devlog/",)               # 每日工作日志（只追加，不覆盖）


def is_private(rel: str) -> bool:
    """这个相对路径是不是私人物件（不进任何分发包）。"""
    rel = str(rel).replace("\\", "/")
    return rel in PRIVATE_FILES or rel.startswith(PRIVATE_PREFIXES)

# ★ 「核心文件」= 每次都整份带上的代码（2026-11-02 修的致命坑）。
#
#   以前的增量包只装「相对上一版改过的文件」，而 updater 只下载**最新那一个** zip，
#   不做链式补装。于是停在 11.16 的人直接跳到 11.18 时：
#       index.html / server.py 是 11.18 的（这个包里有），
#       remielle_patch.py 还是 11.15 的（11.17 改过，但 11.18 的包没带）。
#   → 界面是新的、行为是旧的。用户报「还原也没用」，而我盯着最新代码怎么都复现不出来
#     ——因为磁盘上跑的根本不是这份代码。
#
#   现在：核心文件（除大图之外的**全部代码 + 资源表**）每次整包重发（实测约 380 KB），
#   和 46 MB 的完整包比仍是零头，但换来「装完一定是同一个版本」。
#   大图（assets/discs）和 docs/devlog 仍走增量，它们不影响运行逻辑。
# ★ 2026-11-28 补 assets/avatars/：新角色头像**必须**发出去（否则新角色显示成首字占位），
#   但 24MB 的旧头像不能每次重发。现在的规则是「大图只发**变过的**」：
#   collect() 照样扫（要算哈希才知道变没变），plan_changes() 里靠 core 排除掉未变的那批。
CORE_EXCLUDE_PREFIXES = ("assets/discs/", "assets/avatars/", "docs/")


# 用户本机的私有文件：更新时绝不能碰（也不参与哈希比较）
USER_DATA = {"config.json", "battle_history.json", "manifest.json"}


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def collect(with_assets: bool = True) -> dict[str, Path]:
    """要发布的文件 → {相对路径: 绝对路径}

    ★ 2026-11-28：**大图（assets/avatars）总是扫描**，只是增量模式最终只把
      「相对上一版变过的」打进包（见 plan_changes）。以前这里直接跳过整个目录，
      于是「新增角色头像」这种**必须随包发**的东西永远进不去，
      用户装完新版看不到新角色头像（显示成首字占位），还以为图没抓到。
    with_assets=True 时连**没变过的**大图也带上（发完整包 / 换图用）。
    """
    out: dict[str, Path] = {}
    for name in INCLUDE_FILES:
        if is_private(name):
            continue
        p = ROOT / name
        if p.is_file():
            out[name] = p
    for d in INCLUDE_DIRS:
        base = ROOT / d
        if not base.is_dir():
            continue
        for item in base.rglob("*"):
            if not item.is_file():
                continue
            rel = item.relative_to(ROOT)
            if is_private(str(rel).replace("\\", "/")):
                continue
            if any(part in SKIP_NAMES for part in rel.parts):
                continue
            if any(part in DEAD_DIRS for part in rel.parts):
                continue      # 旧图备份，永不打包
            if item.suffix.lower() in SKIP_SUFFIX:
                continue
            out[str(rel).replace("\\", "/")] = item
    return out


# ---------------------------------------------------------------- 版本号
#
# ★★ 2026-12-01 最终口径（用户拍板）：**继续用 <年>.<月>.<序号>，2026.11.x**。
#
#   中间试过「按游戏版本号」（3.5.0.0 / 3.5.0.1），**已撤回**：
#   老 updater 的 _newer() 是逐段比数字的，`[3,5,0,1] < [2026,11,36,0]` ——
#   已经装着 2026.11.x 的机器会认为 3.5.0.x 更旧，**永远收不到更新**。
#   迁移要「先发过渡版、等大家装上、再切」三步，实操上太容易翻车（真翻过一次：
#   两个 release 连着发，过渡版当 latest 的时间窗口只有 4 分钟，谁都没看到）。
#   用户结论：不折腾了，继续用 2026 版本号。
#
#   → **不要再改成游戏版本号**。真要改，前提是「先发一版过渡、等所有用户确认升级完、
#     再切换」，并且要接受有人会卡在中间版本上。
# ★★★ 2026-12-09（真事故，用户报「朋友还是 11.52，说我没推送」）：
#   **旧版更新器拼出来的下载地址是 raw 路径** —— 以前的 `_zip_url` 是「version.json 在哪，
#   包就在同目录」，这对 raw.githubusercontent **不成立**（raw 上没有 zip）→ 用户永远 404、
#   永远停在旧版本。新版已修 `_zip_url`；但**已经在用旧版的机器**还得靠旧逻辑升一次。
#   ⇒ 发版时**必须把 `update_<ver>.zip` 同时放进仓库根**（GitHub contents API 提交/覆盖），
#     旧客户端从 raw 也能下到包、自己升上来。见 docs/RELEASE.md。
REPO_MIRROR_NOTE = True


def bump(ver: str) -> str:
    """2026.11.36 → 2026.11.37（只动最后一段）。

    ★ 万一拿到的是「游戏版本号」那种（3.5.0.0），第一段是个位数 → 当成脏数据，
      回到 2026.<当前月>.<序号> 继续，别让它污染版本序列。
    """
    parts = str(ver).split(".")
    try:
        first = int(parts[0])
    except (ValueError, IndexError):
        first = 0
    if first < 1000:
        # 不是 2026.x 那种年月方案（多半是之前试过的 3.5.0.x）。
        # ★ 别用当前日期推（会从 2026.11.37 跳成 2026.12.0，把序列断掉）：
        #   直接回到「上一个 2026.x 版本 +1」，优先问 _release/state.json。
        prev = ""
        try:
            prev = str(json.loads(STATE_PATH.read_text(encoding="utf-8")).get("version") or "")
        except (json.JSONDecodeError, UnicodeDecodeError, OSError):
            prev = ""
        if prev and int(prev.split(".")[0]) >= 1000:
            parts2 = prev.split(".")
            try:
                return ".".join(parts2[:-1] + [str(int(parts2[-1]) + 1)])
            except (ValueError, IndexError):
                return prev
        # 实在没有参照就退回当前年月（正常不会走到）
        return time.strftime("%Y.%m") + ".0"
    try:
        parts[-1] = str(int(parts[-1]) + 1)
    except (ValueError, IndexError):
        parts.append("1")
    return ".".join(parts)


def plan_changes(files: dict[str, Path], cur: dict[str, str], prev: dict[str, str],
                 *, first_release: bool, with_assets: bool = False) -> tuple[list[str], list[str]]:
    """算这一版要打包哪些文件、删掉哪些。返回 (changed, removed)。

    ★ 核心文件（除大图和 docs 外的全部代码）**每次都整包重发**。
      2026-11-02 真事故：老增量包只装「相对上一版改过的文件」，而客户端只下载
      最新那一个 zip、不做链式补装 —— 停在 11.16 直跳 11.18 的人拿到的是
      「11.18 的 index.html + 11.15 的 remielle_patch.py」。界面显示有某个功能，
      跑的却是旧代码，用户报的 bug 与源码完全对不上，**根本没法复现**。
      核心文件才 380 KB 左右，比 46 MB 完整包仍是零头，换来「装完一定是同一版」。
    """
    if first_release:
        return sorted(files), []

    scanned_now = set(files)
    big_prefixes = tuple(f"assets/{d}/" for d in (BIG_ASSET_DIRS | DEAD_DIRS))

    def in_scope(rel: str) -> bool:
        # 私人物件（AGENTS.md / docs/devlog / docs/RELEASE.md …）永远不进包，
        # 也永远不该被客户端删：老 state.json 里可能残留它们的哈希
        # （2026-11-23 真踩到：state.json 里躺着一堆 devlog，removed 把它们全列了，
        #  客户端更新时会去 unlink 一堆本机根本没有的路径 —— 纯噪音）。
        if is_private(rel):
            return False
        if with_assets:
            return True
        return not rel.startswith(big_prefixes)

    changed = [rel for rel, h in cur.items() if prev.get(rel) != h]
    removed = [rel for rel in prev if rel not in scanned_now and in_scope(rel)]
    core = [rel for rel in files if not rel.startswith(CORE_EXCLUDE_PREFIXES)]
    return sorted(set(changed) | set(core)), sorted(removed)


def main() -> int:
    ap = argparse.ArgumentParser(description="打增量更新包")
    ap.add_argument("--version", default="", help="版本号（默认自动递增）")
    ap.add_argument("--notes", default="", help="更新说明")
    ap.add_argument("--full", action="store_true", help="全量打包（忽略上次状态）")
    ap.add_argument("--publish", action="store_true", help="打完用 gh 上传到 Release")
    ap.add_argument("--with-assets", action="store_true", help="增量包里也带头像等大图（体积大）")
    args = ap.parse_args()

    RELEASE_DIR.mkdir(exist_ok=True)
    state = {"version": "0", "files": {}, "removed": []}
    if STATE_PATH.is_file():
        try:
            state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass

    # —— 顺序很重要 ——
    #  ① 先定版本号
    #  ② 把 version.json 写成"这一版"（否则包里带的是上一版，用户更新完版本号还是旧的）
    #  ③ 收集文件 + 算哈希
    #  ④ 算增量
    #  ⑤ 打 zip
    version = args.version or bump(str(state.get("version") or "0.0.0"))
    out_name = f"update_{version}.zip"
    out_path = RELEASE_DIR / out_name

    first_release = bool(args.full or not state.get("files"))
    pre = {
        "version": version,
        "notes": args.notes or "",
        "published": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "file": out_name,
        "sha256": "",          # 打包后补
        "size": 0,             # 打包后补
        "minVersion": state.get("minVersion", "0"),
        "full": first_release,
    }
    VERSION_PATH.write_text(json.dumps(pre, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    files = collect(with_assets=(args.full or args.with_assets))
    cur = {rel: sha256(p) for rel, p in files.items()}

    # 计算增量
    # ★ 只有「这次真的扫描了那批文件」才能判定它被删除。
    #   增量模式为了控制体积不扫大图（BIG_ASSET_DIRS），若拿它和上次全量快照比，
    #   那些图会被算成"删除"——用户更新后头像全没了（真踩过）。
    changed, removed = plan_changes(files, cur, state.get("files") or {},
                                    first_release=first_release,
                                    with_assets=args.with_assets)

    if not changed and not removed:
        print("[i] 没有改动，不用发版。")
        return 0

    # 打包（只放改动文件）
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for rel in changed:
            z.write(files[rel], rel)
        if removed:
            z.writestr("_removed.json", json.dumps(removed, ensure_ascii=False, indent=1))

    digest = sha256(out_path)
    size = out_path.stat().st_size

    meta = {
        "version": version,
        "notes": args.notes or f"更新 {len(changed)} 个文件" + (f"，删除 {len(removed)} 个" if removed else ""),
        "published": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "file": out_name,
        "sha256": digest,
        "size": size,
        "minVersion": state.get("minVersion", "0"),
        "full": bool(args.full or not state.get("files")),
        # ★ 核心文件清单（相对路径 → sha256）。客户端的 updater 装完会按它自检，
        #   一旦发现「某个文件还是旧版」就明说，而不是让人对着自相矛盾的界面猜
        #   （2026-11-02：朋友那台就是「新界面 + 旧 remielle_patch.py」，
        #    我盯着最新代码怎么也复现不出他截图里的行为）。
        #
        #   ⚠ 必须排除 version.json 自己：客户端装完会用「远端 meta + updated 时间戳」
        #     重写本地那份（`updater.apply_update` 的既定行为），内容天然和包里不同。
        #     把它列进清单 = 每次更新都自检报「version.json 还是旧的」→ 假警报
        #     （2026-11-02 真升级演练抓到的）。
        "core": {rel: cur[rel] for rel in sorted(cur)
                 if not rel.startswith(CORE_EXCLUDE_PREFIXES)
                 and rel != "version.json"},
    }
    VERSION_PATH.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 状态落盘（下次算增量用）
    # 状态 = 本次扫描到的 + 上次有但这次没扫的（大图等，保留它们的哈希备查）
    merged = dict(cur)
    if not (args.full or args.with_assets):
        for rel, h in (state.get("files") or {}).items():
            # 私人物件不进 merged：否则下次它们永远算「上次有、这次没扫到」
            if rel not in merged and not is_private(rel):
                merged[rel] = h
    STATE_PATH.write_text(json.dumps(
        {"version": version, "files": merged, "removed": removed},
        ensure_ascii=False, indent=1), encoding="utf-8")

    # 追加 changelog
    with CHANGELOG.open("a", encoding="utf-8") as f:
        f.write(f"\n## {version}  ({meta['published']})\n\n{meta['notes']}\n")

    print(f"[+] 版本 {version}")
    print(f"    改动 {len(changed)} 个文件" + (f"，删除 {len(removed)} 个" if removed else ""))
    print(f"    包: {out_path}  ({size / 1024:.0f} KB)")
    print(f"    sha256: {digest[:16]}…")
    for rel in changed[:12]:
        print(f"      + {rel}")
    if len(changed) > 12:
        print(f"      … 还有 {len(changed) - 12} 个")

    if args.publish:
        print("\n[*] 上传到 GitHub Release …")
        r = subprocess.run(
            ["gh", "release", "create", f"v{version}", str(out_path),
             "--title", f"v{version}", "--notes", meta["notes"]],
            cwd=str(ROOT))
        if r.returncode != 0:
            print("[!] gh 上传失败。检查 gh auth login，或手动上传到 Release。")
            return 1
        print(f"[+] 已发布 v{version}")

    print("\n下一步：把这两个文件传到 GitHub Release")
    print(f"  {out_path.name}")
    print(f"  version.json   ← 客户端靠它判断有没有新版")
    return 0


if __name__ == "__main__":
    sys.exit(main())
