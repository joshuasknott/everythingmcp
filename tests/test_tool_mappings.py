"""Mapped accounts exercise the real Store, owner manager and tool dispatchers."""
import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import tempfile
import threading
from urllib.parse import parse_qs, urlsplit
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet

from everythingmcp import management, registry, requests, tool_sources
from everythingmcp.adapters import ProviderError
from everythingmcp.store import Denied, Store
from everythingmcp.tasks import Runtime


SPEC = """openapi: 3.1.0
info: {title: Support, version: '1'}
paths:
  /tickets:
    get:
      operationId: search
      parameters:
        - {name: q, in: query, required: true, schema: {type: string}}
        - {name: page, in: query, schema: {type: integer}}
        - {name: limit, in: query, schema: {type: integer, minimum: 1}}
    post:
      operationId: send
  /tickets/{id}:
    get:
      operationId: read
      parameters:
        - {name: id, in: path, required: true, schema: {type: integer}}
"""
SECRET = 'synthetic-ticket-token'
ITEM = dict(id=42, title='Checkout failed', body='Test report', nested=dict(sender='Ada'),
            href='https://support.example/tickets/42', secret_field='unmapped private text')


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urlsplit(self.path)
        args = parse_qs(parsed.query)
        self.server.calls.append((parsed.path, args, self.headers.get('Authorization')))
        if parsed.path == '/tickets':
            data = dict(response=dict(items=[self.server.item]), next=2 if 'page' not in args else None)
        elif parsed.path.startswith('/tickets/'):
            data = {'entry':self.server.item}
        else:
            self.send_error(404)
            return
        if self.server.before_return:
            self.server.before_return()
        raw = json.dumps(data).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass


def api_source(runtime, url):
    def owner(operation, **values):
        return management.manage(runtime, operation, dict(confirm=True, **values), 'owner-token')
    report = owner('api_review', document=SPEC)
    source = owner('api_install', document=SPEC, label='Support API', digest=report['digest'],
                   base=url, selected=['search', 'read', 'send'], auth=dict(type='bearer', token=SECRET))['id']
    with runtime.store.db() as db:
        tools = {tool['name']: tool['id'] for tool in registry.catalog(db)[1].values() if tool['source_id'] == source}
    return source, tools


class MappingTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.store = Store(Path(directory) / 'mapped.sqlite', Fernet.generate_key(), live_writes=True)
        self.runtime = Runtime(self.store, 'http://127.0.0.1:8765')
        self.addCleanup(self.runtime.close)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.calls = []
        self.server.item = dict(ITEM)
        self.server.before_return = None
        thread = threading.Thread(target=self.server.serve_forever, kwargs=dict(poll_interval=.05), daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.source, self.tools = api_source(self.runtime, 'http://127.0.0.1:' + str(self.server.server_port))
        fields = dict(native_id='id', title='title', url='href', summary='body', sender='nested.sender')
        self.settings = dict(confirm=True, label='Support', identity='QA desk', source=self.source,
            search=dict(tool=self.tools['search'], argument='q', items='response.items', fields=fields,
                        cursor_arg='page', cursor_path='next', fixed={'limit': 5}),
            read=dict(tool=self.tools['read'], argument='id', items='entry', fields=fields))

    def add(self, settings=None):
        self.account = management.manage(self.runtime, 'add_mapping', settings or self.settings, 'owner-token')['id']
        return self.account

    def grant(self, *, account=True, permissions=('search', 'read'), search='allow', read='allow'):
        tools = {self.tools[k]:v for k, v in [('search', search), ('read', read)] if v is not None}
        data = self.store.create_grant('Client ' + registry.key(), [self.account] if account else [],
                                       list(permissions) if account else [], access=dict(tools=tools))
        return self.store.auth(data['token'])

    def test_credentials_cursor_projection_and_exact_source(self):
        self.add()
        self.assertEqual(self.store.diagnose(self.account)['status'], 'ok')
        self.assertFalse(self.server.calls)
        app = self.grant()
        result = self.store.search(app, 'checkout')
        self.assertEqual(result['accounts'][0]['status'], 'ok', result)
        item, = result['items']
        self.assertEqual(item['account_id'], self.account)
        self.assertEqual(item['account_identity'], 'QA desk')
        self.assertEqual(item['summary'], ITEM['body'])
        self.assertEqual(item['url'], ITEM['href'])
        self.assertEqual(item['sender'], 'Ada')
        self.assertEqual(item['native_id'], '42')
        cursor = result['accounts'][0]['cursor']
        self.assertTrue(cursor)
        self.assertNotEqual(cursor, '2')
        self.assertFalse(self.store.search(self.grant(), 'checkout', cursors={self.account:cursor})['items'])
        self.assertFalse(self.store.search(app, 'wrong', cursors={self.account:cursor})['items'])
        next_page = self.store.search(app, 'checkout', cursors={self.account:cursor})
        self.assertIsNone(next_page['accounts'][0]['cursor'])
        self.assertEqual(self.server.calls[:2], [('/tickets', {'q':['checkout'], 'limit':['5']}, 'Bearer '+SECRET),
            ('/tickets', {'q':['checkout'], 'limit':['5'], 'page':['2']}, 'Bearer '+SECRET)])
        read = self.store.read(app, self.account, '42')
        self.assertEqual(read['summary'], ITEM['body'])
        self.assertEqual(self.server.calls[-1], ('/tickets/42', {}, 'Bearer ' + SECRET))
        for private in ('unmapped private text', SECRET, 'secret_field'):
            self.assertNotIn(private, str([read, result, requests.discover(self.store, app)]))
        self.server.item['id'] = 43
        with self.assertRaises(Denied):
            self.store.read(app, self.account, '42')
        with self.assertRaises(Denied):
            self.store.propose(app, self.account, '42', 'reply', 'blocked')

    def test_both_grants_and_search_only_privacy(self):
        prior = self.grant(account=False)
        self.add()
        self.assertFalse(requests.discover(self.store, prior)['accounts'])
        with self.assertRaises(Denied):
            self.store.read(prior, self.account, '42')
        for search, read in (('ask', 'ask'), (None, None)):
            app = self.grant(search=search, read=read)
            self.assertFalse(self.store.accounts(app)[0]['allowed_operations'])
            self.assertFalse(self.store.search(app, 'checkout')['items'])
            with self.assertRaises(Denied):
                self.store.read(app, self.account, '42')
        self.assertFalse(self.server.calls)
        for app in (self.grant(permissions=('search',)), self.grant(read='ask'), self.grant(read=None)):
            result = self.store.search(app, 'checkout')
            self.assertTrue(result['items'])
            self.assertNotIn(ITEM['body'], str(result))
            self.assertNotIn(ITEM['href'], str(result))
            self.assertEqual(self.store.accounts(app)[0]['allowed_operations'], ['search'])
        read_only = self.grant(search='ask')
        self.assertFalse(self.store.search(read_only, 'checkout')['items'])
        self.assertEqual(self.store.read(read_only, self.account, '42')['title'], ITEM['title'])

    def test_mapping_without_read_disables_snippets_and_accepts_only_search(self):
        del self.settings['read']
        self.add()
        app = self.grant()
        self.assertEqual(self.store.accounts()[0]['capabilities'], ['search'])
        self.assertNotIn(ITEM['body'], str(self.store.search(app, 'checkout')))
        with self.assertRaises(Denied):
            self.store.read(app, self.account, '42')

    def test_no_writes_dynamic_selectors_unexpected_fields_or_other_sources(self):
        for change in (dict(tool=self.tools['send']), dict(items='$.items.*'),
                       dict(fields=dict(native_id='id', title='access_token')),
                       dict(cursor_arg='q'), dict(cursor_path=''),
                       dict(fixed={'limit':-1}), dict(fixed={'limit':SECRET}),
                       dict(fixed={'q':'overridden'}), dict(other='unexpected')):
            proposal = copy.deepcopy(self.settings)
            proposal['search'].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.add(proposal)
        for values in (dict(confirm=False), dict(source='other'), dict(identity='owner-token'),
                       dict(reply=dict(tool=self.tools['send']))):
            with self.assertRaises(ValueError):
                self.add(dict(self.settings, **values))
        self.assertFalse(self.store.accounts())
        self.assertFalse(self.server.calls)

    def test_withhold_raw_errors_bad_links_and_credentials(self):
        self.add()
        app = self.grant()
        self.server.item['href'] = 'https://public.example/ticket?token=private'
        self.assertNotIn('url', self.store.read(app, self.account, '42'))
        self.server.item['body'] = SECRET
        with self.assertRaises(ProviderError) as raised:
            self.store.read(app, self.account, '42')
        self.assertNotIn(SECRET, str(raised.exception))
        self.server.item = dict(title='private-error', unexpected='private-raw')
        result = self.store.search(app, 'checkout')
        self.assertFalse(result['items'])
        self.assertNotIn('private-', str(result))

    def test_access_rechecked_before_dispatch_and_after_reply(self):
        self.add()
        app = self.grant()
        def revoke():
            registry.set_access(self.store, app['id'], dict(tools={self.tools['search']: 'ask'}))
        original = tool_sources.invoke

        def before_dispatch(*args, **kwargs):
            revoke()
            return original(*args, **kwargs)
        with patch('everythingmcp.mappings.tool_sources.invoke', side_effect=before_dispatch):
            self.assertFalse(self.store.search(app, 'checkout')['items'])
        self.assertFalse(self.server.calls)
        app = self.grant()
        self.server.before_return = revoke
        self.assertFalse(self.store.search(app, 'checkout')['items'])
        self.assertEqual(len(self.server.calls), 1)
        self.assertFalse(self.store.search(app, 'checkout')['items'])
        self.assertEqual(len(self.server.calls), 1)

    def test_changed_credentials_or_removed_source_disable_existing_mapping(self):
        self.add()
        app = self.grant()
        with self.store.db() as db:
            config = registry.profile(self.store, db, self.source)
            replacement = registry.seal(self.store, self.source, dict(config, token='replacement-token'))
            db.execute('UPDATE hitch_connections SET config=? WHERE id=?', (replacement, self.source))
        self.assertFalse(self.store.search(app, 'checkout')['items'])
        self.assertEqual(self.store.diagnose(self.account)['status'], 'unavailable')
        registry.remove(self.store, self.source, 'source')
        self.assertFalse(self.store.accounts()[0]['capabilities'])
        with self.assertRaises(Denied):
            self.store.read(app, self.account, '42')
        self.assertFalse(self.server.calls)

    def test_actual_stdio_mcp_json_and_structured_content(self):
        path = Path(__file__).parent / 'fixtures' / 'mapped_tool.py'
        source = management.manage(self.runtime, 'add_source', dict(confirm=True, label='Test MCP',
                        config=dict(kind='stdio', command=sys.executable, args=[str(path.absolute())])), 'owner-token')
        self.tools = {t['name']: t['id'] for t in source['tools']}
        self.assertEqual({t['name'] for t in source['tools'] if t.get('read_only')}, {'search', 'read'})
        fields = dict(native_id='id', title='title', summary='body')
        data = dict(label='Desk', identity='Work', source=source['id'], confirm=True,
                    search=dict(tool=self.tools['search'], argument='q', items='entries', fields=fields),
                    read=dict(tool=self.tools['read'], argument='id', items='$', fields=fields))
        with self.assertRaises(ValueError):
            self.add(dict(data, search=dict(data['search'], tool=self.tools['post'])))
        self.add(data)
        app = self.grant()
        rows = self.store.search(app, 'checkout')
        self.assertEqual(rows['items'][0]['native_id'], 's-42', rows)
        self.assertNotIn('unmapped private text', str(rows))
        item = self.store.read(app, self.account, 's-42')
        self.assertEqual(item['summary'], 'Test report')
        self.assertNotIn('unmapped private text', str(item))
