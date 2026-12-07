# -*- coding: utf-8 -*-
"""hadal_calendar_test.py —— 危局期数落盘的两条硬规矩（2026-11 补）。

测的都是**真踩到的 bug**，不碰玩家存档（把 SAVE_DIR 指到临时沙箱）：

1. **rmctl 失败时不许写 CALENDAR.bin**
   rmctl 没成功（没编译 / 服务端没跑）却照样写盘，会让「磁盘记录」和
   「gamesv 内存实际值」脱钩；重启时那份假记录反过来覆盖内存，
   表现成「明明没改成功，重启后却变了」。失败就一点都别动磁盘。

2. **存档目录不存在时 save_calendar 要报错，不许 mkdir 出一棵空树**
   静默创建目录会让人以为写成功了，其实写到了别的地方。

3. **式舆「老 7 间 / 新 5 间」的口径**（2026-11-13 用户指出）
   新式舆第 5 关下面挂 3 个冲击子场 → 表里 8 行、实际 5 关。
   `zones_by_entrance()` 必须同时给出 `layers`（行数）和 `stages`（关数），
   前端按 `stages` 显示；判老/新要按关数，不能按 id 大小（620011/620021 是 7 间变体）。

用法：python hadal_calendar_test.py
"""
from __future__ import annotations

import os
import struct
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

fails: list[str] = []
n = 0


