"""Two isolated installations with unrelated keys and no paid or provider calls."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet

from everythingmcp import agents, budgets, management, oauth_apps, portable, registry, sources
from everythingmcp.backup import _verify_db_and_key
from everythingmcp.store import Store
from everythingmcp.tasks import Runtime

PASS = 'Fixture-only distinct passphrase 46!'
OWNER = 'fixture-owner-token-2000'
API_KEY = 'synthetic-api-key-example'
CLIENT_SECRET = 'synthetic-client-secret-example'
PAT = 'ghp_' + 'f' * 36


def transfer(runtime, action, **data):
    return management.manage(runtime, 'portable', dict(confirm=True, action=action, **data), OWNER)


def agent(runtime, label, **fields):
    config = agents.validate_profile(dict(kind='openai', model='fixture', models=['fixture','other'],
                                          api_key=API_KEY, max_output_tokens=64, **fields))
    return registry.install(runtime.store, 'agent', label, config, agents.public_profile(config))


def limit(runtime, target, **fields):
    view = budgets.manage(runtime.store, dict(id=target), save=False)
    return budgets.manage(runtime.store, dict(id=target, revision=view['revision'], confirm=True,
                                               policy={**view['policy'], **fields}), save=True)


class PortableSetup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.key = Fernet.generate_key()
        self.first = Runtime(Store(self.root/'first.db', Fernet.generate_key()), 'http://127.0.0.1:8701')
        self.second = Runtime(Store(self.root/'second.db', self.key), 'http://127.0.0.1:8702')
        self.addCleanup(self.first.close)
        self.addCleanup(self.second.close)
        self.target = agent(self.first, 'Analysis')

    def export(self, *, credentials=False, launch=False):
        available = transfer(self.first, 'inventory')['available']
        selected = [dict(id=x['id'], credentials=credentials, launch=launch) for x in available]
        return transfer(self.first, 'export', passphrase=PASS, selected=selected)['content']

    def stage(self, content, *, credentials=False, launch=False):
        preview = transfer(self.second, 'preview', content=content, passphrase=PASS)
        selected = [dict(id=x['id'], credentials=credentials, launch=launch) for x in preview['entries']]
        result = transfer(self.second, 'stage', review=preview['review'], selected=selected)
        self.assertEqual(result['count'], len(selected))
        with self.assertRaisesRegex(ValueError, 'expired'):
            transfer(self.second, 'stage', review=preview['review'], selected=selected)
        return {entry['label']:entry['id'] for entry in transfer(self.second, 'inventory')['staged']}

    def fixtures(self):
        store = self.first.store
        app = oauth_apps.manage(store, 'oauth_app_add', dict(confirm=True, family='GOOGLE',
                                client_id='sample-client-id', client_secret=CLIENT_SECRET, label='Work login'))
        store._save_account('gdocs', 'Docs', 'private-address@example.org', ['search','read'],
                            dict(access_token='oauth-access-example', refresh_token='oauth-refresh-example',
                                 expires=999999999, oauth_app=app['id']))
        store._save_account('github', 'GitHub', 'private-code', ['search','read','comment'],
                            dict(access_token=PAT))
        store._save_account('postgresql', 'Database', 'private-db', ['search','read'],
                            dict(access_token=dict(source='postgresql',
                                 settings={'host':'db.example.org', 'password':'private-db-value'})))
        acp = agents.validate_profile(dict(kind='acp', command=sys.executable, args=['agent.py'],
                                              env={'PRIVATE_NAME':'environment-secret'}))
        registry.install(store, 'agent', 'Local', acp, agents.public_profile(acp))
        tool = dict(kind='http', url='https://tool.example.org/mcp', timeout=50,
                    oauth=dict(refresh_token='tool-secret-refresh', access_token='tool-secret-access'))
        registry.install(store, 'source', 'Tools', tool, dict(kind='http', tools=[]))
        store.create_grant('private-app-name', [], [], access={'agents': {self.target: 'allow'}})

    def test_do_not_export_openapi_webhook_definitions_or_destinations(self):
        for kind in ('openapi', 'webhook'):
            item = dict(kind=kind, url='https://example.org/private-route', token='fixture-only')
            registry.install(self.first.store, 'source', kind, item, dict(kind=kind, tools=[]))
        available = transfer(self.first, 'inventory')['available']
        self.assertEqual([row['id'] for row in available], [self.target])

    def test_no_credentials_or_authority_by_default_renewal_requires_new_secret(self):
        self.fixtures()
        with patch('socket.create_connection') as connect, patch('subprocess.Popen') as launch:
            content = self.export()
            self.assertTrue(content.startswith('HITCH-SETUP-1.'))
            self.assertNotIn('Analysis', content)
            self.assertNotEqual(content, self.export())
            raw = str(portable._decrypt(content, PASS.encode(), OWNER))
            for secret in (API_KEY, CLIENT_SECRET, PAT, 'oauth-access-example', 'oauth-refresh-example',
                           'private-address', 'private-app-name', 'private-db-value', 'PRIVATE_NAME',
                           'tool-secret-refresh', 'tool-secret-access', 'environment-secret', 'agent.py'):
                self.assertNotIn(secret, raw)
            ids = self.stage(content)
            self.assertEqual(len(ids), 7)
            self.assertEqual(self.second.store.accounts(), [])
            self.assertEqual(self.second.store.grants(), [])
            self.assertFalse(transfer(self.second, 'inventory')['available'])
            doc = transfer(self.second, 'inspect', id=ids['Docs'])
            self.assertEqual(doc['settings']['applicationLabel'], 'Work login')
            acp = transfer(self.second, 'inspect', id=ids['Local'])
            self.assertNotIn('command', acp['settings'])
            with self.assertRaises(ValueError):
                transfer(self.second, 'restore', id=ids['Analysis'])
            result = transfer(self.second, 'restore', id=ids['Analysis'], provided={'api_key':'new-key'})
            with self.second.store.db() as db:
                profile = registry.profile(self.second.store, db, result['id'])
                self.assertEqual(profile['api_key'], 'new-key')
                self.assertEqual(profile['models'], ['fixture', 'other'])
            self.assertEqual(self.second.store.grants(), [])
            connect.assert_not_called()
            launch.assert_not_called()

    def test_explicit_secret_choices_decrypt_only_after_selection_and_rebind_to_destination(self):
        self.fixtures()
        content = self.export(credentials=True, launch=True)
        raw = str(portable._decrypt(content, PASS.encode(), OWNER))
        self.assertIn('agent.py', raw)
        for hidden in ('environment-secret','tool-secret-access','oauth-refresh-example','private-app-name'):
            self.assertNotIn(hidden, raw)
        ids = self.stage(content, credentials=True, launch=True)
        for label, identity in ids.items():
            detail = transfer(self.second, 'inspect', id=identity)
            for secret in (API_KEY, CLIENT_SECRET, PAT, 'private-db-value', 'oauth-refresh-example'):
                self.assertNotIn(secret, str(detail))
                self.assertNotIn(secret.encode(), self.second.store.path.read_bytes())
        _verify_db_and_key(self.second.store.path, self.key)
        result = transfer(self.second, 'restore', id=ids['Analysis'])
        self.assertNotEqual(result['id'], self.target)
        with self.second.store.db() as db:
            self.assertEqual(registry.profile(self.second.store, db, result['id'])['api_key'], API_KEY)
        registration = transfer(self.second, 'restore', id=ids['Work login'])
        self.assertEqual(oauth_apps.lookup(self.second.store, registration['id'], 'GOOGLE')[1], CLIENT_SECRET)
        with patch.object(self.second.store.adapter('github'), 'identity', return_value='new-identity') as identify:
            transfer(self.second, 'restore', id=ids['GitHub'])
            identify.assert_called_once_with(PAT)
        self.assertEqual(self.second.store.accounts()[0]['capabilities'], ['search','read'])
        with patch.object(sources.ADAPTERS['postgresql'], 'authorize',
                          return_value=('test-db', {'source':'postgresql'})) as authorize:
            transfer(self.second, 'restore', id=ids['Database'])
            self.assertEqual(authorize.call_args.args[0]['password'], 'private-db-value')
        self.assertEqual(self.second.store.grants(), [])

    def test_tampering_expiry_cross_install_and_stripping_private_inputs(self):
        content = self.export(credentials=True)
        for bad, phrase in [(content, 'different fixture passphrase'),
                            (content[:100] + 'X' + content[101:] + 'AA', PASS),
                            (content.replace('SETUP-1','SETUP-2'), PASS), ('x'*901000, PASS)]:
            with self.assertRaises(ValueError) as error:
                transfer(self.second, 'preview', content=bad, passphrase=phrase)
            self.assertNotIn(phrase, str(error.exception))
        for weak in ('short', 'a'*20, OWNER):
            with self.assertRaises(ValueError):
                transfer(self.first, 'export', passphrase=weak, selected=[{'id':self.target}])
        info = transfer(self.second, 'preview', content=content, passphrase=PASS)
        self.assertNotIn(API_KEY, str(info))
        self.assertNotIn(API_KEY, str(self.second._portable_previews))
        choice = info['entries'][0]['id']
        with self.assertRaises(ValueError):
            transfer(self.first, 'stage', review=info['review'], selected=[dict(id=choice)])
        with patch('time.monotonic', return_value=1e12), self.assertRaises(ValueError):
            transfer(self.second, 'stage', review=info['review'], selected=[dict(id=choice)])
        transfer(self.second, 'discard', review=info['review'])
        self.assertEqual(transfer(self.second, 'inventory')['staged'], [])
        ids = self.stage(content)
        self.assertFalse(transfer(self.second, 'inspect', id=ids['Analysis'])['credentials'])
        transfer(self.second, 'remove', id=ids['Analysis'])
        self.assertFalse(transfer(self.second, 'inventory')['staged'])

    def test_restore_budget_limits_and_account_for_current_month_once(self):
        backup = agent(self.first, 'Backup')
        limit(self.first, self.target, monthly_tasks=1, route='coding', tier='preferred',
              input_rate='1', output_rate='1', monthly_usd='10', provider_usd='5')
        limit(self.first, backup, input_rate='1', output_rate='2', tier='backup', route='coding')
        with self.first.store.db() as db:
            db.execute("INSERT INTO hitch_usage(task,connection,provider,estimate) VALUES('history',?,'openai',4000000)",
                       (self.target,))
        ids = self.stage(self.export())
        new = {}
        for name in ('Analysis', 'Backup'):
            restored = transfer(self.second, 'restore', id=ids[name], provided={'api_key':'restored'})
            new[name] = restored['id']
            view = budgets.manage(self.second.store, restored, save=False)
            self.assertEqual(view['policy']['route'], 'coding')
            self.assertEqual(view['policy']['provider_usd'], '5')
            self.assertEqual(view['provider_total'], '4')
        view = limit(self.second, new['Analysis'], tier='backup')
        self.assertEqual(view['months'][0]['tasks'], 1)
        self.assertEqual(view['months'][0]['usd'], '4')
        with self.second.store.db() as db:
            restored = registry.catalog(db)[0][new['Analysis']]
            with self.assertRaisesRegex(budgets.Limit, 'task limit'):
                budgets.quote(db, restored, 'no dispatch')
            next_month = db.execute("SELECT unixepoch('now','start of month','+1 month')").fetchone()[0]
            self.assertIsNotNone(budgets.quote(db, restored, 'review next month', now=next_month))
            self.assertEqual(0, db.execute('SELECT count(*) FROM hitch_tasks').fetchone()[0])
            self.assertEqual(0, db.execute("SELECT count(*) FROM hitch_usage WHERE task='history'").fetchone()[0])

    def test_duplicate_labels_and_conflicts_leave_existing_grants_and_settings_alone(self):
        limit(self.first, self.target, input_rate='1', output_rate='2', provider_usd='3')
        current = agent(self.second, 'Analysis')
        limit(self.second, current, input_rate='1', output_rate='2', provider_usd='8')
        before = self.second.store.create_grant('Original', [], [], access={'agents': {current:'allow'}})
        ids = self.stage(self.export(credentials=True), credentials=True)
        with self.assertRaisesRegex(ValueError, 'unique'):
            transfer(self.second, 'restore', id=ids['Analysis'])
        with self.assertRaisesRegex(ValueError, 'monthly limit'):
            transfer(self.second, 'restore', id=ids['Analysis'], label='New incoming')
        self.assertEqual(len(transfer(self.second, 'inventory')['staged']), 1)
        limit(self.second, current, provider_usd='1')
        result = transfer(self.second, 'restore', id=ids['Analysis'], label='New incoming')
        self.assertEqual(budgets.manage(self.second.store, result, save=False)['policy']['provider_usd'], '1')
        self.assertEqual(self.second.store.auth(before['token'])['access']['agents'], {current:'allow'})

    def test_hostile_package_fields_invalid_amounts_and_concurrent_activation(self):
        original, = portable._decrypt(self.export(credentials=True), PASS.encode(), OWNER)
        for forged in (dict(original, grants=[]), dict(original, private={'api_key':OWNER}),
                       dict(original, settings={'kind':'acp','command':'untrusted'}),
                       dict(original, limits=dict(original['limits'], total=-1)),
                       dict(original, limits=dict(original['limits'], policy={'monthly_tasks':-2}))):
            encrypted = portable._encrypt([forged], PASS.encode())
            with self.assertRaises(ValueError):
                transfer(self.second, 'preview', content=encrypted, passphrase=PASS)
        ids = self.stage(self.export(credentials=True), credentials=True)

        def attempt(name):
            try:
                return transfer(self.second, 'restore', id=ids['Analysis'], label=name)
            except ValueError:
                return None

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(attempt, ['First','Second']))
        self.assertEqual(sum(1 for result in results if result), 1)
        self.assertEqual(len(transfer(self.second, 'inventory')['available']), 1)

    def test_confirmation_and_service_restrictions(self):
        for kind in ('tool_mapping', 'webhook_inbox'):
            self.first.store._save_account(kind, 'Local only', 'test-identity', ['search','read'],
                                           {'access_token':'installation-specific'})
        self.assertEqual([row['id'] for row in transfer(self.first, 'inventory')['available']], [self.target])
        with self.assertRaises(ValueError):
            management.manage(self.first, 'portable', dict(action='inventory'), OWNER)
        with patch.object(self.second, 'enabled', False), self.assertRaises(ValueError):
            transfer(self.second, 'inventory')
        with patch.object(self.second.store, 'demo', True), self.assertRaises(ValueError):
            transfer(self.second, 'inventory')
        with patch.object(self.second.store, 'team_policy', {}), self.assertRaises(ValueError):
            transfer(self.second, 'inventory')
