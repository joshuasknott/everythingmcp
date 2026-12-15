"""Owner review on desktop and phone with a local, disposable MCP server."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet
import httpx

from everythingmcp import registry
from everythingmcp.store import Store
from http_fixture import LiveServer
from test_browser import OWNER, _resolve_chromium, expect, sync_playwright
from test_native_content import FIXTURE
from test_tool_catalog import Fixture, NAME, PRIVATE, URL


@unittest.skipUnless(sync_playwright, 'Playwright required')
class ContentSetup(unittest.TestCase):
    def setUp(self):
        path, available = _resolve_chromium()
        if not available:
            self.skipTest('Chromium required')
        self.enterContext(patch('everythingmcp.clients.installed_agents', return_value={}))
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.trace, self.mode = directory / 'log', directory / 'mode'
        self.store = Store(directory / 'empty.sqlite', Fernet.generate_key())
        server = LiveServer(self.store, OWNER)
        self.addCleanup(server.close)
        pw = self.enterContext(sync_playwright())
        browser = pw.chromium.launch(headless=True, executable_path=path)
        self.addCleanup(browser.close)
        self.page = page = browser.new_page(viewport=dict(width=1440, height=900))
        self.errors = []
        page.on('pageerror', lambda err: self.errors.append(str(err)))
        page.set_default_timeout(6000)
        page.goto(server.base + '/#tools')
        page.locator('#ownerToken').fill(OWNER)
        page.locator('#loadOwner').click()
        page.locator('#tab-tools').click()
        page.get_by_role('button', name='Add tool', exact=True).click()
        self.form = page.locator('#setup-dialog')
        self.confirm = page.locator('#confirm-dialog')

    def inspect(self, dialog, state):
        self.assertFalse(self.errors)
        self.assertTrue(dialog.evaluate('d => d.scrollWidth <= d.clientWidth'), state)
        self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), state)

    def test_review_retry_and_choose_individual_items(self):
        page, form = self.page, self.form
        self.mode.write_text('duplicate')
        form.get_by_label('Connection type').select_option('plugin')
        form.get_by_label('Plugin manifest').fill(json.dumps(dict(label='Manifest', config=dict(
            kind='http', url='https://example.test', import_resources=True))))
        form.get_by_role('button', name='Review connection').click()
        expect(form.get_by_role('alert')).to_contain_text('opt in')
        form.get_by_label('Connection type').select_option('stdio')
        form.get_by_label('Connection name').fill('Report library')
        form.get_by_label('Executable').fill(sys.executable)
        form.get_by_label('Arguments').fill('\n'.join(map(str, ['-I', FIXTURE.absolute(), self.trace, self.mode])))
        form.get_by_text('Resources and prompts', exact=True).click()
        for label in ('List resources', 'List prompts'):
            checkbox = form.get_by_label(label, exact=True)
            expect(checkbox).not_to_be_checked()
            checkbox.check()
        self.inspect(form, 'item-selection')
        form.get_by_role('button', name='Review connection').click()
        expect(self.confirm).to_contain_text('Tools, resources, prompts')
        self.assertFalse(self.trace.exists())
        self.confirm.get_by_role('button', name='Connect source').click()
        expect(form.get_by_role('alert')).to_contain_text('unique')
        self.inspect(form, 'duplicate-items')
        self.mode.write_text('normal')
        page.set_viewport_size(dict(width=390, height=844))
        expect(form.get_by_label('List prompts')).to_be_checked()
        form.get_by_role('button', name='Review connection').click()
        self.inspect(self.confirm, 'item-confirmation')
        self.confirm.get_by_role('button', name='Connect source').click()
        listing = page.locator('#source-list')
        expect(listing).to_contain_text('1 tool, 2 resources, 1 prompt')
        expect(listing).to_contain_text('Prompt · Review')
        expect(listing).not_to_contain_text('file:///')
        self.inspect(listing, 'items-phone')
        page.locator('#tab-access').click()
        builder = page.locator('#grant-builder-card')
        prompt = builder.get_by_label('Report library / Prompt · Review access')
        resource = builder.get_by_label('Report library / Resource · Checkout log')
        expect(prompt).to_have_value('')
        expect(resource).to_have_value('')
        prompt.select_option('ask')
        resource.select_option('allow')
        self.inspect(builder.locator('.sharing-editor'), 'item-access-phone')
        self.assertFalse(self.store.grants())
        self.assertNotIn('resources/read', self.trace.read_text())
        self.assertNotIn('prompts/get', self.trace.read_text())

    def prefill(self, kind, **values):
        self.form.locator('form').evaluate("""async (old, [kind, initial]) => {
            const {connectionForm} = await import('/ui/connection-forms.js');
            const form = connectionForm({}, 'source', kind, initial);
            old.replaceWith(form);
        }""", [kind, values])

    def test_reviewed_gallery_fields_never_prefill_credentials_or_permissions(self):
        self.prefill('http', url='https://example.test/mcp', oauth=True, registeredClient=True,
                     scopes='read files', token='secret', secret='secret', import_resources=True)
        expect(self.form.get_by_label('Server access')).to_have_value('oauth')
        expect(self.form.get_by_label('Scopes')).to_have_value('read files')
        expect(self.form.get_by_label('Bearer token')).not_to_be_visible()
        expect(self.form.get_by_label('Client secret')).to_have_value('')
        self.form.get_by_text('Resources and prompts', exact=True).click()
        expect(self.form.get_by_label('List resources')).not_to_be_checked()
        self.inspect(self.form, 'item-oauth')
        self.page.set_viewport_size(dict(width=390, height=844))
        self.prefill('stdio', envKeys=['API_KEY'], env={'API_KEY':'secret'}, command='/example')
        expect(self.form.get_by_label('Variable name')).to_have_value('API_KEY')
        expect(self.form.get_by_label('Variable value')).to_have_value('')
        self.inspect(self.form, 'item-env')
        self.assertFalse(self.trace.exists())

    def test_protocol_choice_and_remote_agent_prefill(self):
        page, form = self.page, self.form
        expect(form.get_by_label('MCP protocol')).to_have_value('legacy')
        form.get_by_label('Connection name').fill('Catalogue')
        form.get_by_label('Server URL').fill('http://127.0.0.1:7654')
        form.get_by_label('MCP protocol').select_option('modern')
        form.get_by_role('button', name='Review connection').click()
        expect(form.get_by_role('alert')).to_contain_text('requires public HTTPS')
        self.inspect(form, 'modern-protocol')
        page.set_viewport_size(dict(width=390, height=844))
        form.get_by_label('Server URL').fill('https://mcp.shop.com/')
        with patch('everythingmcp.tool_sources.discover') as discover:
            form.get_by_role('button', name='Review connection').click()
            expect(self.confirm).to_contain_text('No purchase tools')
            expect(self.confirm).to_contain_text('MCP 2026-07-28')
            self.inspect(self.confirm, 'modern-shop')
            self.confirm.get_by_role('button', name='Cancel').click()
            discover.assert_not_called()
        self.prefill('http', url='https://mcp.shop.com/', modern=True, publicOnly=True)
        expect(form.get_by_label('MCP protocol')).to_have_value('modern')
        self.inspect(form, 'modern-phone')
        form.locator('form').evaluate("""async old => {
            const {connectionForm} = await import('/ui/connection-forms.js');
            const state = {hitch:{providers:[{kind:'a2a',name:'Remote agent',guide:'Use an A2A service with a public agent card.'}]}};
            old.replaceWith(connectionForm({state}, 'agent', 'a2a',
                            {label:'QA',url:'https://agent.example/.well-known/agent-card.json', api_key:'secret'}));
        }""")
        expect(form.get_by_label('Task endpoint')).to_have_value('https://agent.example/.well-known/agent-card.json')
        expect(form.get_by_label('Bearer token')).to_have_value('')
        form.get_by_role('button', name='Review connection').click()
        expect(form.get_by_role('alert')).to_contain_text('choose an advertised task endpoint')
        self.inspect(form, 'modern-a2a')
        self.assertFalse(self.store.grants())

    def test_review_exclusions_and_direct_only_sharing(self):
        page, form = self.page, self.form
        registry.install(self.store, 'agent', 'Reviewer', dict(kind='acp'), dict(kind='acp', models=[],
                         model='', timeout=60, supports_tools=True))
        fixture = Fixture()
        self.enterContext(patch('everythingmcp.agents.network.PublicTransport',
                                side_effect=lambda url:httpx.MockTransport(fixture)))
        form.get_by_label('Connection name').fill('Projects')
        form.get_by_label('Server URL').fill(URL)
        form.get_by_label('MCP protocol').select_option('modern')
        form.get_by_role('button', name='Review connection').click()
        self.confirm.get_by_role('button', name='Connect source').click()
        listing = page.locator('#source-list')
        listing.get_by_text('7 tools excluded').click()
        expect(listing).to_contain_text('Unsupported names (3)')
        expect(listing).not_to_contain_text(PRIVATE)
        expect(listing).to_contain_text('Agents cannot use this tool')
        entry = listing.locator('.tool-entry', has_text=NAME)
        entry.get_by_text('Input schema').click()
        expect(entry).to_contain_text('op_Service_Query_Projects_')
        self.inspect(listing, 'catalog-exclusions')
        page.set_viewport_size(dict(width=390, height=844))
        self.inspect(listing, 'catalog-phone')
        page.locator('#tab-access').click()
        panel = page.locator('#grant-builder-card .sharing-editor')
        operation = panel.get_by_label('Projects / ' + NAME)
        expect(operation).to_have_value('')
        self.assertEqual(operation.locator('option').all_text_contents(), ['No access', 'Ask every time'])
        operation.select_option('ask')
        panel.get_by_label('Reviewer access').select_option('allow')
        panel.get_by_label('Projects / projects access').select_option('allow')
        expect(panel.get_by_label('Share Projects / projects with Reviewer')).to_be_visible()
        expect(panel.get_by_label('Share Projects / ' + NAME)).to_have_count(0)
        self.inspect(panel, 'catalog-sharing')
        self.assertFalse(fixture.calls)
        self.assertFalse(self.store.grants())
