# -*- coding: utf-8 -*-
"""真实存档写盘的端到端验证（严格模拟 index.html 的 buildExportPayload）。

关键教训（2026-12-04 第一次试跑踩到）：payload 必须带 `extraFields`，
否则 build_bin_from_gear 的字段 6/7/8/10 会整个消失（hall / mctime / team /
accessory 全丢）。所以这里**照抄前端 payload 形状**，不多不少。

用法：python favorite_verify_real.py [--write]
  不带 --write 只预览（写 _favorite_verify_out.bin，不碰真档）
"""
import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gear_io
from gear_io import parse_message

SAVE = Path(r"F:\3.2\remielle\Persistent\LocalStorage\USD_666.bin")
OUT = Path(r"F:\zzz_upgrade\_favorite_verify_out.bin")
UID = 666


def payload_like_frontend(g: dict) -> dict:
    """和 index.html 的 buildExportPayload() 一致。"""
    return {
        "playerUid": UID,
        "agents": [{
            "id": a["id"], "name": a.get("name"), "level": a.get("level"),
            "rank": a.get("rank"), "talents": a.get("talents"),
            "skills": a.get("skills"), "awaken": a.get("awaken"),
            "weaponUid": a.get("weaponUid") or 0,
            "skin": a.get("skin") or 0,
            "form": a.get("form") or 0,
            "favorite": bool(a.get("favorite")),
            "discs": a.get("discs") or [],
        } for a in g["agents"]],
        "weapons": g.get("weapons") or [],
        "bagDiscs": g.get("bagDiscs") or [],
        "extraFields": g.get("extraFields") or {},
        "origRaw": g.get("origRaw"),
        "deletedIds": g.get("deletedIds") or [],
        "changedIds": list(g.get("changedIds") or []),
        "changedEquipUids": list(g.get("changedEquipUids") or []),
        "changedWeapons": bool(g.get("changedWeapons")),
        "changedBuddies": bool(g.get("changedBuddies")),
        "buddies": g.get("buddies") or [],
        "changedQuickTeams": bool(g.get("changedQuickTeams")),
        "quickTeams": g.get("quickTeams") or [],
    }


def main() -> int:
    write = "--write" in sys.argv
    raw = SAVE.read_bytes()
    g = gear_io.load_gear(UID, raw=raw)
    ids = [a["id"] for a in g["agents"]]
    before_fav = {a["id"]: bool(a.get("favorite")) for a in g["agents"]}

    work = copy.deepcopy(g)
    test_ids = ids[:2]
    for a in work["agents"]:
        a["favorite"] = a["id"] in test_ids
    work["changedIds"] = list(test_ids)

    data = gear_io.build_bin_from_gear(payload_like_frontend(work))
    chk = gear_io.verify_bin(data)
    print("verify:", chk.get("ok"), chk.get("problems") or "")

    # 结构比对：顶层字段必须一个不少
    ma, mb = parse_message(data), parse_message(raw)
    print("顶层字段:", sorted(ma), "| 原档:", sorted(mb))
    missing = sorted(set(mb) - set(ma))
    print("丢失的顶层字段:", missing or "无")

    # 逐角色比对：只允许 field 7 变化
    def avatars(m):
        out = {}
        for _w, it in parse_message(m[2][0][1]).get(1, []):
            im = parse_message(it)
            out[im.get(1, [(0, 0)])[0][1]] = im
        return out

    A, B = avatars(ma), avatars(mb)
    diffs = []
    for k in sorted(A):
        keys = set(A[k]) | set(B.get(k, {}))
        for kk in sorted(keys):
            if A[k].get(kk) != B.get(k, {}).get(kk):
                diffs.append((k, kk, A[k].get(kk), B.get(k, {}).get(kk)))
    print("角色差异（应只有 field 7）:", diffs)

    gc = gear_io.load_gear(UID, raw=data)
    after_fav = {a["id"]: bool(a.get("favorite")) for a in gc["agents"]}
    print("写后收藏:", [i for i, v in after_fav.items() if v], "期望:", test_ids)
    print("其它角色收藏未被改动:",
          all(after_fav[i] == before_fav[i] for i in ids if i not in test_ids))

    ok = (chk.get("ok") and not missing
          and all(d[1] == 7 for d in diffs)
          and all(after_fav[i] == (i in test_ids) for i in ids))
    print("VERDICT:", "OK" if ok else "PROBLEM")

    if write and ok:
        SAVE.write_bytes(data)
        print("已写入真存档")
    else:
        OUT.write_bytes(data)
        print("预览写到", OUT)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
