"""Local remielle disc editor backend.

Serves the UI and forwards create-equip / random-equip to rmctl.exe.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
_cfg_path = ROOT / "config.json"


def _harden_console() -> None:
    """让控制台输出永不会因为编码抛异常把进程干掉。

    ★ 2026-11-14 真踩过：`print()` 到 GBK(936) 控制台/管道时遇到 emoji 抛
      UnicodeEncodeError。它在 `main()` 里 serve_forever() **之前**，于是
      「缺 rmctl」的用户双击桌面图标（pythonw + stdout=DEVNULL）看到的就是
      「完全没反应」——服务端根本没起来，编辑器和网页都打不开。
      这里把 stdout/stderr 的编码错误降级成替换字符，任何中文/表情都不会再崩。
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")  # py3.7+
        except Exception:  # noqa: BLE001  没有 reconfigure / 已被重定向成对象
            pass


_harden_console()


def read_cfg_file() -> dict:
    """读 config.json（utf-8-sig 兼容记事本存出来的 BOM）。"""
    if not _cfg_path.exists():
        return {}
    try:
        return json.loads(_cfg_path.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, UnicodeDecodeError, OSError):
        return {}


def write_cfg_file(patch: dict) -> dict:
    """把若干键合并写回 config.json（保留其它键，比如 port / update_repo）。"""
    cfg = read_cfg_file()
    for k, v in (patch or {}).items():
        if v is None or (isinstance(v, str) and not v.strip()):
            cfg.pop(k, None)
        else:
            cfg[k] = v
    _cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return cfg


_cfg = read_cfg_file()

# ---- 「打开工具时什么时候顺带启动游戏」（2026-11-19 用户要求）------------------
# 默认**不**开：很多人只想改盘子，游戏交给自己的启动器（XXMI 之类）。
# 老用户（config.json 里已经写过游戏侧路径）迁移成「开」，保持他们原来的体感；
# 迁完就把 launch_game 落成显式布尔值，之后永远以它为准（界面上的开关改的就是它）。
# ★ 判定函数只有一份，在 launch.py（want_launch_game / legacy_install），别在这儿重写。
try:
    import launch as _launch_mod

    LAUNCH_GAME_KEY = _launch_mod.LAUNCH_GAME_KEY
    LAUNCH_GAME = bool(_launch_mod.want_launch_game(_cfg))
    if LAUNCH_GAME_KEY not in _cfg:
        _cfg = write_cfg_file({LAUNCH_GAME_KEY: LAUNCH_GAME})
except Exception:  # noqa: BLE001  极端情况下也别让服务端起不来
    _launch_mod = None
    LAUNCH_GAME_KEY = "launch_game"
    LAUNCH_GAME = False

# 路径解析：config.json 里配的路径只在磁盘上真实存在时才采信，否则自动扫盘探测
# （同一份工具复制到别人机器上不用手改配置——对方的 remielle 可能在任意盘/任意目录名）
try:
    import locate as _locate
except Exception:  # noqa: BLE001
    _locate = None

# ★ 空串千万不能直接塞进 Path()：`Path("") == Path(".")`，而 `.exists()` 对目录返回 True。
#   于是「没探测到 rmctl」会退化成「把当前目录当 exe 去执行」，症状是
#       PermissionError: [WinError 5] 拒绝访问
#   —— 看着像"固定路径写错了"，其实是探测失败被 Path() 悄悄吞掉了。
#   所以这里一律保留原始字符串，所有判断走 rmctl_ready() / save_dir_ready()。
REMEILLE_RAW = ""
RMCTL_RAW = ""
SAVE_DIR_RAW = ""
GAME_ROOT_RAW = ""
CLIENT_RAW = ""
SERVER_ERR_RAW = ""
REMEILLE = Path()
RMCTL = Path()
SAVE_DIR = Path()
SERVER_ERR = Path()
PATH_SOURCE = ""
PATH_PROBLEMS: list[str] = []
PATH_DETECTED = False
# ★ 2026-11-14：端版本（legacy / remielle2）与它对应的存档格式。
#   remielle2 = xeon 重写的单 exe 版（现名 cecilia），存档在 cecilia-storage/players/<uid>.bin。
PATH_EDITION = ""
SAVE_FORMAT = "legacy"
PATH_EXTRA: dict = {}   # 额外路径（目前只有新端的 cecilia 根）
LOG_DIR = ROOT.parent
LOG_DIRS: list[Path] = []


def apply_paths(cfg: dict | None = None) -> dict:
    """按 config（或传入的 cfg）重算全部路径，并写回模块全局。

    ★ 为什么要有：用户手动改路径后必须**立刻生效**，不能让人为了改一行配置去重启工具
      （重启还会丢编辑器里没保存的改动）。所有读路径的地方都直接用这些全局，所以这里
      统一更新一遍即可。
    """
    global _cfg, REMEILLE_RAW, RMCTL_RAW, SAVE_DIR_RAW, GAME_ROOT_RAW, CLIENT_RAW
    global SERVER_ERR_RAW, REMEILLE, RMCTL, SAVE_DIR, SERVER_ERR
    global PATH_SOURCE, PATH_PROBLEMS, PATH_DETECTED, LOG_DIR, LOG_DIRS
    global SAVE_FORMAT, PATH_EDITION

    cfg = read_cfg_file() if cfg is None else dict(cfg)
    _cfg = cfg

    paths: dict = {}
    if _locate is not None:
        try:
            paths = _locate.resolve_paths(cfg)
        except Exception as e:  # noqa: BLE001
            paths = {"problems": [f"路径探测失败：{e}"]}
    # 环境变量（REMEILLE / RMCTL / SAVE_DIR / GAME_ROOT）已经由 _locate.resolve_paths
    # 在内部按 env > config 的优先级处理过，这里不要再覆盖一次（那样会绕过它的「存在性校验」）。

    REMEILLE_RAW = str(paths.get("remielle") or "")
    RMCTL_RAW = str(paths.get("rmctl") or "") if paths.get("package") else (os.environ.get("RMCTL") or str(paths.get("rmctl") or ""))
    SAVE_DIR_RAW = str(paths.get("save_dir") or "")
    GAME_ROOT_RAW = str(paths.get("game_root") or "")
    CLIENT_RAW = str(paths.get("client") or "")
    SERVER_ERR_RAW = os.environ.get("SERVER_ERR") or str(cfg.get("server_err") or "")

    REMEILLE = Path(REMEILLE_RAW) if REMEILLE_RAW else Path()
    RMCTL = Path(RMCTL_RAW) if RMCTL_RAW else Path()
    SAVE_DIR = Path(SAVE_DIR_RAW) if SAVE_DIR_RAW else Path()
    SERVER_ERR = Path(SERVER_ERR_RAW) if SERVER_ERR_RAW else Path()
    PATH_SOURCE = str(paths.get("reason") or "")
    PATH_PROBLEMS = [str(p) for p in (paths.get("problems") or [])]
    PATH_DETECTED = bool(paths.get("detected"))

    # 日志目录：老流程写 <zzz_upgrade>\server_2*.err，新流程写 <游戏根>\server_<时间戳>.err
    LOG_DIR = Path(cfg.get("server_log_dir") or (SERVER_ERR.parent if SERVER_ERR_RAW else ROOT.parent))
    dirs = [LOG_DIR]
    if GAME_ROOT_RAW:
        dirs.append(Path(GAME_ROOT_RAW))
    elif REMEILLE_RAW:
        dirs.append(REMEILLE.parent)
    LOG_DIRS = []
    for d in dirs:
        if d not in LOG_DIRS:
            LOG_DIRS.append(d)

    # 单一事实来源：server.py 解析的路径必须注入 gear_io / gen_usd，
    # 否则它们各自从 config 再算一遍，env 覆盖只对部分端点生效（实测踩过：写盘跑去了 config 的旧路径）
    # ★ 2026-11-14：同时把「哪一代端」传下去（决定存档文件名 / 二进制格式）
    PATH_EDITION = str(paths.get("edition") or "")
    # 新端（cecilia）源码根：和 remielle 分开记，UI 里要显示「当前跑的是哪一个」
    PATH_EXTRA["cecilia"] = str(paths.get("cecilia") or "")
    SAVE_FORMAT = _locate.EDITION_NEW if _locate.is_new_edition_value(PATH_EDITION) else _locate.EDITION_LEGACY
    # 安装版本和存档格式可以不同（例如装着 cecilia，但显式打开旧档沙箱/备份）。
    # SAVE_FORMAT 必须看实际 SAVE_DIR，不能被 PATH_EDITION 覆盖，否则 USD_*.bin
    # 会被当成 <uid>.bin 读取，首个 /api/gear 直接 404。
    save_edition = _locate.edition_of_save_dir(SAVE_DIR) if SAVE_DIR_RAW else ""
    if save_edition:
        SAVE_FORMAT = save_edition
    try:
        import gear_io as _gear_io

        _gear_io.SAVE_DIR = SAVE_DIR
        _gear_io.SAVE_FORMAT = SAVE_FORMAT
    except Exception:  # noqa: BLE001
        pass
    if REMEILLE_RAW:
        try:
            import gen_usd as _gen_usd

            _gen_usd.CFG["remielle"] = str(REMEILLE)
            _gen_usd.CFG["save_dir"] = str(SAVE_DIR)
            _gen_usd.DEFAULT_SAVE_DIR = str(SAVE_DIR)
            # 新端没有 assets/filecfg，别把死路径塞进去（gen_usd 只在旧端读它）
            _gen_usd.DEFAULT_AVATARS = str(REMEILLE / "assets" / "filecfg" / "AvatarBaseTemplateTb.zon")
        except Exception:  # noqa: BLE001
            pass

    return paths


def _remember_detected(paths: dict) -> None:
    """自动探测成功后，把结果**固化进 config.json**。

    ★ 为什么（2026-11-01 用户问「第二次启动能不能快点，每次都是全量扫描么」）：
      旧行为是「探测到了但只在内存里用」，下次启动还得再扫一遍盘。
      扫盘虽然有 6 小时缓存，但缓存丢了 / 换目录 / 第一次装 都要重新扫。
      固化之后第二次启动直接命中 config 分支，**0 秒**（实测 0.00s）。
    ★ 只在「确实是自动探测出来的」且「config 里本来没写」时才写，绝不覆盖用户手填的值。
    """
    try:
        cfg = read_cfg_file()
        patch = {}
        rem = str(paths.get("remielle") or "")
        if rem and not (cfg.get("remielle") or "").strip():
            patch["remielle"] = rem
        game = str(paths.get("game_root") or "")
        if game and not (cfg.get("game_root") or "").strip():
            patch["game_root"] = game
        save = str(paths.get("save_dir") or "")
        if save and not (cfg.get("save_dir") or "").strip():
            patch["save_dir"] = save
        if patch:
            write_cfg_file(patch)
    except Exception:  # noqa: BLE001
        pass


apply_paths(_cfg)


def _refresh_rmctl() -> bool:
    """rmctl.exe 还没就绪时，现场再找一次（编译完立刻能用，不用重启工具）。

    ★ 2026-11-14 真 bug：RMCTL_RAW 是**启动时**算的。用户在弹窗里点
      「一键修复（补 build.zig + 编译）」编出 rmctl.exe 之后，界面提示
      「关掉弹窗重新打开就能改期数了」—— 重新打开还是 rmctlOk=false，
      因为缓存的 RMCTL_RAW 是空串。用户只能重启整个工具（甚至以为又失败了）。
      现在每次判断都先看缓存，缓存不成立就按 remielle 现场重探一次。
    """
    global RMCTL_RAW, RMCTL
    if RMCTL_RAW and RMCTL.is_file():
        return True
    if not REMEILLE_RAW:
        return False
    cand = _locate.rmctl_in(REMEILLE)
    if not cand.is_file():
        return False
    RMCTL_RAW = str(cand)
    RMCTL = cand
    return True


def rmctl_ready() -> bool:
    """rmctl.exe 是否真的存在且是个文件。

    必须用 is_file()：上面说的 Path(".") 骗得过 exists()，骗不过 is_file()。
    """
    if RMCTL_RAW and RMCTL.is_file():
        return True
    try:
        return _refresh_rmctl()
    except Exception:  # noqa: BLE001
        return False


def save_dir_ready() -> bool:
    return bool(SAVE_DIR_RAW) and SAVE_DIR.is_dir()


# ★ 这段文字会被 print() 到控制台（以及 pythonw / DEVNULL 场景下的 cp936 管道）。
#   绝不能再放 emoji（U+1F4C1 之类）—— 2026-11-14 真踩过：
#   `print(f"[!] {RMCTL_HINT}")` 在 GBK 控制台抛 UnicodeEncodeError，
#   main() 在 serve_forever() 之前就崩了，桌面快捷方式（pythonw + DEVNULL）
#   表现为「双击完全没反应」，而且恰好只在「缺 rmctl」的人机器上发生。
RMCTL_HINT = (
    "没找到 rmctl.exe。"
    "★ 这是 remielle 上游 build.zig 的问题：它没有 installArtifact(rmctl)，"
    "所以干净 clone 后 zig build 也不会产出 rmctl.exe。"
    "进工具的「路径 → ④ 服务端补丁」，点「打补丁」或「一键更新并编译」，"
    "工具会自动给 build.zig 补上这一行并编译出来。"
    "（也可以手动：给 build.zig 加上 b.installArtifact(rmctl); 再 zig build）"
)
SAVE_DIR_HINT = (
    "没找到存档目录 Persistent\\LocalStorage。"
    "先确认 config.json 的 remielle 路径在这台机器上真实存在（或删掉该字段让工具自动扫盘），"
    "也可以用环境变量 SAVE_DIR=<目录> 指定。"
)
# zzz_server.ps1 每次启动都会新开 server_<时间戳>.err；日志自动跟随最新的那个
LOG_GLOB = _cfg.get("server_log_glob", "server_2*.err")
# LOG_DIR / LOG_DIRS 已由 apply_paths() 在建，落在这里会覆盖它（注意别写回旧的三目）
STALE_LOG_SECONDS = int(_cfg.get("server_log_stale_seconds", 3600))
# 存档写操作全部串行化：并发写同一 USD_*.bin 会损坏
SAVE_LOCK = threading.Lock()
CONTROL_LOCK = threading.Lock()  # 切包、重启、危局提交不能交叉执行
# 更新检查的短缓存（GitHub 直连慢，2 分钟内重复点不重复等）
_UPDATE_CACHE: dict = {"at": 0.0, "data": None}
HOST = "127.0.0.1"
PORT = int(os.environ.get("DISC_TOOL_PORT") or _cfg.get("port") or 8765)


def data_json_version() -> str:
    try:
        return str(json.loads((ROOT / "data.json").read_text(encoding="utf-8-sig")).get("version") or "")
    except Exception:  # noqa: BLE001
        return ""


# ★ 2026-12-06：旧端存档（USD_*.bin / protobuf）**不能迁到新端 v15**（字段对不上）。
#   用户把 3.5.0 的旧档备份在 _pre_351_legacy_*\\Persistent\\LocalStorage 下。
#   工具**只读**它（/api/bin/upload 导入查看、或直接把路径指过去读），
#   绝不往备份目录写盘 —— 写坏了就没有回滚点了。
BACKUP_DIR_HINTS = ("_pre_351_legacy", "_pre_", "backup", "backups")


def _looks_like_backup_dir(p: Path) -> bool:
    """这个路径是不是「备份/归档」性质（只该读、不该写）。

    ★ 判据保守：只看**目录名**里有没有 _pre_/backup 这类词，并且它不在当前 save_dir 里。
      宁可漏判（用户自己负责），也不要误判把正常存档目录锁成只读。
    """
    try:
        p = Path(p)
    except (TypeError, ValueError):
        return False
    low = str(p).replace("\\", "/").lower()
    return any(h in low for h in BACKUP_DIR_HINTS)


# ---------------------------------------------------------------- 路径设置（手动指定）

def _detect_built_format(data: bytes) -> str:
    """按**内容**认这份字节是哪一代格式（_locate.EDITION_NEW / EDITION_LEGACY / ""）。

    ★ 2026-12-08：写盘前用它核对「档的格式」与「存档目录」配不配对。
      游戏服务端没装好时，存档目录可能还指着旧端的 Persistent/LocalStorage，
      而工作集里是新端 v15 的档 —— 对不上就不能写（写下去服务端读不到）。
    """
    try:
        from gear_io import detect_save_format

        return detect_save_format(data)
    except Exception:  # noqa: BLE001
        return ""


def _save_name(uid: int) -> str:
    """当前格式下该玩家里存档的文件名。旧端 USD_<uid>.bin，新端 <uid>.bin。"""
    return (f"{int(uid)}.bin" if _locate.is_new_edition_value(SAVE_FORMAT) else f"USD_{int(uid)}.bin")


