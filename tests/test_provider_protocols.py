"""Contract fixtures. No provider connections, DNS or chargeable calls."""
import asyncio
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet
import httpx

from everythingmcp import agents, budgets, management, mcp_tools
from everythingmcp.agents.endpoints import PROVIDERS, endpoint
from everythingmcp.agents.network import PublicTransport
from everythingmcp.store import Store
from everythingmcp.tasks import Runtime

SECRET = 'fixture-only-credential'
PROMPT = 'Match receipt reports'


class ProviderFixture(unittest.TestCase):
    def setUp(self):
        self.calls, self.events = [], []
        self.cancel = threading.Event()
        self.model = 'org/fixture-chat:1'
        self.profile = dict(kind='compatible', base_url='https://proxy.example/custom/v2', model=self.model,
                            api_key=SECRET, max_output_tokens=256, timeout=4)
        self.lookup = {'data': [{'id': self.model}]}
        self.reply = {'model': self.model, 'choices': [{'message': {'role': 'assistant', 'content': 'Answer'},
                       'finish_reason': 'stop'}], 'usage': {'prompt_tokens': 11, 'completion_tokens': 7}}
        self.status = 200
        self.resolution = [('', '', '', '', ('1.1.1.1', 443))]
        self.dns = self.enterContext(patch.object(asyncio.BaseEventLoop, 'getaddrinfo', return_value=self.resolution))

        async def request(transport, request):
            self.assertEqual(b''.join([chunk async for chunk in request.stream]), request.content)
            self.calls.append(request)
            return await self.response(request)
        self.enterContext(patch.object(httpx.AsyncHTTPTransport, 'handle_async_request', new=request))

    async def response(self, request):
        doc = self.lookup if request.method == 'GET' else self.reply
        if request.url.path == '/inference-profiles':
            doc = {'inferenceProfileSummaries': [{'inferenceProfileId': 'us.example', 'status': 'ACTIVE'}]}
        return httpx.Response(self.status, json=doc,
                              headers={'Set-Cookie': 'cookie=forbidden', 'Location': 'https://private.example'})

    def run_request(self, **kwargs):
        return agents.run_agent(self.profile, PROMPT, emit=lambda *e: self.events.append(e),
                                cancel=self.cancel, **kwargs)

    def verify(self, expected_name=None):
        checked = agents.probe_profile({**self.profile, 'model': ''})
        self.assertTrue(checked['ok'], checked)
        if self.profile['kind'] != 'azure_openai':
            self.assertIn(self.profile['model'], checked['models'])
        else:
            self.assertEqual(checked['models'], [])
            self.assertIn('deployment', checked['message'])
        self.assertTrue(self.calls)
        self.assertTrue(all(req.method == 'GET' for req in self.calls))
        self.calls.clear()
        result = self.run_request()
        self.assertEqual(result, dict(text='Answer', model=expected_name or self.profile['model'],
                                     metadata={'usage': {'input_tokens': 11, 'output_tokens': 7}}))
        self.assertNotIn(SECRET, str([result, checked, self.events, agents.public_profile(self.profile)]))
        self.assertNotIn('custom/v2', str(agents.public_profile(self.profile)))
        self.assertEqual([q.method for q in self.calls].count('POST'), 1)
        self.assertGreaterEqual(len(self.calls), 2)
        for req in self.calls:
            self.assertNotIn('cookie', req.headers)
            self.assertNotIn(SECRET, str(req.url))
            self.assertNotIn(SECRET.encode(), req.content)
            if req.url.is_absolute_url and req.url.scheme == 'https':
                self.assertEqual(req.url.host, '1.1.1.1')
                self.assertEqual(req.extensions['sni_hostname'], req.headers['host'].split(':')[0])
            kind = self.profile['kind']
            if kind == 'gemini':
                self.assertEqual(req.headers['x-goog-api-key'], SECRET)
                self.assertNotIn('Authorization', req.headers)
            elif kind == 'azure_openai':
                self.assertEqual(req.headers['api-key'], SECRET)
                self.assertNotIn('Authorization', req.headers)
            elif self.profile['api_key']:
                self.assertEqual(req.headers['authorization'], 'Bearer ' + SECRET)
            else:
                self.assertNotIn('authorization', req.headers)
        return json.loads(self.calls[-1].content)

    def test_chat_providers_bind_keys_paths_models_and_limits(self):
        fixtures = {
            'compatible': ('proxy.example:7443', '/custom/v2', 'max_tokens'),
            'xai': ('api.x.ai', '/v1', 'max_completion_tokens'),
            'deepseek': ('api.deepseek.com', '', 'max_tokens'),
            'mistral': ('api.mistral.ai', '/v1', 'max_tokens'),
            'openrouter': ('openrouter.ai', '/api/v1', 'max_tokens'),
            'groq': ('api.groq.com', '/openai/v1', 'max_completion_tokens'),
            'together': ('api.together.ai', '/v1', 'max_tokens'),
            'lm_studio': ('127.0.0.1:1234', '/v1', 'max_tokens'),
            'vllm': ('127.0.0.1:8000', '/v1', 'max_tokens'),
        }
        for kind, (host, path, field) in fixtures.items():
            with self.subTest(kind=kind):
                self.calls.clear()
                self.profile = dict(kind=kind, model=self.model, api_key=SECRET, max_output_tokens=256)
                if kind == 'compatible':
                    self.profile.update(base_url='https://' + host + path + '/', token_field='max_tokens')
                self.lookup = [{'id': self.model, 'type': 'chat'}]
                if kind != 'together':
                    self.lookup = dict(data=self.lookup)
                payload = self.verify()
                lookup, call = self.calls
                self.assertEqual(call.headers['host'], host)
                self.assertEqual(lookup.headers['host'], host)
                self.assertEqual(lookup.url.path, path + ('/models/user' if kind == 'openrouter' else '/models'))
                self.assertEqual(call.url.path, path + '/chat/completions')
                expected = dict(model=self.model, messages=[{'role': 'user', 'content': PROMPT}], stream=False)
                expected[field] = 256
                if kind == 'openrouter':
                    expected['provider'] = {'allow_fallbacks': False, 'require_parameters': True}
                self.assertEqual(payload, expected)

    def test_google_checks_catalogue_and_counts_thinking_but_excludes_it_from_answer(self):
        for kind in ('gemini', 'vertex'):
            with self.subTest(kind=kind):
                self.calls.clear()
                self.profile = dict(kind=kind, api_key=SECRET, model='gemini-test', max_output_tokens=256)
                if kind == 'gemini':
                    self.lookup = {'models': [{'name': 'models/gemini-test',
                                               'supportedGenerationMethods': ['generateContent']}]}
                    host = 'generativelanguage.googleapis.com'
                    prefix = '/v1beta/'
                else:
                    self.profile.update(region='global', project='test-project')
                    self.lookup = {'publisherModels': [{'name': 'publishers/google/models/gemini-test'}]}
                    host = 'aiplatform.googleapis.com'
                    prefix = '/v1/projects/test-project/locations/global/publishers/google/'
                self.reply = {'modelVersion': 'gemini-test-002', 'usageMetadata': {
                    'promptTokenCount': 11, 'candidatesTokenCount': 4, 'thoughtsTokenCount': 3},
                    'candidates': [{'content': {'parts': [{'text': 'secret thinking', 'thought': True},
                                    {'text': 'Answer'}], 'role': 'model'}, 'finishReason': 'STOP'}]}
                payload = self.verify('gemini-test-002')
                self.assertEqual(self.calls[-1].headers['host'], host)
                self.assertEqual(self.calls[-1].url.path, prefix + 'models/gemini-test:generateContent')
                self.assertEqual(payload, dict(contents=[dict(role='user', parts=[dict(text=PROMPT)])],
                                               generationConfig=dict(maxOutputTokens=256)))

    def test_bedrock_two_explicit_aws_origins_only(self):
        self.profile = dict(kind='bedrock', region='us-east-1', api_key=SECRET,
                            model='example.fixture-v1:0', max_output_tokens=256)
        self.lookup = dict(modelSummaries=[dict(modelId=self.profile['model'], inputModalities=['TEXT'],
                           outputModalities=['TEXT'], inferenceTypesSupported=['ON_DEMAND'])])
        self.reply = dict(output=dict(message=dict(role='assistant', content=[dict(text='Answer')])),
                          stopReason='end_turn', usage=dict(inputTokens=11, outputTokens=7))
        self.assertEqual(self.verify(), dict(messages=[dict(role='user', content=[dict(text=PROMPT)])],
                                             inferenceConfig=dict(maxTokens=256)))
        self.assertEqual([r.headers['host'] for r in self.calls], ['bedrock.us-east-1.amazonaws.com'] * 2 +
                         ['bedrock-runtime.us-east-1.amazonaws.com'])
        self.assertEqual(self.calls[-1].url.path, '/model/example.fixture-v1:0/converse')

    def test_cohere_contract(self):
        self.profile = dict(kind='cohere', api_key=SECRET, model='command-r', max_output_tokens=256)
        self.lookup = dict(models=[dict(name='command-r', endpoints=['chat'])])
        self.reply = dict(message=dict(role='assistant', content=[dict(type='text', text='Answer')]),
                          finish_reason='COMPLETE', usage=dict(tokens=dict(input_tokens=11, output_tokens=7)))
        self.assertEqual(self.verify()['max_tokens'], 256)
        self.assertEqual([r.url.path for r in self.calls], ['/v1/models', '/v2/chat'])

    def test_ollama_local_contract(self):
        self.profile = dict(kind='ollama', api_key='', port=11435, model='local:q4', max_output_tokens=256)
        self.lookup = dict(models=[dict(name='local:q4')])
        self.reply = dict(message=dict(role='assistant', content='Answer'), model='local:q4', done=True,
                          done_reason='stop', prompt_eval_count=11, eval_count=7)
        self.assertEqual(self.verify()['options'], dict(num_predict=256))
        self.assertEqual([str(r.url) for r in self.calls], ['http://127.0.0.1:11435/api/tags',
                                                           'http://127.0.0.1:11435/api/chat'])
        self.dns.assert_not_called()
        self.lookup['models'][0]['remote_host'] = 'https://another.example'
        with self.assertRaises(agents.AgentError):
            self.run_request()

    def test_azure_uses_exact_deployment(self):
        self.profile = dict(kind='azure_openai', resource='example', api_key=SECRET, model='work-gpt')
        self.lookup = {'data': [{'id': 'gpt-model'}]}
        self.reply['model'] = 'actual-gpt'
        payload = self.verify('actual-gpt')
        self.assertEqual(payload['model'], 'work-gpt')
        self.assertEqual(payload['max_completion_tokens'], 2048)
        self.assertEqual(self.calls[-1].headers['host'], 'example.openai.azure.com')
        self.assertEqual(self.calls[-1].url.path, '/openai/v1/chat/completions')

    def test_fireworks_serverless_only(self):
        self.profile = dict(kind='fireworks', api_key=SECRET, model='accounts/fireworks/models/test-chat')
        self.lookup = dict(models=[dict(name=self.profile['model'], supportsServerless=True)])
        self.reply['model'] = self.profile['model']
        self.assertEqual(self.verify()['model'], self.profile['model'])
        self.assertEqual([q.url.path for q in self.calls],
                         ['/v1/accounts/fireworks/models', '/inference/v1/chat/completions'])

    def test_regional_qwen(self):
        self.profile = dict(kind='qwen', api_key=SECRET, workspace='ws-example', region='ap-southeast-1',
                            model='qwen-test')
        self.lookup = dict(output=dict(models=[dict(model='qwen-test', name='Qwen Test')]))
        self.reply['model'] = 'qwen-test'
        self.assertEqual(self.verify()['model'], 'qwen-test')
        self.assertEqual(self.calls[0].headers['host'], 'ws-example.ap-southeast-1.maas.aliyuncs.com')
        self.assertEqual([r.url.path for r in self.calls], ['/api/v1/models', '/compatible-mode/v1/chat/completions'])

    def test_existing_apis_can_list_models_without_sending_a_prompt(self):
        self.lookup = {'data': [{'id': 'fixture-model'}]}
        for kind in ('openai', 'anthropic'):
            result = agents.probe_profile(dict(kind=kind, api_key=SECRET))
            self.assertTrue(result['ok'], result)
            self.assertEqual(result['models'], ['fixture-model'])
        self.assertEqual([(q.method, q.url.path) for q in self.calls], [('GET', '/v1/models')] * 2)

    def test_public_dns_checked_and_pinned_once(self):
        for blocked in ('127.0.0.1', '169.254.169.254', '10.0.0.1', '::1', '::ffff:127.0.0.1', 'fe80::1'):
            self.resolution.append(('', '', '', '', (blocked, 443)))
            with self.assertRaisesRegex(agents.AgentError, 'public'):
                self.run_request()
            self.resolution.pop()
        self.assertFalse(self.calls)
        self.dns.reset_mock()
        self.run_request()
        self.dns.assert_awaited_once()
        self.assertEqual([q.url.host for q in self.calls], ['1.1.1.1', '1.1.1.1'])

    def test_pinned_transport_keeps_original_auth_request_reusable(self):
        async def exercise():
            url = 'https://proxy.example/authenticated'
            async with httpx.AsyncClient(transport=PublicTransport(url), trust_env=False) as client:
                request = client.build_request('GET', url)
                extensions = dict(request.extensions)
                for _ in range(2):
                    response = await client.send(request)
                    self.assertEqual(str(response.url), url)
                    self.assertEqual(request.extensions, extensions)
        asyncio.run(exercise())
        self.dns.assert_awaited_once()
        self.assertEqual([q.url.host for q in self.calls], ['1.1.1.1', '1.1.1.1'])

    def test_fail_closed_no_secrets_tools_redirect_or_replay(self):
        with self.assertRaises(agents.AgentError):
            self.run_request(mcp_servers=[{'name': 'unexpected'}])
        self.assertFalse(self.calls)
        for code in (301, 307, 401, 403, 429, 500):
            self.status = code
            with self.assertRaises(agents.AgentError) as raised:
                self.run_request()
            self.assertNotIn(SECRET, str(raised.exception))
        self.status = 200
        self.lookup['data'][0]['max_output_tokens'] = 128
        with self.assertRaisesRegex(agents.AgentError, 'maximum'):
            self.run_request()
        self.lookup['data'][0]['id'] = 'other-model'
        with self.assertRaisesRegex(agents.AgentError, 'not listed'):
            self.run_request()
        self.lookup['data'] = [{'id': SECRET}]
        checked = agents.probe_profile(self.profile)
        self.assertFalse(checked['ok'])
        self.assertNotIn(SECRET, str(checked))
        self.assertTrue(all(req.method == 'GET' for req in self.calls))
        self.lookup['data'] = [{'id': self.model}]
        self.reply['choices'][0]['message']['tool_calls'] = [{'name': 'unexpected'}]
        with self.assertRaises(agents.AgentError):
            self.run_request()
        self.reply['choices'][0]['message'] = {'role': 'assistant', 'content': SECRET}
        with self.assertRaisesRegex(agents.AgentError, 'private'):
            self.run_request()
        self.reply['choices'][0]['message']['content'] = 'Answer'
        self.reply['model'] = 'other-model'
        with self.assertRaisesRegex(agents.AgentError, 'selected model'):
            self.run_request()
        self.assertEqual(sum(q.method == 'POST' for q in self.calls), 3)

    def test_profile_validation_and_metadata(self):
        self.assertEqual(set(PROVIDERS) - {'ollama', 'vllm', 'lm_studio', 'a2a'},
                         set(budgets.APIS) - {'openai', 'anthropic'})
        for base in ('http://host.example/v1', 'https://user:pass@host.example', 'https://127.0.0.1',
                     'https://localhost', 'https://0177.1', 'https://[::1]:8000', 'https://localhost.local',
                     'https://example.com:0', 'https://example.com:22', 'https://example.com/%2e',
                     'https://example.com/../v1', 'https://example.com?secret', 'https://example.com/#',
                     'https://example.com//evil', 'https://example.com\n', r'https://host.example\@evil.example'):
            with self.subTest(base=base), self.assertRaises(ValueError):
                agents.validate_profile(dict(self.profile, base_url=base))
        for update in (dict(model='org/../model'), dict(api_key=''), dict(api_key='emcp_a'),
                       dict(api_key='api\nkey'), dict(token_field='bad'), dict(host='localhost'),
                       dict(headers={}), dict(model=SECRET), dict(kind='ollama', model='qwen:cloud')):
            with self.subTest(update=update), self.assertRaises(ValueError):
                agents.validate_profile(dict(self.profile, **update))
        self.assertEqual(endpoint(agents.validate_profile(self.profile)), self.profile['base_url'])

    def test_management_keeps_endpoints_private_and_enforces_budget(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        store = Store(Path(directory) / 'owner.sqlite', Fernet.generate_key())
        runtime = Runtime(store, 'http://127.0.0.1:8765')
        runtime.installed = {}
        self.addCleanup(runtime.close)

        def owner(operation, **args):
            return management.manage(runtime, operation, dict(confirm=True, **args), 'owner')
        checked = owner('discover_agent', profile=self.profile)
        self.assertEqual(checked['models'], [self.model])
        self.calls.clear()
        identity = owner('add_agent', label='Private provider', profile=self.profile)['id']
        app = store.auth(store.create_grant('Limited', [], [], access=dict(agents={identity: 'allow'}))['token'])
        owner_view = management.snapshot(runtime)['agents']
        self.assertEqual(owner_view[0]['endpoint'], self.profile['base_url'])
        self.assertNotIn(SECRET, str(owner_view))
        discovered = mcp_tools.dispatch(runtime, app, 'discover', {})
        self.assertNotIn('proxy.example', str(discovered))
        self.assertNotIn(SECRET, str(discovered))
        view = owner('agent_budget', id=identity)
        policy = dict(view['policy'], input_rate='1', output_rate='1', provider_usd='0')
        view = owner('set_agent_budget', id=identity, policy=policy, revision=view['revision'])
        with self.assertRaisesRegex(budgets.Limit, 'provider'):
            mcp_tools.dispatch(runtime, app, 'start_agent', dict(agent_id=identity, prompt=PROMPT))
        self.assertFalse(self.calls)
        owner('set_agent_budget', id=identity, policy=dict(policy, provider_usd='1'), revision=view['revision'])
        task = mcp_tools.dispatch(runtime, app, 'start_agent', dict(agent_id=identity, prompt=PROMPT))
        self.assertEqual(runtime.status(app, task['id'], 5)['state'], 'completed')
        self.assertEqual(owner('agent_budget', id=identity)['provider_total'], '0.000018')
