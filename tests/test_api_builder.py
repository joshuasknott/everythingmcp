"""Interactive connector setup and recovery on desktop and narrow screens."""
import json
import os
from pathlib import Path
import unittest

from everythingmcp import registry
import test_browser
from test_api_tools import SPEC


@unittest.skipUnless(test_browser.sync_playwright, 'Playwright unavailable')
class ApiBuilder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_browser.Browser.setUpClass.__func__(cls)

    def setUp(self):
        self.store, self.server = test_browser.Browser._start_server(self, demo=False, seed=False)
        page = self.browser.new_page(viewport=dict(width=1370,height=920))
        self.addCleanup(page.close)
        self.errors = []
        page.on('pageerror',lambda err:self.errors.append(str(err)))
        self.page = page
        page.set_default_timeout(7500)
        page.goto(self.server.base+'/#overview')
        test_browser.Browser._unlock_owner(self,page)
        page.locator('#api-builder').click()
        self.dialog = page.locator('#setup-dialog')
        self.confirm = page.locator('#confirm-dialog')

    def capture(self, label):
        for width in (1370,390):
            self.page.set_viewport_size(dict(width=width,height=860))
            self.assertLessEqual(self.dialog.evaluate('d=>d.scrollWidth-d.clientWidth'),1)
            self.assertLessEqual(self.page.evaluate('document.body.scrollWidth - innerWidth'),1)
            if folder:=os.environ.get('HITCH_BUILDER_QA'):
                self.page.screenshot(path=str(Path(folder)/f'{label}-{width}.png'),animations='disabled')

    def test_single_path_and_changed_review(self):
        dialog = self.dialog
        expect = test_browser.expect
        dialog.get_by_label('API base URL').fill('https://api.example.test/v1')
        dialog.get_by_label('Path',exact=True).fill('/orders/{id}')
        dialog.get_by_label('Tool name').fill('lookup_order')
        dialog.get_by_label('Description',exact=True).fill('Look up a delivery')
        dialog.get_by_role('button',name='Review operation').click()
        expect(dialog.get_by_role('alert')).to_contain_text('path and query')
        dialog.get_by_role('button',name='Add field').click()
        dialog.get_by_label('Field name').fill('id')
        dialog.get_by_label('Send in').select_option('path')
        self.capture('api-path')
        dialog.get_by_role('button',name='Review operation').click()
        expect(dialog.locator('.api-operation input')).to_be_checked()
        dialog.get_by_role('button',name='Review connection').click()
        expect(self.confirm).to_contain_text('/orders/{id}')
        self.confirm.get_by_role('button',name='Cancel').click()
        with self.store.db() as db:
            self.assertEqual(registry.catalog(db)[1],{})
        dialog.get_by_role('button',name='Review connection').click()
        self.confirm.get_by_role('button',name='Save privately').click()
        expect(dialog).not_to_be_visible()
        expect(self.page.locator('#source-list')).to_contain_text('lookup_order')
        self.assertFalse(self.errors)
        self.assertFalse(self.store.grants())

    def test_import_and_selection_with_secret(self):
        dialog = self.dialog
        expect = test_browser.expect
        dialog.get_by_role('button',name='OpenAPI').click()
        dialog.get_by_label('OpenAPI file').set_input_files(dict(name='schema.yaml',mimeType='text/yaml',buffer=SPEC.encode()))
        expect(dialog.get_by_label('JSON or YAML')).to_have_value(SPEC)
        dialog.get_by_role('button',name='Review operations').click()
        checks = dialog.locator('.api-operation input')
        expect(checks).to_have_count(3)
        expect(dialog).to_contain_text('1 unsupported')
        expect(checks.first).not_to_be_checked()
        checks.nth(1).check()
        expect(dialog.get_by_label('Authentication')).to_have_value('header')
        expect(dialog.get_by_label('Key name')).to_have_value('X-Auth')
        dialog.get_by_label('Credential',exact=True).fill('synthetic-credential-123')
        dialog.locator('.api-operation').first.scroll_into_view_if_needed()
        self.capture('api-select')
        dialog.get_by_role('button',name='Review connection').click()
        expect(self.confirm).to_contain_text('PATCH /issues/{id}')
        expect(self.confirm).not_to_contain_text('synthetic-credential-123')
        self.confirm.get_by_role('button',name='Save privately').click()
        expect(dialog).not_to_be_visible()
        expect(self.page.locator('#source-list')).to_contain_text('updateIssue')
        self.page.locator('#tab-access').click()
        self.page.locator('#access-connect-ai').click()
        tool = self.page.locator('.sharing-choice',has_text='updateIssue')
        expect(tool.locator('option')).to_have_count(2)
        expect(tool).to_contain_text('Ask every time')
        with self.store.db() as db:
            entry, = registry.catalog(db)[1].values()
            self.assertTrue(entry['requires_review'])
            self.assertNotIn('synthetic-credential-123',json.dumps(entry))
        self.assertFalse(self.errors)
        test_browser.Browser._assert_no_browser_storage(self,self.page)
