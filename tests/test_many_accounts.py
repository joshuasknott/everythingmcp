"""Exercise three colliding identities per built-in connector with all provider I/O isolated."""
from contextlib import ExitStack
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet
import httpx

from everythingmcp import adapters, google_mcp, provider
from everythingmcp.store import Store
from http_fixture import LiveServer


HOSTS = {
    'gmail': 'gmailmcp.googleapis.com', 'gdrive': 'drivemcp.googleapis.com',
    'gcalendar': 'calendarmcp.googleapis.com', 'outlook': 'graph.microsoft.com',
    'onedrive': 'graph.microsoft.com', 'teams': 'graph.microsoft.com', 'github': 'api.github.com',
    'slack': 'slack.com', 'notion': 'api.notion.com', 'linear': 'api.linear.app',
    'gitlab': 'gitlab.com', 'stripe': 'api.stripe.com',
}
PERSONAS = ('work', 'university', 'personal')
NATIVE = {
    'gmail': 'same', 'gdrive': 'same', 'gcalendar': 'same', 'outlook': 'same',
    'github': 'shop/payments#17', 'onedrive': 'same!17', 'teams': '19:shared@thread/17',
    'slack': 'C01/1700000000.0001', 'notion': '01234567-1234-5678-1234-567812345678',
    'linear': 'same', 'gitlab': '21#17', 'stripe': 'in_shared',
}
WRITES = {'gmail': 'reply', 'outlook': 'reply', 'github': 'comment'}
GOOGLE_TOOLS = {
    'gmail': ('search_threads', 'get_message', 'send_message'),
    'gdrive': ('search_files', 'get_file_metadata', 'read_file_content'),
    'gcalendar': ('search_events', 'get_event'),
}


