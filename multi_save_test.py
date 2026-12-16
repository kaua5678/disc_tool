"""双端同 UID：通过本地 HTTP 验证读档、回写和只读保护，全部使用临时副本。"""
import json
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

import gear_io
import server


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        old = root / "runtime/Persistent/LocalStorage/USD_1.bin"
        new = root / "cecilia/zig-out/bin/cecilia-storage/players/1.bin"
        other = root / "cecilia/cecilia-storage/players/1.bin"
        backup = root / "backup/Persistent/LocalStorage/USD_1.bin"
        for path in (old, new, other, backup):
            path.parent.mkdir(parents=True, exist_ok=True)
            seed = "default_save.bin" if path.name == "1.bin" else "default_save_legacy.bin"
            path.write_bytes(Path(__file__).with_name(seed).read_bytes())
        before = {p: p.read_bytes() for p in (old, new, other, backup)}
        with patch.multiple(server, SAVE_DIR=old.parent, SAVE_DIR_RAW=str(old.parent),
                            SAVE_FORMAT="legacy", REMEILLE_RAW=str(root), GAME_ROOT_RAW="",
                            PATH_EXTRA={}, _cfg={"remielle": str(root / "backup")}), \
             patch.multiple(gear_io, SAVE_DIR=old.parent, SAVE_FORMAT="legacy"), \
             patch.object(server._locate, "load_cache", return_value=[]), \
             server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler) as http:
            thread = threading.Thread(target=http.serve_forever, daemon=True)
            thread.start()

            def api(route, body=None, expected=200):
                data = json.dumps(body).encode() if body else None
                try:
                    response = urlopen(f"http://127.0.0.1:{http.server_port}/api/" + route, data, timeout=10)
                except HTTPError as exc:
                    response = exc
                with response:
                    result = json.load(response)
                    assert response.status == expected, result.get("error")
                    return result

            try:
                rows = api("saves/local")["saves"]
                assert len(rows) == 4 and rows[0]["current"]
                assert len(api("saves")["saves"]) == 1
                for path in (new, old, backup):
                    query = urlencode(dict(uid=1, source=str(path)))
                    gear = api("gear?" + query)
                    assert gear["agents"] and gear["localSave"]["path"] == str(path)
                    assert api("save/meta?" + query)["mtime"] == gear["mtime"]
                    payload = dict(gear, source=str(path), write=True, force=True)
                    if path == backup:
                        assert not api("bin/build", payload, 400)["written"]
                        continue
                    if path == new:
                        assert not api("bin/build", dict(payload, source=str(old)), 400)["written"]
                    result = api("bin/build", dict(payload, force=False))
                    assert result["written"] and Path(result["path"]) == path
                    assert path.with_suffix(".bin.bak2").read_bytes() == before[path]
                    assert not api("bin/build", dict(payload, playerUid=2), 400)["written"]
                    assert server.SAVE_DIR == gear_io.SAVE_DIR == old.parent
                assert other.read_bytes() == before[other] and backup.read_bytes() == before[backup]
                assert not other.with_suffix(".bin.bak2").exists()
                api("gear?uid=1&source=unknown", expected=400)
            finally:
                http.shutdown()
                thread.join()
    print("PASS: multi-save HTTP round trip")


if __name__ == "__main__":
    main()
