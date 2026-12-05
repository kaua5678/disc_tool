#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fetch_wiki_assets.py — 从 bilibili ZZZ wiki 抓取角色头像与驱动盘套装图标。

为什么不用 api.php：该接口当前被限流（429），但 MediaWiki 的
  index.php?title=Special:FilePath/<文件名>
能凭文件名直接 301 重定向到真实 CDN 图，完全绕开 api.php。
头像文件名规律： <角色中文名>.png   （已验证：安比.png / 妮可.png）
套装图标规律：     驱动盘-<套装中文名>.png  （已验证：驱动盘-啄木鸟电音.png）

校验：每个文件下载后检查 PNG 魔数（\x89PNG），非 PNG 视为失败 → 不写文件，
      前端用 onerror 兜底成「彩色首字母」，绝不裂图。

限流策略：wiki CDN 按 IP 限流（567），额度是全局的，**死磕同一个文件只会把额度烧光**。
所以改成「多轮扫描」：一轮里每个缺的文件只试一次，连续被限流就整轮冷却，
然后重新扫一遍（已下好的自动跳过）。脚本可以反复跑，永远只补缺口。

用法：
  python -u fetch_wiki_assets.py            # 抓全部
  python -u fetch_wiki_assets.py --only discs   # 只抓套装
  python -u fetch_wiki_assets.py --only avatars # 只抓头像
  python -u fetch_wiki_assets.py --passes 8 --pass-sleep 300
