"""战绩包：导出 / 导入（朋友之间传战绩用，不经过任何服务器）

为什么要有它：
    工具是**单机**的，战绩存在自己文档目录里。用户想把朋友的战绩收过来看/做统计，
    但不想搭服务器、也不想把 GitHub token 发给别人（那等于把代码仓库写权限送人）。
    所以走「文件」这条路：谁都能导出成一个 .zip，发微信/QQ/网盘，收到的人点导入。

包内布局（`manifest.json` 在最外层，其余与本地存档目录同构）：

    remielle-battlegrounds.zip
        manifest.json                     ← 版本 / 导出时间 / 场次清单
        2026-11-10/20261010_215344_run_x/meta.json
        2026-11-10/20261010_215344_run_x/combat-log.json
        2026-11-10/20261010_215344_run_x/card.png
        ...

★ 安全（导入时逐条校验，**不信任包里的任何路径**）：
    - 只收 `YYYY-MM-DD/<单场目录>/` 两层，深度写死，不做递归解压
    - 日期 / 单场目录名必须过 `_RE_DAY` / `_RE_RUN`（防 `../` 穿越、防绝对路径）
    - 只收三个白名单文件名：meta.json / combat-log.json / card.png
    - 单文件大小上限（png 40MB / json 40MB），整包解压前先看总量上限
    - 同名目录自动加后缀，**永不覆盖**本地已有战绩

★ 为什么不复用 save_battle()：那个按「现在时间」建档，导入的历史战绩会被改到今天的日期下。
   这里必须保留包里的原始日期/目录名，否则朋友那边 11-03 打的会显示成今天。
"""
from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import datetime
from pathlib import Path

import battle_store

MANIFEST_NAME = "manifest.json"
MANIFEST_KIND = "remielle-battlegrounds"
MANIFEST_VERSION = 1

ALLOWED_FILES = {"meta.json", "combat-log.json", "card.png"}
MAX_MEMBER_BYTES = 40 * 1024 * 1024      # 单个文件
MAX_TOTAL_BYTES = 512 * 1024 * 1024      # 整包解压后总量
MAX_RUNS = 2000                          # 防御性上限

_RE_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_RE_RUN = re.compile(r"^\d{8}_\d{6}(?:_[\w.\-]{1,48})?$")


def _valid_day(s: str) -> bool:
    """格式对 **且** 是真实存在的日期。

    ★ 只靠 `_RE_DAY` 不够：`2026-13-99`、`2026-02-31` 都能过正则，
    却会建出 `cards/2026-13-99/` 这种垃圾目录，`battle_store.list_days()`
    还会把它当一天列出来（那边用 `date.fromisoformat` 过滤，行为和这里不一致）。
    """
    if not _RE_DAY.match(str(s or "")):
        return False
    try:
        datetime.strptime(s, "%Y-%m-%d")
        return True
    except ValueError:
        return False


def _safe_rel(name: str) -> tuple[str, str, str] | None:
    """把 zip 里的成员名拆成 (day, run, filename)，不合法返回 None。"""
    parts = [p for p in str(name or "").replace("\\", "/").split("/") if p not in ("", ".")]
    if len(parts) != 3:
        return None
    day, run, fn = parts
    if not _valid_day(day):
        return None
    if not _RE_RUN.match(run):
        return None
    if fn not in ALLOWED_FILES:
        return None
    return day, run, fn


def export_zip(days: list[str] | None = None, *, include_raw: bool = True,
               include_png: bool = True) -> tuple[bytes, str]:
    """打包战绩。返回 (zip 字节, 建议文件名)。

    days=None → 全部；否则只打这些日期。include_raw=False 时不含 combat-log.json
    （体积能小一大截，但收的人就没法重新出图）。
    """
    root = battle_store._root()
    wanted = None
    if days:
        wanted = {d for d in days if _valid_day(str(d or ""))}

    entries: list[tuple[Path, str]] = []
    if root.exists():
        for day_dir in sorted(root.iterdir(), reverse=True):
            if not day_dir.is_dir() or not _valid_day(day_dir.name):
                continue
            if wanted is not None and day_dir.name not in wanted:
                continue
            for run_dir in sorted(day_dir.iterdir(), reverse=True):
                if not run_dir.is_dir() or not _RE_RUN.match(run_dir.name):
                    continue
                for fn in ("meta.json", "combat-log.json", "card.png"):
                    if fn == "combat-log.json" and not include_raw:
                        continue
                    if fn == "card.png" and not include_png:
                        continue
                    f = run_dir / fn
                    if f.is_file():
                        entries.append((f, f"{day_dir.name}/{run_dir.name}/{fn}"))

    manifest = {
        "kind": MANIFEST_KIND,
        "version": MANIFEST_VERSION,
        "exportedAt": datetime.now().isoformat(timespec="seconds"),
        "source": "盘子工坊",
        "includeRaw": bool(include_raw),
        "includePng": bool(include_png),
        "runs": len({e[1].rsplit("/", 1)[0] for e in entries}),
        "files": len(entries),
    }

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.writestr(MANIFEST_NAME, json.dumps(manifest, ensure_ascii=False, indent=1))
        for path, arc in entries:
            try:
                zf.write(path, arc)
            except OSError:
                continue  # 单个文件读不到就跳过，别让整包失败

    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    return buf.getvalue(), f"战绩_{stamp}.zip"


