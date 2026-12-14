"""Provider response contracts exercised through storage and grant projection."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet

from everythingmcp import adapters, oauth
from everythingmcp.connectors import READ_ONLY
from everythingmcp.store import Store, Denied


class ConnectorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(str(Path(tmp.name)/'test.sqlite'), Fernet.generate_key(), live_writes=True)

    def check(self, provider, responses, native, text, container=None):
        with patch('everythingmcp.connectors.api',side_effect=responses) as mock:
            token = 'rk_test_example' if provider == 'stripe' else 'demo-token'
            account = self.store.connect(provider,provider,token)
            limits = {account:[container]} if container else {}
            grant = self.store.auth(self.store.create_grant(provider,[account],['search','read'],limits)['token'])
            output = self.store.search(grant,'')
            self.assertEqual(output['accounts'][0]['status'],'ok',output)
            self.assertEqual([i['native_id'] for i in output['items']], [native])
            self.assertNotIn(text,json.dumps(output))
            item = self.store.read(grant,account,native)
            self.assertIn(text,item['summary'])
            self.assertNotIn('_containers',item)
            self.assertNotIn('downloadUrl',json.dumps(item))
            with self.assertRaises(Denied):
                self.store.propose(grant,account,native,'reply','demo')
            self.assertEqual(mock.call_count,len(responses))
            self.assertTrue(all(c.args[0].startswith('https://') for c in mock.call_args_list))
            return mock.call_args_list

    def test_slack(self):
        row={'channel':{'id':'C01'},'ts':'123.0001','text':'Private discussion','user':'U02'}
        calls=self.check('slack',[{'ok':True,'team_id':'T1','user_id':'U1'},
                                  {'ok':True,'messages':{'matches':[row]}},
                                  {'ok':True,'messages':[row]}],'C01/123.0001',row['text'],'C01')
        self.assertIn('latest=123.0001',calls[-1].args[1])
        with patch('everythingmcp.connectors.api',return_value={'ok':True,'messages':[{**row,'ts':'125.0002'}]}):
            with self.assertRaises(adapters.ProviderError):
                READ_ONLY['slack'].read('demo','C01/123.0001')

    def test_notion(self):
        page={'id':'12345678-1234-1234-1234-123456789abc','properties':{'Title':{'type':'title','title':[{'plain_text':'Team'}]}}}
        block={'type':'paragraph','paragraph':{'rich_text':[{'plain_text':'First line'}]}}
        self.check('notion',[{'id':'bot'}, {'results':[page]},page,{'results':[block]}],page['id'],'First line')

    def test_linear(self):
        row={'id':'abc','identifier':'ENG-3','title':'Review','updatedAt':'2026-12-10','url':'https://example.test/'}
        self.check('linear',[{'data':{'viewer':{'id':'id','name':'Alex'}}},
                             {'data':{'issues':{'nodes':[row],'pageInfo':{'hasNextPage':False}}}},
                             {'data':{'issue':{**row,'description':'Internal notes'}}}],row['id'],'Internal notes')

    def test_ms_graph(self):
        user={'id':'uid'}
        msg={'id':'123','messageType':'message','body':{'contentType':'html','content':'<p>Private chat</p>'}}
        self.check('teams',[user,{'value':[{'id':'19:abc@thread'}]}, {'value':[msg]},msg],
                   '19:abc@thread/123','Private chat','19:abc@thread')
        file={'id':'abc!23','name':'Team notes','parentReference':{'id':'folder'},'description':'A description',
              '@microsoft.graph.downloadUrl':'private downloadUrl'}
        self.check('onedrive',[user,{'value':[file]},file],file['id'],'A description','folder')
        for key, scope in [('teams','Chat.Read'),('onedrive','Files.Read')]:
            self.assertEqual(oauth.scopes(key,{'scope':scope},[]),['search','read'])
            with self.assertRaises(adapters.ProviderError):
                oauth.scopes(key,{'scope':'Mail.Read'},[])

    def test_gitlab(self):
        row={'project_id':5,'iid':18,'title':'Issue','web_url':'https://example.test','description':'Issue text'}
        self.check('gitlab',[{'id':1,'username':'Alex'},[row],row],'5#18','Issue text','5')

    def test_stripe(self):
        row={'id':'in_test1','amount_due':250,'currency':'gbp','created':12345,'status':'draft'}
        self.check('stripe',[{'id':'acct_1'}, {'data':[row]},row],row['id'],'250 GBP')
        with self.assertRaises(adapters.ProviderError):
            READ_ONLY['stripe'].identity('not-restricted')

    def test_connector_registry(self):
        paths=Path(__file__).parents[1]/'static/ui/assets'
        self.assertEqual(set(adapters.ADAPTERS), set(oauth.PROVIDER_BY_ID))
        self.assertEqual(set(adapters.ADAPTERS), {p['id'] for p in oauth.readiness('http://127.0.0.1:1234')})
        for pid,_,icon,_ in oauth.PROVIDER_META:
            self.assertTrue((paths/icon).is_file())
            if pid in READ_ONLY:
                self.assertEqual(adapters.CAPABILITIES[pid],['search','read'])
                with self.assertRaises(Denied):
                    self.store.connect(pid,'example','demo',True)