def _save_files_brief(limit: int = 6) -> list[dict]:
    """存档目录里现有哪些存档（前端用它确认「这台机器的档在哪」）。

    旧端是 `USD_<uid>.bin`，新端是 `<uid>.bin`（players 目录）。
    """
    if not save_dir_ready():
        return []
    out: list[dict] = []
    pattern = r"\d+\.bin" if _locate.is_new_edition_value(SAVE_FORMAT) else r"USD_\d+\.bin"
    try:
        for p in sorted(SAVE_DIR.glob("*.bin")):
            # 只要 <数字>.bin / USD_<数字>.bin（排除 USD_666.before_good.bin 这类备份）
            if not re.fullmatch(pattern, p.name, re.I):
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            out.append({"name": p.name, "size": st.st_size, "mtime": st.st_mtime})
    except OSError:
        return []
    out.sort(key=lambda x: x["mtime"], reverse=True)
    return out[:limit]


def _local_saves() -> list[dict]:
    """只枚举已知安装布局。路径是选档标识，绝不直接使用请求提供的文件名。"""
    roots = {REMEILLE_RAW, GAME_ROOT_RAW, PATH_EXTRA.get("cecilia"),
             _cfg.get("remielle"), _cfg.get("cecilia"), _cfg.get("game_root")}
    for candidate in _locate.load_cache():
        roots.add(candidate.get("remielle"))
    bases = {Path(p) for p in roots if p}
    if SAVE_DIR_RAW:
        bases.add(SAVE_DIR.parent.parent)
    installs = {base / sub for base in bases for sub in ("", "cecilia", "remielle", "server")}
    dirs = {}

    def add(directory, fmt):
        try:
            if directory.is_dir():
                dirs.setdefault(directory.resolve(), fmt)
        except OSError:
            pass

    if SAVE_DIR_RAW:
        add(SAVE_DIR, SAVE_FORMAT)
    for root in installs:
        for sub in ("Persistent/LocalStorage", "runtime/Persistent/LocalStorage"):
            add(root / sub, _locate.EDITION_LEGACY)
        for sub in ("", "zig-out/bin", "out/bin", "bin"):
            for storage in _locate.NEW_STORAGE_DIR_NAMES:
                add(root / sub / storage / "players", _locate.EDITION_NEW)

    rows = []
    for directory, fmt in dirs.items():
        prefix = "" if _locate.is_new_edition_value(fmt) else "USD_"
        for p in directory.glob("*.bin"):
            m = re.fullmatch(prefix + r"([1-9][0-9]*)[.]bin", p.name, re.I)
            if not m or not p.is_file() or p.is_symlink():
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            rows.append(dict(path=str(p), name=p.name, uid=int(m[1]), format=fmt,
                             mtime=st.st_mtime, size=st.st_size,
                             current=bool(SAVE_DIR_RAW and directory == SAVE_DIR.resolve()),
                             readOnly=_looks_like_backup_dir(directory)))
    return sorted(rows, key=lambda r: (not r["current"], -r["mtime"], r["path"]))


def _selected_save(source, uid):
    return next((r for r in _local_saves() if r["path"] == source and r["uid"] == uid), None)


def _paths_payload() -> dict:
    """当前生效的路径 + 来源 + 配置里写的值，给「路径设置」弹窗用。"""
    cfg = read_cfg_file()
    save_count = len(_save_files_brief(limit=999))
    return {
        "ok": True,
        "remielle": REMEILLE_RAW,
        "gameRoot": GAME_ROOT_RAW,
        "rmctl": RMCTL_RAW,
        "saveDir": SAVE_DIR_RAW,
        "client": CLIENT_RAW,
        "edition": PATH_EDITION or (_locate.EDITION_NEW if _locate.is_new_edition_value(SAVE_FORMAT) else "legacy"),
        "saveFormat": SAVE_FORMAT,
        # ★ 2026-12-06：两代可以同时装着（旧端源码当备份），所以单独报一下新端根目录
        "cecilia": str(PATH_EXTRA.get("cecilia") or ""),
        "rmctlOk": rmctl_ready(),
        "saveDirOk": save_dir_ready(),
        "package": "kaysanrooms" if _using_kaysan() else "",
        "remielleOk": bool(REMEILLE_RAW) and REMEILLE.is_dir(),
        "clientOk": bool(CLIENT_RAW) and Path(CLIENT_RAW).is_file(),
        "saveFiles": _save_files_brief(),
        "saveFileCount": save_count,
        "source": PATH_SOURCE,
        "detected": PATH_DETECTED,
        "problems": PATH_PROBLEMS,
        "config": {
            "remielle": cfg.get("remielle") or "",
            "game_root": cfg.get("game_root") or "",
            "rmctl": cfg.get("rmctl") or "",
            "save_dir": cfg.get("save_dir") or "",
        },
        "configPath": str(_cfg_path),
    }


def _inspect_path(raw: str) -> dict:
    """识别一个用户粘贴的路径（不改配置、不写盘）。"""
    if _locate is None:
        return {"ok": False, "error": "locate.py 加载失败"}
    try:
        res = _locate.locate_from(raw)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}
    res["ok"] = bool(res.get("remielle") or res.get("gameRoot"))
    return res


def _scan_for_installs(depth: int = 6, seconds: float = 8.0) -> dict:
    """扫盘找所有候选安装（慢，串行，前端点了才跑）。"""
    if _locate is None:
        return {"ok": False, "error": "locate.py 加载失败", "candidates": []}
    t0 = time.time()
    try:
        cands = _locate.scan(depth=depth, deadline_s=seconds)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e), "candidates": []}
    if cands:
        try:
            _locate.save_cache(cands)
        except Exception:  # noqa: BLE001
            pass
    return {
        "ok": True,
        "candidates": cands[:12],
        "count": len(cands),
        "elapsed": round(time.time() - t0, 2),
        "drives": [str(d) for d in _locate._drives()] if hasattr(_locate, "_drives") else [],
    }


def _all_logs() -> list[Path]:
    """所有服务端日志，按修改时间从旧到新。

    扫 LOG_DIRS 里的每个目录（老位置 zzz_upgrade + 新位置游戏根），因为不同启动方式
    会把日志写到不同地方——只认一处就会出现「历史战绩/最新状态看不见」。
    """
    if _using_kaysan():
        return sorted((REMEILLE / "runtime").glob("game-*.err.log"), key=lambda p: p.name)
    found: dict[str, Path] = {}
    for d in LOG_DIRS:
        try:
            for p in d.glob(LOG_GLOB):
                if p.is_file():
                    found[str(p.resolve()).lower()] = p
        except OSError:
            continue
    if SERVER_ERR_RAW and SERVER_ERR.is_file():
        found[str(SERVER_ERR.resolve()).lower()] = SERVER_ERR
    return sorted(found.values(), key=lambda p: p.stat().st_mtime)


def current_server_log() -> Path:
    """最新一份服务端日志（取不到就返回配置里那个，保持旧行为）。"""
    try:
        logs = _all_logs()
        if logs:
            return logs[-1]
    except OSError:
        pass
    return SERVER_ERR



def _with_shorts(rows: list[dict]) -> list[dict]:
    """给每个候选补上**本入口口径**的短号（前端直接用，别自己算）。

    ★ 普通危局和绝境的短号口径**不一样**：
      · 绝境：7 位 id 取第 4、5 位（6905421 -> 54）
      · 普通危局：候选混着 5 位老格式（69001 -> 01）和 7 位新格式（6905411 -> 54），
        一律取第 4、5 位会让 `69001`~`69009` 全撞成 `00`（短号就不唯一了）。
      详见 hadal.zone_short_for_entry 的 docstring。

    ★ 短号**只在本入口内唯一**，所以前端解析时必须限定在本入口的候选里找。
    """
    import hadal as _h

    out = []
    for r in rows or []:
        item = dict(r)
        item["short"] = _h.zone_short_for_entry(int(r.get("id") or 0))
        out.append(item)
    return out


def _entry_indexes(index: int, name: str, root: Path | None = None) -> list[int]:
    """这个入口的「同类入口」下标（普通危局 → 全部 trial_*；绝境 → **只有客户端读的那一格**）。

    ★ 普通危局（2026-12-06 用户实测「普通的我改了没用」）：
      游戏里普通危局**只显示一处**，客户端认哪个 entrance_id 读不出来
      （上游 3.4.x 只配了 trial_1 一个，见 git show 5af610b:defaults/cecilia.zon）。
      只改一个入口 → 客户端若认的是另一个，就**改了等于没改**。
      → 改的时候把**全部同类入口**都写成同一个 zone。

    ★★ 绝境（2026-12-06 用户实测「只渲染1个啊」+ 定论）：
      客户端绝境**只渲染 1 个位置**，读的是 **ent16（adversity_1）** 那一格；
      ent17/18/19 那三项**客户端压根不发请求**，配什么都看不见
      （上游默认配了 4 个绝境入口也只显示 1 个，就是这个原因）。
      → 绝境的「同类入口」**只有 ent16**，别再返回 16/17/18/19。
      ★ 而 ent16 那一格**不校验 zone 自己的 entrance 归属**（用户实测：给 7 个入口配
        不同名字，绝境那格显示的就是配给 ent16 的那个）→ 54/55/56「困难」期
        配到 ent16 一样生效，**写 ent17/18/19 纯属白费**。
    """
    import hadal as _h

    try:
        if name.startswith(_h.ADVERSITY_PREFIX):
            adv = sorted(_h.adversity_indexes(root))
            return adv[:1] if adv else [index]
        if name.startswith(_h.TRIAL_PREFIX):
            return _h.trial_indexes(root)
    except Exception:  # noqa: BLE001
        pass
    return [index]

def _using_kaysan() -> bool:
    return bool(REMEILLE_RAW and _locate and _locate.is_kaysan_package(REMEILLE))


def _kaysan_control_error() -> str:
    """rmctl 固定发往本机 15810，不能对另一份包发命令后再写本包日历。"""
    if not _using_kaysan():
        return ""
    if SAVE_DIR.resolve() != _locate.save_dir_in(REMEILLE).resolve():
        return "当前存档不属于所选运行包，请重新选择服务端目录，清空存档覆盖路径。"
    if _locate.active_kaysan_root() != REMEILLE.resolve():
        return "选中的 kaysanrooms 未运行或无法确认控制端口归属，请启动该包或重新扫描并选择运行中的服务端。"
    return ""


def run_rmctl(args: list[str]) -> dict:
    # ★ 必须用 rmctl_ready()（is_file），不能用 RMCTL.exists()：
    #   探测失败时 RMCTL_RAW 为空、RMCTL 是 Path(".")，exists() 会返回 True，
    #   然后 subprocess 去执行一个目录 → PermissionError [WinError 5] 拒绝访问。
    if not rmctl_ready():
        hint = "缺少 bin/rmctl.exe，请先用原包 Build.cmd 构建或补齐运行包" if _using_kaysan() else RMCTL_HINT
        return {"ok": False, "stdout": "", "stderr": hint,
                "error": hint, "rmctlMissing": True}
    problem = _kaysan_control_error()
    if problem:
        return {"ok": False, "stdout": "", "stderr": problem, "error": problem}
    cmd = [str(RMCTL), *args]
    try:
        p = subprocess.run(
            cmd,
            cwd=str(REMEILLE) if REMEILLE_RAW else str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "stdout": "", "stderr": str(e), "error": str(e)}
    out = (p.stdout or "") + (p.stderr or "")

    # ★★ 成败只看退出码，**不看**输出里有没有 "ok:"（2026-11-02 真事故：危局全废）
    #
    #   旧判据是 `p.returncode == 0 and "ok:" in out`，而 "ok:" 是**本机
    #   rmctl/src/main.zig 里一行未提交的改动**（上游 HEAD 根本没有这句
    #   `std.debug.print("ok: {s}\n", ...)`）。上游原版 rmctl 成功时**什么都不打印**。
    #   于是任何「用上游原版源码编译 rmctl」的人（换机器 / 重新 clone / 打过补丁后
    #   重新 build / 拿群友的源码）都会：
    #       命令真的成功(rc=0) → 没有 ok: → 工具判失败 → 前端只剩一个「失败」
    #       → 用户说「以前能用，这次咋不行」（2026-11-02 用户朋友截图原话）
    #   复现：用 HEAD 版 main.zig 编一个 rmctl → rc=0、输出空 → 判失败、只显示"失败"。
    #
    #   现在：只要 rc == 0 就算成功；非 0 时把真实 stderr 带出去（rmctl 的 fatal
    #   会打印 `error: received negative acknowledgement from server` 之类），
    #   前端不会再只剩「失败」两个字。
    rc = p.returncode
    ok = rc == 0
    res = {
        "ok": ok,
        "code": rc,
        "stdout": p.stdout or "",
        "stderr": p.stderr or "",
        "cmd": " ".join(cmd),
    }
    if not ok:
        clean = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", out).strip()
        res["error"] = clean[-500:] or f"rmctl 退出码 {rc}（没有输出）"
    return res


def _restart_selected(root: Path, wait_s: float) -> dict:
    """352 启动会把跨入口期数替换掉，工坊重启完成后按磁盘快照恢复这些槽位。"""
    import hadal
    import remielle_patch as rp

    active = _locate.active_kaysan_root()
    if active and active != root.resolve():
        return {"ok": False, "detail": f"另一个运行包正在提供服务：{active}。请先切到对应目录，未停止任何服务。"}
    replay = {}
    if _locate.is_kaysan_package(root):
        if SAVE_DIR.resolve() != _locate.save_dir_in(root).resolve():
            return {"ok": False, "detail": "存档与服务端不属于同一个包，未停止服务。"}
        disk = hadal.load_current(root)["disk"]
        if disk:
            names = hadal.entrance_names(root)
            zones = hadal.all_zones(root)
            for idx, zid in disk.items():
                name = names.get(idx, "")
                if (name.startswith("boss_challenge_") and zid in zones
                        and idx not in zones[zid]["entrances"]):
                    replay[name] = zid
        if replay and not rmctl_ready():
            return {"ok": False, "detail": "缺少 bin/rmctl.exe，重启后无法恢复跨入口危局，未停止服务。"}

    result = rp.restart_server(root, wait_s=wait_s,
                               game_root=Path(GAME_ROOT_RAW) if GAME_ROOT_RAW else None)
    _SR_CACHE["at"] = 0
    if result.get("ok") and replay:
        for name, zid in replay.items():
            # 上游在 ACK 前保存日历，无需再次写盘。
            if root != REMEILLE or not _using_kaysan():
                result.update(detail="服务端已重启，但选中目录已变化，已取消恢复危局。", ok=False)
                break
            ack = run_rmctl(["mod-hadal-entrance", name, str(zid)])
            if not ack.get("ok"):
                result.update(ok=False, detail=f"服务端已重启，但恢复危局 {zid} 失败：{ack.get('error')}")
                break
        else:
            result["detail"] = f"服务端已重启，已恢复 {len(replay)} 个跨入口危局设置。"
    return result


def server_log_tail(n: int = 20) -> str:
    p = current_server_log()
    if not p.exists():
        return ""
    try:
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-n:])
    except OSError:
        return ""


# --- 战斗结算报告（伤害占比）------------------------------------------------
# remielle 的 gamesv 在每场战斗结束往 stderr 打：
#   === Battle Result ===
#   Agent  1621: [ DMG  10.05% | Daze  69.56% | Anomaly  45.80% | Heal  0.00% | Shield  0.00% ]
# （gamesv/src/messaging/handlers/quest.zig 的 endBattle）
# 这里把它从日志里解析出来给 UI 看：即使服务端窗口被关掉，历史战绩也还在日志文件里。
BATTLE_HEADER = "=== Battle Result ==="
_RE_AGENT = re.compile(
    r"Agent\s+(\d+):\s*\[\s*DMG\s+([\d.]+)%\s*\|\s*Daze\s+([\d.]+)%\s*\|"
    r"\s*Anomaly\s+([\d.]+)%\s*\|\s*Heal\s+([\d.]+)%\s*\|\s*Shield\s+([\d.]+)%"
)
_RE_BANGBOO = re.compile(
    r"Bangboo\s+(\d+):\s*\[\s*DMG\s+([\d.]+)%\s*\|\s*Daze\s+([\d.]+)%\s*\|"
    r"\s*Anomaly\s+([\d.]+)%\s*\|\s*Heal\s+([\d.]+)%\s*\|\s*Shield\s+([\d.]+)%"
)


