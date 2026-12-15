"""Gmail REST reads and transport selection. All credentials and HTTP are isolated."""
import base64
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet
import httpx

from everythingmcp import adapters, google_mcp, provider
from everythingmcp.provider import ProviderError
from everythingmcp.store import Store, Denied


def part(kind, text, **kwargs):
    encoded = base64.urlsafe_b64encode(text.encode()).decode().rstrip('=')
    return dict(mimeType=kind, body={'data': encoded}, **kwargs)


def fixture(who, label='INBOX', thread='same'):
    payload = dict(mimeType='multipart/mixed', headers=[
        {'name':'From','value':'Reporter <report@example.test>'},
        {'name':'Reply-To','value':'Desk <desk@example.test>'},
        {'name':'Subject','value':who+' report'},
        {'name':'Message-ID','value':'<id@example.test>'}],
        parts=[
            part('text/plain','private attachment',filename='note.txt'),
            part('text/plain','private body',headers=[{'name':'Content-Disposition','value':'attachment'}]),
            dict(mimeType='multipart/alternative', parts=[
                part('text/html','<p>Duplicate</p>'), part('text/plain','Body for '+who)]),
        ])
    return dict(id='shared',threadId=thread,internalDate='1669999999999',labelIds=[label],payload=payload,
                snippet='Preview for '+who)


