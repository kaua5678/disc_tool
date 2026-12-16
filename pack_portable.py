#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pack_portable.py — 打一个「内置 Python、免安装」的便携包（给没装 Python 的朋友用）。

打出来的 zip 解压即用：
    disc_tool/
      runtime/python.exe ...        ← 官方 embeddable 包（不写注册表、不碰系统 PATH）
      start.bat                     ← 双击即跑，优先用 runtime\python.exe
      index.html / server.py / gear_io.py / data.json / assets/ ...

为什么用 embeddable 包：它就是个 zip 解压出来的独立解释器（约 16 MB 解压后），
自带标准库（python310.zip），不需要 pip、不需要任何第三方库 —— 这个工具的
Python 侧只用 json/os/re/struct/http.server 这些标准库。

用法：
    python pack_portable.py                     # 输出到上级目录 disc_tool_portable_<版本>.zip
    python pack_portable.py --out D:\\xx.zip
    python pack_portable.py --embedded-zip <本地 python-3.10.11-embed-amd64.zip>
       （不给 --embedded-zip 时自动从 python.org 下载，缓存在 _cache/ 里）
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / "_cache"
EMBED_URL = "https://www.python.org/ftp/python/3.10.11/python-3.10.11-embed-amd64.zip"
EMBED_NAME = "python-3.10.11-embed-amd64.zip"

# 运行时真正需要的文件（故意不含 node_modules / __pycache__ / 抓包 html / 测试脚本）
RUNTIME_FILES = [
    "index.html",
    "server.py",
    "gear_io.py",
    # ★ 2026-11-19 补：11-14 两代 remielle 的运行时模块（以前漏了 → 装完就 ModuleNotFoundError）
    "player_storage.py",
    "migrate_legacy.py",
    "gear2_io.py",
    # 3.5.2 服务端战斗配装侧车（endbattle_*_loadout.json）只读解析
    "battlestats_io.py",
    "template_tb.py",
    "battle_pack.py",
    "gen_usd.py",
    "locate.py",
    "remielle_patch.py",
    "remielle_patch_test.py",
    "launch.py",
    "server_console.py",
    "updater.py",
    "pack_update.py",
    "version.json",
    "app.py",
    "create_shortcut.py",
    "build_data.py",
    "check_save.py",
    # 表外音擎 id 修复（2026-11-05）：服务端读档 panic 的兜底工具
    "fix_weapon.py",
    "online_kick_test.py",
    "hadal.py",
    "kaysan_hadal_352.json",  # 无 server/ 源码的 3.5.2 运行包也需要入口及副本表
    "battle_store.py",
    "cleanup.py",
    "fetch_weapon_names.py",
    "pb.py",
    "data.json",
    # ★ 2026-12-07：`default_save.bin` 已换成**新端 v15**；旧端样本另放 `default_save_legacy.bin`
    #   （只给旧端测试/沙箱用，别当种子档发出去 —— 用户要求「默认直接就是新端」）。
    "default_save.bin",
    "test_create.json",
    "start.bat",
    "play.bat",
    "create_icon.bat",
    "README.md",
    "make_shortcut.bat",
    "locate_test.py",
    "paths_test.py",
    # 给拿到源码的人跑回归用（remielle_patch_test 早就在，update_chain_test 是 2026-11-02 新增）
    "update_chain_test.py",
    # 元素伤 id 回归（2026-11-04 用户朋友报「选电伤变以太伤」）
    "stat_labels_test.py",
    "element_disc_roundtrip_test.py",
    "bin_roundtrip_test.py",
]
RUNTIME_DIRS = ["assets", "docs", "analytics"]
# 这些即使在上面的目录里也不要（抓包/html 存档/缓存）
SKIP_NAMES = {"__pycache__", "node_modules", ".workbuddy", ".git", "manifest.json",
              ".weapon_names_fetch.json",
              # 本机路径缓存（自动探测结果）：发给别人会指向我的盘
              ".locate_cache.json"}

# ★★ 私人物件：**永远不进包**（2026-11-19 作者明确要求）
#   与 pack_update.py 里的同名常量**必须保持一致**（两个脚本各有自己的白名单）。
PRIVATE_FILES = {
    "AGENTS.md",
    "docs/RELEASE.md",
    "docs/HANDOFF-combat-analysis-project.md",
    "docs/reshade-dlss.md",
    "docs/battle-stage-buffs.md",
    "docs/sunbringer_parryaid_gash.md",
    "docs/sunbringer_parryaid_gash.csv",
}
PRIVATE_PREFIXES = ("docs/devlog/",)


