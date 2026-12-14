"""Tests for Google Workspace MCP bridge and Gmail / Drive / Calendar adapters."""
import json
import os
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import uvicorn
from cryptography.fernet import Fernet
from starlette.applications import Starlette
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from everythingmcp import adapters, google_mcp
from everythingmcp.oauth import OAuth, scopes
from everythingmcp.store import Store


class FakeGoogleMCPServer:
    """Minimal Streamable HTTP MCP server for verifying google_mcp.call_google_mcp."""

    def __init__(self, handler):
        self.handler = handler
        self.seen_auth = []
        self.initializations = 0

        async def mcp_route(request):
            self.seen_auth.append(request.headers.get('authorization', ''))
            body = await request.json()
            method = body.get('method')
            ident = body.get('id')
            if method == 'initialize':
                self.initializations += 1
                return JSONResponse({
                    'jsonrpc': '2.0',
                    'id': ident,
                    'result': {
                        'protocolVersion': body['params']['protocolVersion'],
                        'capabilities': {'tools': {}},
                        'serverInfo': {'name': 'fake-google-mcp', 'version': '1.0'},
                    },
                })
            if method == 'notifications/initialized':
                return Response(status_code=202)
            if method == 'tools/list':
                return JSONResponse({
                    'jsonrpc': '2.0',
                    'id': ident,
                    'result': {'tools': [
                        {'name': 'search_threads', 'inputSchema': {'type': 'object'}},
                        {'name': 'get_message', 'inputSchema': {'type': 'object'}},
                        {'name': 'get_thread', 'inputSchema': {'type': 'object'}},
                        {'name': 'send_message', 'inputSchema': {'type': 'object'}},
                        {'name': 'whoami', 'inputSchema': {'type': 'object'}},
                        {'name': 'find_notes', 'inputSchema': {'type': 'object'}},
                        {'name': 'read_note', 'inputSchema': {'type': 'object'}},
                    ]},
                })
            if method == 'tools/call':
                name = body['params']['name']
                args = body['params'].get('arguments', {})
                is_err, payload = self.handler(name, args)
                return JSONResponse({
                    'jsonrpc': '2.0',
                    'id': ident,
                    'result': {
                        'content': [{'type': 'text', 'text': json.dumps(payload)}],
                        'isError': is_err,
                    },
                })
            return JSONResponse({'jsonrpc': '2.0', 'id': ident, 'error': {'code': -32601, 'message': 'Not found'}}, 404)

        self.socket = socket.socket()
        self.socket.bind(('127.0.0.1', 0))
        self.url = f'http://127.0.0.1:{self.socket.getsockname()[1]}/mcp/v1'
        app = Starlette(routes=[Route('/mcp/v1', mcp_route, methods=['POST'])])
        self.server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level='error'))
        self.thread = threading.Thread(target=self.server.run, kwargs={'sockets': [self.socket]}, daemon=True)
        self.thread.start()
        deadline = time.monotonic() + 5
        while not self.server.started and time.monotonic() < deadline:
            time.sleep(0.02)

    def close(self):
        self.server.should_exit = True
        self.thread.join(5)
        self.socket.close()


class GoogleMCPTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_oauth_scopes_for_google_services(self):
        store = Store(str(self.root / 'g.sqlite'), Fernet.generate_key(), demo=False, live_writes=False)
        oauth = OAuth(store, 'http://127.0.0.1:8765')
        with patch.dict(os.environ, {'EMCP_GOOGLE_CLIENT_ID': 'gid', 'EMCP_GOOGLE_CLIENT_SECRET': 'gsec'}):
            for prov, expected_scope in [
                ('gmail', 'openid email https://www.googleapis.com/auth/gmail.readonly'),
                ('gdrive', 'openid email https://www.googleapis.com/auth/drive.readonly'),
                ('gcalendar', 'openid email https://www.googleapis.com/auth/calendar.events.readonly'),
            ]:
                url = oauth.start(prov, prov.upper(), write=False)
                q = parse_qs(urlsplit(url).query)
                self.assertEqual(q['scope'], [expected_scope])
                self.assertEqual(q['access_type'], ['offline'])

        self.assertEqual(scopes('gdrive', {'scope': 'openid email https://www.googleapis.com/auth/drive.readonly'}, ['https://www.googleapis.com/auth/drive.readonly']), ['search', 'read'])
        self.assertEqual(scopes('gcalendar', {'scope': 'openid email https://www.googleapis.com/auth/calendar.events.readonly'}, ['https://www.googleapis.com/auth/calendar.events.readonly']), ['search', 'read'])
        with self.assertRaises(adapters.ProviderError):
            scopes('gdrive', {'scope': 'openid email'}, ['https://www.googleapis.com/auth/drive.readonly'])

    def test_streamable_http_bridge_and_gmail_mcp_adapter(self):
        calls = []

        def handler(name, args):
            calls.append((name, args))
            if name == 'search_threads':
                return False, {
                    'threads': [{
                        'id': 'th-1',
                        'messages': [{
                            'id': 'msg-1',
                            'threadId': 'th-1',
                            'internalDate': '1764840000000',
                            'snippet': 'Hello from MCP',
                            'payload': {
                                'headers': [
                                    {'name': 'Subject', 'value': 'Workspace MCP Test'},
                                    {'name': 'From', 'value': 'Alice <alice@example.test>'},
                                    {'name': 'Reply-To', 'value': 'reply-here@example.test'},
                                    {'name': 'Message-ID', 'value': '<m1@example.test>'},
                                ]
                            },
                        }],
                    }],
                    'nextPageToken': 'tok-2',
                }
            if name == 'get_message':
                return False, {
                    'id': args['id'],
                    'threadId': 'th-1',
                    'internalDate': '1764840000000',
                    'plainTextBody': 'Full plain body',
                    'payload': {
                        'headers': [
                            {'name': 'Subject', 'value': 'Workspace MCP Test'},
                            {'name': 'From', 'value': 'Alice <alice@example.test>'},
                            {'name': 'Reply-To', 'value': 'reply-here@example.test'},
                            {'name': 'Message-ID', 'value': '<m1@example.test>'},
                        ]
                    },
                }
            if name == 'send_message':
                return False, {'id': 'sent-1'}
            return True, {'error': 'unknown tool'}

        srv = FakeGoogleMCPServer(handler)
        try:
            gmail = adapters.Gmail()
            with patch.object(gmail, 'endpoint', srv.url):
                items, nxt = gmail.search('gtok-1', 'roadmap', None)
                self.assertEqual(nxt, 'tok-2')
                self.assertEqual(items[0]['native_id'], 'msg-1')
                self.assertEqual(items[0]['reply_to'], 'reply-here@example.test')
                self.assertEqual(items[0]['sender'], 'Alice <alice@example.test>')

                read_item = gmail.read('gtok-1', 'msg-1')
                self.assertEqual(read_item['summary'], 'Full plain body')

                gmail.action('gtok-1', 'msg-1', 'reply', 'Sounds good')
                send_call = next(a for n, a in calls if n == 'send_message')
                self.assertEqual(send_call['to'], ['reply-here@example.test'])
                self.assertEqual(send_call['replyToMessageId'], 'msg-1')
                self.assertEqual(send_call['replyThreadId'], 'th-1')
                self.assertTrue(all(h == 'Bearer gtok-1' for h in srv.seen_auth))
        finally:
            srv.close()

    def test_multi_item_fetch_shares_one_session_per_account_only(self):
        def handler(name, args):
            if name == 'search_threads':
                return False, {'threads': [{'messages':[{'id': '1'}]}, {'id':'2'}, {'messages':[{'id':'3'}]}]}
            if name == 'get_message':
                return False, {'message':{'id':args['id'], 'subject':'From message'}}
            return False, {'thread':{'messages':[{'id':args['id'], 'subject':'From thread'}]}}
        srv = FakeGoogleMCPServer(handler)
        self.addCleanup(srv.close)
        gmail = adapters.Gmail()
        gmail.endpoint = srv.url
        for index, token in enumerate(['first','second'], 1):
            srv.seen_auth.clear()
            batch, _ = gmail.search(token, 'query', None)
            self.assertEqual([m['native_id'] for m in batch], ['1','2','3'])
            self.assertEqual(srv.initializations, index)
            self.assertEqual(set(srv.seen_auth), {'Bearer ' + token})

    def test_drive_and_calendar_mcp_adapters(self):
        drive = adapters.GoogleDrive()
        cal = adapters.GoogleCalendar()

        def fake_drive_call(endpoint, token, tool, args, *, followups=None):
            if tool == 'search_files':
                self.assertIn("O\\'Brien", args['query'])
                self.assertIn('trashed = false', args['query'])
                return {
                    'files': [{
                        'id': 'f-1',
                        'name': 'Q4 Plan',
                        'contentSnippet': 'Draft plan',
                        'modifiedTime': '2026-12-05T10:00:00Z',
                        'ownerName': 'maya@example.test',
                        'webViewLink': 'https://drive.google.com/file/d/f-1/view',
                    }],
                    'nextPageToken': 'drv-next',
                }
            if tool == 'get_file_metadata':
                meta = {'id': 'f-1', 'name': 'Q4 Plan', 'modifiedTime': '2026-12-05T10:00:00Z', 'ownerName': 'maya@example.test'}
                return meta, [fake_drive_call(endpoint, token, name, params) for name, params in followups(meta)]
            if tool == 'read_file_content':
                return {'content': 'Full document text'}
            raise AssertionError(tool)

        with patch('everythingmcp.google_mcp.call_google_mcp', side_effect=fake_drive_call):
            items, nxt = drive.search('tok', "O'Brien", None)
            self.assertEqual(nxt, 'drv-next')
            self.assertEqual(items[0]['kind'], 'file')
            self.assertEqual(items[0]['title'], 'Q4 Plan')
            full = drive.read('tok', 'f-1')
            self.assertEqual(full['summary'], 'Full document text')

        def fake_cal_call(endpoint, token, tool, args):
            if tool == 'search_events':
                return {
                    'events': [{
                        'id': 'ev-1',
                        'summary': 'Design Review',
                        'start': {'dateTime': '2026-12-07T14:00:00Z'},
                        'end': {'dateTime': '2026-12-07T15:00:00Z'},
                        'location': 'Meet',
                        'organizer': {'email': 'lead@example.test'},
                        'htmlLink': 'https://calendar.google.com/event?eid=ev-1',
                    }]
                }
            if tool == 'list_events':
                return {'events': []}
            if tool == 'get_event':
                return {
                    'id': 'ev-1',
                    'summary': 'Design Review',
                    'start': {'dateTime': '2026-12-07T14:00:00Z'},
                    'end': {'dateTime': '2026-12-07T15:00:00Z'},
                    'description': 'Agenda attached',
                }
            raise AssertionError(tool)

        with patch('everythingmcp.google_mcp.call_google_mcp', side_effect=fake_cal_call):
            ev_items, _ = cal.search('tok', 'Design', None)
            self.assertEqual(ev_items[0]['kind'], 'event')
            self.assertEqual(ev_items[0]['sender'], 'lead@example.test')
            self.assertEqual(cal.search('tok', '', None)[0], [])
            ev_full = cal.read('tok', 'ev-1')
            self.assertIn('Agenda attached', ev_full['summary'])

    def test_google_mcp_self_mode_toggle(self):
        with patch.dict(os.environ, {'EMCP_GOOGLE_MCP_MODE': 'self'}):
            self.assertEqual(adapters._google_endpoint(adapters.Gmail.endpoint), 'https://gmailmcp.googleapis.com/mcp/v1self')
            self.assertEqual(adapters._google_endpoint(adapters.GoogleDrive.endpoint), 'https://drivemcp.googleapis.com/mcp/v1self')
            self.assertEqual(adapters._google_endpoint(adapters.GoogleCalendar.endpoint), 'https://calendarmcp.googleapis.com/mcp/v1self')
        with patch.dict(os.environ, {'EMCP_GOOGLE_MCP_MODE': ''}):
            self.assertEqual(adapters._google_endpoint(adapters.Gmail.endpoint), 'https://gmailmcp.googleapis.com/mcp/v1')


if __name__ == '__main__':
    unittest.main()
