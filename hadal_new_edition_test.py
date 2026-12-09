# -*- coding: utf-8 -*-
"""新端（cecilia）危局期数：改运行时 cecilia.zon 的回归测试。

## 为什么要有这个文件（2026-12-08）

以前 AGENTS.md 写「新端危局只能改 defaults/cecilia.zon 再重编译」，**这条是错的**：
cecilia 每次启动都会重读**工作目录根下**的 cecilia.zon（src/main.zig:184-190 的
conf.updateFromFileOrExit，默认路径就是 cwd 的 "cecilia.zon"）。
所以新端**能改危局，而且不用重编译** —— 改文件 + 重启服务端即可。

★ 本机实测证据（别再推翻）：
  ① 把 cwd 的 cecilia.zon 写成语法错误 → 服务端立刻报错退出（每次启动都重读）；
  ② 把 cwd 那份的 .tag 改成 CNBetaWin9.9.9 → 运行中的服务端
     /query_dispatch?version=BOGUS 立刻回 Supported version: CNBetaWin9.9.9（真的驱动行为）。

这个文件钉住：
  ① 写盘只改目标入口那一行，其余字节一个不动（.version.hotfix 冲掉 = 客户端重下几个 GB）；
  ② 改完的 .zon 仍然是合法 zon（真 cecilia.exe 读得进去）；
  ③ defaults/cecilia.zon（编译期默认值）**不写** —— 写了等于骗人说"生效了"；
  ④ 备份 / 原子写 / 值没变时不写盘。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import hadal  # noqa: E402

fails = []
n = 0


def ok(name, cond, detail=""):
    global n
    n += 1
    if cond:
        print("PASS  " + name)
    else:
        print("FAIL  " + name + " · " + str(detail))
        fails.append(name)


ZONES = (
    "        .{ .entrance = .free_training, .id = 890011 },\n"
    "        .{ .entrance = .hadal_zone_scheduled_1, .id = 620661 },\n"
    "        .{ .entrance = .boss_challenge_trial_1, .id = 6905411 },\n"
    "        .{ .entrance = .boss_challenge_adversity_1, .id = 690502 },\n"
    "        .{ .entrance = .boss_challenge_adversity_2, .id = 6905421 },\n"
)

CFG_ZIG = (
    "    pub const EntranceId = enum(u32) {\n"
    "        hadal_zone_scheduled_1 = 1,\n"
    "        boss_challenge_trial_1 = 9,\n"
    "        boss_challenge_adversity_1 = 16,\n"
    "        boss_challenge_adversity_2 = 17,\n"
    "        free_training = 901,\n"
    "\n"
    '        pub const count = @typeInfo(EntranceId).@"enum".field_names.len;\n'
    "    };\n"
)

# 运行时那份：根目录 cecilia.zon（带 .version.hotfix —— 客户端热更靠它，不能被冲掉）
# ★ 运行时那份 = **真 cecilia.zon 的结构**（.hotfix 里字段多，简化版会被真 exe 拒：
#   "error: cecilia.zon:3:74: error: expected field initializer"）。
#   用真文件当底料，测试才有意义（顺带验证「只改一行」在真文件上也成立）。
REAL_ZON = Path("F:/3.2/cecilia/cecilia.zon")

#   兜底（本机没真文件时用）：hotfix 三块齐全，字段和 Configuration.zig 对得上。
_HOTFIX = (
    '    .design_data = .{ .base_url = "https://example.invalid/d/", '
    '.data_revision = "21067791", .md5_files = "[]" },\n'
    '    .game_res = .{ .audio_revision = "21038323", .base_url = "https://example.invalid/g/", '
    '.branch = "beta_live", .md5_files = "[]", .res_revision = "21067791" },\n'
    '    .silence_data = .{ .base_url = "https://example.invalid/s/", '
    '.md5_files = "[]", .silence_revision = "21067791" },\n'
)

RUNTIME_ZON = (
    ".{\n"
    '    .version = .{ .tag = "CNBetaWin3.5.1", .hotfix = .{\n' + _HOTFIX + "    } },\n"
    "    .hadal = .{ .zones = .{\n" + ZONES + "    } },\n"
    "}\n"
)

DEFAULTS_ZON = (
    ".{\n"
    "    .hadal = .{ .zones = .{\n" + ZONES + "    } },\n"
    "}\n"
)


def fake_new_edition(base, with_runtime_zon=True):
    """造一个「新端」假目录树（src/Configuration.zig + defaults/ + 根目录 zon）。"""
    root = base / "cecilia"
    (root / "src").mkdir(parents=True, exist_ok=True)
    (root / "defaults").mkdir(parents=True, exist_ok=True)
    (root / "src" / "Configuration.zig").write_text(CFG_ZIG, encoding="utf-8")
    if with_runtime_zon:
        if REAL_ZON.is_file():
            # 用**真** cecilia.zon 当底料（.hotfix 字段多，简化版真 exe 读不进去）
            # ★ 但要把 .hadal 段换成夹具自己的（ZONES）—— 真文件里的值会被本机
            #   的调试改动带偏，测试就不确定了。
            real_text = REAL_ZON.read_text(encoding="utf-8")
            head, sep, tail = real_text.partition(".hadal = .{ .zones = .{")
            if sep:
                merged = head + sep + "\n" + ZONES + "    } },\n}\n"
                (root / "cecilia.zon").write_text(merged, encoding="utf-8")
            else:
                (root / "cecilia.zon").write_text(RUNTIME_ZON, encoding="utf-8")
        else:
            (root / "cecilia.zon").write_text(RUNTIME_ZON, encoding="utf-8")
    (root / "defaults" / "cecilia.zon").write_text(DEFAULTS_ZON, encoding="utf-8")
    return root


def main():
    tmp = Path(tempfile.mkdtemp(prefix="hadal_new_ed_"))
    # ★ 保险丝：测试模式下一律**拒绝写真机**的 cecilia.zon（见 hadal.save_new_edition_zones）。
    #   2026-12-06 真踩过：探针忘了传 remielle=沙箱根 → 真机配置被改坏
    #   （trial_1 变成 690421、adversity_1 写成三行重复）。
    os.environ["DISC_TOOL_SANDBOX"] = "1"
    try:
        root = fake_new_edition(tmp)

        # ---------------------------------------------------- 1) 定位文件
        cfg = hadal.new_edition_config_path(root)
        ok("运行时配置认根目录的 cecilia.zon（不是 defaults/ 那份）",
           cfg is not None and cfg.parent == root and cfg.name == "cecilia.zon", str(cfg))
        ok("defaults/cecilia.zon 不是运行时配置（改了要重编译，不能写）",
           cfg is not None and "defaults" not in str(cfg), str(cfg))

        # ---------------------------------------------------- 2) 读当前值
        cur = hadal.new_edition_zones(root)
        ok("读到当前值：绝境1=690502、绝境2=6905421",
           cur.get(16) == 690502 and cur.get(17) == 6905421, str(cur))

        # ---------------------------------------------------- 3) 写盘
        before = (root / "cecilia.zon").read_text(encoding="utf-8")
        res = hadal.save_new_edition_zones({17: 6905521}, remielle=root)
        ok("写盘返回 ok", res.get("ok") is True, str(res))
        ok("写盘报告了改动（入口名 + from→to）",
           res.get("changes", {}).get("boss_challenge_adversity_2") ==
           {"from": 6905421, "to": 6905521, "index": 17}, str(res.get("changes")))
        after = (root / "cecilia.zon").read_text(encoding="utf-8")
        ok("改后值正确", hadal.new_edition_zones(root).get(17) == 6905521,
           str(hadal.new_edition_zones(root)))

        # ★ 核心：只改那一行，其余字节一个不动
        bl = before.splitlines()
        al = after.splitlines()
        diff_lines = [i for i in range(min(len(bl), len(al))) if bl[i] != al[i]]
        ok("行数不变", len(bl) == len(al), "%d -> %d" % (len(bl), len(al)))
        ok("★ 只改动了 1 行（.version.hotfix 一个字节都没动）",
           len(diff_lines) == 1, "改了 %d 行：%s" % (len(diff_lines), diff_lines))
        ok("改的是绝对值那一行（.id = 6905421 -> 6905521）",
           len(diff_lines) == 1 and ".id = 6905521" in al[diff_lines[0]]
           and ".id = 6905421" not in al[diff_lines[0]]
           and ".boss_challenge_adversity_2" in al[diff_lines[0]],
           "行%s = %s" % (diff_lines, al[diff_lines[0]] if diff_lines else ""))
        hotfix_before = [l for l in bl if "base_url" in l or "data_revision" in l]
        hotfix_after = [l for l in al if "base_url" in l or "data_revision" in l]
        ok(".version.hotfix 原样保留（冲掉=客户端重下几个GB）",
           hotfix_before == hotfix_after and len(hotfix_after) > 0,
           str(hotfix_after[:2]))
        ok("别的入口一个都没动",
           ".id = 690502" in after and ".id = 890011" in after
           and ".id = 620661" in after and ".id = 6905411" in after, "")

        # ---------------------------------------------------- 4) 备份
        bak = root / "cecilia.zon.bak"
        ok("备份文件存在", bak.is_file(), str(bak))
        ok("备份内容 = 改之前的原文",
           bak.is_file() and bak.read_text(encoding="utf-8") == before, "")

        # ---------------------------------------------------- 5) 值没变不写盘
        mt = (root / "cecilia.zon").stat().st_mtime_ns
        res2 = hadal.save_new_edition_zones({17: 6905521}, remielle=root)
        ok("值没变 -> 不写盘（noop）",
           res2.get("noop") is True
           and (root / "cecilia.zon").stat().st_mtime_ns == mt, str(res2))

        # ---------------------------------------------------- 6) 未知入口要报错
        raised = ""
        try:
            hadal.save_new_edition_zones({999: 123}, remielle=root)
        except RuntimeError as e:
            raised = str(e)
        ok("不认识的入口下标直接报错（不静默乱写）", "999" in raised, raised)

        # ---------------------------------------------------- 7) 只有 defaults/ 那份 -> 补一份根目录的再写
        #  ★★★ 2026-12-08 口径订正（朋友那台的**真实**报告）：
        #    根目录没有 cecilia.zon 时，服务端**不报错**，直接静默用编译期内嵌的
        #    defaults/cecilia.zon（main.zig:189 的 exit_if_not_found=false）。
        #    以前这里直接拒绝写 —— 用户看到的却是「改期数没反应」，两头对不上。
        #    现在：把 defaults 那份复制到根目录（= 服务端本来就在用的那套），再实地改一行。
        #    ★ 仍然**绝不写** defaults/cecilia.zon 本身。
        only_def = fake_new_edition(tmp / "b", with_runtime_zon=False)
        _def_before = (only_def / "defaults" / "cecilia.zon").read_text(encoding="utf-8")
        info7 = hadal.new_edition_config_info(only_def)
        ok("★ 识别出「根目录没有运行时配置、只有 defaults」并说明要补一份",
           info7.get("needsCreate") is True and info7.get("source") == "created",
           str({k: info7.get(k) for k in ("path", "source", "needsCreate")}))
        _w7 = hadal.save_new_edition_zones({16: 690532}, remielle=only_def)
        ok("★ 自动在根目录补出一份运行时 cecilia.zon（不再直接报错堵死用户）",
           (only_def / "cecilia.zon").is_file() and _w7.get("created") is True,
           str(_w7.get("created")) + " exists=" + str((only_def / "cecilia.zon").is_file()))
        ok("★ 补出来的那份确实带着新值（16 → 690532）",
           hadal.new_edition_zones(only_def).get(16) == 690532,
           str(hadal.new_edition_zones(only_def)))
        ok("★ defaults/cecilia.zon 一个字节都没动（编译期默认值不能写）",
           (only_def / "defaults" / "cecilia.zon").read_text(encoding="utf-8") == _def_before, "")
        ok("★ 补出来的那份不写 .bak（本来就没有上一版可回滚）",
           not (only_def / "cecilia.zon.bak").exists(), "")
        _empty_root = tmp / "b2"
        (_empty_root / "src").mkdir(parents=True, exist_ok=True)
        (_empty_root / "src" / "Configuration.zig").write_text(CFG_ZIG, encoding="utf-8")
        _raised_none = ""
        try:
            hadal.save_new_edition_zones({16: 690532}, remielle=_empty_root)
        except RuntimeError as e:
            _raised_none = str(e)
        ok("★ 连 defaults 都没有（安装不完整）时才报错，且说清放哪",
           "cecilia.zon" in _raised_none and "工作目录" in _raised_none, _raised_none)

        # ------------------------------------------- 7.6) 运行时配置的「真相」探测
        #  ★★★ 2026-12-08 朋友那台的真实报告（cecilia_zon_report.txt）：
        #     D:\zzz\zinni 根目录**没有** cecilia.zon，只有 defaults\cecilia.zon 和
        #     zig-out\bin\cecilia.zon。服务端从根启动 → 找不到 → **不报错**，
        #     直接用编译期内嵌的 defaults 值（main.zig:189 exit_if_not_found=false）。
        #     ⇒ 工具必须能说清「现在哪份在生效」，而不是只报「没找到文件」。
        _rt = tmp / "rundir"
        (_rt / "defaults").mkdir(parents=True, exist_ok=True)
        (_rt / "src").mkdir(parents=True, exist_ok=True)
        (_rt / "zig-out" / "bin").mkdir(parents=True, exist_ok=True)
        (_rt / "src" / "Configuration.zig").write_text(CFG_ZIG, encoding="utf-8")
        (_rt / "defaults" / "cecilia.zon").write_text(DEFAULTS_ZON, encoding="utf-8")
        (_rt / "zig-out" / "bin" / "cecilia.zon").write_text(RUNTIME_ZON, encoding="utf-8")
        _i = hadal.new_edition_config_info(_rt)
        ok("★ 没有存档线索时退回服务端根，并指认要创建的是根目录那份",
           _i.get("source") == "created" and _i.get("needsCreate") is True
           and Path(_i.get("path")) == _rt / "cecilia.zon", str(_i.get("path")))
        ok("★ 同时列出 zig-out/bin 里那份候选（标成不生效）",
           any(Path(c["path"]) == _rt / "zig-out" / "bin" / "cecilia.zon" and not c["effective"]
               for c in _i.get("candidates") or []), str(_i.get("candidates")))
        ok("★ 还没写盘时不会凭空造出根目录的 cecilia.zon（探测是只读的）",
           not (_rt / "cecilia.zon").exists(), "")
        _root_cfg = fake_new_edition(tmp / "c")
        _i2 = hadal.new_edition_config_info(_root_cfg)
        ok("★ 根目录本来就有那份时，source=rundir 且不需要创建",
           _i2.get("source") == "rundir" and _i2.get("needsCreate") is False
           and Path(_i2.get("path")) == _root_cfg / "cecilia.zon", str(_i2))

        # ★★★ 2026-12-08（第二版）：**服务端从 zig-out\bin 启动**（朋友那台的第二种情况）。
        #   存档根建在 cwd 下 → <root>\zig-out\bin\cecilia-storage\players
        #   ⇒ 工作目录是 zig-out\bin，生效的是**那份** zon，根目录那份改了没用。
        (_rt / "zig-out" / "bin" / "cecilia-storage" / "players").mkdir(parents=True, exist_ok=True)
        (_rt / "cecilia.zon").write_text(RUNTIME_ZON, encoding="utf-8")   # 根目录也有，但不生效
        _i3 = hadal.new_edition_config_info(
            _rt, save_dir=_rt / "zig-out" / "bin" / "cecilia-storage" / "players")
        ok("★ 存档根在 zig-out/bin 下 → 认定工作目录就是 zig-out/bin",
           Path(_i3.get("runDir") or "") == _rt / "zig-out" / "bin", str(_i3.get("runDir")))
        ok("★ 生效配置 = zig-out/bin/cecilia.zon（不是根目录那份！）",
           Path(_i3.get("path") or "") == _rt / "zig-out" / "bin" / "cecilia.zon",
           str(_i3.get("path")))
        ok("★ 根目录那份被标成「不生效」",
           any(Path(c["path"]) == _rt / "cecilia.zon" and not c["effective"]
               for c in _i3.get("candidates") or []), str(_i3.get("candidates")))
        # ★★★ 2026-12-09 口径变更（用户朋友要求「把两个地方的 zon 一起改，我老是错位看不出来」）：
        #   写盘照样以**工作目录那份**为准，但**其余候选副本一起同步**，并在 synced 里如实列出。
        #   这样用户不再需要判断哪份生效（也就不会因为两份内容不同而以为"错位了"）。
        #   ★ defaults/ 依然绝不写（编译期默认值）。
        _w3 = hadal.save_new_edition_zones(
            {16: 6905621}, remielle=_rt,
            save_dir=_rt / "zig-out" / "bin" / "cecilia-storage" / "players")
        ok("★ 写盘写进工作目录那份",
           ".id = 6905621" in (_rt / "zig-out" / "bin" / "cecilia.zon").read_text(encoding="utf-8"),
           str(_w3.get("path")))
        ok("★ 其它候选副本也同步（用户不用再猜哪份生效）",
           ".id = 6905621" in (_rt / "cecilia.zon").read_text(encoding="utf-8")
           and any(str(x.get("path")) == str(_rt / "cecilia.zon") and x.get("ok")
                   for x in _w3.get("synced") or []),
           str([(x.get("path"), x.get("ok")) for x in _w3.get("synced") or []]))
        ok("★ 同步时 defaults/cecilia.zon 依然不动（编译期默认值不能写）",
           ".id = 690502" in (_rt / "defaults" / "cecilia.zon").read_text(encoding="utf-8"), "")
        # ★ 沙箱根绝不能因为全局 server.SAVE_DIR 把目标带偏（2026-12-08 真踩到：
        #   测试改写了真机 cecilia.zon）。这里塞一个假全局，验证它**没被采用**。
        import server as _srv_mod
        _saved = getattr(_srv_mod, "SAVE_DIR", None)
        try:
            _srv_mod.SAVE_DIR = Path("F:/3.2/cecilia/cecilia-storage/players")
            _i4 = hadal.new_edition_config_info(_root_cfg)
        finally:
            if _saved is None:
                delattr(_srv_mod, "SAVE_DIR")
            else:
                _srv_mod.SAVE_DIR = _saved
        ok("★ 显式传沙箱根时**绝不**采用全局 SAVE_DIR（否则会写到真机）",
           Path(_i4.get("path")) == _root_cfg / "cecilia.zon", str(_i4.get("path")))

        # ---------------------------------------------------- 7.5) 短号口径
        #   ★★★ 2026-12-06 **一条规则**（用户原话「这个搜索只从 4 号位开始搜索不就行了」）：
        #     短号 = zone_id 的第 4、5 位，**不分长度**。
        #     以前按 5/6/7 位分三个分支，但三个分支产物完全一致
        #     （5 位时 s[3:] 和 s[3:5] 同结果）—— 实测 200 个 zone 0 差别。
        #   ★ 旧 docstring 说的「69001~69009 会全撞成 00」是**错的**：
        #     它们的第 4、5 位是 01..09，根本不撞。别再把这条错结论写回去。
        for _zid, _want in [(6905421, "54"), (69001, "01"), (69009, "09"),
                            (690041, "04"), (6905411, "54"), (690031, "03"),
                            (690270, "27"), (620661, "")]:
            ok("★ 短号 = 第 4、5 位（%s -> %r）" % (_zid, _want),
               hadal.zone_short_for_entry(_zid) == _want,
               repr(hadal.zone_short_for_entry(_zid)))
        # 两种入口口径必须是同一个实现（别名，不是各写一份）
        ok("★ zone_short_for_entry 就是 zone_short 的别名（一份实现）",
           all(hadal.zone_short_for_entry(z) == hadal.zone_short(z)
               for z in (69001, 690031, 6905411, 6905621, 890011)),
           "69001/690031/6905411/6905621/890011")
        ok("★ 不再按长度分分支（5/6/7 位同一规则）",
           hadal.zone_short(69001) == hadal.zone_short(69001)[:2]
           and hadal.zone_short(690041) == "04"
           and hadal.zone_short(6905411) == "54",
           "%r %r %r" % (hadal.zone_short(69001), hadal.zone_short(690041),
                         hadal.zone_short(6905411)))
        # ---------------------------------------------------- 7.6) 绝境候选一律写进客户端唯一读的那一格
        #   ★★ 2026-12-06 定论（用户实测「只渲染1个啊」）：
        #     客户端绝境**只渲染 1 个位置**（读 entrance_id=16 / adversity_1 那一格）；
        #     ent17/18/19 客户端**压根不发请求**，配什么都看不见。
        #     而 ent16 那一格**不校验 zone 自己的 entrance 归属**
        #     （用户实测：给 7 个入口配不同名字，绝境那格显示的就是配给 ent16 的那个）。
        #     ⇒ 54/55/56「困难」期（归属 ent17/18/19）**写进 ent16 也能显示**。
        #     ⇒ 写 ent17/18/19 纯属白费 —— 只写 ent16。
        # ★ 候选表来自**真机**的资源表（假根目录没有 assets/TemplateTb，读不到候选）。
        #   这里只读不写；写盘那一段用沙箱 root（下面）。
        _real_root = hadal._remielle_root()
        _opts = hadal.adversity_options(_real_root)
        _shorts = [o["short"] for o in _opts]
        ok("★ 绝境候选是全部 15 个（42~56，困难期也列）",
           len(_opts) == 15, str(len(_opts)))
        ok("★ 绝境短号覆盖 42..56",
           _shorts == [str(x) for x in range(42, 57)], str(_shorts))
        ok("★ 所有绝境候选的 index 都是 16（客户端唯一读的那一格）",
           {o["index"] for o in _opts} == {16},
           str(sorted({o["index"] for o in _opts})))
        ok("★ 所有绝境候选的 indexes 也只有 [16]",
           all(o["indexes"] == [16] for o in _opts),
           str(sorted({tuple(o["indexes"]) for o in _opts})))
        _r56 = hadal.resolve_zone_short("56", _real_root)
        ok("★ 短号 56 解析到 6905621 且入口是 16",
           _r56 is not None and _r56["id"] == 6905621 and _r56["index"] == 16,
           str(_r56))
        _r54 = hadal.resolve_zone_short("54", _real_root)
        ok("★ 短号 54 解析到 6905421 且入口是 16",
           _r54 is not None and _r54["id"] == 6905421 and _r54["index"] == 16,
           str(_r54))
        _txt_before = (root / "cecilia.zon").read_text(encoding="utf-8")
        # 真的写一次：只动 ent16 那一行，ent17/18/19 一个字节都不动
        #   ★★ 务必传 remielle=root（沙箱）—— 不传会写到**真机**的 cecilia.zon 上！
        _w = hadal.save_new_edition_zones({16: 6905621}, root)
        ok("★ 写 56 期成功（写到 ent16）",
           bool(_w.get("ok")), str(_w.get("changes")))
        _txt = (root / "cecilia.zon").read_text(encoding="utf-8")
        _adv1 = [l for l in _txt.splitlines() if "boss_challenge_adversity_1" in l]
        _adv2 = [l for l in _txt.splitlines() if "boss_challenge_adversity_2" in l]
        ok("★ ent16 那行现在指向 6905621",
           bool(_adv1) and "6905621" in _adv1[0], str(_adv1))
        # ★ ent17/18/19 一个都没动（只写客户端读的那一格）。
        #   注意：断言的是「**和写之前一样**」，不是某个固定值 ——
        #   前面那条用例把沙箱里的 ent17 改成了 6905521，固定值会误报。
        _before_adv = [l for l in _txt_before.splitlines()
                       if "boss_challenge_adversity_" in l and "adversity_1," not in l]
        _after_adv = [l for l in _txt.splitlines()
                      if "boss_challenge_adversity_" in l and "adversity_1," not in l]
        ok("★ ent17/18/19 一个都没动（只写客户端读的那一格）",
           _before_adv == _after_adv and len(_after_adv) >= 1,
           str(_before_adv) + " vs " + str(_after_adv))
        # 写回原值，别把测试状态留在文件里
        hadal.save_new_edition_zones({16: 690502}, root)
        _txt2 = (root / "cecilia.zon").read_text(encoding="utf-8")
        ok("★ 写回原值后文件复原",
           "boss_challenge_adversity_1, .id = 690502" in _txt2.replace(" ", " "),
           [l.strip() for l in _txt2.splitlines() if "adversity_1" in l])

        # ---------------------------------------------------- 7.7) 保险丝：沙箱模式拒绝写真机
        #   2026-12-06 真踩过：探针调 save_new_edition_zones() 忘了传 remielle=沙箱根 →
        #   **真机**的 cecilia.zon 被改坏（trial_1 变成 690421、adversity_1 写成三行重复，
        #   服务端会收到两条同 entrance_id 的记录）。
        #   → DISC_TOOL_SANDBOX=1 时，目标不在临时目录里就**直接报错**。
        _real_zone = Path("F:/3.2/cecilia/cecilia.zon")
        if _real_zone.is_file():
            _before_real = _real_zone.read_text(encoding="utf-8")
            _raised3 = ""
            try:
                hadal.save_new_edition_zones({16: 6905621})   # 不传 remielle → 真机
            except Exception as e:  # noqa: BLE001
                _raised3 = str(e)
            ok("★ 沙箱模式下拒绝写真机的 cecilia.zon",
               bool(_raised3) and "拒绝" in _raised3, _raised3.splitlines()[0] if _raised3 else "没拦！")
            ok("★ 真机配置一个字节都没变",
               _real_zone.read_text(encoding="utf-8") == _before_real, "")
        else:
            print("SKIP  真机 cecilia.zon 不在本机，跳过保险丝验证")

        # ---------------------------------------------------- 8) 改完的 zon 仍是合法 zon
        #   用真 cecilia.exe 验（语法错 = 服务端直接 fatal 退出）
        exe = Path("F:/3.2/cecilia/zig-out/bin/cecilia.exe")
        if exe.is_file():
            run_dir = tmp / "run"
            run_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(exe, run_dir / "cecilia.exe")
            shutil.copy2(root / "cecilia.zon", run_dir / "cecilia.zon")
            # ★ 用 Popen + 主动杀：服务端正常启动后会一直跑，
            #   subprocess.run 会等它退出 → 必然 timeout（那是"成功"不是"失败"）。
            #   语法错的话它会**立刻**退出（fatal），stderr 里有 error。
            # ★ 端口用**临时随机**端口（写死 22551/22552 会被别的进程占用 →
            #   服务端起不来 → 误判成「配置语法错」）。
            import socket as _sock
            def _free_port():
                s = _sock.socket()
                s.bind(("127.0.0.1", 0))
                p = s.getsockname()[1]
                s.close()
                return p
            _hp, _gp = _free_port(), _free_port()
            proc = subprocess.Popen(
                [str(run_dir / "cecilia.exe"), "serve",
                 f"--http-listen-address=127.0.0.1:{_hp}",
                 f"--gate-listen-address=127.0.0.1:{_gp}",
                 "--storage-path=" + str(run_dir / "storage")],
                cwd=str(run_dir), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            try:
                out, _ = proc.communicate(timeout=6)
                combined = out or ""
                exited_early = True
            except subprocess.TimeoutExpired:
                # 还在跑 = 读配置成功了（没 fatal）
                proc.kill()
                try:
                    out, _ = proc.communicate(timeout=5)
                except Exception:
                    out = ""
                combined = out or ""
                exited_early = False
            ok("★ 改完的 .zon 能被真 cecilia.exe 读进去（没语法错）",
               (not exited_early) and "gateway is listening" in combined
               and "error" not in combined.lower(),
               combined[:300])
        else:
            print("SKIP  真 cecilia.exe 不在本机，跳过启动验证")

        # ===== 第 14 组：同一入口多行（重复行）必须收敛，且读写口径一致 =====
        #  ★★ 2026-12-06 真 bug：配置里塞了 4 条 adversity_1 做实验时，
        #     写侧 pat.search 改**第一行**，读侧 out[idx]=... 取**最后一行**（last-wins）
        #     → 写完读回来还是旧值 → 界面显示「没变」→ 用户报「改了没用」。
        #     而且重复行白占 HadalEntranceList 的定长 14 额度（越界 = 内存损坏）。
        dup_root = Path(tmp) / "dup"
        shutil.copytree(root, dup_root, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("zig-out", "cecilia-storage", ".git"))
        dup_zon = dup_root / "cecilia.zon"
        dup_zon.write_text(
            ".hadal = .{ .zones = .{\n"
            "    .{ .entrance = .hadal_zone_scheduled_1, .id = 620661 },\n"
            "    .{ .entrance = .boss_challenge_trial_1, .id = 690421 },\n"
            "    .{ .entrance = .boss_challenge_adversity_1, .id = 690512 },\n"
            "    .{ .entrance = .boss_challenge_adversity_1, .id = 690432 },\n"
            "    .{ .entrance = .boss_challenge_adversity_1, .id = 6905621 },\n"
            "    .{ .entrance = .boss_challenge_adversity_1, .id = 690502 },\n"
            "} },\n", encoding="utf-8")

        before = hadal.new_edition_zones(dup_root)
        ok("★ 重复行时读侧取**第一行**（不是最后一行）",
           before.get(16) == 690512, "读到 %r" % (before.get(16),))

        wr = hadal.save_new_edition_zones({16: 6905621}, remielle=dup_root)
        ok("★ 写侧改的也是第一行 → 和读侧同口径",
           wr["changes"].get("boss_challenge_adversity_1", {}).get("from") == 690512,
           str(wr["changes"]))
        ok("★ 重复行被收敛（报告里去重计数 = 3）",
           wr.get("deduped", {}).get("boss_challenge_adversity_1") == 3,
           str(wr.get("deduped")))
        _after_txt = dup_zon.read_text(encoding="utf-8")
        _adv_lines = [l for l in _after_txt.splitlines() if "boss_challenge_adversity_1" in l]
        ok("★ 写完之后该入口只剩 1 行", len(_adv_lines) == 1,
           str(len(_adv_lines)) + " 行：" + str([l.strip() for l in _adv_lines]))
        ok("★ 写完读回来是**新值**（以前是旧值 = 用户看到的「改了没用」）",
           hadal.new_edition_zones(dup_root).get(16) == 6905621,
           repr(hadal.new_edition_zones(dup_root).get(16)))
        ok("★ 去重后没误伤别的入口",
           hadal.new_edition_zones(dup_root).get(9) == 690421
           and hadal.new_edition_zones(dup_root).get(1) == 620661,
           str(hadal.new_edition_zones(dup_root)))

        # 只有重复行、值没变时也要落盘（否则脏配置永远清不掉）
        _dup2 = Path(tmp) / "dup2"
        shutil.copytree(root, _dup2, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("zig-out", "cecilia-storage", ".git"))
        (_dup2 / "cecilia.zon").write_text(
            ".hadal = .{ .zones = .{\n"
            "    .{ .entrance = .boss_challenge_adversity_1, .id = 690502 },\n"
            "    .{ .entrance = .boss_challenge_adversity_1, .id = 690502 },\n"
            "} },\n", encoding="utf-8")
        _w2 = hadal.save_new_edition_zones({16: 690502}, remielle=_dup2)
        ok("★ 值没变但有重复行 → 也要落盘清掉（不是 noop）",
           not _w2.get("noop") and _w2.get("deduped", {}).get("boss_challenge_adversity_1") == 1,
           str(_w2.get("deduped")) + " noop=" + str(_w2.get("noop")))

    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n结果：%d/%d 通过" % (n - len(fails), n))
    if fails:
        print("失败：" + "、".join(fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
