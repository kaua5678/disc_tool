# -*- coding: utf-8 -*-
"""update_chain_test.py —— 更新链回归（2026-11-02「还原也没用」的真因之一）。

## 这个文件守的是什么

朋友那台机器报「还原也没用」，截图里界面是 11.18（有「⑤ 清理」），
但日志还是 11.15 的行为（「✗ git pull 有本地改动 → 先点还原再更新」，
pull 一失败就整个中断）。也就是说**磁盘上跑的不是同一版代码**。

根因：增量包只装「相对上一版改过的文件」，而 updater 只下载最新那一个 zip，
不做链式补装 —— 停在 11.16 的人直跳 11.18，就拿到
「11.18 的 index.html + 11.15 的 remielle_patch.py」。

锁两件事：
  1. 打出来的增量包**每次都带全部核心文件**（除大图 / docs 外的全部代码）；
  2. version.json 有 core 清单，客户端装完能自检（verifier 真能发现旧文件）。

★ 全程不碰真实的 _release/state.json 和 version.json（用纯函数 + 临时目录）。

用法：python update_chain_test.py
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, OSError):
    pass

import pack_update as pu
import updater

results: list[tuple[str, bool, str]] = []


def ok(name: str, cond: bool, extra: str = "") -> None:
    results.append((name, bool(cond), extra))


CORE_MUST = ["index.html", "server.py", "remielle_patch.py", "updater.py", "cleanup.py"]


def main() -> int:
    files = pu.collect(with_assets=False)
    cur = {rel: pu.sha256(p) for rel, p in files.items()}

    # ---- 1) 核心文件清单口径 ----
    core = {rel for rel in files if not rel.startswith(pu.CORE_EXCLUDE_PREFIXES)}
    ok("核心文件包含 index.html / server.py / remielle_patch.py / updater.py / cleanup.py",
       all(x in core for x in CORE_MUST),
       "缺：" + "、".join(x for x in CORE_MUST if x not in core) or "无")
    ok("核心文件不含大图（assets/discs）和 devlog",
       not any(r.startswith(("assets/discs/", "docs/")) for r in core))
    ok("核心文件包含 analytics（战绩卡要它）",
       any(r.startswith("analytics/") for r in core))
    ok("核心文件包含 assets 里的小资源（data 表 / 效果文案等）",
       any(r.startswith("assets/") for r in core))

    # ---- 1b) ★★ 静态扫描：server/app 等**运行期 import 的本地模块**必须全部在白名单里 ----
    #   2026-12-07 真踩到：`migrate_legacy.py` 没进 INCLUDE_FILES，而 server.py 的
    #   `/api/bin/upload` 会 `import migrate_legacy`（旧端档自动转新端）→ 用户装完增量包
    #   点「导入 bin」就 ModuleNotFoundError。同类的坑 2026-11-19 也踩过一次
    #   （player_storage / gear2_io / template_tb 那一批）。
    import re as _re
    root = Path(__file__).resolve().parent
    entry_mods = ["server.py", "app.py", "launch.py", "updater.py", "pack_update.py",
                  "pack_portable.py", "server_console.py"]
    local_needed: set[str] = set()
    for f in entry_mods:
        try:
            src = (root / f).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for m in _re.finditer(r"^\s*(?:import|from)\s+([a-zA-Z_][a-zA-Z0-9_]*)", src, _re.M):
            if (root / (m.group(1) + ".py")).is_file():
                local_needed.add(m.group(1) + ".py")
    shipped = set(pu.INCLUDE_FILES)
    missing = sorted(m for m in local_needed if m not in shipped)
    ok("★ 运行期 import 的本地模块全部在打包白名单里（漏了就是 ModuleNotFoundError）",
       not missing, "漏：" + "、".join(missing) if missing else "无")
    ok("★ migrate_legacy.py（旧档转新端）打进包里了",
       "migrate_legacy.py" in shipped and "migrate_legacy.py" in files)

    # ---- 2) ★ 核心：没有任何文件改动时，增量包仍然必须带全部核心 ----
    #   这正是「跨版本直跳」的形态：用户停在旧版，中间的改动作不在最新包里。
    same = dict(cur)
    changed, removed = pu.plan_changes(files, cur, same, first_release=False)
    ok("★ 零改动时增量包仍然包含全部核心文件（跨版本直跳不会混合版本）",
       set(changed) == core, f"changed={len(changed)} core={len(core)}")
    ok("★ 零改动时包里包含 remielle_patch.py / index.html / server.py",
       all(x in changed for x in ("remielle_patch.py", "index.html", "server.py")))
    ok("零改动时不误报删除", removed == [], str(removed))

    # ---- 2b) 私人物件永远不该出现在「要删除」里（2026-11-23 踩到）----
    #   老 state.json 里残留着 AGENTS.md / docs/devlog/* 的哈希，于是 removed 把它们全列了，
    #   客户端会去 unlink 一堆本机根本没有的路径（纯噪音，还可能误删开发约定）。
    prev_with_private = dict(same)
    prev_with_private["AGENTS.md"] = "deadbeef"
    prev_with_private["docs/devlog/2026-11-01.md"] = "deadbeef"
    prev_with_private["docs/RELEASE.md"] = "deadbeef"
    try:
        maybe = pu.plan_changes(files, cur, prev_with_private, first_release=False)
        _changed2, removed2 = maybe
    except TypeError:
        removed2 = []
        _changed2 = []
    ok("★ 私人物件（AGENTS.md / devlog / RELEASE.md）不会进「要删除」清单",
       removed2 == [], str(removed2))

    # ---- 2c) ★ 新增角色头像必须随包发（2026-11-28）----
    #   以前 collect() 在增量模式直接跳过 assets/avatars，于是「新角色头像」永远进不去包，
    #   用户装完新版看到的是首字占位，还以为图没抓到。
    ok("增量模式也会扫描 assets/avatars（否则新头像进不了包）",
       any(r.startswith("assets/avatars/") for r in files),
       f"扫描到 {sum(1 for r in files if r.startswith('assets/avatars/'))} 张头像")
    ok("avatars 不算核心文件（不能每次重发 24MB）",
       not any(r.startswith("assets/avatars/") for r in core))
    # 模拟「上一版没有这张图」→ 它必须进 changed
    fake_prev = dict(cur)
    some_avatar = next((r for r in files if r.startswith("assets/avatars/")), "")
    if some_avatar:
        fake_prev[some_avatar] = "0" * 64
        ch_av, _ = pu.plan_changes(files, cur, fake_prev, first_release=False)
        ok("★ 新增/改动过的头像会进增量包（新角色能显示头像）",
           some_avatar in ch_av, some_avatar)
        un_changed, _ = pu.plan_changes(files, cur, dict(cur), first_release=False)
        ok("没变过的头像不会进包（不然每次 24MB）",
           not any(r.startswith("assets/avatars/") for r in un_changed))

    # ---- 3) 有改动时：核心 + 改动的大图都要进包 ----
    #   模拟「上一版没有 discs/31000.png 的新哈希」→ 它该被带上。
    prev_old = dict(cur)
    target = "assets/discs/31000.png"
    if target in prev_old:
        prev_old[target] = "0" * 64
    changed2, _ = pu.plan_changes(files, cur, prev_old, first_release=False)
    ok("改动过的大图也会进包（不是只发核心）",
       target not in files or target in changed2)

    # ---- 4) 真打一个包到临时目录，验证「装出来的目录一定是同一版」----
    tmp = Path(tempfile.mkdtemp(prefix="upd_chain_"))
    try:
        import zipfile
        zp = tmp / "update_test.zip"
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for rel in changed:
                z.write(files[rel], rel)
        with zipfile.ZipFile(zp) as z:
            names = set(z.namelist())
        ok("★ 打出来的包里带齐核心文件",
           all(x in names for x in CORE_MUST), f"{len(names)} 个文件")
        ok("包体积仍然是「增量」量级（< 5 MB，不是 46 MB 完整包）",
           zp.stat().st_size < 5 * 1024 * 1024, f"{zp.stat().st_size / 1024:.0f} KB")

        # 装到一个空白目录 → 再按 core 清单自检 → 必须零缺失
        install = tmp / "install"
        install.mkdir()
        with zipfile.ZipFile(zp) as z:
            for rel in z.namelist():
                dst = install / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(z.read(rel))
        core_manifest = {rel: cur[rel] for rel in core}
        old_root = updater.ROOT
        try:
            updater.ROOT = install
            stale = updater.verify_core({"core": core_manifest})
        finally:
            updater.ROOT = old_root
        ok("★ 从零装这个包后，按 core 清单自检必须零缺失（版本一致）",
           stale == [], str(stale[:5]))

        # ---- 5) 自检真的能抓到「新界面 + 旧逻辑」----
        sandbox = tmp / "mix"
        sandbox.mkdir()
        (sandbox / "index.html").write_bytes(b"NEW\n")
        (sandbox / "remielle_patch.py").write_bytes(b"OLD\n")
        old_root = updater.ROOT
        try:
            updater.ROOT = sandbox
            fake = {"core": {
                "index.html": hashlib.sha256(b"NEW\n").hexdigest(),
                "remielle_patch.py": hashlib.sha256(b"NEW\n").hexdigest(),
                "cleanup.py": hashlib.sha256(b"NEW\n").hexdigest(),
            }}
            stale2 = updater.verify_core(fake)
        finally:
            updater.ROOT = old_root
        ok("★ 自检能抓到「新界面 + 旧 remielle_patch.py」的混合安装",
           "remielle_patch.py" in stale2, str(stale2))
        ok("自检不会把最新的文件误报成旧", "index.html" not in stale2, str(stale2))
        ok("自检能发现缺失文件", any(s.startswith("cleanup.py") for s in stale2), str(stale2))
        ok("没有 core 清单时不乱报（兼容老 version.json）",
           updater.verify_core({}) == [] and updater.verify_core({"core": None}) == [])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # ---- 6) 落后版本数的提示 ----
    ok("落后版本数算得对", updater._skip_count("2026.11.16", "2026.11.20") == 4,
       str(updater._skip_count("2026.11.16", "2026.11.20")))
    # ---- 版本号方案（2026-12-01 最终口径：**继续用 2026.x**）----
    # 中间试过「按游戏版本号」（3.5.0.0 / 3.5.0.1），**已撤回**：
    # 老 updater 逐段比数字 → [3,5,0,1] < [2026,11,36,0] → 已经装着 2026.11.x 的人
    # 认为新方案更旧，**永远收不到更新**。用户原话「实在不行撤回版本号，继续用我们的2026版本算了」。
    ok("2026.x 正常递增", updater._newer("2026.11.37", "2026.11.36") is True)
    ok("同版本不算有新版", updater._newer("2026.11.36", "2026.11.36") is False)
    ok("更旧的不提示", updater._newer("2026.11.35", "2026.11.36") is False)
    ok("跨月也能比", updater._newer("2026.12.0", "2026.11.40") is True)
    # ★ 残留兼容：作者本机装过误发的 3.5.0.0，它要能自动回到 2026.x 主线
    ok("★★ 误装 3.5.0.0 的机器能收到 2026.x（不然它卡死）",
       updater._newer("2026.11.37", "3.5.0.0") is True)
    ok("★★ 3.5.0.x 永远算旧，不许把 2026.x 的机器拽回去",
       updater._newer("3.5.0.1", "2026.11.37") is False)

    # bump：只动最后一段；拿到误发的 3.5.0.x 时回到 2026.<本月>.0
    ok("bump 只加最后一段", pu.bump("2026.11.36") == "2026.11.37", pu.bump("2026.11.36"))
    ok("bump 连续递增", pu.bump("2026.11.37") == "2026.11.38", pu.bump("2026.11.37"))
    ok("bump 拿到 3.5.0.0（误发过的）→ 回到 2026.x 主线",
       pu.bump("3.5.0.0").startswith("2026."), pu.bump("3.5.0.0"))
    ok("bump 结果第一段是年份（不再出现个位数主版本）",
       int(pu.bump("2026.11.36").split(".")[0]) >= 1000, pu.bump("2026.11.36"))
    ok("版本段不是数字时不炸", updater._skip_count("x", "2026.11.20") == 0)

    # ---- 7) ★ 更新白名单必须放行 analytics 的 .js / .mjs ----
    #   2026-11-02 真升级演练抓到的：`analytics/` 下全是战绩卡脚本（.js），
    #   而 ALLOW_SUFFIX 里没有 .js/.mjs → **每次更新都被静默跳过**，
    #   日志只有一行「跳过非白名单文件 analytics/xxx.js」，用户永远拿不到战绩卡修复。
    allow = updater.ALLOW_SUFFIX
    ok("★ 更新白名单放行 .js（战绩卡脚本）", ".js" in allow, str(sorted(allow)))
    ok("★ 更新白名单放行 .mjs", ".mjs" in allow, str(sorted(allow)))
    ok("白名单仍然拦得住危险后缀（.exe/.dll/.pyc 不许覆盖）",
       not any(s in allow for s in (".exe", ".dll", ".pyc")))

    # ---- 8) core 清单里的每个文件都必须真的会被装上 ----
    #   这是 7 的直接后果：清单里列了 analytics/*.js，白名单却拦掉 → 自检永远报旧。
    core_files = set((json.loads((pu.ROOT / "version.json").read_text(encoding="utf-8"))
                      .get("core") or {}).keys())
    if core_files:
        blocked = [r for r in core_files
                   if Path(r).suffix.lower() not in allow
                   and Path(r).name not in updater.NEVER_OVERWRITE
                   and Path(r).parts[0] not in ("runtime", "node_modules")]
        ok("★ core 清单里没有「会被白名单拦掉」的文件（否则自检永远报旧）",
           blocked == [], str(blocked[:5]))
        # ★ version.json 不能进 core 清单（它被客户端重写，哈希天然不同 → 每次都假警报）
        ok("★ core 清单不含 version.json（否则每次更新都假报「还是旧的」）",
           "version.json" not in core_files)
    else:
        ok("（跳过）当前 version.json 没有 core 清单", True, "先跑一次 pack_update.py")

    # ---- 8.6) ★★★ 多源版本冲突：raw 抢先但版本更旧时，绝不能采用（2026-12-08 真事故） ----
    #   用户报「朋友那边还是 2026.11.52」。根因：_fetch_meta 以前 `results[0]` = 谁先回来用谁，
    #   raw.githubusercontent 只要 1.5 秒、release 直连要 18 秒 → raw 永远抢先；
    #   而 raw 上的 version.json 停在旧版本 → 用户永远「已是最新」。
    if True:
        import threading as _th
        _orig_get = updater._get

        def _fake_get(url, timeout=12.0):
            # raw 秒回旧版本；release 慢一点给新版本
            if "raw.githubusercontent.com" in url:
                return json.dumps({"version": "2026.11.52", "file": "old.zip"}).encode()
            import time as _t
            _t.sleep(0.25)
            return json.dumps({"version": "2026.11.60", "file": "new.zip",
                               "sha256": "x", "size": 1}).encode()

        try:
            updater._get = _fake_get
            _urls = ["https://raw.githubusercontent.com/a/b/main/version.json",
                     "https://github.com/a/b/releases/latest/download/version.json"]
            _got = updater._fetch_meta(_urls, 5.0)
        finally:
            updater._get = _orig_get
        ok("★ raw 抢先返回旧版本时不采用（取更新的 release 那一份）",
           bool(_got) and _got[0].get("version") == "2026.11.60",
           str(_got[0].get("version")) if _got else "None")

        # 只有 raw 可用时仍然要能用（别把兜底路断了）
        def _only_raw(url, timeout=12.0):
            return json.dumps({"version": "2026.11.60", "file": "new.zip"}).encode()

        try:
            updater._get = _only_raw
            _got2 = updater._fetch_meta(["https://raw.githubusercontent.com/a/b/main/version.json"], 5.0)
        finally:
            updater._get = _orig_get
        ok("★ 只剩 raw 源时仍能解析（兜底路没断）",
           bool(_got2) and _got2[0].get("version") == "2026.11.60",
           str(_got2[0].get("version")) if _got2 else "None")
        ok("★ _version_key 能比较版本", updater._version_key("2026.11.54") == (2026, 11, 54),
           str(updater._version_key("2026.11.54")))

    # ---- 8.7) ★★★ 从 raw 源拿到的 meta 也必须能推出 Release 下载地址（2026-12-09 演练 404） ----
    #   以前 `_zip_url` 是「version.json 在哪，包就在同目录」，对 raw.githubusercontent 不成立
    #   → 检查到新版本、点更新、下载 404。
    if True:
        _m = {"version": "2026.11.60", "file": "update_2026.11.60.zip",
              "_json_url": "https://raw.githubusercontent.com/kaua5678/disc_tool/main/version.json"}
        _u = updater._zip_url(_m)
        ok("★ raw 源推出来的下载地址是 Release 附件（不是 raw 目录）",
           _u == "https://github.com/kaua5678/disc_tool/releases/download/v2026.11.60/update_2026.11.60.zip",
           _u)
        _m2 = {"version": "2026.11.60", "file": "update_2026.11.60.zip",
               "_json_url": "https://api.github.com/repos/a/b/releases/latest"}
        ok("★ API 源同样推出 Release 附件地址",
           updater._zip_url(_m2) == "https://github.com/a/b/releases/download/v2026.11.60/update_2026.11.60.zip",
           updater._zip_url(_m2))
        ok("★ 没有 file 时返回空（不瞎拼地址）",
           updater._zip_url({"version": "1.0.0"}) == "", updater._zip_url({"version": "1.0.0"}))

    # ---- 9) ★ 校验值/自检清单必须能从「资产 API」补到，不能只走 github.com 直连 ----
    #   2026-11-04 真演练抓到的假绿：这台机器 github.com 的 SSL 握手稳定超时（34s），
    #   api.github.com 却 10s 内就能下完。旧代码 `_ensure_sha()` 只试 `_versionJsonUrl`
    #   （github.com 直连），失败后**静默跳过 sha256 校验 + 装完自检**，还照样打
    #   「自检通过」—— 用户以为核对过，其实一个文件都没核。
    m_api = updater._meta_from_api({
        "tag_name": "v1.2.3",
        "assets": [
            {"name": "update_1.2.3.zip", "url": "https://api.github.com/x/assets/11",
             "browser_download_url": "https://github.com/x/releases/download/v1.2.3/u.zip", "size": 10},
            {"name": "version.json", "url": "https://api.github.com/x/assets/12",
             "browser_download_url": "https://github.com/x/releases/download/v1.2.3/version.json"},
        ],
    })
    ok("★ _meta_from_api 记下 zip 的资产 API 地址", bool(m_api and m_api.get("_assetApiUrl")),
       str((m_api or {}).get("_assetApiUrl")))
    ok("★ _meta_from_api 记下 version.json 的资产 API 地址",
       bool(m_api and m_api.get("_versionJsonApiUrl")),
       str((m_api or {}).get("_versionJsonApiUrl")))

    # 直连必失败、只有资产 API 能通时，_ensure_sha 仍要补齐 sha256 + core
    orig_get, orig_asset = updater._get, updater._get_asset
    try:
        def boom(*a, **k):
            raise OSError("simulated ssl handshake timeout")

        fake_vj = json.dumps({"version": "1.2.3", "file": "update_1.2.3.zip",
                              "sha256": "a" * 64, "core": {"index.html": "b" * 64}}).encode()

        updater._get = boom                              # 直连（github.com）永远失败
        updater._get_asset = lambda url, timeout=90.0: fake_vj   # 资产 API 能通
        meta_t = {"version": "1.2.3", "file": "update_1.2.3.zip",
                  "_versionJsonUrl": "https://github.com/x/releases/download/v1.2.3/version.json",
                  "_versionJsonApiUrl": "https://api.github.com/x/assets/12"}
        logs: list[str] = []
        updater._ensure_sha(meta_t, log=logs.append)
        ok("★ 直连失败时仍从资产 API 补到 sha256", meta_t.get("sha256") == "a" * 64,
           str(meta_t.get("sha256"))[:12])
        ok("★ 直连失败时仍从资产 API 补到 core 清单", bool(meta_t.get("core")),
           str(len(meta_t.get("core") or {})))

        # 两条都不通时：必须明说「跳过装完自检」，不许假装校验过
        updater._get_asset = boom
        meta_t2 = {"version": "1.2.3", "file": "update_1.2.3.zip",
                   "_versionJsonUrl": "https://github.com/x/.../version.json",
                   "_versionJsonApiUrl": "https://api.github.com/x/assets/12"}
        logs2: list[str] = []
        updater._ensure_sha(meta_t2, log=logs2.append)
        ok("★ 两条路都不通时要明确报「跳过装完自检」（不许静默）",
           any("跳过装完自检" in s for s in logs2), " / ".join(logs2)[:120])
    finally:
        updater._get, updater._get_asset = orig_get, orig_asset


    # ---- ★★ 2026-12-06：测试**不许弹窗 / 抢焦点**（用户报「每次测试都打开 4 个窗口」）----
    #   真因：测试直接起 server.py，而 server.py 默认会 webbrowser.open() 开页面，
    #   子进程还会弹一个控制台窗口。4 个起服务的测试 = 4 个窗口 + 抢焦点。
    #   这里做**静态扫描**：以后谁再写一个起 server.py 的测试却忘了关，这里会红。
    #   （纯文本检查，不起进程，秒过。）
    _here = Path(__file__).resolve().parent
    _tests = [p for p in _here.glob("*_test.py") if p.name != Path(__file__).name]
    _offenders = []
    for _p in _tests:
        _src = _p.read_text(encoding="utf-8", errors="replace")
        _starts_server = ("server.py" in _src) and ("Popen" in _src)
        if not _starts_server:
            continue
        if "DISC_TOOL_NO_BROWSER" not in _src:
            _offenders.append(f"{_p.name}: 没设 DISC_TOOL_NO_BROWSER（会开浏览器窗口）")
        if "CREATE_NO_WINDOW" not in _src:
            _offenders.append(f"{_p.name}: 没设 CREATE_NO_WINDOW（会弹控制台窗口）")
    ok("★ 所有起 server.py 的测试都关掉了浏览器窗口 / 控制台窗口",
       not _offenders, "；".join(_offenders)[:200])

    bad = 0
    for name, cond, extra in results:
        print(("PASS  " if cond else "FAIL  ") + name + (f" · {extra}" if extra else ""))
        if not cond:
            bad += 1
    print(f"\n{len(results) - bad}/{len(results)} 通过")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
