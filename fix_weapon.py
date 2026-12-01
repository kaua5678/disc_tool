"""fix_weapon.py — 清掉存档里「模板里不存在」的音擎 id（服务端读档 panic 的元凶）。

症状：gamesv 登录瞬间 `thread <tid> panic: invalid enum value`，服务器整个崩掉。
根因：`gamesv/src/logic/Properties.zig:629` 的 `weapon.ids[i] = @enumFromInt(item.id)`，
而 `Weapon.Id` 是编译期 `.exhaustive` 枚举（值域 = `assets/filecfg/WeaponTemplateTb.zon`
的 item_id 全集）。存档里出现表外的 id（比如手输 14165，表里只有 14164/14166），
这个 `@enumFromInt` 在 Debug 构建下直接 panic，panic 不归 `loadPlayerProperties` 的
`catch` 管（那里只 catch error 值），所以进程直接死。

本脚本做的事：
  1. 扫 USD_<uid>.bin，列出所有「id 不在模板里」的音擎（默认只列，不写盘）；
  2. 加 --fix 才真删：把这些音擎从背包移除，并把戴着它的角色解绑（weaponUid 归 0）；
  3. 写盘前自动备份（.bak2 + backups/ 带时间戳），写完再解一遍自检。

用法（在 disc_tool 目录下）：
    python fix_weapon.py                    # 只检查 666 号
    python fix_weapon.py --uid 666          # 同上
    python fix_weapon.py --all              # 扫存档目录里所有 USD_*.bin
    python fix_weapon.py --fix              # 真删（会先备份）
    python fix_weapon.py --fix --uid 666
    python fix_weapon.py --save-dir "D:\\zzz\\3.2\\remielle\\Persistent\\LocalStorage"

★ 动手前必须让角色退出登录（游戏侧没有热更：USD_*.bin 在登录时读，
   下线 / 被踢时用内存档覆盖文件）。
   顺序：退出登录 → 跑本脚本 → 再登录。（角色不在线时不用重启 gamesv）
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# Windows 控制台是 GBK，emoji/生僻符号会把进程打死（AGENTS.md 记过这个事故）
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(errors="replace")
    except Exception:
        pass


def _tool_dir() -> Path:
    return Path(__file__).resolve().parent


def load_valid_weapon_ids(remielle: Path | None) -> tuple[set[int], str]:
    """音擎 id 全集。优先读 remielle 的模板（唯一事实来源），退回 data.json。"""
    if remielle:
        zon = remielle / "assets" / "filecfg" / "WeaponTemplateTb.zon"
        if zon.is_file():
            text = zon.read_text(encoding="utf-8", errors="replace")
            ids = {int(m) for m in re.findall(r"\.item_id = (\d+)", text)}
            # 模板里 item_id 也包含精炼材料（10）之类，下面靠"是否出现在 weapon 表"区分不了，
            # 但 14165 这种越界 id 一定不在集合里，够用。
            if ids:
                return ids, str(zon)

    data_json = _tool_dir() / "data.json"
    if data_json.is_file():
        import json

        d = json.load(open(data_json, encoding="utf-8"))
        ids = {int(w["id"]) for w in (d.get("weapons") or []) if isinstance(w, dict) and "id" in w}
        if ids:
            return ids, str(data_json)

    return set(), "(未找到模板/data.json)"


def scan_one(path: Path, valid: set[int], fix: bool) -> int:
    import gear_io

    raw = path.read_bytes()
    uid_m = re.search(r"USD_(\d+)\.bin$", path.name)
    uid = int(uid_m.group(1)) if uid_m else 666

    g = gear_io.load_gear(uid, raw=raw)
    weapons = g.get("weapons") or []
    bad = [w for w in weapons if int(w["id"]) not in valid]

    print(f"\n=== {path.name}  ({len(raw)} B, {len(weapons)} 把音擎) ===")
    if not bad:
        print("  ok: 没有表外音擎 id")
        return 0

    bad_ids = sorted({int(w["id"]) for w in bad})
    bad_uids = {int(w["uid"]) for w in bad}
    print(f"  发现 {len(bad)} 把表外音擎：id={bad_ids} uid={sorted(bad_uids)}")
    for w in bad:
        holders = [a["id"] for a in g["agents"]
                   if int(a.get("weaponUid") or 0) - gear_io.WEAPON_UID_BASE in {int(w["uid"])}]
        print(f"    uid {w['uid']}  id {w['id']}  lv{w['level']} {w['star']}★ 精{w['refine']}"
              f"  被角色 {holders or '无'} 佩戴")

    if not fix:
        print("  （只检查。加 --fix 才会真的删掉）")
        return 1

    # --- 真删 ---
    kept = [w for w in weapons if int(w["id"]) in valid]
    for a in g["agents"]:
        wu = int(a.get("weaponUid") or 0)
        if wu and (wu - gear_io.WEAPON_UID_BASE) in bad_uids:
            a["weaponUid"] = 0
            a["weapon"] = None
            print(f"  解绑角色 {a['id']}（原本戴着 uid {wu - gear_io.WEAPON_UID_BASE}）")

    payload = {
        "agents": g["agents"],
        "weapons": kept,
        "bagDiscs": g["bagDiscs"],
        "origRaw": g["origRaw"],
        "extraFields": g["extraFields"],
        "changedEquipUids": [],
        "changedWeapons": True,   # 关键：不加这句，武器段会走"原样保留原档字节"，删不掉
    }
    out = gear_io.build_bin_from_gear(payload)

    chk = gear_io.verify_bin(out)
    if not chk.get("ok"):
        print(f"  !! 自检没过，拒绝写盘：{chk.get('problems') or chk.get('error')}")
        return 2

    g2 = gear_io.load_gear(uid, raw=out)
    still = [w for w in g2.get("weapons") or [] if int(w["id"]) not in valid]
    if still:
        print(f"  !! 删完还剩 {len(still)} 把，拒绝写盘")
        return 2

    # ★ 不能用 gear_io.write_bin：它固定写 gear_io.SAVE_DIR，而这里是 --save-dir 指定的目录。
    #   曾经因为这个把修好的档写进了真实存档目录（好在 uid 不同名，没覆盖到真档）。
    from datetime import datetime

    bak = path.with_suffix(".bin.bak2")
    bak.write_bytes(raw)
    print(f"  备份：{bak}")
    bdir = path.parent / "backups"
    try:
        bdir.mkdir(exist_ok=True)
        tb = bdir / (path.stem + "_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".bin")
        n = 0
        while tb.exists():
            n += 1
            tb = bdir / (path.stem + "_" + datetime.now().strftime("%Y%m%d_%H%M%S") + f"_{n}.bin")
        tb.write_bytes(raw)
        print(f"  备份：{tb}")
    except OSError as e:
        print(f"  (backups/ 没写成功: {e})")

    path.write_bytes(out)
    print(f"  已写盘：{path}  ({len(out)} B)")
    print(f"  音擎 {len(weapons)} -> {len(kept)}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="清掉存档里模板不存在的音擎 id")
    ap.add_argument("--uid", type=int, default=666, help="玩家 uid（默认 666）")
    ap.add_argument("--all", action="store_true", help="扫存档目录里所有 USD_*.bin")
    ap.add_argument("--fix", action="store_true", help="真删（默认只检查）")
    ap.add_argument("--save-dir", default="", help="存档目录（默认用工具的自动探测）")
    ap.add_argument("--remielle", default="", help="remielle 仓库目录（读 WeaponTemplateTb.zon）")
    args = ap.parse_args()

    import gear_io
    import locate

    save_dir = Path(args.save_dir) if args.save_dir else Path(gear_io.SAVE_DIR)
    remielle = Path(args.remielle) if args.remielle else None
    if remielle is None:
        try:
            paths = locate.resolve_paths()
            remielle = Path(paths["remielle"]) if paths.get("remielle") else None
        except Exception:
            remielle = None

    valid, src = load_valid_weapon_ids(remielle)
    print(f"存档目录: {save_dir}")
    print(f"音擎 id 全集: {len(valid)} 条  来源: {src}")
    if not valid:
        print("!! 拿不到音擎 id 全集，无法判断哪些是表外的。用 --remielle 指定仓库目录。")
        return 2
    if not save_dir.is_dir():
        print(f"!! 存档目录不存在：{save_dir}")
        return 2

    targets = sorted(save_dir.glob("USD_*.bin")) if args.all else [save_dir / f"USD_{args.uid}.bin"]
    targets = [p for p in targets if p.is_file()]
    if not targets:
        print("!! 没找到存档文件")
        return 2

    rc = 0
    for p in targets:
        try:
            rc |= scan_one(p, valid, args.fix)
        except Exception as e:  # noqa: BLE001
            print(f"  !! {p.name} 处理失败: {type(e).__name__}: {e}")
            rc = 2

    if rc and not args.fix:
        print("\n加 --fix 真的删掉。删之前记得让角色下线。")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
