# -*- coding: utf-8 -*-
"""fetch_nanoka_assets.py —— 从 nanoka 补抓缺失的角色头像 / 套装图标。

## 为什么要单独一个脚本

`fetch_wiki_assets.py` 走的是 wiki（`Special:FilePath/角色头像-<短名>.png`），
但**新角色/新套装在 wiki 上往往还没有图**（wiki 更新落后于测试服/私服）。
nanoka（zzz.nanoka.cc）的数据更全，且是结构化 JSON，适合补漏。

## nanoka 的数据地址

页面 HTML 里带 SvelteKit 预取数据，形如：

    https://static.nanoka.cc/zzz/<版本>+<build>/character.json
    https://static.nanoka.cc/zzz/<版本>+<build>/equipment.json
    https://static.nanoka.cc/zzz/<版本>+<build>/weapon.json

版本号会随更新变，所以脚本**先从首页 HTML 里正则抠出当前前缀**，不硬编码。
图片本身通常也在同一个 CDN 下（`.../<id>.webp` 之类），脚本会试几种常见路径。

## 用法

    python fetch_nanoka_assets.py            # 只补缺的（安全，已存在的跳过）
    python fetch_nanoka_assets.py --force    # 全部重抓
    python fetch_nanoka_assets.py --dry-run  # 只打印会抓什么，不下载

## 礼貌抓取

一次只发少量请求（列表 2~3 个 + 每个图 1 个），失败重试 2 次、间隔 3s，单线程。
不要改成多线程/遍历全部实体 —— 我们只需要补几个漏的。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) disc_tool/1.0"
HOME = "https://zzz.nanoka.cc/"


def get(url: str, timeout: float = 25.0, retries: int = 2) -> bytes | None:
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as e:
            if attempt < retries:
                time.sleep(3)
                continue
            print(f"    [x] {url.split('/')[-1]} 失败: {e}")
            return None
    return None


def find_data_prefix() -> str | None:
    """从首页 HTML 里抠出 static.nanoka.cc 的数据前缀（含版本+build）。"""
    html = get(HOME)
    if not html:
        return None
    text = html.decode("utf-8", errors="replace")
    m = re.search(r"https://static\.nanoka\.cc/zzz/[^\"']+?/(?=character\.json)", text)
    if m:
        return m.group(0)
    # 退路：任意 zzz/<ver>/ 前缀
    m = re.search(r"(https://static\.nanoka\.cc/zzz/[0-9a-zA-Z\.\+\-]+/)", text)
    return m.group(1) if m else None


def fetch_json(url: str) -> dict | None:
    raw = get(url)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


# ---------------------------------------------------------------- 图片地址猜测

def try_images(prefix: str, kind: str, eid: str) -> bytes | None:
    """按几种常见命名试抓一张图。kind: avatar / disc / weapon。"""
    # nanoka 的静态资源可能在这些路径下；按命中率排序，命中即停
    candidates = []
    if kind == "avatar":
        candidates += [
            f"{prefix}avatar/{eid}.webp",
            f"{prefix}avatar/{eid}.png",
            f"{prefix}character/{eid}.webp",
            f"{prefix}characters/{eid}.webp",
        ]
    elif kind == "disc":
        candidates += [
            f"{prefix}equipment/{eid}.webp",
            f"{prefix}equipment/{eid}.png",
            f"{prefix}disc/{eid}.webp",
        ]
    for u in candidates:
        data = get(u, timeout=20, retries=0)
        if data and len(data) > 800:      # 太小的多半是 404 页
            return data
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description="从 nanoka 补抓缺失图片")
    ap.add_argument("--force", action="store_true", help="已存在的也重抓")
    ap.add_argument("--dry-run", action="store_true", help="只说要抓什么")
    args = ap.parse_args()

    print("[*] 探测 nanoka 数据前缀 …")
    prefix = find_data_prefix()
    if not prefix:
        print("[!] 探测失败：拿不到 static.nanoka.cc 前缀。")
        print("    可能站点结构变了，或网络不通。")
        return 1
    print(f"    前缀: {prefix}")

    data = json.loads((ROOT / "data.json").read_text(encoding="utf-8-sig"))

    # ---- 找缺失项 ----
    missing_avatars = []
    for a in data.get("agents", []):
        p = ASSETS / "avatars" / f"{a['name']}.png"
        if args.force or not p.is_file():
            missing_avatars.append(a)

    missing_discs = []
    for s in data.get("suits", []):
        p = ASSETS / "discs" / f"{s['id']}.png"
        if args.force or not p.is_file():
            missing_discs.append(s)

    print(f"[*] 缺头像 {len(missing_avatars)} 个，缺套装图 {len(missing_discs)} 个")
    if not missing_avatars and not missing_discs:
        print("[+] 都不缺，不用抓。")
        return 0

    for a in missing_avatars:
        print(f"    头像: {a['id']} {a['name']}")
    for s in missing_discs:
        print(f"    套装: {s['id']} {s.get('name')}")

    if args.dry_run:
        print("\n(--dry-run：到此为止)")
        return 0

    # ---- 抓角色图（用 nanoka 的 character.json 确认 id 存在，再试图）----
    char_json = fetch_json(f"{prefix}character.json") or {}
    equip_json = fetch_json(f"{prefix}equipment.json") or {}
    print(f"[*] nanoka 数据：角色 {len(char_json)} 条，装备 {len(equip_json)} 条")

    ok = 0
    for a in missing_avatars:
        aid = str(a["id"])
        if aid not in char_json:
            print(f"[-] {aid} {a['name']}: nanoka 没有这个角色，跳过")
            continue
        print(f"[*] 抓 {aid} {a['name']} …")
        img = try_images(prefix, "avatar", aid)
        if not img:
            print(f"    [x] 图片地址没命中，需要手工补")
            continue
        dst = ASSETS / "avatars" / f"{a['name']}.png"
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(img)
        print(f"    [+] {dst.name}  {len(img)} 字节")
        ok += 1
        time.sleep(1.5)

    for s in missing_discs:
        sid = str(s["id"])
        print(f"[*] 抓套装 {sid} …")
        img = try_images(prefix, "disc", sid)
        if not img:
            print(f"    [x] 图片地址没命中，需要手工补")
            continue
        dst = ASSETS / "discs" / f"{sid}.png"
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(img)
        print(f"    [+] {dst.name}  {len(img)} 字节")
        ok += 1
        time.sleep(1.5)

    print(f"\n完成：抓到 {ok} 个。")
    if ok == 0:
        print("[!] 一个都没抓到 —— nanoka 的图片路径可能变了。")
        print("    下一步：用浏览器打开 https://zzz.nanoka.cc/ 按 F12 看 Network 里图片的真实 URL，")
        print("    把它告诉我，我据此改 try_images()。")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
