from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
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
                self.assertIn(self.url,servers['everythingmcp'].values())
                with self.assertRaises(ValueError):
                    clients.configure(client,'http://127.0.0.1:8766/mcp',home=self.root)
                self.assertEqual(first,path.read_bytes())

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
