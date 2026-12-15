"""Native MCP requests over real loopback HTTP, using a disposable stdio server."""
import asyncio
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from everythingmcp import management, mcp_content, registry, tool_sources
from everythingmcp.server import MODERN, PREFIX
from everythingmcp.store import Store
from everythingmcp.tasks import Runtime
from http_fixture import LiveServer


FIXTURE = Path(__file__).with_name('fixtures') / 'content_mcp.py'
OWNER = 'synthetic-approval-token-only'
SECRET = 'synthetic-tool-environment-secret'


class NativeContent(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.trace, self.setting = folder / 'trace', folder / 'mode'
        self.setting.write_text('normal')
        self.config = dict(kind='stdio', command=sys.executable, env={'KEY':SECRET}, timeout=12,
                           args=['-I', str(FIXTURE.absolute()), str(self.trace), str(self.setting)])
        self.store = Store(folder / 'test.sqlite', Fernet.generate_key())
        self.runtime = Runtime(self.store, 'http://127.0.0.1:8765')
        self.addCleanup(self.runtime.close)

    def install(self, **opts):
        options = dict(import_prompts=True, import_resources=True)
        options.update(opts)
        source = management.manage(self.runtime, 'add_source',
            dict(config=dict(self.config, **options), label='Test MCP', confirm=True), OWNER)
        self.source = source['id']
        self.tools = {item.get('metadata', {}).get('name', item['name']):item for item in source['tools']}
        self.trace.write_text('')

    def grant(self, **permissions):
        rules = {self.tools[name]['id']:value for name, value in permissions.items()}
        client = self.store.create_grant('Test ' + registry.key(), [], [], access=dict(tools=rules))
        return client['token']

    def serve(self):
        self.server = LiveServer(self.store, OWNER)
        self.addCleanup(self.server.close)
        self.http = self.enterContext(httpx.Client(base_url=self.server.base, trust_env=False, timeout=12))

    def rpc(self, token, method, **params):
        params['_meta'] = {PREFIX+'protocolVersion':MODERN, PREFIX+'clientInfo':dict(name='app', version='1'),
                           PREFIX+'clientCapabilities':{}}
        headers = {'MCP-Protocol-Version':MODERN, 'Mcp-Method':method, 'Authorization':'Bearer '+token,
                   'Accept':'application/json, text/event-stream'}
        if method in ('resources/read', 'prompts/get', 'tools/call'):
            headers['Mcp-Name'] = params.get('uri') or params.get('name')
        return self.http.post('/mcp', headers=headers, json=dict(jsonrpc='2.0', id=1, method=method, params=params))

    def result(self, token, method, **params):
        response = self.rpc(token, method, **params)
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertIn('result', data, data)
        self.assertEqual(data['result']['resultType'], 'complete')
        return data['result']

    def tool(self, token, name, **args):
        data = self.result(token, 'tools/call', name=name, arguments=args)
        self.assertFalse(data.get('isError'), data)
        return json.loads(data['content'][0]['text'])

    def test_modern_allow_ask_and_revoke(self):
        self.install()
        self.serve()
        first = self.grant(Review='allow', **{'Checkout log':'allow'})
        second = self.grant(Review='ask', Internal='allow')
        self.assertEqual(set(self.result(first, 'server/discover')['capabilities']), {'tools','resources','prompts'})
        self.assertNotIn('prompts', self.result(second, 'server/discover')['capabilities'])
        log, = self.result(first, 'resources/list')['resources']
        private, = self.result(second, 'resources/list')['resources']
        self.assertNotEqual(log['uri'], private['uri'])
        self.assertNotIn('file:', str(private))
        self.assertFalse(self.result(second, 'resources/templates/list')['resourceTemplates'])
        prompt, = self.result(first, 'prompts/list')['prompts']
        self.assertEqual(prompt['arguments'][0]['name'], 'issue')
        self.assertFalse(self.result(second, 'prompts/list')['prompts'])
        for token, method, args in [(second, 'prompts/get', dict(name=prompt['name'])),
            (first, 'prompts/get', dict(name=prompt['name'], arguments=dict(issue=2))),
            (first, 'prompts/get', dict(name=prompt['name'], arguments=dict(issue='2', extra='invalid'))),
            (first, 'resources/read', dict(uri=private['uri'])), (second, 'resources/read', dict(uri=log['uri']))]:
            self.assertEqual(self.rpc(token, method, **args).json()['error']['code'], -32602)
        self.assertFalse(self.trace.read_text())
        content, = self.result(first, 'resources/read', uri=log['uri'])['contents']
        self.assertEqual(content['text'], 'Checkout report')
        self.assertEqual(content['uri'], log['uri'])
        self.assertEqual(content['_meta']['io.hitch/sourceUri'], 'https://example.org/checkout.md')
        self.assertNotIn('hidden', str(content))
        self.assertNotIn('prompts/list', self.trace.read_text())
        self.assertNotIn('tools/list', self.trace.read_text())
        self.trace.write_text('')
        result = self.result(first, 'prompts/get', name=prompt['name'], arguments=dict(issue='42'))
        message, link, image = result['messages']
        self.assertEqual(message, dict(role='user', content=dict(type='text', text='Review #42')))
        self.assertEqual(link['content']['uri'], 'https://example.org/checkout.md')
        self.assertEqual(image['content']['data'], 'aGk=')
        self.assertNotIn('resources/list', self.trace.read_text())
        self.assertNotIn('tools/call', self.trace.read_text())
        self.trace.write_text('')
        item = next(t for t in self.tool(second, 'discover')['tools'] if t['entry_type']=='prompt')
        self.assertEqual(item['permission'], 'ask')
        task = self.tool(second, 'invoke_tool', tool_id=item['id'], arguments=dict(issue='52'))
        self.assertEqual(task['state'], 'awaiting_approval')
        self.assertFalse(self.trace.read_text())
        self.server.server.config.app.state.runtime.decide(task['id'], 'approve')
        done = self.tool(second, 'task_status', id=task['id'], wait_seconds=8)
        self.assertEqual(done['result']['data']['messages'][0]['content']['text'], 'Review #52')
        self.assertEqual(self.trace.read_text().count('prompts/get'), 1)
        self.store.revoke(self.store.auth(second)['id'])
        self.assertEqual(self.rpc(second, 'resources/list').status_code, 401)
        self.assertIn(log, self.result(first, 'resources/list')['resources'])

    def test_legacy_sdk_and_content_only_upstream(self):
        self.setting.write_text('content-only')
        self.install()
        self.assertNotIn('ping', self.tools)
        self.serve()
        token = self.grant(Internal='allow', Review='allow')
        async def client():
            async with httpx.AsyncClient(headers={'Authorization':'Bearer ' + token}, trust_env=False) as http:
                async with streamable_http_client(self.server.base + '/mcp', http_client=http) as (rx, tx, _):
                    async with ClientSession(rx, tx) as session:
                        hello = await session.initialize()
                        self.assertIsNotNone(hello.capabilities.prompts)
                        self.assertIsNotNone(hello.capabilities.resources)
                        resource, = (await session.list_resources()).resources
                        blob, = (await session.read_resource(resource.uri)).contents
                        self.assertEqual(blob.blob, 'aGk=')
                        self.assertNotIn('private/path', str(blob))
                        prompt, = (await session.list_prompts()).prompts
                        messages = (await session.get_prompt(prompt.name, {'issue':'64'})).messages
                        self.assertEqual(messages[0].content.text, 'Review #64')
        asyncio.run(client())

    def test_prior_tool_only_and_explicit_opt_in(self):
        config = tool_sources.validate_config(self.config)
        item, = tool_sources.discover(config)['tools']
        self.assertEqual(item['name'], 'ping')
        tool_sources.invoke(config, item, {}, emit=lambda *_:None, cancel=threading.Event())
        self.assertNotIn('prompts/', self.trace.read_text())
        self.assertNotIn('resources/', self.trace.read_text())
        for value in ('false', 1, None):
            with self.assertRaises(ValueError):
                tool_sources.validate_config(dict(config, import_prompts=value))
        self.install(import_resources=False)
        self.assertEqual(set(self.tools), {'ping', 'Review'})
        with self.assertRaisesRegex(tool_sources.ToolError, 'not enabled'):
            tool_sources.invoke(config, self.tools['Review'], {'issue':'6'},
                                emit=lambda *_:None, cancel=threading.Event())
        self.assertFalse(self.trace.read_text())
        self.setting.write_text('duplicate')
        with self.assertRaisesRegex(tool_sources.ToolError, 'unique'):
            tool_sources.discover(dict(config, import_resources=True))

    def test_revalidate_signature_before_read_bound_results_and_filter_credentials(self):
        self.install(import_prompts=False)
        token = self.grant(**{'Checkout log':'allow'})
        app = self.store.auth(token)
        for mode, error in [('changed','changed'), ('secret','credential'), ('wrong','selected'), ('large','too large')]:
            self.setting.write_text(mode)
            with self.assertRaisesRegex(mcp_content.ContentError, error) as caught:
                mcp_content.dispatch(self.runtime, app, 'resources/read',
                    {'uri':'hitch://resource/' + self.tools['Checkout log']['id']})
            self.assertNotIn(SECRET, str(caught.exception))
            if mode == 'changed':
                self.assertNotIn('resources/read', self.trace.read_text())
        self.assertNotIn('prompts/list', self.trace.read_text())

    def test_revoke_while_reading_withholds_completed_data(self):
        self.install()
        token = self.grant(Review='allow')
        app = self.store.auth(token)
        prompt, = mcp_content.dispatch(self.runtime, app, 'prompts/list', {})['prompts']
        invoke = tool_sources.invoke
        def interrupt(*args, **kwargs):
            result = invoke(*args, **kwargs)
            self.store.revoke(app['id'])
            return result
        with patch.object(tool_sources, 'invoke', side_effect=interrupt):
            with self.assertRaises(mcp_content.ContentError):
                mcp_content.dispatch(self.runtime, app, 'prompts/get',
                                     dict(name=prompt['name'], arguments=dict(issue='123')))
        self.assertIn('prompts/get', self.trace.read_text())
