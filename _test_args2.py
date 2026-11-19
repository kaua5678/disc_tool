# -*- coding: utf-8 -*-
"""实测：client_args 走 Start-Process 后，子进程收到的 argv 是否原样。

不启动游戏，用一个「假客户端」= python.exe + 一段 dump argv 的脚本。
重点验证 -ArgumentList 的引号拼接没有把参数拆散 / 吞掉。
"""
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, r"F:\zzz_upgrade\disc_tool")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import launch

cfg = launch.load_cfg()
ca = launch.client_args(cfg)

tmp = Path(tempfile.mkdtemp())
dump = tmp / "dump.py"
dump.write_text("import sys, json\n"
                "open(r'%s', 'w', encoding='utf-8').write(json.dumps(sys.argv[1:]))\n"
                % (tmp / "got.json"), encoding="utf-8")

# 模拟 open_client 的拼串（去掉 -Verb RunAs，避免弹 UAC）
exe = sys.executable
all_args = [str(dump)] + ca
cmdline = " ".join(('"' + a + '"') if (" " in a or "\t" in a) else a for a in all_args)
ps = "Start-Process -FilePath '" + exe + "' -ArgumentList \"" + cmdline.replace('"', '`"') + "\" -Wait -NoNewWindow"
r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                   capture_output=True, text=True, timeout=120)
print("Start-Process rc =", r.returncode, (r.stderr or "").strip()[:200])

import json
got = json.loads((tmp / "got.json").read_text(encoding="utf-8"))
print("期望参数:", ca)
print("实际收到:", got)
print("完全一致:", got == ca)
print("数量:", len(got), "vs", len(ca))
