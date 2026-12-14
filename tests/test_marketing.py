"""Browser regressions for the standalone marketing site."""
import os
from contextlib import ExitStack
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
import unittest

try:
    from playwright.sync_api import Error, expect, sync_playwright
except ImportError:
    sync_playwright = None


class StaticFiles(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


@unittest.skipUnless(sync_playwright, "Playwright unavailable")
class MarketingBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cleanup = ExitStack()
        cls.addClassCleanup(cleanup.close)
        runtime = cleanup.enter_context(sync_playwright())
        try:
            cls.browser = runtime.chromium.launch(executable_path=os.getenv("EMCP_TEST_CHROMIUM"))
        except Error as exc:
            if "Executable doesn't exist" in str(exc):
                raise unittest.SkipTest("Install Playwright Chromium to run marketing browser tests") from exc
            raise
        cleanup.callback(cls.browser.close)
        directory = Path(__file__).resolve().parents[1] / "marketing"
        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(StaticFiles, directory=str(directory)))
        cleanup.callback(server.server_close)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        cleanup.callback(thread.join)
        cleanup.callback(server.shutdown)
        cls.url = f"http://127.0.0.1:{server.server_port}"

    def setUp(self):
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)

    def test_map_and_grants(self):
        page = self.page
        page.goto(self.url)
        for link in page.locator("[data-harness]").all():
            link.focus()
            page.keyboard.press("Enter")
            expect(page.locator("#harness")).to_have_value(link.get_attribute("data-harness"))
            expect(page.locator("#harness")).to_be_focused()
            self.assertGreater(page.locator("#account-choices :checked").count(), 0)
        picker = page.locator("#harness")
        picker.select_option("cursor")
        personal = page.get_by_label("Gmail · Personal", exact=True)
        personal.check()
        picker.select_option("claude")
        self.assertFalse(personal.is_checked())
        picker.select_option("cursor")
        self.assertTrue(personal.is_checked())
        for operation in page.locator("#operations input").all():
            operation.uncheck()
        expect(page.locator("#grant-heading")).to_have_text("Cursor has no access")

    def test_reflow(self):
        for route in ("/", "/docs/"):
            for width, font_scale in ((320, 100), (390, 200), (705, 100), (1366, 100)):
                with self.subTest(route=route, width=width, font_scale=font_scale):
                    self.page.set_viewport_size({"width": width, "height": 800})
                    self.page.goto(self.url + route)
                    self.page.add_style_tag(content=f":root {{ font-size: {font_scale}% }}")
                    self.page.evaluate("document.fonts.ready")
                    self.assertTrue(self.page.evaluate("document.documentElement.scrollWidth <= innerWidth"))

    def test_simulated_search_and_walkthrough(self):
        page = self.page
        page.goto(self.url)
        page.locator('#sample-query').fill('Friday')
        results = page.locator('#sample-results')
        expect(results).to_contain_text('Friday release checklist')
        expect(results).not_to_contain_text('Dinner')
        page.get_by_label("Gmail · Personal", exact=True).check()
        results.get_by_text('Dinner on Friday').click()
        expect(results.get_by_text('Our table is booked for seven.')).to_be_visible()
        page.locator('#operations input[value=read]').uncheck()
        expect(results.locator('details')).to_have_count(0)
        expect(results).not_to_contain_text('Our table')
        page.locator('#operations input[value=search]').uncheck()
        expect(results).to_be_empty()
        expect(page.locator('#sample-query')).to_be_disabled()
        video = page.locator('video')
        self.assertTrue(video.evaluate("v => v.controls && !v.autoplay && v.poster.endsWith('demo-poster.jpg')"))
        self.assertTrue((Path(__file__).parents[1] / 'marketing/assets/demo.mp4').stat().st_size > 100000)