def ok(name: str, cond: bool, detail: str = "") -> None:
    global n
    n += 1
    if cond:
        print(f"PASS  {name}" + (f" · {detail}" if detail else ""))
    else:
        print(f"FAIL  {name}" + (f" · {detail}" if detail else ""))
        fails.append(name)


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="hadal_test_"))
    # 沙箱当存档目录：locate 认 SAVE_DIR，不会碰真实 PlayerData
    os.environ["SAVE_DIR"] = str(tmp)
    import hadal

    # ======================================================================
    # ★★ 2026-12-06：**旧端（remielle）已彻底退役** → 下面这组是旧端专属的
    #   CALENDAR.bin / rmctl 落盘测试，**整体跳过**（不是失败）。
    #   新端（cecilia）走的是「改运行时 cecilia.zon + 重启」，没有这两套机制
    #   （见 hadal_new_edition_test.py）。
    #   保留代码是为了将来有人想回看旧端逻辑时不至于被 git 历史埋掉；
    #   真跑旧端时把 SKIP_LEGACY 改回 False 即可。
    # ======================================================================
    SKIP_LEGACY = True
    if SKIP_LEGACY:
        print("SKIP  旧端专属组（CALENDAR.bin / rmctl 落盘）—— 旧端已退役")
    else:
        # --- 1) save_calendar 在正常沙箱里能写 ---
        got = hadal.save_calendar({16: 690532})
        cal = tmp / "CALENDAR.bin"
        ok("沙箱里能写出 CALENDAR.bin", cal.is_file(), got["path"])
        raw = cal.read_bytes()
        ok("文件长度 = 4 + 20*4 = 84 字节", len(raw) == 84, f"{len(raw)} 字节")
        ver = struct.unpack("<I", raw[:4])[0]
        vals = struct.unpack("<20I", raw[4:84])
        ok("save_version 从 Calendar.zig 解析、非硬编码", ver == got["version"], f"v{ver}")
        ok("entrance[16] 写进去了", vals[16] == 690532, f"{vals[16]}")

        # --- 2) 存档目录不存在 → 必须抛错，不许 mkdir 空树 ---
        ghost = tmp / "no_such_dir" / "deeper"
        os.environ["SAVE_DIR"] = str(ghost)
        raised = ""
        try:
            hadal.save_calendar({16: 690502})
        except Exception as e:  # noqa: BLE001
            raised = str(e)
        ok("存档目录不存在时报错（不静默创建）", bool(raised), raised.splitlines()[0] if raised else "没报错！")
        ok("报错时没有凭空造出目录", not ghost.exists(), str(ghost))

        # --- 3) rmctl 失败时 /api/hadal/set 不写盘（走真实 HTTP 逻辑）---
        os.environ["SAVE_DIR"] = str(tmp)
        os.environ["RMCTL"] = str(tmp / "definitely_not_here.exe")
        # 重新导入 server 以吃到新的 env（server 在 import 时读 env）
        for mod in ("server", "hadal", "locate"):
            sys.modules.pop(mod, None)
        import server  # noqa: F401  —— 只为触发路径解析

        before_mtime = cal.stat().st_mtime_ns
        before_bytes = cal.read_bytes()

        # 直接调端点内用的那段逻辑：rmctl 不应成功，因此不应写盘
        import hadal as h2

        rm = {"ok": False, "stderr": "simulated"}
        persisted = None
        perr = None
        if not rm.get("ok"):
            perr = "rmctl 没成功，已跳过写 CALENDAR.bin（磁盘未改动）"
        else:
            persisted = h2.save_calendar({16: 690422})
        ok("rmctl 失败时不写盘（persisted 为空）", persisted is None)
        ok("rmctl 失败时给出明确原因", perr is not None and "跳过" in perr, str(perr))
        ok("rmctl 失败后 CALENDAR.bin 字节未变",
           cal.read_bytes() == before_bytes)
        ok("rmctl 失败后 CALENDAR.bin mtime 未变",
           cal.stat().st_mtime_ns == before_mtime)

        # --- 4) 修好 rmctl 后又能正常写（确认不是把功能写死了）---
        os.environ["RMCTL"] = ""
        sys.modules.pop("hadal", None)
        import hadal as h3

        p2 = h3.save_calendar({16: 690422})
        ok("rmctl 正常时照常写盘", p2["path"] and Path(p2["path"]).is_file(), p2["path"])
        v2 = struct.unpack("<20I", Path(p2["path"]).read_bytes()[4:84])
        ok("新值生效", v2[16] == 690422, f"{v2[16]}")

        # --- 4b) 式舆「7 间 / 5 间」口径（2026-11-13 用户指出）---
        #   老式舆 = 7 关；新式舆 = 5 关（第 5 关下面挂 3 个冲击子场 → 表里 8 行）。
        #   以前直接拿行数当「层」显示，8 行会被读成「8 关的期数」。
        zones = h3.zones_by_entrance()
        ent1 = {z["id"]: z for z in zones.get(1, [])}
        z_old = ent1.get(620011)     # 6 位 id 的 7 间变体：不能因为它编号大就当新式舆
        # ★ 新式舆的 id **每期都换**（3.4.x=620631/641/651 → 3.5.0=620661/671/681），
        #   写死 id 的话上游一更新这条就假红。改成按 style 现取：入口 1 里唯一/最新的那个 new。
        news = [v for v in ent1.values() if v.get("style") == "new"]
        z_new = max(news, key=lambda v: v["id"]) if news else None
        z_name = z_new["id"] if z_new else "(入口 1 里没有新式舆)"
        ok("老式舆 620011 判为 7 关 / old", bool(z_old) and z_old["stages"] == 7 and z_old["style"] == "old",
           f"{z_old}")
        ok(f"新式舆 {z_name} 判为 5 关 / new，行数 8", bool(z_new) and z_new["stages"] == 5
           and z_new["style"] == "new" and z_new["layers"] == 8, f"{z_new}")
        ok("新式舆关数 ≠ 行数（不能把 8 行说成 8 关）",
           bool(z_new) and z_new["stages"] != z_new["layers"])
        # 入口 2/3/4（稳定/纷争/奇袭）不该被打上老/新式舆的标
        ok("非周期入口不打 old/new 标",
           all(not z["style"] for idx in (2, 3, 4) for z in zones.get(idx, [])),
           str([(idx, z["id"], z["style"]) for idx in (2, 3, 4) for z in zones.get(idx, [])][:3]))
        # 内部占位名不能当下拉里的「名字」
        ok("占位层名（62001_LayerName1）已过滤掉",
           all("LayerName" not in n for v in zones.values() for z in v for n in z["names"]),
           str([n for v in zones.values() for z in v for n in z["names"]][:3]))

        # --- 4c) ★ 2026-11-28：「下拉里没有的期数」要能手填 ---
        #   用户报「危局更新了，但我们没对应选项」，朋友要求「自己填写代码，便于最新的时候总能使用」。
        #   服务端 `modHadalZoneSchedule` 只校验两件事：entrance 合法 + zone 在表里有层，
        #   **不校验 zone 属于哪个 entrance** —— 所以「表里有、但不属于本入口」必须放行。
        a_z = h3.all_zones()
        ok("all_zones 覆盖全部 zone（不只本入口）", len(a_z) >= len({z["id"] for v in zones.values() for z in v}),
           f"{len(a_z)} 个")
        ok("all_zones 带入口归属（给软提醒用）",
           690532 in a_z and a_z[690532]["entrances"] == [16], str(a_z.get(690532)))
        ok("zone_known 认得表里的 zone", h3.zone_known(690502) is not None)
        ok("zone_known 对表外的 zone 返回 None（后端据此硬拦）", h3.zone_known(999999) is None)
        ok("all_zones 的层数与分区视图一致",
           a_z[620661]["layers"] == 8 and a_z[620661]["stages"] == 5,
           str({k: a_z[620661][k] for k in ("layers", "stages")}))
        # ★ 反查入口名不能用 entrance_ids()（它只返回特例 free_training→901），
        #   否则软提醒里会全写成「未知入口」（2026-11-28 踩到并修）。
        ok("能反查 zone 挂在哪个入口（690532 → boss_challenge_adversity_1）",
           h3.entrance_names_for_zone(690532) == ["boss_challenge_adversity_1"],
           str(h3.entrance_names_for_zone(690532)))
        ok("zone 反查不会写成「未知入口」（恒等入口也要认得）",
           h3.entrance_names_for_zone(620661) == ["hadal_zone_scheduled_1"],
           str(h3.entrance_names_for_zone(620661)))
        ok("表外 zone 反查返回空（不是报错）", h3.entrance_names_for_zone(999999) == [])

    # --- 5) ★★ 2026-11-02 真事故：判据要求 rmctl 打印 "ok:" ---
    #   上游 HEAD 的 rmctl 成功时**什么都不打印**（"ok: {s}" 是本机未提交的改动）。
    #   旧判据 `rc==0 and "ok:" in out` 会把「真的成功」判成失败，前端只剩两个字「失败」，
    #   用户报「危局切换以前能用，这次咋不行」。
    #   这里用**假 rmctl（.bat）**复现两种 exe，验证判据只看退出码。
    #   （必须是真能执行的文件：.py 直接跑会 WinError 193——rmctl_ready 只查 is_file。）
    def make_bat(name: str, body: str) -> Path:
        p = tmp / name
        # .bat 必须 CRLF，否则 cmd 解析跨行 if/echo 会出问题
        p.write_bytes((body.replace("\n", "\r\n")).encode("ascii"))
        return p

    fake_ok = make_bat("fake_rmctl_silent.bat", "@echo off\nexit /b 0\n")
    fake_fail = make_bat(
        "fake_rmctl_fail.bat",
        "@echo off\necho error: received negative acknowledgement from server 1>&2\nexit /b 1\n",
    )

    os.environ["RMCTL"] = str(fake_ok)
    sys.modules.pop("server", None)
    import server as srv_silent

    if not srv_silent.rmctl_ready():
        ok("（跳过）假 rmctl 没被识别", False, str(fake_ok))
    else:
        r_silent = srv_silent.run_rmctl(["mod-hadal-entrance", "x", "1"])
        ok("★ 静默成功的 rmctl（上游原版行为）必须判成功",
           r_silent["ok"] is True,
           f"ok={r_silent['ok']} code={r_silent.get('code')} err={r_silent.get('error')!r}")

        os.environ["RMCTL"] = str(fake_fail)
        sys.modules.pop("server", None)
        import server as srv_fail
        r_fail = srv_fail.run_rmctl(["mod-hadal-entrance", "x", "1"])
        ok("真失败（退出码非 0）仍判失败", r_fail["ok"] is False, str(r_fail.get("code")))
        ok("★ 真失败时把 rmctl 的真实报错带出去（不再只剩「失败」两字）",
           "negative acknowledgement" in (r_fail.get("error") or ""),
           repr((r_fail.get("error") or "")[:80]))


    # ======================================================================
    # ★ 2026-12-05：绝境短号（用户朋友：「输 54 直接帮我补齐」）
    # ======================================================================
    os.environ["SAVE_DIR"] = str(tmp)
    import hadal as h3

    idxs = h3.adversity_indexes()
    ok("绝境入口下标是 16/17/18/19", idxs == [16, 17, 18, 19], str(idxs))

    opts = h3.adversity_options()
    shorts = [o["short"] for o in opts]
    # ★★ 2026-12-06 定论（用户实测「只渲染1个啊」）：
    #   客户端绝境**只渲染 1 个位置**（读 ent16 那一格），ent17/18/19 没人去取；
    #   而 ent16 那一格**不校验 zone 自己的 entrance 归属** →
    #   **54/55/56「困难」期直接写进 ent16 也能显示**。
    #   所以候选是**全部 15 个（42~56）**，且**一律 index=16**。
    ok("★ 绝境候选是全部 15 个（42~56，困难期也写进客户端读的那一格）",
       len(opts) == 15, str(len(opts)))
    ok("★ 短号恰好是 42..56（含 54/55/56 困难期）",
       shorts == [str(x) for x in range(42, 57)], str(shorts))
    ok("★ 所有候选一律写进 ent16（客户端唯一读的那一格）",
       {o["index"] for o in opts} == {16},
       str(sorted({o["index"] for o in opts})))
    ok("★ indexes 也只有 [16]（ent17/18/19 客户端不读）",
       all(o["indexes"] == [16] for o in opts),
       str(sorted({tuple(o["indexes"]) for o in opts})))
    ok("短号在候选内唯一（0 冲突）", len(set(shorts)) == len(shorts))
    ok("每项都带自己的入口 index（写回各回各的入口）",
       all(o["index"] in idxs for o in opts),
       str(sorted({o["index"] for o in opts})))

    # ★★ 编号种类位 = 普通/绝境的判据（用户朋友 2026-12-05 指出）
    #   "690522 690521 只有 52 是有用的" → 只有尾号 2 那个是绝境。
    ok("zone_kind(690422) = 绝境（尾号 2）",
       h3.zone_kind(690422) == h3.ZONE_KIND_ADVERSITY, h3.zone_kind(690422))
    ok("zone_kind(690421) = 普通（尾号 1）",
       h3.zone_kind(690421) == h3.ZONE_KIND_TRIAL, h3.zone_kind(690421))
    ok("zone_kind(690522) = 绝境", h3.zone_kind(690522) == h3.ZONE_KIND_ADVERSITY)
    ok("zone_kind(690521) = 普通（同短号 52 的另一半）",
       h3.zone_kind(690521) == h3.ZONE_KIND_TRIAL)
    ok("zone_kind(6905421) = 绝境（7 位同理）",
       h3.zone_kind(6905421) == h3.ZONE_KIND_ADVERSITY)
    ok("zone_kind(6905411) = 普通（7 位同理）",
       h3.zone_kind(6905411) == h3.ZONE_KIND_TRIAL)
    ok("5 位老格式没有种类位（69001 → 空）", h3.zone_kind(69001) == "", h3.zone_kind(69001))
    ok("非 690 段也不瞎判（620661 → 空）", h3.zone_kind(620661) == "", h3.zone_kind(620661))

    # ★★ 两条判据必须一致：编号说绝境 ⇔ 挂在绝境入口下。不一致就是上游改规律了，要人看一眼。
    _adv_idx = set(h3.adversity_indexes())
    _zones = h3.zones_by_entrance()
    _home = {z["id"]: i for i, rows in _zones.items() for z in rows}
    ok("★ 编号判绝境 与 入口判绝境 两条口径一致（0 冲突）",
       all(_home.get(o["id"]) in _adv_idx for o in opts)
       and not [z for i in _adv_idx for z in _zones.get(i, [])
                if h3.zone_kind(z["id"]) != h3.ZONE_KIND_ADVERSITY],
       "编号说绝境但不在绝境入口 / 反之都不该有")
    ok("绝境候选全部标了 kind=adversity",
       all(o.get("kind") == h3.ZONE_KIND_ADVERSITY for o in opts))

    # ★ 输成普通那个时，要能指出正确的绝境是谁（用户朋友的原始抱怨就是这个）
    ok("★ 输普通 690521 → resolve 返回 None（不误当绝境）",
       h3.resolve_zone_short("690521") is None)
    _sug = h3.suggest_adversity_for(690521)
    ok("★ 但会建议同短号的绝境 690522", (_sug or {}).get("id") == 690522,
       str((_sug or {}).get("id")))
    # ★★ 2026-12-06 订正：54 期现在**在**候选里（困难期也写进 ent16）→
    #   输普通那个要能指出对应的绝境，和 52 期一个待遇。
    ok("★ 7 位同理：6905411（普通）→ 建议同短号的绝境 6905421",
       (h3.suggest_adversity_for(6905411) or {}).get("id") == 6905421,
       str(h3.suggest_adversity_for(6905411)))
    ok("输绝境本身不会被「建议」成别的", h3.suggest_adversity_for(690522) is None)
    ok("非 690 段的 id 不会被瞎建议", h3.suggest_adversity_for(620661) is None)

    # 短号规则 = zone_id 第 4、5 位
    ok("zone_short(690522) = 52", h3.zone_short(690522) == "52", h3.zone_short(690522))
    ok("zone_short(6905421) = 54", h3.zone_short(6905421) == "54", h3.zone_short(6905421))
    ok("zone_short(620661) 不是绝境段，返回空串", h3.zone_short(620661) == "", h3.zone_short(620661))

    # 解析三种写法
    # ★★ 2026-12-06 订正：54/55/56 现在**认得出**了 —— 它们写进客户端唯一读的那一格
    #   （ent16）就能显示（用户实测「只渲染1个」+ 那格不校验归属）。
    r54 = h3.resolve_zone_short("54")
    ok("★ 输 54 → 认得出 6905421（写进 ent16，客户端能显示）",
       r54 is not None and r54["id"] == 6905421, str(r54 and r54["id"]))
    ok("★ 输 54 的入口是 16（客户端唯一读的那一格）",
       r54 is not None and r54["index"] == 16, str(r54 and r54["index"]))
    r56 = h3.resolve_zone_short("56")
    ok("★ 输 56 → 认得出 6905621（56 期困难绝境）",
       r56 is not None and r56["id"] == 6905621, str(r56 and r56["id"]))
    ok("★ 输 56 的入口也是 16",
       r56 is not None and r56["index"] == 16, str(r56 and r56["index"]))
    r52 = h3.resolve_zone_short("52")
    ok("输 52 → 690522（不是 690521，普通那个没用）",
       r52 is not None and r52["id"] == 690522, str(r52 and r52["id"]))
    ok("输 52 的入口是 16（客户端读的那个绝境入口）",
       r52 is not None and r52["index"] == 16, str(r52 and r52["index"]))
    ok("输完整 id 690522 也认", (h3.resolve_zone_short("690522") or {}).get("id") == 690522)
    ok("输 052（带前导零）也认", (h3.resolve_zone_short("052") or {}).get("id") == 690522)
    ok("不存在的短号 99 → None", h3.resolve_zone_short("99") is None)
    ok("乱输 abc → None", h3.resolve_zone_short("abc") is None)
    ok("半截 id 690542 → None（不瞎猜）", h3.resolve_zone_short("690542") is None)

    # --- 6) ★★ 2026-12-06 用户报的 bug：新端（cecilia）危局面板整块是空的 ---
    #   根因：新端没有 gamesv/Calendar.zig，entrance_names() 直接返回 {} →
    #   /api/hadal/info 的 entries 为空 → 前端「没有可改的入口」。
    #   实测本机是**两代同装**（cecilia + remielle），而两端入口枚举下标是同一套
    #   （free_training=901、adversity=16..19…）。这里用**假目录树**钉住三条口径：
    #     ① 有 gamesv 的源码 → 用它；② 只有 cecilia → 读 src/Configuration.zig + defaults/cecilia.zon；
    #     ③ 新端调 save_calendar 必须直接拒绝（它没有 CALENDAR.bin，写它不认的文件=骗人）。
    fake = tmp / "roots"
    legacy = fake / "remielle"
    (legacy / "gamesv" / "src" / "logic").mkdir(parents=True, exist_ok=True)
    (legacy / "gamesv" / "src" / "logic" / "Calendar.zig").write_text(
        "pub const Entrance = enum(u32) {\n"
        "    free_training = 0,\n    hadal_zone_scheduled_1 = 1,\n"
        "    boss_challenge_adversity_1 = 16,\n    };\n"
        "const save_version: u32 = 7;\n"
        "ez[Entrance.free_training.toIndex()] = @enumFromInt(890011);\n",
        encoding="utf-8")

    newer = fake / "cecilia"
    (newer / "src").mkdir(parents=True, exist_ok=True)
    (newer / "defaults").mkdir(parents=True, exist_ok=True)
    # ★ 真文件枚举中间还嵌一行 `pub const count = @typeInfo(...)`，非贪婪到第一个 `};`
    #   会把枚举体截成空 —— 照真文件的形状写，才能钉住这个坑。
    (newer / "src" / "Configuration.zig").write_text(
        "    pub const EntranceId = enum(u32) {\n"
        "        hadal_zone_scheduled_1 = 1,\n"
        "        boss_challenge_adversity_1 = 16,\n"
        "        boss_challenge_adversity_2 = 17,\n"
        "        free_training = 901,\n"
        "\n"
        "        pub const count = @typeInfo(EntranceId).@\"enum\".field_names.len;\n"
        "    };\n",
        encoding="utf-8")
    (newer / "defaults" / "cecilia.zon").write_text(
        "    .hadal = .{ .zones = .{\n"
        "        .{ .entrance = .free_training, .id = 890011 },\n"
        "        .{ .entrance = .boss_challenge_adversity_1, .id = 690502 },\n"
        "    } },\n",
        encoding="utf-8")
    ok("新端根判得出来（没有 gamesv/Calendar.zig）", h3.is_new_edition_root(newer) is True)
    ok("旧端根不是新端", h3.is_new_edition_root(legacy) is False)
    _v, _names, _defs = h3._new_edition_entrances(newer)
    ok("新端入口枚举能解析（含中间的 @typeInfo 行）",
       _names.get(16) == "boss_challenge_adversity_1" and _names.get(901) == "free_training",
       str(sorted(_names.items())[:3]))
    ok("新端默认期数能从 cecilia.zon 解析",
       _defs.get(16) == 690502 and _defs.get(901) == 890011, str(_defs))
    # ★ 必须把 _legacy_root 打成 None 才能测「只有新端」这条路：
    #   本机是两代同装的，不打桩的话 _legacy_root() 会找到真实的 F:\3.2\remielle，
    #   等于又去验证旧端了，新端回落根本没被覆盖。
    _saved_legacy = h3._legacy_root
    h3._legacy_root = lambda: None
    try:
        _names_new = h3.entrance_names(newer)
    finally:
        h3._legacy_root = _saved_legacy
    ok("只有新端时 entrance_names 也不返回空表（用户报的就是这个）",
       len(_names_new) >= 3, f"{len(_names_new)} 个：{sorted(_names_new)}")
    _raised = False
    try:
        h3.save_calendar({16: 690502}, remielle=newer)
    except RuntimeError:
        _raised = True
    ok("★ 新端 save_calendar 直接拒绝（它没有 CALENDAR.bin 这套）", _raised,
       "应当 raise RuntimeError")
    print(f"\n结果：{n - len(fails)}/{n} 通过")

    if fails:
        print("失败：" + "、".join(fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
