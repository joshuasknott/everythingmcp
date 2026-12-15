"""No host profiles, programs, network or OS credentials are used in discovery."""
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from everythingmcp import client_transfer, clients

OWNER = 'synthetic-owner-value'
BASE = 'http://127.0.0.1:8765'


class ReviewedImport(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.runtime = SimpleNamespace(enabled=True, store=SimpleNamespace(demo=False), origin=BASE)

    def transfer(self, action='scan', **options):
        return client_transfer.manage(self.runtime, dict(action=action, confirm=True, **options), OWNER,
                                      home=self.home)

    def fixture(self, client, content):
        path = clients._path(client, self.home)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def test_discovery_and_review_are_nonexecuting_and_redacted(self):
        script = str(self.home/'server.py')
        entries = {
            'private-alias': {'url': 'https://tools.example.org/mcp', 'headers': {'Authorization': 'secret-value'}},
            'private-shell': {'command': sys.executable, 'args': [script], 'env': {'SECRET_NAME':'secret-value'},
                              'cwd': 'private-folder', 'enabled_tools': ['private-tool']},
            'private-arg': {'command': sys.executable, 'args': ['--key', 'secret-value']},
            'private-url': {'url': 'https://example.org/key/secret-value?query=secret'},
            'private-user': {'url': 'https://person:secret-value@example.org/mcp'},
            'disabled': {'url': 'https://example.org/mcp', 'disabled': True},
            'unsupported': {'type': 'sse', 'url': 'https://example.org/sse'},
            'renamed-broker': {'url': BASE + '/mcp'},
            'hitch': {'command': 'hitch'},
        }
        original = self.fixture('claude', json.dumps({'mcpServers':entries, 'login':'secret-value'}))
        before = original.read_bytes()
        with patch('subprocess.Popen') as launch, patch('socket.create_connection') as connect:
            result = self.transfer()
            self.assertEqual(len(result['entries']), 7)
            for hidden in ('private-', 'secret-value', 'SECRET_NAME', 'example.org', script, sys.executable):
                self.assertNotIn(hidden, str(result))
            drafts = [self.transfer('review', id=entry['id']) for entry in result['entries'] if entry['id']]
            self.assertEqual(len(drafts), 5)
            self.assertEqual(drafts[0]['initial'], {'url': 'https://tools.example.org/mcp'})
            self.assertEqual(drafts[1]['initial'], {'command':sys.executable, 'args':[script]})
            self.assertEqual([d['initial'] for d in drafts[2:]], [{}, {}, {}])
            self.assertIn('tool filters', drafts[1]['omitted'])
            self.assertNotIn('secret-value', str((drafts, self.runtime._client_drafts)))
            self.assertNotIn('SECRET_NAME', str((drafts, self.runtime._client_drafts)))
            self.assertEqual(original.read_bytes(), before)
            connect.assert_not_called()
            launch.assert_not_called()

    def test_config_changes_expiry_and_unclear_files(self):
        path = self.fixture('vscode', '{"servers":{"a":{"url":"https://a.test/mcp"}},}')
        self.fixture('claude', '{"broken": "secret-value"')
        self.fixture('codex', '[mcp_servers.private]\nurl="https://a.test/mcp"\nhttp_headers={secret="value"}')
        result = self.transfer()
        self.assertEqual(result['skipped'], 1)
        self.assertEqual(len(result['entries']), 2)
        by_app = {entry['source']:entry['id'] for entry in result['entries']}
        path.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.transfer('review', id=by_app['VS Code · Local'])
        with patch('time.monotonic', return_value=10**15), self.assertRaisesRegex(ValueError, 'expired'):
            self.transfer('review', id=by_app['Codex CLI'])
        with self.assertRaises(ValueError):
            self.transfer('review', id=str(path))

    def test_paste_all_formats_and_reject_ambiguous_input(self):
        for content in (
            '{"servers":{"item":{"url":"https://a.test/mcp",},},}',
            '// user\n{"mcpServers":{"item":{"serverUrl":"https://a.test/mcp"}}}',
            '{"mcpServers":{"item":{"httpUrl":"https://a.test/mcp"}}}',
            '{"context_servers":{"item":{"url":"https://a.test/mcp"}}}',
            '{"mcp":{"servers":{"item":{"type":"remote","url":"https://a.test/mcp"}}}}',
            '{"mcp":{"item":{"type":"remote","url":"https://a.test/mcp"}}}',
            '[mcp_servers.item]\nurl="https://a.test/mcp"',
            '{"url":"https://a.test/mcp"}',
            '{"label":"untrusted","config":{"kind":"http","url":"https://a.test/mcp"}}',
        ):
            with self.subTest(content=content):
                entry, = self.transfer('paste', content=content)['entries']
                self.assertNotIn('a.test', str(entry))
                draft = self.transfer('review', id=entry['id'])
                self.assertEqual(draft['initial'], dict(url='https://a.test/mcp'))
        for content in ('broken-secret', '{bad', '{"a":1,"a":2}', '[]', 'x'*250001, None):
            with self.assertRaisesRegex(ValueError, 'JSONC') as error:
                self.transfer('paste', content=content)
            self.assertNotIn('broken-secret', str(error.exception))
        self.assertFalse(any(self.home.iterdir()))

    def test_skills_plugins_and_agents_are_explicit_selections_only(self):
        skill = self.home/'.agents/skills/test-package/SKILL.md'
        skill.parent.mkdir(parents=True)
        skill.write_text('never read this')
        bundle = self.home/'Downloads/sample.mcpb'
        bundle.parent.mkdir()
        bundle.write_text('not extracted')
        binary = self.home/'.local/bin'/('devin.exe' if os.name == 'nt' else 'devin')
        binary.parent.mkdir(parents=True)
        binary.write_text('not launched')
        with patch.object(Path, 'read_bytes') as read, patch('subprocess.Popen') as launch:
            result = self.transfer()
            read.assert_not_called()
            launch.assert_not_called()
        self.assertNotIn(str(self.home), str(result))
        self.assertNotIn('test-package', str(result))
        records = {entry['kind']:entry['id'] for entry in result['entries']}
        self.assertEqual(set(records), {'skill','bundle','agent'})
        self.assertEqual(self.transfer('review', id=records['skill']), dict(kind='skill', path=str(skill)))
        self.assertEqual(self.transfer('review', id=records['agent'])['initial']['command'], str(binary))
        bundle.write_text('changed extension')
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.transfer('review', id=records['bundle'])

    def test_unsafe_linked_file_inaccessible_and_direct_path_ignored(self):
        linked = self.fixture('claude', '{"mcpServers":{"a":{"url":"https://a.test/mcp"}}}')
        os.link(linked, self.home/'outside.json')
        result = self.transfer(path=str(self.home/'outside.json'))
        self.assertFalse(result['entries'])
        self.assertEqual(result['skipped'], 1)
        for attr, value in [('enabled',False), ('origin','https://public.example.org')]:
            with patch.object(self.runtime, attr, value), self.assertRaises(ValueError):
                self.transfer()
        with patch.object(self.runtime.store, 'demo', True), self.assertRaises(ValueError):
            self.transfer()
        with self.assertRaises(ValueError):
            client_transfer.manage(self.runtime, dict(action='scan'), OWNER, home=self.home)
