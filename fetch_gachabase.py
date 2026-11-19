#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fetch_gachabase.py — 从 gachabase.net 抓绝区零角色头像 / 驱动盘图标。

为什么用它替代 bilibili wiki：
  wiki 的 CDN 按 IP 限流很凶（返回 567，实测约 1 次/分钟），62 个头像要抓 1~2 小时；
  gachabase 不限流，而且头像是 **512×512** 原图，比 wiki 的 250×250 清楚得多。

站点结构（2026-09 实测）：
  列表   https://zzz.gachabase.net/agents            内嵌全部 agent，含 id / internal_name / square_icon_path_hash
  详情   https://zzz.gachabase.net/agents/<agentId>  内嵌「资源 hash → CDN URL」映射表
  驱动盘 https://zzz.gachabase.net/drive-discs
  CDN    https://cdn.gachabase.net/zzz/assets/<md5>.png

关键：详情页里 agent 的 `assets.square_icon_path_hash` 是一个 19~20 位数字，
      它不是文件名；真正的 URL 要在同一页的映射表里查：
        "10101746536358177747":{id:"...", url:"https://cdn.gachabase.net/zzz/assets/46041a...png", width:512}
      所以每个角色都得单独抓详情页（不上列表页，因为列表页的映射表只有几条）。

用法：
  python fetch_gachabase.py                 # 补抓缺失的头像（已存在的跳过）
  python fetch_gachabase.py --force         # 全部重下（gachabase 是 512×512，比 wiki 清楚）
  python fetch_gachabase.py --discs         # 顺带导出驱动盘官方名 + 抓套装图标
  python fetch_gachabase.py --only 1611 1631
