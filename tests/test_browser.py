"""Real-browser end-to-end acceptance tests using Playwright."""
import base64
import hashlib
import json
import os
import secrets
import shutil
import sys
import tempfile
import unittest
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import httpx
from cryptography.fernet import Fernet

from everythingmcp.store import Store
from http_fixture import LiveServer

try:
    from playwright.sync_api import Error as PlaywrightError, expect, sync_playwright
except ImportError:
    sync_playwright = None
    PlaywrightError = Exception
    expect = None

OWNER = "test-owner-token-not-a-secret"
OAUTH_ENV_VARS = (
    "EMCP_GOOGLE_CLIENT_ID",
    "EMCP_GOOGLE_CLIENT_SECRET",
    "EMCP_MICROSOFT_CLIENT_ID",
    "EMCP_MICROSOFT_CLIENT_SECRET",
    "EMCP_GITHUB_CLIENT_ID",
    "EMCP_GITHUB_CLIENT_SECRET",
)


class _CallbackHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"callback received")

    def log_message(self, format, *args):
        pass


class _ModelListHandler(_CallbackHandler):
    """Only synthetic model listings, never a generation or remote request."""
    def do_GET(self):
        authorized = self.headers.get('Authorization') == 'Bearer ' + self.server.key
        self.server.calls.append((self.command, self.path, authorized))
        content = {'data': [{'id': name} for name in ('tiny-test', 'deep-test', 'extra-test')]}
        body = json.dumps(content if authorized else {'error': 'private response'}).encode()
        self.send_response(200 if authorized else 401)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.server.calls.append((self.command, self.path, False))
        self.send_error(405)


def _resolve_chromium():
    executable = os.environ.get("EMCP_TEST_CHROMIUM") or next(
        (shutil.which(x) for x in ("chromium", "chromium-browser", "google-chrome") if shutil.which(x)),
        None,
    )
    configured = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if sys.platform == "win32":
        default_cache = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "ms-playwright"
    elif sys.platform == "darwin":
        default_cache = Path.home() / "Library/Caches/ms-playwright"
    else:
        default_cache = Path.home() / ".cache/ms-playwright"
    cache = Path(configured) if configured and configured != "0" else default_cache
    if not executable and configured != "0" and not any(cache.glob("chromium*")):
        return None, False
    return executable, True


def _pkce_challenge(verifier):
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


def _create_consent_request(base_url, redirect_uri, client_name="Browser QA Client"):
    state = secrets.token_urlsafe(12)
    verifier = secrets.token_urlsafe(48)
    with httpx.Client(base_url=base_url, follow_redirects=False, trust_env=False) as client:
        reg = client.post(
            "/register",
            json={
                "client_name": client_name,
                "redirect_uris": [redirect_uri],
                "token_endpoint_auth_method": "none",
                "scope": "mcp",
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
            },
        )
        assert reg.status_code == 201, reg.text
        client_id = reg.json()["client_id"]
        auth_res = client.get(
            "/authorize",
            params={
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": "mcp",
                "state": state,
                "resource": base_url + "/mcp",
                "code_challenge": _pkce_challenge(verifier),
                "code_challenge_method": "S256",
            },
        )
        assert auth_res.status_code == 302, auth_res.text
        location = auth_res.headers["location"]
        consent_url = location if location.startswith("http") else base_url + location
    return consent_url, state


