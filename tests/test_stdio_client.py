"""Drive a real Hitch HTTP service and a real stdio MCP process in a fixture home."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit, parse_qs

from cryptography.fernet import Fernet
import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.exceptions import McpError

from everythingmcp import stdio_client as relay, stdio_auth
from everythingmcp.server import MODERN, PREFIX
from everythingmcp.store import Store
from http_fixture import LiveServer


class FakeVault:
    def __init__(self):
        self.rows = {}

    def get_password(self, name, user):
        return self.rows.get((name, user))

    def set_password(self, name, user, credential):
        self.rows[name, user] = credential


class StdioHost(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.store = Store(str(self.home/'apps.sqlite'), Fernet.generate_key())
        self.store.seed()
        self.owner = 'test-owner-not-a-real-secret'
        self.server = LiveServer(self.store, self.owner)
        self.addCleanup(self.server.close)
        self.url = self.server.base + '/mcp'
        self.grant = self.store.create_grant('Test stdio', ['demo-work-gmail'], ['search'])
        self.vault = FakeVault()
        self.enterContext(patch.object(stdio_auth, '_native_store', return_value=(self.vault, self.home)))
        self.enterContext(patch.dict(os.environ, HITCH_CLIENT_TOKEN=self.grant['token']))

    def test_stdio_client_session_isolated_and_revocable(self):
        async def run():
            params = relay.command(self.url, 'manual')
            self.assertEqual(params['args'][-2:], ['--profile', 'manual'])
            params['args'] = params['args'][:-2]
            spec = StdioServerParameters(**params, cwd=self.home,
                                         env={'HITCH_CLIENT_TOKEN': self.grant['token']})
            async with stdio_client(spec) as (reader, writer):
                async with ClientSession(reader, writer) as session:
                    init = await session.initialize()
                    self.assertEqual(init.serverInfo.name, 'Hitch')
                    tools = {tool.name for tool in (await session.list_tools()).tools}
                    self.assertIn('accounts', tools)
                    self.assertNotIn('read', tools)
                    visible = (await session.call_tool('accounts', {})).content[0].text
                    self.assertEqual([entry['id'] for entry in json.loads(visible)], ['demo-work-gmail'])
                    self.assertNotIn('personal', visible)
                    self.store.revoke(self.grant['id'])
                    with self.assertRaisesRegex(McpError, 'revoked'):
                        await session.call_tool('accounts', {})
        asyncio.run(asyncio.wait_for(run(), 20))

    def test_modern_metadata_bad_lines_and_follow_up(self):
        meta = {PREFIX + 'protocolVersion': MODERN, PREFIX + 'clientInfo': {'name': 'test', 'version': '1'},
                PREFIX + 'clientCapabilities': {}}
        requests = [
            dict(jsonrpc='2.0', method='server/discover', id=0, params={'_meta': meta}),
            dict(jsonrpc='2.0', method='tools/call', id='r', params={'name': 'accounts', '_meta': meta}),
            dict(jsonrpc='2.0', method='notifications/initialized'),
            dict(jsonrpc='2.0', method='ping', id=2),
        ]
        source = BytesIO(b'broken\n' + b'a' * (relay.MAX_LINE + 3) + b'\n'
                         + b'\n'.join(json.dumps(x).encode() for x in requests))
        sink = BytesIO()
        relay.serve(self.url, None, source, sink)
        lines = list(map(json.loads, sink.getvalue().splitlines()))
        self.assertEqual(len(lines), 5)
        self.assertEqual([x['error']['code'] for x in lines[:2]], [-32700, -32600])
        by_id = {x['id']: x['result'] for x in lines[2:]}
        self.assertIn(MODERN, by_id[0]['supportedVersions'])
        self.assertIn('demo-work-gmail', by_id['r']['content'][0]['text'])
        self.assertEqual({}, by_id[2])
        self.assertNotIn(self.grant['token'].encode(), sink.getvalue())

    def test_no_ambient_auth_redirects_or_custom_targets(self):
        for endpoint in ('https://remote.invalid/mcp', 'http://localhost:1234/mcp',
                         self.url + '?q=secret', self.url + '#hash', self.url + '\n'):
            with self.assertRaises(ValueError):
                relay.serve(endpoint, None, BytesIO(), BytesIO())
        with self.assertRaises(ValueError):
            stdio_auth.token(self.url, 'unconfigured')
        with patch.dict(os.environ, HITCH_CLIENT_TOKEN=self.owner), self.assertRaises(ValueError):
            stdio_auth.token(self.url, None)
        calls = []

        def reject(req):
            calls.append(req.url)
            return httpx.Response(302, headers={'Location': 'https://remote.invalid/mcp'}, content=b'secret')

        with httpx.Client(transport=httpx.MockTransport(reject)) as client:
            result = relay.forward(client, self.url, None, dict(jsonrpc='2.0', id=1, method='ping'))
            self.assertIn('error', result)
            self.assertNotIn('secret', str(result))
            self.assertEqual(calls, [self.url])

    def test_oauth_consent_browser_callback_rotated_token_and_separate_profile(self):
        pool = self.enterContext(ThreadPoolExecutor(max_workers=1))
        calls = []

        def launch(url):
            def fields(page):
                return {k: re.search('name="' + k + '" value="([^"]+)"', page.text)[1] for k in ('csrf', 'request')}

            self.assertTrue(url.startswith(self.server.base + '/authorize?'))
            query = parse_qs(urlsplit(url).query)
            self.assertEqual(query['resource'], [self.url])
            self.assertEqual(query['code_challenge_method'], ['S256'])
            with httpx.Client(trust_env=False, base_url=self.server.base) as browser:
                page = browser.get(url, follow_redirects=True)
                headers = {'Origin': self.server.base}
                page = browser.post('/consent', headers=headers,
                                    data=dict(**fields(page), decision='unlock', owner_token=self.owner))
                result = browser.post('/consent', headers=headers, data=dict(
                    **fields(page), decision='approve', account='demo-personal-gmail', permission='search'))
                self.assertEqual(result.status_code, 303)
                link = result.headers['location']

            def callback():
                wrong = link.replace('state=', 'state=invalid')
                self.assertEqual(httpx.get(wrong, trust_env=False).status_code, 400)
                self.assertEqual(httpx.get(link, trust_env=False).status_code, 200)

            calls.append(pool.submit(callback))
            return True

        profile = 'example-desktop'
        stdio_auth._credentials(self.url, profile, authorize=True, launch=launch)
        calls[0].result()
        first = stdio_auth.token(self.url, profile)
        with self.assertRaises(ValueError):
            stdio_auth.token('http://127.0.0.1:2/mcp', profile)
        self.assertNotEqual(first, stdio_auth.token(self.url, None))
        key, = self.vault.rows
        entry = json.loads(self.vault.rows[key])
        self.vault.rows[key] = json.dumps(dict(entry, expires=0))
        with ThreadPoolExecutor(max_workers=3) as workers:
            renewed = list(workers.map(lambda _: stdio_auth.token(self.url, profile), range(3)))
        self.assertEqual(len(set(renewed)), 1)
        self.assertNotEqual(renewed[0], first)
        with httpx.Client(trust_env=False) as client:
            result = relay.forward(client, self.url, profile, dict(
                jsonrpc='2.0', id=13, method='tools/call', params={'name': 'accounts'}))
            self.assertIn('demo-personal-gmail', result['result']['content'][0]['text'])
            self.assertNotIn('demo-work-gmail', str(result))
