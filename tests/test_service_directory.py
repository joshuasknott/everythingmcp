"""The connection library is an owner-only source of reviewable settings."""
import json
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import patch

from everythingmcp import api_tools, management, openapi, presets, tool_oauth
from everythingmcp.tool_oauth import DEFAULT_REDIRECT, ZOOM_MCP, ZOOM_METADATA, ToolError


class ServiceDirectory(unittest.TestCase):
    def setUp(self):
        self.runtime = Obj(enabled=True, store=Obj(local_extensions=True, demo=False))

    def library(self):
        return management.manage(self.runtime, 'connection_library', {'confirm':True}, 'admin')['recipes']

    def test_list_offline_with_missing_executables(self):
        with patch('everythingmcp.presets.directories._runners', return_value={}), \
             patch('everythingmcp.presets.Programs.native', return_value=None), \
             patch('socket.getaddrinfo', side_effect=AssertionError('Network used')), \
             patch('subprocess.Popen', side_effect=AssertionError('Command run')):
            recipes = self.library()
        self.assertEqual(len({item['name'] for item in recipes}), len(recipes))
        self.assertGreaterEqual(len(recipes), 35)
        for item in recipes:
            self.assertTrue(item['docs'].startswith('https://'))
            self.assertTrue(item['guide'])
            if item['kind']=='stdio':
                self.assertTrue(item['missing'])
                self.assertNotIn('command', item)
            elif item['kind']=='http':
                if not item.get('field'):
                    tool_oauth._endpoint(item['url'], item['url'])
                self.assertEqual(item.get('modern', False), not item['oauth'])
        self.runtime.store.local_extensions = False
        with self.assertRaises(ValueError):
            self.library()
        self.runtime.store.demo = True
        with self.assertRaises(ValueError):
            self.library()

    def test_exact_versions_environment_names_and_no_shell(self):
        runners = dict(npx=('/bin/node', ['/trusted/npx-cli.js']), uvx=('/bin/uvx', []))
        with patch('everythingmcp.presets.directories._runners', return_value=runners), \
             patch('everythingmcp.presets.Programs.native', return_value='/bin/docker'):
            catalogue = self.library()
        for item in catalogue:
            if item['kind']!='stdio':
                continue
            self.assertTrue(item['command'].startswith('/bin/'))
            self.assertNotIn('env', item)
            if item['runner']!='docker':
                self.assertRegex(item['package'], r'(@|==)\d+\.\d+\.\d+$')
                self.assertIn(item['package'], item['args'])
            if item['runner']=='npx':
                self.assertEqual(item['args'][0], '/trusted/npx-cli.js')
                self.assertIn('--ignore-scripts', item['args'])
            self.assertEqual(item['args'].count('$input'), int(bool(item['field'])))
        self.assertNotIn('/trusted', json.dumps(presets.definitions()))

    def test_telegram_paths_are_fixed_and_tokens_stay_private(self):
        recipe=next(item for item in presets.definitions() if item['name']=='Telegram Bot')
        report=openapi.analyze(json.dumps(recipe['spec']))
        self.assertEqual({op['name'] for op in report['operations']}, {'getChat','getChatMemberCount','getMe'})
        token='12345:token-for-fixtures-only'
        config=dict(kind='openapi', operations=report['operations'], auth=recipe['auth'],
                    base='https://api.telegram.org', token=token)
        tools=api_tools.describe(config)
        self.assertNotIn(token, json.dumps(tools))
        target=next(t for t in tools if t['name']=='getChat')
        method, url, params, headers, body=api_tools._build(config, target, {'chat_id':'@example'})
        self.assertEqual((method,url,params), ('GET',config['base']+'/bot'+token+'/getChat',{'chat_id':'@example'}))
        self.assertFalse(body)
        with self.assertRaises(ToolError):
            api_tools._build(dict(config,base='https://other.example'),target,{'chat_id':'@example'})

    def test_transient_metadata_error_stops_discovery_before_sign_in(self):
        url = 'https://mcp.example.org/v2'
        resource = {'resource':url, 'authorization_servers':['https://issuer.example.org']}
        for status in (408,429,500,503):
            replies = [(401,''), (404,{}), (200,resource), (status,{'error':'private detail'})]
            with self.subTest(status=status), patch.object(tool_oauth,'_request',side_effect=replies) as request:
                with self.assertRaisesRegex(ToolError, f'HTTP {status}') as failure:
                    tool_oauth.discover(url,DEFAULT_REDIRECT)
                self.assertNotIn('private detail',str(failure.exception))
                self.assertNotIn('bearer token',str(failure.exception))
                self.assertEqual(request.call_count,4)
                self.assertTrue(all(not args.kwargs.get('form') for args in request.call_args_list))

    def test_zoom_resource_challenge_is_exact_and_fails_closed(self):
        issuer='https://zoom.us'
        resource={'resource':ZOOM_MCP,'authorization_servers':[issuer]}
        config=dict(issuer=issuer, authorization_endpoint=issuer+'/oauth/authorize',
                    token_endpoint=issuer+'/oauth/token', code_challenge_methods_supported=['S256'],
                    token_endpoint_auth_methods_supported=['client_secret_basic'])
        def discover(endpoint=ZOOM_MCP, metadata=ZOOM_METADATA, info=resource):
            replies=[(401, 'Bearer resource_metadata="'+metadata+'"'), (200,info), (200,config)]
            with patch.object(tool_oauth, '_request', side_effect=replies) as request:
                try:
                    return tool_oauth.discover(endpoint, DEFAULT_REDIRECT, 'synthetic', 'meeting:read:search', True)
                finally:
                    if endpoint!=ZOOM_MCP or metadata!=ZOOM_METADATA:
                        self.assertEqual(request.call_count, 1)
                    elif info!=resource:
                        self.assertEqual(request.call_count, 2)
        valid=discover()
        self.assertEqual(valid['issuer'], issuer)
        self.assertEqual(valid['scope'], 'meeting:read:search')
        for wrong in [dict(metadata=ZOOM_METADATA+'/extra'), dict(endpoint=ZOOM_MCP+'/other'),
                      dict(metadata=ZOOM_METADATA.replace('zoom.us','zoom.us.example.org')),
                      dict(info=dict(resource, resource='https://mcp.zoom.us')),
                      dict(info=dict(resource, authorization_servers=['https://another.example']))]:
            with self.subTest(wrong=wrong), self.assertRaises(ToolError):
                discover(**wrong)
