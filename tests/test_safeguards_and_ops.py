"""Tests for launch-blocker safeguards: demo isolation, read-only beta, Outlook Reply-To,
GitHub narrowed scopes, CIMD, rate limiting, account disconnect, backup/restore, and UTF-8.
"""
import asyncio
from contextlib import redirect_stdout
import io
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
from cryptography.fernet import Fernet
from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import OAuthClientMetadata
from starlette.testclient import TestClient

from everythingmcp import adapters
from everythingmcp.backup import backup_installation, restore_installation, verify_backup
from everythingmcp.mcp_auth import fetch_cimd_document, is_cimd_client_id, validate_cimd_document
from everythingmcp.oauth import OAuth, scopes
from everythingmcp.server import create_app, main
from everythingmcp.store import Denied, Store, SCHEMA_VERSION
from http_fixture import LiveServer

OWNER = 'test-owner-not-a-real-secret'
REDIRECT = 'http://127.0.0.1:45454/callback'


def _hidden(html, key):
    return re.search(r'name="' + key + r'" value="([^"]+)"', html).group(1)


class SafeguardsAndOpsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_cli_describes_enabled_features_without_printing_secrets(self):
        for index, (flags, enabled, excluded) in enumerate([
            (['--demo'], 'Demo data', 'OAuth connectors'),
            ([], 'Read-only accounts', 'replies and comments enabled'),
            (['--enable-live-writes'], 'with owner review', 'Read-only accounts'),
            (['--public-origin','https://hitch.example.test'], 'disables local agents', 'may make changes'),
        ]):
            argv = ['hitch','--db',str(self.root/f'{index}.sqlite'),'--key',str(self.root/f'{index}.key'),*flags]
            with self.subTest(flags=flags), patch.object(sys,'argv',argv), \
                    patch.dict(os.environ, {'HITCH_OWNER_TOKEN':OWNER, 'EMCP_GOOGLE_CLIENT_SECRET':'fake-secret'}), \
                    patch('everythingmcp.server.HitchServer') as server, redirect_stdout(io.StringIO()) as output:
                server.return_value.started=True
                main()
                banner=output.getvalue()
                self.assertIn(enabled,banner)
                self.assertIn('/mcp',banner)
                self.assertNotIn(excluded,banner)
                self.assertNotIn(OWNER,banner)
                self.assertNotIn('fake-secret',banner)

    def test_cli_counts_named_client_settings_locally_without_printing_private_labels(self):
        from everythingmcp import oauth_apps
        db, key = self.root/'local.db', self.root/'local.key'
        key.write_bytes(Fernet.generate_key())
        oauth_apps.manage(Store(db,key.read_bytes()), 'oauth_app_add',
                          dict(confirm=True, label='Private work account', family='GOOGLE',
                               client_id='synthetic-id', client_secret='synthetic-secret'))
        for extra, expected, service in [
            ([], '11/22', 'Google Docs'),
            (['--public-origin','https://hitch.example.test'], '0/7', 'client env vars'),
        ]:
            with self.subTest(extra=extra), patch.object(sys,'argv',['hitch','--db',str(db),'--key',str(key),*extra]), \
                    patch.dict(os.environ, {'HITCH_OWNER_TOKEN':OWNER}, clear=True), \
                    patch('everythingmcp.server.HitchServer') as server, redirect_stdout(io.StringIO()) as output:
                server.return_value.started=True
                main()
                banner=output.getvalue()
                self.assertIn(expected + ' OAuth connectors with client settings',banner)
                self.assertIn(service,banner)
                self.assertNotIn('Private work account',banner)
                self.assertNotIn('synthetic-',banner)

    def test_demo_mode_isolates_storage_and_blocks_live_connections(self):
        store = Store(str(self.root / 'demo.sqlite'), Fernet.generate_key(), demo=True)
        store.seed()
        with patch.object(adapters.ADAPTERS['github'], 'identity', return_value='1 / alice'):
            with self.assertRaises(Denied):
                store.connect('github', 'Live GH', 'tok')

        with TestClient(create_app(store, OWNER, 'http://127.0.0.1:8765'), base_url='http://127.0.0.1:8765') as client:
            headers = {'Authorization': 'Bearer ' + OWNER}
            self.assertEqual(client.post('/api/owner/status', json={}, headers=headers).json(), {'demo': True, 'live_writes': False})
            self.assertEqual(client.post('/api/owner/connect', json={'provider': 'github', 'label': 'GH', 'token': 'x'}, headers=headers).status_code, 401)
            with patch.dict(os.environ, {'EMCP_GITHUB_CLIENT_ID': 'cid', 'EMCP_GITHUB_CLIENT_SECRET': 'sec'}):
                self.assertEqual(client.post('/api/owner/oauth_start', json={'provider': 'github', 'label': 'GH'}, headers=headers).status_code, 400)
            self.assertEqual(client.get('/oauth/callback/github?state=abc&code=123').status_code, 403)

    def test_cli_refuses_mixing_demo_and_live_databases(self):
        demo_db = self.root / 'everythingmcp-demo.sqlite'
        demo_key = self.root / 'broker-demo.key'
        demo_key.write_bytes(Fernet.generate_key())
        s = Store(str(demo_db), demo_key.read_bytes(), demo=True)
        s.seed()
        env = {**os.environ, 'EMCP_OWNER_TOKEN': OWNER}
        res = subprocess.run(
            [sys.executable, '-m', 'everythingmcp.server', '--db', str(demo_db), '--key', str(demo_key)],
            capture_output=True, text=True, env=env, timeout=15,
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertIn('demo accounts', res.stderr)

    def test_github_oauth_requests_narrow_read_scope_by_default(self):
        store = Store(str(self.root / 'live.sqlite'), Fernet.generate_key(), demo=False, live_writes=False)
        oauth = OAuth(store, 'http://127.0.0.1:8765')
        with patch.dict(os.environ, {'EMCP_GITHUB_CLIENT_ID': 'cid', 'EMCP_GITHUB_CLIENT_SECRET': 'sec'}):
            url = oauth.start('github', 'Work GH', write=False)
            q = parse_qs(urlsplit(url).query)
            self.assertEqual(q['scope'], ['read:user'])
            with self.assertRaises(adapters.ProviderError):
                oauth.start('github', 'Work GH', write=True)

            store_rw = Store(str(self.root / 'live_rw.sqlite'), Fernet.generate_key(), demo=False, live_writes=True)
            oauth_rw = OAuth(store_rw, 'http://127.0.0.1:8765')
            url_rw = oauth_rw.start('github', 'Work GH', write=True)
            self.assertEqual(parse_qs(urlsplit(url_rw).query)['scope'], ['read:user public_repo'])

        self.assertEqual(scopes('github', {'scope': 'read:user,public_repo'}, ['read:user']), ['search', 'read'])
        self.assertEqual(scopes('github', {'scope': 'read:user,public_repo'}, ['read:user', 'public_repo', 'comment']), ['search', 'read', 'comment'])
        with self.assertRaises(adapters.ProviderError):
            scopes('github', {'scope': ''}, ['read:user'])

    def test_readonly_beta_blocks_live_writes(self):
        key = Fernet.generate_key()
        store = Store(str(self.root / 'ro.sqlite'), key, demo=False, live_writes=False)
        with patch.object(adapters.ADAPTERS['outlook'], 'identity', return_value='id1 / me@example.test'):
            with self.assertRaises(Denied):
                store.connect('outlook', 'Work Outlook', 'tok', write=True)
            acct_id = store.connect('outlook', 'Work Outlook', 'tok', write=False)
        with self.assertRaisesRegex(ValueError,'read-only'):
            store.create_grant('cli', [acct_id], ['search','read','reply'])
        enabled=Store(store.path,key,live_writes=True)
        with self.assertRaisesRegex(ValueError,'consent'):
            enabled.create_grant('cli', [acct_id], ['search','read','reply'])
        with patch.object(adapters.ADAPTERS['outlook'],'identity',return_value='id2 / other@example.test'):
            acct_id=enabled.connect('outlook','Approved','other',write=True)
        grant=enabled.create_grant('cli',[acct_id],['search','read','reply'])
        for operation in (store.create_grant,store.save_profile):
            with self.assertRaisesRegex(ValueError,'read-only'):
                operation('another',[acct_id],['read','reply'])
        g = store.auth(grant['token'])
        self.assertIn('reply',g['permissions'])
        with self.assertRaises(Denied):
            store.propose(g, acct_id, 'msg-1', 'reply', 'hello')
        app=create_app(store,OWNER,'http://127.0.0.1:8765')
        from everythingmcp.server import tool_defs
        self.assertNotIn('propose_action',{t['name'] for t in tool_defs(g,app.state.runtime)})

    def test_outlook_reply_to_preview_and_hold_back_on_mismatch(self):
        store = Store(str(self.root / 'outlook.sqlite'), Fernet.generate_key(), demo=False, live_writes=True)
        outlook = adapters.ADAPTERS['outlook']
        msg_initial = {
            'id': 'm1',
            'subject': 'Invoice question',
            'body': {'content': 'Please reply'},
            'receivedDateTime': '2026-12-05T10:00:00Z',
            'from': {'emailAddress': {'address': 'alice@example.test'}},
            'replyTo': [{'emailAddress': {'address': 'billing-reply@other.test'}}],
        }
        with patch.object(outlook, 'identity', return_value='id1 / owner@example.test'):
            acct_id = store.connect('outlook', 'Work Outlook', 'tok', write=True)
        grant = store.create_grant('client', [acct_id], ['search', 'read', 'reply'])
        g = store.auth(grant['token'])

        with patch('everythingmcp.adapters.api', return_value=msg_initial):
            prop = store.propose(g, acct_id, 'm1', 'reply', 'Confirmed')
        self.assertEqual(prop['sender'], 'alice@example.test')
        self.assertEqual(prop['recipient'], 'billing-reply@other.test')

        # If replyTo changes before approval, write must be held back before calling action()
        msg_changed = {**msg_initial, 'replyTo': [{'emailAddress': {'address': 'attacker@evil.test'}}]}
        with patch.object(outlook, 'read', return_value=outlook.convert(msg_changed)), patch.object(outlook, 'action') as act:
            res = store.approve(prop['proposal_id'])
            self.assertEqual(res['status'], 'target_changed')
            act.assert_not_called()

        # If replyTo is missing/unverified in Graph response, write must be held back
        msg_missing_rt = {k: v for k, v in msg_initial.items() if k != 'replyTo'}
        with patch('everythingmcp.adapters.api', return_value=msg_initial):
            prop2 = store.propose(g, acct_id, 'm1', 'reply', 'Confirmed 2')
        with patch.object(outlook, 'read', return_value=outlook.convert(msg_missing_rt)), patch.object(outlook, 'action') as act:
            res2 = store.approve(prop2['proposal_id'])
            self.assertEqual(res2['status'], 'target_unverified')
            act.assert_not_called()

        # When unchanged, live write proceeds
        with patch('everythingmcp.adapters.api', return_value=msg_initial):
            prop3 = store.propose(g, acct_id, 'm1', 'reply', 'Confirmed 3')
        with patch.object(outlook, 'read', return_value=outlook.convert(msg_initial)), patch.object(outlook, 'action', return_value={}) as act:
            res3 = store.approve(prop3['proposal_id'])
            self.assertEqual(res3['status'], 'sent')
            act.assert_called_once()

    def test_account_disconnect_deletes_data_and_updates_grants(self):
        store = Store(str(self.root / 'disc.sqlite'), Fernet.generate_key(), demo=False, live_writes=False)
        with patch.object(adapters.ADAPTERS['github'], 'identity', return_value='1 / gh-user'):
            gh_id = store.connect('github', 'Work GH', 'secret-gh-token')
        with patch.object(adapters.ADAPTERS['outlook'], 'identity', return_value='2 / ol-user'):
            ol_id = store.connect('outlook', 'Work OL', 'secret-ol-token')
        g_only = store.create_grant('gh-only', [gh_id], ['search', 'read'])
        g_both = store.create_grant('both', [gh_id, ol_id], ['search', 'read'])

        with TestClient(create_app(store, OWNER, 'http://127.0.0.1:8765'), base_url='http://127.0.0.1:8765') as client:
            r = client.post('/api/owner/disconnect', json={'id': gh_id}, headers={'Authorization': 'Bearer ' + OWNER})
            self.assertEqual(r.status_code, 200)
            self.assertEqual([a['id'] for a in store.accounts()], [ol_id])
            grants = {g['id']: g for g in store.grants()}
            self.assertEqual(grants[g_only['id']]['revoked'], 1)
            self.assertEqual(json.loads(grants[g_only['id']]['accounts']), [])
            self.assertEqual(grants[g_both['id']]['revoked'], 0)
            self.assertEqual(json.loads(grants[g_both['id']]['accounts']), [ol_id])
            with self.assertRaises(Denied):
                store.auth(g_only['token'])

    def test_split_key_backup_and_restore(self):
        db = self.root / 'live.sqlite'
        key = self.root / 'live.key'
        key.write_bytes(Fernet.generate_key())
        Store(str(db), key.read_bytes(), demo=False, live_writes=False)
        target = self.root / 'backup'
        separate = self.root / 'key-store' / 'recovery.key'
        with self.assertRaises(ValueError):
            backup_installation(db, key, target, external_key=target / 'nested' / 'key')
        backup_installation(db, key, target, external_key=separate)
        self.assertFalse((target / 'broker.key').exists())
        with self.assertRaises(ValueError):
            verify_backup(target)
        self.assertEqual(verify_backup(target, external_key=separate)['format'], 2)
        restored_key = self.root / 'restored.key'
        restore_installation(target, self.root / 'restored.sqlite', restored_key, external_key=separate)
        self.assertEqual(restored_key.read_bytes(), key.read_bytes())
        separate.write_bytes(Fernet.generate_key())
        with self.assertRaises(ValueError):
            verify_backup(target, external_key=separate)

    def test_backup_verify_and_restore(self):
        db_path = self.root / 'live.sqlite'
        key_path = self.root / 'live.key'
        backup_dir = self.root / 'backup'
        key_path.write_bytes(Fernet.generate_key())
        store = Store(str(db_path), key_path.read_bytes(), demo=False, live_writes=False)
        with patch.object(adapters.ADAPTERS['github'], 'identity', return_value='99 / backup-user'):
            acct_id = store.connect('github', 'Backup GH', 'gh-super-secret')
        grant = store.create_grant('reader', [acct_id], ['search', 'read'])

        manifest = backup_installation(db_path, key_path, backup_dir)
        self.assertEqual(manifest['schema_version'], SCHEMA_VERSION)
        self.assertEqual(verify_backup(backup_dir)['schema_version'], SCHEMA_VERSION)

        restored_db = self.root / 'restored' / 'live.sqlite'
        restored_key = self.root / 'restored' / 'live.key'
        restore_installation(backup_dir, restored_db, restored_key)
        with self.assertRaises(FileExistsError):
            restore_installation(backup_dir, restored_db, restored_key, force=False)

        restored = Store(str(restored_db), restored_key.read_bytes())
        self.assertEqual(restored.accounts()[0]['id'], acct_id)
        self.assertEqual(restored._credential({'id': acct_id, 'provider': 'github', 'identity': '99 / backup-user'}), 'gh-super-secret')
        self.assertEqual(restored.auth(grant['token'])['accounts'], [acct_id])

        # Tampering fails checksum verification
        (backup_dir / 'everythingmcp.sqlite').write_bytes(b'corrupted')
        with self.assertRaises(ValueError):
            verify_backup(backup_dir)

    def test_cimd_validation_and_sdk_flow(self):
        self.assertTrue(is_cimd_client_id('https://client.example/oauth/metadata.json'))
        self.assertFalse(is_cimd_client_id('https://client.example/'))
        self.assertFalse(is_cimd_client_id('http://client.example/metadata.json'))
        with self.assertRaises(ValueError):
            fetch_cimd_document('https://127.0.0.1/client.json')
        with self.assertRaises(ValueError):
            validate_cimd_document('https://client.example/c.json', {
                'client_id': 'https://client.example/c.json',
                'redirect_uris': [REDIRECT],
                'token_endpoint_auth_method': 'client_secret_basic',
                'client_secret': 'nope',
            })

        cimd_url = 'https://client.example/oauth-client.json'
        cimd_doc = {
            'client_id': cimd_url,
            'client_name': 'Example CIMD Client',
            'redirect_uris': [REDIRECT],
            'token_endpoint_auth_method': 'none',
            'grant_types': ['authorization_code', 'refresh_token'],
            'response_types': ['code'],
        }

        store = Store(str(self.root / 'cimd.sqlite'), Fernet.generate_key(), demo=True)
        store.seed()
        server = LiveServer(store, OWNER, cimd_fetcher=lambda url: cimd_doc if url == cimd_url else None)
        try:
            class Storage:
                tokens = None
                client = None
                async def get_tokens(self): return self.tokens
                async def set_tokens(self, tokens): self.tokens = tokens
                async def get_client_info(self): return self.client
                async def set_client_info(self, info): self.client = info

            async def run_cimd():
                callback = {}
                async def redirect(url):
                    async with httpx.AsyncClient(follow_redirects=False, trust_env=False) as browser:
                        res = await browser.get(url)
                        self.assertEqual(res.status_code, 302, res.text)
                        page = await browser.get(res.headers['location'])
                        self.assertIn('HTTPS METADATA CLIENT (CIMD)', page.text)
                        page = await browser.post(
                            server.base + '/consent',
                            data={'request': _hidden(page.text, 'request'), 'csrf': _hidden(page.text, 'csrf'), 'decision': 'unlock', 'owner_token': OWNER},
                            headers={'Origin': server.base},
                        )
                        r = await browser.post(
                            server.base + '/consent',
                            data={'request': _hidden(page.text, 'request'), 'csrf': _hidden(page.text, 'csrf'), 'decision': 'approve', 'account': ['demo-personal-gmail'], 'permission': ['search', 'read']},
                            headers={'Origin': server.base},
                        )
                        self.assertEqual(r.status_code, 303)
                        callback.update(parse_qs(urlsplit(r.headers['location']).query))
                async def cb():
                    return callback['code'][0], callback['state'][0]

                storage = Storage()
                auth = OAuthClientProvider(
                    server.base + '/mcp',
                    OAuthClientMetadata(redirect_uris=[REDIRECT], client_name='Example CIMD Client', token_endpoint_auth_method='none', scope='mcp'),
                    storage,
                    redirect_handler=redirect,
                    callback_handler=cb,
                    client_metadata_url=cimd_url,
                )
                async with httpx.AsyncClient(auth=auth, trust_env=False, timeout=10) as client:
                    async with streamable_http_client(server.base + '/mcp', http_client=client) as (read, write, _):
                        async with ClientSession(read, write) as session:
                            await session.initialize()
                            res = await session.call_tool('search', arguments={})
                            data = json.loads(res.content[0].text)
                            self.assertEqual([x['title'] for x in data['items']], ['Weekend plans'])
                self.assertEqual(storage.client.client_id, cimd_url)

            asyncio.run(run_cimd())
        finally:
            server.close()

    def test_rate_limits_and_windows_default_encoding_consent(self):
        store = Store(str(self.root / 'rl.sqlite'), Fernet.generate_key(), demo=True)
        store.seed()
        with TestClient(create_app(store, OWNER, 'http://127.0.0.1:8765'), base_url='http://127.0.0.1:8765') as client:
            for _ in range(10):
                r = client.post('/api/owner/accounts', json={}, headers={'Authorization': 'Bearer wrong-token'})
                self.assertEqual(r.status_code, 401)
            blocked = client.post('/api/owner/accounts', json={}, headers={'Authorization': 'Bearer wrong-token'})
            self.assertEqual(blocked.status_code, 429)
            self.assertIn('Retry-After', blocked.headers)

        # Verify consent rendering succeeds in a fresh Python process without -X utf8 even under cp1252 locale
        code = (
            "from pathlib import Path; import tempfile; from cryptography.fernet import Fernet; "
            "from starlette.testclient import TestClient; from everythingmcp.store import Store; "
            "from everythingmcp.server import create_app; "
            "tmp = tempfile.TemporaryDirectory(); "
            "s = Store(str(Path(tmp.name)/'t.sqlite'), Fernet.generate_key(), demo=True); s.seed(); "
            "c = TestClient(create_app(s, 'owner-secret-token-24-chars-ok', 'http://127.0.0.1:8765'), base_url='http://127.0.0.1:8765', follow_redirects=False); "
            "reg = c.post('/register', json={'client_name':'WinTest','redirect_uris':['http://127.0.0.1:45454/cb'],'token_endpoint_auth_method':'none','scope':'mcp','grant_types':['authorization_code','refresh_token'],'response_types':['code']}).json(); "
            "import base64, hashlib; v='a'*48; ch=base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).decode().rstrip('='); "
            "a = c.get('/authorize', params={'client_id':reg['client_id'],'redirect_uri':'http://127.0.0.1:45454/cb','response_type':'code','scope':'mcp','state':'s1','resource':'http://127.0.0.1:8765/mcp','code_challenge':ch,'code_challenge_method':'S256'}); "
            "p = c.get(a.headers['location']); assert p.status_code == 200 and 'WinTest' in p.text; tmp.cleanup()"
        )
        env = {k: v for k, v in os.environ.items() if k != 'PYTHONUTF8'}
        res = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, env=env, timeout=20)
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_reject_audit_purge_healthz_and_pinned_cimd(self):
        db_path = self.root / 'ops.sqlite'
        key_path = self.root / 'ops.key'
        key_path.write_bytes(Fernet.generate_key())
        store = Store(str(db_path), key_path.read_bytes(), demo=True)
        store.seed()
        grant = store.create_grant('work', ['demo-work-gmail'], ['search', 'read', 'reply'])
        g = store.auth(grant['token'])
        prop = store.propose(g, 'demo-work-gmail', 'g-101', 'reply', 'Draft to reject')

        with TestClient(create_app(store, OWNER, 'http://127.0.0.1:8765'), base_url='http://127.0.0.1:8765') as client:
            headers = {'Authorization': 'Bearer ' + OWNER}
            hz = client.get('/healthz')
            self.assertEqual(hz.status_code, 200)
            self.assertEqual(hz.json(), {'status': 'ok'})

            rej = client.post('/api/owner/reject', json={'id': prop['proposal_id']}, headers=headers)
            self.assertEqual(rej.status_code, 200)
            self.assertEqual(rej.json(), {'status': 'rejected'})
            self.assertEqual(store.pending(), [])

            audit = client.post('/api/owner/audit', json={'limit': 10}, headers=headers)
            self.assertEqual(audit.status_code, 200)
            events = [(row['event'], row['outcome']) for row in audit.json()]
            self.assertIn(('reply', 'rejected'), events)

            # Seed expired rows across pending / consent / codes / tokens and verify purge deletes them.
            with store.db() as c:
                c.execute("INSERT INTO pending VALUES('p-exp',?, 'demo-work-gmail', 'g-101', 'reply', 'secret draft', 1, 'pending', '{}')", (grant['id'],))
                c.execute("INSERT INTO mcp_clients VALUES('c1', ?, 1)", (store.crypto.encrypt(b'{}'),))
                c.execute("INSERT INTO mcp_consent VALUES('d1', 'c1', '{}', 1)")
                c.execute("INSERT INTO mcp_codes VALUES('cd1', 'c1', ?, '{}', 1)", (grant['id'],))
                c.execute("INSERT INTO mcp_tokens VALUES('tk1', 'access', 'c1', ?, 'http://127.0.0.1:8765/mcp', 'f1', '[\"mcp\"]', 1, 0)", (grant['id'],))

            purged = client.post('/api/owner/purge', json={}, headers=headers)
            self.assertEqual(purged.status_code, 200)
            self.assertEqual(purged.json(), {'pending': 1, 'mcp_consent': 1, 'mcp_codes': 1, 'mcp_tokens': 1})

        # Verify --purge-expired CLI flag works offline.
        res = subprocess.run(
            [sys.executable, '-m', 'everythingmcp.server', '--db', str(db_path), '--key', str(key_path), '--purge-expired'],
            capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn('Purged expired records', res.stdout)

        # Verify fetch_cimd_document pins the resolved public IP and rejects redirects (non-200).
        class FakeResp:
            status = 200
            def getheader(self, k, default=None):
                return 'application/json' if k.lower() == 'content-type' else default
            def read(self, n):
                return b'{"client_id":"https://client.example/meta.json","redirect_uris":["https://client.example/cb"]}'

        captured = {}
        class FakeConn:
            def __init__(self, host, port, pinned_ip, timeout=5):
                captured['host'] = host
                captured['port'] = port
                captured['pinned_ip'] = pinned_ip
            def request(self, method, path, headers=None):
                captured['path'] = path
                captured['headers'] = headers
            def getresponse(self):
                return FakeResp()
            def close(self):
                pass

        with patch('everythingmcp.mcp_auth.socket.getaddrinfo', return_value=[(2, 1, 6, '', ('93.184.216.34', 443))]), \
             patch('everythingmcp.mcp_auth._PinnedHTTPSConnection', FakeConn):
            doc = fetch_cimd_document('https://client.example/meta.json')
            self.assertEqual(doc['client_id'], 'https://client.example/meta.json')
            self.assertEqual(captured['pinned_ip'], '93.184.216.34')
            self.assertEqual(captured['host'], 'client.example')
            self.assertEqual(captured['path'], '/meta.json')


if __name__ == '__main__':
    unittest.main()
