import json,tempfile,threading,unittest,urllib.request,urllib.error
from pathlib import Path
from cryptography.fernet import Fernet
from http.server import ThreadingHTTPServer
from everythingmcp.store import Store,Denied
from everythingmcp.server import handler

class BrokerTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.s=Store(str(Path(self.tmp.name)/'test.sqlite'),Fernet.generate_key()); self.s.seed()
        self.work=self.s.create_grant('work',['demo-work-gmail','demo-github','demo-outlook','demo-offline'],['search','read','reply','comment'])
        self.personal=self.s.create_grant('personal',['demo-personal-gmail'],['search','read','reply'])
        self.owner='test-owner-not-a-real-secret'
        self.http=ThreadingHTTPServer(('127.0.0.1',0),None); self.base='http://127.0.0.1:'+str(self.http.server_port); self.http.RequestHandlerClass=handler(self.s,self.owner,self.base)
        self.thread=threading.Thread(target=self.http.serve_forever,daemon=True); self.thread.start()
    def tearDown(self):
        self.http.shutdown(); self.http.server_close(); self.tmp.cleanup()
    def req(self,path,body,token):
        req=urllib.request.Request(self.base+path,data=json.dumps(body).encode(),headers={'Content-Type':'application/json','Authorization':'Bearer '+token})
        try:
            with urllib.request.urlopen(req) as r: return r.status,json.loads(r.read())
        except urllib.error.HTTPError as e: return e.code,json.loads(e.read())
    def rpc(self,method,params,token=None):
        status,d=self.req('/mcp',{'jsonrpc':'2.0','id':1,'method':method,'params':params},token or self.work['token'])
        self.assertEqual(status,200); return d['result']
    def call(self,name,a,token=None):
        r=self.rpc('tools/call',{'name':name,'arguments':a},token)
        return r if r.get('isError') else json.loads(r['content'][0]['text'])
    def test_mcp_search_partial_and_provenance(self):
        self.assertEqual(self.rpc('initialize',{'protocolVersion':'2025-11-25'})['protocolVersion'],'2025-11-25')
        self.assertEqual(len(self.rpc('tools/list',{})['tools']),4)
        d=self.call('search',{})
        self.assertEqual(len(d['items']),4)
        self.assertEqual(next(x for x in d['accounts'] if x['account_id']=='demo-offline')['status'],'unavailable')
        self.assertNotIn('demo-personal-gmail',[x['account_id'] for x in d['items']])
        self.assertEqual(self.call('search',{},self.personal['token'])['items'][0]['title'],'Weekend plans')
    def test_same_native_id_isolated(self):
        self.assertEqual(self.call('read',{'account_id':'demo-work-gmail','native_id':'g-101'})['title'],'Q4 roadmap review')
        self.assertTrue(self.call('read',{'account_id':'demo-personal-gmail','native_id':'g-101'})['isError'])
        self.assertTrue(self.call('search',{'accounts':['demo-personal-gmail']})['isError'])
    def test_actions_confirmed_and_single_use(self):
        self.assertTrue(self.call('propose_action',{'native_id':'g-101','action':'reply','body':'ok'})['isError'])
        r=self.call('propose_action',{'account_id':'demo-work-gmail','native_id':'g-101','action':'reply','body':'ok'})
        id=r['proposal_id']; self.assertEqual(len(self.s.pending()),1)
        self.assertEqual(self.req('/api/owner/approve',{'id':id},self.work['token'])[0],401)
        self.assertEqual(self.req('/api/owner/approve',{'id':id},self.owner),(200,{'status':'simulated'}))
        self.assertEqual(self.req('/api/owner/approve',{'id':id},self.owner)[0],400)
    def test_revocation(self):
        r=self.call('propose_action',{'account_id':'demo-work-gmail','native_id':'g-101','action':'reply','body':'ok'})
        self.s.revoke(self.work['id'])
        self.assertEqual(self.req('/api/owner/approve',{'id':r['proposal_id']},self.owner)[0],401)
        self.assertEqual(self.req('/mcp',{'jsonrpc':'2.0','method':'ping','id':1},self.work['token'])[0],401)
    def test_ui_api(self):
        with urllib.request.urlopen(self.base) as r: self.assertIn(b'Unified inbox',r.read())
        status,d=self.req('/api/search',{'accounts':['demo-work-gmail','demo-offline']},self.work['token'])
        self.assertEqual(status,200); self.assertEqual(len(d['items']),2)
        self.assertEqual(d['accounts'][1]['status'],'unavailable')
        self.assertEqual(self.req('/api/read',{'account_id':'demo-personal-gmail','native_id':'g-101'},self.work['token'])[0],401)
    def test_readonly(self):
        t=self.s.create_grant('readonly',['demo-work-gmail'],['read','search'])['token']
        self.assertTrue(self.call('propose_action',{'account_id':'demo-work-gmail','native_id':'g-101','action':'reply','body':'ok'},t)['isError'])
if __name__=='__main__': unittest.main()
