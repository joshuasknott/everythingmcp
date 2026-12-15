"""Local sources and privacy boundaries with disposable files and SQLite snapshots."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from cryptography.fernet import Fernet
import test_browser

from everythingmcp import sources
from everythingmcp.adapters import ADAPTERS, ProviderError
from everythingmcp.store import Denied, Store


class LocalAccounts(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.store = Store(str(self.root/'test.sqlite'), Fernet.generate_key())
        self.folder = self.root/'Documents'
        self.folder.mkdir()
        (self.folder/'introduction.md').write_text('Example chapter\nRésumé', encoding='utf-8')
        self.db = self.root/'articles.sqlite'
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute('CREATE TABLE articles(id INTEGER PRIMARY KEY,title TEXT,body TEXT,private TEXT)')
            db.execute('INSERT INTO articles VALUES (1,"New notes","An example chapter","private column")')
            db.execute('CREATE VIEW extra AS SELECT * FROM articles')
            db.execute('CREATE TABLE separate(id INTEGER PRIMARY KEY,title TEXT,body TEXT)')
            db.execute('INSERT INTO separate VALUES (1,"Other notes","Do not disclose")')

    def add(self, provider='local_files', label='My folder', **settings):
        if provider == 'local_files':
            settings.setdefault('path', str(self.folder))
        if provider == 'sqlite':
            settings.setdefault('path', str(self.db))
            settings.setdefault('table', 'articles')
        request = dict(provider=provider, label=label, settings=settings, confirm=True)
        return sources.connect(self.store, request, 'test-owner-secret')['id']

    def grant(self, *ids, permissions=('search','read')):
        return self.store.auth(self.store.create_grant('Reader ' + str(len(ids)), list(ids), list(permissions))['token'])

    def test_separate_grants_search_revoke_and_reconnect(self):
        first = self.add()
        second = self.add('sqlite', 'Research')
        both, reader = self.grant(first, second), self.grant(second, permissions=('search',))
        result = self.store.search(both, 'CHAPTER')
        self.assertEqual({row['account_id'] for row in result['items']}, {first, second}, result['accounts'])
        self.assertEqual({row['account_label'] for row in result['items']}, {'My folder', 'Research'})
        self.assertTrue(all(row['summary'] for row in result['items']))
        self.assertNotIn('private column', json.dumps(result))
        self.assertNotIn(str(self.root), str(result))
        self.assertEqual(self.store.search(reader)['items'][0]['summary'], '')
        with self.assertRaises(Denied):
            self.store.read(reader, second, '1')
        with self.assertRaises(Denied):
            self.store.search(reader, accounts=[first])
        self.store.revoke(reader['id'])
        self.assertEqual(self.store.read(both, second, '1')['summary'], 'An example chapter')
        self.assertTrue(self.store.read(both, first, 'introduction.md')['summary'].endswith('Résumé'))
        self.store.disconnect(second)
        replacement = self.add('sqlite', 'Replacement')
        self.assertNotEqual(second, replacement)
        with self.assertRaises(Denied):
            self.store.read(both, replacement, '1')
        with self.store.db() as db:
            for (cipher,) in db.execute('SELECT secret FROM accounts'):
                self.assertNotIn(str(self.root).encode(), cipher)
            self.assertNotIn(str(self.root), str(db.execute('SELECT * FROM audit').fetchall()))

    def test_no_provider_fallback_or_unconfirmed_settings(self):
        self.assertFalse(sources.ADAPTERS.keys() & ADAPTERS.keys())
        self.assertEqual(len(sources.ADAPTERS), len(sources.catalogue()))
        for provider, adapter in sources.ADAPTERS.items():
            with self.subTest(provider=provider):
                with self.assertRaises(ProviderError):
                    adapter.identity('legacy-token')
        for setting in (dict(extra='*'), dict(path='relative'), dict(path='test-owner-secret'),
                        dict(path=str(self.root)), dict(path='hitch_private')):
            with self.assertRaises((ProviderError, ValueError)):
                self.add(**setting)
        with self.assertRaises(ValueError):
            sources.connect(self.store, dict(provider='local_files', settings={}, label='Files', confirm=1), '')
        self.store.local_extensions = False
        with self.assertRaises(ValueError):
            self.add()

    def test_sensitive_settings_are_refused_in_public_labels(self):
        for name in ('  test-owner-secret  ', 'hitch_credentials', 'Work fixture-password'):
            with self.assertRaises(ValueError):
                self.add('imap',label=name,host='mail.example.test',
                         username='user@example.test',password='fixture-password')
        self.assertEqual(self.store.accounts(), [])

    def test_files_deny_links_traversal_binary_and_hidden(self):
        private = self.root/'private.txt'
        private.write_text('protected')
        os.link(private, self.folder/'link.txt')
        (self.folder/'child').mkdir()
        (self.folder/'child'/'deep.md').write_text('protected')
        (self.folder/'.hidden.md').write_text('protected')
        (self.folder/'binary.txt').write_bytes(b'protected\x00')
        (self.folder/'non-text.txt').write_bytes(b'\xff')
        (self.folder/'large.csv').write_bytes(b'x'*524289)
        (self.folder/'secret.key').write_bytes(b'protected')
        account = self.add()
        app = self.grant(account)
        self.assertEqual([x['title'] for x in self.store.search(app)['items']], ['introduction.md'])
        for native in ('link.txt', 'binary.txt', '.hidden.md', 'child/deep.md', 'secret.key', 'non-text.txt',
                       '../private.txt', '..\\private.txt', str(private), 'large.csv', 'introduction.md:link.txt'):
            with self.subTest(native=native), self.assertRaises(ProviderError):
                self.store.read(app, account, native)
        self.folder.rename(self.root/'Previous')
        self.folder.mkdir()
        (self.folder/'introduction.md').write_text('replacement')
        self.assertEqual(self.store.diagnose(account)['status'], 'unavailable')
        self.assertEqual(self.store.search(app)['accounts'][0]['status'], 'unavailable')

    def test_account_scoped_file_pagination(self):
        for i in range(25):
            (self.folder/f'{i:03}.txt').write_text('file')
        first = self.add()
        other = self.root/'Another'
        other.mkdir()
        second = self.add(path=str(other))
        app = self.grant(first, second)
        result = self.store.search(app, 'file', accounts=[first])
        cursor = result['accounts'][0]['cursor']
        self.assertTrue(cursor)
        self.assertEqual(len(result['items']), 15)
        page = self.store.search(app, 'file', accounts=[first], cursors={first:cursor})
        self.assertEqual(len(page['items']), 10)
        mismatch = self.store.search(app, 'file', accounts=[second], cursors={second:cursor})
        self.assertEqual(mismatch['accounts'][0]['status'], 'unavailable')

    def test_snapshot_only_selects_fixed_columns_and_bound_parameters(self):
        for config in (dict(table='extra'), dict(table='sqlite_master'), dict(path=self.store.path),
                       dict(key='body'), dict(title='private,body'), dict(body='(SELECT 1)'), dict(table='unknown')):
            with self.subTest(config=config), self.assertRaises((ValueError, ProviderError)):
                self.add('sqlite', **config)
        account = self.add('sqlite')
        app = self.grant(account)
        original = self.db.read_bytes()
        for native in ('1 OR 1=1', '01', 'other'):
            with self.assertRaises(ProviderError):
                self.store.read(app, account, native)
        for query in ('%','_','private column','Do not disclose',"' OR 1=1 --"):
            self.assertEqual(self.store.search(app, query)['items'], [])
        self.assertEqual(self.db.read_bytes(), original)
        Path(str(self.db)+'-wal').touch()
        self.assertEqual(self.store.diagnose(account)['status'], 'unavailable')


@unittest.skipUnless(test_browser.sync_playwright, 'Playwright unavailable')
class LocalAccountBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_browser.Browser.setUpClass.__func__(cls)

    def test_prefill_ignores_secrets_and_requires_fresh_input_and_confirmation(self):
        expect = test_browser.expect
        store, server = test_browser.Browser._start_server(self, demo=False, seed=False)
        page = test_browser.Browser._new_page(self, width=390, height=844)
        page.goto(server.base)
        test_browser.Browser._unlock_owner(self, page)
        page.locator('#connect-account').click()
        page.evaluate("""async provider => {
            const {sourceAccountForm} = await import('/ui/source-accounts.js');
            const ui = {ownerCall:()=>{throw Error('unexpected connection')},
                        askConfirm:()=>{throw Error('unexpected approval')}};
            const form = sourceAccountForm(provider, ui, {label:'University',settings:{
                host:'notes.example.test', database:'research', table:'reading',
                user:'reader', password:'must-never-import', port:'1234567', transport:'invalid'}});
            document.querySelector('#connect-dialog').replaceChildren(form);
        }""", sources.ADAPTERS['mysql'].source.definition())
        form = page.locator('.source-account-form')
        expect(form.get_by_label('Account label')).to_have_value('University')
        expect(form.get_by_label('Database host')).to_have_value('notes.example.test')
        expect(form.get_by_label('Database password')).to_have_value('')
        expect(form.get_by_label('Connection security')).to_have_value('Verified TLS')
        expect(form.get_by_label('Port',exact=True)).to_have_value('3306')
        form.get_by_label('Database host').fill('revised.example.test')
        form.get_by_role('button',name='Review account').click()
        self.assertFalse(form.evaluate('f => f.checkValidity()'))
        self.assertFalse(store.accounts())
        test_browser.Browser._assert_no_browser_storage(self,page)

    def test_all_scopes_available_and_password_fields_stay_private(self):
        expect = test_browser.expect
        store, server = test_browser.Browser._start_server(self, demo=False, live_writes=True, seed=False)
        page = test_browser.Browser._new_page(self, width=320, height=720)
        page.goto(server.base)
        test_browser.Browser._unlock_owner(self, page)
        page.locator('#connect-account').click()
        panel = page.locator('#connect-dialog')
        form = panel.locator('.source-account-form')
        for provider in sources.catalogue():
            panel.locator('.readiness-option[data-provider="'+provider['id']+'"]').click()
            expect(form.locator('h3')).to_have_text(provider['name'])
            self.assertLessEqual(panel.evaluate('d => d.scrollWidth - d.clientWidth'),0)
            self.assertLessEqual(form.evaluate('d => d.scrollWidth - d.clientWidth'),0,provider['name'])
            secret_count = sum(f['type']=='password' for f in provider['fields'])
            self.assertEqual(form.locator('input[type=password]').count(),secret_count)
        panel.get_by_label('Find a connector').fill('IMAP with SMTP')
        form.get_by_label('Account label').fill('Work')
        form.get_by_label('IMAP host').fill('mail.example.org')
        form.get_by_label('SMTP host').fill('smtp.example.org')
        form.get_by_label('Email address').fill('work@example.org')
        form.get_by_label('IMAP app password').fill('private-credential-1')
        form.get_by_label('SMTP app password').fill('private-credential-2')
        form.get_by_role('button',name='Review account').click()
        review = page.locator('#confirm-dialog')
        expect(review).to_contain_text('smtp.example.org')
        expect(review).not_to_contain_text('private-credential')
        expect(review).to_contain_text('your approval')
        self.assertLessEqual(review.evaluate('d => d.scrollWidth - d.clientWidth'),0)
        review.get_by_role('button',name='Cancel').click()
        self.assertFalse(store.accounts())
        test_browser.Browser._assert_no_mobile_overflow(self,page)
        test_browser.Browser._assert_no_browser_storage(self,page)

    def test_local_scope_review_error_and_recovery(self):
        expect = test_browser.expect
        store, server = test_browser.Browser._start_server(self, demo=False, seed=False)
        folder = Path(store.path).resolve().parent / 'Shared notes'
        page = self.browser.new_page()
        self.addCleanup(page.close)
        failures, scripts = [], []
        page.on('pageerror', lambda err: scripts.append(str(err)))
        page.on('response', lambda r: failures.append(r.status) if r.status >= 400 and r.status != 401 else None)
        page.goto(server.base)
        test_browser.Browser._unlock_owner(self, page)
        page.locator('#connect-account').click()
        panel = page.locator('#connect-dialog')
        panel.get_by_label('Find a connector').fill('Local files')
        panel.locator('.readiness-option', has_text='Local files').click()
        form = panel.locator('.source-account-form')
        form.get_by_label('Account label').fill('Shared notes')
        form.get_by_label('Folder path').fill(str(folder))
        review = page.locator('#confirm-dialog')
        for width in (1440, 390):
            page.set_viewport_size(dict(width=width, height=844))
            self.assertLessEqual(panel.evaluate('d => d.scrollWidth - d.clientWidth'), 0)
            form.get_by_role('button', name='Review account').click()
            expect(review).to_contain_text(str(folder))
            expect(review).to_contain_text('Read-only')
            self.assertLessEqual(review.evaluate('d => d.scrollWidth - d.clientWidth'), 0)
            review.get_by_role('button', name='Verify and connect').click()
            if width == 1440:
                expect(form.get_by_role('alert')).to_contain_text('unavailable')
                expect(form.get_by_label('Folder path')).to_have_value(str(folder))
                self.assertEqual(store.accounts(), [])
                folder.mkdir()
        expect(panel).not_to_be_visible()
        expect(page.locator('.accounts-list')).to_contain_text('Shared notes')
        self.assertEqual(store.accounts()[0]['capabilities'], ['search', 'read'])
        self.assertFalse(store.grants())
        self.assertEqual(failures, [400])
        self.assertEqual(scripts, [])
        test_browser.Browser._assert_no_mobile_overflow(self, page)
        test_browser.Browser._assert_no_browser_storage(self, page)
