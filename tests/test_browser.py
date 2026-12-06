"""Optional real-browser acceptance test: pip install playwright; playwright install chromium."""
import unittest,tempfile,threading
from pathlib import Path
from cryptography.fernet import Fernet
from http.server import ThreadingHTTPServer
from everythingmcp.store import Store
from everythingmcp.server import handler
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright=None
@unittest.skipUnless(sync_playwright,'Playwright unavailable')
class Browser(unittest.TestCase):
    def test_inbox_and_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=Store(str(Path(tmp)/'db.sqlite'),Fernet.generate_key());s.seed()
            work=s.create_grant('work',['demo-work-gmail','demo-offline'],['search','read','reply'])['token']
            personal=s.create_grant('personal',['demo-personal-gmail'],['search','read'])['token']
            owner='test-owner-token-not-a-secret'
            http=ThreadingHTTPServer(('127.0.0.1',0),None);base='http://127.0.0.1:'+str(http.server_port);http.RequestHandlerClass=handler(s,owner,base)
            t=threading.Thread(target=http.serve_forever,daemon=True);t.start()
            try:
                with sync_playwright() as p:
                    browser=p.chromium.launch(headless=True,args=['--no-sandbox'])
                    page=browser.new_page(viewport={'width':1280,'height':850})
                    page.goto(base);page.locator('#token').fill(work);page.locator('#connect').click()
                    page.get_by_text('Q4 roadmap review').wait_for();page.get_by_text('Simulated provider outage',exact=False).wait_for()
                    self.assertEqual(page.get_by_text('Weekend plans').count(),0)
                    page.get_by_text('Open item').first.click();page.locator('#detail textarea').fill('Demo only reply')
                    page.get_by_text('Request approval').click();page.get_by_text('Awaiting human approval',exact=False).wait_for()
                    page.locator('#manage').click();page.locator('#ownerToken').fill(owner);page.locator('#loadOwner').click()
                    page.get_by_text('Demo only reply',exact=True).wait_for()
                    page.on('dialog',lambda d:d.accept());page.get_by_text('Approve reply').click();page.get_by_text('simulated',exact=True).wait_for()
                    page.locator('#inbox').click();page.locator('#token').fill(personal);page.locator('#connect').click()
                    page.get_by_text('Weekend plans').wait_for();self.assertEqual(page.get_by_text('Q4 roadmap review').count(),0)
                    page.set_viewport_size({'width':390,'height':844})
                    self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'))
                    browser.close()
            finally:
                http.shutdown();http.server_close()
