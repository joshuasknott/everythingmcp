"""Modern public MCP binding with synthetic HTTP exchanges."""
import asyncio
import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

import httpx
from cryptography.fernet import Fernet

from everythingmcp import modern_mcp as modern, tool_login, tool_oauth, tool_sources as sources
from everythingmcp.store import Store
from everythingmcp.tasks import Runtime


URL = 'https://mcp.example.com/connect'
SHOP = 'https://mcp.shop.com/'
KEY = 'private-synthetic-access-token'
URI = 'https://example.org/document'
CONFIG = dict(kind='http', url=URL, public_only=True, modern=True, token=KEY, timeout=7)
READ = dict(readOnlyHint=True, destructiveHint=False)


def spec(name, schema=None, **kwargs):
    return dict(name=name, inputSchema=schema or {'type':'object'}, **kwargs)


def mirrored(kind, token):
    return {'type':kind, 'x-mcp-header':token}


class Stream(httpx.AsyncByteStream):
    def __init__(self, body):
        self.body = body

    async def __aiter__(self):
        for i in range(0, len(self.body), 7):
            yield self.body[i:i+7]


class ModernMCP(unittest.TestCase):
    def setUp(self):
        self.requests = []
        self.mode = ''
        self.tools = [spec('catalog', annotations=READ), spec('delete', annotations=dict(destructiveHint=True))]
        self.config = sources.validate_config(CONFIG)
        self.progress = []
        self.transport = self.enterContext(patch('everythingmcp.agents.network.PublicTransport',
                                               side_effect=lambda url:httpx.MockTransport(self.reply)))

    def reply(self, request):
        self.requests.append(request)
        payload = json.loads(request.content)
        identity, method, params = payload['id'], payload['method'], payload['params']
        if self.mode == 'redirect':
            return httpx.Response(307, headers={'Location':'https://other.example/'})
        if self.mode == 'denied':
            return httpx.Response(401, text=KEY)
        if method == 'server/discover':
            data = dict(supportedVersions=['old' if self.mode == 'old' else modern.VERSION],
                        capabilities=dict(tools={}, prompts={}, resources={}))
        elif method == 'tools/list':
            data = dict(tools=self.tools)
        elif method == 'tools/call':
            data = dict(content=[dict(type='text', text='ok')], structuredContent=['visible result'])
            if self.mode == 'elicitation':
                data = dict(resultType='input_required', inputRequests={'secret':{}})
            elif self.mode == 'secret':
                data['structuredContent'] = KEY
        elif method == 'prompts/list':
            data = dict(prompts=[dict(name='Revisión')])
        elif method == 'prompts/get':
            data = dict(messages=[dict(role='user', content=dict(type='text', text='Review text'))])
        elif method == 'resources/list':
            data = dict(resources=[dict(name='API guide', uri=URI)])
        elif method == 'resources/read':
            data = dict(contents=[dict(uri=URI, text='Resource text')])
        else:
            raise AssertionError(method)
        envelope = dict(jsonrpc='2.0', id=identity, result={'resultType':'complete', **data})
        if self.mode == 'sse' and method == 'tools/call':
            event = dict(jsonrpc='2.0', method='notifications/progress',
                         params=dict(progressToken=params['_meta']['progressToken'], progress=2, total=4, message=KEY))
            msg = ': heart beat\r\n\r\ndata: ' + json.dumps(event) + '\r\n\r\ndata: ' + json.dumps(envelope) + '\n\n'
            return httpx.Response(200, headers={'Content-Type':'text/event-stream'}, stream=Stream(msg.encode()))
        if self.mode == 'wrong_id':
            envelope['id'] = 'wrong'
        elif self.mode == 'mixed':
            envelope['error'] = dict(code=-32602, message=KEY)
        elif self.mode == 'huge':
            envelope['result']['large'] = 'x' * (modern._WIRE_LIMIT + 1)
        elif self.mode == 'duplicate':
            return httpx.Response(200, text='{"id":"bad",' + json.dumps(envelope)[1:],
                                  headers={'Content-Type':'application/json'})
        return httpx.Response(200, json=envelope, headers={'Set-Cookie':'demo=1; Path=/'})

    def invoke(self, tool, **arguments):
        return sources.invoke(self.config, dict(tool, id='opaque', source_id='test'), arguments,
                              emit=lambda *e:self.progress.append(e), cancel=threading.Event())

    def check_requests(self, expected):
        names, ids = [], set()
        for request in self.requests:
            self.assertEqual((request.method, str(request.url)), ('POST', self.config['url']))
            self.assertEqual(request.headers['Authorization'], 'Bearer ' + KEY)
            self.assertNotIn('cookie', request.headers)
            self.assertNotIn('mcp-session-id', request.headers)
            self.assertEqual(request.headers['Accept'], 'application/json, text/event-stream')
            data = json.loads(request.content)
            meta = data['params']['_meta']
            self.assertEqual(meta[modern.PREFIX+'protocolVersion'], modern.VERSION)
            self.assertEqual(meta[modern.PREFIX+'clientCapabilities'], {})
            self.assertEqual(meta[modern.PREFIX+'clientInfo']['name'], 'Hitch')
            self.assertEqual(request.headers['Mcp-Method'], data['method'])
            self.assertEqual(request.headers['Mcp-Protocol-Version'], modern.VERSION)
            self.assertNotIn(data['id'], ids)
            ids.add(data['id'])
            names.append(data['method'])
        self.assertEqual(names, expected)

    def test_tool_sse_progress_argument_headers_and_output_schema(self):
        schema = {'type':'object', 'properties':{
            'user':{'type':'object', 'properties':{'region':mirrored('string','Region')}},
            'count':mirrored('integer','Count'), 'flag':mirrored('boolean','Enabled'),
            'empty':mirrored('string','Optional')}}
        self.tools = [spec('catalog', schema, outputSchema={'type':'array','items':{'type':'string'}})]
        tool, = sources.discover(self.config)['tools']
        self.assertTrue(tool['requires_review'])
        self.mode = 'sse'
        answer = self.invoke(tool, user=dict(region='西\nUK'), count=15, flag=False)
        self.assertEqual(answer, {'data':['visible result'], 'text':'ok'})
        self.assertIn(('progress', '2 of 4'), self.progress)
        self.assertNotIn(KEY, str(self.progress))
        headers = self.requests[-1].headers
        self.assertEqual(headers['Mcp-Name'], 'catalog')
        self.assertEqual(headers['Mcp-Param-Region'], modern._header('西\nUK'))
        self.assertEqual(headers['Mcp-Param-Count'], '15')
        self.assertEqual(headers['Mcp-Param-Enabled'], 'false')
        self.assertNotIn('Mcp-Param-Optional', headers)
        self.check_requests(['server/discover', 'tools/list']*2 + ['tools/call'])
        self.assertEqual(modern._header('=?base64?literal?='), '=?base64?PT9iYXNlNjQ/bGl0ZXJhbD89?=')
        with self.assertRaisesRegex(sources.ToolError, 'safe integer'):
            self.invoke(tool, count=2**53)
        self.assertEqual(sum(x.headers['Mcp-Method']=='tools/call' for x in self.requests), 1)

    def test_native_discovery_and_get(self):
        self.config.update(import_prompts=True, import_resources=True)
        tool, delete, resource, prompt = sources.discover(self.config)['tools']
        self.assertTrue(delete['requires_review'])
        self.assertTrue(tool['read_only'])
        self.assertEqual(self.invoke(resource)['data']['contents'][0]['text'], 'Resource text')
        self.assertEqual(self.requests[-1].headers['Mcp-Name'], URI)
        self.assertEqual(self.invoke(prompt)['data']['messages'][0]['content']['text'], 'Review text')
        self.assertEqual(self.requests[-1].headers['Mcp-Name'],
                         '=?base64?' + base64.b64encode('Revisión'.encode()).decode() + '?=')
        self.check_requests(['server/discover','tools/list','resources/list','prompts/list',
                            'server/discover','resources/list','resources/read',
                            'server/discover','prompts/list','prompts/get'])

    def test_shop_only_installs_explicitly_public_reads(self):
        self.config['url'] = SHOP
        self.tools = [spec('search_catalog', annotations=READ), spec('complete_checkout', annotations=READ),
                      spec('get_product'), spec('ask_business', annotations=READ),
                      spec('create_spend_request', annotations=READ), spec('new_method', annotations=READ)]
        tool, = sources.discover(self.config)['tools']
        self.assertEqual(tool['name'], 'search_catalog')
        self.check_requests(['server/discover', 'tools/list'])

    def test_oauth_review_uses_anonymous_modern_discovery_only(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        store = Store(folder / 'test.sqlite', Fernet.generate_key())
        runtime = Runtime(store, 'http://127.0.0.1:8765')
        self.addCleanup(runtime.close)
        issuer = 'https://login.example.com'
        config = dict(self.config, token='')
        documents = [dict(resource=URL, authorization_servers=[issuer]),
                     dict(issuer=issuer, authorization_endpoint=issuer+'/auth', token_endpoint=issuer+'/token',
                          token_endpoint_auth_methods_supported=['none'], code_challenge_methods_supported=['S256'])]
        with patch.object(tool_oauth, '_metadata', side_effect=documents), \
             patch.object(tool_oauth.socket, 'getaddrinfo', return_value=[(None,)*4 + (('8.8.8.8',443),)]), \
             patch.object(tool_oauth, '_PinnedHTTPSConnection') as connection:
            client = connection.return_value
            client.getresponse.return_value.status = 401
            client.getresponse.return_value.getheader.return_value = 'Bearer scope="read"'
            review = tool_login.manager(runtime).manage('inspect_tool_login',
                      dict(label='Test', config=config, client_id='private-registration'))
            self.assertEqual((review['scope'], review['issuer']), ('read', issuer))
            client.request.assert_called_once()
            method, path, raw, headers = client.request.call_args.args
            self.assertEqual((method, path), ('POST', '/connect'))
            self.assertEqual(headers['Mcp-Method'], 'server/discover')
            self.assertEqual(headers['MCP-Protocol-Version'], modern.VERSION)
            self.assertNotIn('Authorization', headers)
            self.assertNotIn(b'private-registration', raw)
            self.assertEqual(json.loads(raw), dict(method='server/discover', id=1, jsonrpc='2.0',
                                                  params=dict(_meta=modern.client_metadata())))
            self.assertEqual(store.grants(), [])

    def test_unsupported_and_unsafe_definitions_are_not_installed(self):
        bad = [
            {'properties':{'n':mirrored('number','Number')}},
            {'properties':{'header':mirrored('string','x\rbad')}},
            {'properties':{'a':mirrored('string','Region'),'b':mirrored('string','region')}},
            {'properties':{'a':{'type':'array','items':mirrored('string','Secret')}}},
            {'anyOf':[dict(properties={'a':mirrored('string','Hidden')})]}]
        self.tools += [spec('invalid'+str(i), dict(schema, type='object')) for i,schema in enumerate(bad)]
        self.assertEqual([t['name'] for t in sources.discover(self.config)['tools']], ['catalog', 'delete'])
        self.tools = [spec('test', outputSchema=dict(type='object'))]
        tool, = sources.discover(self.config)['tools']
        with self.assertRaisesRegex(sources.ToolError, 'output schema'):
            self.invoke(tool)
        self.tools[0]['description'] = 'Different tool'
        with self.assertRaisesRegex(sources.ToolError, 'changed'):
            self.invoke(tool)

    def test_oauth_retries_only_metadata_with_a_rotated_credential(self):
        self.config.update(import_resources=True, import_prompts=True)
        tool, _, resource, prompt = sources.discover(self.config)['tools']
        renewed = 'synthetic-rotated-token'

        def credential(store, source, *old):
            return renewed if old else KEY

        def expired(request):
            if request.headers['Mcp-Method'] == method and request.headers['authorization'] == 'Bearer ' + KEY:
                self.requests.append(request)
                return httpx.Response(401)
            return self.reply(request)

        self.transport.side_effect = lambda url:httpx.MockTransport(expired)
        with patch.object(tool_oauth, '_credential', side_effect=credential):
            for method, selected in [('server/discover', tool), ('tools/list', tool),
                                     ('resources/list', resource), ('prompts/list', prompt),
                                     ('tools/call', tool), ('resources/read', resource), ('prompts/get', prompt)]:
                with self.subTest(method):
                    self.requests.clear()
                    self.config['auth'] = tool_oauth.SourceAuth(None, 'test', URL)
                    work = method in ('tools/call', 'resources/read', 'prompts/get')
                    if work:
                        with self.assertRaisesRegex(sources.ToolError, 'No call was replayed'):
                            self.invoke(selected)
                    else:
                        self.assertTrue(self.invoke(selected))
                    sent = [r for r in self.requests if r.headers['Mcp-Method'] == method]
                    self.assertEqual(len(sent), 1 if work else 2)
                    if not work:
                        self.assertEqual(sent[-1].headers['Authorization'], 'Bearer ' + renewed)
                        self.assertEqual(sent[0].content, sent[1].content)

    def test_cancellation_closes_the_pending_request_without_replay(self):
        cancel = threading.Event()
        tool = sources.discover(self.config)['tools'][0]
        stopped = threading.Event()
        calls = []
        async def wait(request):
            if request.headers['Mcp-Method'] != 'tools/call':
                return self.reply(request)
            calls.append(request)
            cancel.set()
            try:
                await asyncio.sleep(10)
            finally:
                stopped.set()
        self.transport.side_effect = lambda url:httpx.MockTransport(wait)
        with self.assertRaisesRegex(sources.ToolError, 'cancelled'):
            sources.invoke(self.config, tool, {}, emit=lambda *_:None, cancel=cancel)
        self.assertTrue(stopped.is_set())
        self.assertEqual(len(calls), 1)

    def test_no_redirect_retry_input_or_leaked_data(self):
        for change in [dict(modern=1), dict(url='http://127.0.0.1:4321'), dict(url='https://private.home/mcp'),
                       dict(url='https://host.test/mcp?query'), dict(url=SHOP, modern=False)]:
            with self.assertRaises(ValueError):
                sources.validate_config(dict(CONFIG, **change))
        with self.assertRaises(ValueError):
            sources.validate_config({k:v for k,v in CONFIG.items() if k != 'public_only'})
        for mode in ('old','duplicate','mixed','wrong_id','redirect','denied','huge'):
            with self.subTest(mode):
                self.requests.clear()
                self.mode = mode
                with self.assertRaises(sources.ToolError) as caught:
                    sources.discover(self.config)
                self.assertNotIn(KEY, str(caught.exception))
                self.check_requests(['server/discover'])
        self.mode = ''
        tool = sources.discover(self.config)['tools'][0]
        for mode in ('elicitation', 'secret'):
            self.requests.clear()
            self.mode = mode
            with self.assertRaises(sources.ToolError) as caught:
                self.invoke(tool)
            self.assertNotIn(KEY, str(caught.exception))
            self.check_requests(['server/discover','tools/list','tools/call'])
