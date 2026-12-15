"""Owner-only setup exercised in a real browser with a disposable empty store."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet

from everythingmcp.agents.endpoints import PROVIDERS
from everythingmcp.store import Store
from http_fixture import LiveServer
from test_browser import OWNER, _resolve_chromium, expect, sync_playwright


@unittest.skipUnless(sync_playwright, 'Playwright required')
class ProviderSetup(unittest.TestCase):
    def setUp(self):
        path, available = _resolve_chromium()
        if not available:
            self.skipTest('Chromium required')
        self.enterContext(patch('everythingmcp.clients.installed_agents', return_value={}))
        self.probe = self.enterContext(patch('everythingmcp.management.agents.probe_profile'))
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.store = Store(Path(directory) / 'owner.sqlite', Fernet.generate_key())
        server = LiveServer(self.store, OWNER)
        self.addCleanup(server.close)
        pw = self.enterContext(sync_playwright())
        browser = pw.chromium.launch(headless=True, executable_path=path)
        self.addCleanup(browser.close)
        self.page = page = browser.new_page(viewport=dict(width=1440, height=900))
        self.errors = []
        page.on('pageerror', lambda err: self.errors.append(str(err)))
        page.set_default_timeout(5000)
        page.goto(server.base + '/#agents')
        page.locator('#ownerToken').fill(OWNER)
        page.locator('#loadOwner').click()
        page.locator('#tab-agents').click()
        page.get_by_role('button', name='Add agent', exact=True).click()
        self.form = page.locator('#setup-dialog')
        self.confirm = page.locator('#confirm-dialog')
        self.picker = self.form.get_by_label('Agent or provider', exact=True)

    def inspect(self, dialog, state):
        self.assertFalse(self.errors)
        self.assertTrue(dialog.evaluate('d => d.scrollWidth <= d.clientWidth'), state)
        self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), state)

    def test_catalogue_failure_retry_selection_and_limits(self):
        for kind in PROVIDERS:
            self.picker.select_option(kind)
            self.inspect(self.form, kind)
        self.picker.select_option('compatible')
        self.form.get_by_label('Connection name').fill('Shared endpoint')
        self.form.get_by_label('API base URL').fill('https://proxy.example/sandbox/v1')
        key = self.form.get_by_label('API key', exact=True)
        key.fill('test-credential-only')
        self.form.get_by_label('Output limit parameter').select_option('max_tokens')
        check = self.form.get_by_role('button', name='Check models')
        check.click()
        self.inspect(self.confirm, 'check-desktop')
        expect(self.confirm).to_contain_text('https://proxy.example/sandbox/v1')
        expect(self.confirm).not_to_contain_text('test-credential-only')
        self.probe.assert_not_called()
        self.probe.return_value = dict(ok=False, message='Sign-in failed.')
        self.confirm.get_by_role('button', name='Run check').click()
        expect(self.form).to_contain_text('Sign-in failed.')
        self.inspect(self.form, 'error-desktop')
        self.page.set_viewport_size(dict(width=390, height=844))
        key.fill('synthetic-replacement')
        expect(self.form).to_contain_text('Server settings changed')
        model = 'provider/long-name-for-this-test.chat-v1:stable'
        self.probe.return_value = dict(ok=True, models=[model, 'org/other'], message='No prompt sent.')
        check.click()
        self.inspect(self.confirm, 'check-mobile')
        self.confirm.get_by_role('button', name='Run check').click()
        choices = self.form.get_by_label('Advertised models')
        choices.select_option(model)
        self.form.get_by_role('button', name='Set default').click()
        choices.select_option('org/other')
        self.form.get_by_role('button', name='Also allow').click()
        self.inspect(self.form, 'models-mobile')
        self.form.get_by_role('button', name='Review connection').click()
        expect(self.confirm).to_contain_text('max_tokens')
        expect(self.confirm).to_contain_text(model)
        expect(self.confirm).not_to_contain_text('synthetic-replacement')
        self.inspect(self.confirm, 'save-mobile')
        self.confirm.get_by_role('button', name='Add profile').click()
        listing = self.page.locator('#agent-list')
        expect(listing).to_contain_text('https://proxy.example/sandbox/v1')
        expect(listing).to_contain_text('OpenAI-compatible API')
        expect(listing).to_contain_text('Private')
        self.inspect(listing, 'saved-mobile')
        listing.get_by_role('button', name='Usage and limits').click()
        self.form.get_by_text('Estimates and monthly budgets').click()
        expect(self.form).to_contain_text('All OpenAI-compatible API profiles in USD')
        self.inspect(self.form, 'budget-mobile')
        self.assertEqual(self.probe.call_count, 2)
        self.assertEqual(self.store.grants(), [])

    def test_prefill_is_visible_editable_and_never_auto_launches(self):
        self.page.evaluate("""async () => {
            const {connectionForm} = await import('/ui/connection-forms.js');
            const ui = {state:{hitch:{providers:[]}},ownerCall:()=>{throw Error('unexpected launch')}};
            const target = document.querySelector('#setup-body');
            target.replaceChildren(connectionForm(ui, 'agent', 'acp', {label:'Mock',command:'my-executable',
              args:['-m','test'], timeout:10, env:{EXTRA:'private'}, auth_method:'unexpected'}));
        }""")
        expect(self.form.get_by_label('Executable')).to_have_value('my-executable')
        expect(self.form.get_by_label('Arguments')).to_have_value('-m\ntest')
        expect(self.form.get_by_label('Timeout in seconds')).to_have_value('10')
        expect(self.form.get_by_label('Authentication method')).to_have_value('')
        self.form.get_by_label('Executable').fill('revised')
        self.picker.select_option('openai')
        expect(self.form.get_by_label('API key')).to_have_value('')
        self.picker.select_option('acp')
        expect(self.form.get_by_label('Executable')).to_have_value('')
        self.probe.assert_not_called()
        self.inspect(self.form, 'prefill-desktop')

    def test_agent_card_selection_checks_without_delegating(self):
        self.picker.select_option('a2a')
        endpoint = self.form.get_by_label('Task endpoint')
        self.form.get_by_label('Connection name').fill('Remote QA')
        endpoint.fill('https://agent.example')
        self.form.get_by_label('Bearer token').fill('synthetic-a2a-token')
        self.inspect(self.form, 'a2a-desktop')
        check = self.form.get_by_role('button', name='Check agent card')
        self.probe.return_value = dict(ok=False, message='Select an endpoint.',
                                       interfaces=[dict(protocol='0.3', rpc_url='https://agent.example/a2a')])
        check.click()
        expect(self.confirm).to_contain_text('/.well-known/agent-card.json')
        expect(self.confirm).not_to_contain_text('synthetic-a2a-token')
        self.confirm.get_by_role('button', name='Run check').click()
        self.page.set_viewport_size(dict(width=390, height=844))
        self.form.get_by_role('button', name='Use A2A 0.3').click()
        expect(endpoint).to_have_value('https://agent.example/a2a')
        self.probe.return_value = dict(ok=True, message='Public agent card matches this endpoint.')
        check.click()
        self.confirm.get_by_role('button', name='Run check').click()
        expect(self.form).to_contain_text('Public agent card matches')
        self.inspect(self.form, 'a2a-mobile')
        self.form.get_by_role('button', name='Review connection').click()
        expect(self.confirm).to_contain_text('https://agent.example/a2a')
        expect(self.confirm).not_to_contain_text('synthetic-a2a-token')
        self.inspect(self.confirm, 'a2a-save')
        self.confirm.get_by_role('button', name='Add profile').click()
        expect(self.page.locator('#agent-list')).to_contain_text('Remote QA')
        self.assertEqual(self.probe.call_count, 2)
        self.assertFalse(self.store.grants())