class Providers:
    """Produce records from the credential on the wire, independently of broker labels."""
    def __init__(self):
        self.tokens = {}
        self.lock = threading.Lock()
        self.calls = set()
        self.writes = []
        self.offline = set()

    def credential(self, service, person):
        prefix = {'stripe': 'rk_test_', 'linear': 'lin_api_'}.get(service, 'test_')
        key = prefix + 'fixture_' + service + '_' + person
        self.tokens[key] = (service, person)
        return key

    def authenticate(self, request):
        auth = request.headers['authorization']
        service, person = self.tokens[auth.removeprefix('Bearer ')]
        if request.url.scheme != 'https' or request.url.host != HOSTS[service]:
            raise AssertionError('Credential sent to the wrong fixture endpoint')
        if auth.startswith('Bearer ') != (service != 'linear'):
            raise AssertionError('Wrong authentication scheme')
        with self.lock:
            self.calls.add((service, person))
        return service, person

    def oidc(self, request, **_):
        if request.full_url != google_mcp.USERINFO_URL:
            raise AssertionError('Unexpected login endpoint')
        service, person = self.tokens[request.get_header('Authorization').removeprefix('Bearer ')]
        if service not in ('gmail', 'gcalendar', 'gdrive'):
            raise AssertionError('Unexpected OIDC account')
        return BytesIO(json.dumps({'email': person + '@example.test'}).encode())

    async def google(self, request):
        service, person = self.authenticate(request)
        if (service, person) in self.offline:
            return httpx.Response(503)
        body = json.loads(request.content)
        method = body['method']
        if method == 'notifications/initialized':
            return httpx.Response(202)
        if method == 'initialize':
            result = {'protocolVersion': body['params']['protocolVersion'], 'capabilities': {'tools': {}},
                      'serverInfo': {'name': 'isolated', 'version': '1'}}
        elif method == 'tools/list':
            result = {'tools': [{'name': name, 'inputSchema': {'type': 'object'}}
                                for name in GOOGLE_TOOLS[service]]}
        elif method == 'tools/call':
            args = body['params'].get('arguments', {})
            name = body['params']['name']
            label = 'checkout ' + person
            if service == 'gmail':
                message = {'id': 'same', 'subject': label, 'from': 'report@example.test',
                           'threadId': 'same-thread', 'plainTextBody': label, 'snippet': label}
                if name == 'send_message':
                    self.writes.append((service, person, args['replyToMessageId'], args['body']))
                    payload = {'id': 'synthetic'}
                else:
                    payload = {'search_threads': {'threads': [{'messages': [{'id': 'same'}]}]},
                               'get_message': message}[name]
            elif service == 'gdrive':
                file = {'id': 'same', 'name': label, 'contentSnippet': label}
                payload = {'search_files': {'files': [file]}, 'get_file_metadata': file,
                           'read_file_content': {'content': label}}[name]
            else:
                event = {'id': 'same', 'summary': label, 'description': label}
                payload = {'search_events': {'events': [event]}, 'get_event': event}[name]
            result = {'isError': False, 'content': [{'type': 'text', 'text': json.dumps(payload)}]}
        else:
            raise AssertionError('Unexpected MCP method')
        return httpx.Response(200, json={'jsonrpc': '2.0', 'id': body['id'], 'result': result})

    def rest(self, request):
        service, person = self.authenticate(request)
        if (service, person) in self.offline:
            return httpx.Response(503)
        path = request.url.path
        label = 'checkout ' + person
        native = NATIVE[service]
        if path == '/v1.0/me':
            data = {'id': person, 'userPrincipalName': person + '@example.test'}
        elif service == 'outlook':
            row = {'id': native, 'subject': label, 'body': {'content': label}, 'bodyPreview': label,
                   'replyTo': [], 'from': {'emailAddress': {'address': 'report@example.test'}}}
            if request.method == 'POST':
                if path != '/v1.0/me/messages/same/reply':
                    raise AssertionError('Wrong simulated Graph reply recipient')
                self.writes.append((service, person, native, json.loads(request.content)['comment']))
                data = {}
            else:
                data = {'/v1.0/me/messages': {'value': [row]}, '/v1.0/me/messages/same': row}[path]
        elif service == 'onedrive':
            row = {'id': native, 'name': label, 'description': label, 'parentReference': {'id': 'root'}}
            data = row if '/drive/items/' in path else {'value': [row]}
        elif service == 'teams':
            row = {'id': '17', 'messageType': 'message', 'body': {'content': label},
                   'from': {'user': {'displayName': person}}}
            data = {'/v1.0/me/chats': {'value': [{'id': '19:shared@thread'}]},
                    '/v1.0/me/chats/19:shared@thread/messages': {'value': [row]},
                    '/v1.0/chats/19:shared@thread/messages/17': row}[path]
        elif service == 'github':
            row = {'repository_url': 'https://api.github.com/repos/shop/payments', 'number': 17,
                   'title': label, 'body': label, 'html_url': 'https://github.com/shop/payments/issues/17'}
            if request.method == 'POST':
                if path != '/repos/shop/payments/issues/17/comments':
                    raise AssertionError('Wrong simulated issue comment target')
                self.writes.append((service, person, native, json.loads(request.content)['body']))
                data = {}
            else:
                data = {'/user': {'id': person, 'login': person},
                        '/search/issues': {'items': [row], 'total_count': 1},
                        '/repos/shop/payments/issues/17': row}[path]
        elif service == 'slack':
            row = {'channel': {'id': 'C01'}, 'ts': '1700000000.0001', 'text': label, 'user': person}
            data = {'ok': True, **{'/api/auth.test': {'team_id': 'shared', 'user_id': person},
                    '/api/search.messages': {'messages': {'matches': [row]}},
                    '/api/conversations.history': {'messages': [row]}}[path]}
        elif service == 'notion':
            row = {'id': native, 'properties': {'Title': {'type': 'title', 'title': [{'plain_text': label}]}}}
            block = {'type': 'paragraph', 'paragraph': {'rich_text': [{'plain_text': label}]}}
            data = {'/v1/users/me': {'id': person}, '/v1/search': {'results': [row]},
                    '/v1/pages/' + native: row, '/v1/blocks/' + native + '/children': {'results': [block]}}[path]
        elif service == 'linear':
            query = json.loads(request.content)['query']
            row = {'id': native, 'identifier': 'SHOP-17', 'title': label, 'description': label,
                   'updatedAt': '2026-12-14', 'url': 'https://linear.example.test/SHOP-17'}
            if 'viewer' in query:
                data = {'data': {'viewer': {'id': person, 'name': person}}}
            elif 'issues(' in query:
                data = {'data': {'issues': {'nodes': [row], 'pageInfo': {'hasNextPage': False}}}}
            else:
                data = {'data': {'issue': row}}
        elif service == 'gitlab':
            row = {'project_id': 21, 'iid': 17, 'title': label, 'description': label,
                   'web_url': 'https://gitlab.com/shop/payments/-/issues/17'}
            data = {'/api/v4/user': {'id': person, 'username': person}, '/api/v4/issues': [row],
                    '/api/v4/projects/21/issues/17': row}[path]
        elif service == 'stripe':
            row = {'id': native, 'amount_due': 701 + PERSONAS.index(person), 'currency': 'gbp',
                   'number': label, 'created': 1700000000, 'status': 'open'}
            data = {'/v1/account': {'id': 'acct_' + person}, '/v1/invoices': {'data': [row]},
                    '/v1/invoices/' + native: row}[path]
        else:
            raise AssertionError('Missing HTTP fixture')
        return httpx.Response(200, stream=httpx.ByteStream(json.dumps(data).encode()))


