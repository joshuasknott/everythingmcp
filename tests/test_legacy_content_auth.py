"""Legacy Streamable HTTP discovery may refresh metadata, never replay user work."""
import json
import threading
import unittest
from unittest.mock import patch

import httpx

from everythingmcp import tool_oauth, tool_sources


URL = 'https://mcp.example.org/legacy'
OLD = 'synthetic-old-token'
NEW = 'synthetic-renewed-token'
URI = 'notes://team/checkouts'


class LegacyAuth(unittest.TestCase):
    def test_refresh_cannot_replay_user_operations(self):
        events = []
        expired = ''

        def reply(request):
            body = json.loads(request.content)
            method = body['method']
            credential = request.headers['Authorization']
            events.append((method, credential, str(request.url)))
            if method == expired and credential == 'Bearer ' + OLD:
                return httpx.Response(401)
            if method == 'initialize':
                result = dict(protocolVersion=body['params']['protocolVersion'], capabilities=dict(
                    tools={}, resources={}, prompts={}), serverInfo=dict(name='test', version='1'))
            elif method == 'notifications/initialized':
                return httpx.Response(202)
            elif method == 'tools/list':
                result = dict(tools=[dict(name='read', inputSchema={'type':'object'})])
            elif method == 'resources/list':
                result = dict(resources=[dict(name='Report', uri=URI)])
            elif method == 'prompts/list':
                result = dict(prompts=[dict(name='Review')])
            elif method == 'resources/read':
                result = dict(contents=[dict(uri=URI, text='Example')])
            elif method == 'prompts/get':
                result = dict(messages=[dict(role='user', content=dict(type='text', text='Example'))])
            else:
                result = dict(content=[dict(type='text', text='Example')])
            return httpx.Response(200, json=dict(jsonrpc='2.0', id=body['id'], result=result))

        config = tool_sources.validate_config(dict(kind='http', url=URL, public_only=True, token=OLD,
                                    timeout=5, import_resources=True, import_prompts=True))
        self.enterContext(patch('everythingmcp.agents.network.PublicTransport',
                                side_effect=lambda url:httpx.MockTransport(reply)))
        self.enterContext(patch.object(tool_oauth, '_credential',
                                       side_effect=lambda store, source, *old: NEW if old else OLD))
        tool, resource, prompt = tool_sources.discover(config)['tools']
        for expired, item in [('initialize', tool), ('tools/list', tool), ('resources/list', resource),
                              ('prompts/list', prompt), ('tools/call', tool), ('resources/read', resource),
                              ('prompts/get', prompt)]:
            with self.subTest(method=expired):
                config['auth'] = tool_oauth.SourceAuth(None, 'synthetic', URL)
                events.clear()
                def invoke():
                    return tool_sources.invoke(config, dict(item, id='opaque'), {},
                                                emit=lambda *_:None, cancel=threading.Event())
                readonly = expired == 'initialize' or expired.endswith('/list')
                if readonly:
                    self.assertTrue(invoke())
                else:
                    with self.assertRaisesRegex(tool_sources.ToolError, 'No call was replayed'):
                        invoke()
                expected = ['Bearer ' + OLD]
                if readonly:
                    expected.append('Bearer ' + NEW)
                self.assertEqual([token for op, token, _ in events if op == expired], expected)
                self.assertTrue(all(target == URL for _, _, target in events))
