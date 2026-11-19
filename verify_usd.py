"""Verify USD_666.bin structure after generation."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from gen_usd import parse_message  # noqa: E402

path = Path(r"F:\3.2\remielle\Persistent\LocalStorage\USD_666.bin")
raw = path.read_bytes()
msg = parse_message(raw)
print("top fields:", sorted(msg))
print("size", len(raw))

if 2 in msg:
    avatars = parse_message(msg[2][0][1]).get(1, [])
    print("avatars", len(avatars))
    if avatars:
        a0 = parse_message(avatars[0][1])
        print("  first id", a0.get(1, [(0, 0)])[0][1], "level", a0.get(2, [(0, 0)])[0][1],
              "skills", [v for _, v in a0.get(8, [])], "equip uids", [v for _, v in a0.get(11, [])])

if 4 in msg:
    equips = parse_message(msg[4][0][1]).get(1, [])
    print("equip items", len(equips))
    if equips:
        e0 = parse_message(equips[0][1])
        print("  first uid", e0.get(1, [(0, 0)])[0][1], "id", e0.get(2, [(0, 0)])[0][1],
              "level", e0.get(3, [(0, 0)])[0][1], "star", e0.get(4, [(0, 0)])[0][1])
        props = [parse_message(p[1]) for p in e0.get(5, [])]
        for p in props:
            print("   prop", p.get(1, [(0, 0)])[0][1], p.get(2, [(0, 0)])[0][1], p.get(3, [(0, 0)])[0][1])