class ManyAccountsTests(unittest.TestCase):
    def setUp(self):
        self.assertEqual(set(HOSTS), set(adapters.ADAPTERS))
        self.assertEqual(set(HOSTS), set(NATIVE))
        stack = self.enterContext(ExitStack())
        tmp = Path(stack.enter_context(TemporaryDirectory()))
        self.providers = Providers()
        stack.enter_context(patch.object(provider, '_transport', httpx.MockTransport(self.providers.rest)))
        stack.enter_context(patch.object(google_mcp.urllib.request, 'build_opener')).return_value.open = self.providers.oidc
        stack.enter_context(patch.object(httpx, 'AsyncHTTPTransport',
                                         side_effect=lambda **_: httpx.MockTransport(self.providers.google)))
        self.store = Store(str(tmp / 'test.sqlite'), Fernet.generate_key(), live_writes=True)
        self.ids = {}
        for service in HOSTS:
            for person in PERSONAS:
                token = self.providers.credential(service, person)
                # The display labels and native IDs deliberately collide across each provider.
                self.ids[service, person] = self.store.connect(service, 'Shared', token, write=service in WRITES)
        self.providers.calls.clear()
        self.both = self.store.create_grant('First', self.scope('work', 'university'),
                                            ['search', 'read', 'comment', 'reply'])
        self.less = self.store.create_grant('Second', self.scope('university'), ['search', 'read'])
        self.server = LiveServer(self.store, 'synthetic-owner')
        stack.callback(self.server.close)
        self.client = stack.enter_context(httpx.Client(base_url=self.server.base, trust_env=False, timeout=20))

    def scope(self, *people):
        return [account for (_, person), account in self.ids.items() if person in people]

    def rpc(self, grant, operation, *, denied=False, **args):
        res = self.client.post('/mcp', headers={'Authorization': 'Bearer ' + grant['token']}, json={
            'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': operation, 'arguments': args},
        })
        self.assertEqual(res.status_code, 200)
        result = res.json()['result']
        self.assertEqual(result['isError'], denied, operation)
        text = result['content'][0]['text']
        self.assertFalse(any(token in text for token in self.providers.tokens))
        self.assertNotIn('personal', text)
        if grant is self.less:
            self.assertNotIn('work', text)
        if not denied:
            return json.loads(text)

    def check_batch(self, result, people):
        self.assertEqual({s['account_id'] for s in result['accounts'] if s['status'] == 'ok'}, set(self.scope(*people)))
        by_id = {i['account_id']: i for i in result['items']}
        self.assertEqual(set(by_id), set(self.scope(*people)))
        self.assertEqual(len(by_id), len(result['items']))
        for service in HOSTS:
            for person in people:
                row = by_id[self.ids[service, person]]
                self.assertEqual(row['provider'], service)
                self.assertEqual(row['native_id'], NATIVE[service])
                self.assertIn(person, row['account_identity'])
                self.assertIn(person, ' '.join([row['title'], row.get('sender') or '']))

    def test_every_connector_filters_both_before_and_after_provider_calls(self):
        self.assertEqual(len(self.store.accounts()), 36)
        self.assertEqual({i['id'] for i in self.rpc(self.both, 'accounts')}, set(self.scope('work', 'university')))
        self.check_batch(self.rpc(self.both, 'search', query='checkout'), ('work', 'university'))
        self.assertEqual(self.providers.calls, {(s, p) for s in HOSTS for p in ('work', 'university')})
        self.providers.calls.clear()
        self.check_batch(self.rpc(self.both, 'search', query='checkout', accounts=self.scope('work')), ('work',))
        self.assertEqual(self.providers.calls, {(s, 'work') for s in HOSTS})
        self.providers.calls.clear()
        self.check_batch(self.rpc(self.less, 'search', query='checkout'), ('university',))
        self.assertEqual(self.providers.calls, {(s, 'university') for s in HOSTS})
        for service, native in NATIVE.items():
            with self.subTest(service=service):
                for person, grant in [('work', self.both), ('university', self.less)]:
                    account = self.ids[service, person]
                    row = self.rpc(grant, 'read', account_id=account, native_id=native)
                    self.assertEqual(row['account_id'], account)
                    self.assertIn(person, row['account_identity'])
                    marker = str(701 + PERSONAS.index(person)) if service == 'stripe' else 'checkout ' + person
                    self.assertIn(marker, row['summary'])
                self.providers.calls.clear()
                self.rpc(self.less, 'read', account_id=self.ids[service, 'work'], native_id=native, denied=True)
                self.rpc(self.both, 'read', account_id=self.ids[service, 'personal'], native_id=native, denied=True)
                self.rpc(self.less, 'search', accounts=[self.ids[service, 'work']], query='checkout', denied=True)
                self.assertEqual(self.providers.calls, set())

    def test_one_offline_identity_per_provider_and_recovery(self):
        self.providers.offline = {(s, 'work') for s in HOSTS}
        partial = self.rpc(self.both, 'search', query='checkout')
        self.check_batch(partial, ('university',))
        self.assertEqual({a['account_id'] for a in partial['accounts'] if a['status'] == 'unavailable'},
                         set(self.scope('work')))
        self.providers.offline.clear()
        self.store.revoke(self.less['id'])
        self.check_batch(self.rpc(self.both, 'search', query='checkout'), ('work', 'university'))

    def test_reconnect_requires_a_fresh_grant_and_preserves_other_identities(self):
        self.store.save_profile('Saved', self.scope('work', 'university'), ['search', 'read'])
        for service in HOSTS:
            with self.subTest(service=service):
                token = self.providers.credential(service, 'work')
                with self.assertRaisesRegex(ValueError, 'already connected'):
                    self.store.connect(service, 'Renamed', token)
                original = self.ids[service, 'work']
                self.store.disconnect(original)
                replacement = self.store.connect(service, 'Shared', token)
                self.assertNotEqual(original, replacement)
                self.rpc(self.both, 'read', account_id=replacement, native_id=NATIVE[service], denied=True)
        self.assertEqual(len(self.store.accounts()), 36)
        self.assertEqual(set(self.store.profiles()[0]['accounts']), set(self.scope('university')))
        self.providers.calls.clear()
        for grant in [self.both, self.less]:
            self.check_batch(self.rpc(grant, 'search', query='checkout'), ('university',))
        self.assertEqual(self.providers.calls, {(s, 'university') for s in HOSTS})

    def test_owner_review_dispatches_to_original_fixture_identity(self):
        checked = []
        for service, action in WRITES.items():
            for person in ['work', 'university']:
                account = self.ids[service, person]
                draft = dict(account_id=account, native_id=NATIVE[service], action=action, body='Reply for ' + person)
                self.rpc(self.less, 'propose_action', **draft, denied=True)
                proposal = self.rpc(self.both, 'propose_action', **draft)
                self.assertIn(person, proposal['from_identity'])
                self.assertEqual(self.providers.writes, checked)
                self.assertEqual(self.store.approve(proposal['proposal_id'])['status'], 'sent')
                checked.append((service, person, NATIVE[service], draft['body']))
                self.assertEqual(self.providers.writes, checked)
                self.assertEqual(self.rpc(self.both, 'action_status', proposal_id=proposal['proposal_id'])['state'],
                                 'sent')
        self.assertFalse(any(person == 'personal' for _, person in self.providers.calls))
