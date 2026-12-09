# -*- coding: utf-8 -*-
"""updater.py —— 客户端检查更新 / 自动升级。

## 更新链路

    version.json (GitHub Release 附件或 raw 文件)
        ↓ 比对 version
    有新版本 → 下载 update_<ver>.zip
        ↓ 校验 sha256（防止下到半截或被改）
    解压覆盖 → 删除 _removed.json 里列的旧文件
        ↓
    提示「重启生效」

## 关键设计

1. **只更新代码，不动 runtime**
   用户机器上的 `runtime\\`（Python 解释器）和 `config.json`（路径配置）永远不碰。
   所以更新包只有几百 KB，而不是 46 MB。

2. **绝不覆盖用户数据**
   `config.json` / `battle_history.json` / 存档文件都不在更新包里。
   解压前还会再过滤一遍白名单（双保险）。

3. **失败不破坏现有安装**
   先下到临时目录 → 校验 → 逐文件替换（每个文件先备份 .old）。
   任何一步失败就回滚，不会留下半个新版本。

4. **GitHub 访问不稳时的退路**
   优先走 `https://github.com/<repo>/releases/latest/download/version.json`
   （Release 附件，走 CDN）；失败再试 `raw.githubusercontent.com`。

## 用法

    python updater.py --check          # 只看有没有新版（不下载）
    python updater.py                  # 检查并更新
    python updater.py --repo user/repo # 临时指定仓库
    python updater.py --url <json地址> # 临时指定 version.json 地址

作为模块用（app.py 会调）：

    from updater import check_update, apply_update
    info = check_update()      # None 或 {version, notes, ...}
    apply_update(info)         # 下载并替换
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VERSION_PATH = ROOT / "version.json"
CFG_PATH = ROOT / "config.json"
BACKUP_DIR = ROOT / ".old_version"

# 更新的文件白名单：只允许覆盖这些后缀，杜绝"更新包把 runtime 或存档搞坏"
# .bin 只放行 default_save.bin（种子档，2026-12-07 起是**新端 v15**）；用户存档 USD_*.bin 不在更新包里也不该被覆盖
# ★ `.js` / `.mjs` 是 2026-11-02 补进来的（真踩到）：`analytics/` 下的战绩卡脚本
#   全是 .js，以前**全部被静默跳过** —— 更新包里有新版本，装完却还是旧脚本，
#   日志里只有一行「跳过非白名单文件 analytics/xxx.js」。用户永远拿不到战绩卡修复。
ALLOW_SUFFIX = {".py", ".html", ".js", ".mjs", ".json", ".bat", ".md", ".png",
                ".ico", ".txt", ".zon", ".bin"}
# 这些名字永远不覆盖（用户数据 / 配置）
NEVER_OVERWRITE = {"config.json", "battle_history.json"}

UA = "disc_tool-updater/1.0"

# ★ 仓库硬兜底：config.json 里没有 update_repo 时用它。
#   为什么必须有：全量包（update_*.zip）里**故意不含 config.json**（那是用户数据，更新也永不覆盖），
#   所以「从压缩包全新解压」的机器上根本没有 config.json → 拿不到 update_repo → 更新检查静默失效。
#   2026-10-31 实测踩到：全新解压后 `updater.py --check` 只说「已是最新（或检查失败）」，
#   用户以为没更新。仓库地址是公开常量，写死在这里不涉及任何敏感信息。
DEFAULT_REPO = "kaua5678/disc_tool"


def load_cfg() -> dict:
    if CFG_PATH.is_file():
        try:
            return json.loads(CFG_PATH.read_text(encoding="utf-8-sig"))
        except (json.JSONDecodeError, UnicodeDecodeError, OSError):
            return {}
    return {}


def local_version() -> str:
    try:
        return str(json.loads(VERSION_PATH.read_text(encoding="utf-8")).get("version") or "0")
    except (json.JSONDecodeError, UnicodeDecodeError, OSError):
        return "0"


def _candidate_urls(cfg: dict, repo: str, url: str) -> list[str]:
    """按优先级给出 version.json 的候选地址。"""
    if url:
        return [url]
    repo = repo or str(cfg.get("update_repo") or "") or DEFAULT_REPO
    out: list[str] = []
    if repo:
        out.append(f"https://github.com/{repo}/releases/latest/download/version.json")
        out.append(f"https://api.github.com/repos/{repo}/releases/latest")
        # ★★★ 2026-12-08 真事故：raw 这条**曾经长期指向旧版本**（version.json 只在本地 bump、
        #   没提交进仓库 → raw 上还是 2026.11.52）。而 release 直连在国内经常超时，
        #   于是回落到 raw → 用户永远看到「已是最新 2026.11.52」，而 releases/latest 早就是新版。
        #   ⇒ raw 只当**最后**的兜底，并且**必须**和 release 说的是同一件事（发版时提交 version.json）。
        out.append(f"https://raw.githubusercontent.com/{repo}/main/version.json")
        out.append(f"https://raw.githubusercontent.com/{repo}/master/version.json")
    if cfg.get("update_json"):
        out.insert(0, str(cfg["update_json"]))
    return out


def _meta_from_api(obj: dict) -> dict | None:
    """把 GitHub API 的 release 对象转成和 version.json 同形的 meta。

    为什么要它：国内直连 `github.com/.../releases/latest/download/version.json`
    实测要 26 秒，而 `api.github.com` 只要 11 秒。
    ★ API 对象里没有 sha256 —— **这里不去取**（会拖慢检查，而检查要秒回）。
      只记下 tag 下 version.json 附件的地址 `_versionJsonUrl`，
      等真正点「立即更新」时再由 apply_update 去补校验值（那时慢一点无所谓）。
    """
    if not isinstance(obj, dict):
        return None
    tag = str(obj.get("tag_name") or "").strip()
    version = tag[1:] if tag[:1] in ("v", "V") else tag
    if not version:
        return None
    meta: dict = {"version": version, "notes": obj.get("body") or ""}
    for a in obj.get("assets") or []:
        name = str(a.get("name") or "")
        url = a.get("browser_download_url") or ""
        api = str(a.get("url") or "")      # ★ 资产 API 地址（Accept: octet-stream 可直下）
        if name.startswith("update_") and name.endswith(".zip"):
            meta["file"] = name
            meta["size"] = a.get("size") or 0
            meta["_browser_url"] = url
            if api:
                meta["_assetApiUrl"] = api
        elif name == "version.json":
            meta["_versionJsonUrl"] = url
            if api:
                meta["_versionJsonApiUrl"] = api
    if not meta.get("file"):
        return None
    return meta


def _ensure_sha(meta: dict, log=print) -> None:
    """安装前补 sha256（只在 meta 里没有时补一次）。

    来源优先级：meta 自带（version.json 那条路）→ `_versionJsonUrl` 附件。
    拿不到就让 apply_update 走「跳过校验 + 明确警告」，绝不假装校验过。

    ★ 2026-11-02 补：**顺便把 `core` 清单也补进来**。
      `api.github.com` 那条路先回的时候，meta 里没有 sha256 / core（API 的 release
      对象不带），于是「装完自检」拿到的 core 是空的 → 静默通过 → 用户其实是混合版本
      也发现不了。真升级演练就是这么暴露出来的（自检 staleCore=False 但本地 version.json
      里根本没有 core 键）。这里统一从 tag 下的 version.json 附件补齐。
    """
    want_core = not isinstance(meta.get("core"), dict) or not meta.get("core")
    if meta.get("sha256") and not want_core:
        return

    # ★ 两条候选：① github.com 直连（国内常 SSL 握手超时）② api.github.com 资产接口。
    #   只试第一条的话，超时后会静默跳过校验 + 自检（2026-11-04 演练抓到的假绿）。
    #   每项是 (地址, 是否走资产 API) —— **别靠 URL 里有没有 /releases/assets/ 判断**，
    #   那样换个域名/伪造 URL 就失灵（回归测试当场抓到的）。
    cands: list[tuple[str, bool]] = []
    if meta.get("_versionJsonUrl"):
        cands.append((str(meta["_versionJsonUrl"]), False))
    if meta.get("_versionJsonApiUrl"):
        cands.append((str(meta["_versionJsonApiUrl"]), True))
    if not cands:
        if want_core:
            log("[i] 拿不到 core 清单（这条更新源不带 version.json 附件），跳过装完自检")
        return

    vj = None
    last_err = ""
    for u, via_api in cands:
        try:
            raw = _get_asset(u) if via_api else _get(u, timeout=20.0)
            vj = json.loads(raw.decode("utf-8"))
            break
        except Exception as e:  # noqa: BLE001
            last_err = f"{type(e).__name__}"
            continue
    if not isinstance(vj, dict):
        log(f"[i] 取校验值失败（{last_err or '未知'}），这次不做 sha256 校验")
        if want_core:
            log("[!] 没有 core 清单 → 跳过装完自检（这次无法确认文件是否都是同一版）")
        return
    if str(vj.get("version") or "") != str(meta.get("version") or ""):
        log("[i] 附件里的版本号对不上，跳过装完自检")
        return
    if vj.get("sha256") and not meta.get("sha256"):
        meta["sha256"] = str(vj["sha256"])
        meta["file"] = str(vj.get("file") or meta.get("file") or "")
        if vj.get("size"):
            meta["size"] = int(vj["size"])
        log("[+] 已取到 sha256，安装前会校验")
    if want_core and isinstance(vj.get("core"), dict) and vj["core"]:
        meta["core"] = vj["core"]
        log(f"[+] 已取到 core 清单（{len(vj['core'])} 个文件），装完会自检")


def _get(url: str, timeout: float = 12.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _get_asset(url: str, timeout: float = 90.0) -> bytes:
    """从 GitHub **资产 API** 下载（`api.github.com/.../releases/assets/<id>`）。

    ★ 为什么要它（2026-11-04 演练）：`github.com/.../releases/download/...` 这条直连
      在部分网络（本机实测）SSL 握手稳定超时 34s，而 `api.github.com` 10s 内就能下完。
      资产接口要 `Accept: application/octet-stream` 才会返回文件本体（默认返回 JSON 元数据）。
    """
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "application/octet-stream",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _version_key(v: str) -> tuple:
    """版本号 → 可比较的元组（多源说法不一致时判断谁更新）。

    ★ 只比数字段；非数字段当 0（不认识的版本不该赢过认识的）。
      `2026.11.54` → (2026, 11, 54)
    """
    out = []
    for part in str(v or "").strip().lstrip("vV").split("."):
        try:
            out.append(int(part))
        except ValueError:
            out.append(0)
    return tuple(out)

def _fetch_meta(urls: list[str], timeout: float) -> tuple[dict, str] | None:
    """**并行**取 version.json：谁先拿到有效的就用谁。

    ★ 2026-10-31 修：原来是串行 —— GitHub 直连在国内实测要 **27 秒**，
      后面两个 raw 备用源又都是 404，用户点「检查更新」后要盯着 30 秒+，
      界面又没任何反馈，看起来就是「点了没反应」。
      现在所有候选同时发，3 个源各自的超时也是 12s，总体 ≈ 最慢的那个而不是相加；
      而且 raw 源 404 了也不会再拖时间（并发里已经被直连的结果取代）。
    """
    import threading

    results: list[tuple[dict, str]] = []
    lock = threading.Lock()

    def worker(u: str) -> None:
        try:
            raw = _get(u, timeout)
            obj = json.loads(raw.decode("utf-8"))
        except Exception:  # noqa: BLE001
            return
        if not isinstance(obj, dict):
            return
        # API 返回的是 release 对象（有 tag_name），普通 version.json 有 version
        meta = _meta_from_api(obj) if ("tag_name" in obj and "version" not in obj) else obj
        if not meta:
            return
        remote = str(meta.get("version") or "0")
        if not remote or remote == "0":
            return
        with lock:
            results.append((meta, u))

    threads = [threading.Thread(target=worker, args=(u,), daemon=True) for u in urls]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout + 1)
    with lock:
        if not results:
            return None
        # ★★★ 2026-12-08 真事故（用户报「朋友那边还是 11.52」）：
        #   以前直接 `return results[0]` —— **谁先回来用谁**。但 raw 只要 1.5 秒、
        #   release 直连要 18 秒，于是 raw 永远抢先，而 raw 上的 version.json
        #   可能长期没提交（停在旧版本）→ 用户永远看到「已是最新」，新 Release 形同不存在。
        #   ⇒ 现在：**非 raw 源（release / api）优先**；只有它们都没拿到时才用 raw 兜底，
        #     并且多源说法不一致时取**更新的那个**（发布是单调递增的，不可能倒退）。
        def _is_raw(u: str) -> bool:
            return "raw.githubusercontent.com" in u

        versions = {str(r[0].get("version") or "0") for r in results}
        if len(versions) > 1:
            return max(results, key=lambda r: _version_key(str(r[0].get("version") or "0")))
        primary = [r for r in results if not _is_raw(r[1])]
        return (primary or results)[0]


def check_update(repo: str = "", url: str = "", timeout: float = 12.0) -> dict | None:
    """有新版返回 {version, notes, file, sha256, size, ...}，否则 None。

    网络失败也只返回 None —— 更新检查不该阻塞工具启动。
    """
    cfg = load_cfg()
    repo = repo or str(cfg.get("update_repo") or "")
    urls = _candidate_urls(cfg, repo, url)
    if not urls:
        return None

    cur = local_version()
    got = _fetch_meta(urls, timeout)
    if not got:
        return None
    meta, u = got
    remote = str(meta.get("version") or "0")
    if _newer(remote, cur):
        meta["_json_url"] = u
        meta["_current"] = cur
        # ★ 落后几个小版本（只用于提示，不参与判断）。
        #   2026-11-02 真事故：跨版本直跳时老增量包只装了「改过的文件」，
        #   于是拿到「新界面 + 旧逻辑」的混合安装 —— 界面显示的功能跟代码对不上。
        meta["_skipped"] = _skip_count(cur, remote)
        return meta
    return None      # 拿到 json 但不必再比别的源（版本号是唯一的判断依据）


def _skip_count(cur: str, remote: str) -> int:
    """落后多少个小版本（只比最后一段；只用于提示）。"""
    try:
        return max(0, int(str(remote).split(".")[-1]) - int(str(cur).split(".")[-1]))
    except (ValueError, IndexError):
        return 0


def _newer(remote: str, cur: str) -> bool:
    """有比当前更新的版本吗。

    ## 版本号方案：**<年>.<月>.<序号>（2026.11.37）**，别再改

    2026-12-01 试过改成「按游戏版本」（3.5.0.0 / 3.5.0.1），**已撤回**：
    逐段比数字的话 `[3,5,0,1] < [2026,11,36,0]`，已经装着 2026.11.x 的机器
    会认为新方案「更旧」，**永远收不到更新**；迁移要「先发过渡版 → 等所有人装上 → 再切」，
    实操上极容易翻车（真翻过一次，用户原话「实在不行撤回版本号，继续用我们的2026版本算了」）。
    用户拍板：继续用 2026.x。

    ★ 但历史上发过 `v3.5.0.0` 这个 release（现在已标 prerelease，不进 latest）。
      为了不让**已经装过 3.5.0.0 的那台机器**（就是作者本机）卡住，
      这里保留一条最小兼容：第一段 < 1000 视为「误用的游戏版本号」，
      它**永远算旧**（不管对面是 2026.x 还是别的），这样它会自动回到 2026.x 主线。
      这条只影响极少数误装的人，不影响正常 2026.x 序列。
    """
    def norm(v: str) -> list[int]:
        out = []
        for part in str(v).split("."):
            try:
                out.append(int(part))
            except ValueError:
                out.append(0)
        return out

    def is_year_scheme(v: str) -> bool:
        """2026.11.37 这种：第一段是四位年份。"""
        try:
            return int(str(v).split(".")[0]) >= 1000
        except (ValueError, IndexError):
            return False

    # 曾经误发过的 3.5.0.x（第一段是个位数）→ 永远算旧，让机器回到 2026.x 主线
    if not is_year_scheme(remote) and is_year_scheme(cur):
        return False
    if is_year_scheme(remote) and not is_year_scheme(cur):
        return True

    a, b = norm(remote), norm(cur)
    n = max(len(a), len(b))
    a += [0] * (n - len(a))
    b += [0] * (n - len(b))
    return a > b


def _download(url: str, dest: Path, timeout: float = 120.0, *, fallback: str = "") -> None:
    """下载更新包。`fallback` = 资产 API 地址（直连不稳时用）。"""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r, open(dest, "wb") as f:
            shutil.copyfileobj(r, f, 1 << 16)
        return
    except Exception as first:  # noqa: BLE001
        if not fallback:
            raise
        # 直连不通（常见：SSL 握手超时）→ 换 API 资产接口重试一次
        data = _get_asset(fallback, timeout=timeout)
        dest.write_bytes(data)
        _ = first


def _zip_url(meta: dict) -> str:
    """推出更新包地址。

    优先用 API 给的 `browser_download_url`（api.github.com 那条路会带）；
    否则按 **Release 附件**的固定形状拼：`<repo>/releases/download/v<版本>/<file>`。

    ★★★ 2026-12-09 真 bug（演练抓到的 404）：以前是「version.json 在哪个目录，
      更新包就在同一个目录」—— 这条对 raw.githubusercontent.com **不成立**：
      raw 上根本没有 zip，拼出来必然 404，于是「检查有新版本 → 点更新 → 下载失败」。
      ⇒ 现在只要知道 repo（从 update_repo 或 _json_url 里认出来），一律走 Release 附件地址。
    """
    if meta.get("_browser_url"):
        return str(meta["_browser_url"])
    f = meta.get("file") or ""
    if not f:
        return ""
    ver = str(meta.get("version") or "")
    if not ver:
        return ""
    repo = ""
    _j = str(meta.get("_json_url") or "")
    # ★ 同时认两种形状：
    #   https://github.com/<owner>/<repo>/releases/...
    #   https://api.github.com/repos/<owner>/<repo>/releases/...
    m = (re.search(r"api\.github\.com/repos/([^/]+)/([^/]+?)/", _j)
         or re.search(r"github\.com/([^/]+)/([^/]+?)(?:\.git)?(?:/|$)", _j))
    if m:
        repo = m.group(1) + "/" + m.group(2)
    if not repo:
        try:
            repo = str(load_cfg().get("update_repo") or "")
        except Exception:  # noqa: BLE001
            repo = ""
    if repo:
        return f"https://github.com/{repo}/releases/download/v{ver}/{f}"
    j = meta.get("_json_url") or ""
    if not j:
        return ""
    return j.rsplit("/", 1)[0] + "/" + f


def apply_update(meta: dict, log=print) -> bool:
    """下载 + 校验 + 替换。成功返回 True。"""
    version = meta.get("version", "?")
    url = _zip_url(meta)
    if not url:
        log("[!] 更新包地址推不出来（version.json 里缺 file 字段）")
        return False

    tmpdir = Path(tempfile.mkdtemp(prefix="disc_tool_upd_"))
    zpath = tmpdir / "update.zip"
    try:
        _ensure_sha(meta, log)      # ★ 安装前补校验值（检查阶段不取，免得拖慢）
        log(f"[*] 下载更新包 v{version} …")
        _download(url, zpath, fallback=str(meta.get("_assetApiUrl") or ""))

        want = str(meta.get("sha256") or "").lower()
        if want:
            h = hashlib.sha256(zpath.read_bytes()).hexdigest()
            if h.lower() != want:
                log(f"[!] 校验失败（期望 {want[:12]}… 实际 {h[:12]}…），已放弃更新")
                return False
            log("[+] sha256 校验通过")
        else:
            log("[!] version.json 没给 sha256，跳过校验")

        with zipfile.ZipFile(zpath) as z:
            names = z.namelist()
            # 安全检查：拒绝绝对路径 / 上级目录（zip slip）
            bad = [n for n in names if n.startswith(("/", "\\")) or ".." in Path(n).parts]
            if bad:
                log(f"[!] 更新包里有可疑路径，已放弃：{bad[:3]}")
                return False

            removed: list[str] = []
            if "_removed.json" in names:
                try:
                    removed = json.loads(z.read("_removed.json").decode("utf-8"))
                except Exception:  # noqa: BLE001
                    removed = []

            plan: list[tuple[str, bytes]] = []
            for n in names:
                if n == "_removed.json":
                    continue
                rel = Path(n)
                if rel.suffix.lower() not in ALLOW_SUFFIX:
                    log(f"[i] 跳过非白名单文件 {n}")
                    continue
                if rel.name.upper().startswith("USD_") and rel.suffix.lower() == ".bin":
                    log(f"[i] 跳过存档 {n}（更新不碰玩家存档）")
                    continue
                if rel.name in NEVER_OVERWRITE:
                    log(f"[i] 跳过用户配置 {n}")
                    continue
                if rel.parts and rel.parts[0] in ("runtime", "node_modules"):
                    log(f"[i] 跳过 {n}（不更新 runtime）")
                    continue
                plan.append((n, z.read(n)))

        # 备份 + 替换
        if BACKUP_DIR.exists():
            shutil.rmtree(BACKUP_DIR, ignore_errors=True)
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        done: list[str] = []
        try:
            for rel_str, data in plan:
                dst = ROOT / rel_str
                dst.parent.mkdir(parents=True, exist_ok=True)
                if dst.is_file():
                    bak = BACKUP_DIR / rel_str
                    bak.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(dst, bak)
                dst.write_bytes(data)
                done.append(rel_str)
            for rel_str in removed:
                dst = ROOT / rel_str
                if dst.is_file():
                    bak = BACKUP_DIR / rel_str
                    bak.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(dst, bak)
                    dst.unlink()
                    done.append(f"-{rel_str}")
        except Exception as e:  # noqa: BLE001
            log(f"[!] 写入失败：{e}，正在回滚 …")
            for rel_str in done:
                src = BACKUP_DIR / rel_str.lstrip("-")
                dst = ROOT / rel_str.lstrip("-")
                try:
                    if src.is_file():
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src, dst)
                except Exception:  # noqa: BLE001
                    pass
            return False

        # ★ 用「远端 meta」写本地 version.json，而不是用包里那份
        #   （包里那份的 sha256/size 是空的，因为它打包时还不知道自己的哈希）。
        try:
            local_meta = {k: meta.get(k) for k in
                          ("version", "notes", "published", "file", "sha256", "size", "minVersion", "full")}
            # ★ core 清单也要落到本地 version.json（2026-11-02）：
            #   否则「装完自检」只在这一次能用，之后想复查「这机器是不是混合版本」
            #   就没依据了 —— 而混合版本正是那种「界面新、行为旧」的疑难 bug 的根源。
            if isinstance(meta.get("core"), dict) and meta["core"]:
                local_meta["core"] = meta["core"]
            local_meta["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            VERSION_PATH.write_text(json.dumps(local_meta, ensure_ascii=False, indent=2) + "\n",
                                    encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass

        # ★ 更新后自检（2026-11-02 真事故）：老的增量包不累积，跨版本直跳会留下
        #   「新 index.html + 旧 remielle_patch.py」的混合安装 —— 界面有那个功能，
        #   代码却是旧的，用户报的 bug 和最新代码完全对不上。
        #   现在 version.json 带 core 清单（路径 → sha256），装完逐文件核对，
        #   不一致就**明说哪几个文件还是旧的**并给出补救办法。
        stale = verify_core(meta)
        if not meta.get("core"):
            # ★ 没有清单 ≠ 自检通过。2026-11-04：这条路径曾经静默打「自检通过」，
            #   实际一个文件都没核 —— 用户以为装的一定是同一版。
            log("[!] 没有 core 清单，跳过装完自检（无法确认文件是否都是同一版）")
        elif stale:
            log(f"[!] 更新后自检发现有 {len(stale)} 个核心文件不是最新版：")
            for rel in stale[:12]:
                log(f"      · {rel}")
            if len(stale) > 12:
                log(f"      · … 还有 {len(stale) - 12} 个")
            log("    说明：这台机器之前跨版本更新过（老版增量包只装改动过的文件）。")
            log("    补救：点「检查更新」再装一次；还不行就下载完整安装包覆盖安装。")
        else:
            log("[+] 自检通过：所有核心文件都是这一版")

        log(f"[+] 已更新到 v{version}（{len(done)} 个文件）。重启工具生效。")
        log(f"    旧版本备份在 {BACKUP_DIR}（想回滚就手动拷回去）")
        return True
    except Exception as e:  # noqa: BLE001
        log(f"[!] 更新失败：{e}")
        return False
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def verify_core(meta: dict) -> list[str]:
    """按 version.json 的 `core` 清单核对本地核心文件，返回「不是最新版」的相对路径。

    ★ 2026-11-02：老增量包只装改动过的文件，跨版本直跳会留下
      「新 index.html + 旧 remielle_patch.py」的混合安装。界面显示有某功能，
      跑的是旧代码 —— 用户报的 bug 和源码完全对不上，根本没法复现。
      这里只**上报**，不自动补装（补装需要下载文件，别在这里偷偷联网）。

    ★ 没有 core 清单时返回**空** —— 调用方要分清「空 = 没问题」和「空 = 没清单、
      根本没查」。`apply_update` 已经在 `_ensure_sha()` 里尽量把清单补上了；
      拿不到时会打 `[i] 拿不到 core 清单…` 的日志，不会假装自检过。
    """
    core = meta.get("core") or {}
    if not isinstance(core, dict) or not core:
        return []
    stale: list[str] = []
    for rel, want in core.items():
        p = ROOT / rel
        try:
            if not p.is_file():
                stale.append(rel + "（缺失）")
                continue
            h = hashlib.sha256(p.read_bytes()).hexdigest()
        except OSError:
            stale.append(rel + "（读不了）")
            continue
        if str(want).lower() and h.lower() != str(want).lower():
            stale.append(rel)
    return stale


def rollback(log=print) -> bool:
    """把 .old_version 里的文件拷回去。"""
    if not BACKUP_DIR.is_dir():
        log("没有备份可回滚。")
        return False
    n = 0
    for src in BACKUP_DIR.rglob("*"):
        if not src.is_file():
            continue
        rel = src.relative_to(BACKUP_DIR)
        dst = ROOT / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        n += 1
    log(f"已回滚 {n} 个文件。")
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description="检查/应用更新")
    ap.add_argument("--check", action="store_true", help="只检查不更新")
    ap.add_argument("--repo", default="", help="GitHub 仓库 user/repo")
    ap.add_argument("--url", default="", help="version.json 直链")
    ap.add_argument("--rollback", action="store_true", help="回滚到上一版")
    args = ap.parse_args()

    if args.rollback:
        return 0 if rollback() else 1

    print(f"当前版本: {local_version()}")
    meta = check_update(args.repo, args.url)
    if not meta:
        print("已是最新（或检查失败：没配 update_repo / 网络不通）。")
        return 0
    print(f"发现新版本: {meta.get('version')}  ({meta.get('size', 0) / 1024:.0f} KB)")
    print(f"更新说明: {meta.get('notes', '')}")
    if args.check:
        return 0
    return 0 if apply_update(meta) else 1


if __name__ == "__main__":
    sys.exit(main())
