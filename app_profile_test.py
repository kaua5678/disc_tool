# -*- coding: utf-8 -*-
"""验证 prepare_app_profile：拿真实 .app_profile 的副本跑，确认 exit_type 和 Sessions 都被清。"""
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, r"F:\zzz_upgrade\disc_tool")
from app import prepare_app_profile

SRC = Path(r"F:\zzz_upgrade\disc_tool\.app_profile")
tmp = Path(tempfile.mkdtemp(prefix="appprof_")) / ".app_profile"
shutil.copytree(SRC, tmp)

prefs = tmp / "Default" / "Preferences"
before = json.loads(prefs.read_text(encoding="utf-8", errors="replace"))
sess = tmp / "Default" / "Sessions"
before_files = sorted(p.name for p in sess.iterdir()) if sess.is_dir() else []
print("before: exit_type =", before.get("profile", {}).get("exit_type"),
      "| Sessions:", len(before_files), "个")

prepare_app_profile(tmp)

after = json.loads(prefs.read_text(encoding="utf-8", errors="replace"))
after_files = sorted(p.name for p in sess.iterdir()) if sess.is_dir() else []
print("after : exit_type =", after.get("profile", {}).get("exit_type"),
      "| exited_cleanly =", after.get("profile", {}).get("exited_cleanly"),
      "| Sessions:", len(after_files), "个")

ok1 = after.get("profile", {}).get("exit_type") == "Normal"
ok2 = after.get("profile", {}).get("exited_cleanly") is True
ok3 = len(after_files) == 0
ok4 = after.get("session", {}).get("restore_on_startup") == 5
print("exit_type=Normal:", ok1, "| exited_cleanly=True:", ok2,
      "| Sessions 清空:", ok3, "| restore_on_startup=5:", ok4)

# 幂等：再跑一次不能炸
prepare_app_profile(tmp)
print("第二次调用后 exit_type =", json.loads(prefs.read_text(encoding='utf-8')).get("profile", {}).get("exit_type"))

shutil.rmtree(tmp.parent, ignore_errors=True)
sys.exit(0 if (ok1 and ok2 and ok3 and ok4) else 1)
