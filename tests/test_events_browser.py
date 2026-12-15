"""Event inbox setup, delivery with the window closed, review and revocation."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
import httpx

from everythingmcp import clients, events
from everythingmcp.store import Store
from http_fixture import LiveServer
from test_browser import OWNER, _resolve_chromium, expect, sync_playwright, PlaywrightError
from test_events import wire, SAMPLE


@unittest.skipUnless(sync_playwright, 'Playwright unavailable')
class EventInboxBrowser(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        engine = os.getenv('HITCH_TEST_BROWSER', 'chromium')
        executable, available = _resolve_chromium() if engine == 'chromium' else (None, True)
        if not available:
            raise unittest.SkipTest('Install a browser for Playwright')
        runtime = self.enterContext(sync_playwright())
        try:
            self.browser = getattr(runtime, engine).launch(headless=True, executable_path=executable)
        except PlaywrightError as error:
            if "Executable doesn't exist" in str(error):
                raise unittest.SkipTest(f'Install Playwright {engine}')
            raise
        self.addCleanup(self.browser.close)
        self.enterContext(patch.object(clients, 'installed_agents', return_value={}))
        self.store = Store(self.root/'server.db', Fernet.generate_key())
        self.server = LiveServer(self.store, OWNER)
        self.addCleanup(self.server.close)
        self.errors = []
        self.http = self.enterContext(httpx.Client(base_url=self.server.base,trust_env=False))

    def unlock(self, width=1366, height=850):
        page = self.page = self.browser.new_page(viewport={'width':width,'height':height})
        page.set_default_timeout(8000)
        page.on('pageerror', lambda error: self.errors.append(str(error)))
        def network(route):
            if route.request.url.startswith(self.server.base+'/'):
                route.continue_()
            else:
                self.errors.append('Attempted external page request')
                route.abort()
        page.route('**/*',network)
        page.goto(self.server.base+'/#overview')
        self.dialog = page.locator('#setup-dialog')
        self.open = page.locator('#event-inboxes')
        expect(self.open).not_to_be_visible()
        page.locator('#ownerToken').fill(OWNER)
        page.locator('#loadOwner').click()
        expect(self.open).to_be_visible()
        return page

    def confirm(self, label):
        panel = self.page.locator('#confirm-dialog')
        panel.get_by_role('button', name=label, exact=True).click()
        expect(panel).not_to_be_visible()

    def check(self, name):
        self.assertEqual(self.errors, [])
        self.assertEqual(self.page.evaluate('[sessionStorage.length, localStorage.length]'),[0,0])
        self.assertLessEqual(self.page.locator('#setup-body').evaluate('el=>el.scrollWidth-el.clientWidth'),0)
        if location := os.getenv('HITCH_CLIENT_TEST_SHOTS'):
            self.page.screenshot(path=Path(location)/(name + '.png'))

    def click(self, label):
        self.dialog.get_by_role('button',name=label,exact=True).click()

    def test_review_flag_refresh_key_revocation_and_removal(self):
        page = self.unlock()
        self.open.click()
        modal = self.dialog
        modal.get_by_label('Inbox name').fill('Checkout alerts')
        modal.get_by_label('On arrival').select_option('match')
        self.click('Create inbox')
        expect(modal).to_contain_text('Enter the phrase')
        modal.get_by_label('Review phrase').fill('checkout')
        self.click('Create inbox')
        self.confirm('Cancel')
        self.assertEqual(self.store.accounts(),[])
        self.check('desktop-event-create')
        self.click('Create inbox')
        self.confirm('Create inbox')
        endpoint = modal.get_by_label('Local delivery URL').input_value()
        self.assertTrue(endpoint.startswith(self.server.base + '/events/'))
        path = urlsplit(endpoint).path
        password = modal.get_by_label('Signing key')
        expect(password).to_have_attribute('type','password')
        key = password.input_value()
        self.assertTrue(key.startswith('hevt_'))
        self.click('Show key')
        expect(password).to_have_attribute('type','text')
        self.click('Hide key')
        self.check('desktop-event-issued')
        self.click('Finish setup')
        expect(modal).to_contain_text('No saved events')
        expect(password).to_have_count(0)
        page.close()
        event = dict(SAMPLE,title='Checkout <img src="https://example.org/not-an-image">',
                     body='Review this <script>alert(1)</script> as text')
        self.assertEqual(self.http.post(path,**wire(path,key,event)).status_code,202)
        self.assertEqual(events.summary(self.store),{'pending':1,'count':1})
        page = self.unlock(375,812)
        modal = self.dialog
        expect(self.open).to_contain_text('1 flagged')
        second = dict(SAMPLE,id='report2')
        self.assertEqual(self.http.post(path,**wire(path,key,second)).status_code,202)
        expect(self.open).to_contain_text('2 flagged', timeout=9000)
        self.open.click()
        row = modal.locator('.event-row').filter(has_text='img src')
        row.locator('summary').click()
        expect(row).to_contain_text(event['body'])
        expect(row.locator('img,script,a')).to_have_count(0)
        expect(row).to_contain_text(SAMPLE['url'])
        self.check('mobile-event-review')
        self.click('Mark reviewed')
        expect(modal).to_contain_text('1 flagged')
        expect(modal.locator('.event-row .pill')).to_have_count(1)
        self.assertEqual(events.summary(self.store),{'pending':1,'count':2})
        self.click('Flagged only')
        expect(modal.locator('.event-row')).to_have_count(1)
        self.click('All events')
        expect(modal.locator('.event-row')).to_have_count(2)
        details = modal.get_by_text('Retention, sender access and removal',exact=True)
        details.click()
        modal.get_by_label('Keep events for').select_option('1')
        self.check('mobile-event-settings')
        self.click('Review changes')
        self.confirm('Save settings')
        expect(modal.get_by_label('Keep events for')).not_to_be_visible()
        expect(modal.get_by_label('Keep events for')).to_have_value('1')
        details.click()
        self.click('Revoke sender')
        self.confirm('Revoke sender')
        expect(modal).to_contain_text('Sender revoked')
        self.assertEqual(self.http.post(path,**wire(path,key,dict(SAMPLE,id='report3'))).status_code,401)
        details.click()
        self.click('Issue new key')
        self.confirm('Issue new key')
        password = modal.get_by_label('Signing key')
        new = password.input_value()
        self.assertNotEqual(new,key)
        self.check('mobile-event-issued')
        # Hold the initial read while testing a slow inbox. If Refresh is
        # available now, a user can click it while the busy guard ignores it.
        pending = []
        def delay_recent(route):
            if (route.request.post_data_json or {}).get('action') == 'recent':
                pending.append(route)
            else:
                route.continue_()
        page.route('**/api/owner/events', delay_recent)
        with page.expect_request(lambda req: req.url.endswith('/api/owner/events') and
                                 req.post_data_json.get('action') == 'recent'):
            self.click('Finish setup')
        expect(modal.get_by_role('button',name='Refresh',exact=True)).not_to_be_visible()
        self.assertEqual(len(pending), 1)
        page.unroute('**/api/owner/events', delay_recent)
        pending[0].continue_()
        expect(modal).to_contain_text('Receiving')
        self.assertEqual(self.http.post(path,**wire(path,new,dict(SAMPLE,id='report3'))).status_code,202)
        self.click('Refresh')
        expect(modal.locator('.event-row')).to_have_count(3)
        page.set_viewport_size({'width':1366,'height':850})
        self.check('desktop-event-received')
        page.locator('#setup-close').click()
        page.locator('#tab-accounts').click()
        page.get_by_role('button',name='View events',exact=True).click()
        expect(modal.locator('.event-row')).to_have_count(3)
        details.click()
        self.click('Clear events')
        self.confirm('Cancel')
        self.assertEqual(events.summary(self.store)['count'],3)
        self.click('Clear events')
        self.confirm('Clear events')
        expect(modal).to_contain_text('No saved events')
        details.click()
        self.click('Disconnect inbox')
        self.confirm('Disconnect inbox')
        expect(modal.get_by_label('Inbox name')).to_be_visible()
        self.assertEqual(self.store.accounts(),[])
        self.assertEqual(self.store.grants(),[])
        self.assertEqual(self.errors,[])
        page.close()
