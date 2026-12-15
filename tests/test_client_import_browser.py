"""Drive setup on a desktop and phone viewport against isolated profile files."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet

from everythingmcp import clients, client_transfer
from everythingmcp.store import Store
from http_fixture import LiveServer
from test_browser import OWNER, _resolve_chromium, expect, sync_playwright, PlaywrightError


@unittest.skipUnless(sync_playwright, 'Playwright unavailable')
class ImportBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stack = ExitStack()
        cls.addClassCleanup(stack.close)
        engine = os.getenv('HITCH_TEST_BROWSER', 'chromium')
        executable, available = _resolve_chromium() if engine == 'chromium' else (None, True)
        if not available:
            raise unittest.SkipTest('Install a browser for Playwright')
        runtime = stack.enter_context(sync_playwright())
        try:
            cls.browser = getattr(runtime, engine).launch(headless=True, executable_path=executable)
        except PlaywrightError as error:
            if "Executable doesn't exist" in str(error):
                raise unittest.SkipTest(f'Install Playwright {engine}')
            raise
        stack.callback(cls.browser.close)

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.store = Store(str(self.home/'local.db'), Fernet.generate_key())
        self.server = LiveServer(self.store, OWNER)
        self.addCleanup(self.server.close)
        original = clients._path
        discover = clients.discover
        transfer = client_transfer.manage
        self.enterContext(patch.object(clients, '_path', side_effect=lambda name, _: original(name, self.home)))
        self.enterContext(patch.object(clients, 'discover', side_effect=lambda: discover(self.home, find={}.get)))
        self.enterContext(patch.object(clients, 'installed_agents', return_value={}))
        self.enterContext(patch.object(client_transfer, 'manage',
                          side_effect=lambda *args: transfer(*args, home=self.home)))
        self.page = self.browser.new_page(viewport={'width':1440, 'height':920})
        self.addCleanup(self.page.close)
        self.errors = []
        self.page.on('pageerror', lambda error: self.errors.append(str(error)))
        self.page.set_default_timeout(8000)
        self.page.goto(self.server.base)
        self.page.locator('#ownerToken').fill(OWNER)
        self.page.locator('#loadOwner').click()
        expect(self.page.locator('#owner-session-chip')).to_contain_text('Owner unlocked')
        self.page.locator('#open-connect-ai').click()
        self.modal = self.page.locator('#connect-ai-dialog')
        self.dialog = self.page.locator('#setup-dialog')

    def check_width(self, dialog, name):
        self.assertLessEqual(dialog.evaluate('element => element.scrollWidth - element.clientWidth'), 0)
        self.assertLessEqual(dialog.locator('[id$="-body"]').first.evaluate(
            'element => element.scrollWidth - element.clientWidth'), 0)
        self.assertEqual(self.errors, [])
        if location := os.getenv('HITCH_CLIENT_TEST_SHOTS'):
            self.page.screenshot(path=Path(location)/(name + '.png'))

    def confirm(self, label):
        panel = self.page.locator('#confirm-dialog')
        panel.get_by_role('button', name=label, exact=True).click()
        expect(panel).not_to_be_visible()

    def test_client_picker_and_copilot_user_file(self):
        picker = self.modal.get_by_role('searchbox')
        expect(picker).to_be_visible()
        self.check_width(self.modal, 'desktop-setup')
        picker.fill('GitHub')
        copilot = self.modal.locator('[data-client="copilot"]')
        copilot.click()
        self.page.set_viewport_size({'width':375,'height':812})
        add = self.modal.get_by_role('button', name='Configure VS Code · Copilot')
        expect(add).to_be_visible()
        self.check_width(self.modal, 'mobile-setup')
        add.click()
        self.confirm('Cancel')
        path = self.home/'.copilot/mcp-config.json'
        self.assertFalse(path.exists())
        add.click()
        self.confirm('Add endpoint')
        expect(self.modal).to_contain_text('VS Code · Copilot configured.')
        self.assertEqual(json.loads(path.read_text())['mcpServers']['hitch'],
                         {'url':self.server.base + '/mcp', 'type':'http'})
        picker.fill('ChatGPT')
        self.modal.locator('[data-client="chatgpt"]').click()
        expect(self.modal).to_contain_text('cannot reach this local address')
        expect(self.modal.locator('.snippet-box pre')).to_have_count(0)
        self.check_width(self.modal, 'mobile-hosted')

    def test_scan_paste_recovery_cancel_and_reviewed_real_stdio_install(self):
        script = self.home/'fixture.py'
        marker = script.with_suffix('.started')
        script.write_text('from pathlib import Path\n'
                          'Path(__file__).with_suffix(".started").write_text("reviewed")\n'
                          'from mcp.server.fastmcp import FastMCP\n'
                          'mcp = FastMCP("Imported test server")\n'
                          '@mcp.tool()\ndef notes() -> str:\n    return "ok"\n'
                          'mcp.run(transport="stdio")\n')
        config = self.home/'.cursor/mcp.json'
        config.parent.mkdir()
        original = json.dumps({'mcpServers':{
            'secret-alias':{'url':'https://tools.example.org/mcp','headers':{'Authorization':'secret-token'}},
            'browser':{'command':sys.executable,'args':[str(script)],'env':{'MY_KEY':'secret-value'}},
        }})
        config.write_text(original)
        self.modal.get_by_role('button', name='Import from another app').click()
        self.dialog.locator('summary').click()
        paste = self.dialog.locator('textarea')
        paste.fill('{broken')
        check = self.dialog.get_by_role('button', name='Check configuration')
        check.click()
        expect(self.dialog).to_contain_text('Use JSON, JSONC or TOML')
        expect(paste).to_have_value('')
        paste.fill('[mcp_servers.example]\nurl="https://tools.example.org/mcp"')
        check.click()
        expect(self.dialog).to_contain_text('1 entry found')
        self.dialog.get_by_role('button', name='Find local connections').click()
        expect(self.dialog).to_contain_text('2 entries found')
        self.check_width(self.dialog, 'desktop-import')
        self.page.set_viewport_size({'width':390,'height':844})
        self.check_width(self.dialog, 'mobile-import')
        for value in ('secret-', str(script), 'https://tools.example.org'):
            expect(self.dialog).not_to_contain_text(value)
        self.dialog.locator('.import-row').first.get_by_role('button').click()
        expect(self.dialog.get_by_label('Server URL')).to_have_value('https://tools.example.org/mcp')
        expect(self.dialog.get_by_label('Bearer token')).to_have_value('')
        self.dialog.get_by_role('button', name='Back to results').click()
        self.dialog.get_by_role('searchbox').fill('browser')
        self.dialog.get_by_role('button', name='Review Browser').click()
        expect(self.dialog.get_by_label('Executable')).to_have_value(sys.executable)
        expect(self.dialog.get_by_label('Arguments')).to_have_value(str(script))
        expect(self.dialog).not_to_contain_text('secret-value')
        expect(self.dialog).to_contain_text('environment variables')
        self.check_width(self.dialog, 'mobile-review')
        self.dialog.get_by_role('button', name='Review connection').click()
        self.confirm('Cancel')
        self.assertFalse(marker.exists())
        self.dialog.get_by_role('button', name='Review connection').click()
        self.confirm('Connect source')
        expect(self.dialog).not_to_be_visible(timeout=20000)
        self.assertTrue(marker.exists())
        self.assertEqual(config.read_text(), original)
        self.assertEqual(self.store.grants(), [])
        self.assertEqual(self.page.evaluate('[localStorage.length,sessionStorage.length]'), [0, 0])
        self.assertEqual(self.errors, [])
