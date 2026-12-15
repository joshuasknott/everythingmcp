from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import os
import json
import tomllib

from everythingmcp import clients


class LocalClients(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.url = 'http://127.0.0.1:8765/mcp'

    def test_preserve_other_clients_and_settings(self):
        for client in clients.CLIENTS:
            with self.subTest(client=client):
                path = clients._path(client, self.root)
                path.parent.mkdir(parents=True,exist_ok=True)
                if client=='codex':
                    path.write_text('# Keep this comment\nmodel = "original"\n[mcp_servers.other]\nurl = "example"\n')
                else:
                    path.write_text('{"model":"original","mcpServers":{"other":{"url":"example"}}}')
                self.assertTrue(next(item['detected'] for item in clients.discover(self.root) if item['id']==client))
                clients.configure(client,self.url,home=self.root)
                first = path.read_bytes()
                clients.configure(client,self.url,home=self.root)
                self.assertEqual(first,path.read_bytes())
                if client=='codex':
                    self.assertIn(b'# Keep this comment',first)
                    data=tomllib.loads(first.decode())
                    servers=data['mcp_servers']
                else:
                    data=json.loads(first)
                    servers=data['mcpServers']
                self.assertEqual(data['model'],'original')
                self.assertEqual(servers['other']['url'],'example')
                self.assertIn(self.url,servers['hitch'].values())
                with self.assertRaises(ValueError):
                    clients.configure(client,'http://127.0.0.1:8766/mcp',home=self.root)
                self.assertEqual(first,path.read_bytes())

    def test_keep_legacy_endpoint_credentials_and_disabled_state(self):
        path=clients._path('codex', self.root)
        path.parent.mkdir()
        config=(f'[mcp_servers.everythingmcp]\nurl = "{self.url}"\nenabled = false\n'
                'bearer_token_env_var = "PREVIOUS_CLIENT_GRANT"\nenabled_tools = ["read"]\n')
        path.write_bytes(config.encode())
        self.assertEqual(clients.configure('codex', self.url, home=self.root),
                         dict(result='already configured',server='everythingmcp',disabled=True))
        self.assertEqual(path.read_bytes(), config.encode())
        with self.assertRaises(ValueError):
            clients.configure('codex','http://127.0.0.1:1234/mcp',home=self.root)

    def test_only_suggest_installed_adapters(self):
        node = self.root/'node'
        script = self.root/'node_modules/@agentclientprotocol/codex-acp/dist/index.js'
        antigravity = self.root/'agy.exe'
        script.parent.mkdir(parents=True)
        for file in (node,script,antigravity):
            file.write_text('not executable')
        paths = dict(node=str(node), agy=str(antigravity), **{'agy.exe':str(antigravity)})
        self.assertEqual(clients.installed_agents(home=self.root, find=paths.get), {
            'codex':dict(command=str(node), args=[str(script)]),
            'antigravity':dict(command=str(antigravity), args=['acp','--process-per-session','--disable-telemetry'])})

    def test_custom_client_alias_stays_private_and_is_not_duplicated(self):
        path=clients._path('claude', self.root)
        config={'mcpServers':{'private-name':{'type':'http','url':self.url,'headers':{'X-Test':'secret'}}}}
        path.write_text(json.dumps(config))
        existing=clients.configure('claude',self.url,home=self.root)
        self.assertEqual(existing,dict(result='already configured',server=None,disabled=False))
        self.assertEqual(json.loads(path.read_text()),config)

    def test_only_fixed_paths_and_local_url(self):
        for client in clients.CLIENTS:
            clients.configure(client,self.url,home=self.root)
        with self.assertRaises(ValueError):
            clients.configure('custom',self.url,home=self.root)
        with self.assertRaises(ValueError):
            clients.configure('codex','https://app.example/mcp',home=self.root)
        path=clients._path('cursor',self.root)
        for original in ('{broken', '{"key":1,"key":2}', '{"mcpServers":false}'):
            path.write_text(original)
            with self.assertRaises(ValueError):
                clients.configure('cursor',self.url,home=self.root)
            self.assertEqual(path.read_text(),original)

    def test_devin_uses_user_scope_and_keeps_older_entries(self):
        root = self.root.resolve()
        with patch.dict(os.environ, {'APPDATA':str(root),'XDG_CONFIG_HOME':str(root)}):
            path = clients._path('devin', None)
            self.assertEqual(path, root/'devin/mcp_config.json')
        path = clients._path('devin', root)
        path.parent.mkdir(parents=True)
        legacy = path.with_name('config.json')
        legacy.write_text('{"mcpServers":{"everythingmcp":{"disabled":true}}}')
        with self.assertRaisesRegex(ValueError, 'migrate'):
            clients.configure('devin', self.url, home=root)
        self.assertFalse(path.exists())
        legacy.write_text('{"model":"custom"}')
        clients.configure('devin', self.url, home=root)
        self.assertEqual(json.loads(path.read_text()), {'mcpServers':{'hitch':{'url':self.url}}})
        self.assertEqual(legacy.read_text(), '{"model":"custom"}')
