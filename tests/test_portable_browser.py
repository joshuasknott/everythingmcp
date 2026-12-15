"""Browser transfer, including an actual encrypted download and a fresh host."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet

from everythingmcp import clients, agents, registry
from everythingmcp.store import Store
from http_fixture import LiveServer
from test_browser import OWNER, _resolve_chromium, expect, sync_playwright, PlaywrightError

PASS = 'fixture only browser passphrase 2056'
KEY = 'example-private-api-key'


@unittest.skipUnless(sync_playwright, 'Playwright unavailable')
class PortableBrowser(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        engine = os.getenv('HITCH_TEST_BROWSER', 'chromium')
        executable, available = _resolve_chromium() if engine == 'chromium' else (None, True)
        if not available:
            raise unittest.SkipTest('Install a browser for Playwright')
        runtime = self.enterContext(sync_playwright())
        try:
            browser = getattr(runtime, engine).launch(headless=True, executable_path=executable)
        except PlaywrightError as error:
            if "Executable doesn't exist" in str(error):
                raise unittest.SkipTest(f'Install Playwright {engine}')
            raise
        self.addCleanup(browser.close)
        self.enterContext(patch.object(clients, 'installed_agents', return_value={}))
        self.page = browser.new_page(viewport={'width':1380, 'height':900}, accept_downloads=True)
        self.addCleanup(self.page.close)
        self.page.set_default_timeout(8000)
        self.errors = []
        self.page.on('pageerror', lambda error: self.errors.append(str(error)))
        self.dialog = self.page.locator('#setup-dialog')

    def open(self, store):
        server = LiveServer(store, OWNER)
        self.addCleanup(server.close)
        page = self.page
        page.goto(server.base + '/#overview')
        expect(page.locator('#transfer-setup')).not_to_be_visible()
        page.locator('#ownerToken').fill(OWNER)
        page.locator('#loadOwner').click()
        page.locator('#transfer-setup').click()
        expect(self.dialog.locator('nav, .portable-nav')).to_contain_text('Export')

    def confirm(self, label):
        panel = self.page.locator('#confirm-dialog')
        panel.get_by_role('button', name=label, exact=True).click()
        expect(panel).not_to_be_visible()

    def check(self, name):
        self.assertEqual(self.errors, [])
        self.assertEqual(self.page.evaluate('[sessionStorage.length, localStorage.length]'), [0,0])
        self.assertNotIn(KEY, self.page.content())
        self.assertNotIn(PASS, self.page.content())
        self.assertLessEqual(self.page.locator('#setup-body').evaluate('el=>el.scrollWidth-el.clientWidth'), 0)
        if location := os.getenv('HITCH_CLIENT_TEST_SHOTS'):
            self.page.screenshot(path=Path(location)/(name + '.png'))

    def test_download_import_and_private_restore(self):
        source = Store(self.root/'source.db', Fernet.generate_key())
        target = Store(self.root/'target.db', Fernet.generate_key())
        profile = agents.validate_profile(dict(kind='openai', model='model-fixture', api_key=KEY))
        identity = registry.install(source, 'agent', 'Analyst', profile, agents.public_profile(profile))
        source._save_account('gdocs', 'Work Docs', 'test@example.org', ['search','read'],
                             dict(access_token='test-oauth-access', refresh_token='test-refresh', expires=10))
        source.create_grant('old grant', [], [], access={'agents':{identity:'allow'}})
        self.open(source)
        modal = self.dialog
        select = modal.get_by_label('All settings')
        select.check()
        secrets = modal.get_by_label('Include credentials for Analyst')
        expect(secrets).not_to_be_checked()
        self.check('desktop-export')
        self.page.set_viewport_size({'width':375,'height':812})
        self.check('mobile-export')
        modal.get_by_label('New transfer passphrase').fill(PASS)
        modal.get_by_label('Repeat passphrase').fill('mistyped password')
        save = modal.get_by_role('button',name='Export encrypted file')
        save.click()
        expect(modal).to_contain_text('passphrases do not match')
        modal.get_by_label('Repeat passphrase').fill(PASS)
        save.click()
        self.confirm('Cancel')
        expect(modal).to_be_visible()
        save.click()
        with self.page.expect_download() as downloaded:
            self.confirm('Save encrypted file')
        package = self.root/'settings.hitch'
        downloaded.value.save_as(package)
        raw = package.read_text()
        self.assertNotIn(KEY, raw)
        self.assertNotIn(PASS, raw)
        self.assertNotIn('Analyst', raw)
        self.open(target)
        self.check('mobile-import-package')
        modal.locator('input[type=file]').set_input_files(package)
        password = modal.get_by_label('Transfer passphrase', exact=True)
        password.fill('different passphrase copied')
        open_file = modal.get_by_role('button', name='Review encrypted file')
        open_file.click()
        expect(modal).to_contain_text('Could not open this package')
        expect(password).to_have_value('')
        password.fill(PASS)
        open_file.click()
        modal.get_by_label('All settings').check()
        self.check('mobile-select')
        modal.get_by_role('button', name='Import selected settings').click()
        self.confirm('Import settings')
        inspect = modal.get_by_role('button', name='Review Analyst')
        expect(inspect).to_be_visible()
        self.check('mobile-staged')
        self.assertEqual(target.accounts(), [])
        self.assertEqual(target.grants(), [])
        with target.db() as db:
            self.assertEqual(registry.catalog(db), ({},{}))
        inspect.click()
        self.check('mobile-activate')
        modal.get_by_label('Provider API key').fill('new-private-value')
        modal.get_by_role('button', name='Review setup').click()
        self.confirm('Save privately')
        expect(modal).not_to_contain_text('Analyst')
        self.assertEqual(target.grants(), [])
        with target.db() as db:
            item, = registry.catalog(db)[0].values()
            self.assertEqual(item['model'], 'model-fixture')
            self.assertEqual(registry.profile(target, db, item['id'])['api_key'], 'new-private-value')
        self.page.set_viewport_size({'width':1366,'height':850})
        modal.get_by_role('button', name='Review Work Docs').click()
        expect(modal.get_by_role('button', name='Continue to account setup')).to_be_visible()
        self.check('desktop-activate')
        modal.get_by_role('button', name='Continue to account setup').click()
        account = self.page.locator('#connect-dialog')
        expect(account).to_be_visible()
        expect(account.locator('[data-provider=gdocs]')).to_have_attribute('aria-pressed','true')
        expect(account.get_by_label('Account label')).to_have_value('Work Docs')
        self.assertEqual(target.accounts(), [])
        self.assertEqual(self.errors, [])
