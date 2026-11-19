from pathlib import Path
t = Path(r"F:\zzz_upgrade\disc_tool\index.html").read_text(encoding="utf-8")
i = t.find("async function exportBin")
print(t[i:i+1200])
