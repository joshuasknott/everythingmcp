"""Install both MSIs on a disposable GitHub-hosted Windows runner only.

This test intentionally uses the real per-user install location and Windows
credential store. It refuses to run on a developer workstation or with data.
"""
import argparse
import asyncio
import ctypes
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import time

import httpx


ROOT = Path(__file__).resolve().parents[1]
BASE = 'http://127.0.0.1:8765'
CHECKPOINT = 'd3951d3b0857d23a85da60852bcf80900e2241dc'
PREVIOUS = '70a2e76d0625ff811cd123a6272a23cf65a651e1'
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
from checkout_lab import sdk
from everythingmcp.desktop import credential_store, data_dir, vault_key
from everythingmcp.store import SCHEMA_VERSION


def guard():
    required = {'GITHUB_ACTIONS': 'true', 'RUNNER_ENVIRONMENT': 'github-hosted',
                'RUNNER_OS': 'Windows', 'GITHUB_EVENT_NAME': 'workflow_dispatch',
                'GITHUB_REPOSITORY': 'joshuasknott/everythingmcp', 'GITHUB_REF': 'refs/heads/main'}
    if not __debug__ or sys.platform != 'win32' or any(os.getenv(k) != v for k, v in required.items()):
        raise SystemExit('Use the manually dispatched desktop workflow on a fresh Windows runner.')
    if Path(os.environ['GITHUB_WORKSPACE']).resolve() != ROOT:
        raise SystemExit('Unexpected workspace')


def msi_info(msi):
    import msilib
    db = msilib.OpenDatabase(str(msi), msilib.MSIDBOPEN_READONLY)
    view = db.OpenView('SELECT * FROM Property')
    view.Execute(None)
    result = {}
    while record := view.Fetch():
        result[record.GetString(1)] = record.GetString(2)
    view.Close()
    return result


def installed(properties):
    return ctypes.windll.msi.MsiQueryProductStateW(properties['ProductCode']) == 5


def change_install(msi, operation):
    guard()
    assert operation in ('/i', '/x') and msi.is_file() and msi.is_relative_to(ROOT)
    exe = Path(os.environ['WINDIR']) / 'System32' / 'msiexec.exe'
    log = Path(os.environ['RUNNER_TEMP']) / (msi.stem + '-' + operation[1] + '.log')
    result = subprocess.run([str(exe), operation, str(msi), '/quiet', '/norestart', '/L*V', str(log)],
                            timeout=240, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise RuntimeError(f'{msi.name} {operation} returned {result.returncode}')


def exercise(exe, auth, title):
    """Launch the real tray without opening a settings window. Reuse the old MCP credential."""
    async def check():
        async with sdk(BASE, auth['token']) as call:
            assert await call('tools/list') == {'accounts', 'search', 'read'}
            item, = await call('accounts')
            assert item['id'] == auth['account'] and item['identity'] == 'work-test'
            assert set(item['allowed_operations']) == {'search', 'read'}
    with socket.socket() as test:
        test.bind(('127.0.0.1', 8765))
    with subprocess.Popen([str(exe), '--background'], cwd=exe.parent, stdin=subprocess.DEVNULL,
                          creationflags=subprocess.CREATE_NO_WINDOW) as proc:
        try:
            with httpx.Client(base_url=BASE, trust_env=False, timeout=2) as client:
                deadline = time.monotonic() + 45
                while proc.poll() is None and time.monotonic() < deadline:
                    try:
                        if client.get('/healthz').status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(.2)
                else:
                    raise RuntimeError(f'{exe.name} did not start in background mode')
                assert '<title>' + title.lower() in client.get('/').text.lower()
            asyncio.run(check())
            print(exe.name, 'served', title, 'with just the original account and three tools.', flush=True)
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=15)


