"""Compare an original (working) USD_*.bin against a tool-generated one."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gen_usd import parse_message  # noqa: E402
from gear_io import unpack_u32_list, verify_bin  # noqa: E402


def describe(path: Path) -> dict:
    raw = path.read_bytes()
    msg = parse_message(raw)
    out = {"path": str(path), "size": len(raw), "fields": sorted(msg)}
    if 2 in msg:
        items = parse_message(msg[2][0][1]).get(1, [])
        out["avatars"] = len(items)
        if items:
            im = parse_message(items[0][1])
            out["a0_fields"] = sorted(im)
            out["a0_skills_wire"] = [w for (w, _v) in im.get(8, [])]
            out["a0_equip_wire"] = [w for (w, _v) in im.get(11, [])]
    for n, name in ((3, "weapons"), (4, "equips")):
        if n in msg:
            out[name] = len(parse_message(msg[n][0][1]).get(1, []))
    out["verify"] = verify_bin(raw)
    return out


def main() -> None:
    paths = sys.argv[1:] or [
        str(Path.home() / "Downloads" / "USD_666.bin"),
    ]
    for p in paths:
        d = describe(Path(p))
        print("=" * 60)
        for k, v in d.items():
            print(f"{k}: {v}")


if __name__ == "__main__":
    main()
