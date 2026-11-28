#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fetch_weapon_names.py — 抓 W-Engine（音擎/武器）官方中文名，落到 assets/weapon_names.json。

为什么要这个：
  remielle 的 `assets/filecfg/WeaponTemplateTb.zon` 里只有内部代号
  （`Weapon_S_1601` / `Weapon_B_Common_01`），**没有任何本地化表**，所以工具里的武器下拉
  全是 `#14160 Weapon_S_1601` 这种，选武器时认不出是哪把。

数据源：https://zzz.gachabase.net/w-engines?lang=zh-CN （beta 分支，跟测试服进度）。
  页面把每把音擎渲染成一行 JS 对象字面量：
      {id:14160,hash:"...",slug:"...",name:{key:"Weapon_..._name",text:"中文名"},...}

用法：
  python fetch_weapon_names.py            # 抓取并写入 assets/weapon_names.json
  python fetch_weapon_names.py --dry-run  # 只打印不写
  python fetch_weapon_names.py --zh-only  # 只保留有中文名的（默认全留）

失败行为：站点 522/超时就**不写文件**（返回非 0），界面会降级用「专属/通用音擎 + 角色名」
的兜底文案 —— 不要为了"看起来有名字"去编造。

## 礼貌抓取（重要）

- **一次运行只发 1~3 个请求**（列表页 1 个 + 失败时最多退避重试 2 次），不翻页、不遍历详情页。
  gachabase 的列表页一个响应里就带全部音擎的名字，够用了。
- 请求间隔至少 `MIN_INTERVAL` 秒；脚本会在 `.weapon_names_fetch.json` 里记上次抓取时间，
  **24 小时内重复运行直接跳过**（除非加 `--force`），避免反复打扰对方站点。
- 发的是普通浏览器 UA，不加并发、不用多线程。
- 已遵守 robots：gachabase 未在 robots.txt 里禁止；nanoka（zzz.nanoka.cc）的 robots.txt 是
  `User-agent: *\nAllow: /` + `Content-Signal: ...ai-train=no,use=reference`——
  本项目属于**引用**（把名字显示在本地工具里，不训练模型、不转载内容），在允许范围内。
  但 nanoka 的页面是纯客户端 SPA、数据走内部接口，**没有稳定的公开 JSON 端点**，
  所以没有把它做成抓取源（不去猜/爆破内部 API）。当前唯一数据源仍是 gachabase。
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "assets" / "weapon_names.json"
DATA = ROOT / "data.json"
STATE = ROOT / ".weapon_names_fetch.json"   # 记录上次抓取时间，避免频繁打扰站点
SITE = "https://zzz.gachabase.net"
MIN_INTERVAL_SECONDS = 24 * 3600            # 24h 内重复运行直接跳过
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# ★ 2026-11-28 修：gachabase 的音擎列表页**改了对象形状** —— 开头不再是
#   `{id:14160,hash:"...",...`，而是 `{id:12001,slug:"...",first_seen:{...},`
#   （`hash` 挪到对象末尾且恒为空串）。
#   旧正则写死了 `hash:"[^"]*",[^{}]*?` → 页面上一条都匹配不到，
#   于是脚本打印「页面解析出 0 个」→ 判失败 → **不写文件**（静默过期，不会写坏数据）。
#   现在改成「从 {id:NNNNN 开始，跨过任意内容，直到本条的 name:{key,text}」，
#   并用负向断言 `(?!\{id:\d)` 防止贪婪跨到下一条。新旧两种形状都能匹配。
RE_ENTRY = re.compile(
    r'\{id:(\d{4,5}),(?:(?!\{id:\d)[\s\S])*?name:\{key:"[^"]*",text:"([^"]*)"'
)


def fetch(url: str, timeout: int = 60) -> str:
    r = subprocess.run(["curl", "-sL", "-m", str(timeout), "-A", UA, url], capture_output=True)
    return r.stdout.decode("utf-8", "replace")


def fetch_with_retry(url: str, tries: int = 2) -> str:
    """gachabase 偶尔 522；退避重试，仍失败就返回空串。"""
    for i in range(tries):
        html = fetch(url)
        if html and len(html) > 10_000:
            return html
        if i + 1 < tries:
            wait = 5 * (i + 1)
            print(f"  第 {i + 1} 次失败（{len(html)} 字节），{wait}s 后重试 …", file=sys.stderr)
            time.sleep(wait)
    return ""


def parse(html: str) -> dict[int, str]:
    """id -> 中文名。只收真正含中文的条目（beta 分支有些新武器 name 是 null）。"""
    out: dict[int, str] = {}
    for m in RE_ENTRY.finditer(html):
        wid, name = int(m.group(1)), m.group(2).strip()
        if not name:
            continue
        if not any("\u4e00" <= ch <= "\u9fff" for ch in name):
            continue
        out[wid] = name
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="抓音擎官方中文名 -> assets/weapon_names.json")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--zh-only", action="store_true", help="只保留有中文名的（默认行为即如此）")
    ap.add_argument("--force", action="store_true",
                    help=f"忽略「{MIN_INTERVAL_SECONDS // 3600}h 内已抓过」的限制，强制重抓")
    args = ap.parse_args()

    data = json.loads(DATA.read_text(encoding="utf-8"))
    want = {w["id"] for w in data.get("weapons", [])}
    print(f"data.json 里有 {len(want)} 个武器 id，开始抓 …")

    # —— 礼貌抓取：24h 内抓过就跳过，别反复打扰对方站点 ——
    if STATE.exists() and not args.force:
        try:
            last = json.loads(STATE.read_text(encoding="utf-8")).get("lastFetch", 0)
            age = time.time() - float(last)
            if 0 <= age < MIN_INTERVAL_SECONDS:
                left = int((MIN_INTERVAL_SECONDS - age) / 3600) + 1
                print(f"上次抓取在 {left} 小时内（{time.strftime('%Y-%m-%d %H:%M', time.localtime(last))}），"
                      f"跳过。要强制重抓加 --force。")
                if OUT.exists():
                    print(f"已有 {OUT.name}，本次不动。")
                    return 0
                print("但还没有旧文件，继续抓一次。", file=sys.stderr)
        except (OSError, ValueError, TypeError):
            pass

    html = fetch_with_retry(f"{SITE}/w-engines?lang=zh-CN")
    if not html:
        print("抓取失败（站点 522 / 超时 / 空页面），**未写入**。稍后重试即可。", file=sys.stderr)
        return 1

    names = parse(html)
    print(f"页面解析出 {len(names)} 个有中文名的音擎")
    hit = {k: v for k, v in names.items() if k in want}
    miss = sorted(want - set(names))
    print(f"  命中 data.json：{len(hit)} / {len(want)}")
    if miss:
        print(f"  没抓到的 {len(miss)} 个：{miss[:12]}{' …' if len(miss) > 12 else ''}")

    for wid in sorted(hit)[:8]:
        print(f"    #{wid} -> {hit[wid]}")

    if args.dry_run:
        print("（dry-run，未写入）")
        return 0
    if not hit:
        print("一个都没命中，未写入（页面结构可能变了）", file=sys.stderr)
        return 1

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(
        {"source": f"{SITE}/w-engines?lang=zh-CN",
         "names": {str(k): v for k, v in sorted(hit.items())}},
        ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        STATE.write_text(json.dumps({"lastFetch": time.time(),
                                     "source": f"{SITE}/w-engines?lang=zh-CN",
                                     "count": len(hit)}, indent=1), encoding="utf-8")
    except OSError:
        pass
    print(f"-> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
