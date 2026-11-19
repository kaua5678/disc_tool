import re
from pathlib import Path
t = Path(r"F:\zzz_upgrade\disc_tool\index.html").read_text(encoding="utf-8")
static = set(re.findall(r'id="(\w+)"', t.split("<script>")[0]))
script = t.split("<script>", 1)[1]
dyn = set(re.findall(r'id="(\w+)"', script))
handlers = set(re.findall(r'\$\("(\w+)"\)\.(?:onclick|onchange|oninput)', script))
print("handlers", len(handlers))
missing = sorted(handlers - static - dyn)
print("missing ids for handlers:", missing)
# functions defined
funcs = set(re.findall(r"function (\w+)", script))
calls = set(re.findall(r"(\w+)\(", script))
# crude
print("has renderEditor", "renderEditor" in funcs)
print("has build/export", "exportBin" in funcs)
