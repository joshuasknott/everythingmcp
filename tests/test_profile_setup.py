"""ACP discovery runs only on the owner's request and never installs a profile."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet
from starlette.testclient import TestClient

from everythingmcp.server import create_app
from everythingmcp.store import Store

LOCAL = 'http://127.0.0.1:8765'
OWNER = 'test-profile-setup-owner-token'
HEADERS = {'Origin': LOCAL, 'Authorization': 'Bearer ' + OWNER}
ENDPOINT = '/api/owner/discover_agent'
FIXTURE = str(Path(__file__).resolve().parent / 'fixtures' / 'agent_acp.py')


class ProfileSetup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log = Path(tmp.name) / 'sessions.log'
        self.store = Store(str(Path(tmp.name) / 'local.sqlite'), Fernet.generate_key(), demo=False)
        self.profile = dict(kind='acp', command=sys.executable, args=[FIXTURE, '--log', str(self.log)])

    def client(self, store=None, origin=LOCAL):
        return TestClient(create_app(store or self.store, OWNER, origin), base_url=origin)

    def test_requires_local_owner_explicit_confirmation_and_valid_acp_profile(self):
        body = dict(profile=self.profile, confirm=True)
        with patch('everythingmcp.management.agents.probe_profile') as probe:
            with self.client() as client:
                for headers in ({}, {'Authorization': 'Bearer ' + OWNER},
                                {**HEADERS, 'Authorization': 'Bearer emcp_scoped'},
                                {**HEADERS, 'Origin': 'https://example.org'}):
                    self.assertIn(client.post(ENDPOINT, headers=headers, json=body).status_code, (401, 403))
                for confirm in (False, 1, 'true', None):
                    response = client.post(ENDPOINT, headers=HEADERS, json=dict(body, confirm=confirm))
                    self.assertEqual(response.status_code, 400)
                for changes in (dict(kind='openai'), dict(command='relative'), dict(unknown=1),
                                dict(args=[OWNER]), dict(env={'KEY': 'emcp_example'}), dict(timeout=0)):
                    response = client.post(ENDPOINT, headers=HEADERS,
                                           json=dict(body, profile={**self.profile, **changes}))
                    self.assertEqual(response.status_code, 400)
                    self.assertNotIn(OWNER, response.text)
                    self.assertNotIn('emcp_example', response.text)
            demo = Store(str(self.log.with_suffix('.demo.sqlite')), Fernet.generate_key(), demo=True)
            with self.client(demo) as client:
                self.assertEqual(client.post(ENDPOINT, headers=HEADERS, json=body).status_code, 400)
            remote = 'https://broker.example'
            with self.client(origin=remote) as client:
                result = client.post(ENDPOINT, headers={**HEADERS, 'Origin': remote}, json=body)
                self.assertEqual(result.status_code, 403)
            probe.assert_not_called()
        self.assertFalse(self.log.exists())

    def test_authentication_retry_and_repeated_discovery_without_installing_or_selecting(self):
        proposal = dict(self.profile, args=self.profile['args'] + ['--mode', 'auth'],
                        model='retired', models=['retired'], env={'KEY': 'private-test-value'})
        body = dict(profile=proposal, confirm=True)
        with self.client() as client:
            denied = client.post(ENDPOINT, headers=HEADERS, json=body)
            self.assertEqual(denied.status_code, 200)
            self.assertFalse(denied.json()['ok'])
            self.assertEqual(denied.json()['auth_methods'], ['test-key'])
            self.assertNotIn('Private agent information', denied.text)
            proposal['auth_method'] = 'test-key'
            for _ in range(2):
                result = client.post(ENDPOINT, headers=HEADERS, json=body)
                self.assertTrue(result.json()['ok'])
                self.assertEqual(result.json()['models'], ['fixture-fast', 'fixture-deep'])
                self.assertEqual(result.json()['model'], 'fixture-fast')
                self.assertNotIn('private-test-value', result.text)
                self.assertNotIn('sessions.log', result.text)
            proposal['args'] = self.profile['args'] + ['--mode', 'no-models']
            result = client.post(ENDPOINT, headers=HEADERS, json=body)
            self.assertTrue(result.json()['ok'])
            self.assertEqual(result.json()['models'], [])
        events = [line.split()[1] for line in self.log.read_text(encoding='utf-8').splitlines()]
        self.assertEqual(events.count('initialize'), 4)
        self.assertEqual(events.count('authenticate'), 3)
        self.assertEqual(events.count('session/new'), 4)
        self.assertFalse(set(events) - {'initialize', 'authenticate', 'session/new'})
        self.assertEqual(self.store.grants(), [])
        with self.store.db() as db:
            for table in ('hitch_connections', 'hitch_tasks'):
                self.assertEqual(db.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0], 0)

    def test_withhold_reflected_private_environment_value(self):
        with self.client() as client:
            for secret in ('fixture-only-reflected-value', '1234'):
                proposal = dict(self.profile, args=self.profile['args'] + ['--model', secret], env={'KEY': secret})
                result = client.post(ENDPOINT, headers=HEADERS, json=dict(profile=proposal, confirm=True))
                self.assertEqual(result.status_code, 200)
                self.assertFalse(result.json()['ok'])
                self.assertNotIn(secret, result.text)
                self.assertEqual(result.json().get('models', []), [])