"""
from __future__ import annotations
import argparse, json, re, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data.json"
ASSETS = ROOT / "assets"
AV_DIR = ASSETS / "avatars"
DISC_DIR = ASSETS / "discs"
SITE = "https://zzz.gachabase.net"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def is_png(p: Path) -> bool:
    return p.exists() and p.stat().st_size > 500 and p.read_bytes()[:8] == PNG_MAGIC


def get(url: str, dest: Path | None = None, tries: int = 3) -> str | None:
    """下载：dest 为空则把正文当文本返回，否则存成文件并返回 'ok'。失败返回 None。"""
    tmp = ROOT / ".dl.tmp"
    for i in range(tries):
        try:
            subprocess.run(["curl", "-sL", "-m", "40", "-A", UA, "-o", str(tmp),
                            "-w", "%{http_code}", url], capture_output=True, text=True)
            if tmp.exists() and tmp.stat().st_size > 0:
                if dest is None:
                    return tmp.read_text(encoding="utf-8", errors="replace")
                if is_png(tmp):
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    tmp.replace(dest)
                    return "ok"
                tmp.unlink(missing_ok=True)
        except Exception as e:
            print(f"    [err] {url}: {e}", flush=True)
        time.sleep(2 + 2 * i)
    tmp.unlink(missing_ok=True)
    return None


# ---------- 解析 ----------
RE_SQUARE = re.compile(r'assets:\{square_icon_path_hash:"(\d+)"')
RE_MAP = re.compile(r'"(\d{15,25})":\{id:"\1",url:"(https://cdn\.gachabase\.net/[^"]+)"')
RE_AGENT = re.compile(r'\{id:(\d+),hash:"[^"]*",asset_hashes:"[^"]*",locale_hash:"[^"]*",'
                      r'slug:"([^"]*)",complete:\w+,internal_name:"([^"]*)"')
RE_NAME = re.compile(r'internal_name:"([^"]*)",name:\{key:"[^"]*",text:"([^"]*)"')


def fetch_agent_page(agent_id: int) -> str | None:
    return get(f"{SITE}/agents/{agent_id}")


def parse_agents(page: str) -> dict[int, dict]:
    """从任意 agent 页里抽出所有出现过的 agent 记录（含详情页自己的）。"""
    out = {}
    for m in RE_AGENT.finditer(page):
        aid, slug, iname = int(m.group(1)), m.group(2), m.group(3)
        out.setdefault(aid, {"id": aid, "slug": slug, "internal_name": iname})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="已存在也重下")
    ap.add_argument("--discs", action="store_true", help="导出驱动盘官方名并抓图标")
    ap.add_argument("--only", nargs="*", type=int, help="只处理这些 agentId")
    ap.add_argument("--sleep", type=float, default=0.4, help="每次请求间隔秒")
    args = ap.parse_args()

    data = json.load(open(DATA, encoding="utf-8"))
    AV_DIR.mkdir(parents=True, exist_ok=True)

    todo = [a for a in data["agents"] if args.only is None or a["id"] in args.only]
    print(f"=== 角色头像（gachabase 512×512）待处理 {len(todo)} ===", flush=True)
    ok, skip, fail = 0, 0, []
    for a in todo:
        code, aid = a["name"], a["id"]
        dest = AV_DIR / f"{code}.png"
        if not args.force and is_png(dest):
            skip += 1
            continue
        page = fetch_agent_page(aid)
        if not page:
            fail.append((code, aid, "详情页拉取失败"))
            print(f"  {code}({aid}) 详情页失败", flush=True)
            time.sleep(args.sleep)
            continue
        # 详情页里可能夹着别的 agent 的数据块，先用 id 定位到本角色再取 square_icon
        m = re.search(r'id:%d,.*?assets:\{square_icon_path_hash:"(\d+)"' % aid, page, re.S) \
            or RE_SQUARE.search(page)
        mapping = {k: v for k, v in RE_MAP.findall(page)}
        if not m:
            fail.append((code, aid, "页面没找到 square_icon"))
            print(f"  {code}({aid}) 无 square_icon", flush=True)
            time.sleep(args.sleep)
            continue
        h = m.group(1)
        url = mapping.get(h)
        if not url:
            fail.append((code, aid, f"映射表缺 {h}"))
            print(f"  {code}({aid}) 映射表缺 {h}", flush=True)
            time.sleep(args.sleep)
            continue
        if get(url, dest) == "ok":
            ok += 1
            print(f"  {code}({aid}) OK", flush=True)
        else:
            fail.append((code, aid, "图片下载失败"))
            print(f"  {code}({aid}) 下载失败", flush=True)
        time.sleep(args.sleep)

    print(f"\n头像：新增 {ok} · 已存在跳过 {skip} · 失败 {len(fail)}", flush=True)
    for c, i, why in fail:
        print(f"   {c}({i}) {why}", flush=True)

    if args.discs:
        do_discs(args)

    # manifest 以磁盘为准
    man_path = ASSETS / "manifest.json"
    man = {"avatars": {}, "discs": {}}
    if man_path.exists():
        try:
            man = json.load(open(man_path, encoding="utf-8"))
        except Exception:
            pass
    man["avatars"] = {p.stem: f"avatars/{p.name}" for p in sorted(AV_DIR.glob("*.png")) if is_png(p)}
    man["discs"] = {p.stem: f"discs/{p.name}" for p in sorted(DISC_DIR.glob("*.png")) if is_png(p)}
    man_path.write_text(json.dumps(man, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"manifest 更新：头像 {len(man['avatars'])} / 套装 {len(man['discs'])}", flush=True)


# ---------- 驱动盘 ----------
def do_discs(args):
    """驱动盘套装图标。

    列表页一次就够：条目里给 `assets:{icon_path_hash:"<数字>"}`，
    页尾 `refs:{assets:{...}}` 里有「数字 hash → CDN URL」的完整映射（53 条，够用）。
    注意套装图标是 152×152，跟 wiki 的 156×156 差不多大小。
    """
    print("\n=== 驱动盘套装图标 ===", flush=True)
    page = get(f"{SITE}/drive-discs")
    if not page:
        print("  列表页拉取失败", flush=True)
        return
    icons = {}
    for sid, ih in re.findall(r'\{id:(\d{4,6}),hash:".*?assets:\{icon_path_hash:"(\d+)"', page, re.S):
        icons.setdefault(int(sid), ih)
    refs = {m[0]: m[1] for m in re.findall(
        r'"(\d{10,25})":\{id:"\1",url:"(https://cdn\.gachabase\.net/[^"]+)"', page)}
    print(f"  解析到 {len(icons)} 个套装 / {len(refs)} 条资源映射", flush=True)

    data = json.load(open(DATA, encoding="utf-8"))
    DISC_DIR.mkdir(parents=True, exist_ok=True)
    ok, fail = 0, []
    for s in data["suits"]:
        sid = s["id"]
        dest = DISC_DIR / f"{sid}.png"
        if not args.force and is_png(dest):
            continue
        url = refs.get(icons.get(sid, ""))
        if not url:
            fail.append((sid, s.get("name"), "没有图标"))
            continue
        if get(url, dest) == "ok":
            ok += 1
            print(f"  {sid} {s.get('name')} OK", flush=True)
        else:
            fail.append((sid, s.get("name"), "下载失败"))
        time.sleep(args.sleep)
    print(f"  套装图标：新增 {ok} · 失败 {len(fail)}", flush=True)
    for sid, nm, why in fail:
        print(f"    {sid} {nm} {why}", flush=True)


if __name__ == "__main__":
    main()
