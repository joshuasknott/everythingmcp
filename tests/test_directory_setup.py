"""Registry setup through the real local owner API, with isolated registry responses."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet
import httpx

from everythingmcp import registry, tool_sources
from everythingmcp.store import Store
from http_fixture import LiveServer
from test_browser import OWNER, _resolve_chromium, expect, sync_playwright
from test_public_directories import ACP_ROW, MCP_SERVER, RUNNERS, mcp_entry


@unittest.skipUnless(sync_playwright, 'Playwright required')
class DirectorySetup(unittest.TestCase):
    def setUp(self):
        path, available = _resolve_chromium()
        if not available:
            self.skipTest('Chromium required')
        self.enterContext(patch('everythingmcp.clients.installed_agents', return_value={}))
        self.enterContext(patch('everythingmcp.directories._runners', return_value=RUNNERS))
        self.read = self.enterContext(patch('everythingmcp.directories._load'))
        self.discover = self.enterContext(patch('everythingmcp.tool_sources.discover'))
        self.probe = self.enterContext(patch('everythingmcp.management.agents.probe_profile'))
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.store = Store(Path(directory) / 'empty.sqlite', Fernet.generate_key())
        server = LiveServer(self.store, OWNER)
        self.addCleanup(server.close)
        pw = self.enterContext(sync_playwright())
        browser = pw.chromium.launch(headless=True, executable_path=path)
        self.addCleanup(browser.close)
        self.page = page = browser.new_page(viewport=dict(width=1440, height=900))
        self.errors = []
        page.on('pageerror', lambda err: self.errors.append(str(err)))
        page.set_default_timeout(5000)
        page.goto(server.base + '/#agents')
        page.locator('#ownerToken').fill(OWNER)
        page.locator('#loadOwner').click()
        self.form = page.locator('#setup-dialog')
        self.confirm = page.locator('#confirm-dialog')

    def inspect(self, dialog, state):
        self.assertFalse(self.errors)
        self.assertTrue(dialog.evaluate('d => d.scrollWidth <= d.clientWidth'), state)
        self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), state)

    def test_acp_recovery_and_pinned_draft(self):
        self.page.locator('#tab-agents').click()
        self.page.get_by_role('button', name='ACP registry', exact=True).click()
        self.read.assert_not_called()
        query = self.form.get_by_label('Agent name')
        query.fill('checkout')
        search = self.form.get_by_role('button', name='Search registry')
        self.read.side_effect = httpx.ConnectError('private-secret')
        search.click()
        expect(self.form).to_contain_text('Registry unavailable')
        expect(self.form).not_to_contain_text('private-secret')
        self.inspect(self.form, 'directory-error')
        self.read.side_effect = None
        self.read.return_value = dict(agents=[ACP_ROW])
        search.click()
        self.form.get_by_text('Review assistant · 2.0.1').click()
        expect(self.form).to_contain_text('@fixture/review@2.0.1')
        expect(self.form).not_to_contain_text('do-not-import')
        self.inspect(self.form, 'directory-acp')
        self.form.get_by_role('button', name='Review package').click()
        expect(self.form.get_by_label('Connection name')).to_have_value('Review assistant')
        args = self.form.get_by_label('Arguments')
        self.assertIn('@fixture/review@2.0.1\n--acp', args.input_value())
        expect(self.form.get_by_label('Agent or provider')).to_be_disabled()
        self.page.set_viewport_size(dict(width=390, height=844))
        self.inspect(self.form, 'directory-acp-mobile')
        self.form.get_by_role('button', name='Review connection').click()
        expect(self.confirm).to_contain_text('--ignore-scripts')
        self.inspect(self.confirm, 'directory-package')
        self.confirm.get_by_role('button', name='Add profile').click()
        expect(self.page.locator('#agent-list')).to_contain_text('Review assistant')
        self.probe.assert_not_called()
        self.discover.assert_not_called()
        self.read.assert_awaited_with('acp', {})
        self.assertFalse(self.store.grants())

    def test_mcp_public_only_review_and_pagination(self):
        self.page.set_viewport_size(dict(width=390, height=844))
        self.page.locator('#tab-tools').click()
        self.page.get_by_role('button', name='MCP registry', exact=True).click()
        query = self.form.get_by_label('Server name')
        query.fill('connector')
        self.read.assert_not_called()
        self.read.return_value = dict(servers=[mcp_entry()], metadata=dict(nextCursor='next-row'))
        self.form.get_by_role('button', name='Search registry').click()
        expect(self.form).to_contain_text('1 listing')
        self.read.return_value = dict(servers=[mcp_entry(dict(MCP_SERVER, title='Second connector',
                                      name='io.github.fixture/another'))])
        self.form.get_by_role('button', name='Show more').click()
        expect(self.form).to_contain_text('2 listings')
        self.form.get_by_text('Public connector · 1.0.5').click()
        expect(self.form).not_to_contain_text('do-not-import')
        self.inspect(self.form, 'directory-mcp-mobile')
        self.form.get_by_role('button', name='Review server').click()
        expect(self.form.get_by_label('Server URL')).to_have_value('https://tools.example/mcp')
        self.form.get_by_role('button', name='Back to results').click()
        self.form.get_by_role('button', name='Review package').click()
        self.assertIn('@fixture/connector@1.0.5', self.form.get_by_label('Arguments').input_value())
        self.form.get_by_role('button', name='Back to results').click()
        self.form.get_by_role('button', name='Review server').click()
        self.assertEqual(self.read.await_count, 2)
        self.form.get_by_role('button', name='Review connection').click()
        expect(self.confirm).to_contain_text('public HTTPS')
        self.inspect(self.confirm, 'directory-public-only')
        self.discover.assert_not_called()
        self.discover.return_value = dict(kind='http', tools=[tool_sources.descriptor(
            'connector', 'Example tool', dict(type='object'))])
        self.confirm.get_by_role('button', name='Connect source').click()
        expect(self.page.locator('#source-list')).to_contain_text('Public connector')
        self.discover.assert_called_once()
        config = self.discover.call_args.args[0]
        self.assertTrue(config['public_only'])
        self.assertEqual(config['token'], '')
        self.assertFalse(self.store.grants())
        with self.store.db() as db:
            item, = db.execute('SELECT id FROM hitch_connections')
            self.assertTrue(registry.profile(self.store, db, item['id'])['public_only'])
