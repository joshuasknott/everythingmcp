"""Migration and authority tests, using disposable databases only."""
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from cryptography.fernet import Fernet, InvalidToken

from everythingmcp import registry
from everythingmcp.backup import _verify_db_and_key
from everythingmcp.store import Store, Denied, digest


class Sharing(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'permissions.sqlite'
        self.key = Fernet.generate_key()
        self.store = Store(self.path, self.key, demo=True)
        self.store.seed()
        self.agent = self.install_agent()
        self.source = registry.install(self.store, 'source', 'Browser', dict(kind='demo'),
            dict(kind='demo', tools=[dict(name='visit'), dict(name='status')]))
        with self.store.db() as db:
            self.tool, self.other = registry.catalog(db)[1]
        self.access = dict(agents={self.agent:'ask'}, tools={self.tool:'allow'},
                           agent_tools={self.agent:[self.tool]}, default_agent=self.agent, default_model='mini')

    def install_agent(self):
        return registry.install(self.store, 'agent', 'Avery',
            dict(kind='demo', test='synthetic-secret'), dict(kind='demo', models=['mini'], supports_tools=True))

    def test_upgrade_v3_does_not_expand_old_access(self):
        original = self.path.with_name('legacy.sqlite')
        package = Path(__file__).parents[1] / 'everythingmcp'
        db = sqlite3.connect(original)
        try:
            with db:
                for file in ['schema.sql', 'migrations/002_mcp_oauth.sql', 'migrations/003_access.sql']:
                    db.executescript((package / file).read_text(encoding='utf-8'))
                db.execute("INSERT INTO grants(id,name,digest,accounts,permissions,restrictions) VALUES(?,?,?,?,?,?)",
                           ('abc', 'Codex', digest('legacy'), '["demo-work-gmail"]', '["read"]',
                            '{"demo-work-gmail":["INBOX"]}'))
                db.execute("INSERT INTO profiles VALUES(?,?)", ('Previous', '{"accounts":["demo-work-gmail"]}'))
        finally:
            db.close()
        for _ in range(2):
            upgraded = Store(original, self.key, demo=True)
            grant = upgraded.auth('legacy')
            self.assertEqual(grant['access'], {})
            self.assertFalse(grant['receipts'])
            self.assertEqual(grant['permissions'], ['read'])
            self.assertEqual(grant['restrictions'], {'demo-work-gmail':['INBOX']})
            self.assertEqual(upgraded.profiles(), [{'name':'Previous','accounts':['demo-work-gmail']}])

    def test_only_explicit_pair_and_model(self):
        for change in [dict(tools={}), dict(tools={self.other:'allow'}), dict(default_model='premium'),
                       dict(agents={self.agent:'anything'}), dict(agents={'unknown':'allow'}),
                       dict(agent_tools={'ghost':[self.tool]}), dict(extras=True), dict(default_agent=None)]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.store.create_grant('Client', [], [], access={**self.access, **change})
        grant = self.store.create_grant('Client', [], [], access=self.access)
        self.assertEqual(self.store.auth(grant['token'])['access'], self.access)
        self.assertEqual(self.store.accounts(self.store.auth(grant['token'])), [])
        with self.store.db() as db:
            agents, tools = registry.selected(db, self.access)
        self.assertEqual([x['id'] for x in tools], [self.tool])
        self.assertNotIn('synthetic-secret', json.dumps(agents))
        self.assertNotIn(b'synthetic-secret', self.path.read_bytes())
        with self.assertRaises(InvalidToken):
            _verify_db_and_key(self.path, Fernet.generate_key())

    def test_independent_removal_and_reinstall(self):
        grant = self.store.create_grant('Client', ['demo-personal-gmail'], ['read'], access=self.access)
        self.store.save_profile('Saved', [], [], access=self.access)
        self.store.disconnect('demo-personal-gmail')
        self.assertEqual(self.store.auth(grant['token'])['permissions'], [])
        registry.remove(self.store, self.agent, 'agent')
        self.assertNotEqual(self.install_agent(), self.agent)
        for access in (self.store.auth(grant['token'])['access'], self.store.profiles()[0]['access']):
            self.assertEqual(access['agents'], {})
            self.assertEqual(access['tools'], {self.tool:'allow'})
            self.assertFalse(access['default_agent'])
        registry.remove(self.store, self.source, 'source')
        self.assertEqual(self.store.profiles(), [])
        with self.assertRaises(Denied):
            self.store.auth(grant['token'])

    def test_disconnect_preserves_remaining_profile_and_detects_mode_without_accounts(self):
        self.store.save_profile('Template',['demo-work-gmail','demo-personal-gmail'],['read'],
                                {'demo-work-gmail':['INBOX']}, access=self.access)
        self.store.disconnect('demo-work-gmail')
        profile, = self.store.profiles()
        self.assertEqual(profile['accounts'],['demo-personal-gmail'])
        self.assertEqual(profile['restrictions'],{})
        self.assertEqual(profile['access'],self.access)
        for a in self.store.accounts():
            self.store.disconnect(a['id'])
        self.assertTrue(self.store.has_mode('demo'))
        self.assertFalse(self.store.has_mode('live'))
        self.assertFalse(self.store.profiles()[0]['permissions'])
        from everythingmcp.desktop import LocalServer
        with self.assertRaises(RuntimeError):
            LocalServer(self.path, self.key, port=0, demo=False)

    def test_only_one_recovery_coordinator(self):
        from everythingmcp.tasks import service_lease
        with service_lease(self.path):
            with self.assertRaisesRegex(RuntimeError, 'Another Hitch'):
                with service_lease(self.path):
                    self.fail('unexpected reuse')
        with service_lease(self.path):
            pass
