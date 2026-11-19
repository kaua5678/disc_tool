#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fetch_suit_effects.py — 抓驱动盘套装的 2 件 / 4 件效果文案，落到 assets/suit_effects.json。

为什么要这个：
  新版本上线时，新套装的**官方中文名**往往还没公布（gachabase 的 beta 分支 name 直接返回
  null，只有 set_effects 里的 description 有文案），UI 里就只能显示「套装 34300」。
  名字等官方发布后跑 sync_official_names.py 会自动补；但**效果文案当时就有**，
  抓下来能让新套装在工具里一眼认出来（编辑器下方显示 2 件/4 件效果）。

数据源：https://zzz.gachabase.net/drive-discs?lang=zh-CN 的 beta 分支（跟测试服进度）。
  页面把每条套装渲染成一行 JS 对象字面量，这里按 id 切块抠 pieces/description.text。
  文案里的 <color=#XXX> 标签保留原样（前端显示时自己剥），不在这里改。

用法：
  python fetch_suit_effects.py            # 抓取并写入 assets/suit_effects.json
  python fetch_suit_effects.py --dry-run  # 只打印不写文件
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "assets" / "suit_effects.json"
SITE = "https://zzz.gachabase.net"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"

# {id:NNNNN,hash:"..." 之后到下一个套装之间，pieces:N,description:{key:"...",text:"...",override:
RE_SUIT_START = re.compile(r"\{id:(\d{5}),hash:")
RE_EFFECT = re.compile(r'pieces:(\d),description:\{key:"[^"]*",text:"(.*?)",override:', re.S)


def fetch(url: str) -> str:
    r = subprocess.run(["curl", "-sL", "-m", "60", "-A", UA, url], capture_output=True)
    return r.stdout.decode("utf-8", "replace")


def js_string(raw: str) -> str:
    """JS 字符串字面量的内容 -> 纯文本（处理 \\uXXXX / \\" / \\n）。

    不能用 json.loads：gachabase 的文案里带 `\\u003Ccolor=#FFFFFF>` 这种转义，而且原文里
    还夹着未转义的中文引号，先转再解析容易炸。这里只做最小替换。
    """
    def u(m):
        try:
            return chr(int(m.group(1), 16))
        except ValueError:
            return m.group(0)

    s = re.sub(r"\\u([0-9a-fA-F]{4})", u, raw)
    return (s.replace('\\"', '"').replace("\\n", "\n").replace("\\t", "\t")
             .replace("\\\\", "\\"))


def parse(page: str) -> dict[int, dict]:
    starts = [(m.start(), int(m.group(1))) for m in RE_SUIT_START.finditer(page)]
    out: dict[int, dict] = {}
    for idx, (pos, sid) in enumerate(starts):
        end = starts[idx + 1][0] if idx + 1 < len(starts) else pos + 4000
        block = page[pos:end]
        eff = {int(pieces): js_string(text) for pieces, text in RE_EFFECT.findall(block)}
        if eff:
            out[sid] = {
                "effect2": eff.get(2, ""),
                "effect4": eff.get(4, ""),
            }
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="抓套装效果文案 -> assets/suit_effects.json")
    ap.add_argument("--dry-run", action="store_true", help="只打印，不写文件")
    args = ap.parse_args()

    page = fetch(f"{SITE}/drive-discs?lang=zh-CN")
    if not page or "drive" not in page.lower():
        print("抓取失败（页面为空或被限流），未写入", file=sys.stderr)
        return 1
    effects = parse(page)
    if not effects:
        print("没解析到任何套装效果，未写入（页面结构可能变了）", file=sys.stderr)
        return 1

    old = {}
    if OUT.exists():
        try:
            old = json.loads(OUT.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass

    changed = [str(k) for k in effects if old.get(str(k)) != effects[k]]
    print(f"抓到 {len(effects)} 个套装的效果（新增/变化 {len(changed)} 个）")
    for sid in changed[:10]:
        e = effects[int(sid)]
        print(f"  {sid}: 2件 {e['effect2'][:30]} | 4件 {e['effect4'][:40]}")

    if args.dry_run:
        print("（dry-run，未写入）")
        return 0

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({str(k): v for k, v in sorted(effects.items())},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"-> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