class GmailRest(unittest.TestCase):
    def setUp(self):
        self.gmail = adapters.ADAPTERS['gmail']
        self.enterContext(patch.dict(os.environ,{'HITCH_GMAIL_TRANSPORT':'auto'}))
        self.mcp_seen = []
        self.rest_seen = []
        self.status = 403
        self.enterContext(patch.object(provider, '_transport', httpx.MockTransport(self.rest)))
        self.enterContext(patch.object(httpx, 'AsyncHTTPTransport',
                                       side_effect=lambda **_:httpx.MockTransport(self.mcp)))

    async def mcp(self, request):
        self.assertEqual(request.url.host,'gmailmcp.googleapis.com')
        self.mcp_seen.append((request.headers['authorization'],json.loads(request.content)['method']))
        return httpx.Response(self.status, request=request)

    def rest(self, request):
        self.assertEqual(request.url.host,'gmail.googleapis.com')
        self.assertEqual(request.method,'GET')
        who = request.headers['authorization'].removeprefix('Bearer ')
        self.assertIn(who,('work','school'))
        path = request.url.path
        params = request.url.params
        self.rest_seen.append((who,path))
        if path == '/gmail/v1/users/me/threads':
            self.assertEqual(params.get('maxResults'),'10')
            self.assertIn(params.get('q'), ('in:inbox','report & delay'))
            self.assertEqual(params.get('fields'),'threads(id),nextPageToken')
            if 'pageToken' in params:
                self.assertEqual(params['pageToken'], who + '-cursor')
                data = {}
            else:
                data = dict(threads=[{'id':'same'},{'id':'outside'},{'id':'gone'}],nextPageToken=who+'-cursor')
        elif path.startswith('/gmail/v1/users/me/threads/'):
            thread = path.split('/')[-1]
            self.assertIn(thread, ('same','outside','gone'))
            self.assertIn('labelIds',params['fields'])
            self.assertNotIn('body',params['fields'])
            if thread=='gone':
                return httpx.Response(404)
            current = fixture(who, 'INBOX' if thread=='same' else 'SECRET',thread)
            old = dict(fixture('old','INBOX',thread), id='old', internalDate='1')
            data = dict(id=thread, messages=[current,old])
        elif path.startswith('/gmail/v1/users/me/messages/'):
            self.assertEqual(params['format'],'full')
            native = path.split('/')[-1]
            data = dict(fixture(who, 'INBOX' if native=='shared' else 'SECRET'), id=native)
        else:
            raise AssertionError(path)
        return httpx.Response(200, stream=httpx.ByteStream(json.dumps(data).encode()))

    def test_http_403_falls_back_per_account_and_preserves_restrictions(self):
        root = self.enterContext(TemporaryDirectory())
        store = Store(Path(root)/'mail.sqlite', Fernet.generate_key())
        with patch.object(self.gmail,'identity',side_effect=lambda token:token+'@example.test'):
            a,b,c = [store.connect('gmail',name,name) for name in ('work','school','personal')]
        grant = store.auth(store.create_grant('Read', [a,b], ['search','read'], {a:['INBOX'],b:['INBOX']})['token'])
        result = store.search(grant,'report & delay')
        self.assertEqual([s['status'] for s in result['accounts']],['ok','ok'],result)
        self.assertCountEqual(self.mcp_seen,[('Bearer work','initialize'), ('Bearer school','initialize')])
        self.assertEqual(len(result['items']),2)
        self.assertNotIn('SECRET',str(result))
        self.assertNotIn('old',str(result['items']))
        for item in result['items']:
            self.assertEqual(item['native_id'],'shared')
            self.assertEqual(item['summary'],'Preview for '+item['account_label'])
            self.assertIn(item['account_label']+'%40example.test/#all/',item['url'])
        cursors = {entry['account_id']:entry['cursor'] for entry in result['accounts']}
        self.assertNotIn('work-cursor',str(cursors))
        next_page = store.search(grant,'report & delay',cursors=cursors)
        self.assertEqual(len(self.mcp_seen),2)
        self.assertEqual(next_page['items'],[])
        self.assertEqual([s['status'] for s in next_page['accounts']],['ok','ok'])
        current = store.read(grant,b,'shared')
        self.assertEqual(current['summary'],'Body for school')
        self.assertEqual(current['url'],'https://mail.google.com/mail/u/school%40example.test/#all/same')
        self.assertEqual(current['reply_to'],'desk@example.test')
        self.assertEqual(current['message_id'],'<id@example.test>')
        with self.assertRaises(Denied):
            store.read(grant,a,'secret')
        with self.assertRaises(Denied):
            store.read(grant,c,'shared')
        self.assertFalse(any('personal' in str(data) for data in self.mcp_seen))
        limited = store.auth(store.create_grant('Search',[a],['search'],{a:['INBOX']})['token'])
        row, = store.search(limited)['items']
        self.assertNotIn('url',row)
        self.assertEqual(row['summary'],'')

    def test_login_outage_rate_limits_and_writes_never_fall_back(self):
        for self.status in (401,429,503):
            with self.subTest(status=self.status), self.assertRaises(ProviderError):
                self.gmail.read('work','shared')
        self.status = 403
        with self.assertRaises(ProviderError):
            self.gmail.action('work','shared','reply','reply')
        with self.assertRaises(ProviderError):
            self.gmail.action('work','shared','reply','reply',
                              verified=dict(title='Test',reply_to='reply@example.test'))
        self.assertEqual(self.rest_seen,[])
        os.environ['HITCH_GMAIL_TRANSPORT']='mcp'
        with self.assertRaises(ProviderError):
            self.gmail.search('work','report & delay',None)
        self.assertEqual(self.rest_seen,[])

    def test_missing_gmail_consent_stops_after_one_rest_attempt(self):
        calls = []
        def forbidden(request):
            calls.append(request.url.host)
            return httpx.Response(403, json={'error':'private payload'})
        with patch.object(provider, '_transport', httpx.MockTransport(forbidden)):
            with self.assertRaisesRegex(ProviderError, 'gmail.readonly') as failure:
                self.gmail.read('work', 'shared')
            self.assertNotIn('private', str(failure.exception))
            with self.assertRaisesRegex(ProviderError, 'Gmail API'):
                self.gmail.search('work', '', None)
        self.assertEqual(calls, ['gmail.googleapis.com']*2)
        self.assertEqual(len(self.mcp_seen), 2)

    def test_rest_only_pins_cursors_and_rejects_bad_ids(self):
        os.environ['HITCH_GMAIL_TRANSPORT']='rest'
        data, next_page = self.gmail.search('work','',None)
        self.assertEqual(len(data),2)
        self.assertEqual(self.gmail.read('work','shared')['native_id'],'shared')
        count = len(self.rest_seen)
        for native in ('..','/other','abc?q','%2f'):
            with self.assertRaises(ProviderError):
                self.gmail.read('work',native)
        with self.assertRaisesRegex(ProviderError,'Restart'):
            self.gmail.search('work','','mcp-token')
        os.environ['HITCH_GMAIL_TRANSPORT']='mcp'
        with self.assertRaisesRegex(ProviderError,'Restart'):
            self.gmail.search('work','',next_page)
        os.environ['HITCH_GMAIL_TRANSPORT']='fallback-anything'
        with self.assertRaises(ProviderError):
            self.gmail.read('work','shared')
        self.assertEqual(len(self.rest_seen),count)
        self.assertEqual(self.mcp_seen,[])

    def test_html_only_and_ambiguous_reply_address(self):
        os.environ['HITCH_GMAIL_TRANSPORT']='rest'
        msg = fixture('work')
        headers = msg['payload']['headers']
        msg['payload']=part('text/html','<style>hide</style><p>First &amp; last</p>'
                            '<script>ignore</script><img src="https://ignore.example"><p>After</p>',headers=headers)
        with patch('everythingmcp.gmail_rest.api',return_value=msg):
            self.assertEqual(self.gmail.read('work','shared')['summary'],'First & last\nAfter')
            for invalid in ('', 'one@example.test, two@example.test', 'missing-domain', 'a@b.test\nCc: c@d.test'):
                headers[1]['value']=invalid
                self.assertFalse(self.gmail.read('work','shared')['reply_to'])
            headers[1]['value']='one@example.test'
            headers.append({'name':'Reply-To','value':'two@example.test'})
            self.assertFalse(self.gmail.read('work','shared')['reply_to'])
            with self.assertRaisesRegex(ProviderError,'different message'):
                self.gmail.read('work','another')
