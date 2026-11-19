"""战绩包导出/导入回归（不碰真实存档：全部在临时目录里跑）

为什么必须测：这个功能会让**别人发来的 zip** 落进用户磁盘。如果路径校验有漏，
     一个 `../../` 就能写到任意位置 —— 所以「恶意包」那几条是硬要求，删掉等于开了口子。

跑：python battle_pack_test.py
"""
from __future__ import annotations

import io
import json
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import battle_pack  # noqa: E402
import battle_store  # noqa: E402

results: list[tuple[str, bool, str]] = []


def ok(name: str, cond: bool, extra: str = "") -> None:
    results.append((name, bool(cond), extra))


def make_meta(day: str = "2026-11-10", tag: str = "run_x") -> dict:
    return {"agentOrder": ["Sunbringer", "Roxy"], "totalDamage": 12345678,
            "savedAt": f"{day}T20:00:00", "day": day, "tag": tag}


def build_zip(entries: dict[str, bytes], manifest: dict | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        if manifest is not None:
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False))
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def main() -> int:
    tmp = tempfile.mkdtemp(prefix="bp_test_")
    old_root = battle_store._root
    battle_store._root = lambda: Path(tmp)  # type: ignore[assignment]
    try:
        # ---- 1) 导出：空库 ----
        blob, name = battle_pack.export_zip(None)
        peek = battle_pack.peek_zip(blob)
        ok("空库能导出（只有 manifest）", peek["ok"] and peek["runCount"] == 0)
        ok("导出文件名是中文 + 时间戳", name.startswith("战绩_") and name.endswith(".zip"), name)
        ok("manifest 标记类型/版本",
           peek["manifest"]["kind"] == battle_pack.MANIFEST_KIND
           and peek["manifest"]["version"] == battle_pack.MANIFEST_VERSION)

        # ---- 2) 造两场本地战绩，再导出 ----
        root = Path(tmp)
        run1 = root / "2026-11-10" / "20261110_200000_run_a"
        run1.mkdir(parents=True)
        (run1 / "meta.json").write_text(json.dumps(make_meta()), encoding="utf-8")
        (run1 / "combat-log.json").write_text('{"format":"combat-log/2"}', encoding="utf-8")
        (run1 / "card.png").write_bytes(b"\x89PNG" + b"0" * 100)

        run2 = root / "2026-11-09" / "20261109_190000_run_b"
        run2.mkdir(parents=True)
        (run2 / "meta.json").write_text(json.dumps(make_meta("2026-11-09")), encoding="utf-8")

        blob, name = battle_pack.export_zip(None)
        peek = battle_pack.peek_zip(blob)
        ok("导出含 2 场 / 2 天", peek["runCount"] == 2 and len(peek["days"]) == 2, str(peek["days"]))
        ok("导出含 png + combat-log", peek["totalBytes"] > 100)

        blob_noraw, _ = battle_pack.export_zip(None, include_raw=False)
        ok("include_raw=False 时不带 combat-log",
           b"combat-log.json" not in blob_noraw)

        blob_day, _ = battle_pack.export_zip(["2026-11-09"])
        peek_day = battle_pack.peek_zip(blob_day)
        ok("按天筛选只导那一天",
           list(peek_day["days"]) == ["2026-11-09"], str(peek_day["days"]))

        # ---- 3) 往返：导出 → 清空 → 导入 ----
        shutil.rmtree(root)
        root.mkdir()
        res = battle_pack.import_zip(blob)
        ok("导入成功", res.get("ok") and res["runs"] == 2, str(res)[:120])
        ok("保留原始日期目录（不是导入当天的日期）",
           (root / "2026-11-10" / "20261110_200000_run_a").is_dir()
           and (root / "2026-11-09" / "20261109_190000_run_b").is_dir())
        ok("png 字节完好",
           (root / "2026-11-10" / "20261110_200000_run_a" / "card.png").read_bytes().startswith(b"\x89PNG"))
        meta_after = json.loads((root / "2026-11-10" / "20261110_200000_run_a" / "meta.json")
                                .read_text(encoding="utf-8"))
        ok("meta 补了 importedFrom 标记", meta_after.get("importedFrom") == "zip")
        ok("meta 原有字段没丢",
           meta_after.get("agentOrder") == ["Sunbringer", "Roxy"]
           and meta_after.get("totalDamage") == 12345678)

        # ---- 4) ★ 永不覆盖：同名再导入一次 ----
        res2 = battle_pack.import_zip(blob)
        ok("重复导入不覆盖（自动加后缀）",
           (root / "2026-11-10" / "20261110_200000_run_a_2").is_dir(), str(res2)[:100])
        ok("原目录还在", (root / "2026-11-10" / "20261110_200000_run_a").is_dir())

        # ---- 5) ★★ 恶意包：路径穿越必须被拒 ----
        evil = build_zip({
            "../../evil.txt": b"pwned",
            "2026-11-10/../../evil2.txt": b"pwned",
            "/etc/passwd": b"pwned",
            "C:/Windows/evil3.txt": b"pwned",
            "2026-11-10/20261110_200000_run_ok/meta.json": b"{}",   # 这条合法
        })
        peek_evil = battle_pack.peek_zip(evil)
        ok("恶意包被识别出非法条目", peek_evil["skippedCount"] >= 4, str(peek_evil["skipped"][:4]))

        outside = Path(tmp).parent / "evil.txt"
        if outside.exists():
            outside.unlink()
        res3 = battle_pack.import_zip(evil)
        ok("恶意包只导入合法那条", res3.get("runs") == 1, str(res3)[:120])
        ok("没有文件被写到存档根之外", not outside.exists())

        # ---- 6) 非法文件名 / 深层目录 ----
        evil2 = build_zip({
            "2026-11-10/20261110_200000_run_x/passwd.txt": b"x",
            "2026-11-10/sub/deep/meta.json": b"{}",
            "not-a-date/20261110_200000_run_x/meta.json": b"{}",
            "2026-11-10/bad-run-name/meta.json": b"{}",
        })
        peek2 = battle_pack.peek_zip(evil2)
        ok("白名单外的文件名被拒", peek2["runCount"] == 0, str(peek2["days"]))

        # ---- 7) 不是 zip ----
        bad = battle_pack.peek_zip(b"not a zip at all")
        ok("非 zip 明确报错", bad["ok"] is False and "zip" in bad["error"].lower())
        bad2 = battle_pack.import_zip(b"not a zip at all")
        ok("非 zip 导入也不抛异常", bad2["ok"] is False)

        # ---- 8) 没有 manifest 的包也能导（别人手搓的）----
        nomani = build_zip({
            "2026-11-10/20261110_200000_run_n/meta.json": json.dumps(make_meta()).encode("utf-8"),
        })
        peek3 = battle_pack.peek_zip(nomani)
        ok("没有 manifest 也能认", peek3["ok"] and peek3["runCount"] == 1)
        ok("没有 manifest 时不报错", peek3["manifest"] is None)

        # ---- 9) 只在同一 run 下建一个目录（三个文件不重复建档）----
        shutil.rmtree(root)
        root.mkdir()
        one = build_zip({
            "2026-11-10/20261110_200000_run_z/meta.json": b'{"a":1}',
            "2026-11-10/20261110_200000_run_z/combat-log.json": b'{}',
            "2026-11-10/20261110_200000_run_z/card.png": b"\x89PNGx",
        })
        r9 = battle_pack.import_zip(one)
        dirs = list((root / "2026-11-10").iterdir())
        ok("同一场的三个文件写进同一个目录", r9["runs"] == 1 and len(dirs) == 1,
           f"runs={r9['runs']} dirs={[d.name for d in dirs]}")

        # ---- 10) 日期目录名严格校验（防 2026-13-99）----
        weird = build_zip({"2026-13-99/20261110_200000_run_x/meta.json": b"{}"})
        ok("非法日期被拒", battle_pack.peek_zip(weird)["runCount"] == 0)

        # ---- 11) ★ 轻量包：只带日志不带图 → 报告「缺图」让前端本地补 ----
        #   用户原话：「也可以用轻量的信息传递，我收到后直接本地解析也行」
        #   所以包里可以没有 card.png（体积降到 ~1/10），收端靠 regenRun 现算出图。
        shutil.rmtree(root)
        root.mkdir()
        light = build_zip({
            "2026-11-10/20261110_200000_run_l/meta.json": b'{"totalDamage":1}',
            "2026-11-10/20261110_200000_run_l/combat-log.json": b'{}',
        })
        rl = battle_pack.import_zip(light)
        ok("轻量包（无 png）能导入", rl.get("ok") and rl["runs"] == 1, str(rl)[:100])
        ok("轻量包会报告 needPng 供前端补图",
           rl.get("needPngCount") == 1
           and rl["needPng"][0].endswith("20261110_200000_run_l"), str(rl.get("needPng")))

        full = build_zip({
            "2026-11-10/20261110_210000_run_p/meta.json": b"{}",
            "2026-11-10/20261110_210000_run_p/card.png": b"\x89PNG",
        })
        rf = battle_pack.import_zip(full)
        ok("带图包不报 needPng", rf.get("needPngCount") == 0, str(rf.get("needPng")))

        # 轻量包的体积优势：用一段**接近真实**的日志（大量不重复的浮点/字符串）
        # 注意：不能用 "k0:0,k1:1..." 那种高重复文本 —— zip 能压到 1%，
        # 于是「有没有 png」的差别被淹没，断言会假失败（第一版就是这样）。
        import random
        random.seed(7)
        chunks = []
        for i in range(6000):
            chunks.append(
                '{"time_s":%.3f,"attacker":"Sunbringer","ability":"Skill_%d",'
                '"damage":%d,"daze":%.4f,"crit":%d,"elem":"%s"}'
                % (i * 0.03, random.randint(1000000, 1699999),
                   random.randint(1000, 9000000), random.random() * 100,
                   random.randint(0, 1), random.choice(["fire", "ice", "elec", "ether", "phys"]))
            )
        big_log = ("[" + ",".join(chunks) + "]").encode()
        light_big = build_zip({"2026-11-10/20261110_220000_run_big/combat-log.json": big_log})
        with_png = build_zip({
            "2026-11-10/20261110_220000_run_big/combat-log.json": big_log,
            "2026-11-10/20261110_220000_run_big/card.png": b"\x89PNG" + bytes(random.getrandbits(8) for _ in range(600 * 1024)),
        })
        ok("不带 png 的包明显更小（轻量传递的前提）",
           len(light_big) + 400 * 1024 < len(with_png),
           f"light={len(light_big) / 1024:.0f}KB withPng={len(with_png) / 1024:.0f}KB")

    finally:
        battle_store._root = old_root  # type: ignore[assignment]
        shutil.rmtree(tmp, ignore_errors=True)

    bad = 0
    for nm, cond, extra in results:
        print(("PASS  " if cond else "FAIL  ") + nm + (f" · {extra}" if extra else ""))
        if not cond:
            bad += 1
    print(f"\n{len(results) - bad}/{len(results)} 通过")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
