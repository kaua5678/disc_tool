# -*- coding: utf-8 -*-
"""kaysan_hadal_test.py —— kaysanrooms 3.5.2 危局数据的隔离回归。

只读数据 + 临时目录，绝不碰真机 config / 真档 / 服务端 / rmctl / 端口：
  · 运行包（our-run）没有源码，靠 kaysan_hadal_352.json 提供真实 3.5.2 数据；
  · 显式根 load_current(pkg) / save_calendar(remielle=pkg) 必须从
    <pkg>/runtime/Persistent/LocalStorage 定位，不能读全局 config / SAVE_DIR；
  · ent16 唯一展示规则保持原样（绝境候选一律 index=16）；
  · CALENDAR.bin 的 save_version 是 0、20 槽 × u32 = 84 字节；
  · 磁盘值原样返回（不重算、不拒绝跨入口；重启后的重放由 server.py 负责）。

用法：python kaysan_hadal_test.py
"""
from __future__ import annotations

import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import hadal  # noqa: E402


UPSTREAM = Path(r"F:\zzz_upgrade\_reverse_engineering\_scratch\client-352\upstream-kaysan")


class KaysanHadalTest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory(prefix="kaysan_hadal_")
        self.addCleanup(td.cleanup)
        self.base = Path(td.name)
        self.pkg = self.base / "包" / "our-run"
        self.save = self.pkg / "runtime" / "Persistent" / "LocalStorage"
        self.save.mkdir(parents=True)
        (self.pkg / "bin").mkdir(parents=True)
        (self.pkg / "bin" / "remielle-gamesv.exe").write_bytes(b"MZ")
        (self.pkg / "scripts").mkdir(parents=True)
        (self.pkg / "scripts" / "Start-Services.ps1").write_text("# test", encoding="utf-8")
        (self.pkg / "scripts" / "resource_hotfix_352.json").write_text("{}", encoding="utf-8")
        self.decoy = self.base / "decoy"
        self.decoy.mkdir()
        self.decoy_cal = self.decoy / "CALENDAR.bin"
        self.decoy_cal.write_bytes(struct.pack("<I", 7) + struct.pack("<20I", *([999999] * 20)))

    # ------------------------------------------------------------------ 识别
    def test_package_detection(self):
        self.assertTrue(hadal._is_kaysan_root(self.pkg))
        fresh = self.base / "fresh"
        (fresh / "scripts").mkdir(parents=True)
        (fresh / "scripts" / "Start-Services.ps1").write_text("", encoding="utf-8")
        (fresh / "scripts" / "resource_hotfix_352.json").write_text("{}", encoding="utf-8")
        self.assertTrue(hadal._is_kaysan_root(fresh), "未编译上游包也要认出来")
        cecilia = self.base / "cecilia"
        cecilia.mkdir()
        (cecilia / "cecilia.zon").write_text("", encoding="utf-8")
        self.assertFalse(hadal._is_kaysan_root(cecilia))
        self.assertFalse(hadal.is_new_edition_root(self.pkg), "kaysan 是旧端，不是 cecilia")

    # ------------------------------------------------------------------ 静态数据
    def test_static_json_integrity(self):
        data = json.loads((ROOT / hadal.KAYSAN_DATA_NAME).read_text(encoding="utf-8"))
        self.assertEqual(data["client"], "CNBetaWin3.5.2")
        self.assertEqual(data["calendar"]["saveVersion"], 0)
        self.assertEqual(data["calendar"]["slotCount"], 20)
        self.assertEqual(len(data["calendar"]["entrances"]), 14)
        self.assertEqual(len(data["calendar"]["defaults"]), 14)
        self.assertEqual(len(data["calendar"]["rawDefaults"]), 14)
        self.assertEqual(data["source"]["server/assets/filecfg/ZoneInfoTemplateTb.zon"]["rows"], 599)
        self.assertEqual(data["source"]["server/assets/filecfg/ZoneInfoTemplateTb.zon"]["zones"], 200)
        rows = hadal._kaysan_zone_rows_from_json()
        self.assertEqual(len(rows), 599)
        self.assertEqual(len({r["id"] for r in rows}), 200)

    def test_entrance_table(self):
        names = hadal.entrance_names(self.pkg)
        self.assertEqual(len(names), 14)
        self.assertEqual(names[0], "free_training")
        self.assertEqual(names[9], "boss_challenge_trial_1")
        self.assertEqual(names[16], "boss_challenge_adversity_1")
        self.assertEqual(names[19], "boss_challenge_adversity_4")
        self.assertNotIn(12, names)
        self.assertNotIn(15, names)
        ids = hadal.entrance_ids(self.pkg)
        self.assertEqual(ids["free_training"], 901)
        self.assertEqual(ids["boss_challenge_adversity_1"], 16)

    def test_zone_table_352(self):
        zones = hadal.zones_by_entrance(self.pkg)
        self.assertEqual(len(zones.get(9, [])), 56)
        self.assertEqual(len(zones.get(10, [])), 2)
        self.assertEqual(len(zones.get(11, [])), 2)
        self.assertEqual(len(zones.get(12, [])), 1)
        self.assertEqual(len(zones.get(21, [])), 1)
        ent9 = {z["id"] for z in zones[9]}
        self.assertIn(6905411, ent9)
        self.assertIn(6905711, {z["id"] for z in zones[21]})
        self.assertEqual(len(zones.get(16, [])), 12)
        self.assertEqual([z["id"] for z in zones[17]], [6905421])
        self.assertEqual([z["id"] for z in zones[18]], [6905521])
        self.assertEqual([z["id"] for z in zones[19]], [6905621])
        known = hadal.zone_known(6905711, self.pkg)
        self.assertIsNotNone(known)
        self.assertEqual(known["entrances"], [21])

    def test_reconcile_warning_and_entrance21(self):
        names = hadal.entrance_names(self.pkg)
        self.assertNotIn(21, names)
        self.assertIn(6905711, {z["id"] for z in hadal.zones_by_entrance(self.pkg)[21]})
        orphan = [z for z in hadal.zones_without_entrance(self.pkg) if z["id"] == 6905711]
        self.assertEqual(len(orphan), 1)
        self.assertEqual(orphan[0]["layers"], 3)
        warnings = hadal.reconcile_warnings(self.pkg)
        self.assertEqual(warnings["9"]["6904811"], 6905411)
        self.assertEqual(warnings["9"]["6905511"], 6905411)
        self.assertEqual(warnings["9"]["6905421"], 6905411)
        # ★ y160：按 Calendar.zig:8-31 逐 previous zone 重算后的回归断言。
        #   620011 在 entrance 16 没有同 zoneFamily/同 decimalDigits 的候选 → 规则是
        #   replacement=0（无替换），以前错误地给了 defaults[16]=690502。
        self.assertNotIn("620011", warnings.get("16", {}))
        self.assertEqual(warnings["16"]["690031"], 690532)
        self.assertEqual(warnings["9"]["6905711"], 6905411)

    def test_live_hadal_log_info_uses_configured_root_without_argument(self):
        runtime = self.pkg / "runtime"
        capture = runtime / "logs" / "battlestats" / "sample_10"
        capture.mkdir(parents=True)
        body = bytes.fromhex("10fe6428c0d9a50330d2c7f4204206970bd30b870d")
        (capture / "body.pb").write_bytes(body)
        (runtime / "game-test.err.log").write_text(
            "[warning] calendar entrance 9: unavailable zone 6904811 -> 6905411\n"
            "[info] battle capture StartHadalZoneBattleCsReq cmd=8746 bytes=21: logs/battlestats/sample_10\n",
            encoding="utf-8",
        )
        with patch.object(hadal, "_remielle_root", return_value=self.pkg):
            got = hadal.live_hadal_log_info()
        self.assertEqual(got["reconcile"][0]["toZone"], 6905411)
        self.assertEqual(got["captures"][0]["zoneId"], 6905411)
        self.assertTrue(got["captures"][0]["decoded"])

    def test_live_log_parser(self):
        text = "[warning] calendar entrance 9: unavailable zone 6904811 -> 6905411\n[info] battle capture StartHadalZoneBattleCsReq cmd=8746 bytes=21: logs/battlestats/sample"
        got = hadal.parse_live_hadal_log(text)
        self.assertEqual(got["reconcile"][0]["toZone"], 6905411)
        fixture = bytes.fromhex("10fe6428c0d9a50330d2c7f4204206970bd30b870d")
        self.assertEqual(hadal.decode_hadal_battle_body(fixture), {"zoneId":6905411, "layerIndex":1, "layerItemId":69015401})
        decoded, encoding, density = hadal.decode_runtime_log(bytes([255, 254]) + "zone".encode("utf-16-le"))
        self.assertEqual((decoded, encoding), ("zone", "utf-16-le"))
        self.assertGreater(density, 0)
        decoded_be, encoding_be, _ = hadal.decode_runtime_log(bytes([254, 255]) + "zone".encode("utf-16-be"))
        self.assertEqual((decoded_be, encoding_be), ("zone", "utf-16-be"))

    def test_chinese_boss_names(self):
        zones = hadal.zones_by_entrance(self.pkg)
        names = {z["id"]: z["names"] for rows in zones.values() for z in rows
                 if str(z["id"]).startswith("69")}
        self.assertEqual(names[6905411], ["「真理号」", "库萨里库", "基塔布鲁·滞变畸兽"])
        self.assertEqual(names[6905421], ["异构·以太异体·特里薇亚"])
        self.assertEqual(names[690512], ["异构·库萨里库"])
        self.assertEqual(names[6905621], ["复写体·猎血清道夫"])
        # 这四个早期占位没有怪物键，不按短号借用另一期的阵容。
        self.assertEqual({z for z, b in names.items() if not b}, {690031, 690041, 690051, 690061})
        for zid, bosses in names.items():
            for boss in bosses:
                self.assertRegex(boss, "[一-龥]", str(zid))

    def test_short_numbers_352(self):
        self.assertEqual(hadal.zone_short(6905711), "57")
        self.assertEqual(hadal.zone_short(6905411), "54")
        self.assertEqual(hadal.zone_short(6905421), "54")
        self.assertEqual(hadal.zone_short(690041), "04")
        self.assertEqual(hadal.zone_short(690061), "06")
        self.assertEqual(hadal.zone_kind(6905711), hadal.ZONE_KIND_TRIAL)
        self.assertEqual(hadal.zone_kind(6905421), hadal.ZONE_KIND_ADVERSITY)
        opts = hadal.adversity_options(self.pkg)
        self.assertEqual([o["short"] for o in opts], [str(i) for i in range(42, 57)])
        # 客户端绝境只有 ent16 这一个展示位置。
        self.assertEqual({o["index"] for o in opts}, {16})
        self.assertTrue(all(o["indexes"] == [16] for o in opts))
        r54 = hadal.resolve_zone_short("54", self.pkg)
        self.assertEqual((r54["id"], r54["index"]), (6905421, 16))
        r56 = hadal.resolve_zone_short("56", self.pkg)
        self.assertEqual((r56["id"], r56["index"]), (6905621, 16))
        self.assertEqual((hadal.suggest_adversity_for(6905411, self.pkg) or {}).get("id"), 6905421)

    # ------------------------------------------------------------------ 日历
    def test_load_current_explicit_root_ignores_global(self):
        with patch.dict(os.environ, {"SAVE_DIR": str(self.decoy), "REMEILLE": ""}, clear=False):
            st = hadal.load_current(self.pkg)
        self.assertEqual(st["version"], 0)
        self.assertEqual(Path(st["calendarPath"]), self.save / "CALENDAR.bin")
        self.assertFalse(st["calendarExists"])
        self.assertFalse(st["diskOk"])
        # JSON 里存的是上游首次 reconcileWithTemplates 后的真实默认值
        self.assertEqual(st["defaults"][9], 6905411)
        self.assertEqual(st["defaults"][10], 6905511)
        self.assertEqual(st["defaults"][11], 6905611)
        self.assertEqual(st["defaults"][16], 690502)
        self.assertEqual(st["defaults"][17], 6905421)
        self.assertEqual(st["defaults"][18], 6905521)
        self.assertEqual(st["defaults"][19], 6905621)
        self.assertEqual(st["defaults"][1], 620661)
        self.assertEqual(st["defaults"][13], 620671)
        self.assertEqual(st["defaults"][14], 620681)

    def test_load_current_reads_disk_verbatim(self):
        # 写一个「跨入口」的 disk 值：工具必须原样显示，不重算、不拒绝（server.py 负责重放）。
        raw = bytearray(struct.pack("<I", 0) + struct.pack("<20I", *([0] * 20)))
        struct.pack_into("<I", raw, 4 + 16 * 4, 6905421)
        (self.save / "CALENDAR.bin").write_bytes(bytes(raw))
        with patch.dict(os.environ, {"SAVE_DIR": str(self.decoy)}, clear=False):
            st = hadal.load_current(self.pkg)
        self.assertTrue(st["diskOk"])
        self.assertEqual(st["disk"][16], 6905421)
        self.assertEqual(st["current"][16], 6905421)
        self.assertEqual(st["calendarPath"], str(self.save / "CALENDAR.bin"))

    def test_save_calendar_explicit_root(self):
        with patch.dict(os.environ, {"SAVE_DIR": str(self.decoy)}, clear=False):
            got = hadal.save_calendar({16: 690512}, remielle=self.pkg)
        cal = self.save / "CALENDAR.bin"
        self.assertTrue(cal.is_file(), got)
        self.assertEqual(Path(got["path"]), cal)
        self.assertEqual(got["version"], 0)
        self.assertEqual(got["count"], 20)
        self.assertEqual(len(cal.read_bytes()), 84)
        ver = struct.unpack("<I", cal.read_bytes()[:4])[0]
        vals = struct.unpack("<20I", cal.read_bytes()[4:84])
        self.assertEqual(ver, 0)
        self.assertEqual(vals[16], 690512)
        self.assertEqual(vals[9], 6905411)
        self.assertEqual(vals[17], 6905421)
        # 全局 SAVE_DIR 的假日历一字节都不能动
        self.assertEqual(self.decoy_cal.read_bytes(), struct.pack("<I", 7) + struct.pack("<20I", *([999999] * 20)))
        self.assertFalse((self.decoy / "CALENDAR.bin.bak").exists())

    def test_save_calendar_cross_entrance_is_written_as_given(self):
        # 不拒绝跨入口：写什么就落什么盘（重启后的真实跨入口快照由 server.py 重放）。
        got = hadal.save_calendar({16: 6905421}, remielle=self.pkg)
        vals = struct.unpack("<20I", Path(got["path"]).read_bytes()[4:84])
        self.assertEqual(vals[16], 6905421)

    def test_save_calendar_backup(self):
        hadal.save_calendar({16: 690512}, remielle=self.pkg)
        first = (self.save / "CALENDAR.bin").read_bytes()
        got = hadal.save_calendar({16: 690522}, remielle=self.pkg)
        self.assertTrue(got["backup"])
        self.assertEqual(Path(got["backup"]).read_bytes(), first)

    def test_save_calendar_no_mkdir(self):
        ghost = self.base / "ghost"
        (ghost / "bin").mkdir(parents=True)
        (ghost / "bin" / "remielle-gamesv.exe").write_bytes(b"MZ")
        with self.assertRaises(RuntimeError) as ctx:
            hadal.save_calendar({16: 690512}, remielle=ghost)
        self.assertIn("存档目录不存在", str(ctx.exception))
        self.assertFalse((ghost / "runtime").exists())

    # ------------------------------------------------------------------ 上游对照
    def test_matches_upstream_source_if_present(self):
        if not (UPSTREAM / "server" / "gamesv" / "src" / "logic" / "Calendar.zig").is_file():
            self.skipTest("upstream-kaysan 不在本机（打包环境正常）")
        rows_src = hadal._zone_rows(UPSTREAM)
        rows_json = hadal._zone_rows(self.pkg)
        self.assertEqual(len(rows_src), len(rows_json))
        key = lambda r: (r["id"], r["entranceId"], r["layerIndex"], r["name"])
        self.assertEqual([key(r) for r in rows_src], [key(r) for r in rows_json])
        self.assertEqual(hadal._parse_calendar_zig(UPSTREAM)[0], 0)
        self.assertEqual(hadal.entrance_names(UPSTREAM)[16], "boss_challenge_adversity_1")


if __name__ == "__main__":
    unittest.main(verbosity=2)
