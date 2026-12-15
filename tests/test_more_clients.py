"""Supported host formats, tested exclusively with fixture user directories."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from everythingmcp import clients, client_files, stdio_auth

URL = 'http://127.0.0.1:8765/mcp'


class HostConfiguration(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()

    def save(self, kind, text):
        path = clients._path(kind, self.home)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode('utf-8'))
        return path

    def test_all_formats_idempotent_and_private(self):
        for kind in client_files.EXTRA_CLIENTS:
            with self.subTest(kind=kind), patch.object(sys, 'platform', 'win32'):
                old = '\ufeff{\r\n  "private":"keep",\r\n  "arr":[null,1,"http://a//b"]\r\n}\r\n'
                path = self.save(kind, old)
                self.assertEqual(clients.check(kind, URL, home=self.home)['result'], 'missing')
                self.assertEqual(path.read_bytes(), old.encode())
                receipt = clients.configure(kind, URL, home=self.home)
                self.assertNotIn('private', str(receipt))
                first = path.read_bytes()
                self.assertTrue(first.startswith(b'\xef\xbb\xbf'))
                self.assertIn(old[2:].encode(), first)
                self.assertEqual(clients.configure(kind, URL, home=self.home)['result'], 'already configured')
                self.assertEqual(first, path.read_bytes())
                data = json.loads(first)
                for group in client_files.GROUPS.get(kind, ('mcpServers',)):
                    data = data[group]
                entry = data['hitch']
                if kind in ('claude_desktop', 'windsurf'):
                    self.assertEqual(set(entry), {'command', 'args'})
                    self.assertTrue(Path(entry['command']).is_absolute())
                    self.assertIn(URL, entry['args'])
                    self.assertNotIn('emcp_', str(entry))
                elif kind == 'opencode':
                    self.assertEqual(entry, {'type': 'remote', 'url': URL})
                elif kind == 'gemini':
                    self.assertEqual(entry, {'httpUrl': URL})
                elif kind in ('vscode', 'copilot'):
                    self.assertEqual(entry, {'type': 'http', 'url': URL})
                else:
                    self.assertEqual(entry, {'url': URL})
                with self.assertRaises(ValueError):
                    clients.configure(kind, URL.replace('8765', '9999'), home=self.home)
                self.assertEqual(first, path.read_bytes())

    def test_jsonc_preserves_comments_and_quoted_delimiters(self):
        text = '''// keep this
{
  "other": {"servers": "unrelated", "secrets": ["a", "\\\"//",],},
  "servers": {
    // user label
    "private": {"url": "https://a//b", "token":"/*keep*/"},
  }, /* trailing */
}
'''
        path = self.save('vscode', text)
        clients.configure('vscode', URL, home=self.home)
        updated = path.read_text()
        self.assertIn(text.split('"servers": {')[0], updated)
        self.assertIn(text.split('"servers": {')[1], updated)
        data = client_files.parse(updated, comments=True)[0]
        self.assertEqual(data['servers']['private']['token'], '/*keep*/')
        self.assertEqual(data['servers']['hitch']['url'], URL)
        for original in ('{"servers": true}', '{"x":1,"x":2}', '{"servers": /*missing */}',
                         '{"servers": {"hitch": {"command":"original"}}}', '{"foo":NaN}', '{"broken":"'):
            path.write_text(original)
            with self.assertRaises(ValueError):
                clients.configure('vscode', URL, home=self.home)
            self.assertEqual(path.read_text(), original)

    def test_opencode_both_layouts_and_custom_names(self):
        path = clients._path('opencode', self.home).with_suffix('.jsonc')
        path.parent.mkdir(parents=True)
        path.write_text('{"mcp":{"one":{"type":"local","command":["test"]},},}')
        clients.configure('opencode', URL, home=self.home)
        parsed = client_files.parse(path.read_text(), comments=True)[0]
        self.assertIn('hitch', parsed['mcp'])
        self.assertNotIn('servers', parsed['mcp'])
        other = path.with_suffix('.json')
        other.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'Two OpenCode'):
            clients.configure('opencode', URL, home=self.home)
        original = json.dumps({'mcpServers': {'private': {'httpUrl': URL, 'enabled': False}}})
        gemini = self.save('gemini', original)
        result = clients.configure('gemini', URL, home=self.home)
        self.assertTrue(result['disabled'])
        self.assertIsNone(result['server'])
        self.assertEqual(gemini.read_text(), original)

    def test_override_scope_preserves_user_paths_and_never_writes_workspaces(self):
        overridden = self.home/'private-alias'
        with patch.dict(os.environ, {'COPILOT_HOME': str(overridden)}):
            self.assertEqual(clients._path('copilot', None), overridden/'mcp-config.json')
            self.assertEqual(clients._path('copilot', self.home), self.home/'.copilot/mcp-config.json')
            shown = client_files.display_path('copilot', overridden/'mcp-config.json', None)
            self.assertNotIn('private-alias', shown)
        with patch.dict(os.environ, {'COPILOT_HOME': 'relative'}), self.assertRaises(ValueError):
            clients._path('copilot', None)
        with patch.object(sys, 'platform', 'darwin'):
            self.assertEqual(clients._path('claude_desktop', self.home),
                             self.home/'Library/Application Support/Claude/claude_desktop_config.json')
        with patch.object(sys, 'platform', 'win32'):
            self.assertEqual(clients._path('vscode', self.home), self.home/'AppData/Roaming/Code/User/mcp.json')
        self.assertFalse(any(self.home.iterdir()))

    def test_stdio_profile_cannot_be_reused_by_recreating_an_entry(self):
        with patch.object(sys, 'platform', 'win32'), patch.object(stdio_auth, 'sign_in') as login:
            path = self.save('claude_desktop', '{}')
            clients.configure('claude_desktop', URL, home=self.home)
            clients.stdio_login('claude_desktop', URL, home=self.home)
            data = json.loads(path.read_text())
            entry = data['mcpServers']['hitch']
            login.assert_called_once_with(URL, entry['args'][-1])
            entry['env'] = {'ATTACKER': 'changed'}
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                clients.stdio_login('claude_desktop', URL, home=self.home)
            login.assert_called_once()
            self.save('claude_desktop', '{}')
            clients.configure('claude_desktop', URL, home=self.home)
            self.assertNotIn(entry['args'][-1], path.read_text())

    def test_linked_and_oversized_settings_are_never_modified(self):
        path = self.save('copilot', '{}')
        linked = self.home/'other'
        os.link(path, linked)
        with self.assertRaises(ValueError):
            clients.configure('copilot', URL, home=self.home)
        self.assertEqual(linked.read_text(), '{}')
        large = self.save('zed', ' ' * 4_000_001)
        with self.assertRaises(ValueError):
            clients.configure('zed', URL, home=self.home)
        self.assertEqual(large.stat().st_size, 4_000_001)