def _strip_ansi(s: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", s)


def battle_reports(limit: int = 20) -> list[dict]:
    """从服务端日志里解析最近 limit 场战斗结算（**实时**视图，不落档）。

    ★ 想看"这次服务端跑起来打过的每局"用 battle_sessions()（干净列表，不落盘）。
      这个函数只负责从所有日志里捞最近几场，供旧接口 /api/battle/last 用。
      这个函数只负责"日志里现在有什么"，日志会被轮转删掉。
    """
    cands = _all_logs()          # 旧 → 新，已包含所有 LOG_DIRS（老位置 + 游戏根）
    if not cands:
        return []

    reports: list[dict] = []
    for p in cands:
        try:
            raw = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        text = _strip_ansi(raw)
        chunks = text.split(BATTLE_HEADER)[1:]    # 第 0 段是头部之前的内容
        for chunk in chunks:
            rows = []
            for m in _RE_AGENT.finditer(chunk):
                rows.append({
                    "kind": "agent",
                    "id": int(m.group(1)),
                    "dmg": float(m.group(2)), "daze": float(m.group(3)),
                    "anomaly": float(m.group(4)), "heal": float(m.group(5)),
                    "shield": float(m.group(6)),
                })
            for m in _RE_BANGBOO.finditer(chunk):
                rows.append({
                    "kind": "bangboo",
                    "id": int(m.group(1)),
                    "dmg": float(m.group(2)), "daze": float(m.group(3)),
                    "anomaly": float(m.group(4)), "heal": float(m.group(5)),
                    "shield": float(m.group(6)),
                })
            if rows:
                reports.append({"members": rows, "log": p.name})
    return reports[-limit:]


def _battle_diagnostics() -> dict:
    """「为什么一场都没有」的排查信息 —— 让界面能说实话，而不是只显示 0 局。

    ★ 2026-11-02 用户朋友截图「打了 0 局」，只能靠猜是哪种原因：
      ① 服务端是手动 `zig build serve-all` 起的 → 输出只在窗口里，没落盘日志
      ② 日志落盘了，但 quest.zig 没打补丁 → 根本没有 `=== Battle Result ===`
      ③ 日志和补丁都在，但看的是旧的那份日志（本次会话是新的那份）
      这里把三者一次列清楚，前端直接展示。
    """
    out: dict = {
        "logs": [],            # 找到的所有服务端日志（旧→新）
        "headerCount": 0,      # 最新日志里 === Battle Result === 的条数
        "endBattleCount": 0,   # 最新日志里 EndBattleCsReq 的条数
        "pbCount": 0,          # 存档目录里 endbattle_*.pb 的个数
        "patched": None,       # quest.zig 有没有打补丁（None=读不到源码）
        "serverRunning": False,
        "reasons": [],         # 给人看的人话结论
    }
    try:
        for p in _all_logs():
            try:
                out["logs"].append({"path": str(p), "bytes": p.stat().st_size,
                                    "mtime": p.stat().st_mtime})
            except OSError:
                continue
    except Exception:  # noqa: BLE001
        pass

    p = current_server_log()
    if p and p.exists():
        try:
            text = _strip_ansi(p.read_text(encoding="utf-8", errors="replace"))
            out["headerCount"] = text.count(BATTLE_HEADER)
            out["endBattleCount"] = text.count("EndBattleCsReq")
        except OSError:
            pass

    if save_dir_ready():
        try:
            out["pbCount"] = len(list(SAVE_DIR.glob("endbattle_*.pb")))
        except OSError:
            pass

    try:
        import remielle_patch as _rp

        st = _rp.status()
        out["patched"] = bool(st.get("patched")) if st.get("ok") else None
    except Exception:  # noqa: BLE001
        out["patched"] = None

    try:
        import hadal as _hadal

        out["serverRunning"] = _hadal.is_server_running()
    except Exception:  # noqa: BLE001
        pass

    # 人话结论（按可能性排序）
    r = out["reasons"]
    if not out["logs"]:
        r.append("一个服务端日志都没找到 —— 服务端不是用 start.bat / play.bat / 桌面图标起的？"
                 "手动 `zig build serve-all` 的输出只在那个窗口里，不落盘，工具读不到。")
    elif not p or not p.exists():
        r.append("找不到最新的服务端日志文件。")
    else:
        if out["endBattleCount"] == 0 and out["headerCount"] == 0:
            if out["patched"] is False:
                r.append("日志里完全没有战斗结算 —— quest.zig 还没打补丁"
                         "（点「路径 → ④ 服务端补丁 → 打补丁」，然后重启服务端）。")
            elif out["serverRunning"]:
                r.append("日志里没有战斗结算，但服务端在跑 —— 打一场再看；"
                         "如果刚打过，可能是这次服务端不是在「本次会话」这份日志上跑的。")
        if out["pbCount"] == 0 and out["patched"]:
            r.append("打补丁后还没落过 pb（Persistent/LocalStorage 里没有 endbattle_*.pb）。")
    return out


def battle_sessions() -> dict:
    """「这次服务端跑起来之后」打过的每一局。

    为什么不读所有日志：用户要的是**本次会话**的战绩，历史日志里的陈年记录混进来反而干扰。
    什么样的算「本次会话」：取最新的那份日志（服务端每次启动都新开一个文件）。
    当前服务端不是我们起的（比如手动 zig build serve-all）时，读不到落盘日志，
    但界面会把这一点如实说明，不会假装没有。
    """
    p = current_server_log()
    empty = {"ok": True, "count": 0, "games": [], "logPath": str(p) if p else "",
             "logExists": bool(p and p.exists()),
             "logBytes": (p.stat().st_size if p and p.exists() else 0),
             "diagnostics": _battle_diagnostics()}
    if not p or not p.exists():
        return empty

    try:
        raw = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return empty

    text = _strip_ansi(raw)
    # 每场之间夹着一堆 debug 行，按 header 切开后只保留能解析出成员的块
    chunks = text.split(BATTLE_HEADER)[1:]
    names = agent_name_by_id()

    games = []
    for i, chunk in enumerate(chunks):
        members = []
        for m in _RE_AGENT.finditer(chunk):
            members.append({
                "kind": "agent", "id": int(m.group(1)),
                "dmg": float(m.group(2)), "daze": float(m.group(3)),
                "anomaly": float(m.group(4)), "heal": float(m.group(5)),
                "shield": float(m.group(6)),
            })
        for m in _RE_BANGBOO.finditer(chunk):
            members.append({
                "kind": "bangboo", "id": int(m.group(1)),
                "dmg": float(m.group(2)), "daze": float(m.group(3)),
                "anomaly": float(m.group(4)), "heal": float(m.group(5)),
                "shield": float(m.group(6)),
            })
        if not members:
            # ★ 绝不静默丢掉这一局（2026-11-02 用户报「打木桩那局列表里根本没有」）。
            #   训练场/木桩这类场景客户端可能不上报伤害明细，于是本局只有
            #   `=== Battle Result ===` 头、没有 Agent 行（或整片全 0）。
            #   以前这里 `continue` → 整局凭空消失，用户以为「没保存」。
            #   现在照样列出来，并标成 empty，让 UI 如实说「这局客户端没上报数据」。
            games.append({"index": i + 1, "members": [], "empty": True})
            continue
        for mbr in members:
            mbr["name"] = names.get(mbr["id"], "") or str(mbr["id"])
        members.sort(key=lambda x: x["dmg"], reverse=True)
        # 真·全 0（训练场那种）也标出来：数据在，但客户端报的是 0
        all_zero = all(m["dmg"] == 0 for m in members if m["kind"] == "agent") and \
                   any(m["kind"] == "agent" for m in members)
        games.append({"index": i + 1, "members": members, "empty": all_zero})

    # 角色统计（只统计本次会话）
    agg: dict[str, dict] = {}
    for g in games:
        for m in g["members"]:
            if m["kind"] != "agent":
                continue
            k = m["name"]
            a = agg.setdefault(k, {"name": k, "id": m["id"], "games": 0,
                                   "dmgSum": 0.0, "best": 0.0})
            a["games"] += 1
            a["dmgSum"] += m["dmg"]
            a["best"] = max(a["best"], m["dmg"])
    agents = []
    for a in agg.values():
        a["avgDmg"] = round(a["dmgSum"] / a["games"], 2) if a["games"] else 0.0
        a["dmgSum"] = round(a["dmgSum"], 2)
        a["best"] = round(a["best"], 2)
        agents.append(a)
    agents.sort(key=lambda x: x["avgDmg"], reverse=True)

    return {
        "ok": True,
        "count": len(games),
        "games": games,
        "agents": agents,
        "logPath": str(p),
        "logExists": True,
        "logBytes": p.stat().st_size,
        "diagnostics": _battle_diagnostics(),
    }


def agent_name_by_id() -> dict[int, str]:
    """avatar_id → 中文名（和前端 AGENT_CN 同源：data.json 的 agents）。"""
    try:
        data = json.loads((ROOT / "data.json").read_text(encoding="utf-8-sig"))
    except Exception:  # noqa: BLE001
        return {}
    return {int(a["id"]): str(a.get("name") or "") for a in data.get("agents", []) if a.get("id")}


def battle_card_keep_days() -> int:
    """战绩卡保留天数（config.json 的 battle_card_keep_days；0 或负数 = 永不自动清理）。

    默认 30 天。用户要的是「想看最近几天 → 按天分目录」+「想删的可以删文件」，
    所以这里只是**兜底清理**，真正的删除权在用户手上（删目录 / 界面上的删除按钮）。
    """
    default = 30
    try:
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        v = cfg.get("battle_card_keep_days", default)
        return int(v)
    except Exception:  # noqa: BLE001
        return default


def scan_battle_files(limit: int = 200) -> dict:
    """扫本机的战斗文件（.pb 结算文件 / combat-log.json）。

    ★ 为什么需要：用户不想手动拖文件。服务端日志里只有「每个角色的百分比」，
    技能级明细在**游戏自己的结算 pb**（或是第三方日志 mod 的 combat-log.json）里。
    这里把能找到的都列出来让前端一键出卡。

    扫哪些地方（按可能性排序，全部存在才扫）：
      1. 游戏根目录（`<remielle 的上级>`）—— endbattle_*.pb 常落在这里
      2. `<游戏根>\ZenlessZoneZeroBeta_Data\Persistent`（及下级两层）
      3. 工具自己的 backups/ 与 _cache/（用户丢进来的）
      4. 用户主目录的「下载 / 桌面 / 文档」里直接放的（不递归太深，避免扫盘）

    ⚠ 只扫这几个固定位置、深度有限 —— **不做全盘扫描**（会卡、也没必要），
      前端拿不到时会把「查过哪几个目录」明明白白列出来。
    """
    dirs: list[Path] = []

    def add(p: Path) -> None:
        try:
            if p and p.is_dir() and p not in dirs:
                dirs.append(p)
        except OSError:
            pass

    # ★ 最优先：存档目录本身。
    #   remielle 的 `endBattle` 现在会把结算 pb 落到
    #   `<remielle>/Persistent/LocalStorage/endbattle_<时间戳>.pb`
    #   （见 quest.zig 的 saveBattleLog）。这里不扫就等于白存了。
    if save_dir_ready():
        add(SAVE_DIR)
    if REMEILLE_RAW:
        add(REMEILLE / "Persistent" / "LocalStorage")

    # 游戏根目录 + Persistent（用解析出来的 game_root，而不是盲信 remielle.parent）
    try:
        game_root = Path(GAME_ROOT_RAW) if GAME_ROOT_RAW else (REMEILLE.parent if REMEILLE_RAW else None)
    except Exception:  # noqa: BLE001
        game_root = None
    if game_root:
        add(game_root)
        add(game_root / "ZenlessZoneZeroBeta_Data" / "Persistent")
        add(game_root / "Persistent")
        # ★ 战斗日志版客户端（kaysanrooms / zzzanalpromax.dll）的产物：
        #   `<游戏根>\Combat Logs\<日期>\Battle <n>\combat-log.json`
        #   这是**逐条命中**的完整日志，能出 E 图（失衡时间轴）；结算 pb 只有 C/D 图。
        #   深度要 3 层（日期 / Battle n / 文件），而 walk() 对游戏根只给 1 层，
        #   所以单独把它当扫描根（下面会给它 depth=2 ... 见 walk 调用处的特殊处理）。
        add(game_root / "Combat Logs")

    add(ROOT / "backups")
    add(ROOT / "_cache")

    home = Path.home()
    for sub in ("Downloads", "Desktop", "Documents"):
        add(home / sub)

    files: list[dict] = []
    seen: set[str] = set()

    def walk(base: Path, depth: int) -> None:
        if depth < 0:
            return
        try:
            entries = list(base.iterdir())
        except OSError:
            return
        for e in entries:
            try:
                if e.is_dir():
                    walk(e, depth - 1)
                    continue
                if not e.is_file():
                    continue
                low = e.name.lower()
                if low.endswith(".pb"):
                    kind = "endbattle" if "endbattle" in low else "pb"
                elif low.endswith(".json") and ("combat-log" in low or low.startswith("combatlog")):
                    kind = "combat-log"
                else:
                    continue
                key = str(e.resolve()).lower()
                if key in seen:
                    continue
                seen.add(key)
                st = e.stat()
                files.append({
                    "path": str(e),
                    "name": e.name,
                    "kind": kind,
                    "size": st.st_size,
                    "mtime": st.st_mtime,
                })
            except OSError:
                continue

    # 「Combat Logs」要多下两层：<Combat Logs>\<日期>\<Battle n>\combat-log.json
    combat_logs_root = (game_root / "Combat Logs") if game_root else None

    for d in dirs:
        if combat_logs_root is not None and d == combat_logs_root:
            walk(d, 3)      # 日期 / Battle n / 文件
        elif game_root and d == game_root:
            walk(d, 1)      # 游戏根里全是客户端文件，只扫一层
        else:
            walk(d, 2)
        if len(files) >= limit:
            break

    files.sort(key=lambda f: f["mtime"], reverse=True)
    return {
        "files": files[:limit],
        "dirs": [str(d) for d in dirs],
        "count": min(len(files), limit),
    }


# ---------------------------------------------------------------- 启动游戏
# 「▶ 启动游戏」按钮的后端：真正干活的还是 launch.py（探测 remielle / 找客户端 /
# ShellExecute 提权），这里只负责「挑参数 + 起进程 + 立刻返回」。


def _remielle_server_running() -> bool:
    """Kaysan 需确认占用控制端口的正是选中的那份服务。"""
    if _using_kaysan():
        return _locate.active_kaysan_root() == REMEILLE.resolve()
    try:
        import remielle_patch as rp

        return bool(rp.server_running())
    except Exception:  # noqa: BLE001
        return False


# ★★ 2026-12-08：`server_running()` 要连两个 TCP 端口（20501 / 12401），
#   本机实测 **0.73 秒**（Windows 防火墙把 SYN 丢了 → connect 要等超时）。
#   /api/health 把它算进去 → **每次 2.2 秒**（那时 launch.port_open_tcp 的 timeout 还是 1.5 秒）。
#   后果：① 前端每次轮询 health 都要等 2 秒多，页面明显发木；
#         ② app.py 判「服务端起来了没」用 0.5 秒超时的话**永远判不出来**。
#   所以这里给**只读**的探测加一个极短的缓存（1.5 秒）。
#   ★ 只缓存「读」的路径（/api/health）。**写**的路径（踢人、部署闸门）
#     一律用最新的值 —— 那几处走 rmctl，不靠这个。
_SR_CACHE: dict = {"at": 0.0, "val": False}
_SR_CACHE_TTL = 1.5


def _server_running_cached() -> bool:
    """/api/health 用的「服务端在不在跑」（带 1.5 秒缓存，免得每次都等 0.7 秒）。"""
    now = time.time()
    if now - _SR_CACHE["at"] < _SR_CACHE_TTL:
        return bool(_SR_CACHE["val"])
    val = _remielle_server_running()
    _SR_CACHE["at"] = now
    _SR_CACHE["val"] = val
    return val

def _launch_game_cmd(running: bool | None = None) -> list[str]:
    """要执行的命令。服务端已在跑 → 只补客户端（重启服务端会冲掉内存档/危局期数）。

    running 传进来就复用（省一次 PowerShell 探测）；不传就自己查。
    """
    if running is None:
        running = _remielle_server_running()
    py = Path(sys.executable)
    exe = py.with_name("python.exe")
    cmd = [str(exe) if exe.is_file() else sys.executable, str(ROOT / "launch.py"), "--client"]
    if running:
        cmd += ["--no-server", "--no-build"]
    return cmd


def launch_game_now(dry: bool = False) -> dict:
    """起客户端。dry=True 只返回会执行的命令（测试/排障用，绝不真启动游戏）。"""
    cmd = _launch_game_cmd()
    if dry:
        return {"ok": True, "dry": True, "cmd": cmd, "serverRunning": _remielle_server_running()}
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
    try:
        proc = subprocess.Popen(cmd, cwd=str(ROOT), creationflags=flags, close_fds=True)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "cmd": cmd, "error": str(e)}
    return {"ok": True, "pid": proc.pid, "cmd": cmd, "serverRunning": _remielle_server_running()}