"""
from __future__ import annotations
import argparse, json, os, re, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data.json"
ASSETS = ROOT / "assets"
AV_DIR = ASSETS / "avatars"
DISC_DIR = ASSETS / "discs"
MANIFEST = ASSETS / "manifest.json"
WIKI = "https://wiki.biligame.com/zzz"

# ---- 代号 -> 中文名（用于拼 wiki 文件名 <中文名>.png）----
# 来源：data.json 的 agentId 与公开的角色代号表完全对齐（1011=anbi ... 1641=pheony），
# 因此直接按 ID 对照官方角色名填表。不确定的标 None，由前端兜底。
AGENT_CN = {
    # 1011
    "anbi": "安比",
    "tsubaki": "猫又",            # 1021 猫宫又奈
    "nicole": "妮可",
    "longinus": "11号",           # 1041
    "yidhari": "伊德海莉",
    "corin": "可琳",
    "caesar": "凯撒",
    "billy": "比利",
    "unagi": "星见雅",            # 1091 雅
    "koleda": "珂蕾妲",
    "anton": "安东",
    "ben": "本",
    "aokaku": "苍角",
    "lycaon": "莱卡恩",
    "lucy": "露西",
    "lighter": "莱特",
    "burnice": "柏妮思",
    "lisa": "格莉丝",
    "ellen": "艾莲",
    "harumasa": "悠真",
    "rina": "丽娜",
    "yanagi": "月城柳",
    "ZhuYuan": "朱鸢",
    "qingyi": "青衣",
    "janedoe": "简",
    "seth": "赛斯",
    "clara": "派派",              # 1281 派派·韦尔
    "hugovlad": "雨果",
    "brujas": "奥菲丝",           # 1301 奥菲丝&「鬼火」
    "astra": "耀嘉音",
    "evelyn": "伊芙琳",
    "vivian": "薇薇安",
    "xiaozhao": "照",
    "pulchra": "波可娜",
    "trigger": "扳机",
    "yixuan": "仪玄",
    "silveranby": "零号·安比",
    "jufufu": "橘福福",
    "alice": "爱丽丝",
    "yuzuha": "浮波柚叶",
    "panyinhu": "潘引壶",
    "zhenzhen": "叶瞬光",         # 1431
    "norano": "狛野真斗",         # 1441
    "lucia": "卢西娅",
    "seed": "席德",               # 1461
    "banyue": "般岳",
    "azural": "琉音",             # 1481
    "summer": "千夏",             # 1491
    "aria": "爱芮",               # 1501
    "nangongyu": "南宫羽",
    "cissia": "希希芙",           # 1521
    "spbilly": "星徽·比利",
    "promeia": "普罗米娅",
    "pyrois": "佩洛伊斯",
    "velina": "维琳娜",
    "norma": "诺姆",
    "remielle": "蕾米埃尔",
    "sigrid": "希格莉德",
    "sunbringer": "挽昼",         # 1601
    "claret": "克拉蕾",           # 1611
    "pryce": "洛克茜",            # 1621
    "severian": "赛维里安",       # 1631
    "pheony": "菲欧妮",           # 1641
    "kafka": "卡芙卡",            # 1651（2026-10-31 新角色；官方名目前是 (Test1)卡芙卡）
    "robin": "知更鸟",            # 1661
    "secilia": "塞西莉亚",        # 1671（3.5.0 新角色；官方名仍是 "(Test1)塞西莉亚"）
    "hugie": "休琪",             # 1691（3.5.1 新角色；官方名仍是 "(Test1)休琪"）
}

# wiki 头像的真实文件名是 **角色头像-<短名>.png**（从角色页里 thumb 的
# `120px-角色头像-雅.png` 反推出来的），短名取游戏内的简称，和显示名经常不一样：
# 星见雅->雅、猫宫又奈->猫又、狛野真斗->真斗、派派·韦尔->派派。
# 少数老角色同时也存在 <短名>.png（安比.png 就能下到），所以两种都试，短的优先。
AGENT_WIKI = {
    "anbi": ["安比"], "tsubaki": ["猫又"], "nicole": ["妮可"], "longinus": ["11号"],
    "yidhari": ["伊德海莉"], "corin": ["可琳"], "caesar": ["凯撒"], "billy": ["比利"],
    "unagi": ["雅"], "koleda": ["珂蕾妲"], "anton": ["安东"], "ben": ["本"],
    "aokaku": ["苍角"], "lycaon": ["莱卡恩"], "lucy": ["露西"], "lighter": ["莱特"],
    "burnice": ["柏妮思"], "lisa": ["格莉丝"], "ellen": ["艾莲"], "harumasa": ["悠真"],
    "rina": ["丽娜"], "yanagi": ["柳"], "ZhuYuan": ["朱鸢"], "qingyi": ["青衣"],
    "janedoe": ["简"], "seth": ["赛斯"], "clara": ["派派"], "hugovlad": ["雨果"],
    "brujas": ["奥菲丝", "奥菲丝&鬼火", "奥菲丝·马格努森"],
    "astra": ["耀嘉音"], "evelyn": ["伊芙琳"], "vivian": ["薇薇安"],
    "xiaozhao": ["照"], "pulchra": ["波可娜"], "trigger": ["扳机", "「扳机」"], "yixuan": ["仪玄"],
    "silveranby": ["零号安比", "零号·安比"], "jufufu": ["橘福福"], "alice": ["爱丽丝"],
    "yuzuha": ["柚叶"], "panyinhu": ["潘引壶"], "zhenzhen": ["叶瞬光"],
    "norano": ["真斗", "狛野真斗"], "lucia": ["卢西娅"], "seed": ["席德", "「席德」"],
    "banyue": ["般岳"], "azural": ["琉音"], "summer": ["千夏", "蕾咪"],
    "aria": ["爱芮"], "nangongyu": ["南宫羽"], "cissia": ["希希芙"],
    "spbilly": ["星徽比利", "星徽·比利"], "promeia": ["普罗米娅"], "pyrois": ["佩洛伊斯"],
    "velina": ["维琳娜"], "norma": ["诺姆"], "remielle": ["蕾米埃尔"],
    "sigrid": ["希格莉德"], "sunbringer": ["挽昼"], "claret": ["克拉蕾"], "pryce": ["洛克茜"],
    "severian": ["赛维里安", "赛维里安·洛威尔"],
    "pheony": ["菲欧妮", "菲欧妮·蕾法爱菈"],
    "kafka": ["卡芙卡"],
    "robin": ["知更鸟"],
    "hugie": ["休琪"],
}


def avatar_candidates(code: str) -> list[str]:
    """某个代号要试的 wiki 文件名（不含 .png 后缀），按命中概率排序。"""
    shorts = AGENT_WIKI.get(code) or ([AGENT_CN[code]] if AGENT_CN.get(code) else [])
    out = []
    for s in shorts:
        out.append(f"角色头像-{s}")
        out.append(s)
    return out

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def is_png(p: Path) -> bool:
    return p.exists() and p.stat().st_size > 500 and p.read_bytes()[:8] == PNG_MAGIC


UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


def try_once(filename: str, dest: Path) -> str:
    """下载一次，返回 'ok' | 'miss' | 'blocked'。

    - ok      ：拿到真 PNG 并落盘
    - miss    ：文件确实不存在（404），以后不用再试
    - blocked ：被 WAF 限流（567/429/503）或网络异常，额度恢复后可以再试

    下载先写 .tmp，确认是 PNG 才覆盖 dest，避免把 567 的 HTML 错误页存成 .png。
    """
    url = f"{WIKI}/index.php?title=Special:FilePath/{filename}"
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    try:
        r = subprocess.run(
            ["curl", "-sL", "-m", "30", "-A", UA, "-o", str(tmp), "-w", "%{http_code}",
             "--retry", "0", url],
            capture_output=True, text=True,
        )
        code = (r.stdout or "").strip()
    except Exception as e:
        print(f" [err {e}]", end="")
        return "blocked"
    if is_png(tmp):
        tmp.replace(dest)
        return "ok"
    if tmp.exists():
        tmp.unlink()
    if code == "404":
        return "miss"
    return "blocked"


class Scanner:
    """多轮扫描器：每轮把缺口过一遍，被限流就整轮冷却，避免把 IP 额度烧在同一批请求上。"""

    def __init__(self, req_sleep: float, pass_sleep: float, cooldown_after: int, cooldown: float):
        self.req_sleep = req_sleep
        self.pass_sleep = pass_sleep
        self.cooldown_after = cooldown_after
        self.cooldown = cooldown
        self.dead: set[str] = set()      # 确认 404 的文件名，永久跳过
        self.blocked_run = 0

    def _pause(self):
        time.sleep(self.req_sleep)
        self.blocked_run += 1
        if self.blocked_run >= self.cooldown_after:
            print(f"\n    [连续 {self.blocked_run} 次被限流，冷却 {self.cooldown:.0f}s]", flush=True)
            time.sleep(self.cooldown)
            self.blocked_run = 0

    def run(self, passes: int, items, label: str, name_of, cand_of, dest_of):
        """items: 待处理列表；name_of(item)->代号；cand_of(item)->候选文件名列表；dest_of(item)->Path"""
        for p in range(passes):
            todo = [it for it in items if not is_png(dest_of(it))]
            if not todo:
                print(f"  {label}已全部就位", flush=True)
                return
            print(f"--- {label}：第 {p+1}/{passes} 轮，待抓 {len(todo)} 个 ---", flush=True)
            got = 0
            for it in todo:
                dest = dest_of(it)
                if is_png(dest):
                    continue
                for cand in cand_of(it):
                    if not cand or cand in self.dead:
                        continue
                    print(f"  {name_of(it)} -> {cand}.png ...", end="", flush=True)
                    st = try_once(f"{cand}.png", dest)
                    print(f" {st}", flush=True)
                    if st == "ok":
                        got += 1
                        self.blocked_run = 0
                        break
                    if st == "miss":
                        self.dead.add(cand)
                    else:
                        self._pause()
            left = len([it for it in items if not is_png(dest_of(it))])
            print(f"  本轮新增 {got}，还缺 {left}", flush=True)
            if left == 0:
                return
            if p < passes - 1:
                print(f"  额度冷却 {self.pass_sleep:.0f}s ...", flush=True)
                time.sleep(self.pass_sleep)


def load_data():
    return json.load(open(DATA, encoding="utf-8"))


def fetch_avatars(agents, sc: Scanner, passes: int):
    AV_DIR.mkdir(parents=True, exist_ok=True)
    items = [a for a in agents if avatar_candidates(a.get("name", ""))]
    skipped = [a["name"] for a in agents if not avatar_candidates(a.get("name", ""))]
    if skipped:
        print(f"  跳过（无中文名映射）：{', '.join(skipped)}", flush=True)
    sc.run(
        passes, items, "头像",
        name_of=lambda a: a["name"],
        cand_of=lambda a: avatar_candidates(a["name"]),
        dest_of=lambda a: AV_DIR / f"{a['name']}.png",
    )


def fetch_discs(suits, sc: Scanner, passes: int):
    DISC_DIR.mkdir(parents=True, exist_ok=True)
    suites = [s for s in suits if s.get("name") and not s["name"].startswith("套装 ")]
    unnamed = [s["id"] for s in suits if not s.get("name") or s["name"].startswith("套装 ")]
    if unnamed:
        print(f"  跳过（资源表里没有套装名）：{', '.join(map(str, unnamed))}", flush=True)
    sc.run(
        passes, suites, "套装",
        name_of=lambda s: str(s["id"]),
        cand_of=lambda s: [f"驱动盘-{s['name']}"],
        dest_of=lambda s: DISC_DIR / f"{s['id']}.png",
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["avatars", "discs", "all"], default="all")
    ap.add_argument("--passes", type=int, default=6, help="扫描轮数（默认 6）")
    ap.add_argument("--req-sleep", type=float, default=6.0, help="每次请求间隔秒（默认 6）")
    ap.add_argument("--pass-sleep", type=float, default=300.0, help="每轮之间冷却秒（默认 300）")
    ap.add_argument("--cooldown-after", type=int, default=6, help="连续被限流几次后长冷却（默认 6）")
    ap.add_argument("--cooldown", type=float, default=180.0, help="长冷却秒数（默认 180）")
    args = ap.parse_args()
    sc = Scanner(args.req_sleep, args.pass_sleep, args.cooldown_after, args.cooldown)
    data = load_data()
    manifest = {"avatars": {}, "discs": {}}
    if (ASSETS / "manifest.json").exists():
        try:
            manifest = json.load(open(MANIFEST, encoding="utf-8"))
        except Exception:
            pass
    manifest.setdefault("avatars", {})
    manifest.setdefault("discs", {})

    if args.only in ("avatars", "all"):
        print("=== 角色头像 ===", flush=True)
        fetch_avatars(data["agents"], sc, args.passes)

    if args.only in ("discs", "all"):
        print("=== 驱动盘套装图标 ===", flush=True)
        fetch_discs(data["suits"], sc, args.passes)

    # manifest 以磁盘实际内容为准（之前中断的下载也能被统计进来）
    if AV_DIR.exists():
        manifest["avatars"] = {
            p.stem: f"avatars/{p.name}"
            for p in sorted(AV_DIR.glob("*.png")) if is_png(p)
        }
    if DISC_DIR.exists():
        manifest["discs"] = {
            p.stem: f"discs/{p.name}"
            for p in sorted(DISC_DIR.glob("*.png")) if is_png(p)
        }
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nmanifest -> {MANIFEST}  (头像 {len(manifest['avatars'])} / 套装 {len(manifest['discs'])})")


if __name__ == "__main__":
    main()
