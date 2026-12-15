"""OAuth flow tests exercise real HTTP endpoints, plus MCP Python SDK interoperability."""
import asyncio,base64,hashlib,json,re,secrets,tempfile,unittest
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
import httpx
from cryptography.fernet import Fernet
from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import OAuthClientMetadata
from starlette.testclient import TestClient
from everythingmcp.server import create_app, MODERN, PREFIX
from everythingmcp.store import Store, SCHEMA_VERSION
from http_fixture import LiveServer

REDIRECT='http://127.0.0.1:45454/callback'
OWNER='test-owner-not-a-real-secret'
WORK=['demo-work-gmail','demo-outlook','demo-offline','demo-github']
PERSONAL=['demo-personal-gmail']

def challenge(verifier):
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')

def hidden(html,key):
    return re.search(r'name="'+key+r'" value="([^"]+)"',html).group(1)

def unlock_form(page):
    return {'request':hidden(page.text,'request'),'csrf':hidden(page.text,'csrf'),'decision':'unlock','owner_token':OWNER}

def approval_form(page,accounts,permissions,decision='approve'):
    return {'request':hidden(page.text,'request'),'csrf':hidden(page.text,'csrf'),'decision':decision,'account':accounts,'permission':permissions}

class OAuthTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Store(str(Path(self.tmp.name)/'oauth.sqlite'),Fernet.generate_key())
        self.store.seed()
        self.server=LiveServer(self.store,OWNER)
        self.base=self.server.base;self.resource=self.base+'/mcp';self.issuer=self.base+'/'
        self.client=httpx.Client(base_url=self.base,follow_redirects=False,trust_env=False)
    def tearDown(self):
        self.client.close();self.server.close();self.tmp.cleanup()
    def register(self,name='Test MCP client',method='none',redirect=REDIRECT):
        r=self.client.post('/register',json={'client_name':name,'redirect_uris':[redirect],'token_endpoint_auth_method':method,'scope':'mcp','grant_types':['authorization_code','refresh_token'],'response_types':['code']})
        self.assertEqual(r.status_code,201,r.text);return r.json()
    def authorize(self,client,accounts,permissions,decision='approve',connections=None,expect_error=None):
        verifier=secrets.token_urlsafe(48);state=secrets.token_urlsafe(18)
        params={'client_id':client['client_id'],'redirect_uri':REDIRECT,'response_type':'code','scope':'mcp','state':state,'resource':self.resource,'code_challenge':challenge(verifier),'code_challenge_method':'S256'}
        res=self.client.get('/authorize',params=params);self.assertEqual(res.status_code,302,res.text)
        page=self.client.get(res.headers['location']);self.assertEqual(page.status_code,200,page.text)
        self.assertNotIn('work@example.test',page.text,'Account identities must not appear before owner login')
        self.assertNotIn('personal@example.test',page.text)
        denied=self.client.post('/consent',data={**unlock_form(page),'csrf':''},headers={'Origin':self.base});self.assertEqual(denied.status_code,400)
        page=self.client.post('/consent',data=unlock_form(page),headers={'Origin':self.base});self.assertEqual(page.status_code,200,page.text)
        self.assertIn('work@example.test',page.text)
        form=approval_form(page,accounts,permissions,decision)
        if connections:
            for key, value in connections.items():
                self.assertIn(f'name="{key}" value="{value}"',page.text)
            form.update(connections)
        approved=self.client.post('/consent',data=form,headers={'Origin':self.base})
        if expect_error:
            self.assertEqual(approved.status_code,400)
            self.assertIn(expect_error,approved.text)
            self.assertNotIn('location',approved.headers)
            return
        self.assertEqual(approved.status_code,303,approved.text)
        q=parse_qs(urlsplit(approved.headers['location']).query)
        self.assertEqual(q['state'],[state]); self.assertEqual(q['iss'],[self.issuer])
        if decision=='deny':
            self.assertEqual(q['error'],['access_denied']);return None
        return {'grant_type':'authorization_code','client_id':client['client_id'],'code':q['code'][0],'code_verifier':verifier,'redirect_uri':REDIRECT,'resource':self.resource}
    def token(self,form,**kwargs): return self.client.post('/token',data=form,**kwargs)
    def exchange(self,client,scope,permissions):
        form=self.authorize(client,scope,permissions)
        r=self.token(form);self.assertEqual(r.status_code,200,r.text);return r.json(),form
    def rpc(self,token,method,params=None,modern=True,version=MODERN,header_name=None,origin=None):
        params=dict(params or {})
        headers={'Accept':'application/json, text/event-stream'}
        if token: headers['Authorization']='Bearer '+token
        if modern:
            params['_meta']={PREFIX+'protocolVersion':version,PREFIX+'clientInfo':{'name':'Test','version':'1'},PREFIX+'clientCapabilities':{}}
            headers.update({'MCP-Protocol-Version':version,'Mcp-Method':method})
            if method=='tools/call': headers['Mcp-Name']=header_name or params['name']
        if origin:headers['Origin']=origin
        return self.client.post('/mcp',json={'jsonrpc':'2.0','id':1,'method':method,'params':params},headers=headers)
    def call(self,token,name,arguments):
        r=self.rpc(token,'tools/call',{'name':name,'arguments':arguments})
        self.assertEqual(r.status_code,200,r.text)
        result=r.json()['result'];self.assertEqual(result['resultType'],'complete')
        return result if result.get('isError') else json.loads(result['content'][0]['text'])
    def test_tool_only_oauth_requires_independent_approval(self):
        from everythingmcp import registry
        from everythingmcp.tool_sources import descriptor
        spec=descriptor('read_notes','Notes',{'type':'object'})
        registry.install(self.store,'source','Notes',dict(kind='http'),dict(kind='http',tools=[spec]))
        with self.store.db() as db:
            tool,=registry.catalog(db)[1]
        form=self.authorize(self.register(),[],['search','read'],connections={'tool':tool})
        token=self.token(form).json()['access_token']
        self.assertEqual(self.call(token,'accounts',{}),[])
        self.assertTrue(self.call(token,'search',{})['isError'])
        shared=self.call(token,'discover',{})
        self.assertEqual(shared['tools'][0]['permission'],'ask')
        result=self.call(token,'invoke_tool',{'tool_id':tool,'arguments':{}})
        self.assertEqual(result['state'],'awaiting_approval')
        self.assertEqual(self.call(token,'cancel_task',{'id':result['id']})['state'],'cancelled')

    def test_readonly_consent_cannot_save_a_later_write(self):
        # An existing write-enabled account has been reopened in read-only mode.
        with self.store.db() as db:
            db.execute("UPDATE accounts SET mode='live' WHERE id=?",(WORK[0],))
        self.authorize(self.register(),[WORK[0]],['read','reply'],expect_error='disabled in read-only mode')
        self.assertFalse(self.store.grants())

    def test_discovery_and_modern_protocol(self):
        r=self.rpc('','server/discover');self.assertEqual(r.status_code,401)
        self.assertIn('resource_metadata="'+self.base+'/.well-known/oauth-protected-resource/mcp"',r.headers['WWW-Authenticate'])
        prm=self.client.get('/.well-known/oauth-protected-resource/mcp').json()
        self.assertEqual(prm['resource'],self.resource);self.assertIn(self.issuer,prm['authorization_servers'])
        asm=self.client.get('/.well-known/oauth-authorization-server').json()
        self.assertEqual(asm['issuer'],self.issuer);self.assertEqual(asm['code_challenge_methods_supported'],['S256'])
        self.assertTrue(asm['authorization_response_iss_parameter_supported'])
        self.assertTrue(asm['client_id_metadata_document_supported'])
        work,_=self.exchange(self.register('Work client'),WORK,['search','read','reply'])
        personal,_=self.exchange(self.register('Personal client'),PERSONAL,['search','read'])
        w,p=work['access_token'],personal['access_token']
        d=self.rpc(w,'server/discover').json()['result']
        self.assertIn(MODERN,d['supportedVersions']);self.assertEqual(d['resultType'],'complete')
        self.assertIn('accounts',[x['name'] for x in self.rpc(w,'tools/list').json()['result']['tools']])
        self.assertNotIn('propose_action',[x['name'] for x in self.rpc(p,'tools/list').json()['result']['tools']])
        wresults=self.call(w,'search',{})
        self.assertEqual(len(wresults['items']),4)
        self.assertNotIn('demo-personal-gmail',[x['account_id'] for x in wresults['items']])
        self.assertEqual(next(x for x in wresults['accounts'] if x['account_id']=='demo-offline')['status'],'unavailable')
        self.assertEqual(self.call(p,'search',{})['items'][0]['title'],'Weekend plans')
        self.assertTrue(self.call(w,'read',{'account_id':PERSONAL[0],'native_id':'g-101'})['isError'])
        self.assertTrue(self.call(p,'propose_action',{'account_id':PERSONAL[0],'native_id':'g-101','action':'reply','body':'test'})['isError'])
        proposal=self.call(w,'propose_action',{'account_id':WORK[0],'native_id':'g-101','action':'reply','body':'Demo'})
        self.assertEqual(self.client.post('/api/owner/approve',json={'id':proposal['proposal_id']},headers={'Authorization':'Bearer '+w}).status_code,401)
        self.assertEqual(self.client.post('/api/owner/approve',json={'id':proposal['proposal_id']},headers={'Authorization':'Bearer '+OWNER}).json()['status'],'simulated')
        self.assertEqual(self.rpc(w,'tools/call',{'name':'search','arguments':{}},header_name='read').json()['error']['code'],-32020)
        r=self.rpc(w,'server/discover',version='2099-01-01');self.assertEqual(r.status_code,400);self.assertEqual(r.json()['error']['code'],-32022)
        self.assertEqual(self.rpc(w,'nonexistent').status_code,404)
        self.assertEqual(self.rpc(w,'server/discover',origin='https://untrusted.example').status_code,403)
        self.assertEqual(self.client.post('/api/search',json={},headers={'Authorization':'Bearer '+w}).status_code,401)
    def test_code_security_and_revocation(self):
        c=self.register();form=self.authorize(c,WORK,['search'])
        d=self.register('Other client')
        self.assertEqual(self.token({**form,'client_id':d['client_id']}).status_code,400)
        self.assertEqual(self.token({**form,'resource':'https://other.example/mcp'}).json()['error'],'invalid_target')
        self.assertEqual(self.token({**form,'code_verifier':secrets.token_urlsafe(48)}).status_code,400)
        self.assertEqual(self.token({**form,'redirect_uri':'https://wrong.example/'}).status_code,400)
        r=self.token(form);self.assertEqual(r.status_code,200,r.text);tokens=r.json()
        self.assertEqual(self.token(form).status_code,400)
        self.assertEqual(self.rpc(tokens['refresh_token'],'server/discover').status_code,401)
        self.assertEqual(self.rpc(tokens['access_token'],'server/discover').status_code,200)
        # Restarted instance using another audience must not accept a token from this endpoint.
        other=TestClient(create_app(self.store,OWNER,'https://broker.example'),base_url='https://broker.example')
        rr=other.post('/mcp',json={'jsonrpc':'2.0','id':1,'method':'ping'},headers={'Authorization':'Bearer '+tokens['access_token']})
        self.assertEqual(rr.status_code,401)
        self.assertEqual(self.client.post('/revoke',data={'token':tokens['access_token'],'client_id':d['client_id']}).status_code,200)
        self.assertEqual(self.rpc(tokens['access_token'],'server/discover').status_code,200)
        self.assertEqual(self.client.post('/revoke',data={'token':tokens['refresh_token'],'client_id':c['client_id']}).status_code,200)
        self.assertEqual(self.rpc(tokens['access_token'],'server/discover').status_code,401)
        self.assertEqual(self.token({'client_id':c['client_id'],'grant_type':'refresh_token','refresh_token':tokens['refresh_token'],'resource':self.resource}).status_code,400)
    def test_workspace_root_notification_is_an_authenticated_noop(self):
        g=self.store.create_grant('Read',['demo-work-gmail'],['read'])
        notice={'jsonrpc':'2.0','method':'notifications/roots/list_changed'}
        headers={'MCP-Protocol-Version':MODERN,'Mcp-Method':notice['method']}
        self.assertEqual(self.client.post('/mcp',json=notice,headers=headers).status_code,401)
        headers['Authorization']='Bearer '+g['token']
        initial=self.store.audit_log()
        r=self.client.post('/mcp',json=notice,headers=headers)
        self.assertEqual((r.status_code,r.content),(202,b''))
        self.assertEqual(self.client.post('/mcp',json=notice,headers={**headers,'Mcp-Method':'tools/call'}).status_code,400)
        self.assertEqual(self.client.post('/mcp',json={**notice,'params':{'name':'read'}},headers=headers).status_code,400)
        self.assertEqual(self.store.audit_log(),initial)
    def test_refresh_rotates_and_replay_revokes(self):
        client=self.register();tokens,_=self.exchange(client,WORK,['search','read'])
        form={'client_id':client['client_id'],'grant_type':'refresh_token','refresh_token':tokens['refresh_token'],'resource':self.resource}
        self.assertEqual(self.token({**form,'resource':'https://bad.example/mcp'}).status_code,400)
        fresh=self.token(form);self.assertEqual(fresh.status_code,200,fresh.text);f=fresh.json()
        self.assertNotEqual(f['refresh_token'],tokens['refresh_token'])
        self.assertEqual(self.rpc(tokens['access_token'],'server/discover').status_code,401)
        self.assertEqual(self.rpc(f['access_token'],'server/discover').status_code,200)
        self.store.purge_expired()
        self.assertEqual(self.token(form).status_code,400)
        self.assertEqual(self.rpc(f['access_token'],'server/discover').status_code,401)
    def test_grant_expiry_blocks_oauth_access_and_refresh(self):
        client=self.register()
        tokens,_=self.exchange(client,WORK,['search','read'])
        with self.store.db() as db:
            db.execute("UPDATE grants SET ends_at=1")
        self.assertEqual(self.rpc(tokens['access_token'],'tools/list').status_code,401)
        form={'client_id':client['client_id'],'grant_type':'refresh_token','refresh_token':tokens['refresh_token'],'resource':self.resource}
        self.assertEqual(self.token(form).status_code,400)

    def test_owner_revoke_and_denial(self):
        client=self.register();self.authorize(client,WORK,['search'],decision='deny')
        self.assertEqual(self.store.grants(),[])
        tokens,_=self.exchange(client,PERSONAL,['read'])
        grant=self.store.grants()[0]
        self.assertEqual(json.loads(grant['accounts']),PERSONAL)
        r=self.client.post('/api/owner/revoke',json={'id':grant['id']},headers={'Authorization':'Bearer '+OWNER})
        self.assertEqual(r.status_code,200)
        self.assertEqual(self.rpc(tokens['access_token'],'server/discover').status_code,401)
    def test_confidential_client_basic(self):
        client=self.register('Confidential client','client_secret_basic')
        form=self.authorize(client,WORK,['search'])
        form.pop('client_id')
        self.assertEqual(self.token(form,auth=(client['client_id'],'wrong')).status_code,401)
        r=self.token(form,auth=(client['client_id'],client['client_secret']));self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(self.rpc(r.json()['access_token'],'server/discover').status_code,200)
    def test_unsafe_registration_redirect_and_wrong_resource(self):
        r=self.client.post('/register',json={'redirect_uris':['http://evil.example/callback'],'token_endpoint_auth_method':'none'})
        self.assertEqual(r.status_code,400)
        c=self.register();v=secrets.token_urlsafe(48)
        params={'client_id':c['client_id'],'redirect_uri':'https://evil.example/','response_type':'code','state':'x','resource':self.resource,'code_challenge':challenge(v),'code_challenge_method':'S256'}
        self.assertEqual(self.client.get('/authorize',params=params).status_code,400)
        r=self.client.get('/authorize',params={**params,'redirect_uri':REDIRECT,'resource':'https://evil.example/mcp'})
        self.assertEqual(r.status_code,302)
        self.assertEqual(parse_qs(urlsplit(r.headers['location']).query)['error'],['invalid_request'])
        self.assertEqual(self.client.get('/authorize',params={**params,'redirect_uri':REDIRECT,'code_challenge_method':'plain'}).status_code,400)
    def test_remote_https_origin_configuration(self):
        # Simulated TLS-terminated proxy: no external service or network exposure.
        origin='https://broker.example';resource=origin+'/mcp'
        with TestClient(create_app(self.store,OWNER,origin),base_url=origin,follow_redirects=False) as browser:
            manual=self.store.create_grant('local only',PERSONAL,['search'])['token']
            self.assertEqual(browser.post('/mcp',json={'jsonrpc':'2.0','id':1,'method':'ping'},headers={'Authorization':'Bearer '+manual}).status_code,401)
            registration=browser.post('/register',json={'redirect_uris':['https://client.example/callback'],'client_name':'Web client','token_endpoint_auth_method':'none'}).json()
            v=secrets.token_urlsafe(48);state='https-test-state'
            a=browser.get('/authorize',params={'client_id':registration['client_id'],'redirect_uri':'https://client.example/callback','response_type':'code','state':state,'resource':resource,'code_challenge':challenge(v),'code_challenge_method':'S256'})
            self.assertEqual(a.status_code,302)
            page=browser.get(a.headers['location'])
            self.assertIn('Secure',page.headers['set-cookie']);self.assertIn('HttpOnly',page.headers['set-cookie'])
            page=browser.post('/consent',data=unlock_form(page),headers={'Origin':origin})
            self.assertEqual(page.status_code,200)
            r=browser.post('/consent',data=approval_form(page,PERSONAL,['search']),headers={'Origin':origin})
            self.assertEqual(r.status_code,303)
            q=parse_qs(urlsplit(r.headers['location']).query)
            r=browser.post('/token',data={'client_id':registration['client_id'],'grant_type':'authorization_code','redirect_uri':'https://client.example/callback','code':q['code'][0],'code_verifier':v,'resource':resource})
            self.assertEqual(r.status_code,200,r.text);access=r.json()['access_token']
            body={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'search','arguments':{},'_meta':{PREFIX+'protocolVersion':MODERN,PREFIX+'clientInfo':{'name':'Remote','version':'1'},PREFIX+'clientCapabilities':{}}}}
            headers={'Authorization':'Bearer '+access,'MCP-Protocol-Version':MODERN,'Mcp-Method':'tools/call','Mcp-Name':'search'}
            r=browser.post('/mcp',json=body,headers=headers)
            self.assertEqual(r.status_code,200);self.assertEqual(json.loads(r.json()['result']['content'][0]['text'])['items'][0]['title'],'Weekend plans')
            self.assertEqual(self.rpc(access,'server/discover').status_code,401)
            self.assertEqual(browser.post('/mcp',json=body,headers={**headers,'Host':'evil.example'}).status_code,403)
    def test_migration_preserves_existing_grant(self):
        import sqlite3
        path=Path(self.tmp.name)/'migration.sqlite';key=Fernet.generate_key()
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript((Path(__file__).parents[1]/'everythingmcp'/'schema.sql').read_text(encoding='utf-8'));db.execute('PRAGMA user_version=1')
            db.execute("INSERT INTO grants VALUES('legacy','Legacy client',?, ?, ?,0)",(hashlib.sha256(b'legacy-token').hexdigest(),json.dumps(PERSONAL),json.dumps(['search'])))
        migrated=Store(str(path),key)
        self.assertEqual(migrated.auth('legacy-token')['accounts'],PERSONAL)
        with migrated.db() as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],SCHEMA_VERSION)
            self.assertEqual(db.execute('SELECT count(*) FROM mcp_clients').fetchone()[0],0)
    def test_python_mcp_sdk_interoperability(self):
        class Storage:
            tokens=None;client=None
            async def get_tokens(self):return self.tokens
            async def set_tokens(self,tokens):self.tokens=tokens
            async def get_client_info(self):return self.client
            async def set_client_info(self,info):self.client=info
        async def scenario():
            callback={}
            async def redirect(url):
                async with httpx.AsyncClient(follow_redirects=False,trust_env=False) as browser:
                    response=await browser.get(url)
                    self.assertEqual(response.status_code,302,response.text)
                    page=await browser.get(response.headers['location'])
                    self.assertEqual(page.status_code,200,page.text)
                    page=await browser.post(self.base+'/consent',data=unlock_form(page),headers={'Origin':self.base})
                    self.assertEqual(page.status_code,200,page.text)
                    r=await browser.post(self.base+'/consent',data=approval_form(page,WORK,['search','read']),headers={'Origin':self.base})
                    self.assertEqual(r.status_code,303,r.text)
                    callback.update(parse_qs(urlsplit(r.headers['location']).query))
            async def cb():return callback['code'][0],callback['state'][0]
            storage=Storage()
            auth=OAuthClientProvider(self.resource,OAuthClientMetadata(redirect_uris=[REDIRECT],client_name='Python SDK smoke test',token_endpoint_auth_method='none',scope='mcp'),storage,redirect_handler=redirect,callback_handler=cb)
            async with httpx.AsyncClient(auth=auth,trust_env=False,timeout=10) as client:
                async with streamable_http_client(self.resource,http_client=client) as (read,write,_):
                    async with ClientSession(read,write) as session:
                        init=await session.initialize();self.assertEqual(init.protocolVersion,'2025-11-25')
                        tools=await session.list_tools();self.assertIn('search',[t.name for t in tools.tools])
                        result=await session.call_tool('search',arguments={})
                        data=json.loads(result.content[0].text);self.assertEqual(len(data['items']),4)
                        self.assertNotIn('demo-personal-gmail',[i['account_id'] for i in data['items']])
                        self.assertEqual(callback['iss'],[self.issuer])
        asyncio.run(scenario())

if __name__=='__main__':unittest.main()
