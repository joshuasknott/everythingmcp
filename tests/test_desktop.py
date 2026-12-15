from datetime import date, timedelta
from concurrent.futures import ThreadPoolExecutor
import time
from pathlib import Path
import plistlib
import socket
import threading
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet, InvalidToken
import httpx

from everythingmcp.backup import automatic_backup, restore_snapshot
from everythingmcp.desktop import LocalServer, upgrade_mac_login
from everythingmcp.store import Store, Denied


class DesktopTests(unittest.TestCase):
    def test_only_existing_unmodified_mac_startup_moves_to_sibling_app(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root/'app.everythingmcp.desktop.plist'
            program = root/'Applications/Hitch.app/Contents/MacOS/Hitch'
            old = root/'Applications/EverythingMCP.app/Contents/MacOS/EverythingMCP'
            entry = {'Label':'app.everythingmcp.desktop',
                     'ProgramArguments':[str(old),'--background'],'RunAtLoad':True}
            self.assertFalse(upgrade_mac_login(path, program))
            self.assertFalse(path.exists())
            for data in [b'invalid', plistlib.dumps({**entry, 'RunAtLoad':False}),
                         plistlib.dumps({**entry, 'KeepAlive':True})]:
                path.write_bytes(data)
                self.assertFalse(upgrade_mac_login(path, program))
                self.assertEqual(path.read_bytes(), data)
            path.write_bytes(plistlib.dumps(entry))
            self.assertFalse(upgrade_mac_login(path, root/'Hitch'))
            self.assertFalse(upgrade_mac_login(path, root/'Other/Hitch.app/Contents/MacOS/Hitch'))
            with patch.object(Path,'is_symlink',return_value=True):
                self.assertFalse(upgrade_mac_login(path, program))
            self.assertEqual(plistlib.loads(path.read_bytes()),entry)
            self.assertTrue(upgrade_mac_login(path, program))
            self.assertEqual(plistlib.loads(path.read_bytes()),
                             {**entry, 'ProgramArguments':[str(program),'--background']})
            self.assertFalse(upgrade_mac_login(path, program))

    def test_quit_after_browser_resets_connection_during_socket_close(self):
        # Model WinError 10054 at the exact shutdown boundary, without
        # depending on the browser and OS winning a particular timing race.
        with TemporaryDirectory() as tmp:
            path, key = Path(tmp)/'demo.sqlite', Fernet.generate_key()
            original = socket.socket.shutdown

            def reset(sock, how):
                if threading.current_thread() is broker.thread and sock.getsockname() == address:
                    raise ConnectionResetError(10054, 'Simulated browser reset')
                return original(sock, how)

            with patch.object(socket.socket, 'shutdown', reset):
                with LocalServer(path, key, port=0, demo=True) as broker:
                    address = broker.sock.getsockname()
                    response = httpx.get(broker.url+'/healthz', headers={'Connection':'close'},
                                         trust_env=False, timeout=4)
                    self.assertEqual(response.status_code, 200)
                self.assertFalse(broker.thread.is_alive())
            with LocalServer(path, key, port=address[1], demo=True) as restarted:
                self.assertTrue(restarted.thread.is_alive())

    def test_quit_releases_idle_management_watch_and_lease(self):
        with TemporaryDirectory() as tmp:
            path, key = Path(tmp)/'demo.sqlite', Fernet.generate_key()
            with ThreadPoolExecutor(max_workers=2) as workers:
                with LocalServer(path,key,port=0,demo=True) as broker:
                    port=broker.sock.getsockname()[1]
                    grant=broker.store.create_grant('Reader',['demo-work-gmail'],['read'])
                    def watch(route,token):
                        return httpx.post(broker.url+route, headers={'Authorization':'Bearer '+token},
                                          json={'revision':broker.store.revision},timeout=6,trust_env=False)
                    watches=[workers.submit(watch,'/api/owner/watch',broker.owner),
                             workers.submit(watch,'/api/watch',grant['token'])]
                    deadline=time.monotonic()+3
                    while len(broker.server.server_state.tasks)<2 and time.monotonic()<deadline:
                        time.sleep(.02)
                    self.assertTrue(all(not f.done() for f in watches))
                    self.assertGreaterEqual(len(broker.server.server_state.tasks),2)
                    start=time.monotonic()
                self.assertLess(time.monotonic()-start,3)
                self.assertFalse(broker.thread.is_alive())
                for watch in watches:
                    self.assertEqual(watch.result().status_code,200)
            with LocalServer(path,key,port=port,demo=True) as restarted:
                self.assertEqual(restarted.store.auth(grant['token'])['id'],grant['id'])

    def test_seven_daily_backups_recovery_and_rotation(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            key = Fernet.generate_key()
            db = root / 'test.sqlite'
            store = Store(str(db),key,demo=True)
            store.seed()
            grant = store.create_grant('Demo', ['demo-work-gmail'], ['read','reply'])
            store.propose(store.auth(grant['token']),'demo-work-gmail','g-101','reply','private draft')
            folder = root/'backups'
            for offset in range(8):
                day = date(2026,12,1) + timedelta(days=offset)
                last = automatic_backup(db,key,folder,day=day)
                original = last.read_bytes()
                self.assertEqual(automatic_backup(db,key,folder,day=day).read_bytes(),original)
                self.assertNotIn(b'private draft',original)
            self.assertEqual(len(list(folder.iterdir())),7)
            self.assertFalse((folder/'daily-2026-12-01.emcp-backup').exists())
            with self.assertRaises(InvalidToken):
                restore_snapshot(last,Fernet.generate_key(),root/'other.sqlite')
            target = restore_snapshot(last,key,root/'restored.sqlite')
            with self.assertRaises(FileExistsError):
                restore_snapshot(last,key,target)
            recovered = Store(str(target),key,demo=True)
            self.assertEqual(len(recovered.accounts()),7)
            self.assertFalse(recovered.pending())
            with self.assertRaises(Denied):
                recovered.auth(grant['token'])
            self.assertEqual(len(store.pending()),1)

    def test_local_server(self):
        with TemporaryDirectory() as tmp:
            with LocalServer(Path(tmp)/'demo.sqlite',Fernet.generate_key(),port=0,demo=True) as broker:
                with patch('everythingmcp.desktop.vault_key') as vault, self.assertRaises(RuntimeError):
                    LocalServer(Path(tmp)/'other.sqlite',port=broker.sock.getsockname()[1])
                vault.assert_not_called()
                self.assertFalse((Path(tmp)/'other.sqlite').exists())
                with httpx.Client(base_url=broker.url,trust_env=False) as browser:
                    self.assertEqual(browser.get('/healthz').status_code,200)
                    self.assertEqual(browser.post('/api/owner/snapshot',json={}).status_code,401)
                    snapshot = browser.post('/api/owner/snapshot',json={},headers={'Authorization':'Bearer '+broker.owner})
                    self.assertEqual(len(snapshot.json()['accounts']),7)
            self.assertFalse(broker.thread.is_alive())
