import asyncio
import json
import threading
import unittest
from unittest.mock import patch

import httpx

from everythingmcp.agents import (AgentCancelled, AgentError, probe_profile, public_profile,
                                  run_agent, validate_profile)


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.events = []
        self.cancel = threading.Event()
        self.profile = dict(kind='openai', api_key='synthetic-private-project', model='example-model',
                            max_output_tokens=192, timeout=5)
        self.lookup = {'id': 'example-model'}
        self.reply = {'model': 'example-model-snapshot', 'status': 'completed', 'usage': {
            'input_tokens': 42, 'output_tokens': 13, 'extra': 'private metadata'},
            'output': [{'type': 'reasoning', 'text': 'private thought'},
                       {'type': 'message', 'role': 'assistant', 'content': [
                           {'type': 'output_text', 'text': 'Two reports.'},
                           {'type': 'output_text', 'text': 'One issue.'}]}]}
        self.status = 200
        self.wait = False
        real_client = httpx.AsyncClient

        def isolated(**kwargs):
            self.assertFalse(kwargs['trust_env'])
            self.assertFalse(kwargs['follow_redirects'])
            return real_client(transport=httpx.MockTransport(self.request), **kwargs)

        self.patch = patch('everythingmcp.agents.models.httpx.AsyncClient', side_effect=isolated)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    async def request(self, request):
        self.calls.append(request)
        if request.method == 'GET':
            return httpx.Response(self.status, json=self.lookup, headers={'Set-Cookie': 'cookie=another-profile'})
        if self.wait:
            self.cancel.set()
            await asyncio.sleep(30)
        return httpx.Response(self.status, json=self.reply)

    def call(self, servers=()):
        return run_agent(self.profile, 'Match checkout issues', emit=lambda *e: self.events.append(e),
                         cancel=self.cancel, mcp_servers=servers)

    def test_openai_api_call_is_scoped_and_contains_only_supported_fields(self):
        result = self.call()
        lookup, generation = self.calls
        self.assertEqual(str(lookup.url), 'https://api.openai.com/v1/models/example-model')
        self.assertEqual(str(generation.url), 'https://api.openai.com/v1/responses')
        self.assertEqual(generation.headers['authorization'], 'Bearer synthetic-private-project')
        self.assertNotIn('cookie', generation.headers)
        self.assertEqual(json.loads(generation.content), {'model': 'example-model',
            'input': 'Match checkout issues', 'store': False, 'max_output_tokens': 192})
        self.assertEqual(result, {'model': 'example-model-snapshot', 'text': 'Two reports.\nOne issue.',
                                  'metadata': {'usage': {'input_tokens': 42, 'output_tokens': 13}}})
        self.assertNotIn('private', str([result, public_profile(self.profile), self.events]))

    def test_anthropic_separate_credential_and_budget(self):
        self.profile.update(kind='anthropic', api_key='test-private-anthropic')
        self.reply = {'model': 'claude-fixture', 'type': 'message', 'role': 'assistant',
                      'content': [{'type': 'thinking', 'thinking': 'private'},
                                  {'type': 'text', 'text': 'This matches #42.'}], 'stop_reason': 'end_turn'}
        result = self.call()
        lookup, generation = self.calls
        self.assertEqual(str(lookup.url), 'https://api.anthropic.com/v1/models/example-model')
        self.assertEqual(str(generation.url), 'https://api.anthropic.com/v1/messages')
        for request in self.calls:
            self.assertEqual(request.headers['authorization'], 'Bearer test-private-anthropic')
            self.assertEqual(request.headers['anthropic-version'], '2026-10-21')
            self.assertNotIn('x-api-key', request.headers)
            self.assertNotIn('anthropic-workspace-id', request.headers)
        self.assertEqual(json.loads(generation.content), {'model': 'example-model', 'max_tokens': 192,
            'messages': [{'role': 'user', 'content': 'Match checkout issues'}]})
        self.assertEqual(result['text'], 'This matches #42.')
        self.assertEqual(result['model'], 'claude-fixture')

    def test_discovery_has_no_generation_or_fallback(self):
        self.assertTrue(probe_profile(self.profile)['ok'])
        self.lookup['max_tokens'] = 128
        with self.assertRaisesRegex(AgentError, 'maximum'):
            self.call()
        self.lookup = {'error': 'private provider response'}
        with self.assertRaisesRegex(AgentError, 'did not confirm'):
            self.call()
        for code in (301, 400, 401, 403, 404, 429, 502):
            self.status = code
            with self.subTest(code=code), self.assertRaises(AgentError) as caught:
                self.call()
            self.assertNotIn('private', str(caught.exception))
        self.assertEqual(len(self.calls), 10)
        self.assertTrue(all(c.method == 'GET' for c in self.calls))

    def test_incomplete_or_reflected_output_withheld_without_retries(self):
        self.reply['status'] = 'incomplete'
        with self.assertRaisesRegex(AgentError, 'did not finish'):
            self.call()
        self.reply['status'] = 'completed'
        self.reply['output'][1]['content'][0]['text'] = self.profile['api_key']
        with self.assertRaisesRegex(AgentError, 'withheld'):
            self.call()
        self.reply['output'] = None
        with self.assertRaisesRegex(AgentError, 'Unexpected'):
            self.call()
        self.assertEqual(len(self.calls), 6)

    def test_model_call_can_be_cancelled_without_waiting_for_provider(self):
        self.wait = True
        with self.assertRaises(AgentCancelled):
            self.call()
        self.assertEqual(len(self.calls), 2)

    def test_no_remote_tools_or_unknown_settings_or_implicit_models(self):
        with self.assertRaisesRegex(AgentError, 'does not accept'):
            self.call([{'name': 'browser'}])
        for overrides in ({'model': ''}, {'model': '../model'}, {'models': ['other']},
                          {'model': 'other', 'models': ['example-model']},
                          {'timeout': True}, {'max_output_tokens': 64001}, {'max_output_tokens': 0},
                          {'api_key': 'emcp_fake'}, {'api_key': 'abc\nx-exfiltrate: key'},
                          {'kind': 'unsupported'}, {'reasoning_effort': 'high'},
                          {'api_base': 'https://untrusted.example.test'}):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                validate_profile({**self.profile, **overrides})
        self.assertEqual(self.calls, [])

    def local(self):
        self.profile = dict(kind='local_chat', port=8181, model='qwen:0.5b',
                            timeout=5, max_output_tokens=128)
        self.lookup = dict(data=[{'id': 'qwen:0.5b'}, {'id': 'other'}, {'id': 'other'},
                                 {'id': '/home/user/private.gguf'}, {'id': 'full path'}, {}])
        self.reply = {'model': 'qwen:0.5b', 'choices': [{
            'message': {'role': 'assistant', 'content': 'Saved cards failed.', 'reasoning_content': 'private'},
            'finish_reason': 'stop'}], 'usage': {'prompt_tokens': 74, 'completion_tokens': 5, 'total_tokens': 79}}

    def test_local_discovery_without_a_default_is_read_only(self):
        self.local()
        offered = probe_profile({'kind': 'local_chat', 'port': 8181})
        self.assertTrue(offered['ok'])
        self.assertEqual(offered['models'], ['qwen:0.5b', 'other'])
        self.assertFalse(offered['model'])
        self.assertFalse(probe_profile(dict(self.profile, models=['qwen:0.5b', 'missing']))['ok'])
        self.assertEqual([str(r.url) for r in self.calls], ['http://127.0.0.1:8181/v1/models'] * 2)
        for r in self.calls:
            self.assertEqual(r.method, 'GET')
            self.assertNotIn('Authorization', r.headers)
        self.assertNotIn('port', public_profile(validate_profile(self.profile)))
        self.assertFalse(public_profile(self.profile)['supports_tools'])

    def test_local_server_exact_model_no_tools_or_cookies(self):
        self.local()
        self.profile['api_key'] = 'local-bearer-key'
        result = self.call()
        lookup, generation = self.calls
        self.assertEqual(lookup.headers.get('authorization'), 'Bearer local-bearer-key')
        self.assertEqual(generation.headers.get('authorization'), 'Bearer local-bearer-key')
        self.assertNotIn('cookie', generation.headers)
        self.assertEqual(str(generation.url), 'http://127.0.0.1:8181/v1/chat/completions')
        self.assertEqual(json.loads(generation.content), {'model':'qwen:0.5b', 'stream':False,
            'messages':[{'role':'user', 'content':'Match checkout issues'}], 'max_tokens':128})
        self.assertEqual(result, {'text': 'Saved cards failed.', 'model':'qwen:0.5b',
                                  'metadata':{'usage':{'input_tokens':74, 'output_tokens':5}}})
        self.assertNotIn(self.profile['api_key'], str([result, public_profile(self.profile), self.events]))
        with self.assertRaisesRegex(AgentError, 'does not accept'):
            self.call([{'name':'browser'}])
        self.assertEqual(len(self.calls), 2)

    def test_local_checks_model_before_and_after_generation_without_fallback(self):
        self.local()
        self.profile['model'] = 'missing'
        with self.assertRaisesRegex(AgentError, 'unavailable'):
            self.call()
        self.assertEqual(len(self.calls), 1)
        self.profile['model'] = 'other'
        with self.assertRaisesRegex(AgentError, 'selected model'):
            self.call()
        self.reply['model'] = 'other'
        self.reply['choices'][0]['finish_reason'] = 'length'
        with self.assertRaisesRegex(AgentError, 'finish'):
            self.call()
        self.reply['choices'][0]['finish_reason'] = 'stop'
        self.reply['choices'][0]['message']['tool_calls'] = ['unexpected']
        with self.assertRaisesRegex(AgentError, 'finish'):
            self.call()
        self.assertEqual([r.method for r in self.calls], ['GET'] + ['GET', 'POST'] * 3)

    def test_local_requires_explicit_model_and_port_only(self):
        self.local()
        for change in [dict(port=80), dict(port=70000), dict(port='3000'), dict(port=True),
                       dict(model=''), dict(model='/private/model'), dict(url='https://example.test'),
                       dict(host='example.test'), dict(api_key='hitch_client'), dict(api_key='key\nvalue')]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_profile(dict(self.profile, **change))
        self.assertEqual(self.calls, [])
        self.profile['api_key'] = 'short'
        self.lookup['data'].append({'id':'short'})
        offered = probe_profile(self.profile)
        self.assertFalse(offered['ok'])
        self.assertNotIn('short', str(offered))