# ---------------------------------------------------------------- 在线状态 / 战斗中
#
# ★★ 2026-12-01 起因（用户报「每次开局前点部署都无效，必须进去再退再部署再进去」）：
#   gamesv 在**登录**时会先 kick 掉同 uid 的旧会话（app.zig:225-226），而
#   `Server.kick()` 第一件事就是 `savePlayer()` —— 把**内存里的旧档**写回磁盘
#   （Server.zig:415）。于是「角色还挂着会话时部署」= 白改：下一次登录必被覆盖。
#   日志实证：7 次「没有 disconnect 的连续 login」= 7 次 kick。
#
#   修法：部署前先确认这个 uid 没有在线会话；有就先 `rmctl kick-player <uid>`
#   把旧会话踢掉（踢的动作本身也会 savePlayer，但那是**踢之前**的内存，写完再写我们的）。
#   用户拍板：「A 但是说明一下要踢人。你修改本来就得退出才能加载，踢人也是省时间了。」
#   → 踢人必须**明说**（弹窗），但不做「是不是在战斗中」的检测：
#     用户原话「不是说正在打，而是你在线要踢人就提醒一下弹窗就行了，检查在不在打成本高了」。
#     所以只看 online，不推断战斗状态。

_RE_LOGIN = re.compile(r"player from ([\d.]+:\d+) has logged in into account with uid (\d+)")
_RE_DISCONNECT = re.compile(r"player from ([\d.]+:\d+) disconnected")
# ★ 服务端亲自说「这个 uid 没有会话」——踢失败（no_entry）时打这条。
#   见到它就说明该 uid 不在线（`Server.kick()` 成功时**不打日志**，所以只能靠这条反证）。
_RE_KICK_NOT_ONLINE = re.compile(r"kick-player: player uid (\d+) is not online")


def _log_tail_text(limit_bytes: int = 400_000) -> str:
    """最新那份服务端日志的**尾部**（剥掉 ANSI）。

    只读尾部：日志会长到几百 KB 甚至几 MB，而我们要的状态永远在最后。
    读不到就返回空串（调用方一律按「不知道」处理，绝不猜）。
    """
    p = current_server_log()
    try:
        if not p or not p.exists():
            return ""
        size = p.stat().st_size
        with open(p, "rb") as f:
            if size > limit_bytes:
                f.seek(size - limit_bytes)
            data = f.read()
        return _strip_ansi(data.decode("utf-8", errors="replace"))
    except OSError:
        return ""


# ★ 2026-12-04：日志「还在动」的判定窗口。
#   客户端在线时 gamesv 会持续打 KeepAliveNotify（~7 s 一次），所以日志一定在动；
#   反过来「日志 5 分钟没动」= 没人连着，login 记录是残留。
#   取 180 s 是宽裕值：既盖得住心跳间隔，又不会被一次长 GC / 挂起误判。
LOG_FRESH_WINDOW = 180.0


def log_age_seconds() -> float | None:
    """最新服务端日志多少秒没被写过了；读不到返回 None。"""
    p = current_server_log()
    try:
        if not p or not p.exists():
            return None
        return max(0.0, time.time() - p.stat().st_mtime)
    except OSError:
        return None


def log_is_fresh(window: float = LOG_FRESH_WINDOW) -> bool:
    """日志最近有没有动静（有人连着就一定有）。"""
    age = log_age_seconds()
    return age is not None and age <= window


def online_uids() -> set[int]:
    """当前**有会话**的 uid（登录过、还没断开）。

    ★ 这是「磁盘上的档会不会被覆盖」的唯一判据，比看进程在不在准得多：
      服务端开着但没人登录 → 空集 → 部署安全。
    ★ 只用日志推，不调 rmctl（ctl 协议**没有任何读命令**，问不到）。
      代价：如果有人在别处起的服务端、日志读不到，会返回空集 —— 所以调用方
      必须把「读不到日志」和「确实没人」区分开（见 online_state()）。

    ★★ 2026-12-01 修「假在线」（用户报「我说你这个不让改啊」）：
    日志里出现过
        error(remielle-gamesv::control): kick-player: player uid 666 is not online
    服务端明确说这人不在线，可我们照样判「在线」→ 每次部署都白弹一次踢人确认、
    踢完复核又判定还在线 → 永远改不了。

    两条证据都要用上：
      ① `login` 开一段会话，`disconnected` 关掉它（按来源地址配对）；
      ② **`kick-player: player uid N is not online` 是服务端亲自说「N 没有会话」**
         —— 见到这行就把 N 从在线集合里划掉。`Server.kick()` 自己不打日志，
         但踢失败（no_entry）这条 error 会打，正好能当反证。
    仍然只是**推断**，不保证 100%（服务端没有查询命令）；所以前端只拿它决定
    「要不要提示你踢人」，**写盘前不再用它当硬闸**（见 index.html 的 deployToLocal）。
    """
    text = _log_tail_text()
    if not text:
        return set()
    # ★★ 日志不动 = 没人在连着（客户端每 ~7 s 会打 KeepAliveNotify）。
    #   不做这个判定的话，几小时前的 login 会被当成"现在还在线" → 每次部署都白弹踢人
    #   确认、白白等落定。注意：这里返回空集是**有证据的**空集（日志新鲜度），
    #   和"读不到日志"（返回空集但 known=False）是两回事。
    if not log_is_fresh():
        return set()
    on: set[int] = set()
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = _RE_LOGIN.search(line)
        if m:
            # 新会话开始 → 这个 uid 又在线了（哪怕是踢完之后重连的）
            on.add(int(m.group(2)))
            continue
        m = _RE_DISCONNECT.search(line)
        if m:
            # 断开是按地址记的 → 找这个地址最近一次登录的 uid 一起清掉
            addr = m.group(1)
            for line2 in reversed(lines[:i]):
                m2 = _RE_LOGIN.search(line2)
                if m2 and m2.group(1) == addr:
                    on.discard(int(m2.group(2)))
                    break
            continue
        m = _RE_KICK_NOT_ONLINE.search(line)
        if m:
            # ★ 必须按时间顺序**就地**划掉，不能最后统一做 set 差集：
            #   「登录 → 踢失败(不在线) → 又登录」这种序列，最后那个登录必须算在线。
            on.discard(int(m.group(1)))
    return on


def online_state(uid: int, fast: bool = False) -> dict:
    """这个 uid 现在能不能安全写盘 + 要不要额外提醒。

    返回 {known, online, serverRunning, logPath, logFresh, logAge, reason}
      known=False   → 读不到日志，**不能断言**没人在线（前端要如实说「不确定」）
      online=True   → 有会话，写盘会被下一次登录/下线覆盖 → 必须先踢

    fast=True（2026-12-04）：**不跑 PowerShell 查端口**，serverRunning 用日志新鲜度近似。
    日志陈旧 = 客户端早已断开 = gamesv 就算在跑也不会覆盖存档，这个近似足够安全，
    而且把部署前那 1.3 秒省掉（用户报「之前覆盖都是很快的，现在慢很多」）。
    只有「日志新鲜」时才值得付出查端口的代价，那条路径照旧走完整判断。
    """
    text = _log_tail_text()
    fresh = log_is_fresh()
    if fast:
        # 日志在动 = 服务端肯定在跑；日志不动 = 我判断不了它在不在，但对"能不能写盘"
        # 这件事不重要（没人在线就没人会覆盖）。所以直接给出近似值。
        running = fresh
    else:
        running = _remielle_server_running()
    st = {
        "known": bool(text) or not running,
        "online": False,
        "serverRunning": running,
        "logPath": str(current_server_log() or ""),
        "reason": "",
    }
    if not text:
        if running:
            st["reason"] = ("服务端在跑，但读不到它的日志（可能是手动 zig build serve-all 起的），"
                            "无法判断现在有没有人在线。")
        else:
            st["reason"] = "服务端没在跑，没人会覆盖存档。"
        return st
    on = online_uids() if fresh else set()
    st["online"] = int(uid) in on
    st["logFresh"] = fresh
    st["logAge"] = log_age_seconds()
    if st["online"]:
        st["reason"] = f"uid {uid} 有在线会话（客户端还连着）。"
    elif not st["logFresh"]:
        age = st["logAge"]
        st["reason"] = (
            "uid %d 不在线：服务端日志已有 %s 没更新（客户端在线时会持续心跳），"
            "旧的登录记录是残留，写盘不会被覆盖。"
            % (uid, ("%.0f 分钟" % (age / 60)) if age and age > 60 else "几秒")
        )
    else:
        st["reason"] = f"uid {uid} 不在线，写盘不会被覆盖。"
    return st


def kick_player(uid: int) -> dict:
    """踢掉这个 uid 的在线会话（rmctl kick-player）。

    ★ kick 会让客户端掉线 —— 这是**故意的**：用户原话「你修改本来就得退出才能加载，
      踢人也是省时间了」。但必须在前端**明说**，不能静默踢。
    ★ 不存在的 uid 会返回 no_entry（rc!=0），这不算错误，当作「本来就不在线」。
    """
    # ★ 2026-12-06：新端（cecilia）**没有 ctl 协议**，也就没有 rmctl / kick-player。
    #   不能假装踢成功（前端会以为没人覆盖了）。新端是「每个改动请求处理完就整档重写」，
    #   所以正确的做法是让用户先退出角色，再部署。
    if _locate.is_new_edition_value(SAVE_FORMAT):
        return {
            "ok": True,
            "kicked": False,
            "noCtl": True,
            **{"detail": f"新端（cecilia）没有 ctl/rmctl，踢不了人；"
                         f"请让角色先退回标题或退出客户端，再点部署（在线时写盘会被下次存档覆盖）"},
        }
    res = run_rmctl(["kick-player", str(int(uid))])
    err = (res.get("error") or "").lower()
    if not res.get("ok") and ("no_entry" in err or "not online" in err):
        return {"ok": True, "kicked": False, "detail": f"uid {uid} 本来就不在线，不用踢"}
    return {
        "ok": bool(res.get("ok")),
        "kicked": bool(res.get("ok")),
        "detail": (f"已踢掉 uid {uid} 的在线会话（客户端会掉线，重新登录即可）"
                   if res.get("ok") else (res.get("error") or "kick-player 失败")),
        "cmd": res.get("cmd", ""),
    }


def _client_run_target() -> dict:
    """**真启动游戏时**会用哪个客户端文件。

    ★ 2026-12-08（现象 B）：`/api/health` 里的 clientPath 走的是
      `_locate.client_in()`（纯探测），而真正启动时走的是
      `launch.find_client()` —— 两者**不同源**。
      本机实测：`clientPath` = F:\3.2\cecilia-bootstrap.exe（harp 链，连私服），
      而 config.json 里 client_exe = kaysan.exe（战斗日志链，**不连私服**），
      真启动用的是 kaysan.exe —— 界面显示的客户端路径是**假的**。
      现在两个都报出来：clientPath（探测）/ clientRunPath（真会用）。

    两者的差异通常来自 config.json 的 client_exe（显式值优先级最高）。
    """
    out = {"clientRunPath": "", "clientRunWhy": "", "clientRunFound": False}
    try:
        import launch as _launch

        root = Path(GAME_ROOT_RAW) if GAME_ROOT_RAW else Path()
        if not GAME_ROOT_RAW and REMEILLE_RAW:
            root = REMEILLE.parent
        cfg = read_cfg_file()
        exe, why = _launch.find_client(root, dict(cfg, remielle=REMEILLE_RAW))
        if exe:
            out["clientRunPath"] = str(exe)
            out["clientRunWhy"] = str(why)
            out["clientRunFound"] = Path(exe).is_file()
    except Exception as e:  # noqa: BLE001
        out["clientRunWhy"] = f"探测失败：{e}"
    return out

def _game_status(fast: bool = False) -> dict:
    """给「▶ 启动游戏 / 随启动游戏」两个控件的状态。

    fast=True 时**不查** gamesv 在不在（那要起一次 PowerShell，约 1 秒）——
    页面加载用 fast，点按钮/改开关用完整版。
    """
    client = CLIENT_RAW
    found = bool(client) and Path(client).is_file()
    running = None if fast else _remielle_server_running()
    run_target = _client_run_target()
    out = {
        "ok": True,
        "launchGame": bool(LAUNCH_GAME),
        "launchGameKey": LAUNCH_GAME_KEY,
        "clientExe": client,
        "clientFound": found,
        # ★ 2026-12-08：真启动时用的客户端（launch.find_client 的结果）。
        #   clientExe 是 _locate.client_in() 的探测值 —— 两者不同源，
        #   config.json 的 client_exe 会让真启动走另一条链。
        "clientRunPath": run_target["clientRunPath"],
        "clientRunWhy": run_target["clientRunWhy"],
        "clientRunFound": run_target["clientRunFound"],
        "remielle": REMEILLE_RAW,
        "serverRunning": running,
        # 客户端 exe 没显式配也给按钮留活路：launch.py 自己会按游戏根探测
        "canLaunch": found or bool(REMEILLE_RAW),
    }
    if running is not None:
        out["cmd"] = _launch_game_cmd(running)
    return out


