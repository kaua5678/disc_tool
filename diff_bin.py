"""Diff two USD_*.bin files at protobuf field level."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gen_usd import parse_message  # noqa: E402
from gear_io import unpack_u32_list  # noqa: E402


def flat(data: bytes, prefix: str = "") -> dict:
    """Flatten to dotted path -> list of (wire, value)."""
    out: dict[str, list] = {}
    msg = parse_message(data)
    for fnum, entries in msg.items():
        key = f"{prefix}{fnum}"
        for wire, v in entries:
            if wire == 2:
                out.setdefault(key, []).append(("msg", v))
                # try recursive
                try:
                    sub = flat(v, key + ".")
                    for k2, v2 in sub.items():
                        out.setdefault(k2, []).extend(v2)
                except Exception:
                    pass
            else:
                out.setdefault(key, []).append((wire, v))
    return out


def dump(path: Path) -> dict:
    raw = path.read_bytes()
    return flat(raw)


def main() -> None:
    a, b = Path(sys.argv[1]), Path(sys.argv[2])
    da, db = dump(a), dump(b)
    keys = sorted(set(da) | set(db))
    print(f"{'field':<28} {'orig':<22} {'mine':<22}")
    print("-" * 74)
    for k in keys:
        va = da.get(k)
        vb = db.get(k)
        if va == vb:
            continue
        def fmt(v):
            if v is None:
                return "-"
            items = [x[1] for x in v]
            if len(items) > 4:
                return f"n={len(items)} first={items[:3]}"
            return str(items)
        print(f"{k:<28} {fmt(va):<22} {fmt(vb):<22}")


if __name__ == "__main__":
    main()
