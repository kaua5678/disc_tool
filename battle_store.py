"""战斗存档（战绩卡自动落盘 + 按日期归档）

为什么要它：原来只能手动拖 combat-log.json 进来。用户要的是「打完自动就有」，
所以由 server.py 在**每场战斗结束时**把解析结果落盘，按天分目录：
    cards/2026-10-30/20261030_215344_<局号>/
        meta.json          ← 队伍 / 总伤 / 评分 / 来源
        combat-log.json    ← 原始日志（有就存；可关）
        card.png           ← 战绩卡
想看最近几天 = 直接翻目录；想删 = 删那个目录（前端也提供删除按钮）。

★ 不是永久归档（用户明确否过 battle_history.json 那种"贵重"方案）：
  它是"按天分文件夹的原始文件 + 图"，删文件即删记录，没有数据库、没有索引服务。
  保留天数默认 30 天，超期自动清理（可在 config.json 关掉：battle_card_keep_days=0）。

为什么放 cards/ 而不是新目录：cards/ 已经在仓库里（命令行出图的产出目录），
且 pack_update / pack_portable 的 SKIP 规则天然不含它 —— 用户的战绩不会被发进更新包。
"""
from __future__ import annotations

import json
import os
import re
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_DIRNAME = "cards"

# 目录名：2026-10-30
_RE_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# 单场目录：20261030_215344_run_xxx
_RE_RUN = re.compile(r"^(\d{8})_(\d{6})(?:_(.+))?$")


def _root() -> Path:
    """战绩库存根目录。

    默认放在**用户文档目录**下（`<Documents>/盘子工坊战绩/<YYYY-MM-DD>/…`），
    不放仓库里 —— 原因有三：
      ① 战绩是玩家的个人数据，跟代码仓库混在一起以后不好搬/不好备份；
      ② 仓库整个目录有可能被打包分享（便携包/更新包），个人战绩不该跟着走；
      ③ 用户说「想删的可以删文件」—— 放在文档里更好找。

    config.json 的 `battle_card_dir` 可以覆盖（绝对路径或相对工具目录）。
    """
    try:
        cfg_path = ROOT / "config.json"
        if cfg_path.exists():
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            raw = str(cfg.get("battle_card_dir") or "").strip()
            if raw:
                cand = Path(raw)
                if not cand.is_absolute():
                    cand = ROOT / cand
                return cand
    except Exception:  # noqa: BLE001
        pass

    docs = None
    try:
        # Windows：优先用「文档」库（OneDrive 重定向也能拿到），退路 ~/Documents
        import ctypes
        from ctypes import wintypes

        CSIDL_PERSONAL = 5
        SHGFP_TYPE_CURRENT = 0
        buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
        if ctypes.windll.shell32.SHGetFolderPathW(None, CSIDL_PERSONAL, None, SHGFP_TYPE_CURRENT, buf) == 0:
            docs = Path(buf.value)
    except Exception:  # noqa: BLE001
        docs = None
    if not docs:
        docs = Path.home() / "Documents"
    return docs / "盘子工坊战绩"


def _safe(s: str, limit: int = 48) -> str:
    s = re.sub(r"[^\w.\-]+", "_", str(s or "")).strip("_")
    return s[:limit] or "run"


def save_battle(
    combat_log: dict | None,
    summary: dict,
    png: bytes | None,
    *,
    keep_raw: bool = True,
    when: datetime | None = None,
    tag: str = "",
) -> dict:
    """落盘一场战斗。返回 {'ok', 'dir', 'files'} 或 {'ok': False, 'error'}"""
    now = when or datetime.now()
    day = now.strftime("%Y-%m-%d")
    stamp = now.strftime("%Y%m%d_%H%M%S")
    folder_name = stamp + ("_" + _safe(tag) if tag else "")

    base = _root() / day
    target = base / folder_name
    n = 1
    while target.exists():  # 同一秒打两场也不覆盖
        n += 1
        target = base / f"{folder_name}_{n}"

    try:
        target.mkdir(parents=True, exist_ok=False)
    except OSError as e:
        return {"ok": False, "error": f"建目录失败：{e}"}

    files = []
    try:
        if keep_raw and combat_log is not None:
            raw_path = target / "combat-log.json"
            raw_path.write_text(json.dumps(combat_log, ensure_ascii=False), encoding="utf-8")
            files.append("combat-log.json")

        meta = dict(summary or {})
        meta["savedAt"] = now.isoformat(timespec="seconds")
        meta["day"] = day
        meta_path = target / "meta.json"
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        files.append("meta.json")

        if png:
            (target / "card.png").write_bytes(png)
            files.append("card.png")
    except OSError as e:
        return {"ok": False, "error": f"写文件失败：{e}", "dir": str(target)}

    return {"ok": True, "dir": str(target), "day": day, "files": files}


