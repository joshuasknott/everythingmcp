import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet
import httpx

from everythingmcp.provider import api, ProviderError
from everythingmcp.store import Store, Denied
from everythingmcp.upstream import load_catalog
if __package__:
    from .test_google_mcp import FakeGoogleMCPServer
else:
    from test_google_mcp import FakeGoogleMCPServer


class CatalogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.spec = {'name':'Notes','endpoint':'https://notes.example.test/mcp',
                     'tools':{'identity':'whoami','search':'find_notes','read':'read_note'}}

    def catalog(self, *specs):
        path = self.root/'catalog.json'
        path.write_text(json.dumps(specs))
        return load_catalog(path)

    def test_fixed_origins_missing_endpoints_and_tool_maps(self):
        for url in ('file:///somewhere','http://notes.example.test','https://name@notes.example.test',
                    'https://notes.example.test/?key=secret','https://notes.example.test/#secret','https://'):
            with self.assertRaises(ValueError):
                self.catalog({**self.spec,'endpoint':url})
        with self.assertRaises(ValueError):
            self.catalog(self.spec,self.spec)
        with self.assertRaises(ValueError):
            self.catalog({**self.spec,'tools':{'search':'execute'}})
        with self.assertRaises(ValueError):
            self.catalog({**self.spec,'token':'secret'})

    def test_mcp_source_permissions_and_endpoint_pinning(self):
        seen = []
        row = {'id':'n1','title':'Roadmap','text':'sensitive note','arbitrary':'private'}
        def handle(name, args):
            seen.append((name,args))
            if name=='whoami': return False,{'identity':'test@example.test'}
            if name=='find_notes': return False,{'items':[row],'nextCursor':'page2'}
            if name=='read_note': return False,row
            return True,{}
        source = FakeGoogleMCPServer(handle)
        self.addCleanup(source.close)
        catalog = self.catalog({**self.spec,'endpoint':source.url})
        pid = next(iter(catalog))
        key = Fernet.generate_key()
        broker = Store(str(self.root/'broker.sqlite'),key,catalog=catalog)
        with self.assertRaises(ValueError):
            broker.connect(pid,'Team notes','emcp_at_brokertoken')
        with self.assertRaises(Denied):
            broker.connect(pid,'Team notes','upstream',write=True)
        account = broker.connect(pid,'Team notes','upstream')
        search = broker.auth(broker.create_grant('Lookup',[account],['search'])['token'])
        page = broker.search(search,'test')
        self.assertEqual(page['items'][0]['native_id'],'n1')
        self.assertNotIn('sensitive',json.dumps(page))
        self.assertNotIn('page2',json.dumps(page))
        with self.assertRaises(Denied):
            broker.read(search,account,'n1')
        broker.search(search,'test',cursors={account:page['accounts'][0]['cursor']})
        self.assertEqual(seen[-1],('find_notes',{'query':'test','cursor':'page2'}))
        reader = broker.auth(broker.create_grant('Reader',[account],['read'])['token'])
        note = broker.read(reader,account,'n1')
        self.assertEqual(note['summary'],'sensitive note')
        self.assertNotIn('private',json.dumps(note))
        self.assertEqual(set(source.seen_auth),{'Bearer upstream'})
        other = Store(broker.path,key,catalog=self.catalog(self.spec))
        with self.assertRaises(ProviderError):
            other.read(reader,account,'n1')
        self.assertEqual(len(seen),4)

    def test_transport_has_no_shared_cookies_or_redirects(self):
        requests = []
        def handler(req):
            requests.append(req)
            return httpx.Response(302 if req.url.path=='/other' else 200,
                headers={'location':'https://elsewhere.example.test','set-cookie':'id=secret'},
                stream=httpx.ByteStream(b'{"ok":true}'))
        with patch('everythingmcp.provider._transport',httpx.MockTransport(handler)):
            for token in ('one','two'):
                self.assertEqual(api('https://notes.example.test','/test',token),{'ok':True})
            with self.assertRaises(ProviderError):
                api('https://notes.example.test','/other','three')
        self.assertEqual([r.headers['Authorization'] for r in requests],['Bearer one','Bearer two','Bearer three'])
        self.assertTrue(all('cookie' not in r.headers for r in requests))
