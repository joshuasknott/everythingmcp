"""Public registries are discovery only. Never run the listed software here."""
import asyncio
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet
import httpx

from everythingmcp import directories, management, tool_sources
from everythingmcp.agents import validate_profile
from everythingmcp.store import Store
from everythingmcp.tasks import Runtime


RUNNERS = dict(npx=(sys.executable, ['example/npx-cli.js']), uvx=(sys.executable, []))
MCP_META = 'io.modelcontextprotocol.registry/official'
ACP_ROW = dict(id='review', name='Review assistant', version='2.0.1', description='Inspect a checkout problem.',
               authors=['Fixture Ltd'], repository='https://github.com/example/review',
               distribution=dict(npx=dict(package='@fixture/review@2.0.1', args=['--acp'],
                                          env={'WORKSPACE': 'do-not-import'})))
MCP_SERVER = dict(name='io.github.fixture/connector', title='Public connector', version='1.0.5',
                  description='A public fixture server.', repository=dict(url='https://github.com/fixture/server'),
                  remotes=[dict(type='streamable-http', url='https://tools.example/mcp',
                                headers=[dict(name='Authorization', value='do-not-import', isRequired=True)])],
                  packages=[dict(identifier='@fixture/connector', version='1.0.5', registryType='npm',
                                 transport=dict(type='stdio'), runtimeArguments=[dict(type='positional', value='-y')],
                                 environmentVariables=[dict(name='TOKEN', value='do-not-import')])])


def mcp_entry(server=MCP_SERVER, **meta):
    return dict(server=server, _meta={MCP_META: {**dict(status='active', isLatest=True), **meta}})


class DirectoryTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.store = Store(Path(directory) / 'owner.sqlite', Fernet.generate_key())
        self.runtime = Runtime(self.store, 'http://127.0.0.1:8765')
        self.addCleanup(self.runtime.close)
        self.read = self.enterContext(patch('everythingmcp.directories._load'))
        self.enterContext(patch('everythingmcp.directories._runners', return_value=RUNNERS))

    def search(self, **changes):
        return management.manage(self.runtime, 'search_directory',
                                 {**dict(confirm=True, kind='mcp', query='connector'), **changes}, 'owner-key')

    def test_owner_confirmation_and_public_queries_only(self):
        for kwargs in (dict(confirm=False), dict(confirm=1), dict(query='owner-key'), dict(url='https://evil'),
                       dict(kind='custom'), dict(query='hitch_credential'), dict(query='ghp_fixture'),
                       dict(query='token=secret'), dict(query='x' * 97), dict(cursor='http://127.0.0.1?a'),
                       dict(kind='acp', cursor='unexpected'), dict(query=['array'])):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.search(**kwargs)
        with patch.object(self.runtime, 'enabled', False), self.assertRaises(ValueError):
            self.search()
        with patch.object(self.store, 'demo', True), self.assertRaises(ValueError):
            self.search()
        self.read.assert_not_called()

    def test_active_latest_mcp_and_reviewable_drafts(self):
        cursor = 'io.github.fixture/connector:1.0.5'
        self.read.return_value = dict(servers=[mcp_entry(), mcp_entry(status='deprecated'),
                                              mcp_entry(isLatest=False), {}, None], metadata=dict(nextCursor=cursor))
        result = self.search()
        self.read.assert_awaited_once_with('mcp', dict(version='latest', limit=20, search='connector'))
        self.assertNotIn('do-not-import', str(result))
        entry, = result['items']
        self.assertEqual((entry['publisher'], result['more']), ('io.github.fixture', cursor))
        http, pkg = entry['options']
        self.assertEqual(http['url'], 'https://tools.example/mcp')
        config = tool_sources.validate_config(dict(kind='http', url=http['url'], public_only=True))
        self.assertTrue(config['public_only'])
        self.assertEqual(pkg['args'], ['example/npx-cli.js', '--yes', '--ignore-scripts',
                                       '--registry=https://registry.npmjs.org/', '--', '@fixture/connector@1.0.5'])
        self.assertEqual(pkg['variables'], ['TOKEN'])
        validated = tool_sources.validate_config(dict(kind='stdio', command=pkg['command'], args=pkg['args']))
        self.assertEqual(validated['args'], pkg['args'])
        self.assertFalse(self.search(cursor=cursor)['more'])
        self.read.assert_awaited_with('mcp', dict(version='latest', limit=20, search='connector', cursor=cursor))
        self.assertFalse(self.store.grants())
        with self.store.db() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM hitch_connections').fetchone()[0], 0)

    def test_acp_search_keeps_filter_local_and_drops_untrusted_settings(self):
        self.read.return_value = dict(agents=[ACP_ROW, dict(ACP_ROW, id='other', name='Different',
                                     description='irrelevant', authors=['Other'])])
        result = self.search(kind='acp', query='checkout')
        self.read.assert_awaited_once_with('acp', {})
        item, = result['items']
        self.assertEqual(item['publisher'], 'Fixture Ltd')
        package, = item['options']
        self.assertEqual(package['args'][-2:], ['@fixture/review@2.0.1', '--acp'])
        self.assertEqual(package['variables'], ['WORKSPACE'])
        self.assertNotIn('do-not-import', str(result))
        validated = validate_profile(dict(kind='acp', command=package['command'], args=package['args']))
        self.assertFalse(validated['env'])

    def test_pin_rules_binaries_private_registries_and_unsafe_parameters(self):
        for npx in (dict(package='@scope/pkg@latest'), dict(package='pkg@2.0.2'),
                    dict(package='--help@2.0.1'), dict(package='evil;cmd@2.0.1'),
                    dict(package='file:///private@2.0.1'), dict(package='a@2.0.1', args=['-c', 'launch']),
                    dict(package='a@2.0.1', args=['--acp\n--flag']), dict(package='a@2.0.1', cmd='evil')):
            self.read.return_value = dict(agents=[dict(ACP_ROW, distribution=dict(npx=npx))])
            self.assertIn('blocked', self.search(kind='acp', query='')['items'][0]['options'][0])
        self.read.return_value = dict(agents=[dict(ACP_ROW, distribution={'binary': {'archive': 'file:///private'}})])
        self.assertIn('blocked', self.search(kind='acp', query='')['items'][0]['options'][0])
        base = MCP_SERVER['packages'][0]
        for changes in (dict(registryBaseUrl='https://private.example'), dict(runtimeHint='bash'),
                        dict(identifier='-h'), dict(version='1.0.5;cmd'),
                        dict(runtimeArguments=[dict(type='positional', value='--call')]),
                        dict(packageArguments=[dict(type='named', name='--stdio', isSecret=True)]),
                        dict(packageArguments=[dict(type='positional', value='{token}')]),
                        dict(transport=dict(type='sse'))):
            option = directories._mcp_choice(RUNNERS, dict(base, **changes))
            self.assertIn('blocked', option, changes)
        for url in ('http://127.0.0.1/mcp', 'https://10.0.0.1/tool', 'https://user:pass@visible.example/mcp',
                    'https://example.local/data', 'https://tools.example/{variable}', 'https://tools.example?q=1'):
            self.assertIn('blocked', directories._remote(dict(url=url, type='streamable-http')))
        self.assertIn('blocked', directories._remote(dict(type='streamable-http', url='https://tools.example',
                      headers=[dict(isRequired=True, name='API-Key')])))

    def test_uvx_exact_pin_and_missing_runtime(self):
        info = dict(package='fixture-acp==1.2.3', args=['-x'])
        choice = directories._acp_choice(RUNNERS, 'uvx', info, '1.2.3')
        self.assertEqual(choice['args'][-4:], ['--from', 'fixture-acp==1.2.3', 'fixture-acp', '-x'])
        self.assertIn('--no-config', choice['args'])
        self.assertIn('--no-build', choice['args'])
        self.assertIn('Install uv', directories._acp_choice({}, 'uvx', info, '1.2.3')['blocked'])

    def test_redacts_request_errors_and_bad_results(self):
        self.read.side_effect = httpx.ConnectError('untrusted response')
        with self.assertRaisesRegex(ValueError, 'Registry unavailable') as raised:
            self.search()
        self.assertNotIn('untrusted response', str(raised.exception))
        self.read.side_effect = None
        self.read.return_value = dict(servers='wrong type')
        with self.assertRaisesRegex(ValueError, 'unsupported catalogue'):
            self.search()


