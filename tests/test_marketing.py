"""Browser regressions for the standalone marketing site."""
import json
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


class StaticServer(ThreadingHTTPServer):
    # A cold homepage opens multiple simultaneous script, icon, media and
    # directory requests. Reserve space for their connection burst on Windows.
    request_queue_size = 64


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
        engine=os.getenv('HITCH_TEST_BROWSER','chromium')
        try:
            executable = os.getenv("EMCP_TEST_CHROMIUM") if engine=='chromium' else None
            cls.browser = getattr(runtime,engine).launch(executable_path=executable)
        except Error as exc:
            if "Executable doesn't exist" in str(exc):
                raise unittest.SkipTest(f"Install Playwright {engine} to run marketing browser tests") from exc
            raise
        cleanup.callback(cls.browser.close)
        directory = Path(__file__).resolve().parents[1] / "marketing"
        server = StaticServer(("127.0.0.1", 0), partial(StaticFiles, directory=str(directory)))
        cleanup.callback(server.server_close)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        cleanup.callback(thread.join)
        cleanup.callback(server.shutdown)
        cls.url = f"http://127.0.0.1:{server.server_port}"

    def setUp(self):
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.page.on("response", lambda res: self.errors.append(res.url) if res.status >= 400 else None)
        # WebKit exposes local video/blob reads as browser requests. Keep
        # rejecting external URLs (including foreign blobs) and all writes.
        origins = (self.url + "/", "blob:" + self.url + "/")
        self.page.on("request", lambda req: self.errors.append(req.url)
                     if not req.url.startswith(origins) or req.method != "GET" else None)

    def tearDown(self):
        self.assertEqual(self.errors, [], "The marketing demo should work entirely on this origin")

    def test_hitch_addresses_and_missing_page_recovery(self):
        site = 'https://withhitch.vercel.app'
        root = Path(__file__).resolve().parents[1] / 'marketing'
        config = json.loads((root / 'vercel.json').read_text(encoding='utf-8'))
        redirect, = config['redirects']
        # Vercel compiles /:path* without a match for / and /docs/.
        self.assertEqual(redirect['source'], '/:path(.*)')
        self.assertEqual(redirect['has'], [{'type': 'host', 'value': r'everythingmcp\.vercel\.app'}])
        self.assertTrue(redirect['permanent'])
        self.assertEqual(redirect['destination'], site + '/:path')
        self.assertIn(site + '/sitemap.xml', (root / 'robots.txt').read_text())
        for width, route, link in ((320, '/docs/', 'Setup guide'), (1400, '/', 'Go to Hitch')):
            self.page.set_viewport_size({'width': width, 'height': 800})
            self.page.goto(self.url + '/404.html')
            expect(self.page.get_by_role('heading', level=1)).to_contain_text('find that page')
            self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
            self.page.get_by_role('link', name=link, exact=True).click()
            expect(self.page).to_have_url(self.url + route)
            expect(self.page.locator('link[rel="canonical"]')).to_have_attribute('href', site + route)
            expect(self.page.locator('meta[property="og:url"]')).to_have_attribute('content', site + route)
            self.assertIn('<loc>' + site + route + '</loc>', (root / 'sitemap.xml').read_text())

    def test_switch_apps_and_grants(self):
        page = self.page
        page.goto(self.url)
        picker = page.locator("#harness")
        picker.focus()
        page.keyboard.press("ArrowDown")
        expect(picker).to_have_value("claude")
        expect(page.locator("#account-choices :checked")).to_have_count(0)
        expect(page.locator("#shared-resources")).to_have_text("Claude Code can use Test browser.")
        expect(page.locator("#sample-query")).to_be_disabled()
        for value in picker.locator("option").evaluate_all("nodes => nodes.map(n => n.value)"):
            picker.select_option(value)
            expect(page.locator("#harness-icon")).to_have_attribute("src", "/assets/" + value + ".svg")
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

        picker.select_option("codex")
        bridge = page.locator("#grant-bridge")
        expect(bridge).not_to_be_checked()
        bridge.check()
        expect(page.locator("#shared-resources")).to_contain_text("Claude can also use the browser")
        picker.select_option("claude")
        expect(bridge).to_be_disabled()
        picker.select_option("codex")
        expect(bridge).to_be_checked()
        browser = page.get_by_label("Test browser", exact=True)
        browser.uncheck()
        expect(bridge).to_be_disabled()
        browser.check()
        expect(bridge).not_to_be_checked()

    def test_directory_distinguishes_accounts_recipes_and_host_roles(self):
        page = self.page
        page.goto(self.url + '/#connections')
        finder = page.locator('#finder')
        expect(finder).to_be_visible()
        query = finder.get_by_role('searchbox', name='Search connections')
        category = finder.get_by_label('Connection type')
        guide = finder.locator('#connection-notes')
        page.locator('#next-page').click()
        expect(finder.locator('#find-page')).to_contain_text('Page 2 ')
        page.locator('#prev-page').click()
        expect(finder.locator('#find-page')).to_contain_text('Page 1 ')
        query.fill('Codex')
        matches = page.locator('#find-results button')
        expect(matches).to_have_count(2)
        expect(guide).to_contain_text('Local app')
        matches.last.focus()
        page.keyboard.press('Enter')
        expect(guide).to_contain_text('ACP agent')
        expect(guide.locator('a')).to_have_attribute('href','/docs/#agents')
        query.fill('zoom')
        category.select_option('account')
        expect(guide).to_contain_text('scheduled meetings')
        category.select_option('recipe')
        expect(guide).to_contain_text('Hosted MCP recipe')
        expect(guide).to_contain_text('registered Zoom app')
        category.select_option('account')
        query.fill('icloud mail')
        expect(guide).to_contain_text('app-specific password')
        category.select_option('tool')
        query.fill('SKILL.md')
        expect(guide).to_contain_text('instructions')
        query.fill('Playwright')
        expect(guide).to_contain_text('Local MCP recipe')
        query.fill('no-fixture-results')
        expect(page.locator('#no-matches')).to_be_visible()
        expect(guide).not_to_be_visible()
        page.locator('#find-reset').click()
        expect(query).to_be_focused()
        expect(category).to_have_value('')
        query.fill('A2A')
        expect(guide).to_contain_text('agent card')
        self.assertEqual(page.evaluate('[localStorage.length,sessionStorage.length]'),[0,0])
        self.assertNotIn('A2A',page.url)

    def test_mobile_directory_switch_and_guide_navigation(self):
        page = self.page
        page.set_viewport_size({'width':375,'height':812})
        page.goto(self.url + '/#connections')
        query = page.locator('#find')
        query.fill('supabase')
        entries = page.locator('#find-results button')
        expect(entries).to_have_count(2)
        entries.first.click()
        expect(entries.first).to_have_attribute('aria-expanded','true')
        panel = page.locator('#connection-notes')
        expect(panel).to_contain_text('hosted endpoint')
        entries.last.click()
        expect(entries.last).to_have_attribute('aria-expanded','true')
        expect(entries.first).to_have_attribute('aria-expanded','false')
        expect(panel).to_contain_text('read-only mode')
        query.fill('whatsapp')
        expect(panel).to_be_hidden()
        entries.first.click()
        expect(panel).to_contain_text('metadata only')
        query.fill('event inbox')
        entries.first.click()
        panel.get_by_role('link').click()
        expect(page).to_have_url(self.url+'/docs/#events')
        expect(page.locator('#events h2')).to_be_in_viewport()
        toggle = page.locator('#contents-toggle')
        expect(toggle).to_be_in_viewport()
        toggle.click()
        page.locator('#section-links a[href="#transfer"]').click()
        expect(page.locator('#transfer h2')).to_be_in_viewport()
        expect(toggle).to_have_attribute('aria-expanded','false')

    def test_directory_network_failure_leaves_account_and_agent_guide_links(self):
        page = self.page
        page.route('**/connections.json',lambda route: route.abort())
        page.goto(self.url + '/#connections')
        expect(page.locator('#retry-finder')).to_be_visible()
        expect(page.locator('#finder')).to_be_hidden()
        section = page.locator('.uses')
        expect(section).to_be_visible()
        if folder := os.getenv('HITCH_BUILDER_QA'):
            page.screenshot(path=str(Path(folder)/'finder-failure-desktop.png'),animations='disabled')
        section.get_by_text('Explore account connections').click()
        expect(page).to_have_url(self.url+'/docs/#connect')

    def test_directory_recovers_one_dropped_transfer(self):
        page = self.page
        page.route('**/connections.json',lambda route: route.abort(), times=1)
        page.goto(self.url + '/#connections')
        query = page.locator('#find')
        expect(query).to_be_visible()
        expect(page.locator('#finder-recovery')).to_be_hidden()
        query.fill('supabase')
        expect(page.locator('#find-count')).to_have_text('2 setup options')
        if folder := os.getenv('HITCH_BUILDER_QA'):
            page.screenshot(path=str(Path(folder)/'finder-restored-desktop.png'),animations='disabled')

    def test_directory_retry_restores_search_on_mobile(self):
        page = self.page
        page.set_viewport_size({'width':375,'height':812})
        requests = []
        def interrupted(route):
            requests.append(route.request.url)
            if len(requests) < 3:
                route.abort()
            else:
                route.continue_()
        page.route('**/connections.json', interrupted)
        page.goto(self.url + '/#connections')
        retry = page.get_by_role('button',name='Retry search')
        expect(retry).to_be_visible()
        expect(page.locator('.uses')).to_be_visible()
        self.assertEqual(requests,[self.url+'/connections.json'] * 2)
        self.assertLessEqual(page.evaluate('document.body.scrollWidth - innerWidth'),1)
        if folder := os.getenv('HITCH_BUILDER_QA'):
            retry.scroll_into_view_if_needed()
            page.screenshot(path=str(Path(folder)/'finder-failure-375.png'),animations='disabled')
        retry.click()
        query = page.locator('#find')
        expect(query).to_be_focused()
        expect(page.locator('#finder-recovery')).to_be_hidden()
        expect(page.locator('.uses')).to_be_hidden()
        query.fill('playwright')
        expect(page.locator('#find-results button')).to_have_count(1)
        expect(page.locator('#find-count')).to_have_text('1 setup option')
        self.assertEqual(len(requests),3)
        if folder := os.getenv('HITCH_BUILDER_QA'):
            page.screenshot(path=str(Path(folder)/'finder-restored-375.png'),animations='disabled')

    def test_reflow(self):
        for route in ("/", "/docs/"):
            for width, font_scale in ((320, 100), (320, 200), (390, 200), (705, 100),
                                      (961, 100), (961, 200), (1366, 100)):
                with self.subTest(route=route, width=width, font_scale=font_scale):
                    self.page.set_viewport_size({"width": width, "height": 800})
                    self.page.goto(self.url + route)
                    self.page.add_style_tag(content=f":root {{ font-size: {font_scale}% }}")
                    self.page.evaluate("document.fonts.ready")
                    self.assertTrue(self.page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                    if route == "/":
                        # A narrow, enlarged view must still leave room for each source title.
                        self.assertTrue(self.page.locator(".sources summary span").evaluate_all(
                            "titles => titles.every(t => t.clientWidth >= t.parentElement.clientWidth / 2)"))
                        self.assertTrue(self.page.locator("#scene-title, .logos").evaluate_all(
                            "items => items.every(i => i.scrollWidth <= i.clientWidth + 1)"))

    def test_standalone_navigation_and_guide(self):
        page = self.page
        pages = {}
        links = []
        for route in ("/", "/docs/"):
            page.goto(self.url + route)
            expect(page.locator("h1")).to_have_count(1)
            ids = page.locator("[id]").evaluate_all("nodes => nodes.map(n => n.id)")
            self.assertEqual(len(set(ids)), len(ids))
            pages[route] = ids
            links.extend(page.locator("a").evaluate_all("""links => links
                .filter(a => a.origin === location.origin)
                .map(a => [a.pathname, a.hash.slice(1)])"""))
        for route, fragment in links:
            if route.startswith("/assets/"):
                self.assertTrue(page.request.head(self.url + route).ok, route)
                continue
            self.assertIn(route, pages)
            if fragment:
                self.assertIn(fragment, pages[route], route)
        for target in page.locator("[data-copy]").evaluate_all("buttons => buttons.map(n => n.dataset.copy)"):
            self.assertIn(target, pages["/docs/"])
        for config, prop in (("cursor-config", "url"), ("antigravity-config", "serverUrl")):
            settings = json.loads(page.locator("#" + config).text_content())
            self.assertEqual(settings["mcpServers"]["hitch"][prop], page.locator("#endpoint").text_content())

        manifest = json.loads(page.locator("#plugin-manifest").text_content())
        self.assertEqual(manifest["config"], {"kind": "http", "url": "https://staging.example.test/mcp"})

        page.set_viewport_size({"width": 375, "height": 740})
        toggle = page.locator("#contents-toggle")
        toggle.click()
        page.keyboard.press("Escape")
        expect(toggle).to_be_focused()
        expect(page.locator("#section-links")).not_to_be_visible()
        toggle.click()
        page.locator('#section-links a[href="#tools"]').click()
        expect(page).to_have_url(self.url + "/docs/#tools")
        expect(toggle).to_have_attribute("aria-expanded", "false")
        expect(page.locator("#tools h2")).to_be_in_viewport()
        page.get_by_text("Import a plugin manifest", exact=True).click()
        expect(page.locator("#plugin-manifest")).to_be_visible()
        page.get_by_text("Try a local word counter", exact=True).click()
        expect(page.locator("#counter-schema")).to_be_visible()
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))

    def test_recorded_walkthrough_has_captions_and_a_text_alternative(self):
        page = self.page
        page.goto(self.url + "/docs/#checkout")
        video = page.locator("#checkout video")
        self.assertTrue(video.evaluate("v => v.paused && !v.autoplay && v.controls && v.playsInline"))
        video.scroll_into_view_if_needed()
        page.wait_for_function("document.querySelector('track').readyState === 2", timeout=5000)
        cues = video.evaluate("v => Array.from(v.textTracks[0].cues, c => [c.startTime, c.endTime, c.text])")
        self.assertGreater(len(cues), 1)
        self.assertEqual(cues[0][0], 0)
        self.assertIn("No email was sent", cues[-1][2])
        self.assertTrue(all(begin < end for begin, end, _ in cues))
        if video.evaluate("""v => v.canPlayType('video/mp4; codecs="avc1.4D401E"')"""):
            duration = video.evaluate("async v => {await v.play(); v.pause(); return v.duration}")
            self.assertAlmostEqual(duration, cues[-1][1], delta=1)
        page.get_by_text("Read the walkthrough", exact=True).click()
        expect(page.locator("#checkout details")).to_contain_text("No email is sent")

    def test_setup_copy_with_blocked_permission_fallback(self):
        page = self.page
        page.add_init_script("""Object.defineProperty(navigator, 'clipboard', {value: {
          async writeText(text) {
            if (window.blockClipboard) throw Error('Clipboard unavailable');
            window.copied = text;
          }
        }});""")
        page.goto(self.url + "/docs/")
        page.locator('[data-copy="codex-login"]').click()
        self.assertEqual(page.evaluate("window.copied"), "codex mcp login hitch --oauth-client-registration dcr")
        page.set_viewport_size({"width": 375, "height": 740})
        page.locator('summary').filter(has_text="Devin CLI").click()
        page.locator('[data-copy="devin-config"]').click()
        self.assertEqual(page.evaluate("window.copied"), "devin mcp add -s user hitch http://127.0.0.1:8765/mcp")
        page.locator('[data-copy="devin-login"]').click()
        self.assertEqual(page.evaluate("window.copied"), "devin mcp login hitch")
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        page.evaluate("window.blockClipboard = true")
        page.locator('[data-copy="endpoint"]').click()
        expect(page.locator("#copy-status")).to_contain_text("Text selected")
        self.assertEqual(page.evaluate("getSelection().toString()"), "http://127.0.0.1:8765/mcp")

    def test_without_scripting_sample_and_setup_are_readable(self):
        page = self.browser.new_page(java_script_enabled=False)
        self.addCleanup(page.close)
        page.goto(self.url)
        page.locator("details[data-report] summary").first.click()
        expect(page.locator("[data-report] q").first).to_be_visible()
        expect(page.locator("#review")).to_be_hidden()
        page.get_by_role("link", name="Set up Hitch", exact=True).click()
        expect(page.locator("#windows")).to_contain_text("hitch.exe --demo")
        expect(page.locator('#section-links a[href="#checkout"]')).to_be_visible()
        expect(page.locator('[data-copy="windows"]')).to_be_hidden()

    def test_simulated_search(self):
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
        page.locator('#operations input[value=search]').check()
        page.locator('#sample-query').fill('no such title')
        expect(page.locator('#sample-status')).to_contain_text('No matching titles')
        page.locator('#sample-query').fill('')
        expect(results).to_contain_text('Gmail · Personal')

    def test_checkout_demo_review_and_return_to_original_client(self):
        page = self.page
        page.goto(self.url)
        page.locator("#try-demo").focus()
        page.keyboard.press("Enter")
        expect(page.locator("[data-report] q").first).to_be_visible()
        expect(page.locator("#walkthrough")).not_to_contain_text("Personal")
        page.locator("#review").click()
        expect(page.locator("#share")).not_to_contain_text("@")
        expect(page.locator(".excerpts q")).to_have_count(3)
        page.locator("#references summary").click()
        expect(page.locator("#references li:visible")).to_have_count(4)
        expect(page.locator("#references")).to_contain_text("shop/web/issues/418")
        page.locator("#delegate").click()
        expect(page.locator("#job-status")).to_have_text("Two agents running.")
        page.locator("#progress").click()
        expect(page.locator("#jobs")).to_contain_text("409")
        page.locator("#compare").click()
        expect(page.locator("#finding")).to_contain_text("payment session")
        sources = [("help@shop.example.test", "jules"), ("ops@shop.example.test", "finn"),
                   ("store@uni.example.test", "aria")]
        for i, (sender, recipient) in enumerate(sources):
            page.get_by_role("button", name="Review draft from " + sender).click()
            expect(page.locator("#scene-title")).to_have_text("Hitch")
            expect(page.locator("#sender")).to_have_text(sender)
            expect(page.locator("#recipient")).to_have_text(recipient + "@example.test")
            page.locator("#reject" if i == 1 else "#accept").click()
            expect(page.locator("#scene-title")).to_have_text("Codex")
        expect(page.locator("#draft-list button")).to_have_count(0)
        expect(page.locator("#draft-list")).to_contain_text("Rejected")
        expect(page.locator("#draft-list")).to_contain_text("Approved in demo")
        expect(page.locator("#draft-status")).to_contain_text("No real email sent")
        page.locator("#replay").click()
        expect(page.locator("#search")).to_be_visible()
        expect(page.locator("#walkthrough [open]")).to_have_count(0)

    def test_demo_uses_selected_host_and_restores_it_after_approval(self):
        page = self.page
        page.goto(self.url)
        for width, host, label, reviewer in ((1366,'claude','Claude Code','Codex'), (375,'cursor','Cursor','Claude')):
            page.set_viewport_size({'width':width,'height':850})
            picker = page.get_by_label('Choose the app for this demo')
            picker.select_option(host)
            expect(page.locator('#scene-title')).to_have_text(label)
            expect(page.locator('.adapter .agent')).to_have_attribute('src','/assets/'+reviewer.lower()+'.svg')
            page.locator('#review').click()
            expect(picker).to_be_hidden()
            page.locator('#delegate').click()
            page.locator('#progress').click()
            page.get_by_role('button',name='Ask '+reviewer+' to compare').click()
            expect(page.locator('.finding strong')).to_have_text(reviewer)
            page.locator('#draft-list button').first.click()
            expect(page.locator('#scene-title')).to_have_text('Hitch')
            page.locator('#accept').click()
            expect(page.locator('#scene-title')).to_have_text(label)
            page.locator('#walkthrough .reset').click()
            expect(picker).to_have_value(host)
            expect(picker).to_be_visible()

    def test_mobile_demo_stop_restart_and_limited_sharing(self):
        page = self.page
        page.set_viewport_size({"width": 320, "height": 730})
        page.emulate_media(reduced_motion="reduce")
        page.goto(self.url)
        page.locator("#review").click()
        boxes = page.locator(".excerpts input")
        for box in boxes.all():
            box.uncheck()
        expect(page.locator("#delegate")).to_be_disabled()
        boxes.last.check()
        page.locator("#references summary").click()
        references = page.locator("#references li:visible")
        expect(references).to_have_count(2)
        expect(references.last).to_contain_text("checkout-university/report-7")
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        expect(page.locator("#delegate")).to_have_text("Share 1 excerpt")
        page.locator("#delegate").click()
        page.get_by_role("button", name="Stop Devin").click()
        page.get_by_role("button", name="Stop Antigravity").click()
        expect(page.locator("#progress")).not_to_be_visible()
        expect(page.locator("#job-status")).to_contain_text("Both stopped")
        page.get_by_role("button", name="Restart Antigravity").click()
        page.locator("#progress").click()
        page.locator("#compare").click()
        expect(page.locator("#finding")).to_contain_text("still need to check the code")
        expect(page.locator("#draft-list button")).to_have_count(1)
        page.locator("#draft-list button").click()
        expect(page.locator("#recipient")).to_have_text("aria@example.test")
        page.locator("#approve [data-back]").click()
        expect(page.locator("#draft-list button")).to_have_count(1)
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        page.locator("#walkthrough .reset").click()
        page.locator("#review").click()
        expect(page.locator(".excerpts :checked")).to_have_count(3)
