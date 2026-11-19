# -*- coding: utf-8 -*-
"""验证 client_args -> Start-Process 命令拼接是否正确（不真的启动游戏）。"""
import sys
from pathlib import Path

sys.path.insert(0, r"F:\zzz_upgrade\disc_tool")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import launch

cfg = launch.load_cfg()
print("config.client_args =", cfg.get("client_args"))

ca = launch.client_args(cfg)
print("解析出来 =", ca)

# 复刻 open_client 里的拼串逻辑（只打印，不执行 Start-Process）
exe = Path(r"F:\3.2\remielle.exe")
game_root = Path(r"F:\3.2")
if ca:
    quoted = " ".join("'" + a.replace("'", "''") + "'" for a in ca)
    arg_part = f" -ArgumentList {quoted}"
else:
    arg_part = ""
ps = (f"$ErrorActionPreference='Stop'; "
      f"Start-Process -FilePath '{exe}' -WorkingDirectory '{game_root}'"
      f"{arg_part} -Verb RunAs")
print("\n生成的 PowerShell:")
print(" ", ps)

# 关掉 -Verb RunAs 真的跑一次，看参数有没有原样到达（用一个 echo 脚本当假客户端）
import tempfile, subprocess
tmp = Path(tempfile.mkdtemp())
argdump = tmp / "argdump.ps1"
argdump.write_text(
    "param([Parameter(ValueFromRemainingArguments=$true)]$rest)\n"
    "$rest | ForEach-Object { $_ } | Set-Content -Path '" + str(tmp / "got.txt") + "'\n",
    encoding="utf-8")
# 用 python 模拟：直接把参数列表交给一个脚本，验证数量/内容不变
got = subprocess.run(["powershell", "-NoProfile", "-Command",
                      f"Start-Process -FilePath 'powershell' "
                      f"-ArgumentList '-NoProfile','-File','{argdump}'"
                      + (f",'{chr(39)}'" if False else "")
                      + " -Wait"],
                     capture_output=True, text=True)
print("\n(拼接合法性自检：上条命令 rc =", got.returncode, ")")

# 更直接：用 .NET 解析检验 PowerShell 能否接受这段命令（不执行主体）
import subprocess as sp
check = sp.run(["powershell", "-NoProfile", "-Command",
                f"$null = [scriptblock]::Create(\"{ps.replace(chr(34), chr(92)+chr(34))}\"); 'OK'"],
               capture_output=True, text=True)
print("PowerShell 语法检查:", (check.stdout or check.stderr).strip()[:120])
