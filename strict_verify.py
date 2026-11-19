"""Independent strict re-implementation of remielle rmpb decode (root.zig).

Used to verify a USD_*.bin really decodes the way gamesv will decode it.
Key rules copied from F:\\3.2\\remielle\\rmpb\\src\\root.zig:
  - WireTag is packed struct(u32): low 3 bits = WireType, high 29 = field number
  - VByte: low 7 bits = value, high bit = continuation
  - unknown fields are skipped by wire type
  - repeated scalar may be packed (wire 2) or single (wire 0)
"""
from __future__ import annotations

import sys
from pathlib import Path


class Malformed(Exception):
    pass


class R:
    def __init__(self, data: bytes):
        self.d = data
        self.i = 0

    def byte(self) -> int:
        if self.i >= len(self.d):
            raise EOFError
        b = self.d[self.i]
        self.i += 1
        return b

    def varint(self) -> int:
        shift = 0
        result = 0
        while True:
            b = self.byte()
            result |= (b & 0x7F) << shift
            if not (b & 0x80):        # continuation is the HIGH bit
                return result
            shift += 7
            if shift > 63:
                raise Malformed("varint too long")

    def eof(self) -> bool:
        return self.i >= len(self.d)

    def take(self, n: int) -> bytes:
        if self.i + n > len(self.d):
            raise Malformed("truncated")
        out = self.d[self.i:self.i + n]
        self.i += n
        return out


def skip(r: R, wt: int) -> None:
    if wt == 0:
        r.varint()
    elif wt == 1:
        r.take(8)
    elif wt == 2:
        n = r.varint()
        r.take(n)
    elif wt == 5:
        r.take(4)
    else:
        raise Malformed(f"bad wire type {wt}")


def parse(data: bytes) -> dict[int, list[tuple[int, object]]]:
    r = R(data)
    out: dict[int, list[tuple[int, object]]] = {}
    while not r.eof():
        wt_int = r.varint()
        wtype = wt_int & 7
        fnum = wt_int >> 3
        if wtype == 2:
            n = r.varint()
            out.setdefault(fnum, []).append((2, r.take(n)))
        elif wtype == 0:
            out.setdefault(fnum, []).append((0, r.varint()))
        elif wtype == 1:
            out.setdefault(fnum, []).append((1, r.take(8)))
        elif wtype == 5:
            out.setdefault(fnum, []).append((5, r.take(4)))
        else:
            raise Malformed(f"wire {wtype} field {fnum}")
    return out


def u32_list(entries: list[tuple[int, object]]) -> list[int]:
    out: list[int] = []
    for w, v in entries:
        if w == 0:
            out.append(int(v))
        elif w == 2:
            rr = R(v)  # type: ignore[arg-type]
            while not rr.eof():
                out.append(rr.varint())
    return out


def describe(path: Path) -> dict:
    raw = path.read_bytes()
    top = parse(raw)
    res: dict[str, object] = {
        "size": len(raw),
        "top_fields": sorted(top),
    }
    # basic
    if 1 in top:
        b = parse(top[1][0][1])  # type: ignore[index]
        res["basic"] = b
    # avatars: PlayerSave.2 -> AvatarSave{ items:1 = repeated AvatarItemSave }
    avatars = []
    for _w, save_item in top.get(2, []):
        asave = parse(save_item)  # type: ignore[arg-type]
        for _w2, item in asave.get(1, []):
            im = parse(item)  # type: ignore[arg-type]
            aid = u32_list(im.get(1, []))
            avatars.append({
                "id": aid[0] if aid else None,
                "level": u32_list(im.get(2, [])) or [None],
                "rank": u32_list(im.get(4, [])) or [None],
                "talents": u32_list(im.get(5, [])) or [None],
                "skills": u32_list(im.get(8, [])),
                "weaponUid": u32_list(im.get(10, [])) or [0],
                "equipUids": u32_list(im.get(11, [])),
                "fields": sorted(im),
            })
    res["avatars"] = avatars
    # weapons: PlayerSave.3 -> WeaponSave{ items:1 = repeated WeaponItemSave }
    weapons = []
    for _w, save_item in top.get(3, []):
        wsave = parse(save_item)  # type: ignore[arg-type]
        for _w2, item in wsave.get(1, []):
            im = parse(item)  # type: ignore[arg-type]
            weapons.append({
                "uid": (u32_list(im.get(1, [])) or [None])[0],
                "id": (u32_list(im.get(2, [])) or [None])[0],
                "level": (u32_list(im.get(3, [])) or [None])[0],
                "star": (u32_list(im.get(4, [])) or [None])[0],
                "refine": (u32_list(im.get(5, [])) or [None])[0],
            })
    res["weapons"] = weapons
    # equips
    # equips: PlayerSave.4 -> EquipSave{ items:1 = repeated EquipItemSave }
    equips = []
    for _w, save_item in top.get(4, []):
        esave = parse(save_item)  # type: ignore[arg-type]
        for _w2, item in esave.get(1, []):
            im = parse(item)  # type: ignore[arg-type]
            equips.append({
                "uid": (u32_list(im.get(1, [])) or [None])[0],
                "id": (u32_list(im.get(2, [])) or [None])[0],
            })
    res["equips"] = equips
    for f in (5, 6, 8, 9, 10):
        if f in top:
            res[f"field{f}"] = "present"
    return res


def main() -> None:
    for p in sys.argv[1:]:
        d = describe(Path(p))
        print("=" * 70)
        print(p)
        print("size      :", d["size"])
        print("top fields:", d["top_fields"])
        print("avatars   :", len(d["avatars"]))
        for a in d["avatars"]:
            print(f"  id={a['id']} lvl={a['level'][0]} rank={a['rank'][0]} "
                  f"tal={a['talents'][0]} wuid={a['weaponUid'][0]} "
                  f"equips={a['equipUids']} skills={a['skills']}")
        print("weapons   :", len(d["weapons"]))
        for w in d["weapons"][-4:]:
            print("  ", w)
        print("equips    :", len(d["equips"]))
        for k in ("field5", "field6", "field8", "field9", "field10"):
            if k in d:
                print(f"{k}: {d[k]}")


if __name__ == "__main__":
    main()