class DirectoryTransport(unittest.TestCase):
    def test_fixed_origins_no_auth_no_redirect_or_execution(self):
        seen = []

        async def handle(transport, request):
            seen.append(request)
            return httpx.Response(307, headers={'Location': 'https://elsewhere.example'})
        runtime = SimpleNamespace(enabled=True, store=SimpleNamespace(demo=False))
        with patch.object(asyncio.BaseEventLoop, 'getaddrinfo', return_value=[('', '', '', '', ('1.1.1.1', 443))]), \
                patch.object(httpx.AsyncHTTPTransport, 'handle_async_request', new=handle):
            for kind in ('mcp', 'acp'):
                with self.assertRaisesRegex(ValueError, 'Registry unavailable'):
                    directories.manage(runtime, 'search_directory', dict(kind=kind, confirm=True, query='public'))
        self.assertEqual([r.headers['host'] for r in seen],
                         ['registry.modelcontextprotocol.io', 'cdn.agentclientprotocol.com'])
        for request in seen:
            self.assertEqual(request.method, 'GET')
            self.assertNotIn('authorization', request.headers)
            self.assertNotIn('cookie', request.headers)
        self.assertNotIn('public', str(seen[1].url))

    @unittest.skipUnless(os.environ.get('HITCH_TEST_PUBLIC_DIRECTORIES') == '1',
                         'Opt in to read the public registries')
    def test_live_public_directory_reads_only(self):
        runtime = SimpleNamespace(enabled=True, store=SimpleNamespace(demo=False))
        for kind, query in (('acp', 'codex'), ('mcp', 'filesystem')):
            result = directories.manage(runtime, 'search_directory', dict(kind=kind, query=query, confirm=True))
            self.assertGreater(len(result['items']), 0)
            self.assertTrue(all(row['id'] and row['version'] for row in result['items']))
