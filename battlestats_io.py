# -*- coding: utf-8 -*-
"""读取 3.5.2 服务端自己写的战斗配装侧车 endbattle_<n>_loadout.json。"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

from gen_usd import EQUIP_UID_BASE, WEAPON_UID_BASE

LOADOUT_RE = re.compile(r"^endbattle_(\d+)_loadout\.json$", re.IGNORECASE)
DEFAULT_DIR_NAME = "battlestats"


def _cfg_dir() -> Path | None:
    try:
        cfg = json.loads((Path(__file__).resolve().parent / "config.json").read_text(encoding="utf-8-sig"))
    except Exception:
        return None
    raw = str(cfg.get("battle_loadout_dir") or "").strip()
    if raw:
        return Path(raw)
    save = str(cfg.get("save_dir") or "").strip()
    if save:
        return Path(save).parent.parent / DEFAULT_DIR_NAME
    return None


def resolve_dir(root: str | None = None) -> Path:
    raw = root or os.environ.get("ZZZ_BATTLE_LOADOUTS_DIR") or str(_cfg_dir() or "")
    return Path(raw) if raw else Path("")


def list_loadouts(root: str | Path) -> list[dict]:
    root = Path(root)
    out = []
    if root.is_dir():
        for p in root.iterdir():
            m = LOADOUT_RE.match(p.name)
            if m and p.is_file():
                out.append({"seq": int(m.group(1)), "path": str(p), "name": p.name, "size": p.stat().st_size})
    return sorted(out, key=lambda x: x["seq"])


def _prop_to_gear(p: dict, kind: str) -> dict:
    return {"key": int(p.get("key") or 0), "base": int(p.get("base_value") or 0),
            "add": int(p.get("add_value") or 0), "name": "", "kind": kind}


def load_loadout(path: str | Path) -> dict:
    path = Path(path)
    doc = json.loads(path.read_text(encoding="utf-8-sig"))
    agents = []
    for av in doc.get("avatars") or []:
        w = av.get("weapon") or {}
        weapon = None
        if w.get("id"):
            weapon = {"uid": int(w.get("uid") or 0) - WEAPON_UID_BASE, "id": int(w.get("id") or 0),
                      "level": int(w.get("level") or 0), "star": int(w.get("star") or 0),
                      "refine": int(w.get("refine") or 0)}
        discs = []
        for d in av.get("drive_discs") or []:
            props = d.get("properties") or []
            main = None
            subs = []
            for i, p in enumerate(props):
                g = _prop_to_gear(p, "main" if i == 0 else "sub")
                if i == 0:
                    main = g
                elif g["key"]:
                    subs.append(g)
            discs.append({"slot": int(d.get("slot") or 0), "uid": int(d.get("uid") or 0) - EQUIP_UID_BASE,
                          "itemId": int(d.get("id") or 0), "level": int(d.get("level") or 0),
                          "star": int(d.get("star") or 0), "main": main, "subs": subs})
        discs.sort(key=lambda x: x["slot"])
        agents.append({"id": int(av.get("avatar_id") or 0), "name": str(av.get("avatar_id") or ""),
                       "mindscape": (av.get("mindscape") or {}).get("level") if isinstance(av.get("mindscape"), dict) else av.get("mindscape"),
                       "potential": av.get("potential"), "weapon": weapon,
                       "weaponUid": (WEAPON_UID_BASE + weapon["uid"]) if weapon else 0, "discs": discs})
    return {"format": "endbattle-loadout/1", "path": str(path), "seq": doc.get("seq"),
            "avatar_id_source": doc.get("avatar_id_source"), "agents": agents}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Read 3.5.2 endbattle_*_loadout.json")
    ap.add_argument("--dir", default=None)
    ap.add_argument("--file", default=None)
    ap.add_argument("--seq", type=int, default=None)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    paths = []
    if a.file:
        paths = [Path(a.file)]
    else:
        root = resolve_dir(a.dir)
        if not root.is_dir():
            print(json.dumps({"error": "battlestats dir not found: %s" % root}, ensure_ascii=False))
            return 2
        for item in list_loadouts(root):
            if a.seq is None or item["seq"] == a.seq:
                paths.append(Path(item["path"]))
    if not paths:
        print("no endbattle_*_loadout.json found")
        return 2
    docs = [load_loadout(p) for p in paths]
    if a.json:
        print(json.dumps(docs, ensure_ascii=False, indent=2))
    else:
        for d in docs:
            print("%s seq=%s avatars=%d source=%s" % (Path(d["path"]).name, d["seq"], len(d["agents"]), d["avatar_id_source"]))
            for ag in d["agents"]:
                w = ag["weapon"] or {}
                print("  avatar %s weapon uid=%s id=%s lv=%s ref=%s discs=%s" % (
                    ag["id"], w.get("uid"), w.get("id"), w.get("level"), w.get("refine"),
                    [(x["slot"], x["uid"], x["itemId"], x["level"]) for x in ag["discs"]]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
