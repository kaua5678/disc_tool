"""存档体检（只读，不改任何文件）：查「盘子 uid 撞号 / 盘位与 itemId 不符」这类写坏的症状。

用法：
    python check_save.py               # 体检本机存档（按 config.json 的 save_dir + USD_<uid>.bin，默认 666）
    python check_save.py some.bin      # 体检指定的 bin
    python check_save.py --backups     # 顺手把 backups/ 里的历史快照也扫一遍，找出最近一份干净的

症状对照：游戏里「改什么套装都没用 / 好几件盘长得一模一样」，通常就是这里报了
「同一件盘被多个盘位引用」。这份脚本只读不写；修复走齿轮工坊的「从仓库穿戴」或恢复备份。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

# 控制台默认是 936(GBK)，打印 ✓ 这类字符会 UnicodeEncodeError 直接崩；统一走 UTF-8。
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, OSError):
    pass

from gear_io import SAVE_DIR, load_gear, verify_bin  # noqa: E402


def audit(path: Path, label: str = "") -> dict:
    raw = path.read_bytes()
    # 两种格式都认：legacy (protobuf USD_*.bin) / cecilia (<uid>.bin)。以前这里写死
    # verify_bin + load_gear，只认 legacy —— 把 cecilia 的 players/1.bin 丢进来会
    # ValueError: wire 7 直接崩。
    fmt = ""
    try:
        fmt = __import__("gear_io").detect_save_format(raw)
    except Exception:  # noqa: BLE001
        fmt = ""
    check = __import__("gear_io").unified_verify_bin(raw, fmt=fmt or None)
    g = __import__("gear_io").unified_load_gear(666, raw=raw, fmt=fmt or None)
    worn = [(a["id"], i + 1, d) for a in g["agents"] for i, d in enumerate(a.get("discs") or []) if d]
    uids = [d["uid"] for _aid, _p, d in worn if d.get("uid") is not None]
    dup = {}
    for u in uids:
        dup[u] = dup.get(u, 0) + 1
    shared = {u: n for u, n in dup.items() if n > 1}
    mism = [(aid, pos, d["itemId"], d["uid"]) for aid, pos, d in worn if d.get("slot") != pos]

    print(f"== {label or path.name}")
    print(f"   角色 {len(g['agents'])} · 戴着的盘 {len(worn)} 件 · 唯一 uid {len(set(uids))} · 仓库 {len(g.get('bagDiscs') or [])} 件")
    print(f"   结构自检：{'OK' if check.get('ok') and not check.get('missing') else 'FAIL ' + str(check)}")
    if not check.get("problems"):
        print("   一致性：OK —— 没有撞号，也没有盘位与 itemId 不符")
    else:
        print("   一致性：有问题！")
        for p in check["problems"]:
            print("     - " + p)
        for u, n in sorted(shared.items()):
            who = [(aid, pos) for aid, pos, d in worn if d.get("uid") == u]
            print(f"     · uid {u} 被 {n} 个盘位引用：{who}")
        for aid, pos, iid, u in mism:
            print(f"     · 角色 {aid} 第 {pos} 号位 放着 {iid}（itemId 说它是 {iid % 10} 号位）uid {u}")
    return {"problems": check.get("problems") or [], "ok": not check.get("problems"), "path": path}


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("--")]
    want_backups = "--backups" in argv
    path = Path(args[0]) if args else (SAVE_DIR / "USD_666.bin")
    if not path.exists():
        print(f"找不到存档：{path}")
        return 2
    res = audit(path)

    if want_backups:
        bdir = path.parent / "backups"
        if bdir.is_dir():
            print(f"\n== 扫 backups/（找最近一份干净的）")
            clean = []
            for f in sorted(bdir.glob("*.bin")):
                try:
                    c = verify_bin(f.read_bytes())
                except Exception as e:  # noqa: BLE001
                    print(f"   {f.name}: 读不了（{e}）")
                    continue
                if c.get("problems"):
                    print(f"   {f.name}: 脏 —— {c['problems'][0]}")
                else:
                    clean.append(f)
                    print(f"   {f.name}: 干净 ✓")
            if clean:
                print(f"\n最近一份干净快照：{clean[-1]}")
                print("（要回滚就把它复制成 USD_666.bin；覆盖前记得先备份当前这份）")
            else:
                print("\n没找到干净快照 —— 那就得手动修（比如把重复引用的盘位在工具里重穿一遍）")

    print("\n结论：" + ("存档是好的，放心用。" if res["ok"] else "存档有坏盘位，先别继续写，先修。"))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