def peek_zip(data: bytes) -> dict:
    """导入前先看包里有什么（不写盘），给前端做确认。"""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        return {"ok": False, "error": f"不是有效的 zip：{e}"}

    manifest = None
    runs: dict[str, set[str]] = {}
    bad: list[str] = []
    total = 0

    with zf:
        names = zf.namelist()
        if MANIFEST_NAME in names:
            try:
                manifest = json.loads(zf.read(MANIFEST_NAME).decode("utf-8"))
            except Exception:  # noqa: BLE001
                manifest = None
        for name in names:
            if name == MANIFEST_NAME or name.endswith("/"):
                continue
            rel = _safe_rel(name)
            if rel is None:
                bad.append(name)
                continue
            day, run, fn = rel
            try:
                info = zf.getinfo(name)
            except KeyError:
                continue
            total += info.file_size
            runs.setdefault(day, set()).add(run)

    return {
        "ok": True,
        "manifest": manifest,
        "days": {d: len(r) for d, r in sorted(runs.items(), reverse=True)},
        "runCount": sum(len(r) for r in runs.values()),
        "totalBytes": total,
        "skipped": bad[:20],
        "skippedCount": len(bad),
    }


def import_zip(data: bytes) -> dict:
    """把战绩包写进本地存档目录。**永不覆盖**：同名目录自动加 _2 / _3。"""
    head = peek_zip(data)
    if not head.get("ok"):
        return head
    if head["totalBytes"] > MAX_TOTAL_BYTES:
        return {"ok": False, "error": f"包太大了（解压后 {head['totalBytes'] / 1048576:.0f} MB，"
                                     f"上限 {MAX_TOTAL_BYTES // 1048576} MB）"}
    if head["runCount"] > MAX_RUNS:
        return {"ok": False, "error": f"场次过多（{head['runCount']}，上限 {MAX_RUNS}）"}

    root = battle_store._root()
    imported: list[str] = []          # 写成功的单场目录
    skipped: list[str] = []
    # 同一个 run 目录下的三个文件要写进**同一个**目标目录，
    # 所以按 (day, run) 记住已经分配好的目录名（含去重后缀）。
    assigned: dict[tuple[str, str], Path] = {}

    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        return {"ok": False, "error": f"不是有效的 zip：{e}"}

    with zf:
        for name in zf.namelist():
            if name == MANIFEST_NAME or name.endswith("/"):
                continue
            rel = _safe_rel(name)
            if rel is None:
                skipped.append(name)
                continue
            day, run, fn = rel
            try:
                info = zf.getinfo(name)
            except KeyError:
                continue
            if info.file_size > MAX_MEMBER_BYTES:
                skipped.append(f"{name}（{info.file_size // 1048576}MB 超限）")
                continue

            day_dir = root / day
            key = (day, run)
            target = assigned.get(key)
            if target is None:
                target = day_dir / run
                n = 1
                while target.exists():
                    n += 1
                    target = day_dir / f"{run}_{n}"
                try:
                    day_dir.mkdir(parents=True, exist_ok=True)
                    target.mkdir(parents=True, exist_ok=False)
                except OSError as e:
                    skipped.append(f"{name}（{e}）")
                    continue
                assigned[key] = target

            try:
                payload = zf.read(name)
                # meta.json 顺手补来源标记，方便以后区分「自己的」和「朋友给的」
                if fn == "meta.json":
                    try:
                        meta = json.loads(payload.decode("utf-8"))
                        if isinstance(meta, dict):
                            meta.setdefault("importedFrom", "zip")
                            meta.setdefault("importedAt",
                                            datetime.now().isoformat(timespec="seconds"))
                            payload = json.dumps(meta, ensure_ascii=False, indent=1).encode("utf-8")
                    except Exception:  # noqa: BLE001
                        pass
                (target / fn).write_bytes(payload)
            except OSError as e:
                skipped.append(f"{name}（{e}）")

    imported = [str(p) for p in assigned.values()]

    # ★ 「轻量传递」支持（2026-11-10 用户要求）：包里可以**只带 combat-log.json + meta.json**，
    #   不带 card.png（体积能小到 1/10）。收端导入后，前端可以调 /api/battle/cards/run
    #   拿原始日志重新出图（regenRun 已有），不必让对方传 600KB 的 PNG。
    #   这里把「导入后仍然缺图」的场次报出来，前端据此提示「可以批量补图」。
    need_png: list[str] = []
    for day, run in assigned:
        target = assigned[(day, run)]
        if (target / "meta.json").is_file() and not (target / "card.png").is_file():
            need_png.append(f"{day}/{target.name}")

    return {
        "ok": True,
        "root": str(root),
        "runs": len(imported),
        "skipped": skipped[:20],
        "skippedCount": len(skipped),
        "needPng": need_png[:500],
        "needPngCount": len(need_png),
        "manifest": head.get("manifest"),
    }
