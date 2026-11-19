#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
sync_official_names.py — 从 gachabase 抓**官方**中文名，同步到项目各处。

为什么要这个脚本：
  之前 data.json 的套装名、index.html 的 AGENT_CN 都是靠猜/靠二手资料填的，
  结果整套套装名**错位**了（比如「白水谣」实际是 33500，之前记成 34000），
  角色名也有一堆不准的（unagi 是「雅」不是「星见雅」）。
  gachabase 的 `?lang=zh-CN` 能直接返回官方中文名，用它当唯一权威源。

产出：
  assets/official_names.json   —— 权威名册（agents / suits，按 id）
  同步到：build_data.py 的 suit_names、data.json 的 suits[].name、
          index.html 的 AGENT_CN

改完记得跑 `node smoke_test.mjs`，里面有断言校验 index.html 与名册一致。
"""
from __future__ import annotations
import json, re, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data.json"
NAMES = ROOT / "assets" / "official_names.json"
SITE = "https://zzz.gachabase.net"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def fetch(url: str) -> str:
    r = subprocess.run(["curl", "-sL", "-m", "40", "-A", UA, url], capture_output=True)
    return r.stdout.decode("utf-8", "replace")


def clean(s: str) -> str:
    """去掉 gachabase 给未正式上线角色加的 (Test1) 前缀和多余空白。"""
    return re.sub(r"^\(Test\d+\)", "", s).strip()


RE_AGENT = re.compile(
    r'\{id:(\d{3,4}),hash:"[^"]*",asset_hash(?:es)?:"[^"]*",locale_hash:"[^"]*",'
    r'slug:"([^"]*)",complete:\w+,internal_name:"([^"]*)",name:\{key:"[^"]*",text:"([^"]*)"')
RE_SUIT = re.compile(
    r'\{id:(\d{4,6}),hash:"[^"]*",asset_hash(?:es)?:"[^"]*",locale_hash:"[^"]*",'
    r'slug:"([^"]*)",name:\{key:"[^"]*",text:"([^"]*)"')


def main():
    apply = "--apply" in sys.argv

    print("抓取 gachabase 官方中文名 ...")
    ag_html = fetch(f"{SITE}/agents?lang=zh-CN")
    dd_html = fetch(f"{SITE}/drive-discs?lang=zh-CN")

    agents = {}
    for aid, slug, iname, cn in RE_AGENT.findall(ag_html):
        agents[int(aid)] = {"code": iname, "cn": clean(cn), "slug": slug}
    suits = {}
    for sid, slug, cn in RE_SUIT.findall(dd_html):
        suits[int(sid)] = {"cn": clean(cn), "slug": slug}

    print(f"  角色 {len(agents)} 条 / 套装 {len(suits)} 条")
    if not agents or not suits:
        print("抓取失败，未写入", file=sys.stderr)
        sys.exit(1)

    # 与 data.json 对照，列出差异
    data = json.load(open(DATA, encoding="utf-8"))
    print("\n--- 套装名差异 ---")
    diff = 0
    for s in data["suits"]:
        want = suits.get(s["id"], {}).get("cn")
        if want and want != s.get("name"):
            print(f"  {s['id']}: {s.get('name')!r} -> {want!r}")
            diff += 1
    if not diff:
        print("  （无差异）")

    print("\n--- 角色名差异（对照 index.html 的 AGENT_CN）---")
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    m = re.search(r"const AGENT_CN = \{(.*?)\n\};", html, re.S)
    cur = dict(re.findall(r'(\w+):"([^"]*)"', m.group(1))) if m else {}
    ndiff = 0
    for a in data["agents"]:
        rec = agents.get(a["id"])
        if not rec:
            continue
        # internal_name 与 data.json 代号大小写可能不同，统一小写比对
        if rec["code"].lower() != a["name"].lower():
            print(f"  [warn] id {a['id']} 代号对不上：data={a['name']} gachabase={rec['code']}")
        if cur.get(a["name"]) != rec["cn"]:
            print(f"  {a['name']}: {cur.get(a['name'])!r} -> {rec['cn']!r}")
            ndiff += 1
    if not ndiff:
        print("  （无差异）")

    if not apply:
        print("\n（预览模式，加 --apply 写入）")
        return

    NAMES.parent.mkdir(parents=True, exist_ok=True)
    NAMES.write_text(json.dumps(
        {"source": "gachabase.net ?lang=zh-CN",
         "agents": {str(k): v for k, v in sorted(agents.items())},
         "suits": {str(k): v for k, v in sorted(suits.items())}},
        ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n名册 -> {NAMES}")

    patch_build_data(suits)
    patch_data_json(data, suits)
    patch_index_html(data, agents)


def patch_build_data(suits):
    p = ROOT / "build_data.py"
    s = p.read_text(encoding="utf-8")
    body = "\n".join(f'        {sid}: "{suits[sid]["cn"]}",' for sid in sorted(suits))
    new, n = re.subn(r"(    suit_names = \{\n)(?:.*?\n)*?(    \})",
                     lambda m: m.group(1) + body + "\n" + m.group(2), s, count=1)
    if n:
        p.write_text(new, encoding="utf-8")
        print(f"build_data.py suit_names 已更新（{len(suits)} 条）")
    else:
        print("build_data.py 没匹配到 suit_names，跳过", file=sys.stderr)


def patch_data_json(data, suits):
    for s in data["suits"]:
        cn = suits.get(s["id"], {}).get("cn")
        if cn:
            s["name"] = cn
    (ROOT / "data.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print("data.json 套装名已更新")


def patch_index_html(data, agents):
    p = ROOT / "index.html"
    s = p.read_text(encoding="utf-8")
    lines, cur = [], []
    for a in data["agents"]:
        rec = agents.get(a["id"])
        cn = rec["cn"] if rec else None
        if cn is None:
            continue
        cur.append(f'{a["name"]}:"{cn}"')
        if len(cur) == 6:
            lines.append("  " + ",".join(cur)); cur = []
    if cur:
        lines.append("  " + ",".join(cur))
    block = ("// 角色代号 -> 官方中文名。\n"
             "// 由 sync_official_names.py 从 gachabase 官方名册生成，**不要手改**；\n"
             "// 改了跑 node smoke_test.mjs，有断言校验它与 assets/official_names.json 一致。\n"
             "const AGENT_CN = {\n" + ",\n".join(lines) + "\n};")
    new, n = re.subn(r"const AGENT_CN = \{.*?\n\};", block, s, count=1, flags=re.S)
    if n:
        p.write_text(new, encoding="utf-8")
        print("index.html AGENT_CN 已更新")
    else:
        print("index.html 没匹配到 AGENT_CN，跳过", file=sys.stderr)


if __name__ == "__main__":
    main()