# The frozen old tray and old Python service share the same credential store.
# Run in the previous checkout. Capture the random grant only in memory.
SEED = """
import json
from unittest.mock import patch
from everythingmcp.desktop import data_dir, vault_key
from everythingmcp.store import Store
root = data_dir()
root.mkdir(exist_ok=False)
db = root / 'desktop.sqlite'
old = Store(db, vault_key(db))
with patch.object(old.adapter('github'), 'identity', side_effect=['work-test', 'personal-test']):
    account = old.connect('github', 'Work', 'fixture-work-secret')
    old.connect('github', 'Personal', 'fixture-private-secret')
grant = old.create_grant('Original client', [account], ['search', 'read'])
print(json.dumps(dict(account=account, token=grant['token'])))
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('legacy', type=Path, help='Detached checkpoint directory in the CI workspace')
    parser.add_argument('--from-hitch', action='store_true', help='Test Hitch 2.1.1 to current instead of EverythingMCP')
    args = parser.parse_args()
    guard()
    from win32com.client import Dispatch
    from win32com.shell import shell, shellcon
    prior = args.legacy.resolve(strict=True)
    old_name = 'Hitch' if args.from_hitch else 'EverythingMCP'
    old_schema = 8 if args.from_hitch else 3
    old_commit = PREVIOUS if args.from_hitch else CHECKPOINT
    assert prior.parent == ROOT and prior.name == ('hitch-2-1-build' if args.from_hitch else 'pre-hitch-build')
    assert subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=prior, text=True).strip() == old_commit
    old, = (prior / 'desktop/dist').glob(old_name+'-*.msi')
    new, = (ROOT / 'desktop/dist').glob('Hitch-*.msi')
    previous, current = msi_info(old), msi_info(new)
    assert previous['ProductName'] == old_name and current['ProductName'] == 'Hitch'
    assert previous['UpgradeCode'] == current['UpgradeCode']
    assert previous['ProductCode'] != current['ProductCode']
    assert previous['MSIINSTALLPERUSER'] == current['MSIINSTALLPERUSER'] == '1'
    assert not installed(previous) and not installed(current)
    target = Path(os.environ['LOCALAPPDATA']) / 'Programs' / 'EverythingMCP'
    db = data_dir() / 'desktop.sqlite'
    vault = credential_store()
    if target.exists() or db.parent.exists() or vault.get_password('EverythingMCP', 'desktop-db-key') is not None:
        raise SystemExit('The upgrade test requires a clean user')
    menu = Path(shell.SHGetFolderPath(0, shellcon.CSIDL_PROGRAMS, 0, 0))
    shortcut = menu / 'Hitch.lnk'
    assert not shortcut.exists() and not (menu / 'EverythingMCP.lnk').exists()
    change_install(old, '/i')
    assert installed(previous)
    original = target / 'EverythingMCP.exe'
    assert original.is_file() and (menu / (old_name+'.lnk')).is_file()
    print('Installed original per-user MSI', previous['ProductVersion'], flush=True)
    env = dict(os.environ)
    env.pop('PYTHONPATH', None)
    auth = json.loads(subprocess.check_output([sys.executable, '-c', SEED], cwd=prior, env=env, text=True))
    key = vault_key(db, create=False)
    exercise(target / (old_name+'.exe'), auth, old_name)
    with sqlite3.connect(db) as connection:
        assert connection.execute('PRAGMA user_version').fetchone()[0] == old_schema
    connection.close()
    change_install(new, '/i')
    assert installed(current) and not installed(previous)
    assert shortcut.is_file() and not (menu / 'EverythingMCP.lnk').exists()
    resolved = Path(Dispatch('WScript.Shell').CreateShortcut(str(shortcut)).TargetPath)
    assert resolved.samefile(target / 'Hitch.exe')
    assert (target / 'HitchBridge.exe').is_file() and (target / 'HitchCLI.exe').is_file()
    print('Upgraded in place to', current['ProductVersion'], 'and checked the new Start menu shortcut.', flush=True)
    exercise(resolved, auth, 'Hitch')
    exercise(original, auth, 'Hitch')
    assert vault_key(db, create=False) == key
    with sqlite3.connect(db) as connection:
        assert connection.execute('PRAGMA user_version').fetchone()[0] == SCHEMA_VERSION
        assert connection.execute('SELECT COUNT(*) FROM accounts').fetchone()[0] == 2
        encrypted, = connection.execute('SELECT secret FROM accounts WHERE id=?', (auth['account'],)).fetchone()
    connection.close()
    from cryptography.fernet import Fernet
    assert json.loads(Fernet(key).decrypt(encrypted))['access_token'] == 'fixture-work-secret'
    snapshots = list((db.parent/'backups').glob(f'upgrade-v{old_schema}-to-v{SCHEMA_VERSION}-*.emcp-backup'))
    assert len(snapshots) == 1
    from everythingmcp.backup import restore_snapshot
    restored = restore_snapshot(snapshots[0], key, db.parent/'isolated-recovered.sqlite')
    with sqlite3.connect(restored) as copy:
        assert copy.execute('PRAGMA user_version').fetchone()[0] == old_schema
        assert copy.execute('SELECT COUNT(*) FROM accounts').fetchone()[0] == 2
        assert not copy.execute('SELECT 1 FROM grants WHERE revoked=0').fetchone()
    copy.close()
    print('Verified pre-migration snapshot and grant retirement during recovery.', flush=True)
    change_install(new, '/x')
    assert not installed(current) and not installed(previous)
    assert not shortcut.exists() and not original.exists() and not resolved.exists()
    assert db.is_file() and vault_key(db, create=False) == key
    print('PASS. Uninstall removed both executables and retained the migrated database and matching key.')


if __name__ == '__main__':
    main()