def is_private(rel: str) -> bool:
    """这个相对路径是不是私人物件（不进任何分发包）。"""
    rel = str(rel).replace("\\", "/")
    return rel in PRIVATE_FILES or rel.startswith(PRIVATE_PREFIXES)


def embed_zip(local: str | None) -> Path:
    if local:
        p = Path(local)
        if not p.exists():
            sys.exit(f"找不到 embeddable 包：{p}")
        return p
    CACHE.mkdir(exist_ok=True)
    p = CACHE / EMBED_NAME
    if p.exists() and p.stat().st_size > 5_000_000:
        print(f"用缓存：{p}")
        return p
    print(f"下载 {EMBED_URL} …")
    r = subprocess.run(["curl", "-sL", "-m", "300", "-o", str(p), EMBED_URL])
    if r.returncode != 0 or not p.exists() or p.stat().st_size < 5_000_000:
        sys.exit("下载失败（检查网络，或用 --embedded-zip 指定本地包）")
    print(f"  -> {p} ({p.stat().st_size / 1048576:.1f} MB)")
    return p


def copy_tool(dest: Path) -> None:
    for name in RUNTIME_FILES:
        if is_private(name):
            continue
        src = ROOT / name
        if src.exists():
            shutil.copy2(src, dest / name)
        else:
            print(f"  [warn] 缺少 {name}（跳过）")
    for name in RUNTIME_DIRS:
        src = ROOT / name
        if not src.is_dir():
            continue
        for item in src.rglob("*"):
            if not item.is_file():
                continue
            rel = item.relative_to(src)
            if is_private(str(Path(name) / rel).replace("\\", "/")) or is_private(str(rel).replace("\\", "/")):
                continue
            if any(part in SKIP_NAMES for part in rel.parts) or item.name in SKIP_NAMES:
                continue
            target = dest / name / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)


def unpack_runtime(dest: Path, zpath: Path) -> None:
    rt = dest / "runtime"
    rt.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zpath) as z:
        z.extractall(rt)
    # _pth：". " = runtime 自己，"." 的上级 = 工具根（server.py / gear_io.py 在这）。
    # embeddable 包默认只有 "python310.zip" + "."，不加 ".." 会 import 不到工具自己的模块。
    (rt / "python310._pth").write_text("python310.zip\r\n.\r\n..\r\n", encoding="utf-8", newline="")


def main() -> int:
    ap = argparse.ArgumentParser(description="打内置 Python 的便携包")
    ap.add_argument("--out", type=Path, default=None, help="输出 zip 路径")
    ap.add_argument("--embedded-zip", default=None, help="本地 embeddable 包（不给就自动下载）")
    ap.add_argument("--keep-staging", action="store_true", help="保留解压出来的 staging 目录")
    args = ap.parse_args()

    version = "unknown"
    try:
        version = json.loads((ROOT / "data.json").read_text(encoding="utf-8")).get("version") or "unknown"
    except Exception:  # noqa: BLE001
        pass
    out = args.out or (ROOT.parent / f"disc_tool_portable_{version}.zip")

    staging = ROOT.parent / "_portable_staging"
    if staging.exists():
        shutil.rmtree(staging)
    pkg = staging / "disc_tool"
    pkg.mkdir(parents=True)

    print("拷贝工具文件 …")
    copy_tool(pkg)
    print("解压内置 Python …")
    unpack_runtime(pkg, embed_zip(args.embedded_zip))

    total = sum(f.stat().st_size for f in pkg.rglob("*") if f.is_file())
    count = sum(1 for f in pkg.rglob("*") if f.is_file())
    print(f"  staging: {total / 1048576:.1f} MB / {count} 个文件")

    if out.exists():
        out.unlink()
    print(f"压缩 -> {out}")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for f in pkg.rglob("*"):
            if f.is_file():
                z.write(f, f.relative_to(staging))

    print(f"完成：{out}  ({out.stat().st_size / 1048576:.1f} MB)")
    if not args.keep_staging:
        shutil.rmtree(staging, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
