# -*- coding: utf-8 -*-
"""cleanup.py —— 清理工具跑久了堆下来的中间产物。

## 清什么（只清这两类，别的都不碰）

1. **结算 pb**：`<存档目录>/endbattle_<unix秒>.pb`
   remielle 打完一场就落一个（我们的补丁干的）。每个只有几十字节~1KB，
   但会无限堆 —— 用户看到目录里二十几个文件心里发毛。
   ★ 删掉不会丢战绩：**战绩表读的是服务端日志**（`=== Battle Result ===`），
     不是这些 pb。pb 只是「战绩卡」想画技能明细时的原料。

2. **补丁源码备份**：`<remielle>/remielle_patch_backup_<时间戳>/`
   每打一次补丁就多一个（v11.13 之前补丁是 6 个文件，之后 7 个）。
   只需要留最新的那份 —— `revert()` 也只认最新那份，旧的纯属占地方。

## 安全红线（改这个文件前先看）

- **绝不删 `USD_*.bin`**（玩家存档）、`CALENDAR.bin`、`GENERAL_DATA.bin`。
  只匹配 `endbattle_*.pb` 和 `remielle_patch_backup_*` 这两个模式。
- 删除前一律**按绝对路径二次校验**它的父目录确实是预期目录，
  防止 `save_dir` 配错时在别处乱删。
- 支持 `dry=True` 只算不删 —— 前端先预览再确认。
- 保留最新的 N 个（`keep`），`keep <= 0` 时**拒绝执行**（防止一键清空）。
"""
from __future__ import annotations

import shutil
from pathlib import Path

PB_GLOB = "endbattle_*.pb"
BACKUP_GLOB = "remielle_patch_backup_*"


def _human(n: int) -> str:
    f = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if f < 1024 or unit == "GB":
            return f"{f:.1f} {unit}" if unit != "B" else f"{int(f)} B"
        f /= 1024
    return f"{f:.1f} GB"


def _pb_files(save_dir: Path) -> list[Path]:
    """存档目录里的结算 pb，**按修改时间从新到旧**。"""
    if not save_dir.is_dir():
        return []
    out = [p for p in save_dir.glob(PB_GLOB) if p.is_file()]
    return sorted(out, key=lambda p: p.stat().st_mtime, reverse=True)


def _backup_dirs(remielle: Path) -> list[Path]:
    """补丁源码备份目录，**按目录名（时间戳）从新到旧**。

    目录名是 `remielle_patch_backup_YYYYmmdd_HHMMSS`，字符串排序 = 时间排序。
    """
    if not remielle.is_dir():
        return []
    out = [p for p in remielle.glob(BACKUP_GLOB) if p.is_dir()]
    return sorted(out, key=lambda p: p.name, reverse=True)


def _dir_bytes(p: Path) -> int:
    try:
        return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
    except OSError:
        return 0


def summary(save_dir: Path | None, remielle: Path | None) -> dict:
    """当前能清什么（只读，不删任何东西）。"""
    pbs = _pb_files(save_dir) if save_dir else []
    baks = _backup_dirs(remielle) if remielle else []

    return {
        "ok": True,
        "pb": {
            "dir": str(save_dir) if save_dir else "",
            "count": len(pbs),
            "bytes": sum(p.stat().st_size for p in pbs) if pbs else 0,
            "oldest": pbs[-1].name if pbs else "",
            "newest": pbs[0].name if pbs else "",
        },
        "backup": {
            "dir": str(remielle) if remielle else "",
            "count": len(baks),
            "bytes": sum(_dir_bytes(p) for p in baks),
            "names": [p.name for p in baks][:10],
            "newest": baks[0].name if baks else "",
        },
        "neverTouched": [
            "USD_<uid>.bin（玩家存档）",
            "CALENDAR.bin（危局期数）",
            "GENERAL_DATA.bin",
            "assets/ 与源码",
        ],
    }


def clean_pb(save_dir: Path, keep: int = 1, dry: bool = False) -> dict:
    """只留最新 `keep` 个结算 pb，其余删掉。

    ★ 战绩表不依赖这些文件（读的是服务端日志），删了不会「战绩消失」。
      只有「战绩卡」想画逐技能明细时才需要对应那一场的 pb。
    """
    if keep <= 0:
        return {"ok": False, "error": "keep 必须 >= 1（防止一键清空）"}
    if not save_dir or not save_dir.is_dir():
        return {"ok": False, "error": "存档目录不存在，没动任何文件"}

    pbs = _pb_files(save_dir)
    doomed = pbs[keep:]
    freed = sum(p.stat().st_size for p in doomed)
    if not dry:
        for p in doomed:
            try:
                # 二次校验：父目录必须真的是这个存档目录
                if p.resolve().parent != save_dir.resolve():
                    continue
                p.unlink()
            except OSError as e:  # noqa: BLE001
                return {"ok": False, "error": f"删除 {p.name} 失败：{e}",
                        "deleted": 0, "freed": 0}
    return {
        "ok": True, "dry": dry,
        "kept": len(pbs[:keep]), "deleted": len(doomed),
        "freed": freed, "freedHuman": _human(freed),
        "deletedNames": [p.name for p in doomed][:20],
        "keptNames": [p.name for p in pbs[:keep]],
        "dir": str(save_dir),
    }


def clean_backups(remielle: Path, keep: int = 1, dry: bool = False) -> dict:
    """只留最新 `keep` 个补丁源码备份目录，其余删掉。

    `revert()` 只认最新那份，所以多留的没有功能价值。
    """
    if keep <= 0:
        return {"ok": False, "error": "keep 必须 >= 1（防止一键清空）"}
    if not remielle or not remielle.is_dir():
        return {"ok": False, "error": "没找到 remielle 目录，没动任何东西"}

    baks = _backup_dirs(remielle)
    doomed = baks[keep:]
    freed = sum(_dir_bytes(p) for p in doomed)
    if not dry:
        for p in doomed:
            try:
                # 二次校验：必须直接挂在 remielle 下，且名字对得上
                if p.resolve().parent != remielle.resolve():
                    continue
                if not p.name.startswith("remielle_patch_backup_"):
                    continue
                shutil.rmtree(p)
            except OSError as e:  # noqa: BLE001
                return {"ok": False, "error": f"删除 {p.name} 失败：{e}",
                        "deleted": 0, "freed": 0}
    return {
        "ok": True, "dry": dry,
        "kept": len(baks[:keep]), "deleted": len(doomed),
        "freed": freed, "freedHuman": _human(freed),
        "deletedNames": [p.name for p in doomed],
        "keptNames": [p.name for p in baks[:keep]],
        "dir": str(remielle),
    }
