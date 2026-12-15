"""An isolated authorization server, a protected MCP resource and a running Hitch."""
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
import threading
import unittest
from urllib.parse import parse_qsl, urlencode, urlsplit
from unittest.mock import patch

from cryptography.fernet import Fernet
import httpx

from everythingmcp import registry, tool_oauth
from everythingmcp.store import Store
from everythingmcp.tool_sources import ToolError, Turn, discover, invoke
from http_fixture import LiveServer
import test_browser


class Provider(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def send(self,data=None,status=200,headers=None):
        self.send_response(status)
        for name,value in (headers or {}).items():
            self.send_header(name,value)
        self.send_header('Content-Type','application/json')
        self.end_headers()
        if data is not None:
            self.wfile.write(json.dumps(data).encode())

    def do_GET(self):
        s = self.server
        s.paths.append(self.path)
        url = urlsplit(self.path)
        if url.path == '/authorize':
            params = dict(parse_qsl(url.query))
            s.auth.append(params)
            result = dict(state=params['state'],iss=s.issuer,code='local-code')
            if s.deny:
                result.update(error='access_denied',error_description='PRIVATE_PROVIDER_DETAIL')
            return self.send(status=302,headers={'Location':params['redirect_uri']+'?'+urlencode(result)})
        if self.path == s.resource_path:
            return self.send(dict(resource=s.resource,authorization_servers=[s.issuer],
                                  scopes_supported=['read','write']))
        if self.path == s.metadata_path:
            return self.send(s.metadata)
        self.send(status=404)

    def do_POST(self):
        s = self.server
        body = self.rfile.read(int(self.headers['Content-Length']))
        s.posts.append(self.path)
        if self.path == '/register':
            s.registrations.append(json.loads(body))
            method = s.registrations[-1]['token_endpoint_auth_method']
            result = dict(client_id='public-test',token_endpoint_auth_method=method)
            if method != 'none':
                result.update(client_secret=s.secret)
            return self.send(result,201)
        if self.path == '/token':
            form = dict(parse_qsl(body.decode()))
            s.token_headers.append(self.headers.get('Authorization'))
            s.tokens.append(form)
            if form.get('grant_type') == 'authorization_code':
                code_hash=hashlib.sha256(form['code_verifier'].encode()).digest()
                challenge=base64.urlsafe_b64encode(code_hash).decode().rstrip('=')
                if challenge != s.auth[-1]['code_challenge'] or form['code'] != 'local-code':
                    return self.send(status=400)
            elif form.get('refresh_token') != s.refresh or s.revoked:
                return self.send(dict(error='invalid_grant',error_description='PRIVATE_ERROR'),400)
            s.access = secrets.token_urlsafe(24)
            s.refresh = secrets.token_urlsafe(24)
            grant = dict(access_token=s.access,token_type='Bearer',scope=s.scope,expires_in=3600)
            if s.renewable:
                grant.update(refresh_token=s.refresh)
            return self.send(grant)
        if self.path != '/mcp':
            return self.send(status=404)
        request = json.loads(body)
        auth = self.headers.get('Authorization')
        s.requests.append((auth,request['method']))
        if not auth or auth != 'Bearer '+s.access:
            return self.send(status=401,headers={'WWW-Authenticate':s.challenge})
        if s.redirect:
            return self.send(status=307,headers={'Location':'/different'})
        if request['method']=='initialize':
            result = dict(protocolVersion='2025-11-25',serverInfo=dict(name='Fixture',version='1'),
                          capabilities={'tools':{}})
        elif request['method']=='tools/list':
            result = dict(tools=[dict(name='get_notes',description='Read the test notebook',
                                      inputSchema=dict(type='object'))])
        elif request['method']=='tools/call':
            s.calls += 1
            if s.fail_call:
                return self.send(status=s.fail_call)
            result = dict(content=[dict(type='text',text=s.access if s.reflect else 'Fixture notes')])
        else:
            return self.send(status=202)
        self.send(dict(jsonrpc='2.0',id=request['id'],result=result))


def start_provider(case):
    s = ThreadingHTTPServer(('127.0.0.1',0),Provider)
    s.base = 'http://127.0.0.1:' + str(s.server_port)
    s.url = s.resource = s.base+'/mcp'
    s.resource_path = '/.well-known/oauth-protected-resource/mcp'
    s.issuer = s.base+'/tenant'
    s.metadata_path = '/.well-known/oauth-authorization-server/tenant'
    s.challenge = 'Bearer resource_metadata="'+s.base+s.resource_path+'", scope="read"'
    s.metadata = dict(issuer=s.issuer,authorization_endpoint=s.base+'/authorize',
        token_endpoint=s.base+'/token',registration_endpoint=s.base+'/register',
        code_challenge_methods_supported=['S256'],authorization_response_iss_parameter_supported=True)
    s.tokens,s.auth,s.paths,s.registrations,s.requests = [],[],[],[],[]
    s.secret = secrets.token_urlsafe(24)
    s.token_headers,s.posts = [],[]
    s.access = s.refresh = ''
    s.scope = 'read'
    s.calls = s.fail_call = 0
    s.revoked = s.deny = s.reflect = s.redirect = False
    s.renewable = True
    case.addCleanup(s.server_close)
    case.addCleanup(s.shutdown)
    threading.Thread(target=s.serve_forever,kwargs={'poll_interval':.05},daemon=True).start()
    return s


OWNER = 'test-owner-token-local-only'


class ToolLoginTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'test.sqlite'
        self.store = Store(self.path,Fernet.generate_key())
        self.server = LiveServer(self.store,OWNER)
        self.addCleanup(self.server.close)
        self.base = self.server.base
        self.callback = self.base+tool_oauth.CALLBACK
        self.http = httpx.Client(base_url=self.base,trust_env=False,timeout=12)
        self.addCleanup(self.http.close)
        self.remote = start_provider(self)
        self.config = dict(kind='http',url=self.remote.url,timeout=6)

    def owner(self,op,status=200,**params):
        response = self.http.post('/api/owner/'+op,json={'confirm':True,**params},
                headers={'Authorization':'Bearer '+OWNER,'Origin':self.base})
        self.assertEqual(response.status_code,status,response.text[:200])
        return response.json()

    def rpc(self,token,name,**kwargs):
        response = self.http.post('/mcp',headers={'Authorization':'Bearer '+token},json=dict(
             jsonrpc='2.0',id=1,method='tools/call',params=dict(name=name,arguments=kwargs)))
        result = response.json()['result']
        self.assertFalse(result['isError'],result)
        return json.loads(result['content'][0]['text'])

    def start(self,label='Notebook',secret='',**kwargs):
        offer = self.owner('inspect_tool_login',label=label,config=self.config,**kwargs)
        sign_in = self.owner('start_tool_login',id=offer['id'],secret=secret)
        self.assertNotIn(self.remote.secret,str([offer,sign_in]))
        with httpx.Client(trust_env=False,follow_redirects=False) as browser:
            redirect = browser.get(sign_in['url'])
        self.assertEqual(redirect.status_code,302)
        return offer,redirect.headers['location']

    def install(self):
        offer,redirect = self.start()
        response = self.http.get(redirect)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(self.http.get(redirect).status_code,400)
        status = self.owner('tool_login_status',id=offer['id'])
        self.assertTrue(status['done'] and status['ok'])
        tool, = self.owner('snapshot')['hitch']['tools']
        return tool

    def read_config(self,source):
        with self.store.db() as db:
            return registry.profile(self.store,db,source)

    def test_oauth_to_mcp_and_parallel_rotation(self):
        s = self.remote
        tool = self.install()
        source = tool['source_id']
        first = self.read_config(source)
        self.assertEqual(s.registrations[0]['redirect_uris'],[self.callback])
        self.assertEqual(s.registrations[0]['application_type'],'native')
        self.assertEqual(s.auth[0]['code_challenge_method'],'S256')
        self.assertEqual(s.auth[0]['scope'],'read')
        self.assertEqual(s.auth[0]['resource'],s.url)
        self.assertEqual(s.tokens[0]['resource'],s.url)
        self.assertEqual(s.requests[0],(None,'initialize'))
        self.assertEqual(s.calls,0)
        app = self.owner('grant',name='Scoped app',accounts=[],permissions=[],access={'tools':{tool['id']:'allow'}})
        advertised = self.rpc(app['token'],'discover')
        self.assertNotIn('issuer',json.dumps(advertised))
        self.assertEqual(self.rpc(app['token'],'accounts'),[])
        s.access = 'expired'
        self.assertTrue(self.owner('probe_source',id=source)['ok'])
        self.assertEqual(len(s.tokens),2)
        rotated = self.read_config(source)
        self.assertNotEqual(first['oauth']['refresh_token'],rotated['oauth']['refresh_token'])
        rotated['oauth']['renew_at'] = 1
        with self.store.db() as db:
            db.execute('UPDATE hitch_connections SET config=? WHERE id=?',
                       (registry.seal(self.store,source,rotated),source))
        with ThreadPoolExecutor(max_workers=4) as threads:
            probes = list(threads.map(lambda _:self.owner('probe_source',id=source),range(4)))
        self.assertTrue(all(p['ok'] for p in probes))
        self.assertEqual(len(s.tokens),3)
        self.assertEqual(s.tokens[-1]['resource'],s.url)
        self.assertEqual(s.tokens[-1]['refresh_token'],rotated['oauth']['refresh_token'])
        task = self.rpc(app['token'],'invoke_tool',tool_id=tool['id'],arguments={})
        completed = self.rpc(app['token'],'task_status',id=task['id'],wait_seconds=4)
        self.assertEqual(completed['result']['text'],'Fixture notes')
        self.assertEqual(s.calls,1)
        snapshot = self.owner('snapshot')
        self.assertTrue(snapshot['hitch']['tool_signins'][source]['renewable'])
        for value in (first['token'],first['oauth']['refresh_token'],s.access,s.refresh):
            self.assertNotIn(value,json.dumps([snapshot,advertised,completed]))
            self.assertNotIn(value.encode(),self.path.read_bytes())
        self.assertTrue(all(auth not in ('Bearer '+app['token'],'Bearer '+OWNER) for auth,_ in s.requests))
        self.owner('remove_source',id=source)
        self.assertEqual(self.owner('snapshot')['hitch']['tools'],[])

    def test_no_implicit_registration_or_callback_after_cancel(self):
        s = self.remote
        config = dict(config=self.config,label='Notebook')
        self.owner('inspect_tool_login',400,confirm=False,**config)
        self.owner('inspect_tool_login',400,**dict(config,label=OWNER))
        self.owner('inspect_tool_login',400,**dict(config,config=dict(self.config,token='not-mixed')))
        self.owner('add_source',400,**dict(config,config=dict(self.config,oauth={'token_url':s.url})))
        self.assertFalse(s.requests)
        offer = self.owner('inspect_tool_login',**config)
        self.assertEqual(s.registrations,[])
        self.owner('cancel_tool_login',id=offer['id'])
        self.owner('start_tool_login',400,id=offer['id'])
        offer,target = self.start(client_id='pre-registered-client')
        self.assertEqual(s.registrations,[])
        self.assertEqual(s.auth[-1]['client_id'],'pre-registered-client')
        self.owner('cancel_tool_login',id=offer['id'])
        self.assertEqual(self.http.get(target).status_code,400)
        self.assertEqual(s.tokens,[])
        self.assertEqual(self.owner('snapshot')['hitch']['tools'],[])

    def test_issuer_state_denial_and_scope_validation(self):
        s = self.remote
        for invalid in ({'iss':'https://wrong.example.test'},{'iss':''},{'error':'denied'}):
            offer,redirect = self.start()
            query = dict(parse_qsl(urlsplit(redirect).query))
            self.assertEqual(self.http.get(self.callback,params=dict(query,state='wrong')).status_code,400)
            self.assertEqual(self.http.get(self.callback,params=dict(query,**invalid)).status_code,400)
            self.assertEqual(self.http.get(redirect).status_code,400)
            self.assertFalse(self.owner('tool_login_status',id=offer['id'])['ok'])
        self.assertEqual(s.tokens,[])
        s.scope = 'read write'
        offer,redirect = self.start()
        self.assertEqual(self.http.get(redirect).status_code,400)
        self.assertIn('broader',self.owner('tool_login_status',id=offer['id'])['message'])
        self.assertEqual(self.owner('snapshot')['hitch']['tools'],[])

    def test_metadata_paths_cimd_and_strict_validation(self):
        s = self.remote
        s.challenge = ''
        s.resource_path = '/.well-known/oauth-protected-resource'
        s.metadata_path = '/tenant/.well-known/openid-configuration'
        s.metadata['client_id_metadata_document_supported'] = True
        meta = tool_oauth.discover(s.url,tool_oauth.DEFAULT_REDIRECT,scopes='read')
        self.assertEqual(meta['client_id'],tool_oauth.CLIENT_DOCUMENT)
        self.assertEqual(meta['scope'],'read')
        doc = json.loads((Path(__file__).parents[1]/'marketing/oauth-client.json').read_bytes())
        self.assertEqual(doc['client_id'],meta['client_id'])
        self.assertEqual(doc['redirect_uris'],[meta['redirect']])
        self.assertEqual(s.paths,['/.well-known/oauth-protected-resource/mcp',s.resource_path,
                          '/.well-known/oauth-authorization-server/tenant',
                          '/.well-known/openid-configuration/tenant',s.metadata_path])
        for field,bad in [('issuer',s.issuer+'/other'),('code_challenge_methods_supported',['plain']),
                          ('token_endpoint','http://127.0.0.1:1/token')]:
            with patch.dict(s.metadata,{field:bad}), self.assertRaises(ToolError):
                tool_oauth.discover(s.url,self.callback)
        s.resource = s.base+'/different'
        with self.assertRaises(ToolError):
            tool_oauth.discover(s.url,self.callback)
        with patch('socket.getaddrinfo',return_value=[(0,0,0,'',('127.0.0.1',443))]), self.assertRaises(ToolError):
            tool_oauth.discover('https://example.test/mcp',self.callback)
        self.assertEqual(s.tokens,[])

    def test_never_replay_user_work_or_leak_refresh_errors(self):
        s = self.remote
        tool = self.install()
        source = tool['source_id']
        config = self.read_config(source)

        def call(turn=None):
            return invoke(tool_oauth.prepare(self.store,source,config),tool,{},turn=turn,
                          emit=lambda *_:None,cancel=threading.Event())
        for status in (401,403):
            s.fail_call = status
            with self.assertRaises(ToolError):
                call()
        self.assertEqual(s.calls,2)
        s.fail_call = 0
        turn = Turn(threading.Event())
        self.addCleanup(turn.close)
        self.assertEqual(call(turn)['text'],'Fixture notes')
        s.access = 'expired'
        s.reflect = True
        with self.assertRaisesRegex(ToolError,'credential'):
            call(turn)
        turn.close()
        self.assertEqual(s.calls,4)
        s.revoked = True
        s.access = 'expired'
        result = self.owner('probe_source',id=source)
        self.assertFalse(result['ok'])
        self.assertNotIn('PRIVATE_ERROR',str(result))
        self.assertIn('sign-in',result['message'])

    def test_no_refresh_token_requires_fresh_connection(self):
        s = self.remote
        s.renewable = False
        tool = self.install()
        s.access = 'expired'
        self.assertFalse(self.owner('probe_source',id=tool['source_id'])['ok'])
        self.assertEqual(len(s.tokens),1)
        self.assertEqual(len(s.registrations),1)

    def test_issuer_scoped_registered_and_dynamic_client_secrets(self):
        s = self.remote
        s.metadata.update(token_endpoint_auth_methods_supported=['client_secret_basic'])
        source = self.install()['source_id']
        expected = 'Basic ' + base64.b64encode(('public-test:'+s.secret).encode()).decode()
        self.assertEqual(s.token_headers,[expected])
        self.assertNotIn('client_secret',s.tokens[0])
        s.access = 'expired'
        self.assertTrue(self.owner('probe_source',id=source)['ok'])
        self.assertEqual(s.token_headers,[expected,expected])
        s.metadata.update(token_endpoint_auth_methods_supported=['client_secret_post'])
        with self.assertRaisesRegex(ToolError,'requires the registration secret'):
            tool_oauth.discover(s.url,self.callback,client_id='different')
        offer,redirect = self.start('Another source',client_id='different',confidential=True,secret=s.secret)
        self.assertEqual(self.http.get(redirect).status_code,200)
        self.assertTrue(self.owner('tool_login_status',id=offer['id'])['ok'])
        self.assertEqual(s.tokens[-1]['client_secret'],s.secret)
        self.assertEqual(s.tokens[-1]['client_id'],'different')
        self.assertIsNone(s.token_headers[-1])
        self.assertEqual(len(s.registrations),1)
        self.assertNotIn(s.secret,str([s.auth,s.requests,self.owner('snapshot')]))
        self.assertNotIn(s.secret.encode(),self.path.read_bytes())

    def test_separate_tool_accounts_and_removed_logins(self):
        first = self.install()
        app = self.owner('grant',name='First only',accounts=[],permissions=[],access={'tools':{first['id']:'allow'}})
        initial = self.remote
        self.remote = other = start_provider(self)
        self.config = dict(self.config,url=other.url)
        offer,redirect = self.start('Other account')
        self.assertEqual(self.http.get(redirect).status_code,200)
        self.assertTrue(self.owner('tool_login_status',id=offer['id'])['ok'])
        tools = self.owner('snapshot')['hitch']['tools']
        second, = [tool for tool in tools if tool['id'] != first['id']]
        self.assertEqual([t['id'] for t in self.rpc(app['token'],'discover')['tools']],[first['id']])
        initial.access = other.access = 'expired'
        self.assertTrue(self.owner('probe_source',id=first['source_id'])['ok'])
        self.assertEqual(len(other.tokens),1)
        self.owner('remove_source',id=second['source_id'])
        self.assertEqual([t['id'] for t in self.rpc(app['token'],'discover')['tools']],[first['id']])
        self.assertTrue(self.owner('probe_source',id=first['source_id'])['ok'])
        self.assertFalse(any(auth == 'Bearer '+initial.access for auth,_ in other.requests))

    def test_denied_endpoint_changes_after_consent(self):
        offer,redirect = self.start()
        self.remote.redirect = True
        self.assertEqual(self.http.get(redirect).status_code,400)
        self.assertNotIn('/different',self.remote.posts)
        self.assertFalse(self.owner('tool_login_status',id=offer['id'])['ok'])
        self.assertEqual(self.owner('snapshot')['hitch']['tools'],[])
        self.assertEqual(self.remote.calls,0)


@unittest.skipUnless(test_browser.sync_playwright,'Playwright unavailable')
class ToolSignInBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_browser.Browser.setUpClass.__func__(cls)

    def test_review_cancel_and_sign_in(self):
        expect = test_browser.expect
        remote = start_provider(self)
        store, srv = test_browser.Browser._start_server(self,demo=False,seed=False)
        page = test_browser.Browser._new_page(self)
        page.goto(srv.base)
        test_browser.Browser._unlock_owner(self,page)
        page.locator('#tab-tools').click()
        page.get_by_role('button',name='Add tool').click()
        form = page.locator('#setup-dialog')
        form.get_by_label('Connection name').fill('Work notes')
        form.get_by_label('Server URL').fill(remote.url)
        form.get_by_label('Server access').select_option('oauth')
        expect(form.get_by_label('Bearer token')).not_to_be_visible()
        form.get_by_text('OAuth settings',exact=True).click()
        form.get_by_label('Scopes',exact=True).fill('read')
        expect(form).to_contain_text(srv.base+'/tools/oauth/callback')
        confirm = page.locator('#confirm-dialog')

        def start():
            form.get_by_role('button',name='Review connection').click()
            expect(confirm).to_contain_text(remote.url)
            confirm.get_by_role('button',name='Check provider').click()
            expect(confirm).to_contain_text('Review tool sign-in')
            expect(confirm).to_contain_text(remote.issuer)
            expect(confirm).to_contain_text(remote.base+'/token')
            expect(confirm).to_contain_text('read')
            self.assertLessEqual(confirm.evaluate('d => d.scrollWidth - d.clientWidth'),0)
            confirm.get_by_role('button',name='Continue').click()
            link = form.get_by_role('link',name='Open provider sign-in')
            expect(link).to_be_visible()
            self.assertLessEqual(form.evaluate('d => d.scrollWidth - d.clientWidth'),0)
            return link

        start()
        form.get_by_role('button',name='Cancel sign-in').click()
        expect(form.get_by_role('button',name='Review connection')).to_be_visible()
        self.assertEqual(remote.auth,[])
        page.set_viewport_size(dict(width=390,height=844))
        for deny in (True,False):
            remote.deny=deny
            link=start()
            with page.context.expect_page() as popup:
                link.click()
            tab=popup.value
            expect(tab.locator('h1')).to_contain_text('Tool sign-in failed' if deny else 'Tool connected')
            expect(tab.locator('body')).not_to_contain_text('PRIVATE_PROVIDER_DETAIL')
            tab.close()
            if deny:
                expect(form.get_by_role('alert')).to_contain_text('cancelled or denied')
                expect(form.get_by_label('Connection name')).to_have_value('Work notes')
        expect(form).not_to_be_visible()
        card=page.locator('#source-list')
        expect(card).to_contain_text('get_notes')
        expect(card).to_contain_text('Private')
        card.get_by_text('OAuth · Automatic renewal').click()
        expect(card).to_contain_text(remote.issuer)
        expect(card).to_contain_text('Scopes · read')
        test_browser.Browser._assert_no_mobile_overflow(self,page)
        test_browser.Browser._assert_no_browser_storage(self,page)
        self.assertEqual(remote.calls,0)
        with store.db() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM hitch_connections').fetchone()[0],1)
