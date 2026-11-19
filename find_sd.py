from pathlib import Path
t = Path(r"F:\zzz_upgrade\disc_tool\index.html").read_text(encoding="utf-8")
i = t.find("function setDirty")
print(t[i:i+900])
