"""Test the saved, filtered MCP catalogue even when the upstream is offline."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cryptography.fernet import Fernet

from everythingmcp import mcp_content as content, registry, tool_sources
from everythingmcp.store import Store
from everythingmcp.tasks import Runtime


class ContentCatalog(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        store = self.store = Store(Path(directory) / 'items.sqlite', Fernet.generate_key())
        self.runtime = Runtime(store, 'http://127.0.0.1:8765')
        self.addCleanup(self.runtime.close)
        specs = [dict(tool_sources.descriptor(f'{kind}_{n}', 'Example item', {'type': 'object'}),
                      entry_type=kind, metadata=dict(name='project'))
                 for n, kind in enumerate(('resource', 'resource', 'prompt', 'resource'))]
        self.source = registry.install(store, 'source', 'Example server', dict(kind='http'),
                                       dict(kind='http', tools=specs))
        with store.db() as db:
            first, second, prompt, private = registry.catalog(db)[1]
        self.access = {first: 'allow', second: 'allow', prompt: 'ask'}
        self.private, self.prompt = private, prompt
        self.app = self.grant(self.access)

    def grant(self, access):
        data = self.store.create_grant('Test ' + registry.key(), [], [], access=dict(tools=access))
        return self.store.auth(data['token'])

    def call(self, method, app=None, **params):
        return content.dispatch(self.runtime, app or self.app, method, params)

    @patch('everythingmcp.tool_sources._mcp')
    def test_direct_methods_hide_review_only_and_unshared_items(self, transport):
        self.assertEqual(content.capabilities(self.runtime, self.app), {'tools': {}, 'resources': {}})
        self.assertEqual(self.call('resources/templates/list'), {'resourceTemplates': []})
        self.assertEqual(self.call('prompts/list'), {'prompts': []})
        self.assertEqual(len(self.call('resources/list')['resources']), 2)
        with self.assertRaises(content.ContentError):
            self.call('resources/read', uri='hitch://resource/' + self.private)
        with self.assertRaises(content.ContentError):
            self.call('prompts/get', name='prompt_2_' + self.prompt)
        with self.assertRaises(content.ContentError):
            self.call('resources/read', uri='file:///example')
        self.assertFalse(self.runtime.tasks(self.app))
        transport.assert_not_called()

    @patch.object(content, 'PAGE_SIZE', 1)
    def test_paging_is_bound_to_the_active_grant_and_item_set(self):
        result = self.call('resources/list')
        cursor = result['nextCursor']
        page = self.call('resources/list', cursor=cursor)
        self.assertNotEqual(page['resources'][0]['uri'], result['resources'][0]['uri'])
        self.assertNotIn('nextCursor', page)
        other = self.grant(self.access)
        for bad in ('', 'bogus', [], cursor):
            with self.assertRaises(content.ContentError):
                self.call('resources/list', other, cursor=bad)
        with self.assertRaises(content.ContentError):
            self.call('prompts/list', cursor=cursor)
        registry.set_access(self.store, self.app['id'], dict(tools={self.prompt: 'allow'}))
        with self.assertRaises(content.ContentError):
            self.call('resources/list', cursor=cursor)
        self.assertEqual(content.capabilities(self.runtime, self.app), {'tools': {}})
        self.store.revoke(other['id'])
        with self.assertRaises(content.ContentError):
            self.call('resources/list', other)