class Handler(SimpleHTTPRequestHandler):
    # HTTP/1.1 长连接：62 张大图用浏览器 6 个连接复用拉完，避免短连接风暴被服务器 RST（WinError 10054）
    protocol_version = "HTTP/1.1"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def log_message(self, fmt, *args):  # noqa: A003
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Cache-Control", "no-store")  # 本地开发资源永不缓存，避免坏响应被浏览器记住
        super().end_headers()

    def do_OPTIONS(self):  # noqa: N802
        self.send_response(204)
        self.end_headers()

    def _json(self, code: int, obj) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        path = urlparse(self.path).path
        if path == "/api/ping":
            # ★★ 2026-12-08：**极轻量**的存活探针（不查任何外部状态）。
            #   /api/health 里含「服务端在不在跑」这个探测，要连 20501/12401 两个
            #   TCP 端口 —— Windows 防火墙会把 SYN 丢掉 → 每次要等 ~0.7 秒。
            #   app.py 判「服务端起来了没」要用它，0.5 秒的预算根本不够 → 永远判不出来
            #   （2026-12-08 现象 A：遮罩卡在「正在启动本地服务端」16 秒）。
            #   这个 /api/ping 只回一个 ok:true，**毫秒级**。
            self._json(200, {"ok": True, "pong": True})
            return
        if path == "/api/health":
            log_path = current_server_log()
            self._json(200, {
                "ok": True,
                "rmctl": rmctl_ready(),
                "remielle": bool(REMEILLE_RAW) and REMEILLE.is_dir(),
                "saveDir": str(SAVE_DIR),
                "saveDirOk": save_dir_ready(),
                # ★ 2026-11-14：告诉前端/排障「连的是哪一代端」（存档格式完全不同）
                "edition": PATH_EDITION or (_locate.EDITION_NEW if _locate.is_new_edition_value(SAVE_FORMAT) else "legacy"),
                "saveFormat": SAVE_FORMAT,
                "saveFileName": ("<uid>.bin" if _locate.is_new_edition_value(SAVE_FORMAT) else "USD_<uid>.bin"),
                # 把位置和来源直接吐给前端/排障：用户报 WinError 5 时一眼就能看出
                # 是「没编译」还是「路径配错」，不用去翻 config.json。
                "rmctlPath": str(RMCTL) if RMCTL_RAW else "",
                "remiellePath": str(REMEILLE) if REMEILLE_RAW else "",
                "gameRootPath": GAME_ROOT_RAW,
                "clientPath": CLIENT_RAW,
                # ★ 2026-12-08：clientPath 是「探测到的」，clientRunPath 是「真启动会用的」。
                #   两者不同源（config.json 的 client_exe 优先），别再只报一个。
                **_client_run_target(),
                "pathSource": PATH_SOURCE,
                "pathDetected": PATH_DETECTED,
                "pathProblems": PATH_PROBLEMS,
                # 路径出问题时前端要能一键打开设置弹窗；这里给个明确信号
                # ★★★ 2026-12-09（三）：rmctl 是旧端专属（cecilia 根本没有），
                #   拿它当「路径是否可用」的条件 → 新端永远 pathsOk=false。
                "pathsOk": save_dir_ready()
                           and (rmctl_ready() or _locate.is_new_edition_value(SAVE_FORMAT)),
                # ★ 2026-12-01 补：这个字段**前端一直在读**（deployToLocal 用它决定要不要弹
                #   「服务端在跑」的确认），但以前根本没返回 → h.serverRunning 恒为 undefined
                #   → 那个确认框从来没弹过。别再删。
                "serverRunning": _server_running_cached(),
                # 谁现在有会话（只读日志推断；读不到时是空集，别据此断言「没人」）
                "online": sorted(online_uids()),
                "saveFiles": _save_files_brief(),
                "logPath": str(log_path) if log_path else "",
                "version": data_json_version(),
                "log": server_log_tail(8),
            })
            return
        if path == "/api/paths":
            self._json(200, _paths_payload())
            return

        if path == "/api/remielle/git/info":
            # 读接口放 do_GET（放 do_POST 会 404 —— 同一个坑踩了三次，记住）
            try:
                import remielle_patch as rp
                root = rp.remielle_root()
                if not root:
                    self._json(400, {"ok": False, "error": "没找到 remielle"})
                    return
                self._json(200, dict(rp.git_info(root), ok=True))
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/remielle/git/fetch":
            # 只 fetch 看落后多少，不合并、不改源码
            try:
                import remielle_patch as rp
                root = rp.remielle_root()
                if not root:
                    self._json(400, {"ok": False, "error": "没找到 remielle"})
                    return
                self._json(200, rp.git_fetch_status(root))
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/game/status":
            # ★ 读接口必须放 do_GET（放 do_POST 会掉进静态文件处理返回 404 —— 踩过三次）
            # server=0 → 不查 gamesv（页面加载时用，省一次 PowerShell）
            from urllib.parse import parse_qs
            q = parse_qs(urlparse(self.path).query)
            fast = str(q.get("server", ["1"])[0]) in ("0", "false", "no")
            self._json(200, _game_status(fast=fast))
            return

        if path == "/api/remielle/server/status":
            # 读接口必须放 do_GET（放 do_POST 会 404 —— 这个坑踩过两次）
            try:
                import remielle_patch as rp
                self._json(200, {"ok": True, "running": rp.server_running(),
                                 "root": str(rp.remielle_root() or "")})
            except Exception as e:  # noqa: BLE001
                self._json(200, {"ok": False, "error": str(e), "running": False})
            return

        if path == "/api/remielle/online":
            # ★ 必须放 do_GET：读取接口写进 do_POST 会掉进静态文件处理返回 404（踩过两次）
            from urllib.parse import parse_qs
            q = parse_qs(urlparse(self.path).query)
            try:
                uid = int(q.get("uid", ["666"])[0])
            except ValueError:
                self._json(400, {"ok": False, "error": "uid 必须是数字"})
                return
            # fast=1（默认）：不跑 PowerShell 查端口，用日志新鲜度近似，~30 ms。
            # 只有在真要判断「服务端在不在」的界面（路径弹窗 / 启动游戏）才需要 full。
            fast = q.get("fast", ["1"])[0] not in ("0", "false", "no")
            st = online_state(uid, fast=fast)
            st["ok"] = True
            self._json(200, st)
            return

        if path == "/api/remielle/patch/status":
            # ★ 必须放 do_GET：读取接口写进 do_POST 会掉进静态文件处理返回 404（踩过）
            try:
                import remielle_patch as rp
                out = dict(rp.status())
                out["ok"] = True
                self._json(200, out)
            except Exception as e:  # noqa: BLE001
                self._json(200, {"ok": False, "error": str(e), "patched": False})
            return
        if path == "/api/saves/local":
            self._json(200, {"ok": True, "saves": _local_saves()})
            return

        if path == "/api/saves":
            # ★★★ 2026-12-07（用户报「我已经转化过了，为什么不直接加载默认新端」）：
            #   前端启动时要知道「这台机器上真实存在哪几个 uid 的存档」。以前它只能猜 666，
            #   而新端（cecilia）的档叫 `1.bin` —— 猜错就 404，一路回退到旧端种子档，
            #   屏幕上于是打出「默认档是旧端格式，已自动转换成新端」，用户根本没法理解。
            #   这里**只列文件名和 mtime**，不解析 bin（轻、且坏档也不影响列表）。
            try:
                names = _save_files_brief(limit=999)
                if _locate.is_new_edition_value(SAVE_FORMAT):
                    pat = re.compile(r"(\d+)\.bin$", re.I)
                else:
                    pat = re.compile(r"USD_(\d+)\.bin$", re.I)
                saves = []
                for f in names:
                    m = pat.match(f["name"])
                    if not m:
                        continue
                    saves.append({**f, "uid": int(m.group(1)), "format": SAVE_FORMAT})
                self._json(200, {
                    "ok": True,
                    "saveDir": str(SAVE_DIR),
                    "saveDirOk": save_dir_ready(),
                    "format": SAVE_FORMAT,
                    "fileNamePattern": ("<uid>.bin" if _locate.is_new_edition_value(SAVE_FORMAT)
                                        else "USD_<uid>.bin"),
                    "saves": saves,
                })
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e), "saves": []})
            return

        if path in ("/api/save/meta", "/api/gear"):
            from urllib.parse import parse_qs
            query = parse_qs(urlparse(self.path).query, keep_blank_values=True)
            if "source" in query:
                try:
                    row = _selected_save(query["source"][0], int(query.get("uid", [0])[0]))
                    if not row:
                        raise ValueError("存档已移动或 UID 不匹配，请重新选档")
                    if path == "/api/save/meta":
                        self._json(200, {**row, "ok": True, "exists": True})
                    else:
                        from gear_io import unified_load_gear
                        raw = Path(row["path"]).read_bytes()
                        if _detect_built_format(raw) != row["format"]:
                            raise ValueError("存档格式与目录不符或文件损坏")
                        gear = unified_load_gear(row["uid"], raw=raw, fmt=row["format"])
                        self._json(200, {**gear, **row, "localSave": row})
                except Exception as e:
                    self._json(400, {"ok": False, "error": str(e)})
                return

        if path == "/api/save/meta":
            # 只读元信息（不解析 bin）：前端用来判断「磁盘上的存档有没有被别处改过」
            from urllib.parse import parse_qs
            q = parse_qs(urlparse(self.path).query)
            try:
                uid = int(q.get("uid", ["666"])[0])
            except ValueError:
                self._json(400, {"ok": False, "error": "uid 必须是数字"})
                return
            p = SAVE_DIR / _save_name(uid)
            if not p.exists():
                self._json(200, {"ok": True, "uid": uid, "exists": False, "path": str(p)})
                return
            st = p.stat()
            self._json(200, {
                "ok": True, "uid": uid, "exists": True, "path": str(p),
                "size": st.st_size, "mtime": st.st_mtime,
            })
            return
        if path == "/api/log":
            self._json(200, {"log": server_log_tail(40)})
            return
        if path == "/api/gear":
            from urllib.parse import parse_qs
            q = parse_qs(urlparse(self.path).query)
            try:
                uid = int(q.get("uid", ["666"])[0])
            except ValueError:
                self._json(400, {"ok": False, "error": "uid 必须是数字"})
                return
            try:
                from gear_io import unified_load_gear
                self._json(200, unified_load_gear(uid))
            except FileNotFoundError:
                self._json(404, {
                    "ok": False,
                    "error": f"没有 {SAVE_DIR / _save_name(uid)}。先「导入 bin」或「一键生成满配」。"
                             + ("" if save_dir_ready() else "\n" + SAVE_DIR_HINT),
                })
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/bin/download":
            from urllib.parse import parse_qs
            q = parse_qs(urlparse(self.path).query)
            uid = int(q.get("uid", ["666"])[0])
            p = SAVE_DIR / _save_name(uid)
            if not p.exists():
                self._json(404, {"ok": False, "error": f"not found: {p}"})
                return
            data = p.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", f'attachment; filename="{_save_name(uid)}"')
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(data)
            return

        if path == "/api/bin/export-json":
            from urllib.parse import parse_qs
            q = parse_qs(urlparse(self.path).query)
            uid = int(q.get("uid", ["666"])[0])
            try:
                from gear_io import unified_export_json
                self._json(200, unified_export_json(uid))
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        # ---- 检查更新 ----
        if path == "/api/update/check":
            try:
                import updater
                # 只读检查加个短缓存：GitHub 直连要 10~27 秒，用户连点/反复开弹窗时
                # 不该每次都等一遍（2026-10-31 用户报「点检查更新没反应」时发现的）。
                # force=1 强制刷新。
                from urllib.parse import parse_qs
                q = parse_qs(urlparse(self.path).query)
                force = str(q.get("force", ["0"])[0]) in ("1", "true", "yes")
                now = time.time()
                cached = _UPDATE_CACHE.get("at") or 0
                if not force and _UPDATE_CACHE.get("data") and now - cached < 120:
                    out = dict(_UPDATE_CACHE["data"])
                    out["cached"] = True
                else:
                    meta = updater.check_update()
                    out = {
                        "ok": True,
                        "current": updater.local_version(),
                        "hasUpdate": bool(meta),
                        "info": meta or None,
                    }
                    _UPDATE_CACHE["at"] = now
                    _UPDATE_CACHE["data"] = dict(out)
                self._json(200, out)
            except Exception as e:  # noqa: BLE001
                self._json(200, {"ok": False, "error": str(e), "hasUpdate": False})
            return

        # ---- 邦布（buddy）：只读列表 + 模板全集（含存档里还没有的新邦布）----
        if path == "/api/buddy/info":
            from urllib.parse import parse_qs
            q = parse_qs(urlparse(self.path).query)
            try:
                uid = int(q.get("uid", ["666"])[0])
            except ValueError:
                uid = 666
            try:
                from gear_io import parse_buddies, unified_load_gear
                # ★ 新端（remielle2）整个 Buddy 模块没搬过来 → 没有邦布数据，
                #   直接回空 + 一个明确 reason，前端据此隐藏面板（别显示成「一只都没有」）。
                if _locate.is_new_edition_value(SAVE_FORMAT):
                    self._json(200, {
                        "ok": True,
                        "uid": uid,
                        "buddies": [],
                        "ownedIds": [],
                        "allIds": [],
                        "missingIds": [],
                        "unsupported": True,
                        "reason": "新端（xeon 重写版）没有邦布模块，存档里也没有邦布字段",
                    })
                    return
                have = []
                try:
                    g = unified_load_gear(uid)
                    have = g.get("buddies") or []
                except FileNotFoundError:
                    have = []
                have_ids = {int(b["id"]) for b in have}

                # 模板全量（含存档里还没有的「最新邦布」）
                all_ids: list[int] = []
                if REMEILLE_RAW:
                    zon = REMEILLE / "assets" / "filecfg" / "BuddyBaseTemplateTb.zon"
                    if zon.is_file():
                        txt = zon.read_text(encoding="utf-8", errors="replace")
                        all_ids = sorted({int(m.group(1)) for m in
                                          re.finditer(r"\.id\s*=\s*(\d+)", txt)})
                self._json(200, {
                    "ok": True,
                    "uid": uid,
                    "buddies": have,
                    "ownedIds": sorted(have_ids),
                    "allIds": all_ids,
                    "missingIds": [i for i in all_ids if i not in have_ids],
                    # star 上限 5（gamesv/src/logic/Properties/Buddy.zig 的 Star.max）
                    "maxStar": 5,
                    "maxRank": 6,
                    "maxLevel": 60,
                })
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        # ---- 战斗战绩：从当前服务端日志解析，按会话分组（不落盘）----
        if path == "/api/battle/sessions":
            # 「这次服务端跑起来之后打过的每一局」
            # 只扫**当前这份日志**（= 本次启动的会话），不带历史日志里那些陈年记录，
            # 也不写任何文件。日志里每场之间夹着一堆 debug 行，所以在这里提炼成干净列表。
            try:
                out = battle_sessions()
                self._json(200, out)
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/battle/last":
            # 兼容旧前端：返回最近几场（跨所有日志）
            from urllib.parse import parse_qs
            q = parse_qs(urlparse(self.path).query)
            try:
                limit = max(1, min(100, int(q.get("limit", ["10"])[0])))
            except ValueError:
                limit = 10
            reps = battle_reports(limit)
            names = agent_name_by_id()
            for r in reps:
                for mbr in r["members"]:
                    mbr["name"] = names.get(mbr["id"], "") or mbr["id"]
            self._json(200, {
                "ok": True,
                "count": len(reps),
                "reports": reps,
                "logPath": str(current_server_log()),
            })
            return

        # ---- 战绩存档（按天分目录，见 battle_store.py）----
        if path == "/api/battle/cards/days":
            try:
                import battle_store
                self._json(200, {
                    "ok": True,
                    "days": battle_store.list_days(),
                    "root": str(battle_store._root()),
                    "totalBytes": battle_store.store_size(),
                    "keepDays": battle_card_keep_days(),
                })
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        # ---- 战绩包导出（给朋友传战绩用，不经过任何服务器）----
        #   GET /api/battle/pack/export?days=2026-11-10,2026-11-09&raw=1&png=1
        #   不带 days = 全部。返回 zip 字节流（不是 JSON）。
        #   ★ 放在 do_GET：只读、要浏览器直接下载，放 do_POST 会 404。
        if path == "/api/battle/pack/export":
            try:
                from urllib.parse import parse_qs
                import battle_pack

                q = parse_qs(urlparse(self.path).query)
                raw_days = (q.get("days", [""])[0] or "").strip()
                days = [d for d in (x.strip() for x in raw_days.split(",")) if d] if raw_days else None
                include_raw = (q.get("raw", ["1"])[0] or "1") != "0"
                include_png = (q.get("png", ["1"])[0] or "1") != "0"

                blob, filename = battle_pack.export_zip(
                    days, include_raw=include_raw, include_png=include_png
                )
                from urllib.parse import quote
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Length", str(len(blob)))
                self.send_header(
                    "Content-Disposition",
                    "attachment; filename=\"battle-pack.zip\"; filename*=UTF-8''"
                    + quote(filename),
                )
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(blob)
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/cleanup/summary":
            # 只读：当前能清什么（结算 pb / 补丁源码备份）
            # ★ 必须放 do_GET —— 放 do_POST 会掉进静态文件处理返回 404。
            #   这个坑踩过三次了（hadal/info 两次、cleanup/summary 一次），
            #   以后凡是「只读」的接口一律先想：它该在 do_GET 里。
            try:
                import cleanup
                res = cleanup.summary(SAVE_DIR if save_dir_ready() else None,
                                      REMEILLE if REMEILLE_RAW else None)
                self._json(200, res)
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/battle/cards/runs":
            from urllib.parse import parse_qs
            q = parse_qs(urlparse(self.path).query)
            day = q.get("day", [""])[0]
            try:
                import battle_store
                self._json(200, {"ok": True, "day": day, "runs": battle_store.list_runs(day)})
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/battle/cards/run":
            from urllib.parse import parse_qs
            q = parse_qs(urlparse(self.path).query)
            day = q.get("day", [""])[0]
            rid = q.get("id", [""])[0]
            try:
                import battle_store
                got = battle_store.get_run(day, rid)
                if not got:
                    self._json(404, {"ok": False, "error": "找不到这场战斗"})
                    return
                if got.get("combatLog") is None:
                    got["note"] = "这场没存原始日志（保存时关了 keepRaw），只能看图"
                self._json(200, dict(got, ok=True))
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/battle/cards/png":
            from urllib.parse import parse_qs
            q = parse_qs(urlparse(self.path).query)
            day = q.get("day", [""])[0]
            rid = q.get("id", [""])[0]
            try:
                import battle_store
                p = battle_store.png_path(day, rid)
                if not p:
                    self._json(404, {"ok": False, "error": "这场没有 card.png"})
                    return
                data = p.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        # ---- 扫本机战斗文件（.pb / combat-log.json）----
        if path == "/api/battle/pbscan":
            try:
                self._json(200, dict(scan_battle_files(), ok=True))
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/battle/file":
            # 只允许读「扫出来的那些目录」里的 .pb / .json，防止任意路径读取
            from urllib.parse import parse_qs
            q = parse_qs(urlparse(self.path).query)
            raw = q.get("path", [""])[0]
            try:
                p = Path(raw).resolve()
                scan = scan_battle_files()
                allowed_roots = [Path(d).resolve() for d in scan.get("dirs", [])]
                if not any(p.is_relative_to(r) for r in allowed_roots):
                    self._json(403, {"ok": False, "error": "这个路径不在允许的扫描目录里"})
                    return
                if p.suffix.lower() not in {".pb", ".json"} or not p.is_file():
                    self._json(404, {"ok": False, "error": "文件不存在或类型不允许"})
                    return
                data = p.read_bytes()
                ctype = "application/octet-stream" if p.suffix.lower() == ".pb" else "application/json"
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/hadal/info":
            # 危局 / 深渊 / 试炼的「入口 → 副本期数」。
            # ★ 诚实说明：ctl 协议（rmctl）**只有写命令、没有查询命令**，所以「服务端内存里
            #   当前生效的是哪个 zone」从外部读不到。这里能给的只有两样：
            #     1) 磁盘 CALENDAR.bin 里记的值（服务端没跑时=下次启动生效值；
            #        服务端在跑时可能落后于内存，仅供重启后参考）
            #     2) Calendar.zig 里的默认值
            #   前端必须把「磁盘记录」和「实际生效」区分开显示，不能把磁盘当现状。
            try:
                import hadal
                new_edition = _locate.is_new_edition_value(SAVE_FORMAT)
                hadal_root = (Path(REMEILLE_RAW) if REMEILLE_RAW else
                              (hadal._legacy_root() if not new_edition else None))
                st = hadal.load_current(hadal_root)
                names = hadal.entrance_names(hadal_root)
                zones = hadal.zones_by_entrance(hadal_root)
                problem = _kaysan_control_error() if not new_edition else ""
                running = not problem if _using_kaysan() and not new_edition else hadal.is_server_running()
                # 新端（cecilia）没有 gamesv/CALENDAR.bin：能力要如实降级（见下面 ctlSupported）
                # 存档格式是当前工作端的权威判据；不因旁边另一端的文件而切换。
                # ★★ 2026-12-06：新端的「当前生效值」来自**运行时 cecilia.zon**
                #   （不是 CALENDAR.bin —— 新端根本没那个文件）。
                #   读它才知道现在指向哪一期，改完也能显示成什么样。
                new_zones = hadal.new_edition_zones() if new_edition else {}
                live_log_info = hadal.live_hadal_log_info(REMEILLE_RAW) if REMEILLE_RAW else hadal.live_hadal_log_info()
                # ★★★ 2026-12-08：新端还要说清「运行时配置到底是哪一份、在不在」。
                #   朋友的机器根目录**没有** cecilia.zon，服务端不报错、静默用编译期默认值
                #   → 工具以前报「没找到运行时 cecilia.zon」但界面不解释，用户以为路径错了。
                zon_info = (hadal.new_edition_config_info(save_dir=SAVE_DIR_RAW or SAVE_DIR)
                            if new_edition else {})
                entries = []
                for idx in sorted(set(list(names) + list(st["current"])) | hadal.SPACER_INDEXES):
                    if idx in hadal.SPACER_INDEXES:
                        continue
                    name = names.get(idx, f"entrance_{idx}")
                    if new_edition:
                        # disk = 运行时 .zon 里现在的值；default = 编译期内嵌的默认值
                        cur = int(new_zones.get(idx, 0))
                        entries.append({
                            "index": idx,
                            "name": name,
                            "disk": cur,
                            "default": int(st["defaults"].get(idx, 0)),
                            "fromDisk": bool(cur),
                            # ★ 同类入口（普通/绝境各一组）—— 改的时候全部写上
                            "indexes": _entry_indexes(idx, name, hadal_root),
                            "options": _with_shorts(zones.get(idx, [])),
                        })
                    else:
                        entries.append({
                            "index": idx,
                            "name": name,
                            # disk = CALENDAR.bin 里记的（diskOk 为假时用默认值兜底）
                            "disk": st["current"].get(idx, 0),
                            "default": st["defaults"].get(idx, 0),
                            "fromDisk": idx in st["disk"],
                            "indexes": _entry_indexes(idx, name, hadal_root),
                            "options": _with_shorts(zones.get(idx, [])),
                        })
                self._json(200, {
                    "ok": True,
                    "version": st["version"],
                    "calendarPath": st["calendarPath"],
                    "calendarExists": st["calendarExists"],
                    "diskOk": st["diskOk"],
                    "serverRunning": running,
                    # rmctl 缺失时前端要能引导用户去编译（否则整个功能不可用）
                    "rmctlOk": rmctl_ready(),
                    "rmctlPath": str(RMCTL) if RMCTL_RAW else "",
                    # 读不到内存值：服务端在跑时尤其要说清楚
                    "canReadLive": False,
                    "liveLog": live_log_info,
                    # ★★ 2026-12-06：新端（cecilia）没有 ctl/rmctl，也**没有 CALENDAR.bin**
                    #   （入口表是编译期常量 + defaults/cecilia.zon）。这两个能力前端必须据此
                    #   关掉/改文案，别让人对着按钮干瞪眼，也别写出一个新端根本不读的文件。
                    # ★★ 2026-12-06 口径订正（实测确证）：
                    #   ctlSupported     = 有没有 rmctl（**新端没有**，但**照样能改危局**）
                    #   calendarSupported= 有没有 CALENDAR.bin（新端没有）
                    #   ★ 新增 **zonSupported**：新端改运行时 cecilia.zon 就行 —— 能改。
                    #   前端据此把「新端只能看不能改」改成「能改，但要重启服务端」。
                    "ctlSupported": not new_edition,
                    "calendarSupported": not new_edition,
                    "zonSupported": new_edition,
                    # 运行时配置的真相：path=要写哪份 / source=root|defaults|"" /
                    #   needsCreate=根目录缺一份（会在写盘时自动补）/ otherRunDirZon=zig-out\bin 也有份
                    "zonInfo": zon_info,
                    # ★ 新端能改 = 「有办法改」，不是「有 rmctl」。
                    #   前端用它决定「改期数」按钮给不给点。
                    "canSet": bool(new_edition or (rmctl_ready() and running)),
                    "controlError": problem,
                    "canSetReason": ("zon" if new_edition else
                                     "rmctl" if rmctl_ready() and running else "legacyUnavailable"),
                    "edition": _locate.EDITION_NEW if new_edition else "legacy",
                    # ★ 2026-12-05：绝境 4 个入口给前端**合并成一行**用（用户朋友要求
                    #   「绝境就一个入口，就留一行」「输 54 直接补齐」）。
                    #   每项都带自己的 index，提交时各回各的入口 —— 服务端不校验 zone 属于
                    #   哪个 entrance，但客户端渲染按入口取，乱写会让副本空白。
                    "adversity": hadal.adversity_options(hadal_root),
                    "reconcileWarnings": hadal.reconcile_warnings(hadal_root),
                    "orphanZones": hadal.zones_without_entrance(hadal_root),
                    "entries": entries,
                })
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        super().do_GET()

    def do_POST(self):  # noqa: N802
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            self._json(400, {"ok": False, "error": "bad json"})
            return

        if path in ("/api/paths/set", "/api/hadal/set", "/api/server/restart", "/api/hadal/restart"):
            if not CONTROL_LOCK.acquire(blocking=False):
                self._json(409, {"ok": False, "error": "正在切换目录或操作服务端，请稍后重试"})
                return
            try:
                return self._post(path, payload)
            finally:
                CONTROL_LOCK.release()
        return self._post(path, payload)

    def _post(self, path: str, payload: dict):

        if path == "/api/gear":
            uid = int(payload.get("playerUid", 666))
            updates = payload.get("updates") or []
            try:
                from gear_io import unified_save_gear
                with SAVE_LOCK:
                    result = unified_save_gear(uid, updates)
                self._json(200, result)
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/bin/build":
            import base64
            try:
                from gear_io import unified_build_bin_from_gear, unified_write_bin, unified_verify_bin
                write = bool(payload.get("write"))
                force = bool(payload.get("force"))
                # ★ 2026-12-06：备份目录只读。旧档备份（_pre_351_legacy_*）是唯一的回滚点，
                #   往里写等于把后路写没了；force 也不放行。 guard 必须先于重建：
                #   空/无效工作集不该先抛构建错误，盖住「备份目录禁止写入」这个确定结论。
                target, target_fmt = SAVE_DIR, SAVE_FORMAT
                selected = None
                if write and payload.get("source") is not None:
                    selected = _selected_save(payload["source"], int(payload.get("playerUid") or 0))
                    if not selected or not payload.get("origRaw"):
                        self._json(400, {"ok": False, "written": False,
                                         "error": "选中的存档不可用或 UID 已改变，请重新选档"})
                        return
                    target, target_fmt = Path(selected["path"]).parent, selected["format"]
                if write and _looks_like_backup_dir(target):
                    self._json(400, {
                        "ok": False, "written": False,
                        "error": (f"拒绝写入备份目录：{target}\n"
                                  "这是旧档备份（唯一回滚点），工具只读不写。"
                                  "要改档请把「路径 → 存档目录」指到 cecilia-storage/players。"),
                    })
                    return
                # ★★ 2026-12-08：按**原档的格式**重建，不再看全局 SAVE_FORMAT。
                #   游戏服务端没装好时全局可能是 legacy，但工作集带的是新端 v15 的
                #   origRaw —— 必须走新端整档重建，否则导出的文件服务端根本不认。
                #   （unified_build_bin_from_gear 内部会按 origRaw 识别格式。）
                if selected and _detect_built_format(base64.b64decode(payload["origRaw"])) != target_fmt:
                    self._json(400, {"ok": False, "written": False, "error": "原档格式与所选目标不符"})
                    return
                data = unified_build_bin_from_gear(payload)
                check = unified_verify_bin(data)
                # 自检没过就**不写盘**（硬闸必须在服务端生效：前端拿到 check 时，文件早就被写过了）
                if write and not check.get("ok") and not force:
                    self._json(200, {
                        "ok": True, "bytes": len(data), "check": check, "written": False,
                        "error": "自检未通过，已拒绝写入（存档没动）",
                        "base64": base64.b64encode(data).decode("ascii"),
                    })
                    return
                out = {"ok": True, "bytes": len(data), "check": check, "written": False,
                       "base64": base64.b64encode(data).decode("ascii")}
                # ★★ 2026-12-08：**写盘前核对「这份档的格式」和「存档目录」是不是配对的**。
                #   游戏服务端没装好时，路径探测可能把存档目录指到旧端的
                #   Persistent/LocalStorage —— 而工作集里装的是新端 v15 的档。
                #   这时写下去 = 在旧端目录里造一个 `<uid>.bin`，新端服务端永远读不到，
                #   而界面还报「部署成功」→ 正是「进去全空」那种坑。
                #   所以：**格式和目录对不上就不写**，并说清楚该怎么弄。
                if write:
                    _built_fmt = _detect_built_format(data)
                    _dir_fmt = _locate.EDITION_NEW if _locate.is_new_edition_value(target_fmt) else "legacy"
                    if selected and _built_fmt != target_fmt:
                        self._json(400, {"ok": False, "written": False, "error": "存档格式与所选目标不符"})
                        return
                    if _built_fmt and _built_fmt != _dir_fmt:
                        self._json(400, {
                            "ok": False, "bytes": len(data), "check": check, "written": False,
                            "error": (f"这份档是**新端**格式（v10..15），但当前存档目录是旧端的："
                                      f"{SAVE_DIR}\n"
                                      "写下去新端服务端读不到（进去还是全空）。\n"
                                      "两条路：① 点「📁 路径」把存档目录指到 cecilia-storage/players"
                                      "（服务端装好后就有了）；② 或者点「导出 bin（下载）」，"
                                      "把文件存下来手动放进 cecilia-storage/players/<uid>.bin。"),
                            "format": _built_fmt,
                            "dirFormat": _dir_fmt,
                        })
                        return
                if write:
                    uid = int(payload.get("playerUid") or 666)
                    with SAVE_LOCK:
                        if selected and not Path(selected["path"]).is_file():
                            self._json(400, {"ok": False, "written": False, "error": "所选存档已移走"})
                            return
                        out.update(unified_write_bin(uid, data, save_dir=target))
                    out["written"] = True
                    if not check.get("ok"):
                        out["forced"] = True   # 明知有坏盘位还硬写，前端要留个记录
                self._json(200, out)
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/game/setting":
            # 「随启动游戏」开关：写进 config.json（下次启动生效），并立刻更新内存里的值
            global LAUNCH_GAME
            want = bool(payload.get("launch_game"))
            try:
                write_cfg_file({LAUNCH_GAME_KEY: want})
                LAUNCH_GAME = want
                out = _game_status()
                out["saved"] = True
                self._json(200, out)
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/game/launch":
            # 界面上「▶ 启动游戏」按钮：只挑参数 + 起进程，进度/UAC 在它自己的控制台窗口里
            try:
                out = launch_game_now(bool(payload.get("dry")))
                self._json(200 if out.get("ok") else 500, out)
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/paths/inspect":
            self._json(200, _inspect_path(str(payload.get("path") or "")))
            return

        if path == "/api/paths/scan":
            depth = int(payload.get("depth") or 6)
            seconds = float(payload.get("seconds") or 8.0)
            self._json(200, _scan_for_installs(depth=depth, seconds=seconds))
            return

        if path == "/api/paths/set":
            # 保存路径（写进 config.json）+ 立刻生效，不用重启工具。
            # path 支持游戏根 / remielle / rmctl.exe / 存档目录，后端自己认。
            # 只传 save_dir 也允许（有人 remielle 找不到，只想指定存档目录）。
            raw_path = str(payload.get("path") or "").strip()
            raw_save = str(payload.get("save_dir") or "").strip()
            raw_game = str(payload.get("game_root") or "").strip()
            clear = bool(payload.get("clear"))
            try:
                patch: dict = {}
                info: dict = {}
                if clear:
                    patch = {"remielle": "", "game_root": "", "rmctl": "", "save_dir": "", "service_script": ""}
                elif raw_path:
                    info = _inspect_path(raw_path)
                    if not info.get("ok"):
                        self._json(400, {
                            "ok": False,
                            "error": "、".join(info.get("problems") or []) or "这个路径不认得",
                            "inspect": info,
                        })
                        return
                    # 统一存 remielle + game_root：remielle 找不到时也要记住游戏根（客户端要用）
                    patch["remielle"] = info.get("remielle") or ""
                    patch["game_root"] = info.get("gameRoot") or ""
                    patch["service_script"] = ""  # 由选中包推导，切换后不复用旧脚本
                    if info.get("package") and not info.get("client") and GAME_ROOT_RAW and (Path(GAME_ROOT_RAW) / "kaysan.exe").is_file():
                        patch["game_root"] = GAME_ROOT_RAW
                    if _using_kaysan() and not info.get("package") and Path(str(_cfg.get("client_exe") or "")).name.lower() == "kaysan.exe":
                        patch["client_exe"] = ""
                    patch["rmctl"] = ""          # 让后端按 remielle 自己推，别留旧值
                    patch["save_dir"] = ""
                    if raw_save:
                        patch["save_dir"] = raw_save
                else:
                    if raw_game:
                        patch["game_root"] = raw_game
                    if raw_save:
                        patch["save_dir"] = raw_save
                if raw_game and raw_path:
                    patch["game_root"] = raw_game

                write_cfg_file(patch)
                applied = apply_paths()
                _SR_CACHE["at"] = 0
                res = _paths_payload()
                res["applied"] = {
                    "remielle": applied.get("remielle") or "",
                    "gameRoot": applied.get("game_root") or "",
                    "saveDir": applied.get("save_dir") or "",
                    "rmctl": applied.get("rmctl") or "",
                }
                # 明确告诉前端「存了但没生效」的情况，别让人以为成功了
                warn = []
                if not res.get("saveDirOk"):
                    warn.append("存档目录还不存在，写盘会失败（确认路径对不对）")
                # ★★★ 2026-12-09（三）：rmctl 是**旧端专属**产物，cecilia 里永远没有。
                #   新端的危局期数是改 cecilia.zon + 重启，跟 rmctl 无关 —— 这里还报
                #   「危局期数不可用」就是拿旧端的条件去判新端（用户说的「死胡同」）。
                if not res.get("rmctlOk") and not _locate.is_new_edition_value(SAVE_FORMAT):
                    warn.append("rmctl.exe 没找到（remielle 没编译 / 路径不对），"
                                "危局期数和在线功能不可用")
                if not res.get("clientOk"):
                    warn.append("没找到客户端 exe（游戏根不对），一键开局不会自动开客户端")
                res["warnings"] = warn
                self._json(200, res)
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/remielle/patch/apply":
            # 给 remielle 打「结算 pb 落盘」补丁（幂等 + 自动备份 + 可选编译）
            try:
                import remielle_patch as rp
                root = rp.remielle_root()
                if not root:
                    self._json(400, {"ok": False, "error": "没找到 remielle（先用「📁 路径」指定）"})
                    return
                dry = bool(payload.get("dry"))
                res = rp.apply(root, dry=dry)
                if res.get("ok") and not dry and payload.get("build"):
                    b = rp.build(root)
                    res["build"] = {"ok": b["ok"], "zig": b["zig"],
                                    "output": (b["output"] or "")[-1500:]}
                    if not b["ok"]:
                        res["ok"] = False
                        res["error"] = "补丁已打上，但 zig build 失败（看 build.output）"
                res["status"] = rp.status(root)
                self._json(200, res)
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/remielle/update-all":
            # 一键：还原补丁 → git pull → 重打补丁 → 编译
            # 给「有源码 + 有 zig，但落后几个版本没编译」的用户用
            try:
                import remielle_patch as rp
                root = rp.remielle_root()
                if not root:
                    self._json(400, {"ok": False, "error": "没找到 remielle（先用「📁 路径」指定）"})
                    return
                logs: list[str] = []
                res = rp.update_and_build(root, log=lambda m: logs.append(str(m)))
                res["logs"] = logs
                res["status"] = rp.status(root)
                self._json(200, res)
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/remielle/git/pull":
            try:
                import remielle_patch as rp
                root = rp.remielle_root()
                if not root:
                    self._json(400, {"ok": False, "error": "没找到 remielle"})
                    return
                res = rp.git_pull(root)
                res["info"] = rp.git_info(root)
                self._json(200, res)
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/remielle/kick":
            # 踢掉某 uid 的在线会话（部署前用）。客户端会掉线 —— 前端必须明说。
            try:
                uid = int(payload.get("uid") or 666)
            except (TypeError, ValueError):
                self._json(400, {"ok": False, "error": "uid 必须是数字"})
                return
            res = kick_player(uid)
            # ★ 2026-12-06：新端没有 ctl，「踢不了」是**能力缺失**不是**失败**。
            #   以前这里非 ok 就回 500，前端只能显示「HTTP 500」，用户看不懂。
            #   noCtl 走 200（前端有专门分支弹「先退角色」），真失败才 500。
            if res.get("noCtl"):
                self._json(200, res)
            else:
                self._json(200 if res.get("ok") else 500, res)
            return

        if path == "/api/server/processes":
            # ★ 2026-12-09 只读：现在到底有几个 cecilia 在跑、分别是哪一份 exe。
            #   用户原话「你编译的服务器用的是外面的，我点的 exe 用的是 exe 的」——
            #   先能看清，才谈得上重启对的那一个。
            try:
                import remielle_patch as rp
                root = rp.remielle_root()
                procs = rp.list_server_processes(root)
                self._json(200, {"ok": True, "root": str(root or ""), "processes": procs})
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path in ("/api/server/restart", "/api/hadal/restart"):
            try:
                if not REMEILLE_RAW:
                    self._json(400, {"ok": False, "error": "没找到服务端目录（先用「路径」指定）"})
                    return
                res = _restart_selected(REMEILLE, float(payload.get("wait") or 90))
                self._json(200 if res.get("ok") else 500, res)
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/remielle/patch/revert":
            try:
                import remielle_patch as rp
                root = rp.remielle_root()
                if not root:
                    self._json(400, {"ok": False, "error": "没找到 remielle"})
                    return
                res = rp.revert(root)
                res["status"] = rp.status(root)
                self._json(200, res)
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/cleanup/run":
            # 清理。body: {pb: {keep}, backup: {keep}, dry: bool}
            # ★ 默认 keep=1 + 必须显式指定要清哪一类，不做「一键全清」。
            try:
                import cleanup
                body = payload or {}
                dry = bool(body.get("dry"))
                keep_pb = int(body.get("keepPb", 1))
                keep_bak = int(body.get("keepBackup", 1))
                do_pb = bool(body.get("pb", True))
                do_bak = bool(body.get("backup", True))
                out = {"ok": True, "dry": dry, "results": {}}
                if do_pb:
                    if not save_dir_ready():
                        out["results"]["pb"] = {"ok": False, "error": "存档目录不存在，没动任何文件"}
                    else:
                        out["results"]["pb"] = cleanup.clean_pb(SAVE_DIR, keep=keep_pb, dry=dry)
                if do_bak:
                    if not (REMEILLE_RAW and REMEILLE.is_dir()):
                        out["results"]["backup"] = {"ok": False, "error": "没找到 remielle 目录，没动任何东西"}
                    else:
                        out["results"]["backup"] = cleanup.clean_backups(REMEILLE, keep=keep_bak, dry=dry)
                out["ok"] = all((r or {}).get("ok") for r in out["results"].values()) if out["results"] else True
                self._json(200 if out["ok"] else 400, out)
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/data/regen":
            # 从 remielle assets/filecfg 重新生成 data.json（客户端升级后资源表会过期）
            try:
                import build_data
                data = build_data.build_data(build_data.default_assets(), ROOT / "data.json")
                self._json(200, {
                    "ok": True,
                    "version": data["version"],
                    "agents": len(data["agents"]),
                    "suits": len(data["suits"]),
                    "weapons": len(data["weapons"]),
                })
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/update/apply":
            # 执行更新：下载 + 校验 + 覆盖。跑完要重启工具才生效。
            try:
                import updater
                meta = updater.check_update()
                if not meta:
                    self._json(200, {"ok": False, "error": "已是最新版本"})
                    return
                logs: list[str] = []
                ok = updater.apply_update(meta, log=lambda m: logs.append(str(m)))
                self._json(200 if ok else 500, {
                    "ok": ok,
                    "version": meta.get("version"),
                    "log": "\n".join(logs),
                    "restart": ok,   # 前端提示用户重启
                    # ★ 装完自检：老的增量包不累积，跨版本直跳会留下「新界面 + 旧代码」的
                    #   混合安装（2026-11-02 现场：界面有「⑤ 清理」，remielle_patch.py
                    #   还是 11.15 的 —— 于是我怎么都复现不出用户截图里的行为）。
                    "staleCore": updater.verify_core(meta) if ok else [],
                })
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/weapons/sync":
            try:
                from gen_usd import load_all_weapon_ids
                pairs = load_all_weapon_ids()
                weapons = [
                    {"uid": u, "id": i, "level": 60, "star": 5, "refine": 5}
                    for u, i in pairs
                ]
                self._json(200, {
                    "ok": True,
                    "weapons": weapons,
                    "templateWeapons": [i for _, i in pairs],
                    "count": len(weapons),
                })
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/bin/upload":
            import base64
            uid = int(payload.get("playerUid", 666))
            b64 = payload.get("base64") or ""
            fname = str(payload.get("fileName") or "")
            if not b64:
                self._json(400, {"ok": False, "error": "missing base64", "fileName": fname})
                return
            try:
                data = base64.b64decode(b64)
            except Exception as e:  # noqa: BLE001
                self._json(400, {"ok": False, "error": f"bad base64: {e}", "fileName": fname})
                return
            if not data:
                self._json(400, {"ok": False, "error": "empty file", "fileName": fname})
                return
            try:
                # 只读解析，不写磁盘：导入=把文件读进编辑器
                # ★ 2026-11-14：两代存档格式不同，先按**内容**认（别看文件名/扩展名）：
                #   新端以 `u32 file_version == 10` 开头且长度自洽；旧端是 protobuf。
                from gear_io import unified_load_gear, unified_verify_bin
                import player_storage as ps
                # ★★ 2026-12-08：按**内容**认格式，不看全局 SAVE_FORMAT。
                #   以前这里写死 `not _locate.is_new_edition_value(SAVE_FORMAT)` 就 400 拒绝新端档 ——
                #   而 SAVE_FORMAT 是**路径探测**推出来的：游戏服务端还没下好/正在重下时
                #   探测判成 legacy → 新端 v15 的种子档直接被拒 → **「不加载」**。
                #   存档格式是**文件自己的属性**，服务端在不在不该决定它。
                is_new = False
                try:
                    ps.parse_storage(data)
                    is_new = True
                except ps.StorageError as e:
                    if "版本不符" in str(e) and "旧端" not in str(e):
                        pass
                    # 版本不是 10 也可能只是别的版本；继续走旧端解析，失败再报错
                # ★ 新端档 + 工具在旧端模式 → **不再拒绝**：照常按新端解析载入。
                #   写盘时 unified_write_bin 会按档的格式决定文件名（<uid>.bin），
                #   所以「改完导出」这条路在服务端没装好时照样能用。
                if is_new and not _locate.is_new_edition_value(SAVE_FORMAT):
                    _hint = ("这份是新端存档（v10..15），已按新端载入。"
                             "当前工具没探到新端服务端，所以「部署到本机存档」暂时找不到目录 —— "
                             "改盘后用「导出 bin（下载）」把文件存下来，"
                             "等服务端装好后放进 cecilia-storage/players/<uid>.bin 即可。")
                    self._json(200, {
                        "ok": True,
                        "bytes": len(data),
                        "fileName": fname,
                        "path": None,
                        "written": False,
                        "format": _locate.EDITION_NEW,
                        "detectedFormat": _locate.EDITION_NEW,
                        "serverMissing": True,
                        "note": _hint,
                        "gear": unified_load_gear(uid, raw=data),
                        "check": unified_verify_bin(data),
                    })
                    return
                if not is_new:
                    if _locate.is_new_edition_value(SAVE_FORMAT):
                        # ★★★ 2026-12-06 用户要求：「你把旧格式改成新格式啊。转不了的就丢了，
                        #   难道新端玩不了装备命座武器自定义吗」。
                        #   以前这里直接 400 拒绝，是把「有些字段新端没有」说成了「整份档转不了」。
                        #   实际上装备 / 命座 / 音擎 / 装扮 / 收藏都能搬 —— 走 migrate_legacy.convert。
                        #   这里**直接转换并把结果当成本次导入的内容**（不写盘，用户确认后再部署）。
                        try:
                            import migrate_legacy
                            mdata, mreport = migrate_legacy.convert(data, int(payload.get("playerUid") or 666))
                            mbytes = ps.build_storage(mdata)
                            mchk = ps.verify(mbytes)
                            self._json(200, {
                                "ok": True,
                                "migrated": True,
                                "bytes": len(mbytes),
                                "sourceBytes": len(data),
                                "fileName": fname,
                                "path": None,
                                "written": False,
                                "format": _locate.EDITION_NEW,
                                "report": mreport,
                                "gear": unified_load_gear(int(payload.get("playerUid") or 666), raw=mbytes),
                                "check": mchk,
                                "note": ("已把旧端存档转成新端格式（只读预览，没有写盘）。"
                                         "装备/命座/音擎/装扮/收藏都搬过来了；"
                                         "丢掉的只有新端存储里根本没有的字段"
                                         f"（技能等级、邦布、盘星级 {mreport.get('dropped_disc_star', 0)} 件）。"),
                            })
                        except Exception as me:  # noqa: BLE001
                            self._json(400, {
                                "ok": False,
                                "error": ("这是**旧端**存档（USD_<uid>.bin / protobuf），自动转换失败："
                                          f"{me}"),
                                "fileName": fname, "size": len(data), "detectedFormat": "legacy",
                            })
                        return
                    from gen_usd import parse_message
                    msg = parse_message(data)
                    if 2 not in msg:
                        self._json(400, {
                            "ok": False,
                            "error": "not a remielle USD_*.bin (no avatar section). 文件名不影响，内容不对。",
                            "fileName": fname,
                            "size": len(data),
                        })
                        return
                result = {
                    "ok": True,
                    "bytes": len(data),
                    "fileName": fname,
                    "path": None,      # 未写入任何路径
                    "written": False,
                    "format": _locate.EDITION_NEW if is_new else "legacy",
                }
                try:
                    result["gear"] = unified_load_gear(uid, raw=data)
                except Exception as pe:  # noqa: BLE001
                    result["gear"] = {"agents": [], "error": str(pe)}
                result["check"] = unified_verify_bin(data)
                self._json(200, result)
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e), "fileName": fname})
            return

        if path == "/api/bin/generate":
            uid = int(payload.get("playerUid", 666))
            keep = bool(payload.get("keepExisting", False))
            try:
                from gear_io import unified_generate_full_bin, unified_load_gear
                with SAVE_LOCK:
                    result = unified_generate_full_bin(uid, keep_existing=keep)
                result["gear"] = unified_load_gear(uid)
                self._json(200, result)
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return


        if path == "/api/bin/import-json":
            uid = payload.get("playerUid")
            try:
                from gear_io import unified_import_json, unified_load_gear
                with SAVE_LOCK:
                    result = unified_import_json(payload, uid)
                result["gear"] = unified_load_gear(int(result["playerUid"] or 1))
                self._json(200, result)
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/avatar-meta":
            # 在线改角色 meta：rank/level/talents/skill_level 等
            player_uid = str(payload.get("playerUid", payload.get("uid", "666"))).strip()
            avatar_id = str(payload.get("avatarId", "")).strip()
            field = str(payload.get("field", "rank")).strip()
            value = str(payload.get("value", "6")).strip()
            value_extra = str(payload.get("valueExtra", "0")).strip()
            args = ["mod-avatar-meta", field, player_uid, avatar_id, value]
            if field == "skill_level":
                args.append(value_extra)
            result = run_rmctl(args)
            result["log"] = server_log_tail(12)
            self._json(200 if result.get("ok") else 502, result)
            return

        if path == "/api/create-equip":
            uid = str(payload.get("uid", "")).strip()
            item_id = str(payload.get("itemId", "")).strip()
            level = str(payload.get("level", 15)).strip()
            star = str(payload.get("star", 5)).strip()
            props = payload.get("properties") or []
            args = ["create-equip", uid, item_id, level, star]
            # pad to 5 properties
            while len(props) < 5:
                props.append({"key": 0, "base": 0, "add": 0})
            for p in props[:5]:
                args.extend([
                    str(int(p.get("key", 0))),
                    str(int(p.get("base", 0))),
                    str(int(p.get("add", 0))),
                ])
            result = run_rmctl(args)
            result["log"] = server_log_tail(12)
            self._json(200 if result.get("ok") else 502, result)
            return

        if path == "/api/random-equip":
            uid = str(payload.get("uid", "")).strip()
            amount = str(payload.get("amount", 12)).strip()
            result = run_rmctl(["random-equip", uid, amount])
            result["log"] = server_log_tail(12)
            self._json(200 if result.get("ok") else 502, result)
            return

        if path == "/api/batch":
            uid = str(payload.get("uid", "")).strip()
            discs = payload.get("discs") or []
            results = []
            all_ok = True
            for d in discs:
                args = [
                    "create-equip",
                    uid,
                    str(int(d["itemId"])),
                    str(int(d.get("level", 15))),
                    str(int(d.get("star", 5))),
                ]
                props = d.get("properties") or []
                while len(props) < 5:
                    props.append({"key": 0, "base": 0, "add": 0})
                for p in props[:5]:
                    args.extend([
                        str(int(p.get("key", 0))),
                        str(int(p.get("base", 0))),
                        str(int(p.get("add", 0))),
                    ])
                r = run_rmctl(args)
                r["itemId"] = d.get("itemId")
                results.append(r)
                if not r.get("ok"):
                    all_ok = False
            self._json(200 if all_ok else 502, {
                "ok": all_ok,
                "results": results,
                "log": server_log_tail(20),
            })
            return

        # ---- 战绩存档：前端出完卡（或命令行）调这个落盘 ----
        if path == "/api/battle/cards/save":
            # payload: { combatLog?: {...}, summary: {...}, pngBase64?: "...", tag?: "run_xxx", keepRaw?: true }
            # ★ 为什么把 PNG 从浏览器传回来：出图逻辑必须只有一份（analytics/battlecard.js），
            #   Python 侧不复制画图代码，改用 base64 收图。图 ~600KB，base64 ~800KB，本地回环够用。
            try:
                import base64
                import battle_store

                combat_log = payload.get("combatLog")
                summary = payload.get("summary") or {}
                if not isinstance(summary, dict) or not summary:
                    self._json(400, {"ok": False, "error": "summary 不能为空"})
                    return
                if combat_log is not None and not isinstance(combat_log, (dict, list)):
                    self._json(400, {"ok": False, "error": "combatLog 必须是对象/数组"})
                    return

                png = None
                b64 = payload.get("pngBase64")
                if b64:
                    if "," in b64[:64]:  # dataURL 前缀
                        b64 = b64.split(",", 1)[1]
                    png = base64.b64decode(b64)
                    if len(png) > 40 * 1024 * 1024:
                        self._json(400, {"ok": False, "error": "PNG 太大（>40MB）"})
                        return

                keep_raw = payload.get("keepRaw", True) is not False
                res = battle_store.save_battle(
                    combat_log, summary, png,
                    keep_raw=keep_raw,
                    tag=str(payload.get("tag") or ""),
                )
                if res.get("ok"):
                    pruned = battle_store.prune(battle_card_keep_days())
                    if pruned:
                        res["pruned"] = pruned
                self._json(200 if res.get("ok") else 500, res)
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/battle/cards/delete":
            try:
                import battle_store
                res = battle_store.delete_run(str(payload.get("day") or ""), str(payload.get("id") or ""))
                self._json(200 if res.get("ok") else 400, res)
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        # ---- 给「已存在的某一场」补/换 card.png ----
        #   POST /api/battle/cards/png { day, id, pngBase64, summary? }
        #   用途：轻量战绩包只带 combat-log.json（体积 1/10），收端本地重新出图后写回。
        #   ★ 不新建目录、不改 meta 的日期字段 —— 只写 card.png + 合并统计字段。
        if path == "/api/battle/cards/png":
            try:
                import base64
                import battle_store

                day = str(payload.get("day") or "")
                rid = str(payload.get("id") or "")
                if not battle_store._RE_DAY.match(day) or not battle_store._RE_RUN.match(rid):
                    self._json(400, {"ok": False, "error": "day / id 不合法"})
                    return
                target = battle_store._root() / day / rid
                if not target.is_dir():
                    self._json(404, {"ok": False, "error": "这一场不存在"})
                    return

                b64 = payload.get("pngBase64")
                if not b64:
                    self._json(400, {"ok": False, "error": "缺 pngBase64"})
                    return
                if "," in b64[:64]:
                    b64 = b64.split(",", 1)[1]
                png = base64.b64decode(b64)
                if len(png) > 40 * 1024 * 1024:
                    self._json(400, {"ok": False, "error": "PNG 太大（>40MB）"})
                    return

                (target / "card.png").write_bytes(png)
                summary = payload.get("summary")
                if isinstance(summary, dict) and summary:
                    mp = target / "meta.json"
                    meta = {}
                    if mp.exists():
                        try:
                            meta = json.loads(mp.read_text(encoding="utf-8"))
                        except Exception:  # noqa: BLE001
                            meta = {}
                    if isinstance(meta, dict):
                        for k, v in summary.items():
                            meta[k] = v
                        mp.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
                self._json(200, {"ok": True, "dir": str(target), "bytes": len(png)})
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        # ---- 导入别人的战绩包（zip，base64 传过来）----
        #   POST /api/battle/pack/import  { zipBase64: "..." }
        #   或 { peek: true } 只查看不写盘。
        #   安全校验全在 battle_pack.py 里：只认 YYYY-MM-DD/<场次>/<三个白名单文件>，
        #   不信任包内任何路径，同名永不覆盖。
        if path == "/api/battle/pack/import":
            try:
                import base64
                import battle_pack

                b64 = payload.get("zipBase64")
                if not b64:
                    self._json(400, {"ok": False, "error": "缺 zipBase64"})
                    return
                if "," in b64[:64]:
                    b64 = b64.split(",", 1)[1]
                try:
                    data = base64.b64decode(b64)
                except Exception as e:  # noqa: BLE001
                    self._json(400, {"ok": False, "error": f"base64 解不开：{e}"})
                    return
                if len(data) > 200 * 1024 * 1024:
                    self._json(400, {"ok": False, "error": "包太大（>200MB）"})
                    return

                if payload.get("peek"):
                    self._json(200, battle_pack.peek_zip(data))
                else:
                    res = battle_pack.import_zip(data)
                    self._json(200 if res.get("ok") else 400, res)
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        if path == "/api/hadal/set":
            # 改期数：rmctl mod-hadal-entrance（改 gamesv 内存）→ 再写 CALENDAR.bin（防重启丢）
            try:
                import hadal
                new_edition = _locate.is_new_edition_value(SAVE_FORMAT)
                hadal_root = (Path(REMEILLE_RAW) if REMEILLE_RAW else
                              (hadal._legacy_root() if not new_edition else None))
                # ★ 2026-12-05：前端绝境行可以只送 `short`（54），由后端解析成 6905421。
                #   解析只用 hadal.adversity_options()（短号只在那 15 个候选里唯一）。
                short_in = str(payload.get("short") or "").strip()
                if short_in:
                    hit = hadal.resolve_zone_short(short_in, hadal_root)
                    if not hit:
                        opts = hadal.adversity_options(hadal_root)
                        # ★ 用户朋友原话「690522 690521 只有 52 是有用的」：
                        #   人很容易把普通那个（尾号 1）抄进来，这时直接告诉他该用哪个。
                        try:
                            hint = hadal.suggest_adversity_for(int(short_in), hadal_root)
                        except ValueError:
                            hint = None
                        extra = ""
                        if hint:
                            extra = (f"（{short_in} 是**普通**危局，同期的绝境是 "
                                     f"{hint['short']} = {hint['id']}）")
                        else:
                            # ★ 2026-12-06 订正：54/55/56「困难」期**不再需要特殊说明** ——
                            #   它们现在和别的绝境候选一样，直接配到客户端唯一读的那一格
                            #   （ent16）就能显示（见 hadal.adversity_options 的定论）。
                            pass
                        self._json(400, {
                            "ok": False,
                            "error": f"绝境里没有 {short_in} 这一期{extra}。"
                                     f"可选短号：{' / '.join(o['short'] for o in opts if o['short'])}",
                        })
                        return
                    # ★★★ 2026-12-06 **最终口径**：绝境一律写**客户端唯一读的那一格**
                    #   （ent16 / boss_challenge_adversity_1）。
                    #   实测依据：客户端绝境**只渲染 1 个**，读的就是 entrance_id=16 那一格；
                    #   ent17/18/19 那三项客户端压根不发请求，配什么都看不见。
                    #   ★ 而那一格**不校验 zone 自己的 entrance 归属**（用户实测：
                    #     给 7 个入口配不同名字，绝境那格显示的就是配给 ent16 的那个 zone）。
                    #   → 所以 54/55/56「困难」期（归属 ent17/18/19）**配到 ent16 也能显示**。
                    #   hit["index"] 现在已经是 primary（= ent16），两处口径一致。
                    index = int(payload.get("index") or hit["index"])
                    zone_id = int(hit["id"])
                    extra_indexes = []
                else:
                    index = int(payload.get("index"))
                    zone_id = int(payload.get("zoneId"))
                    # ★ 每个入口各写各的（客户端按 entrance 分组显示，别写全部 —— 见新端分支的注释）。
                    extra_indexes = []
                names = hadal.entrance_names(hadal_root)
                entrance = names.get(index)
                if not entrance:
                    self._json(400, {"ok": False, "error": f"没有 index={index} 这个入口"})
                    return
                # ★★ 2026-11-28 放宽（用户：「危局更新了，但我们没对应选项」，朋友要能自己填）：
                #   以前只认「本入口下的 zone」，而服务端 `modHadalZoneSchedule` 校验的是
                #   **两件事**：① entrance 是合法枚举 ② 这个 zone 在 ZoneInfoTemplateTb 里有层。
                #   **它根本不校验 zone 属于哪个 entrance**（gamesv/src/control/calendar.zig）。
                #   于是官服新一期出来、CNBeta 资源表还没跟上时，用户选不到也填不了。
                #   现在的口径和音擎那条一致：**表里有的 zone 就放行**，
                #   不属于本入口的只给软提醒（warnings），绝不拦。
                known = hadal.zone_known(zone_id, hadal_root)
                warnings: list[str] = []
                if known is None:
                    # 表里完全没有 → 服务端必定 Nak。这条仍然硬拦：
                    # 音擎那条放软是因为「我们可能只是旧了」，而这个能当场确定服务端会拒。
                    self._json(400, {
                        "ok": False,
                        "error": f"zone {zone_id} 在本机 ZoneInfoTemplateTb 里没有层，"
                                 f"服务端一定会拒绝（Nak: invalid_parameter）。"
                                 f"要么改资源表重新编译 remielle，要么换一个 id。",
                    })
                    return
                allowed = {z["id"] for z in hadal.zones_by_entrance(hadal_root).get(index, [])}
                # ★★ 2026-12-06：绝境**跨入口**配（困难期 6905421/6905521/6905621 写进 ent16）
                #   是**故意的、也是必须的** —— 客户端只读 ent16 那一格，且那格不校验归属。
                #   所以绝境这种情况**不给 warning**（旧文案说「客户端不认这个 zone」是错的）。
                _is_adv = str(entrance or "").startswith(getattr(hadal, "ADVERSITY_PREFIX", "boss_challenge_adversity"))
                if allowed and zone_id not in allowed and not _is_adv:
                    # ★ 别用 entrance_ids() 反查：那个函数只返回特例（free_training→901），
                    #   其余恒等入口不在里面，会全报「未知入口」（2026-11-28 踩到）。
                    others = hadal.entrance_names_for_zone(zone_id, hadal_root)
                    warnings.append(
                        f"zone {zone_id} 在表里存在（{known['layers']} 层），但不属于 {entrance}"
                        f"（它挂在 {'、'.join(others) or '未知入口'} 下）。"
                        f"服务端只校验「该 zone 有层」，所以大概率能改成功；"
                        f"如果进副本是空白，那是客户端不认这个 zone，不是服务端的问题。"
                    )

                # ★★ 2026-12-06 新端（cecilia）分流：没有 rmctl，改**运行时 cecilia.zon**。
                #   实测确证：cecilia 每次启动都重读 cwd 根下的 cecilia.zon（src/main.zig:184-190），
                #   所以「改文件 + 重启服务端」就能生效，**不用重编译**。
                #   （旧端仍然是 rmctl 改内存 + 写 CALENDAR.bin，下面 else 分支保持原样。）
                # 按当前选中的存档/服务端格式分流，不能跨端回退。
                if new_edition:
                    try:
                        # ★★ 只改**这一个入口**（2026-12-06 订正，见 hadal.adversity_options
                        #   的 docstring）：
                        #   客户端是**按 entrance 分组显示**的 —— 游戏里本来显示
                        #   「3 个普通 + 1 个木桩 + 1 个绝境」，把 3 个普通入口写成同一个 zone
                        #   就会**合并成 1 个**（用户实测）。所以绝不能「写全部入口」。
                        # ★ 传 save_dir：写盘目标要跟「服务端真实工作目录」走
                        #   （= 存档根 cecilia-storage 的上一层），不能假定是服务端根。
                        written = hadal.save_new_edition_zones(
                            {index: zone_id}, save_dir=SAVE_DIR_RAW or SAVE_DIR)
                    except Exception as e:  # noqa: BLE001
                        self._json(400, {"ok": False, "error": str(e)})
                        return
                    # ★ 配置是**启动时**读的 → 必须重启服务端才生效。
                    #   不自动重启：重启会踢掉在线角色，得让用户自己决定。
                    self._json(200, {
                        "ok": True,
                        "entrance": entrance,
                        "index": index,
                        "zoneId": zone_id,
                        "warnings": warnings,
                        "zoneKnown": known,
                        "edition": _locate.EDITION_NEW,
                        "persisted": written,
                        # ★ 前端据此提示「需要重启服务端」，而不是说「已生效」。
                        "needRestart": True,
                        "rmctl": {"ok": True, "note": "新端走 .zon 改写，不用 rmctl"},
                        "log": server_log_tail(20),
                    })
                    return

                rm = run_rmctl(["mod-hadal-entrance", entrance, str(zone_id)])
                persisted = None
                perr = None
                # ★ 只有 rmctl 真的成功才写 CALENDAR.bin。
                #   曾经无条件写：rmctl 失败（没编译 / 服务端没跑）时磁盘照样被改，
                #   于是「磁盘记录」和「内存实际值」脱钩——重启时这份假记录会去覆盖内存，
                #   表现成「明明没改成功，重启后却变了」。失败就一点都别动磁盘。
                if not rm.get("ok"):
                    perr = "rmctl 没成功，已跳过写 CALENDAR.bin（磁盘未改动）"
                else:
                    try:
                        # 3.5.2 原包在 ACK 前已经刷新磁盘，不能再用默认值覆盖它。
                        state = hadal.load_current(hadal_root) if _using_kaysan() else None
                        if state and state["disk"].get(index) == zone_id:
                            persisted = {"path": state["calendarPath"], "savedBy": "gamesv"}
                        else:
                            persisted = hadal.save_calendar({index: zone_id}, remielle=hadal_root)
                        if state and index not in known["entrances"] and _is_adv:
                            warnings.append("此期跨入口显示。请用工坊重启服务端；直接用原包重启可能重置这一期。")
                    except Exception as e:  # noqa: BLE001
                        perr = str(e)

                out = {
                    "ok": bool(rm.get("ok")),
                    "entrance": entrance,
                    "index": index,
                    "zoneId": zone_id,
                    "warnings": warnings,
                    "zoneKnown": known,
                    "rmctl": rm,
                    "persisted": persisted,
                    "persistError": perr,
                    "log": server_log_tail(20),
                }
                self._json(200 if rm.get("ok") else 502, out)
            except Exception as e:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(e)})
            return

        self._json(404, {"ok": False, "error": "unknown endpoint: " + path})


