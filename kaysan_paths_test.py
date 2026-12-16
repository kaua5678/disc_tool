"""kaysanrooms 3.5.2: no game processes, ports or real configuration."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import launch
import locate


class PackagePaths(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.base = Path(td.name)
        self.pkg = self.base / "安装包" / "renamed"
        self.game = self.base / "游戏"
        self.game.mkdir()
        for exe in ("kaysan.exe", "cecilia-bootstrap.exe", "ZenlessZoneZeroBeta.exe"):
            (self.game / exe).touch()
        (self.game / "version_info").write_text("CNBetaWin3.5.2")
        self.save = self.pkg / "runtime/Persistent/LocalStorage"
        self.save.mkdir(parents=True)
        self.ctl = self.pkg / "bin/rmctl.exe"
        self.start = self.pkg / "scripts/Start-Services.ps1"
        for path in (self.ctl, self.start, self.pkg / "scripts/resource_hotfix_352.json",
                     self.pkg / "bin/remielle-gamesv.exe", self.save / "USD_666.bin"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        (self.pkg / "runtime/client-path.txt").write_text(str(self.game), encoding="utf-8-sig")
        self.cfg = {"remielle": str(self.pkg)}

    def test_root_and_pasted_subpaths(self):
        for p in (self.pkg, self.pkg / "runtime", self.save, self.save / "USD_666.bin",
                  self.ctl, self.ctl.parent, self.start, self.pkg / "bin/remielle-gamesv.exe"):
            with self.subTest(path=p):
                got = locate.locate_from(str(p))
                self.assertEqual(Path(got["remielle"]), self.pkg)
                self.assertEqual(Path(got["gameRoot"]), self.game)
                self.assertEqual(Path(got["saveDir"]), self.save)
                self.assertEqual(Path(got["rmctl"]), self.ctl)
                self.assertEqual(Path(got["client"]), self.game / "kaysan.exe")

    def test_scan_upstream(self):
        src = self.pkg / "server"
        (src / "gamesv").mkdir(parents=True)
        (src / "gamesv/config.zon").touch()
        self.assertEqual(Path(locate.locate_from(str(src))["remielle"]), self.pkg)
        rows = locate.scan([str(self.pkg)], depth=4)
        self.assertEqual([r["remielle"] for r in rows if r["remielle"]], [str(self.pkg)])
        self.assertEqual(rows[0]["gameRoot"], str(self.game))
        self.assertEqual(rows[0]["saveDir"], str(self.save))

    def test_package_launch(self):
        cfg = dict(self.cfg, client_exe="cecilia-bootstrap.exe")
        paths = locate.resolve_paths(cfg)
        self.assertEqual(paths["save_dir"], str(self.save))
        self.assertEqual(paths["rmctl"], str(self.ctl))
        self.assertEqual(launch.package_service_script(cfg), self.start)
        self.assertEqual(launch.find_client(self.game, cfg)[0], self.game / "kaysan.exe")
        (self.game / "kaysan.exe").unlink()
        self.assertIsNone(launch.find_client(self.game, cfg)[0])

    def test_renamed_folder_under_game(self):
        nested = self.game / "new checkout"
        (nested / "bin").mkdir(parents=True)
        (nested / "bin/remielle-gamesv.exe").touch()
        for path in (self.game, self.game / "kaysan.exe"):
            self.assertEqual(locate.locate_from(str(path))["remielle"], str(nested))
        cfg = {"service_script": str(self.start)}
        self.assertEqual(locate.resolve_paths(cfg)["remielle"], str(self.pkg))

    def test_before_build(self):
        fresh = self.base / "fresh"
        (fresh / "scripts").mkdir(parents=True)
        for name in ("Start-Services.ps1", "resource_hotfix_352.json"):
            (fresh / "scripts" / name).touch()
        got = locate.locate_from(str(fresh))
        self.assertEqual(got["remielle"], str(fresh))
        self.assertEqual(got["saveDir"], str(fresh / "runtime/Persistent/LocalStorage"))
        self.assertFalse(got["rmctl"])
        self.assertFalse((fresh / "runtime").exists())

    def test_active_package_wins_scan_and_old_config_does_not_change_edition(self):
        old = self.base / "cecilia"
        old.mkdir()
        (old / "cecilia.zon").touch()
        with patch.object(locate, "_drives", return_value=[old]), \
                patch.object(locate, "active_kaysan_root", return_value=self.pkg.resolve()), \
                patch.object(launch, "load_cfg", return_value={"cecilia": str(old)}):
            rows = locate.scan(depth=1)
            self.assertEqual(rows[0]["remielle"], str(self.pkg))
            self.assertTrue(rows[0]["running"])
            self.assertTrue(launch.server_running(self.pkg))
            self.assertEqual(launch.detect_edition(self.pkg), "legacy")
            self.assertEqual(locate.resolve_paths({})["save_dir"], str(self.save))

    def test_mirror_client_dir(self):
        import subprocess
        (self.pkg / "runtime/client-path.txt").unlink()
        (self.pkg / "runtime/services.json").write_text('[{"name":"mirror","pid":42}]')
        script = self.pkg / "scripts/client352_assets.py"
        command = f'python -B "{script}" --client "{self.game}" --port 18080'
        with patch.object(locate, "active_kaysan_root", return_value=self.pkg.resolve()), \
                patch.object(subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, command.encode("utf-8"))
            self.assertEqual(locate._mirror_game(self.pkg), self.game)
            run.return_value = subprocess.CompletedProcess([], 0, command.replace(str(script), "other.py").encode())
            self.assertIsNone(locate._mirror_game(self.pkg))

    def test_live_controls_and_restart(self):
        # Load a private server module so import-time config migration cannot touch a real config.
        import importlib.util
        import io
        import json
        import shutil
        import subprocess
        import remielle_patch
        import os
        env = patch.dict(os.environ, {"REMEILLE": str(self.pkg), "SAVE_DIR": str(self.save),
                                      "RMCTL": str(self.ctl), "GAME_ROOT": str(self.game)})
        env.start()
        self.addCleanup(env.stop)
        module = self.base / "server.py"
        shutil.copyfile(Path(__file__).with_name("server.py"), module)
        (self.base / "config.json").write_text(json.dumps(dict(self.cfg, launch_game=False)))
        spec = importlib.util.spec_from_file_location("isolated_server", module)
        srv = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(srv)
        self.assertEqual(srv.SAVE_DIR, self.save)
        self.assertTrue(srv.rmctl_ready())
        self.assertEqual(srv.RMCTL, self.ctl)
        cal = self.save / "CALENDAR.bin"

        def request(path, payload=None):
            handler = object.__new__(srv.Handler)
            handler.path = "/api/" + path
            raw = json.dumps(payload).encode()
            handler.headers = {"Content-Length": str(len(raw))}
            handler.rfile = io.BytesIO(raw)
            replies = []
            handler._json = lambda status, body: replies.append((status, body))
            if payload is None:
                handler.do_GET()
            else:
                handler.do_POST()
            return replies[0]

        with patch.object(locate, "active_kaysan_root", return_value=self.pkg.resolve()) as active, \
                patch.object(subprocess, "run") as cmd, \
                patch.object(remielle_patch, "restart_server", return_value={"ok": True}) as restart:
            status, info = request("hadal/info")
            self.assertEqual(status, 200, info)
            self.assertTrue(info["canSet"])
            self.assertEqual(Path(info["calendarPath"]), cal)
            self.assertIn("56", [z["short"] for z in info["adversity"]])
            self.assertTrue(any(e["index"] == 9 and e["options"] for e in info["entries"]))
            active.return_value = self.base / "other"
            status, bad = request("hadal/set", {"short": "56"})
            self.assertFalse(bad["ok"])
            cmd.assert_not_called()
            self.assertFalse(request("server/restart", {})[1]["ok"])
            restart.assert_not_called()
            self.assertFalse(cal.exists())
            active.return_value = self.pkg.resolve()
            cmd.return_value = subprocess.CompletedProcess([], 1, "", "NAK")
            self.assertFalse(request("hadal/set", {"short": "56"})[1]["ok"])
            self.assertFalse(cal.exists())
            cmd.return_value = subprocess.CompletedProcess([], 0, "", "")
            status, body = request("hadal/set", {"short": "56"})
            self.assertEqual(status, 200, body)
            self.assertTrue(body["persisted"], body)
            self.assertEqual(cmd.call_args.args[0], [str(self.ctl), "mod-hadal-entrance",
                                                   "boss_challenge_adversity_1", "6905621"])
            self.assertEqual(len(cal.read_bytes()), 84)
            self.assertEqual(int.from_bytes(cal.read_bytes()[68:72], "little"), 6905621)
            for route in ("server/restart", "hadal/restart"):
                cmd.reset_mock()
                status, body = request(route, {})
                self.assertEqual(status, 200, body)
                restart.assert_called_with(self.pkg, wait_s=90.0, game_root=self.game)
                self.assertEqual(cmd.call_args.args[0][-1], "6905621")
            status, body = request("hadal/set", {"index": 9, "zoneId": 690521})
            self.assertEqual(status, 200, body)
            self.assertEqual(int.from_bytes(cal.read_bytes()[40:44], "little"), 690521)
            self.assertEqual(int.from_bytes(cal.read_bytes()[68:72], "little"), 6905621)
            self.assertFalse((self.pkg / "Persistent").exists())

    def test_selected_root_wins(self):
        old = self.base / "cecilia"
        old.mkdir()
        (old / "cecilia.zon").touch()
        cfg = dict(remielle=str(old), service_script=str(self.start))
        self.assertIsNone(launch.package_service_script(cfg))
        with patch.object(locate, "active_kaysan_root", return_value=self.pkg):
            self.assertEqual(locate.find_remielle(), self.pkg)
            self.assertEqual(locate.find_remielle(extra=[str(old)]), old)
            self.assertEqual(locate.resolve_paths(cfg)["remielle"], str(old))


if __name__ == "__main__":
    unittest.main()
