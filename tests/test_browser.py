"""Optional real-browser acceptance test: pip install playwright; playwright install chromium."""
import unittest,tempfile,threading,os,shutil,sys
from pathlib import Path
from cryptography.fernet import Fernet
from http_fixture import LiveServer
from everythingmcp.store import Store

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright=None
@unittest.skipUnless(sync_playwright,'Playwright unavailable')
class Browser(unittest.TestCase):
    def test_inbox_and_isolation(self):
        executable=os.environ.get('EMCP_TEST_CHROMIUM') or next((shutil.which(x) for x in ('chromium','chromium-browser','google-chrome') if shutil.which(x)),None)
        configured=os.environ.get('PLAYWRIGHT_BROWSERS_PATH')
        cache=Path(configured) if configured and configured!='0' else (Path(os.environ.get('LOCALAPPDATA',str(Path.home()))) / 'ms-playwright' if sys.platform=='win32' else Path.home()/('Library/Caches/ms-playwright' if sys.platform=='darwin' else '.cache/ms-playwright'))
        if not executable and configured!='0' and not any(cache.glob('chromium*')):
            self.skipTest('No installed Chromium; set EMCP_TEST_CHROMIUM or install Playwright Chromium')
        with tempfile.TemporaryDirectory() as tmp:
            s=Store(str(Path(tmp)/'db.sqlite'),Fernet.generate_key());s.seed()
            work=s.create_grant('work',['demo-work-gmail','demo-offline'],['search','read','reply'])['token']
            personal=s.create_grant('personal',['demo-personal-gmail'],['search','read'])['token']
            owner='test-owner-token-not-a-secret'
            http=LiveServer(s,owner);base=http.base
            try:
                with sync_playwright() as p:
                    browser=p.chromium.launch(headless=True,executable_path=executable)
                    page=browser.new_page(viewport={'width':1280,'height':850})
                    page.goto(base+'/console');page.locator('#token').fill(work);page.locator('#connect').click()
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
                http.close()