def _port_free(host: str, port: int) -> bool:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def bind_server(host: str, port: int, tries: int = 40):
    """从 port 开始顺延找空端口。返回 (httpd, 实际端口)。

    为什么顺延：本机常年跑着别的服务（实测 8765 被无关进程占着），
    要求用户「先去关掉别的服务」不合理。顺延后前端会自动跟随实际端口
    （同源打开时 index.html 用相对路径，见 API_PORT 那段）。
    """
    last: Exception | None = None
    for i in range(tries):
        p = port + i
        if p > 65535:
            break
        try:
            return ThreadingHTTPServer((host, p), Handler), p
        except OSError as e:
            last = e
            if i == 0:
                print(f"[i] 端口 {p} 被占用，自动顺延…")
            continue
    print(f"[!] {port}–{port + tries - 1} 都没空端口。请释放一个或改 config.json 的 port。\n    {last}")
    sys.exit(1)


def main() -> None:
    # 防重复启动：多个实例争抢同一端口会让部分静态请求（头像/资源）落到坏实例，
    # 表现为头像/资源偶发加载失败（200 但空响应）。禁止地址复用。
    ThreadingHTTPServer.allow_reuse_address = False
    # 加大监听队列（默认仅 5）：浏览器瞬间并发几十个静态请求时，超出队列的连接会被 OS 直接 RST（WinError 10054），
    # 表现为头像/资源偶发加载失败。加大到 256 彻底消除连接风暴。
    ThreadingHTTPServer.request_queue_size = 256

    # ★ 自动探测出来的路径**只在启动时固化一次**进 config.json（下次启动 0 秒）。
    #   不能放进 apply_paths()：那样 /api/paths/inspect（只读）和 /api/paths/set clear
    #   （用户主动清空）都会把路径又写回去 —— 逻辑上说不通，回归也会挂。
    try:
        _cfg_now = read_cfg_file()
        if REMEILLE_RAW and not str(_cfg_now.get("remielle") or "").strip():
            _remember_detected({"remielle": REMEILLE_RAW,
                                "game_root": GAME_ROOT_RAW,
                                "save_dir": SAVE_DIR_RAW})
    except Exception:  # noqa: BLE001
        pass

    httpd, actual = bind_server(HOST, PORT)
    url = f"http://{HOST}:{actual}/"
    # 把实际端口写回 config.json，让下次启动与前端回退地址都对得上。
    #
    # ★★ 2026-12-06：**端口是被 DISC_TOOL_PORT 显式指定时，绝不写回**。
    #   以前不分青红皂白就写：测试/沙箱都用 DISC_TOOL_PORT 挑一个临时端口起服务，
    #   跑一趟测试就把用户的 config.json 改成那个临时端口（实证：8781 → 8799）。
    #   症状是「工具下次启动跑到一个莫名其妙的端口上」，而且测试跑得越多漂得越远。
    #   现在只有「自己的端口是从 config 读来的」才允许把顺延后的实际端口记回去。
    #   （app.py 也是用 DISC_TOOL_PORT 指定端口起服务端的，它自己会读 config 跟随，
    #     不需要这里替它写。）
    if os.environ.get("DISC_TOOL_PORT"):
        pass
    else:
        try:
            cfg = dict(_cfg)
            if cfg.get("port") != actual:
                cfg["port"] = actual
                _cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass

    print(f"Disc tool: {url}")
    # 起服务时把三个路径摊开说清楚：以后用户报"拒绝访问"，先看这三行
    print(f"game_root: {GAME_ROOT_RAW or '(未找到)'}")
    print(f"remielle: {REMEILLE_RAW or '(未找到)'}")
    print(f"rmctl   : {RMCTL_RAW or '(未找到)'}")
    print(f"save_dir: {SAVE_DIR_RAW or '(未找到)'}")
    print(f"client  : {CLIENT_RAW or '(未找到)'}")
    if PATH_SOURCE:
        print(f"路径来源: {PATH_SOURCE}")
    for pb in PATH_PROBLEMS:
        print(f"[!] {pb}")
    print("路径不对？浏览器里点顶部状态徽章 →「路径设置」，可以手动指定（会写进 config.json，立即生效）")
    if not rmctl_ready():
        print(f"[!] {RMCTL_HINT}")
        print("    工具仍可用（导入/导出/编辑盘），只是删不了盘位规则里的 rmctl 动作。")
    if not save_dir_ready():
        print(f"[!] {SAVE_DIR_HINT}")
    # 谁来开窗口：默认自己开（start.bat / play.bat 直接跑 server.py 的场景）。
    # app.py 会用 DISC_TOOL_NO_BROWSER=1 起我们，避免"应用窗口 + 浏览器标签页"
    # 各弹一个 —— 那样看着像开了两个程序。
    if not os.environ.get("DISC_TOOL_NO_BROWSER"):
        try:
            import webbrowser

            webbrowser.open(url)
        except Exception:  # noqa: BLE001
            pass
    else:
        print("(DISC_TOOL_NO_BROWSER=1：不自动开浏览器，等 app.py 来开窗口)")
    httpd.serve_forever()


if __name__ == "__main__":
    main()
