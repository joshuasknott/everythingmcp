import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest

from everythingmcp.agents import AgentError, AgentCancelled, probe_profile, run_agent


FIXTURES = Path(__file__).resolve().parent / 'fixtures'


def agent(*args, **settings):
    return dict(kind='acp', command=sys.executable, args=['-I', str(FIXTURES / 'agent_acp.py'), *args],
                **settings)


class ACPTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.log = Path(td.name) / 'methods.txt'
        self.events = []
        self.cancel = threading.Event()

    def records(self):
        return self.log.read_text(encoding='utf-8') if self.log.is_file() else ''

    def call(self, profile, prompt='Hello from Hitch', servers=()):
        profile['args'] += ['--log', str(self.log)]
        return run_agent(profile, prompt, cancel=self.cancel, mcp_servers=servers,
                         emit=lambda *event: self.events.append(event))

    def test_probe_discovers_models_without_generation(self):
        result = probe_profile(agent('--log', str(self.log)))
        self.assertTrue(result['ok'])
        self.assertEqual(result['models'], ['fixture-fast', 'fixture-deep'])
        self.assertEqual(result['auth_methods'], ['test-key'])
        self.assertNotIn('session/prompt', self.records())

    def test_advertised_model_and_real_mcp_round_trip(self):
        server = {'name': 'checkout', 'command': sys.executable,
                  'args': ['-I', str(FIXTURES / 'agent_tool.py')],
                  'env': [{'name': 'TEST_RUN_ID', 'value': 'bridge-test'}]}
        profile = agent('--name', 'Reproduction', '--tool', 'check_checkout', '--arguments',
                        json.dumps({'site': 'https://checkout.example.test'}), model='fixture-deep')
        answer = self.call(profile, 'Repair 💡', [server])
        self.assertEqual(answer['model'], 'fixture-deep')
        self.assertIn('HTTP 502 on checkout at https://checkout.example.test', answer['text'])
        self.assertIn('Repair 💡', answer['text'])
        self.assertIn('session/set_config_option', self.records())
        self.assertEqual(answer['metadata']['reported_tool_calls'], 1)
        self.assertTrue(any(event == 'progress' for event, _ in self.events))
        self.assertNotIn('Private reasoning', str([self.events, answer]))
        self.assertNotIn('bridge-test', str([self.events, answer]))

    def test_fails_closed_on_unadvertised_or_rejected_choice(self):
        check = probe_profile(agent(model='invented'))
        self.assertFalse(check['ok'])
        self.assertEqual(check['models'], ['fixture-fast', 'fixture-deep'])
        for mode, model in [('no-models', 'fixture-fast'), ('normal', 'invented'), ('refuse', 'fixture-deep')]:
            with self.subTest(mode=mode), self.assertRaisesRegex(AgentError, 'model'):
                self.call(agent('--mode', mode, model=model))
        self.assertNotIn('session/prompt', self.records())

    def test_provider_default_and_optional_legacy_selection(self):
        implicit = self.call(agent('--mode', 'no-models'))
        self.assertEqual(implicit['model'], '')
        explicit = self.call(agent('--mode', 'legacy', model='fixture-deep'))
        self.assertEqual(explicit['model'], 'fixture-deep')
        self.assertIn('session/set_model', self.records())
        self.assertNotEqual(implicit['text'].split('PID ')[1].split(')')[0],
                            explicit['text'].split('PID ')[1].split(')')[0])

    def test_empty_model_picker_returns_sign_in_options_before_prompt(self):
        profile = agent('--mode', 'empty-options')
        probe = probe_profile(profile)
        self.assertFalse(probe['ok'])
        self.assertIn('Sign in',probe['message'])
        self.assertEqual(probe['auth_methods'], ['devin-browser'])
        self.assertEqual(probe['models'], [])
        with self.assertRaisesRegex(AgentError, 'no available models'):
            self.call(profile)
        self.assertNotIn('session/prompt', self.records())
        self.assertNotIn('authenticate', self.records())

    def test_login_required_and_explicit_non_terminal_credentials(self):
        probe = probe_profile(agent('--mode', 'auth'))
        self.assertFalse(probe['ok'])
        self.assertIn('Sign in', probe['message'])
        self.assertEqual(probe['auth_methods'], ['test-key'])
        self.assertNotIn('Private agent', str(probe))
        with self.assertRaisesRegex(AgentError, 'authentication method'):
            self.call(agent('--mode', 'auth', auth_method='terminal'))
        self.assertNotIn('authenticate', self.records())
        answer = self.call(agent('--mode', 'auth', auth_method='test-key'))
        self.assertEqual(answer['model'], 'fixture-fast')
        self.assertIn('authenticate', self.records())

    def test_private_agent_permissions_and_files_denied(self):
        result = self.call(agent('--mode', 'permission'))
        self.assertIn('denied', self.records())
        self.assertEqual(result['metadata']['permissions_declined'], 1)
        self.assertNotIn('Sensitive', str([self.events, result]))

    def test_other_session_updates_ignored_and_slash_commands_quoted(self):
        result = self.call(agent('--mode', 'wrong-session'), '/logout')
        self.assertNotIn('Unrelated', str(result))
        self.assertIn('Delegated text from Hitch:\n/logout', result['text'])

    def test_command_failure_and_reflected_credentials_not_exposed(self):
        for mode in ('error', 'malformed', 'crash'):
            with self.subTest(mode=mode), self.assertRaises(AgentError) as caught:
                self.call(agent('--mode', mode))
            self.assertNotIn('Private', str(caught.exception))
        with self.assertRaisesRegex(AgentError, 'withheld'):
            self.call(agent('--answer', 'private-key-123', env={'TEST_PRIVATE': 'private-key-123'}))
        self.assertNotIn('private-key-123', str(self.events))

    def test_cancel_reports_notification_and_reaps_worker(self):
        def watch():
            end = time.monotonic() + 8
            while time.monotonic() < end and 'session/prompt' not in self.records():
                time.sleep(.02)
            self.cancel.set()

        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()
        with self.assertRaises(AgentCancelled):
            self.call(agent('--wait', '20'))
        watcher.join(1)
        self.assertIn('session/cancel', self.records())

    def test_pre_cancel_and_stalled_handshake(self):
        self.cancel.set()
        with self.assertRaises(AgentCancelled):
            self.call(agent())
        self.assertEqual(self.records(), '')
        self.cancel.clear()
        started = time.monotonic()
        with self.assertRaisesRegex(AgentError, 'timed out'):
            self.call(agent('--mode', 'stall', timeout=1))
        self.assertLess(time.monotonic() - started, 6)
