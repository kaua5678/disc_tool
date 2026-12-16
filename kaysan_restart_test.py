# -*- coding: utf-8 -*-
"""kaysanrooms 3.5.2 打包运行时的安全重启回归（全 mock，不碰真实进程/端口）。

覆盖：
  - 两套真实目录（our-run / upstream-kaysan）的静态预检都能过（只读文件，不启动）；
  - 脚本、程序、游戏根、版本、服务归属任何一条不满足都**在停进程之前**失败；
  - 只调本包 Stop-Services.ps1 / Start-Services.ps1 -ClientPath，绝不走 stop_server 泛杀；
  - 停失败 / 超时、启动失败 / 超时、启动后复核失败都有可解释的返回；
  - restart_server 对 352 包走新分支，其它目录保持原路径。

跑法：python kaysan_restart_test.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import remielle_patch as rp  # noqa: E402

results = []


def ok(name, cond, extra=''):
    results.append((bool(cond), name, extra))
    print(('PASS  ' if cond else 'FAIL  ') + name + (f' · {extra}' if extra else ''))


@contextmanager
def patched(**attrs):
    old = {}
    for key, value in attrs.items():
        old[key] = getattr(rp, key)
        setattr(rp, key, value)
    try:
        yield
    finally:
        for key, value in old.items():
            setattr(rp, key, value)


def mk_pkg(tmp: Path, name: str = 'pkg') -> Path:
    root = tmp / name
    (root / 'bin').mkdir(parents=True)
    for exe in ('remielle-dpsv.exe', 'remielle-sdksv.exe', 'remielle-gamesv.exe'):
        (root / 'bin' / exe).write_bytes(b'MZ' + b'\0' * 2048)
    scripts = root / 'scripts'
    scripts.mkdir()
    (scripts / 'Stop-Services.ps1').write_text(
        "$statePath = Join-Path $root 'runtime\\services.json'\nStop-Process -Id 1\n",
        encoding='utf-8')
    (scripts / 'Start-Services.ps1').write_text(
        "param([Parameter(Mandatory)] [string]$ClientPath)\n"
        "function Start-OwnedService { }\n"
        "if ($version -cne 'CNBetaWin3.5.2') { throw 'bad' }\n",
        encoding='utf-8')
    for stub in ('client352_assets.py', 'client_base_assets.py', 'client351_assets.py',
                 'resource_hotfix_352.py', 'resource_hotfix_351.py',
                 'resource_hotfix_352.json', 'Initialize-DefaultSave.ps1'):
        (scripts / stub).write_text('stub', encoding='utf-8')
    (root / 'defaults').mkdir()
    (root / 'defaults' / 'USD_666.bin').write_bytes(b'\0' * 64)
    (root / 'runtime').mkdir()
    return root


def mk_game(tmp: Path, version: str = 'CNBetaWin3.5.2') -> Path:
    game = tmp / 'game'
    game.mkdir(parents=True)
    (game / 'version_info').write_text(version + '\n', encoding='utf-8')
    (game / 'ZenlessZoneZeroBeta.exe').write_bytes(b'MZ')
    return game


def ledger_entry(root: Path, name: str, pid: int, python_path: Path | None = None) -> dict:
    path = str(python_path) if name == 'mirror' else str(root / 'bin' / rp.KAYSAN_BIN_EXES[name])
    return {'name': name, 'pid': pid, 'path': path,
            'started': '2026-12-13T00:00:00Z', 'stdout_log': '', 'stderr_log': str(root / 'runtime' / 'game.log') if name == 'game' else ''}


def snapshot_entry(root: Path, name: str, pid: int, python_path: Path | None = None) -> dict:
    if name == 'mirror':
        script = root / 'scripts' / 'client352_assets.py'
        return {'pid': pid, 'name': 'python.exe', 'path': str(python_path or (root / 'Python310' / 'python.exe')),
                'service': 'mirror',
                'commandLine': f'"{python_path or (root / "Python310" / "python.exe")}" -B "{script}" --client x'}
    return {'pid': pid, 'name': rp.KAYSAN_BIN_EXES[name], 'path': str(root / 'bin' / rp.KAYSAN_BIN_EXES[name]),
            'service': name, 'commandLine': ''}


def write_ledger(root: Path, entries: list[dict]) -> None:
    (root / 'runtime' / 'services.json').write_text(json.dumps(entries, ensure_ascii=False), encoding='utf-8')


def completed(rc: int = 0, out: str = '', err: str = '') -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess([], rc, out, err)


def fail_before_stop(root: Path, game_root, expect: str = '', patch_config: bool = True) -> dict:
    calls = []
    def run_ps(*args, **kwargs):
        calls.append(args)
        raise AssertionError('should not run PowerShell')
    with patched(_run_powershell_script=run_ps):
        if patch_config:
            with patched(_tool_config_game_root=lambda: ''):
                res = rp.restart_kaysan_package(root, game_root=game_root)
        else:
            res = rp.restart_kaysan_package(root, game_root=game_root)
    return res, calls


def main() -> int:  # noqa: C901
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)

        # ---------- ① 静态预检：两套真实目录 + 版本/脚本签名 ----------
        real_pairs = [
            Path(r'F:\zzz_upgrade\_reverse_engineering\_scratch\client-352\our-run'),
            Path(r'F:\zzz_upgrade\_reverse_engineering\_scratch\client-352\upstream-kaysan'),
        ]
        for real in real_pairs:
            if not real.is_dir():
                print('SKIP  real package not present: ' + str(real))
                continue
            prep = rp._validate_kaysan_package(real)
            ok('real package detected as kaysan: ' + real.name, rp._is_kaysan_package(real), '')
            ok('real package static preflight: ' + real.name, prep['ok'],
               '; '.join(prep['problems'])[:300])
            ok('real package expected version: ' + real.name,
               prep['expectedVersion'] == rp.KAYSAN_VERSION, prep['expectedVersion'])

        root = mk_pkg(tmp, 'pkg')
        game = mk_game(tmp)
        prep = rp._validate_kaysan_package(root)
        ok('fixture static preflight passes', prep['ok'], '; '.join(prep['problems']))
        ok('fixture start script version extracted', prep['expectedVersion'] == 'CNBetaWin3.5.2',
           prep['expectedVersion'])
        ok('fixture marks kaysan via locate.is_kaysan_package', rp._is_kaysan_package(root), '')

        # ---------- ② 停之前必须失败的场景（PowerShell 一次都不许跑） ----------
        res, calls = fail_before_stop(root, tmp / 'no-such-game')
        ok('missing game_root rejected before stop', not res['ok'] and '游戏根' in res['detail'] and not calls,
           res['detail'][:160])

        bad_game = mk_game(tmp / 'badver', 'CNBetaWin3.5.1')
        res, calls = fail_before_stop(root, bad_game)
        ok('wrong game version rejected before stop',
           not res['ok'] and '3.5.1' in res['detail'] and not calls, res['detail'][:160])

        missing_stop = mk_pkg(tmp, 'missing-stop')
        (missing_stop / 'scripts' / 'Stop-Services.ps1').unlink()
        res, calls = fail_before_stop(missing_stop, game)
        ok('missing Stop-Services.ps1 rejected before stop',
           not res['ok'] and 'Stop-Services.ps1' in res['detail'] and not calls, res['detail'][:160])

        bad_start = mk_pkg(tmp, 'bad-start')
        (bad_start / 'scripts' / 'Start-Services.ps1').write_text('param([string]$x)\n', encoding='utf-8')
        res, calls = fail_before_stop(bad_start, game)
        ok('Start-Services.ps1 without expected markers rejected before stop',
           not res['ok'] and 'Start-Services.ps1' in res['detail'] and not calls, res['detail'][:160])

        missing_exe = mk_pkg(tmp, 'missing-exe')
        (missing_exe / 'bin' / 'remielle-gamesv.exe').unlink()
        res, calls = fail_before_stop(missing_exe, game)
        ok('missing game server exe rejected before stop',
           not res['ok'] and 'remielle-gamesv.exe' in res['detail'] and not calls, res['detail'][:160])

        unregistered = mk_pkg(tmp, 'unregistered')
        calls_unreg = []
        def unreg_run(*args, **kwargs):
            calls_unreg.append(args)
            raise AssertionError('should not run PowerShell')
        with patched(_query_kaysan_processes=lambda r: [snapshot_entry(unregistered, 'game', 4101)],
                     _run_powershell_script=unreg_run):
            res = rp.restart_kaysan_package(unregistered, game_root=game)
        ok('empty ledger + running package exe rejected before stop',
           not res['ok'] and '没登记' in res['detail'] and not calls_unreg, res['detail'][:200])

        wrong_path = mk_pkg(tmp, 'wrong-path')
        other = tmp / 'other-checkout'
        (other / 'bin').mkdir(parents=True)
        (other / 'bin' / 'remielle-gamesv.exe').write_bytes(b'MZ')
        write_ledger(wrong_path, [ledger_entry(wrong_path, 'game', 4201)])
        # 把记录改成别的 checkout 的 exe（模拟 services.json 被复制/伪造）
        data = json.loads((wrong_path / 'runtime' / 'services.json').read_text(encoding='utf-8'))
        data[0]['path'] = str(other / 'bin' / 'remielle-gamesv.exe')
        write_ledger(wrong_path, data)
        res, calls = fail_before_stop(wrong_path, game)
        ok('ledger pointing at another checkout rejected before stop',
           not res['ok'] and '不是本包' in res['detail'] and not calls, res['detail'][:200])

        mirror_wrong = mk_pkg(tmp, 'mirror-wrong')
        py = tmp / 'Python310' / 'python.exe'
        write_ledger(mirror_wrong, [ledger_entry(mirror_wrong, 'mirror', 4301, py)])
        other_py = {'pid': 4301, 'name': 'python.exe', 'path': str(py), 'service': 'other',
                    'commandLine': f'"{py}" -B "{tmp / "other-checkout" / "scripts" / "client352_assets.py"}"'}
        with patched(_query_kaysan_processes=lambda r: [other_py]):
            res = rp.restart_kaysan_package(mirror_wrong, game_root=game)
        ok('ledger mirror pointing at another checkout rejected before stop',
           not res['ok'] and '命令行不是本包' in res['detail'], res['detail'][:200])

        # ---------- ③ 成功路径：只调两个包内脚本 ----------
        good = mk_pkg(tmp, 'good')
        py = tmp / 'Python310' / 'python.exe'
        old_entries = [ledger_entry(good, n, 5000 + i, py if n == 'mirror' else None)
                       for i, n in enumerate(rp.KAYSAN_SERVICE_NAMES)]
        new_entries = [ledger_entry(good, n, 6000 + i, py if n == 'mirror' else None)
                       for i, n in enumerate(rp.KAYSAN_SERVICE_NAMES)]
        write_ledger(good, old_entries)
        state = {'snapshot': [snapshot_entry(good, n, 5000 + i, py if n == 'mirror' else None)
                              for i, n in enumerate(rp.KAYSAN_SERVICE_NAMES)]}
        calls = []
        def good_run(script, args, cwd, timeout):
            calls.append((Path(script).name, list(args), float(timeout)))
            if Path(script).name == 'Stop-Services.ps1':
                state['snapshot'] = []
                return completed(0, 'Stopped')
            write_ledger(good, new_entries)
            state['snapshot'] = [snapshot_entry(good, n, 6000 + i, py if n == 'mirror' else None)
                                 for i, n in enumerate(rp.KAYSAN_SERVICE_NAMES)]
            return completed(0, 'Servers are running.')
        with patched(_query_kaysan_processes=lambda r: list(state['snapshot']),
                     _run_powershell_script=good_run):
            res = rp.restart_kaysan_package(good, game_root=game)
        ok('successful package restart', res['ok'], res.get('detail', '')[:200])
        ok('successful restart stopped old four PIDs', res.get('stop', {}).get('killed') == [5000, 5001, 5002, 5003],
           str(res.get('stop', {}).get('killed')))
        ok('successful restart started four services', res.get('pids') == {'dispatch': 6000, 'sdk': 6001, 'game': 6002, 'mirror': 6003},
           str(res.get('pids')))
        ok('only package Stop/Start scripts were called',
           [c[0] for c in calls] == ['Stop-Services.ps1', 'Start-Services.ps1'], str(calls))
        ok('Start-Services got -ClientPath <game_root>',
           calls[1][1] == ['-ClientPath', str(game)], str(calls[1][1]))

        # ---------- ④ game_root 从 runtime/client-path.txt 兜底 ----------
        remembered = mk_pkg(tmp, 'remembered')
        (remembered / 'runtime' / 'client-path.txt').write_text(str(game), encoding='utf-8')
        state2 = {'snapshot': []}
        calls2 = []
        def remembered_run(script, args, cwd, timeout):
            calls2.append((Path(script).name, list(args)))
            if Path(script).name == 'Start-Services.ps1':
                write_ledger(remembered, [ledger_entry(remembered, n, 7000 + i, py if n == 'mirror' else None)
                                          for i, n in enumerate(rp.KAYSAN_SERVICE_NAMES)])
                state2['snapshot'] = [snapshot_entry(remembered, n, 7000 + i, py if n == 'mirror' else None)
                                      for i, n in enumerate(rp.KAYSAN_SERVICE_NAMES)]
            return completed(0)
        with patched(_query_kaysan_processes=lambda r: list(state2['snapshot']),
                     _run_powershell_script=remembered_run,
                     _tool_config_game_root=lambda: ''):
            res = rp.restart_kaysan_package(remembered)
        ok('game_root falls back to runtime/client-path.txt', res['ok'], res.get('detail', '')[:160])

        # ---------- ⑤ 停失败 / 超时：不许再启动 ----------
        stop_fail = mk_pkg(tmp, 'stop-fail')
        write_ledger(stop_fail, [ledger_entry(stop_fail, 'game', 8001)])
        state3 = {'snapshot': [snapshot_entry(stop_fail, 'game', 8001)]}
        calls3 = []
        def stop_fail_run(script, args, cwd, timeout):
            calls3.append(Path(script).name)
            return completed(1, '', 'Could not stop game')
        with patched(_query_kaysan_processes=lambda r: list(state3['snapshot']),
                     _run_powershell_script=stop_fail_run):
            res = rp.restart_kaysan_package(stop_fail, game_root=game)
        ok('stop failure aborts before start',
           not res['ok'] and '停不掉' in res['detail'] and calls3 == ['Stop-Services.ps1'],
           str(calls3) + ' ' + res['detail'][:160])

        stop_timeout = mk_pkg(tmp, 'stop-timeout')
        write_ledger(stop_timeout, [ledger_entry(stop_timeout, 'game', 8101)])
        state4 = {'snapshot': [snapshot_entry(stop_timeout, 'game', 8101)]}
        def stop_timeout_run(script, args, cwd, timeout):
            raise subprocess.TimeoutExpired(cmd='Stop-Services.ps1', timeout=timeout)
        with patched(_query_kaysan_processes=lambda r: list(state4['snapshot']),
                     _run_powershell_script=stop_timeout_run):
            res = rp.restart_kaysan_package(stop_timeout, game_root=game)
        ok('stop timeout is explainable',
           not res['ok'] and 'Stop-Services.ps1' in res['detail'] and '没结束' in res['detail'],
           res['detail'][:160])

        # ---------- ⑥ 启动失败 / 超时 / 复核失败 ----------
        start_fail = mk_pkg(tmp, 'start-fail')
        state5 = {'snapshot': []}
        calls5 = []
        def start_fail_run(script, args, cwd, timeout):
            calls5.append(Path(script).name)
            if Path(script).name == 'Stop-Services.ps1':
                return completed(0)
            return completed(1, '', 'Port 12401 is already in use. Run Stop.cmd')
        with patched(_query_kaysan_processes=lambda r: list(state5['snapshot']),
                     _run_powershell_script=start_fail_run):
            res = rp.restart_kaysan_package(start_fail, game_root=game)
        ok('start failure returns script exit and tail',
           not res['ok'] and '退出码 1' in res['detail'] and '12401' in res['detail'],
           res['detail'][:200])

        start_timeout = mk_pkg(tmp, 'start-timeout')
        state6 = {'snapshot': []}
        calls6 = []
        def start_timeout_run(script, args, cwd, timeout):
            calls6.append(Path(script).name)
            if Path(script).name == 'Start-Services.ps1':
                raise subprocess.TimeoutExpired(cmd='Start-Services.ps1', timeout=timeout)
            return completed(0)
        with patched(_query_kaysan_processes=lambda r: list(state6['snapshot']),
                     _run_powershell_script=start_timeout_run):
            res = rp.restart_kaysan_package(start_timeout, game_root=game, wait_s=1)
        ok('start timeout cleans up with Stop-Services.ps1',
           not res['ok'] and '没结束' in res['detail'] and calls6 == ['Stop-Services.ps1', 'Start-Services.ps1', 'Stop-Services.ps1'],
           str(calls6))

        verify_fail = mk_pkg(tmp, 'verify-fail')
        state7 = {'snapshot': []}
        def verify_fail_run(script, args, cwd, timeout):
            if Path(script).name == 'Stop-Services.ps1':
                return completed(0)
            write_ledger(verify_fail, [ledger_entry(verify_fail, 'dispatch', 9001)])
            state7['snapshot'] = [snapshot_entry(verify_fail, 'dispatch', 9001)]
            return completed(0)
        with patched(_query_kaysan_processes=lambda r: list(state7['snapshot']),
                     _run_powershell_script=verify_fail_run):
            res = rp.restart_kaysan_package(verify_fail, game_root=game)
        ok('start exit 0 but missing services is caught by re-check',
           not res['ok'] and '复核没通过' in res['detail'] and '缺服务' in res['detail'],
           res['detail'][:200])

        # ---------- ⑦ 公共入口 / 静态约束 ----------
        dispatch_calls = []
        with patched(_is_kaysan_package=lambda r: True,
                     restart_kaysan_package=lambda r, game_root=None, wait_s=90.0: dispatch_calls.append('kaysan') or {'ok': True},
                     stop_server=lambda r=None: (_ for _ in ()).throw(AssertionError('stop_server must not run'))):
            res = rp.restart_server(Path('x'), game_root='g')
        ok('restart_server dispatches kaysan before generic stop', res['ok'] and dispatch_calls == ['kaysan'], str(dispatch_calls))

        with patched(_is_kaysan_package=lambda r: False,
                     stop_server=lambda r=None: {'ok': False, 'detail': 'no server'}):
            res = rp.restart_server(Path('x'))
        ok('non-kaysan keeps original stop path', (not res['ok']) and 'no server' in res['detail'], res['detail'])

        src = ''.join([rp.restart_kaysan_package.__doc__ or '',
                       __import__('inspect').getsource(rp.restart_kaysan_package),
                       __import__('inspect').getsource(rp._kaysan_stop)])
        ok('kaysan restart never calls generic stop_server / taskkill',
           'stop_server(' not in src and 'taskkill' not in src, '')
        ok('PowerShell wrapper forces UTF-8 output',
           '[System.Text.Encoding]::UTF8' in __import__('inspect').getsource(rp._run_powershell_script), '')
        ok('PowerShell args keep switch names and quote paths',
           rp._ps_arg('-ClientPath') == '-ClientPath' and rp._ps_arg(r'C:\a b') == "'C:\\a b'",
           rp._ps_arg(r'C:\a b'))
        ok('restart_server accepts optional game_root',
           'game_root' in __import__('inspect').signature(rp.restart_server).parameters, '')

    bad = 0
    for cond, name, extra in results:
        if not cond:
            bad += 1
            print('  FAIL:', name, extra)
    print(f'\n{len(results) - bad}/{len(results)} passed')
    return 0 if bad == 0 else 1


if __name__ == '__main__':
    sys.exit(main())