def list_days() -> list[dict]:
    """按天列出战绩（新的在前）。每项：{day, runs, damage, sizeBytes, dir}"""
    root = _root()
    if not root.exists():
        return []
    out = []
    for d in sorted((p for p in root.iterdir() if p.is_dir() and _RE_DAY.match(p.name)), reverse=True):
        runs = 0
        damage = 0
        size = 0
        latest = ""
        for sub in d.iterdir():
            if not sub.is_dir() or not _RE_RUN.match(sub.name):
                continue
            runs += 1
            meta_p = sub / "meta.json"
            if meta_p.exists():
                try:
                    m = json.loads(meta_p.read_text(encoding="utf-8"))
                    damage += int(m.get("totalDamage") or 0)
                    latest = max(latest, str(m.get("savedAt") or ""))
                except Exception:  # noqa: BLE001
                    pass
            for f in sub.rglob("*"):
                if f.is_file():
                    try:
                        size += f.stat().st_size
                    except OSError:
                        pass
        if runs:
            out.append({"day": d.name, "runs": runs, "damage": damage,
                        "sizeBytes": size, "latest": latest, "dir": str(d)})
    return out


def list_runs(day: str) -> list[dict]:
    """列出某一天的每场战斗（新的在前）"""
    if not _RE_DAY.match(str(day or "")):
        return []
    d = _root() / day
    if not d.exists():
        return []
    out = []
    for sub in sorted((p for p in d.iterdir() if p.is_dir() and _RE_RUN.match(p.name)), reverse=True):
        meta = {}
        mp = sub / "meta.json"
        if mp.exists():
            try:
                meta = json.loads(mp.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                meta = {}
        out.append({
            "id": sub.name,
            "dir": str(sub),
            "hasRaw": (sub / "combat-log.json").exists(),
            "hasPng": (sub / "card.png").exists(),
            "meta": meta,
        })
    return out


def get_run(day: str, run_id: str) -> dict | None:
    """取一场战斗的原始日志 + meta（给「重新出图」用）"""
    if not _RE_DAY.match(str(day or "")) or not _RE_RUN.match(str(run_id or "")):
        return None
    sub = _root() / day / run_id
    if not sub.is_dir():
        return None
    out = {"id": run_id, "day": day, "dir": str(sub), "meta": {},
           "combatLog": None, "pgnPath": None}
    mp = sub / "meta.json"
    if mp.exists():
        try:
            out["meta"] = json.loads(mp.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            pass
    rp = sub / "combat-log.json"
    if rp.exists():
        try:
            out["combatLog"] = json.loads(rp.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            out["combatLog"] = None
    pp = sub / "card.png"
    if pp.exists():
        out["pngPath"] = str(pp)
    return out


def png_path(day: str, run_id: str) -> Path | None:
    if not _RE_DAY.match(str(day or "")) or not _RE_RUN.match(str(run_id or "")):
        return None
    p = _root() / day / run_id / "card.png"
    return p if p.is_file() else None


def delete_run(day: str, run_id: str) -> dict:
    """删一场（整目录）。用户说「想删的可以删文件」——这里就是那个口子。"""
    if not _RE_DAY.match(str(day or "")) or not _RE_RUN.match(str(run_id or "")):
        return {"ok": False, "error": "day / id 不合法"}
    sub = _root() / day / run_id
    # 防手滑：必须真的是「战绩根/日期/场次」三层，且兄弟目录里有卡片或 meta
    if not sub.is_dir() or sub.parent.parent.resolve() != _root().resolve():
        return {"ok": False, "error": "找不到这场战斗"}
    if not (sub / "meta.json").exists() and not (sub / "card.png").exists():
        return {"ok": False, "error": "这个目录不像战绩目录（没有 meta.json / card.png），拒绝删除"}
    try:
        shutil.rmtree(sub)
    except OSError as e:
        return {"ok": False, "error": f"删除失败：{e}"}
    # 那天空了就把日期目录也收掉
    try:
        if not any(p.is_dir() for p in sub.parent.iterdir()):
            sub.parent.rmdir()
    except OSError:
        pass
    return {"ok": True, "deleted": f"{day}/{run_id}"}


def prune(keep_days: int) -> list[str]:
    """删掉超过 keep_days 天的整日目录。keep_days <= 0 表示不清理。"""
    if not keep_days or keep_days <= 0:
        return []
    root = _root()
    if not root.exists():
        return []
    cutoff = date.today() - timedelta(days=keep_days)
    removed = []
    for d in root.iterdir():
        if not d.is_dir() or not _RE_DAY.match(d.name):
            continue
        try:
            day = date.fromisoformat(d.name)
        except ValueError:
            continue
        if day < cutoff:
            try:
                shutil.rmtree(d)
                removed.append(d.name)
            except OSError:
                pass
    return removed


def store_size() -> int:
    """只统计日期目录（YYYY-MM-DD）里的体积，不算 cards/ 下其它东西。"""
    root = _root()
    if not root.exists():
        return 0
    total = 0
    for d in root.iterdir():
        if not d.is_dir() or not _RE_DAY.match(d.name):
            continue
        for f in d.rglob("*"):
            if f.is_file():
                try:
                    total += f.stat().st_size
                except OSError:
                    pass
    return total
