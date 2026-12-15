"""Owner setup uses the local catalogue and keeps secrets, previews and saved grants separate."""
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from everythingmcp import registry
import test_browser
from test_api_tools import SPEC

expect=test_browser.expect


@unittest.skipUnless(test_browser.sync_playwright, 'Playwright unavailable')
class ConnectionLibrary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_browser.Browser.setUpClass.__func__(cls)

    def setUp(self):
        self.store, self.srv = test_browser.Browser._start_server(self,demo=False,seed=False)
        page=self.page=test_browser.Browser._new_page(self)
        page.set_default_timeout(6000)
        self.foreign=[]
        page.on('request',lambda req:self.foreign.append(req.url) if not req.url.startswith(self.srv.base+'/') else None)
        page.goto(self.srv.base+'/#overview')
        expect(page.locator('#add-connection')).to_be_hidden()
        test_browser.Browser._unlock_owner(self,page)
        self.dialog=page.locator('#setup-dialog')
        self.search=self.dialog.get_by_role('searchbox')
        self.open()

    def open(self):
        self.page.locator('#add-connection').click()
        expect(self.dialog.locator('.library-footer')).to_contain_text('options')
        self.assertGreaterEqual(self.dialog.locator('.library-result').count(), 125)

    def pick(self,key):
        self.dialog.locator('.library-result[data-key="'+key+'"]').click()

    def capture(self,name,width,height=850):
        page=self.page
        page.set_viewport_size(dict(width=width,height=height))
        for target in ['body','#setup-dialog','#setup-body','.connection-library','.library-results']:
            if page.locator(target).is_visible():
                self.assertLessEqual(page.locator(target).evaluate('e=>e.scrollWidth-e.clientWidth'),1,target)
        if folder:=os.environ.get('HITCH_BUILDER_QA'):
            page.screenshot(path=str(Path(folder)/f'library-{name}-{width}.png'),animations='disabled')

    def tearDown(self):
        self.assertEqual(self.foreign,[])
        test_browser.Browser._assert_no_browser_storage(self,self.page)
        with self.store.db() as db:
            self.assertFalse(registry.catalog(db)[1])
        self.assertFalse(self.store.grants())

    def test_picker_navigation_profile_and_mobile_recovery(self):
        dialog=self.dialog
        expect(self.search).to_be_focused()
        self.capture('start',1350)
        self.capture('start',390)
        self.capture('start',320,620)
        dialog.locator('[data-filter=agents]').click()
        self.search.fill('Gmail')
        expect(dialog.locator('.library-empty')).to_contain_text('No matches')
        dialog.get_by_role('button',name='Search all categories').click()
        self.search.press('ArrowDown')
        expect(dialog.locator('[data-key=gmail]')).to_be_focused()
        self.page.keyboard.press('ArrowUp')
        self.search.fill('iCloud')
        self.capture('accounts',390)
        self.search.press('Enter')
        expect(self.page.locator('#setup-title')).to_have_text('iCloud Calendar')
        dialog.get_by_text('All connections',exact=False).click()
        self.pick('recipe-iCloud Mail')
        dialog.get_by_role('button',name='Continue to account').click()
        account=self.page.locator('#connect-dialog')
        expect(account.get_by_label('IMAP host')).to_have_value('imap.mail.me.com')
        expect(account.get_by_label('IMAP app password')).to_have_value('')
        self.page.locator('#connect-dialog-close').click()
        self.capture('home',390)
        self.open()
        self.search.fill('unlisted service')
        expect(dialog.locator('.library-empty')).to_be_visible()
        self.pick('mcp')
        expect(dialog.get_by_label('Server name')).to_have_value('unlisted service')

    def test_reviewed_preset_and_agent_drafts(self):
        dialog=self.dialog
        self.search.fill('Zoom')
        self.pick('recipe-Zoom')
        self.capture('zoom',1344)
        dialog.get_by_role('button',name='Review settings').click()
        expect(dialog.get_by_label('Server access')).to_have_value('oauth')
        expect(dialog.get_by_label('Scopes')).to_have_value('meeting:read:search')
        expect(dialog.get_by_label('Client ID')).to_be_visible()
        self.page.locator('#setup-close').click()
        self.open()
        self.search.fill('Claude')
        self.pick('claude')
        expect(dialog.locator('.settings-form select').first).to_have_value('claude')
        self.page.locator('#setup-close').click()
        self.open()
        self.search.fill('Telegram')
        self.pick('recipe-Telegram Bot')
        dialog.get_by_role('button',name='Choose operations').click()
        expect(dialog.locator('.api-operation')).to_have_count(3)
        expect(dialog.get_by_label('Authentication')).to_have_value('telegram')

    def test_url_paths_and_local_package(self):
        dialog=self.dialog
        self.search.fill('https://user:pw@example.test/mcp')
        expect(dialog.get_by_role('alert')).to_contain_text('Remove credentials')
        self.search.fill('https://example.test/mcp')
        self.capture('url',390)
        self.pick('url')
        expect(dialog.get_by_label('Server URL')).to_have_value('https://example.test/mcp')
        self.page.locator('#setup-close').click()
        self.open()
        self.search.fill('https://example.test/rpc')
        self.pick('agent')
        expect(dialog.get_by_label('Task endpoint')).to_have_value('https://example.test/rpc')
        self.page.locator('#setup-close').click()
        self.open()
        self.search.fill(r'C:\synthetic\SKILL.md')
        self.pick('file')
        expect(dialog.locator('input').first).to_have_value(r'C:\synthetic\SKILL.md')
        self.page.locator('#setup-close').click()
        with patch('everythingmcp.presets.directories._runners', return_value={'npx':('/usr/bin/node',['/trusted/npx.js'])}):
            self.open()
        self.search.fill('Azure DevOps')
        self.pick('recipe-Azure DevOps')
        next_button=dialog.get_by_role('button',name='Review settings')
        field=dialog.get_by_label('Organization')
        field.fill('--help')
        next_button.click()
        expect(dialog.get_by_role('alert')).to_be_visible()
        field.fill('synthetic')
        next_button.click()
        expect(dialog.get_by_label('Arguments')).to_have_value('/trusted/npx.js\n--yes\n--ignore-scripts\n--registry=https://registry.npmjs.org/\n--\n@azure-devops/mcp@2.11.1\nsynthetic\n--authentication\npat')
        expect(dialog.get_by_label('Variable name')).to_have_value('PERSONAL_ACCESS_TOKEN')
        expect(dialog.get_by_label('Variable value')).to_have_value('')

    def test_openapi_and_import_text(self):
        for name,content in [('sample.yaml',SPEC), ('sample.json',json.dumps({'openapi':'3.1.0','paths':{}}))]:
            self.dialog.locator('input[type=file]').set_input_files(dict(name=name,mimeType='text/plain',buffer=content.encode()))
            expect(self.dialog.get_by_label('JSON or YAML')).to_have_value(content)
            self.page.locator('#setup-close').click()
            self.open()
        self.page.locator('#setup-close').click()
        self.page.locator('#theme').click()
        self.open()
        self.capture('dark',1350)
        self.capture('dark',375)
        self.page.locator('#setup-close').click()
        self.open()
        value='{"mcpServers":{"tools":{"url":"https://example.test/mcp"}}}'
        self.search.fill(value)
        expect(self.dialog.get_by_label('Or paste JSON')).to_have_value(value)
        self.page.locator('#setup-close').click()
        self.open()
        expect(self.search).to_have_value('')
