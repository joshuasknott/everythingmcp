"""Two accounts, two authorization clients, no identity or scope bleed."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from cryptography.fernet import Fernet

import test_browser
from everythingmcp import oauth, oauth_apps, management
from everythingmcp.provider import ProviderError
from everythingmcp.tasks import Runtime
from everythingmcp.store import Store


class NamedApplications(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.key = Fernet.generate_key()
        self.store = Store(self.folder / 'apps.sqlite', self.key)
        self.runtime = Runtime(self.store, 'http://127.0.0.1:8765')
        self.manager = oauth.OAuth(self.store, self.runtime.origin)
        self.enterContext(patch.dict(os.environ, EMCP_GOOGLE_CLIENT_ID='legacy',
                                     EMCP_GOOGLE_CLIENT_SECRET='legacy-private'))

    def register(self, name, family='GOOGLE'):
        return management.manage(self.runtime, 'oauth_app_add', {
            'family':family, 'label':name, 'client_id':'client-'+name, 'client_secret':'secret-'+name,
            'confirm':True}, 'local-owner')['id']

    def remove(self, app):
        return management.manage(self.runtime, 'oauth_app_delete', {'id':app,'confirm':True}, 'local-owner')

    def authorize(self, name, app):
        url = self.manager.start('gmail', name, False, app)
        params = parse_qs(urlsplit(url).query)
        self.assertEqual(params['client_id'], ['client-'+name if app else 'legacy'])
        self.assertNotIn('secret', url)
        self.assertNotIn('gmail.send', url)
        return params['state'][0]

    def test_independent_signins_keep_their_client_across_refresh_and_reconnect(self):
        apps = {name:self.register(name) for name in ['university', 'work']}
        apps['installation'] = None
        scopes = ' '.join(oauth.CONFIG['gmail'][3])
        def exchange(provider, args, **options):
            name = args.get('code') or args['refresh_token'].removeprefix('refresh-')
            self.assertEqual(provider, 'gmail')
            self.assertEqual(oauth.config(provider, **options)[:2],
                ('client-'+name, 'secret-'+name) if apps[name] else ('legacy', 'legacy-private'))
            return dict(access_token='bearer-'+name, refresh_token='refresh-'+name, expires_in=1, scope=scopes)
        def identify(token, verified_subject):
            self.assertTrue(verified_subject)
            name = token.removeprefix('bearer-')
            return name+'@example.test', 'sub-'+name
        states = {name:self.authorize(name, app) for name, app in apps.items()}
        with patch.object(oauth,'exchange',side_effect=exchange), \
                patch('everythingmcp.google_mcp.google_identity', side_effect=identify):
            # Complete in a different order, then restart the broker.
            ids = {n:self.manager.finish('gmail', states[n], n) for n in reversed(states)}
            restarted = Store(self.store.path, self.key)
            grant = restarted.create_grant('Editor', [ids['university']], ['search'])
            access = restarted.auth(grant['token'])
            self.assertEqual([a['id'] for a in restarted.accounts(access)], [ids['university']])
            for _ in range(2):
                for account in restarted.accounts():
                    self.assertEqual(restarted._credential(account), 'bearer-'+account['label'])
            manager = oauth.OAuth(restarted, self.runtime.origin)
            url = manager.reconnect(ids['work'])
            params = parse_qs(urlsplit(url).query)
            self.assertEqual(params['client_id'],['client-work'])
            self.assertEqual(manager.finish('gmail',params['state'][0],'work'), ids['work'])
            self.assertEqual(restarted.auth(grant['token']), access)
        with self.assertRaisesRegex(ValueError, 'still uses'):
            self.remove(apps['work'])
        with self.assertRaisesRegex(ValueError, 'different name'):
            self.register('WORK')
        listed = oauth_apps.listing(self.store)
        self.assertEqual([a['accounts'] for a in listed], [1,1])
        public = json.dumps([listed, self.store.accounts(), self.store.audit_log(50), self.store.grants()])
        for text in ['secret-work', 'client-university', 'refresh-work', 'bearer-university']:
            self.assertNotIn(text, public)
            self.assertNotIn(text.encode(), Path(self.store.path).read_bytes())
        self.store.disconnect(ids['work'])
        self.remove(apps['work'])
        self.assertEqual(oauth_apps.listing(self.store)[0]['id'], apps['university'])

    def test_wrong_family_and_deleted_app_do_not_fall_back(self):
        app = self.register('work')
        with self.assertRaises(ProviderError):
            self.manager.start('outlook', 'bad', False, app)
        state = self.authorize('work', app)
        self.remove(app)
        self.register('work')
        with patch.object(oauth, 'build_opener') as network, self.assertRaises(ProviderError):
            self.manager.finish('gmail', state, 'code')
        network.assert_not_called()
        self.assertEqual(self.store.accounts(), [])
        with self.assertRaises(ProviderError):
            self.manager.finish('gmail',state,'retry')
        self.runtime = Runtime(self.store, 'https://broker.example.test')
        with self.assertRaises(ValueError):
            self.register('remote')
        with self.assertRaises(ProviderError):
            oauth_apps.listing(self.store)


@unittest.skipUnless(test_browser.sync_playwright, 'Playwright unavailable')
class ApplicationBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_browser.Browser.setUpClass.__func__(cls)

    def test_add_cancel_and_remove_an_unused_client(self):
        expect = test_browser.expect
        self.enterContext(patch.dict(os.environ, EMCP_GOOGLE_CLIENT_ID='', EMCP_GOOGLE_CLIENT_SECRET=''))
        store, srv = test_browser.Browser._start_server(self, demo=False, seed=False)
        page = test_browser.Browser._new_page(self, width=390, height=844)
        page.goto(srv.base)
        test_browser.Browser._unlock_owner(self, page)
        page.locator('#connect-account').click()
        dialog = page.locator('#connect-dialog')
        dialog.locator('[data-provider="gmail"]').click()
        sign_in = dialog.get_by_role('button', name='Continue with Gmail')
        expect(sign_in).to_be_disabled()
        dialog.get_by_text('Add a sign-in application', exact=True).click()
        upload = dialog.locator('.oauth-apps [type=file]')
        def choose(content):
            upload.set_input_files(dict(name='sample.json', mimeType='application/json', buffer=content))
        choose(b'{}')
        expect(dialog.locator('.oauth-apps [role=alert]')).to_contain_text('Choose a Google')
        sample = dict(web=dict(project_id='Synthetic',client_id='owner.apps.googleusercontent.com',client_secret='local-fixture'))
        choose(json.dumps(sample).encode())
        expect(dialog.get_by_label('Application name')).to_have_value('Synthetic')
        dialog.get_by_role('button',name='Save application').click()
        confirm = page.locator('#confirm-dialog')
        expect(confirm).not_to_contain_text('local-fixture')
        confirm.get_by_role('button',name='Cancel').click()
        self.assertFalse(oauth_apps.listing(store))
        dialog.get_by_role('button',name='Save application').click()
        confirm.get_by_role('button',name='Save sign-in').click()
        expect(sign_in).to_be_enabled()
        expect(dialog.locator('.oauth-apps [type=password]')).to_have_value('')
        self.assertEqual(oauth_apps.listing(store)[0]['label'],'Synthetic')
        self.assertLessEqual(dialog.evaluate('d => d.scrollWidth - d.clientWidth'), 1)
        page.set_viewport_size(dict(width=1440,height=900))
        dialog.get_by_role('button', name='Remove unused application').click()
        confirm.get_by_role('button', name='Remove application').click()
        expect(sign_in).to_be_disabled()
        self.assertFalse(oauth_apps.listing(store))
        self.assertFalse(store.accounts())
        self.assertFalse(store.grants())
        test_browser.Browser._assert_no_browser_storage(self,page)
