import re
from pathlib import Path

src = Path(r"F:\zzz_upgrade\disc_tool")
files = [
    "server.py", "gear_io.py", "gen_usd.py",
    "add_agents.py", "compare_bin.py", "diff_bin.py", "strict_verify.py",
]
pat = re.compile(r"""r?["']((?:[A-Za-z]:)?\\[^"']+)["']""")
for f in files:
    p = src / f
    if not p.exists():
        continue
    t = p.read_text(encoding="utf-8", errors="replace")
    for m in pat.finditer(t):
        s = m.group(1)
        if s.startswith("F:") or s.startswith("C:") or "zzz_upgrade" in s:
            print(f"{f}: {s}")