@unittest.skipUnless(sync_playwright, "Playwright unavailable")
class Browser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        engine=os.getenv('HITCH_TEST_BROWSER','chromium')
        executable, available = _resolve_chromium() if engine=='chromium' else (None,True)
        if not available:
            raise unittest.SkipTest("No installed Chromium; set EMCP_TEST_CHROMIUM or install Playwright Chromium")
        stack = ExitStack()
        cls.addClassCleanup(stack.close)
        runtime = stack.enter_context(sync_playwright())
        try:
            cls.browser = getattr(runtime,engine).launch(headless=True, executable_path=executable)
        except PlaywrightError as exc:
            if "Executable doesn't exist" in str(exc):
                raise unittest.SkipTest(f"Install Playwright {engine} to run browser tests") from exc
            raise
        stack.callback(cls.browser.close)

    def _new_page(self, width=1440, height=900):
        context = self.browser.new_context(
            viewport={"width": width, "height": height},
            permissions=["clipboard-read", "clipboard-write"] if self.browser.browser_type.name=='chromium' else [],
        )
        self.addCleanup(context.close)
        page = context.new_page()
        self.addCleanup(page.close)
        errors = []
        page.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
        page.on(
            "console",
            lambda msg: errors.append(f"console.error: {msg.text}")
            if msg.type == "error" and "401" not in msg.text
            else None,
        )
        self.addCleanup(lambda: self.assertEqual(errors, [], f"Unexpected browser errors: {errors}"))
        return page

    def _start_server(self, *, demo=True, live_writes=False, seed=True):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db_name = "demo.sqlite" if demo else "live.sqlite"
        store = Store(str(Path(tmp.name) / db_name), Fernet.generate_key(), demo=demo, live_writes=live_writes)
        if seed:
            store.seed()
        srv = LiveServer(store, OWNER)
        self.addCleanup(srv.close)
        return store, srv

    def _unlock_owner(self, page, owner_token=OWNER):
        page.locator("#ownerToken").fill(owner_token)
        page.locator("#loadOwner").click()
        expect(page.locator("#owner-session-chip")).to_contain_text("Owner unlocked")

    def _confirm_dialog(self, page, button_text):
        dialog = page.locator("#confirm-dialog")
        expect(dialog).to_have_attribute("open", "")
        dialog.get_by_role("button", name=button_text).click()
        expect(dialog).not_to_have_attribute("open", "")

    def _assert_no_browser_storage(self, page):
        lengths = page.evaluate("[window.localStorage.length, window.sessionStorage.length]")
        self.assertEqual(lengths, [0, 0])

    def _assert_no_mobile_overflow(self, page, url=None):
        page.set_viewport_size({"width": 390, "height": 844})
        if url is not None:
            page.goto(url, wait_until="networkidle")
        overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        self.assertLessEqual(overflow, 0, f"Horizontal overflow {overflow}px on {page.url}")

    def test_app_setup_rechecks_login_and_preserves_existing_settings(self):
        from everythingmcp import clients
        _, srv = self._start_server(demo=False, seed=False)
        page = self.browser.new_page(viewport={'width':390,'height':844})
        self.addCleanup(page.close)
        errors, responses = [], []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.on('response', lambda response: responses.append(response.status)
                if response.url.endswith('/api/owner/login_client') else None)
        original = clients._path
        with ExitStack() as stack:
            home = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
            config = original('codex', home)
            config.parent.mkdir()
            original_text = 'private_setting="do-not-display"\n'
            config.write_text(original_text)
            stack.enter_context(mock.patch.object(clients,'_path',side_effect=lambda key,_:original(key, home)))
            stack.enter_context(mock.patch.object(clients, 'installed_agents',return_value={}))
            stack.enter_context(mock.patch.object(clients.Programs, 'native',return_value=sys.executable))
            login = stack.enter_context(mock.patch.object(clients,'login',
                side_effect=[ValueError('Retry the browser login.'), {'ok':True}]))
            page.goto(srv.base)
            self._unlock_owner(page)
            page.locator('#open-connect-ai').click()
            modal = page.locator('#connect-ai-dialog')
            check = modal.get_by_role('button',name='Check setup')
            check.click()
            expect(modal).to_contain_text('Needs endpoint')
            self.assertEqual(config.read_text(), original_text)
            modal.get_by_role('button',name='Configure Codex CLI').click()
            self._confirm_dialog(page,'Add endpoint')
            sign_in = modal.get_by_role('button',name='Sign in with Codex')
            expect(sign_in).to_be_visible()
            expect(modal).not_to_contain_text('do-not-display')
            expect(modal).not_to_contain_text('codex mcp add')
            self.assertLessEqual(modal.evaluate('el => el.scrollWidth - el.clientWidth'), 0)
            sign_in.click()
            expect(page.locator('#confirm-dialog')).to_contain_text(sys.executable)
            self._confirm_dialog(page,'Cancel')
            login.assert_not_called()
            sign_in.click()
            self._confirm_dialog(page,'Open sign-in')
            expect(modal).to_contain_text('Retry the browser login.')
            page.set_viewport_size({'width':1440,'height':900})
            sign_in.click()
            self._confirm_dialog(page,'Open sign-in')
            expect(modal).to_contain_text('Codex sign-in completed.')
            self.assertEqual(login.call_count,2)
            self.assertEqual(responses,[400,200])
            self.assertEqual(errors,[])
            login.assert_called_with('codex',srv.base+'/mcp',
                                     [sys.executable,'mcp','login','hitch','--oauth-client-registration','dcr'])
            prior = config.read_text()
            self.assertTrue(prior.startswith(original_text))
            duplicate = prior + f'[mcp_servers.private_alias]\nurl="{srv.base}/mcp"\n'
            config.write_text(duplicate)
            check.click()
            expect(modal).to_contain_text('multiple entries for this endpoint')
            expect(modal).not_to_contain_text('private_alias')
            expect(modal).not_to_contain_text('codex mcp login')
            expect(sign_in).to_have_count(0)
            self.assertEqual(config.read_text(), duplicate)
            config.write_text(prior+'enabled=false\n')
            check.click()
            expect(modal).to_contain_text('Endpoint disabled')
            expect(sign_in).to_have_count(0)
            expect(modal).not_to_contain_text('codex mcp login')
            self.assertEqual(config.read_text(),prior+'enabled=false\n')
            self._assert_no_browser_storage(page)

    def test_installed_agent_shortcuts_recheck_and_preserve_drafts(self):
        store, srv = self._start_server(demo=False, seed=False)
        page = self._new_page()
        form = page.locator('#setup-dialog')
        choice = form.get_by_label('Agent or provider', exact=True)
        audit = Path(store.path).parent / 'agent-probes.log'
        script = Path(__file__).parent / 'fixtures/agent_acp.py'
        profile = {'command':sys.executable, 'args':[str(script), '--log', str(audit)]}
        with mock.patch('everythingmcp.clients.installed_agents', return_value={}) as scan:
            page.goto(srv.base + '/#agents')
            self._unlock_owner(page)
            page.get_by_role('button', name='Add agent').click()
            expect(form).to_contain_text('No supported ACP adapters')
            scan.return_value = {app:profile for app in ('codex','claude','antigravity','devin')}
            form.get_by_role('button',name='Find installed agents again').click()
            expect(form.locator('.agent-options .row-wrap button')).to_have_count(4)
            self._assert_no_mobile_overflow(page)
            form.get_by_role('button',name='Prefill Claude Code').click()
            expect(choice).to_have_value('claude')
            expect(form.get_by_label('Connection name')).to_have_value('Claude Code')
            expect(form.get_by_label('Executable')).to_have_value(sys.executable)
            expect(form.get_by_label('Arguments')).to_have_value('\n'.join(profile['args']))
            expect(form.get_by_label('Profile home')).to_be_visible()
            expect(form).to_contain_text('CLAUDE_CONFIG_DIR')
            self.assertFalse(audit.exists())
            self.assertLessEqual(form.evaluate('el => el.scrollWidth - el.clientWidth'), 0)
            form.get_by_label('Executable').fill('local path chosen by the owner')
            expect(form.locator('.agent-options')).to_be_hidden()
            expect(form.get_by_label('Executable')).to_have_value('local path chosen by the owner')
            choice.select_option('devin')
            form.get_by_label('Connection name').fill('Dedicated profile')
            page.set_viewport_size({'width':1440,'height':900})
            form.get_by_role('button',name='Prefill Antigravity').click()
            expect(form.get_by_label('Connection name')).to_have_value('Dedicated profile')
            form.get_by_role('button', name='Review connection').click()
            self._confirm_dialog(page, 'Cancel')
            self.assertFalse(audit.exists())
            self.assertEqual(store.grants(), [])
            self._assert_no_browser_storage(page)

    def test_devin_setup_preserves_conflicts_and_can_retry(self):
        from everythingmcp import clients
        _, server = self._start_server()
        page = self.browser.new_page(viewport={'width':390,'height':844}, has_touch=True)
        self.addCleanup(page.close)
        errors, responses = [], []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.on('response', lambda response: responses.append(response.status)
                if response.url.endswith('/api/owner/configure_client') else None)
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            path = clients._path('devin',home)
            path.parent.mkdir(parents=True)
            conflict = '{"mcpServers":{"hitch":{"url":"http://127.0.0.1:1/mcp","disabled":true}}}'
            path.write_text(conflict)
            original = clients._path
            with mock.patch.object(clients, '_path', side_effect=lambda app,_: original(app,home)):
                page.goto(server.base)
                self._unlock_owner(page)
                page.locator('#open-connect-ai').tap()
                modal=page.locator('#connect-ai-dialog')
                modal.get_by_role('button',name='Devin CLI',exact=True).tap()
                add=modal.get_by_role('button',name='Configure Devin CLI')
                add.tap()
                self._confirm_dialog(page,'Cancel')
                self.assertEqual(responses,[])
                add.tap()
                self._confirm_dialog(page,'Add endpoint')
                expect(modal).to_contain_text('Review the client settings')
                self.assertEqual(path.read_text(),conflict)
                self._assert_no_mobile_overflow(page)
                page.set_viewport_size({'width':1320,'height':850})
                path.write_text('{"mcpServers":{"external":{"disabled":true}}}')
                add.click()
                self._confirm_dialog(page,'Add endpoint')
                expect(modal).to_contain_text('Devin CLI configured.')
                expect(modal).to_contain_text('devin mcp login hitch')
                expect(modal).not_to_contain_text('devin mcp add')
                self.assertEqual(responses,[400,200])
                self.assertEqual(json.loads(path.read_text())['mcpServers'],
                                 {'external':{'disabled':True}, 'hitch':{'url':server.base+'/mcp'}})
                modal.get_by_role('button',name='Done').click()
                codex = original('codex',home)
                codex.parent.mkdir()
                config = '[mcp_servers.everythingmcp]\nurl = "'+server.base+'/mcp"\n'
                codex.write_text(config)
                page.locator('#open-connect-ai').click()
                modal.get_by_role('button',name='Codex CLI',exact=True).click()
                modal.get_by_role('button',name='Configure Codex CLI').click()
                self._confirm_dialog(page,'Add endpoint')
                expect(modal).to_contain_text('codex mcp login everythingmcp')
                expect(modal).not_to_contain_text('codex mcp add')
                self.assertEqual(codex.read_text(),config)
                self.assertEqual(errors,[])
                self._assert_no_browser_storage(page)

    def test_local_repository_connection(self):
        store, server = self._start_server(demo=False, seed=False)
        page = self._new_page()
        with mock.patch('everythingmcp.github_cli.executable', return_value=Path('gh')), \
                mock.patch('everythingmcp.github_cli._get', side_effect=[
                    dict(id=7, login='reader'), dict(full_name='company/shop'), dict(id=7, login='reader')]):
            page.goto(server.base + '/', wait_until='networkidle')
            self._unlock_owner(page)
            page.locator('#connect-account').click()
            dialog = page.locator('#connect-dialog')
            option = dialog.locator('.readiness-option', has_text='GitHub')
            expect(option).to_contain_text('CLI detected')
            option.click()
            expect(dialog.get_by_role('button', name='Continue with GitHub')).not_to_be_visible()
            entry = dialog.get_by_label('GitHub repository')
            expect(entry).to_be_visible()
            entry.fill('company/shop')
            page.set_viewport_size(dict(width=390,height=844))
            self._assert_no_mobile_overflow(page)
            dialog.get_by_role('button', name='Connect with GitHub CLI').click()
            expect(dialog).not_to_have_attribute('open','')
            self.assertEqual(store.accounts()[0]['capabilities'],['search','read'])

    def test_accounts_modals_and_live_readiness(self):
        _, demo_srv = self._start_server(demo=True, seed=True)
        _, live_srv = self._start_server(demo=False, live_writes=False, seed=False)
        page = self._new_page()

        # Unlock on / and verify provider-grouped cards
        page.goto(demo_srv.base + "/", wait_until="networkidle")
        expect(page.locator("#owner-session-chip")).to_contain_text("Owner locked")
        self._unlock_owner(page)
        for provider_name in ("Gmail", "Outlook", "GitHub", "Google Calendar", "Google Drive"):
            expect(page.locator("#directory")).to_contain_text(provider_name)
        expect(page.locator("#directory")).to_contain_text("Work Gmail")
        expect(page.locator("#directory")).to_contain_text("Personal Gmail")
        self._assert_no_browser_storage(page)

        # Unlock on /accounts and verify endpoint copy
        page.goto(demo_srv.base + "/accounts", wait_until="networkidle")
        self._unlock_owner(page)
        expect(page.locator("#endpointUrl")).to_have_text(demo_srv.base + "/mcp")
        page.locator("#copy-endpoint").click()
        expect(page.locator("#copy-endpoint")).to_contain_text("Copied")
        self.assertEqual(page.evaluate("navigator.clipboard.readText()"), demo_srv.base + "/mcp")

        # Connect app instructions for each client
        page.locator("#open-connect-ai").click()
        ai_dialog = page.locator("#connect-ai-dialog")
        expect(ai_dialog).to_have_attribute("open", "")
        expected_tabs = [
            ("Claude Code", "claude mcp add --transport http hitch " + demo_srv.base + "/mcp"),
            ("Codex CLI", "codex mcp add hitch --url " + demo_srv.base + "/mcp"),
            ("Cursor", ".cursor/mcp.json"),
            ("Antigravity", "mcp_config.json"),
            ("Devin CLI", "devin mcp add -s user hitch " + demo_srv.base + "/mcp"),
            ("Generic OAuth / HTTP", "oauth-authorization-server"),
        ]
        for label, expected_snippet in expected_tabs:
            ai_dialog.get_by_role("button", name=label).click()
            expect(ai_dialog).to_contain_text(expected_snippet)
            if label == "Antigravity":
                expect(ai_dialog).to_contain_text('"serverUrl"')
            if label == "Devin CLI":
                expect(ai_dialog).to_contain_text('devin mcp login hitch')
                self._assert_no_mobile_overflow(page)
                self.assertLessEqual(ai_dialog.evaluate("el => el.scrollWidth - el.clientWidth"), 0)
                page.set_viewport_size({"width":1440,"height":900})
        page.locator("#connect-ai-close").click()
        expect(ai_dialog).not_to_have_attribute("open", "")

        # + Connect modal in demo mode
        page.locator("#connect-account").click()
        connect_dialog = page.locator("#connect-dialog")
        expect(connect_dialog).to_have_attribute("open", "")
        expect(connect_dialog).to_contain_text("Demo mode active")
        expect(connect_dialog).to_contain_text("Live provider connections are disabled in --demo mode")
        page.locator("#connect-dialog-close").click()

        # Mobile 390x844 overflow check on /accounts
        self._assert_no_mobile_overflow(page)

        # Live read-only beta unconfigured OAuth readiness guidance in + Connect modal
        page.set_viewport_size({"width": 1440, "height": 900})
        clean_env = {k: "" for k in OAUTH_ENV_VARS}
        with mock.patch.dict(os.environ, clean_env), mock.patch('everythingmcp.github_cli.executable', return_value=None):
            page.goto(live_srv.base + "/", wait_until="networkidle")
            self._unlock_owner(page)
            page.locator("#directory .empty-card").wait_for()
            page.locator("#connect-account").click()
            expect(connect_dialog).to_have_attribute("open", "")
            page.locator(".readiness-grid").wait_for()
            for provider in ("gmail", "outlook", "github", "gcalendar", "gdrive"):
                opt = connect_dialog.locator(f'.readiness-option[data-provider="{provider}"]')
                expect(opt).to_contain_text("Set up sign-in")
            connect_dialog.locator('.readiness-option[data-provider="outlook"]').click()
            expect(connect_dialog).to_contain_text("EMCP_MICROSOFT_CLIENT_ID")
            expect(connect_dialog).to_contain_text(live_srv.base + "/oauth/callback/outlook")
            expect(connect_dialog.get_by_role("button", name="Continue with Outlook")).to_be_disabled()
            expect(connect_dialog.locator('input[type="checkbox"]').first).to_be_disabled()
            connect_dialog.get_by_label("Connector category").select_option("Development")
            development = connect_dialog.locator('.readiness-option:visible')
            expect(development).to_have_count(4)
            self.assertEqual(set(development.evaluate_all('items => items.map(item => item.dataset.provider)')),
                             {'github', 'gitlab', 'linear', 'bitbucket'})
            connect_dialog.get_by_label("Find a connector").fill("gitlab")
            expect(connect_dialog.locator(".readiness-option:visible")).to_have_count(1)
            expect(connect_dialog).to_contain_text("read_api")
            connect_dialog.get_by_label("Connector category").select_option("Business")
            expect(connect_dialog.locator(".readiness-option:visible")).to_have_count(0)
            connect_dialog.get_by_label("Find a connector").fill("")
            expect(connect_dialog).to_contain_text("restricted Stripe key")
            page.locator("#connect-dialog-close").click()
        self._assert_no_browser_storage(page)

    def test_inbox_and_isolation(self):
        _, srv = self._start_server(demo=True, seed=True)
        page = self._new_page()

        # Demo Quick-Start Work AI -> Unified Inbox
        page.goto(srv.base + "/", wait_until="networkidle")
        self._unlock_owner(page)
        page.locator("#accounts-demo-slot").get_by_role("button", name="Explore Work AI in Inbox").click()

        page.get_by_text("Q4 roadmap review").wait_for()
        source = page.locator('.message-card', has_text='Q4 roadmap review').locator('.message-source')
        expect(source).to_contain_text('Work Gmail')
        expect(source).to_contain_text('work@example.test')
        page.get_by_text("Simulated provider outage", exact=False).wait_for()
        self.assertEqual(page.get_by_text("Weekend plans").count(), 0)

        # Account filter pills
        cal_pill = page.locator("#filters .filter-pill", has_text="Work Calendar")
        cal_pill.locator("input").uncheck()
        expect(page.locator("#results")).not_to_contain_text("Launch readiness sync")
        cal_pill.locator("input").check()
        expect(page.locator("#results")).to_contain_text("Launch readiness sync")

        # Search narrowing & clear
        page.locator("#q").fill("roadmap")
        page.locator("#search-submit").click()
        expect(page.locator("#results")).to_contain_text("Q4 roadmap review")
        expect(page.locator("#results")).not_to_contain_text("Budget approval")
        page.locator("#q").fill("")
        page.locator("#search-submit").click()
        expect(page.locator("#results")).to_contain_text("Budget approval")

        # Item detail reader & proposal submission
        page.locator(".message-card", has_text="Q4 roadmap review").get_by_role("button", name="Open item").click()
        page.locator("#detail textarea").fill("Demo only reply")
        page.get_by_role("button", name="Request approval").click()
        expect(page.locator('.proposal-receipt')).to_contain_text('Review requested for work@example.test')

        # Approvals & Audit approve flow via #confirm-dialog
        page.locator("#manage").click()
        expect(page.locator("#pending-list")).to_contain_text("Demo only reply")
        page.get_by_role("button", name="Approve reply").click()
        expect(page.locator('#confirm-dialog')).to_contain_text('work@example.test')
        expect(page.locator('#confirm-dialog')).to_contain_text('Q4 roadmap review')
        expect(page.locator('#confirm-dialog')).to_contain_text('This demo sends no external messages.')
        self._confirm_dialog(page, "Confirm approve")
        expect(page.locator("#notice-text")).to_have_text("simulated")
        expect(page.locator("#audit-list")).to_contain_text("reply → simulated")

        # Demo Quick-Start Personal AI isolation
        page.locator("#inbox").click()
        page.get_by_role("button", name="Load Personal AI (demo)").click()
        page.get_by_text("Weekend plans").wait_for()
        self.assertEqual(page.get_by_text("Q4 roadmap review").count(), 0)
        self._assert_no_browser_storage(page)

        # Mobile 390x844 overflow check on /console
        self._assert_no_mobile_overflow(page, srv.base + "/console")

    def test_other_device_proposal_and_idle_lock(self):
        store, srv = self._start_server(demo=True,seed=True)
        grant = store.create_grant('Device', ['demo-work-gmail'], ['read','reply'])
        page = self._new_page()
        page.goto(srv.base + '/')
        self._unlock_owner(page)
        page.locator('#manage').click()
        store.propose(store.auth(grant['token']), 'demo-work-gmail', 'g-101', 'reply', 'From another device')
        expect(page.locator('#pending-list')).to_contain_text('From another device',timeout=3000)
        page.get_by_role('button',name='Approve reply').click()
        expect(page.locator('#confirm-dialog')).to_be_visible()
        store.revoke(grant['id'])
        expect(page.locator('#pending-list')).not_to_contain_text('From another device',timeout=3000)
        expect(page.locator('#confirm-dialog')).to_be_hidden()
        expect(page.locator('#confirm-dialog-body')).to_be_empty()
        page.evaluate("() => { const now = Date.now(); Date.now = () => now + 901000; document.dispatchEvent(new Event('visibilitychange')); }")
        expect(page.locator('#ownerToken')).to_be_visible()
        self.assertNotIn('From another device', page.content())
        self.assertNotIn('work@example.test', page.content())

    def test_idle_dashboard_uses_watch_instead_of_fetching_every_four_seconds(self):
        _, srv = self._start_server()
        page = self._new_page()
        calls = []
        page.on('request',lambda req:calls.append(urlsplit(req.url).path))
        page.goto(srv.base + '/')
        self._unlock_owner(page)
        page.wait_for_timeout(4800)
        self.assertIn('/api/owner/watch',calls)
        self.assertEqual(calls.count('/api/owner/snapshot'),1)
        with page.expect_response('**/api/owner/snapshot'):
            page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")

    def test_phone_owner_and_desktop_client_synchronise(self):
        store, srv = self._start_server()
        grant=store.create_grant('Desktop client',['demo-work-gmail'],['search','read','reply'])
        phone=self._new_page(390,844)
        desktop=self._new_page()
        phone.goto(srv.base+'/')
        self._unlock_owner(phone)
        phone.locator('#manage').click()
        desktop.goto(srv.base+'/console')
        desktop.locator('#token').fill(grant['token'])
        desktop.locator('#connect').click()
        desktop.locator('.message-card',has_text='Q4 roadmap review').get_by_role('button',name='Open item').click()
        desktop.locator('#detail textarea').fill('Sent for review on the phone')
        desktop.get_by_role('button',name='Request approval').click()
        expect(phone.locator('#pending-list')).to_contain_text('Sent for review on the phone',timeout=3000)
        phone.get_by_role('button',name='Reject').click()
        self._confirm_dialog(phone,'Confirm reject')
        expect(phone.locator('#audit-list')).to_contain_text('reply → rejected')
        phone.locator('#tab-access').click()
        phone.locator('.grant-card',has_text='Desktop client').get_by_role('button',name='Revoke').click()
        self._confirm_dialog(phone,'Confirm revoke')
        expect(desktop.locator('#client-connected-pill')).to_be_hidden(timeout=3000)
        expect(desktop.locator('#detail')).to_be_empty()
        expect(desktop.locator('#token')).to_have_value('')
        expect(desktop.locator('#results')).not_to_contain_text('Q4 roadmap review')
        self._assert_no_browser_storage(desktop)
        self._assert_no_browser_storage(phone)

    def test_separate_read_search_and_revocation(self):
        store, srv = self._start_server()
        page = self._new_page()
        page.goto(srv.base + '/console')
        for op in ['read', 'search']:
            grant = store.create_grant(op, ['demo-work-gmail'], [op])
            page.locator('#token').fill(grant['token'])
            page.locator('#connect').click()
            expect(page.locator('#client-connected-pill')).to_be_visible()
            if op == 'read':
                expect(page.locator('#searchForm')).to_be_hidden()
                page.locator('#exact-id').fill('g-101')
                page.get_by_role('button', name='Open by ID').click()
                expect(page.locator('#detail')).to_contain_text('Maya:')
            else:
                expect(page.locator('#results')).to_contain_text('Q4 roadmap')
                expect(page.locator('#detail')).to_be_empty()
                expect(page.locator('#results')).not_to_contain_text('Maya:')
                expect(page.get_by_role('button', name='Open item')).to_have_count(0)
        store.revoke(grant['id'])
        expect(page.locator('#client-connected-pill')).to_be_hidden(timeout=3000)
        expect(page.locator('#token')).to_have_value('')
        expect(page.locator('#results')).not_to_contain_text('Q4 roadmap')

    def test_overview_profiles_lock_and_emergency_stop(self):
        store, srv = self._start_server()
        page = self._new_page()
        page.goto(srv.base)
        self._unlock_owner(page)
        page.locator('#tab-access').click()
        builder = page.locator('#grant-builder-card')
        builder.locator('[value="demo-work-gmail"]').check()
        builder.get_by_label('Gmail label IDs for Work Gmail').fill('Label_1')
        builder.locator('#grant-duration').select_option('7200')
        builder.locator('summary').click()
        builder.get_by_label('New profile name').fill('Roadmap')
        builder.get_by_role('button', name='Save current permissions').click()
        expect(page.locator('#notice-text')).to_contain_text('Profile saved')
        page.reload()
        self._unlock_owner(page)
        builder.locator('summary').click()
        builder.get_by_label('Saved profile').select_option('Roadmap')
        expect(builder.locator('#grant-duration')).to_have_value('7200')
        builder.locator('#grant-name-input').fill('Reviewer')
        builder.get_by_role('button', name='Create scoped grant').click()
        page.get_by_role('button', name='Load in Unified inbox').click()
        expect(page.locator('#results')).to_contain_text('Q4 roadmap')
        expect(page.locator('#results')).not_to_contain_text('Design system')
        page.locator('#tab-overview').click()
        expect(page.locator('.access-matrix')).to_contain_text('Only Label_1')
        page.locator('#theme').click()
        expect(page.locator('html')).to_have_class('dark')
        self._assert_no_mobile_overflow(page)
        page.keyboard.press('Control+k')
        page.locator('#find-input').fill('Reviewer')
        page.keyboard.press('Enter')
        expect(page.locator('.grant-card')).to_be_focused()
        page.locator('#tab-overview').click()
        page.locator('#revoke-all').click()
        self._confirm_dialog(page, 'Revoke every grant')
        expect(page.locator('#notice-text')).to_contain_text('All client access revoked')
        self.assertTrue(all(g['revoked'] for g in store.grants()))
        expect(page.locator('#token')).to_have_value('')
        expect(page.locator('#results')).not_to_contain_text('Q4 roadmap')
        page.get_by_role('button', name='Lock', exact=True).click()
        expect(page.locator('#grant-builder-card')).to_be_empty()
        expect(page.locator('#audit-list')).to_be_empty()
        expect(page.locator('#overview-content')).to_be_empty()
        self._assert_no_browser_storage(page)

    def test_demo_shortcut_and_cancelled_approval(self):
        store, srv = self._start_server()
        page = self._new_page()
        page.goto(srv.base)
        self._unlock_owner(page)
        for _ in range(2):
            page.locator('#tab-accounts').click()
            page.locator('#accounts-demo-slot').get_by_role('button', name='Explore Work AI in Inbox').click()
            expect(page.locator('#results')).to_contain_text('Q4 roadmap')
        self.assertEqual(len(store.grants()), 1)
        page.locator('.message-card', has_text='Q4 roadmap').get_by_role('button', name='Open item').click()
        page.locator('#detail textarea').fill('Approval test')
        page.get_by_role('button', name='Request approval').click()
        expect(page.locator('#pending-badge')).to_have_text('1')
        page.locator('#tab-access').click()
        page.locator('.grant-card').get_by_role('button', name='Revoke').click()
        self._confirm_dialog(page, 'Confirm revoke')
        expect(page.locator('.grant-card')).to_contain_text('Revoked')
        page.locator('#inbox').click()
        expect(page.locator('#client-connected-pill')).to_be_hidden()
        expect(page.locator('#detail')).to_be_empty()
        expect(page.locator('#results')).not_to_contain_text('Q4 roadmap')
        page.locator('#manage').click()
        expect(page.locator('#pending-list')).to_contain_text('No pending actions')
        expect(page.locator('#audit-list')).to_contain_text('revoked')

    def test_ai_access_switchboard_and_approvals_ops(self):
        _, srv = self._start_server(demo=True, seed=True)
        page = self._new_page()

        page.goto(srv.base + "/", wait_until="networkidle")
        self._unlock_owner(page)
        page.locator("#tab-access").click()

        # Create scoped grant
        page.locator("#grant-name-input").fill("QA Agent")
        builder = page.locator("#grant-builder-card")
        builder.locator('label.check-tile', has_text="Work Gmail").locator("input").check()
        expect(builder.locator('[name="grant-perm"][value="comment"]')).to_be_disabled()
        builder.locator('label.check-tile', has_text="Work Outlook").locator("input").check()
        builder.locator('label.check-tile', has_text="reply").locator("input").check()
        builder.get_by_role("button", name="Create scoped grant").click()

        # One-time token reveal banner: Copy grant + Load in Unified inbox
        reveal = page.locator(".token-reveal")
        reveal.wait_for()
        expect(reveal).to_contain_text("Grant created for QA Agent")
        grant_token = reveal.locator(".token-reveal-code").inner_text().strip()
        self.assertTrue(grant_token.startswith("emcp_"))
        reveal.get_by_role("button", name="Copy grant").click()
        expect(reveal.get_by_role("button", name="Copied")).to_be_visible()
        self.assertEqual(page.evaluate("navigator.clipboard.readText()"), grant_token)
        reveal.get_by_role("button", name="Load in Unified inbox").click()

        expect(page.locator("#client-connected-pill")).to_have_text("Connected · 2 accounts")
        page.get_by_text("Q4 roadmap review").wait_for()
        self.assertEqual(page.get_by_text("Weekend plans").count(), 0)

        # Submit proposal then Reject in Approvals & Audit + Purge expired data
        page.locator(".message-card", has_text="Q4 roadmap review").get_by_role("button", name="Open item").click()
        page.locator("#detail textarea").fill("Proposal to reject")
        page.get_by_role("button", name="Request approval").click()
        expect(page.locator('.proposal-receipt')).to_contain_text('Review requested for work@example.test')
        page.get_by_role('button', name='Open Activity').click()
        expect(page.locator("#pending-list")).to_contain_text("Proposal to reject")
        page.get_by_role("button", name="Reject").click()
        self._confirm_dialog(page, "Confirm reject")
        expect(page.locator("#notice-text")).to_have_text("rejected")
        expect(page.locator("#pending-list")).to_contain_text("No pending actions")
        expect(page.locator("#audit-list")).to_contain_text("reply → rejected")

        page.locator("#purge-expired").click()
        expect(page.locator("#notice-text")).to_contain_text("Purged ")

        # Revoke grant via #confirm-dialog + verify instant Revoked state and rejected token
        page.locator("#tab-access").click()
        grant_card = page.locator(".grant-card", has_text="QA Agent")
        grant_card.get_by_role("button", name="Revoke").click()
        self._confirm_dialog(page, "Confirm revoke")
        expect(grant_card).to_have_class("grant-card is-revoked")
        expect(grant_card).to_contain_text("Revoked")
        expect(page.locator(".token-reveal")).to_have_count(0)

        page.locator("#inbox").click()
        page.locator("#token").fill(grant_token)
        page.locator("#connect").click()
        expect(page.locator("#notice-text")).to_contain_text("Invalid or revoked grant")

        # Disconnect an account via #confirm-dialog
        page.locator("#tab-accounts").click()
        offline_tile = page.locator(".account-tile", has_text="Offline test account")
        offline_tile.get_by_role("button", name="Disconnect").click()
        self._confirm_dialog(page, "Confirm disconnect")
        expect(page.locator("#notice-text")).to_contain_text("Disconnected Offline test account")
        expect(page.locator("#directory")).not_to_contain_text("Offline test account")
        self._assert_no_browser_storage(page)

    def test_local_agent_profile_and_plugin_review(self):
        # This live-mode store is empty. Registration stores a fake key without
        # probing a provider. The local command is inspected but never run.
        paths = {'codex': {'command': sys.executable, 'args': ['example adapter.py', '--acp']}}
        detection = mock.patch('everythingmcp.clients.installed_agents', return_value=paths)
        detection.start()
        self.addCleanup(detection.stop)
        _, srv = self._start_server(demo=False, seed=False)
        page = self._new_page()
        page.goto(srv.base + '/#overview')
        self._unlock_owner(page)
        page.locator('.setup-guide').get_by_role('button', name='Add agent').click()
        form = page.locator('#setup-dialog')
        picker = form.get_by_label('Agent or provider', exact=True)
        for key, arguments in [('antigravity', 'acp\n--process-per-session\n--disable-telemetry'),
                               ('devin', 'acp\n--process-model\nin-process'), ('claude', ''), ('codex', '')]:
            picker.select_option(key)
            expect(form.get_by_label('Arguments')).to_have_value(arguments)
            expect(form.get_by_label('Executable')).to_have_value('')
            expect(form.locator('.detected-path')).to_have_count(int(key == 'codex'))
        form.get_by_label('Connection name').fill('Test adapter')
        form.get_by_label('Executable').fill('Custom path')
        form.get_by_role('button', name='Use detected path').click()
        expect(form.get_by_label('Executable')).to_have_value(sys.executable)
        expect(form.get_by_label('Arguments')).to_have_value('example adapter.py\n--acp')
        form.get_by_role('button', name='Review connection').click()
        confirm = page.locator('#confirm-dialog')
        expect(confirm).to_contain_text('example adapter.py')
        expect(confirm).to_contain_text('system keychain')
        confirm.get_by_role('button', name='Cancel').click()
        form.get_by_role('button', name='Undo detected path').click()
        expect(form.get_by_label('Executable')).to_have_value('Custom path')
        expect(form.get_by_label('Arguments')).to_have_value('')
        expect(page.locator('#agent-list')).not_to_contain_text('Test adapter')
        picker.select_option('openai')
        form.get_by_label('Connection name').fill('Research API')
        form.get_by_label('API key').fill('isolated-key-for-test')
        form.get_by_label('Default model').fill('sample-api-model')
        form.get_by_label('Other allowed models').fill('sample-two')
        form.get_by_role('button', name='Review connection').click()
        expect(confirm).to_contain_text('sample-two')
        expect(confirm).not_to_contain_text('isolated-key-for-test')
        confirm.get_by_role('button', name='Cancel').click()
        expect(form.get_by_label('Maximum output tokens')).to_have_value('2048')
        expect(page.locator('#agent-list')).not_to_contain_text('Research API')
        form.get_by_role('button', name='Review connection').click()
        self._confirm_dialog(page, 'Add profile')
        expect(page.locator('#agent-list')).to_contain_text('Research API')
        expect(page.locator('#agent-list')).to_contain_text('sample-two')
        expect(page.locator('#agent-list')).to_contain_text('Private')
        expect(page.locator('#setup-body')).to_be_empty()

        page.locator('#tab-overview').click()
        expect(page.locator('.access-matrix')).to_contain_text('Research API')
        page.get_by_role('button', name='View profile').click()
        expect(page.locator('#agent-list .connection')).to_be_focused()
        page.locator('#tab-tools').click()
        page.get_by_role('button', name='Add tool').click()
        form.get_by_label('Connection type').select_option('plugin')
        manifest = form.get_by_label('Plugin manifest')
        manifest.fill('bad-format')
        form.get_by_role('button', name='Review connection').click()
        expect(form.get_by_role('alert')).to_contain_text('Use valid JSON')
        self._assert_no_mobile_overflow(page)
        config = {'kind': 'local', 'command': sys.executable, 'name': 'sample_json',
                  'description': 'Read a sample', 'input_schema': {'type': 'object'}}
        manifest.fill(json.dumps({'label': 'Validation', 'config': config}))
        form.get_by_role('button', name='Review connection').click()
        expect(confirm).to_contain_text(sys.executable)
        expect(confirm).to_contain_text('user permissions')
        self._confirm_dialog(page, 'Connect source')
        expect(page.locator('#source-list')).to_contain_text('Validation')
        page.locator('.tool-schema summary').click()
        expect(page.locator('.tool-schema pre')).to_contain_text('"type": "object"')
        page.get_by_role('button', name='Check connection').click()
        self._confirm_dialog(page, 'Run check')
        expect(form).to_contain_text('No call made')
        page.locator('#setup-close').click()
        page.get_by_role('button', name='Remove', exact=True).click()
        self._confirm_dialog(page, 'Remove connection')
        expect(page.locator('#source-list')).not_to_contain_text('Validation')
        self._assert_no_browser_storage(page)

    def test_usage_limits_route_review_and_recovery(self):
        from everythingmcp import agents, registry
        offline = mock.patch('everythingmcp.tasks.agents.run_agent', side_effect=AssertionError('Unexpected call'))
        provider = offline.start()
        self.addCleanup(offline.stop)
        store, srv = self._start_server(demo=False, seed=False)
        profile = agents.validate_profile(dict(kind='openai',api_key='isolated-test-only',model='fixture'))
        target = registry.install(store, 'agent', 'Editor', profile, agents.public_profile(profile))
        grant = store.create_grant('Reader', [], [], access=dict(agents={target:'allow'}))
        page = self._new_page()
        page.goto(srv.base + '/#agents')
        self._unlock_owner(page)
        button = page.get_by_role('button', name='Usage and limits')
        dialog = page.locator('#setup-dialog')
        button.click()
        dialog.get_by_label('Monthly task limit').fill('15')
        dialog.get_by_text('Estimates and monthly budgets').click()
        dialog.get_by_label('Input rate').fill('1')
        dialog.get_by_role('button', name='Review changes').click()
        expect(dialog.get_by_role('alert')).to_contain_text('both positive rates')
        dialog.get_by_label('Output rate').fill('3')
        dialog.get_by_label('Profile budget in USD').fill('0.25')
        dialog.get_by_label('All OpenAI profiles in USD').fill('6')
        dialog.get_by_label('Route by task').select_option('review')
        dialog.get_by_label('Priority').select_option('backup')
        dialog.get_by_role('button', name='Review changes').click()
        expect(page.locator('#confirm-dialog')).to_contain_text('changes the shared budget')
        self._confirm_dialog(page,'Save settings')
        expect(dialog).not_to_have_attribute('open','')
        expect(page.locator('#agent-list')).to_contain_text('review · backup')
        self._assert_no_mobile_overflow(page)
        button.click()
        expect(dialog.get_by_label('Monthly task limit')).to_have_value('15')
        expect(dialog.get_by_label('Profile budget in USD')).to_have_value('0.25')
        expect(dialog.get_by_label('Priority')).to_have_value('backup')
        for layout in (dialog, page.locator('#setup-body')):
            self.assertTrue(layout.evaluate('d=>d.scrollWidth<=d.clientWidth'))
        page.keyboard.press('Escape')

        headers = {'Authorization':'Bearer '+grant['token']}
        with httpx.Client(base_url=srv.base, headers=headers, trust_env=False) as client:
            result = client.post('/mcp',json=dict(jsonrpc='2.0',id=1,method='tools/call',
                params=dict(name='start_agent',arguments=dict(prompt='Review this',route='review')))).json()['result']
            self.assertFalse(result['isError'])
            task = json.loads(result['content'][0]['text'])
            self.assertEqual(task['state'],'awaiting_approval')
        page.goto(srv.base + '/#activity')
        expect(page.locator('#pending-list')).to_contain_text('review · backup')
        expect(page.locator('#pending-list')).to_contain_text('$0.006283')
        page.locator('#pending-list').get_by_role('button',name='Reject').click()
        self._confirm_dialog(page,'Confirm reject')
        expect(page.locator('#task-list')).to_contain_text('Rejected')
        provider.assert_not_called()
        self._assert_no_browser_storage(page)

    def test_demo_agent_tools_default_and_per_app_edits(self):
        store, srv = self._start_server()
        original = store.create_grant('Original app', ['demo-work-gmail'], ['search'])
        page = self._new_page()
        page.goto(srv.base + '/#agents')
        self._unlock_owner(page)
        page.get_by_role('button', name='Set up checkout demo').click()
        self._confirm_dialog(page, 'Add demo connections')
        expect(page.locator('#agent-list')).to_contain_text('Antigravity (demo)')
        self.assertEqual(store.auth(original['token'])['access'], {})
        page.locator('#tab-access').click()
        builder = page.locator('#grant-builder-card')
        label = 'Antigravity (demo) access'
        tool = 'Browser (demo) / test_checkout access'
        pair = 'Share Browser (demo) / test_checkout with Antigravity (demo)'
        expect(builder.get_by_label(label, exact=True)).to_have_value('')
        expect(builder.get_by_label(tool, exact=True)).to_have_value('')
        builder.get_by_label(label, exact=True).select_option('allow')
        builder.get_by_label(tool, exact=True).select_option('ask')
        expect(builder.get_by_label(pair)).not_to_be_checked()
        builder.get_by_label(pair).check()
        builder.get_by_label('Default agent').select_option(label='Antigravity (demo)')
        builder.get_by_label('Default model').select_option('sample')
        builder.locator('.profile-box summary').click()
        builder.get_by_label('Client name').fill('Unsaved editor grant')
        builder.get_by_label('New profile name').fill('Checkout tests')
        builder.get_by_role('button', name='Save current permissions').click()
        expect(page.locator('#notice-text')).to_contain_text('Profile saved')
        store.save_profile('Separate app', ['demo-github'], ['search'])
        expect(builder.get_by_label('Saved profile')).to_contain_text('Separate app')
        expect(builder.get_by_label('Saved profile')).to_have_value('Checkout tests')
        expect(builder.get_by_label('Client name')).to_have_value('Unsaved editor grant')
        expect(builder.get_by_label(pair)).to_be_checked()
        expect(builder.get_by_label('Default model')).to_have_value('sample')
        page.reload()
        self._unlock_owner(page)
        builder.locator('.profile-box summary').click()
        builder.get_by_label('Saved profile').select_option('Checkout tests')
        expect(builder.get_by_label(pair)).to_be_checked()
        expect(builder.get_by_label('Default model')).to_have_value('sample')
        builder.get_by_label('Client name').fill('Tool user')
        builder.get_by_role('button', name='Create scoped grant').click()
        expect(page.locator('#confirm-dialog')).to_contain_text('Ask every time')
        self._confirm_dialog(page, 'Create grant')
        reveal = page.locator('.token-reveal')
        expect(reveal).to_be_visible()
        token = reveal.locator('.token-reveal-code').inner_text()
        expect(reveal).not_to_contain_text('Load in Unified inbox')
        policy = store.auth(token)
        self.assertEqual((policy['accounts'], policy['permissions']), ([], []))
        access = policy['access']
        agent_id = access['default_agent']
        self.assertEqual(access['agents'], {agent_id: 'allow'})
        self.assertEqual(access['default_model'], 'sample')
        self.assertEqual(access['agent_tools'], {agent_id: list(access['tools'])})
        self.assertEqual(list(access['tools'].values()), ['ask'])
        self._assert_no_mobile_overflow(page)
        page.locator('#tab-overview').click()
        page.get_by_role('button', name='Agents 3').click()
        matrix = page.locator('.access-matrix')
        expect(matrix).to_contain_text('Default · sample')
        expect(matrix).to_contain_text('Allow')
        page.get_by_role('button', name='Tools 1').click()
        expect(matrix).to_contain_text('Shared with Antigravity (demo)')
        expect(matrix).to_contain_text('Ask every time')
        self.assertTrue(matrix.evaluate("table => table.scrollWidth <= table.parentElement.clientWidth"))
        matrix.get_by_role('button', name='Tool user').click()
        expect(page.locator('.grant-card', has_text='Tool user')).to_be_focused()
        page.locator('.grant-card', has_text='Tool user').get_by_role('button', name='Edit access').click()
        dialog = page.locator('#setup-dialog')
        expect(dialog.get_by_label(pair)).to_be_checked()
        dialog.get_by_label(label, exact=True).select_option('')
        expect(dialog.get_by_label(pair)).to_have_count(0)
        dialog.get_by_role('button', name='Review changes').click()
        self._confirm_dialog(page, 'Save changes')
        expect(page.locator('#notice-text')).to_contain_text('Updated app access')
        access = store.auth(token)['access']
        self.assertEqual(access['agent_tools'], {})
        self.assertEqual(access['agents'], {})
        self.assertEqual(access['default_agent'], '')
        self.assertEqual(list(access['tools'].values()), ['ask'])
        self.assertEqual(store.auth(original['token'])['access'], {})
        page.locator('.grant-card', has_text='Tool user').get_by_role('button', name='Edit access').click()
        dialog.get_by_label(label, exact=True).select_option('ask')
        dialog.get_by_role('button', name='Review changes').click()
        expect(page.locator('#confirm-dialog-title')).to_contain_text('Tool user')
        page.evaluate("() => { const now = Date.now(); Date.now = () => now + 901000; document.dispatchEvent(new Event('visibilitychange')); }")
        expect(page.locator('#ownerToken')).to_be_visible()
        self.assertNotIn('Tool user', page.content())
        self.assertNotIn(token, page.content())
        self.assertNotIn('test_checkout', page.content())
        self.assertEqual(store.auth(token)['access'], access)
        self._assert_no_browser_storage(page)

    def test_preview_connections_are_synthetic_and_responsive(self):
        store, srv = self._start_server()
        page = self._new_page(320, 720)
        calls = []
        page.on('request', lambda req: calls.append(urlsplit(req.url).path))
        page.goto(srv.base + '/preview#overview')
        page.get_by_role('button', name='Tools 1').click()
        expect(page.locator('.access-matrix')).to_contain_text('Shared with Code review')
        for width in (320, 390, 768, 1024, 1440):
            page.set_viewport_size({'width': width, 'height': 844})
            for tab in ('overview', 'accounts', 'agents', 'tools', 'access', 'activity', 'inbox'):
                page.locator(f'[data-tab="{tab}"]').click()
                self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth - window.innerWidth'),
                                     0, f'{tab} exceeded {width}px viewport')
        page.locator('#tab-access').click()
        preview = page.locator('.grant-card', has_text='Codex CLI')
        expect(preview).to_contain_text('Test browser')
        preview.get_by_role('button', name='Revoke').click()
        page.locator('#tab-tools').click()
        expect(page.locator('#source-list')).not_to_contain_text('Codex CLI')
        expect(page.locator('#source-list')).to_contain_text('Claude Code')
        page.locator('#tab-access').click()
        preview.get_by_role('button', name='Restore preview').click()
        page.locator('#tab-tools').click()
        expect(page.locator('#source-list')).to_contain_text('Codex CLI')
        self.assertFalse(any(path.startswith('/api/') for path in calls))
        self.assertEqual(store.grants(), [])
        self._assert_no_browser_storage(page)

    def test_demo_shortcut_does_not_expand_after_setup(self):
        store, srv = self._start_server()
        page = self._new_page(390, 844)
        page.goto(srv.base + '/#overview')
        self._unlock_owner(page)
        page.get_by_role('button', name='Set up checkout demo').click()
        self._confirm_dialog(page, 'Add demo connections')
        expect(page.locator('.access-matrix')).to_contain_text('private-dev')
        page.locator('#tab-accounts').click()
        page.get_by_label('Find an account').fill('private-dev')
        expect(page.locator('.account-tile')).to_have_count(1)
        expect(page.locator('.account-tile')).to_contain_text('Private')
        page.get_by_label('Find an account').fill('does not exist')
        page.get_by_role('button', name='Clear filter').click()
        page.locator('#accounts-demo-slot').get_by_role('button', name='Explore Work AI in Inbox').click()
        expect(page.locator('#results')).to_contain_text('Q4 roadmap review')
        grant = store.auth(page.locator('#token').input_value())
        self.assertEqual(set(grant['accounts']), {
            'demo-work-gmail', 'demo-outlook', 'demo-github', 'demo-gcalendar', 'demo-gdrive', 'demo-offline'
        })
        self.assertEqual(grant['access'], {})
        self._assert_no_mobile_overflow(page)
        store.disconnect('demo-github')
        expect(page.locator('#directory')).not_to_contain_text('Work GitHub')
        page.locator('#tab-accounts').click()
        page.locator('#accounts-demo-slot').get_by_role('button', name='Explore Work AI in Inbox').click()
        expect(page.locator('#results')).to_contain_text('Q4 roadmap review')
        remaining = store.auth(page.locator('#token').input_value())
        self.assertNotIn('comment', remaining['permissions'])
        self.assertNotIn('demo-github', remaining['accounts'])

    def test_delegation_review_tool_cancellation_and_revocation(self):
        store, srv = self._start_server()
        with httpx.Client(base_url=srv.base, trust_env=False) as client:
            def owner(op):
                response = client.post('/api/owner/' + op, json={},
                    headers={'Origin': srv.base, 'Authorization': 'Bearer ' + OWNER})
                response.raise_for_status()
                return response.json()

            owner('demo_setup')
            snapshot = owner('snapshot')['hitch']
            agent, tool = snapshot['agents'][0]['id'], snapshot['tools'][0]['id']
            grant = store.create_grant('Editor', ['checkout-gmail'], ['read', 'search'], access={
                'agents': {agent: 'ask'}, 'tools': {tool: 'ask'},
                'agent_tools': {agent: [tool]}, 'default_agent': agent
            })

            def invoke(name, **data):
                response = client.post('/mcp', headers={'Authorization': 'Bearer ' + grant['token']},
                    json={'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                          'params': {'name': name, 'arguments': data}})
                response.raise_for_status()
                result = response.json()['result']
                self.assertFalse(result['isError'])
                return json.loads(result['content'][0]['text'])

            share = invoke('preview_share', sources=[
                {'account_id': 'checkout-gmail', 'native_id': 'report-7', 'excerpt': 'My saved card'}
            ])
            submitted = invoke('start_agent', prompt='Check the saved-card issue.', tools=[tool],
                               share_id=share['share_id'])
            page = self._new_page()
            page.goto(submitted['approval_url'])
            self._unlock_owner(page)
            expect(page.locator('#pending-badge')).to_have_text('1')
            page.get_by_role('button', name='Review task').click()
            dialog = page.locator('#confirm-dialog')
            expect(dialog.locator('.source-review')).to_contain_text('My saved card')
            expect(dialog.locator('.source-review')).to_contain_text('help@shop.example.test')
            expect(dialog.get_by_role('link', name='Open source')).to_have_attribute(
                'href', 'https://mail.example.test/checkout-gmail/report-7')
            expect(dialog.locator('pre')).not_to_contain_text('help@shop.example.test')
            expect(dialog.locator('pre')).to_contain_text('Check the saved-card issue.')
            expect(dialog).to_contain_text('Browser (demo) / test_checkout')
            self._confirm_dialog(page, 'Approve once')
            page.get_by_role('button', name='Review tool').click()
            self._assert_no_mobile_overflow(page)
            expect(dialog).to_contain_text(submitted['id'])
            expect(dialog).to_contain_text('Review by')
            expect(dialog.locator('pre')).to_have_text('{}')
            self._confirm_dialog(page, 'Approve once')
            completed = invoke('task_status', id=submitted['id'], wait_seconds=4)
            self.assertEqual(completed['state'], 'completed')
            self.assertIn('409', completed['result']['text'])
            expect(page.locator('#task-list')).to_contain_text('Completed')
            expect(page.locator('#pending-badge')).to_be_hidden()

            rejected = invoke('invoke_tool', tool_id=tool, arguments={'saved_card': False})
            page.locator('#pending-list').get_by_role('button', name='Reject').click()
            self._confirm_dialog(page, 'Confirm reject')
            self.assertEqual(invoke('task_status', id=rejected['id'])['state'], 'rejected')
            second = invoke('start_agent', prompt='Test stopping a paused call', tools=[tool])
            page.get_by_role('button', name='Review task').click()
            self._confirm_dialog(page, 'Approve once')
            page.get_by_role('button', name='Review tool').wait_for()
            page.get_by_role('button', name='Cancel task').click()
            self._confirm_dialog(page, 'Stop task')
            expect(page.locator('#pending-badge')).to_be_hidden()
            self.assertEqual(invoke('task_status', id=second['id'])['state'], 'cancelled')

            invoke('invoke_tool', tool_id=tool, arguments={'saved_card': True})
            page.get_by_role('button', name='Review tool').click()
            expect(dialog.locator('pre')).to_contain_text('saved_card')
            store.revoke(grant['id'])
            expect(dialog).to_be_hidden()
            expect(page.locator('#confirm-dialog-body')).to_be_empty()
            expect(page.locator('#task-list')).to_be_empty()
            self._assert_no_browser_storage(page)

    def test_local_acp_and_stdio_setup_without_grants_or_prompts(self):
        store, srv = self._start_server(demo=False, seed=False)
        fixtures = Path(__file__).resolve().parent / 'fixtures'
        audit = Path(store.path).parent / 'acp-test.log'
        page = self._new_page()
        page.goto(srv.base + '/#agents')
        self._unlock_owner(page)
        form = page.locator('#setup-dialog')
        confirm = page.locator('#confirm-dialog')
        page.get_by_role('button', name='Add agent').click()
        form.get_by_label('Agent or provider', exact=True).select_option('acp')
        form.get_by_label('Connection name').fill('Fixture ACP')
        form.get_by_label('Executable').fill(sys.executable)
        args = [str(fixtures / 'agent_acp.py'), '--mode', 'auth', '--log', str(audit)]
        form.get_by_label('Arguments').fill('\n'.join(args))
        form.get_by_text('Sign-in options', exact=True).click()
        form.get_by_label('Authentication method').fill('test-key')
        form.get_by_label('Default model').fill('fixture-deep')
        form.get_by_role('button', name='Review connection').click()
        expect(confirm).to_contain_text('agent_acp.py')
        self._confirm_dialog(page, 'Add profile')
        expect(page.locator('#agent-list')).to_contain_text('Fixture ACP')
        self.assertFalse(audit.exists())
        page.get_by_role('button', name='Check connection').click()
        self._confirm_dialog(page, 'Run check')
        expect(form).to_contain_text('No prompt was sent', timeout=15000)
        expect(form).to_contain_text('fixture-deep')
        expect(form).to_contain_text('fixture-fast')
        expect(form).to_contain_text('test-key')
        methods = audit.read_text(encoding='utf-8')
        self.assertIn('authenticate', methods)
        self.assertIn('session/set_config_option', methods)
        self.assertNotIn('session/prompt', methods)
        page.locator('#setup-close').click()
        # The probe's extra advertised model never expands the profile.
        expect(page.locator('#agent-list')).not_to_contain_text('fixture-fast')

        page.locator('#tab-tools').click()
        page.get_by_role('button', name='Add tool').click()
        form.get_by_label('Connection type').select_option('stdio')
        form.get_by_label('Connection name').fill('Fixture checkout')
        form.get_by_label('Executable').fill(sys.executable)
        form.get_by_label('Arguments').fill(str(fixtures / 'agent_tool.py'))
        form.get_by_text('Working folder and environment', exact=True).click()
        form.get_by_role('button', name='Add variable').click()
        form.get_by_label('Variable name').fill('TEST_RUN_ID')
        form.get_by_label('Variable value').fill('bridge-test')
        form.get_by_role('button', name='Review connection').click()
        expect(confirm).to_contain_text('TEST_RUN_ID')
        expect(confirm).not_to_contain_text('bridge-test')
        expect(confirm).to_contain_text('Hitch will start this program now')
        self._confirm_dialog(page, 'Connect source')
        listing = page.locator('#source-list')
        expect(listing).to_contain_text('check_checkout', timeout=20000)
        expect(listing).to_contain_text('Private')
        listing.locator('.tool-schema summary').click()
        expect(listing).to_contain_text('"site"')
        page.get_by_role('button', name='Check connection').click()
        self._confirm_dialog(page, 'Run check')
        expect(form).to_contain_text('Installed definitions match', timeout=20000)
        page.locator('#setup-close').click()
        self.assertEqual(store.grants(), [])
        self.assertNotIn('bridge-test', page.content())
        self._assert_no_browser_storage(page)

    def test_live_provider_scopes_match_explicit_write_proposals(self):
        # No OAuth navigation or external traffic. A stub identity is the only
        # provider interaction in this isolated live-mode store.
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                store, srv = self._start_server(demo=False, seed=False, live_writes=enabled)
                page = self._new_page()
                page.goto(srv.base)
                self._unlock_owner(page)
                page.locator('#connect-account').click()
                dialog = page.locator('#connect-dialog')
                dialog.locator('.readiness-option', has_text='Gmail').click()
                expect(dialog).to_contain_text('gmail.readonly')
                expect(dialog).not_to_contain_text('gmail.send')
                checkbox = dialog.get_by_role('checkbox')
                expect(checkbox).not_to_be_checked()
                if enabled:
                    checkbox.check()
                    expect(dialog).to_contain_text('gmail.send')
                    checkbox.uncheck()
                    expect(dialog).not_to_contain_text('gmail.send')
                    checkbox.check()
                else:
                    expect(checkbox).to_be_disabled()
                    checkbox.evaluate("el => el.checked = true")
                dialog.get_by_label('Account label').fill('Test Gmail')
                dialog.locator('details summary', has_text='Connect manually').click()
                dialog.get_by_label('Gmail access token').fill('synthetic-provider-token')
                with mock.patch.object(store.adapter('gmail'), 'identity', return_value='qa@example.test'):
                    with page.expect_request('**/api/owner/connect') as request:
                        dialog.get_by_role('button', name='Verify and connect').click()
                    expect(page.locator('#directory')).to_contain_text('qa@example.test')
                self.assertEqual(request.value.post_data_json['write'], enabled)
                self.assertEqual('reply' in store.accounts()[0]['capabilities'], enabled)
                page.locator('#tab-access').click()
                expect(page.locator('input[name="grant-perm"][value="reply"]')).not_to_be_checked()
                self.assertEqual(store.grants(), [])
                self._assert_no_browser_storage(page)

    def test_unsaved_acp_discovery_and_explicit_model_choices(self):
        store, srv = self._start_server(demo=False, seed=False)
        fixture = Path(__file__).resolve().parent / 'fixtures' / 'agent_acp.py'
        audit = Path(store.path).parent / 'discovery.log'
        page = self._new_page()
        page.goto(srv.base + '/#agents')
        self._unlock_owner(page)
        page.get_by_role('button', name='Add agent').click()
        form = page.locator('#setup-dialog')
        confirm = page.locator('#confirm-dialog')
        form.get_by_label('Agent or provider', exact=True).select_option('acp')
        form.get_by_label('Executable').fill(sys.executable)
        args = [str(fixture), '--mode', 'auth', '--log', str(audit)]
        form.get_by_label('Arguments').fill('\n'.join(args))
        form.get_by_text('Working folder and environment', exact=True).click()
        form.get_by_role('button', name='Add variable').click()
        form.get_by_label('Variable name').fill('TEST_KEY')
        form.get_by_label('Variable value').fill('fictional-credential')
        default = form.get_by_label('Default model')
        default.fill('old-model')
        method = form.get_by_label('Authentication method')
        models = form.get_by_label('Advertised models')
        check = form.get_by_role('button', name='Check agent')
        check.click()
        expect(confirm).to_contain_text('agent_acp.py')
        expect(confirm).to_contain_text('TEST_KEY')
        expect(confirm).not_to_contain_text('fictional-credential')
        self._confirm_dialog(page, 'Cancel')
        self.assertFalse(audit.exists())

        check.click()
        self._confirm_dialog(page, 'Run check')
        use = form.get_by_role('button', name='Use test-key')
        expect(use).to_be_visible(timeout=15000)
        expect(default).to_have_value('old-model')
        expect(method).to_have_value('')
        expect(models).to_have_count(0)
        expect(form.get_by_label('Variable value')).to_have_value('fictional-credential')
        use.click()
        expect(method).to_have_value('test-key')
        check.click()
        self._confirm_dialog(page, 'Run check')
        expect(models).to_be_visible(timeout=15000)
        expect(models).to_have_value('')
        expect(default).to_have_value('old-model')
        expect(form).to_contain_text('Some chosen models were not listed')
        with store.db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM hitch_connections').fetchone()[0], 0)
        self._assert_no_mobile_overflow(page)
        models.select_option('fixture-deep')
        expect(default).to_have_value('old-model')
        form.get_by_role('button', name='Set default').click()
        expect(default).to_have_value('fixture-deep')
        models.select_option('fixture-fast')
        form.get_by_role('button', name='Also allow').click()
        expect(form.get_by_role('button', name='Allowed', exact=True)).to_be_disabled()
        form.get_by_label('Arguments').fill('\n'.join(args + ['--name', 'New profile']))
        expect(models).to_have_count(0)
        expect(form).to_contain_text('Launch settings changed')
        expect(default).to_have_value('fixture-deep')
        remove = form.get_by_role('button', name='Remove model fixture-fast')
        remove.click()
        expect(remove).to_have_count(0)
        check.click()
        self._confirm_dialog(page, 'Run check')
        expect(models).to_be_visible(timeout=15000)
        expect(models).to_have_value('')
        models.select_option('fixture-fast')
        form.get_by_role('button', name='Also allow').click()
        form.get_by_label('Connection name').fill('Checked agent')
        form.get_by_role('button', name='Review connection').click()
        expect(confirm).to_contain_text('fixture-deep, fixture-fast')
        expect(confirm).not_to_contain_text('fictional-credential')
        self._confirm_dialog(page, 'Add profile')
        expect(page.locator('#agent-list')).to_contain_text('Checked agent')
        expect(page.locator('#agent-list')).to_contain_text('fixture-deep')
        expect(page.locator('#agent-list')).to_contain_text('fixture-fast')
        self.assertFalse(store.grants())
        self.assertNotIn('session/prompt', audit.read_text(encoding='utf-8'))
        self._assert_no_browser_storage(page)

    def test_unsaved_discovery_ignores_late_results_and_missing_models(self):
        from threading import Event
        _, srv = self._start_server(demo=False, seed=False)
        page = self._new_page(320, 720)
        page.goto(srv.base + '/#agents')
        self._unlock_owner(page)
        page.get_by_role('button', name='Add agent').click()
        form = page.locator('#setup-dialog')
        types = form.get_by_label('Agent or provider', exact=True)
        types.select_option('acp')
        form.get_by_label('Executable').fill(sys.executable)
        args = form.get_by_label('Arguments')
        args.fill(str(Path(__file__).resolve().parent / 'fixtures' / 'agent_acp.py'))
        check = form.get_by_role('button', name='Check agent')
        models = form.get_by_label('Advertised models')
        started, resume = Event(), Event()

        def late(settings):
            started.set()
            resume.wait(10)
            return dict(ok=True, message='Old session', models=['old-id'], auth_methods=['old-method'])

        with mock.patch('everythingmcp.management.agents.probe_profile', side_effect=late):
            check.click()
            self._confirm_dialog(page, 'Run check')
            try:
                self.assertTrue(started.wait(5))
                expect(form.get_by_role('button', name='Review connection')).to_be_disabled()
                args.fill(args.input_value() + '\n--mode\nno-models')
            finally:
                resume.set()
            expect(check).to_be_enabled()
        expect(models).to_have_count(0)
        expect(form).not_to_contain_text('old-method')
        check.click()
        self._confirm_dialog(page, 'Run check')
        expect(form).to_contain_text('did not list selectable models', timeout=15000)
        expect(form.get_by_label('Default model')).to_have_value('')
        expect(models).to_have_count(0)
        types.select_option('openai')
        expect(check).to_have_count(0)
        expect(form.get_by_label('API key')).to_be_visible()
        expect(form.get_by_role('button', name='Review connection')).to_be_enabled()
        self._assert_no_browser_storage(page)

    def test_local_model_profile_limited_to_reviewed_choices(self):
        store, srv = self._start_server(demo=False, seed=False)
        model_server = ThreadingHTTPServer(('127.0.0.1', 0), _ModelListHandler)
        model_server.key, model_server.calls = 'local-fixture-only', []
        self.addCleanup(model_server.server_close)
        thread = Thread(target=model_server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(model_server.shutdown)
        base = f'http://127.0.0.1:{model_server.server_port}/v1'
        page = self._new_page()
        page.goto(srv.base + '/#agents')
        self._unlock_owner(page)
        page.get_by_role('button', name='Add agent').click()
        form = page.locator('#setup-dialog')
        confirm = page.locator('#confirm-dialog')
        form.get_by_label('Agent or provider', exact=True).select_option('local_chat')
        form.get_by_label('Connection name').fill('Local writer')
        port = form.get_by_label('Server port')
        expect(port).to_have_value('8080')
        port.fill(str(model_server.server_port))
        expect(form).to_contain_text(base)
        check = form.get_by_role('button', name='Check models')
        check.click()
        expect(confirm).to_contain_text(base + '/models')
        self._confirm_dialog(page, 'Cancel')
        self.assertEqual(model_server.calls, [])
        check.click()
        self._confirm_dialog(page, 'Run check')
        expect(form.locator('.agent-discovery .alert-error')).to_be_visible()
        expect(form).not_to_contain_text('private response')
        expect(port).to_have_value(str(model_server.server_port))
        self.assertEqual(model_server.calls, [('GET', '/v1/models', False)])
        form.get_by_label('Local API key').fill(model_server.key)
        self._assert_no_mobile_overflow(page)
        check.click()
        expect(confirm).to_contain_text(base + '/models')
        expect(confirm).not_to_contain_text(model_server.key)
        self._confirm_dialog(page, 'Run check')
        models = form.get_by_label('Advertised models')
        expect(models).to_have_value('')
        default = form.get_by_label('Default model')
        expect(default).to_have_value('')
        self.assertTrue(default.evaluate('(field) => field.required'))
        models.select_option('tiny-test')
        form.get_by_role('button', name='Set default').click()
        models.select_option('deep-test')
        form.get_by_role('button', name='Also allow').click()
        form.get_by_label('Maximum output tokens').fill('512')
        form.get_by_role('button', name='Review connection').click()
        expect(confirm).to_contain_text(base + '/models')
        expect(confirm).to_contain_text(base + '/chat/completions')
        expect(confirm).to_contain_text('tiny-test, deep-test')
        expect(confirm).not_to_contain_text('extra-test')
        expect(confirm).not_to_contain_text(model_server.key)
        self._confirm_dialog(page, 'Add profile')
        card = page.locator('#agent-list .connection')
        for text in ('Local writer', 'Private', base, 'tiny-test', 'deep-test', '512 tokens', 'Unsupported'):
            expect(card).to_contain_text(text)
        expect(card).not_to_contain_text('extra-test')
        expect(card).not_to_contain_text(model_server.key)
        self.assertFalse(store.grants())
        card.get_by_role('button', name='Check connection').click()
        expect(confirm).to_contain_text(base + '/models')
        expect(confirm).not_to_contain_text(model_server.key)
        self._confirm_dialog(page, 'Run check')
        expect(form).to_contain_text('extra-test')
        expect(form).not_to_contain_text(model_server.key)
        expect(card).not_to_contain_text('extra-test')
        self.assertEqual(model_server.calls, [('GET', '/v1/models', False),
                                             ('GET', '/v1/models', True), ('GET', '/v1/models', True)])
        self._assert_no_browser_storage(page)

    def test_consent_oauth_flow_and_mobile(self):
        store, srv = self._start_server(demo=True, seed=True)
        read_store, read_srv = self._start_server(demo=False, seed=False)
        with mock.patch.object(read_store.adapter('github'), 'identity', return_value='read-only-user'):
            read_store.connect('github', 'Read only', 'isolated-test-credential')
        _, write_srv = self._start_server(demo=False, live_writes=True, seed=True)
        cb_srv = ThreadingHTTPServer(("127.0.0.1", 0), _CallbackHandler)
        self.addCleanup(cb_srv.server_close)
        cb_thread = Thread(target=cb_srv.serve_forever, daemon=True)
        cb_thread.start()
        self.addCleanup(cb_thread.join, 2)
        self.addCleanup(cb_srv.shutdown)
        callback_redirect = f"http://127.0.0.1:{cb_srv.server_port}/callback"

        page = self._new_page()

        approve_url, approve_state = _create_consent_request(srv.base, callback_redirect, "Playwright OAuth Approve")
        page.goto(approve_url, wait_until="networkidle")

        # Pre-unlock non-disclosure check
        body_text = page.locator("body").inner_text()
        self.assertNotIn("work@example.test", body_text)
        self.assertNotIn("personal@example.test", body_text)
        expect(page.locator(".consent-badge")).to_contain_text("UNVERIFIED CLIENT NAME (DCR)")

        # Mobile 390x844 check on locked /consent
        self._assert_no_mobile_overflow(page)
        page.set_viewport_size({"width": 1440, "height": 900})

        # Wrong owner token -> 401 styled error page with retry link
        page.locator('input[name="owner_token"]').fill("wrong-owner-token")
        resp_ctx = page.expect_response(lambda r: r.url.endswith("/consent") and r.request.method == "POST")
        with resp_ctx as resp_info:
            page.get_by_role("button", name="Unlock consent").click()
        self.assertEqual(resp_info.value.status, 401)
        expect(page.locator("h1")).to_have_text("Owner authentication failed")
        page.get_by_role("link", name="Retry unlock").click()

        # Valid unlock -> provider-grouped accounts + Read/Write operations + client-side validation
        page.locator('input[name="owner_token"]').fill(OWNER)
        page.get_by_role("button", name="Unlock consent").click()
        expect(page.locator(".consent-groups")).to_contain_text("Gmail")
        expect(page.locator(".consent-groups")).to_contain_text("Work Gmail")
        expect(page.locator('input[name="permission"][value="search"]')).to_be_checked()
        expect(page.locator('input[name="permission"][value="read"]')).to_be_checked()
        for op in ('reply', 'comment'):
            control = page.locator(f'input[name="permission"][value="{op}"]')
            expect(control).to_be_enabled()
            expect(control).not_to_be_checked()

        # 0 accounts selected -> client-side validation error without submitting
        page.get_by_role("button", name="Authorize selected access").click()
        err_box = page.locator("#consent-client-error")
        expect(err_box).to_be_visible()
        expect(err_box).to_contain_text("Select at least one account")

        # 0 operations selected -> client-side validation error
        page.locator('input[name="account"][value="demo-work-gmail"]').check()
        page.locator('input[name="permission"][value="search"]').uncheck()
        page.locator('input[name="permission"][value="read"]').uncheck()
        page.get_by_role("button", name="Authorize selected access").click()
        expect(err_box).to_contain_text("Select at least one operation")
        page.locator('input[name="permission"][value="reply"]').check()
        page.get_by_role("button", name="Authorize selected access").click()
        expect(err_box).to_contain_text("Select read")
        page.locator('input[name="permission"][value="reply"]').uncheck()

        # Mobile 390x844 check on unlocked /consent
        self._assert_no_mobile_overflow(page)
        page.set_viewport_size({"width": 1440, "height": 900})

        # Approve selected access -> callback redirect with code, state, iss
        page.locator('input[name="permission"][value="search"]').check()
        page.locator('input[name="permission"][value="read"]').check()
        page.get_by_role("button", name="Authorize selected access").click()
        page.wait_for_url(callback_redirect + "**")
        q = parse_qs(urlsplit(page.url).query)
        self.assertIn("code", q)
        self.assertEqual(q["state"], [approve_state])
        self.assertEqual(q["iss"], [srv.base + "/"])
        self.assertEqual(len(store.grants()), 1)
        self.assertEqual(json.loads(store.grants()[0]["accounts"]), ["demo-work-gmail"])
        self.assertCountEqual(json.loads(store.grants()[0]["permissions"]), ["search", "read"])

        # Deny flow
        deny_url, deny_state = _create_consent_request(srv.base, callback_redirect, "Playwright OAuth Deny")
        page.goto(deny_url, wait_until="networkidle")
        page.locator('input[name="owner_token"]').fill(OWNER)
        page.get_by_role("button", name="Unlock consent").click()
        page.get_by_role("button", name="Deny access").click()
        page.wait_for_url(callback_redirect + "**")
        q_deny = parse_qs(urlsplit(page.url).query)
        self.assertEqual(q_deny["error"], ["access_denied"])
        self.assertEqual(q_deny["state"], [deny_state])
        self.assertEqual(len(store.grants()), 1)

        # A second OAuth client can share one tool without any account access.
        with httpx.Client(base_url=srv.base, trust_env=False) as client:
            client.post('/api/owner/demo_setup', json={},
                        headers={'Origin': srv.base, 'Authorization': 'Bearer ' + OWNER}).raise_for_status()
        tool_url, _ = _create_consent_request(srv.base, callback_redirect, "Tool only")
        page.goto(tool_url)
        expect(page.locator('body')).not_to_contain_text('test_checkout')
        page.locator('input[name="owner_token"]').fill(OWNER)
        page.get_by_role("button", name="Unlock consent").click()
        expect(page.locator('input[name="agent"]:checked, input[name="tool"]:checked')).to_have_count(0)
        tool = page.locator('input[name="tool"]').first
        tool_id = tool.input_value()
        tool.check()
        self._assert_no_mobile_overflow(page)
        with page.expect_request(lambda r: r.url.endswith('/consent') and r.method == 'POST') as submit:
            page.get_by_role("button", name="Authorize selected access").click()
        self.assertNotIn("permission", parse_qs(submit.value.post_data))
        page.wait_for_url(callback_redirect + "**")
        grant = store.grants()[0]
        self.assertEqual(json.loads(grant['accounts']), [])
        self.assertEqual(json.loads(grant['permissions']), [])
        self.assertEqual(grant['access']['tools'], {tool_id: 'ask'})
        self.assertFalse(grant['access'].get('agents'))
        self.assertFalse(grant['access'].get('agent_tools'))

        # Read-only live settings omit writes from both the form POST and the saved grant.
        read_url, _ = _create_consent_request(read_srv.base, callback_redirect, "Read-only client")
        page.goto(read_url)
        page.locator('input[name="owner_token"]').fill(OWNER)
        page.get_by_role("button", name="Unlock consent").click()
        page.locator('input[name="account"]').check()
        for op in ('reply', 'comment'):
            control = page.locator(f'input[name="permission"][value="{op}"]')
            expect(control).to_be_disabled()
            expect(control).not_to_be_checked()
        with page.expect_request(lambda r: r.url.endswith('/consent') and r.method == 'POST') as submit:
            page.get_by_role("button", name="Authorize selected access").click()
        self.assertCountEqual(parse_qs(submit.value.post_data)['permission'], ['search', 'read'])
        page.wait_for_url(callback_redirect + "**")
        self.assertCountEqual(json.loads(read_store.grants()[0]['permissions']), ['search', 'read'])

        # Write operations enabled when live_writes=True
        write_url, _ = _create_consent_request(write_srv.base, callback_redirect, "Playwright Write Opt-In")
        page.goto(write_url, wait_until="networkidle")
        page.locator('input[name="owner_token"]').fill(OWNER)
        page.get_by_role("button", name="Unlock consent").click()
        for op in ('reply', 'comment'):
            control = page.locator(f'input[name="permission"][value="{op}"]')
            expect(control).to_be_enabled()
            expect(control).not_to_be_checked()
        self._assert_no_browser_storage(page)
