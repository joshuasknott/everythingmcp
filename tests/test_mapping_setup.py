"""Inspect mapped account setup on desktop and mobile, without external services."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet

from everythingmcp.store import Store
from everythingmcp.tasks import Runtime
from http_fixture import LiveServer
from test_browser import OWNER, _resolve_chromium, expect, sync_playwright
from test_tool_mappings import SECRET, api_source


@unittest.skipUnless(sync_playwright, 'Playwright required')
class MappingSetup(unittest.TestCase):
    def inspect(self, dialog, state):
        self.assertFalse(self.errors)
        self.assertTrue(dialog.evaluate('d => d.scrollWidth <= d.clientWidth'), state)
        self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), state)

    def test_review_validation_and_account_isolation(self):
        path, available = _resolve_chromium()
        if not available:
            self.skipTest('Chromium required')
        self.enterContext(patch('everythingmcp.clients.installed_agents', return_value={}))
        invoke = self.enterContext(patch('everythingmcp.tool_sources.invoke'))
        directory = self.enterContext(tempfile.TemporaryDirectory())
        store = Store(Path(directory) / 'owner.sqlite', Fernet.generate_key())
        runtime = Runtime(store, 'http://127.0.0.1:8765')
        try:
            _, tools = api_source(runtime, 'https://support.example')
        finally:
            runtime.close()
        server = LiveServer(store, OWNER)
        self.addCleanup(server.close)
        pw = self.enterContext(sync_playwright())
        browser = pw.chromium.launch(headless=True, executable_path=path)
        self.addCleanup(browser.close)
        self.page = page = browser.new_page(viewport=dict(width=1440, height=900))
        self.errors = []
        page.on('pageerror', lambda err: self.errors.append(str(err)))
        page.set_default_timeout(5000)
        page.goto(server.base + '/#tools')
        page.locator('#ownerToken').fill(OWNER)
        page.locator('#loadOwner').click()
        page.locator('#tab-tools').click()
        page.get_by_role('button', name='Map to account', exact=True).click()
        form = page.locator('#setup-dialog')
        confirm = page.locator('#confirm-dialog')
        form.get_by_label('Account name', exact=True).fill('Support')
        form.get_by_label('Identity shown on results').fill('Test billing')
        self.inspect(form, 'mapping-desktop')
        search = form.get_by_label('Search tool', exact=True)
        self.assertNotIn(tools['send'], search.locator('option').evaluate_all('items=>items.map(i=>i.value)'))
        search.select_option(tools['search'])
        form.get_by_label('Results list').fill('response.items')
        form.get_by_label('Snippet field').fill('body')
        form.get_by_label('Source URL field').fill('href')
        form.get_by_text('More fields, pagination and fixed inputs').click()
        form.get_by_label('Cursor argument').select_option('page')
        form.get_by_label('Next cursor from root').fill('next')
        fixed = form.get_by_label('Fixed inputs', exact=True)
        fixed.fill('invalid')
        review = form.get_by_role('button', name='Review mapping')
        review.click()
        expect(form).to_contain_text('Enter fixed inputs as a JSON object.')
        self.inspect(form, 'mapping-error')
        fixed.fill('{"limit":5}')
        page.set_viewport_size(dict(width=390, height=844))
        form.get_by_label('Read tool', exact=True).select_option(tools['read'])
        form.get_by_label('Item location').fill('entry')
        self.inspect(form, 'mapping-mobile')
        review.click()
        expect(confirm).to_contain_text('receive its full result')
        expect(confirm).not_to_contain_text(SECRET)
        self.inspect(confirm, 'mapping-review')
        self.assertFalse(store.accounts())
        confirm.get_by_role('button', name='Create account').click()
        expect(form).not_to_have_attribute('open', '')
        self.assertFalse(store.grants())
        self.assertEqual(store.accounts()[0]['capabilities'], ['search', 'read'])
        page.locator('#tab-accounts').click()
        expect(page.locator('#directory')).to_contain_text('Test billing')
        self.inspect(page.locator('#directory'), 'mapping-saved')
        invoke.assert_not_called()
