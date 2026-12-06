import os,json,hmac, pathlib, argparse, getpass
from cryptography.fernet import Fernet
from .store import Store,Denied
from .adapters import ProviderError,CAPABILITIES

TOOLS=[
 ('accounts','List permitted account identities and capabilities',{},[]),
 ('search','Search allowed accounts; return per-account status and cursors',{'query':{'type':'string'},'accounts':{'type':'array','items':{'type':'string'}},'cursors':{'type':'object','additionalProperties':{'type':'string'}}},[]),
 ('read','Read exact source account and native item',{'account_id':{'type':'string'},'native_id':{'type':'string'}},['account_id','native_id']),
 ('propose_action','Prepare reply or issue comment for owner approval. Never sends directly.',{'account_id':{'type':'string'},'native_id':{'type':'string'},'action':{'type':'string','enum':['reply','comment']},'body':{'type':'string'}},['account_id','native_id','action','body'])
]
def dispatch(s,g,name,a):
    if not isinstance(a,dict): raise ValueError('Invalid arguments')
    if name=='accounts': return s.accounts(g)
    if name=='search': return s.search(g,a.get('query',''),a.get('accounts'),a.get('cursors'))
    if name=='read': return s.read(g,a['account_id'],a['native_id'])
    if name=='propose_action': return s.propose(g,a['account_id'],a['native_id'],a['action'],a['body'])
    raise ValueError('Unknown operation')

from html import escape
from urllib.parse import urlsplit, parse_qsl, urlencode, urlunsplit, unquote
import base64, secrets, logging, threading, time
import uvicorn
from pydantic import AnyHttpUrl
from jsonschema import validate as validate_schema, ValidationError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, HTMLResponse, RedirectResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import FormData
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from mcp.server.auth.handlers.authorize import AuthorizationHandler
from mcp.server.auth.handlers.token import TokenHandler
from mcp.server.auth.handlers.register import RegistrationHandler
from mcp.server.auth.handlers.revoke import RevocationHandler
from mcp.server.auth.middleware.client_auth import ClientAuthenticator
from mcp.server.auth.settings import ClientRegistrationOptions, RevocationOptions
from mcp.server.auth.routes import build_metadata, create_protected_resource_routes
from .mcp_auth import BrokerAuth, SCOPE, is_cimd_client_id
from .oauth import OAuth
from .backup import backup_installation, restore_installation, verify_backup

MODERN='2026-07-28'
LEGACY=('2025-11-25','2025-06-18','2025-03-26')
VERSIONS=[MODERN,*LEGACY]
INFO={'name':'EverythingMCP','version':'1.1.0'}
MAX_BODY=1_000_000
BASE_CSP="default-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
PREFIX='io.modelcontextprotocol/'
_PKG_STATIC=pathlib.Path(__file__).with_name('static')
_REPO_STATIC=pathlib.Path(__file__).parents[1]/'static'
STATIC=_PKG_STATIC if _PKG_STATIC.is_dir() else _REPO_STATIC

class RateLimiter:
    def __init__(self,limit,window=60):
        self.limit=limit; self.window=window; self.hits={}; self.lock=threading.Lock()
    def allow(self,key,record=True):
        now_ts=time.monotonic(); cutoff=now_ts-self.window
        with self.lock:
            if len(self.hits)>4096:
                self.hits={k:[t for t in v if t>cutoff] for k,v in self.hits.items()}
                self.hits={k:v for k,v in self.hits.items() if v}
            bucket=[t for t in self.hits.get(key,()) if t>cutoff]
            if len(bucket)>=self.limit:
                self.hits[key]=bucket
                retry=max(1,int(self.window-(now_ts-bucket[0]))+1)
                return False,retry
            if record: bucket.append(now_ts)
            self.hits[key]=bucket
            return True,0

def bearer(request):
    value=request.headers.get('Authorization','')
    return value[7:] if value[:7].lower()=='bearer ' else ''

def rpc_error(ident,code,msg,status=200,data=None):
    error={'code':code,'message':msg}
    if data is not None: error['data']=data
    return JSONResponse({'jsonrpc':'2.0','id':ident,'error':error},status)

def message_result(data,modern):
    if modern: data={'resultType':'complete',**data}
    return data

def header_decode(value):
    if value and value.startswith('=?base64?') and value.endswith('?='):
        try: return base64.b64decode(value[9:-2],validate=True).decode('utf-8')
        except (ValueError,UnicodeError): return None
    return value

def tool_defs(grant):
    result=[]
    for name,desc,props,required in TOOLS:
        if name=='search' and 'search' not in grant['permissions']: continue
        if name=='read' and 'read' not in grant['permissions']: continue
        if name=='propose_action' and not set(grant['permissions'])&{'reply','comment'}: continue
        # Do not make destructive-action claims for a proposal tool.
        result.append({'name':name,'description':desc,'inputSchema':{'type':'object','properties':props,'required':required,'additionalProperties':False},'annotations':{'readOnlyHint':name!='propose_action'}})
    return result

def mcp_response(request,store,grant,body):
    if not isinstance(body,dict) or body.get('jsonrpc')!='2.0' or not isinstance(body.get('method'),str):
        return rpc_error(None,-32600,'Invalid JSON-RPC request',400)
    method=body['method']; ident=body.get('id'); p=body.get('params',{})
    if not isinstance(p,dict) or ('id' in body and (isinstance(ident,bool) or not isinstance(ident,(str,int)))):
        return rpc_error(None,-32600,'Invalid JSON-RPC request',400)
    meta=p.get('_meta',{})
    if not isinstance(meta,dict): return rpc_error(ident,-32602,'Invalid metadata',400)
    version_header=request.headers.get('MCP-Protocol-Version')
    modern=(method=='server/discover' or PREFIX+'protocolVersion' in meta or (version_header is not None and version_header not in LEGACY and method!='initialize'))
    if modern:
        version=meta.get(PREFIX+'protocolVersion')
        if not isinstance(version,str) or version!=version_header or request.headers.get('Mcp-Method')!=method:
            return rpc_error(ident,-32020,'Required MCP headers are missing or do not match the request body',400)
        if version!=MODERN:
            return rpc_error(ident,-32022,'Unsupported protocol version',400,{'supported':VERSIONS,'requested':version})
        ci=meta.get(PREFIX+'clientInfo'); cc=meta.get(PREFIX+'clientCapabilities')
        if not isinstance(ci,dict) or not isinstance(ci.get('name'),str) or not isinstance(ci.get('version'),str) or not isinstance(cc,dict):
            return rpc_error(ident,-32602,'Missing or invalid client metadata',400)
        if method in ('tools/call','prompts/get','resources/read') and (not request.headers.get('Mcp-Name') or header_decode(request.headers.get('Mcp-Name'))!=p.get('uri' if method=='resources/read' else 'name')):
            return rpc_error(ident,-32020,'Mcp-Name is missing or does not match request body',400)
        if 'id' not in body: return Response(status_code=400)
    elif version_header and version_header not in LEGACY:
        return rpc_error(ident,-32600,'Unsupported legacy protocol version',400)
    elif 'id' not in body:
        return Response(status_code=202) if method in ('notifications/initialized','notifications/cancelled') else Response(status_code=400)
    if modern and method=='server/discover':
        result={'supportedVersions':VERSIONS,'capabilities':{'tools':{}},'_meta':{PREFIX+'serverInfo':INFO},'instructions':'Account-scoped search, read and human-approved action proposals.'}
    elif not modern and method=='initialize':
        version=p.get('protocolVersion')
        result={'protocolVersion':version if version in LEGACY else LEGACY[0],'capabilities':{'tools':{}},'serverInfo':INFO}
    elif method=='ping': result={}
    elif method=='tools/list': result={'tools':tool_defs(grant)}
    elif method=='tools/call':
        try:
            definition=next((x for x in tool_defs(grant) if x['name']==p.get('name')),None)
            if not definition: raise Denied('Tool is not available to this grant')
            arguments=p.get('arguments',{})
            validate_schema(arguments,definition['inputSchema'])
            data=dispatch(store,grant,p['name'],arguments)
            result={'content':[{'type':'text','text':json.dumps(data,ensure_ascii=False)}],'isError':False}
        except ValidationError: result={'content':[{'type':'text','text':'Invalid tool arguments; use the tool input schema'}],'isError':True}
        except (Denied,ValueError,KeyError,ProviderError) as e: result={'content':[{'type':'text','text':str(e)}],'isError':True}
        except Exception: result={'content':[{'type':'text','text':'Operation failed'}],'isError':True}
    else: return rpc_error(ident,-32601,'Method not found',404 if modern else 200)
    return JSONResponse({'jsonrpc':'2.0','id':ident,'result':message_result(result,modern)})

def create_app(store,admin,origin,allowed_origins=(),cimd_fetcher=None):
    auth=BrokerAuth(store,origin,cimd_fetcher=cimd_fetcher)
    provider_oauth=OAuth(store,origin)
    issuer=AnyHttpUrl(auth.issuer)
    options=ClientRegistrationOptions(enabled=True,valid_scopes=[SCOPE],default_scopes=[SCOPE])
    metadata=build_metadata(issuer,None,options,RevocationOptions(enabled=True)).model_dump(mode='json',exclude_none=True)
    metadata['token_endpoint_auth_methods_supported']=['none','client_secret_basic','client_secret_post']
    metadata['revocation_endpoint_auth_methods_supported']=['none','client_secret_basic','client_secret_post']
    metadata['authorization_response_iss_parameter_supported']=True
    metadata['client_id_metadata_document_supported']=True
    client_auth=ClientAuthenticator(auth)
    sdk_auth=AuthorizationHandler(auth)
    sdk_token=TokenHandler(auth,client_auth)
    sdk_register=RegistrationHandler(auth,options)
    sdk_revoke=RevocationHandler(auth,client_auth)
    remote=urlsplit(origin).scheme=='https'
    owner_fail_limiter=RateLimiter(10,60)
    register_limiter=RateLimiter(20,60)
    oauth_limiter=RateLimiter(120,60)
    api_limiter=RateLimiter(240,60)
    class TooManyRequests(Exception):
        def __init__(self,retry): self.retry=retry
    def client_key(request):
        return request.client.host if request.client else 'unknown'
    def owner(request):
        key=client_key(request)
        allowed,retry=owner_fail_limiter.allow(key,record=False)
        if not allowed: raise TooManyRequests(retry)
        if not admin or not hmac.compare_digest(bearer(request).encode(),admin.encode()):
            owner_fail_limiter.allow(key,record=True)
            raise Denied('Owner authentication required')
    def unauthorized():
        return JSONResponse({'error':'invalid_token'},401,headers={'WWW-Authenticate':f'Bearer resource_metadata="{origin}/.well-known/oauth-protected-resource/mcp", scope="{SCOPE}"'})
    def auth_error(error='invalid_request',message='Invalid request'):
        return JSONResponse({'error':error,'error_description':message},400)
    async def json_input(request):
        if request.headers.get('Content-Type','').split(';')[0]!='application/json': raise ValueError('JSON required')
        data=await request.json()
        return data
    async def metadata_route(request): return JSONResponse(metadata)
    async def authorize(request):
        # Reject duplicate parameters and non-S256 challenges before delegating.
        fields=request.query_params if request.method=='GET' else await request.form()
        if len(fields.multi_items())!=len(fields) or fields.get('code_challenge_method')!='S256':
            return auth_error(message='Unique parameters and S256 PKCE required')
        response=await sdk_auth.handle(request)
        location=response.headers.get('location')
        # Add the RFC 9207 issuer to validated error redirects produced by the SDK.
        if response.status_code==302 and location and not location.startswith(auth.issuer+'consent?'):
            parts=urlsplit(location); pairs=parse_qsl(parts.query,keep_blank_values=True)
            if any(k=='error' for k,v in pairs):
                pairs=[(k,v) for k,v in pairs if k!='iss']+[('iss',auth.issuer)]
                response.headers['location']=urlunsplit(parts._replace(query=urlencode(pairs)))
        return response
    async def form_auth(request):
        if request.headers.get('content-type','').split(';')[0]!='application/x-www-form-urlencoded':
            return auth_error(message='Form-encoded request required')
        form=await request.form()
        if len(form.multi_items())!=len(form): return auth_error(message='Duplicate OAuth parameter')
        # SDK supports Basic credentials but expects client_id in the form; normalize standard Basic requests.
        header=request.headers.get('Authorization','')
        if header.startswith('Basic '):
            try:
                cid=unquote(base64.b64decode(header[6:],validate=True).decode().split(':',1)[0])
                if form.get('client_secret') or (form.get('client_id') and not hmac.compare_digest(str(form['client_id']).encode(),cid.encode())):
                    return auth_error(message='Conflicting client authentication')
                if not form.get('client_id'): request._form=FormData([*form.multi_items(),('client_id',cid)])
            except (ValueError,UnicodeError): return auth_error(message='Invalid client authentication')
        return None
    async def token(request):
        err=await form_auth(request)
        if err: return err
        form=await request.form()
        if form.get('resource')!=auth.resource: return auth_error('invalid_target','The resource must be the configured MCP endpoint')
        if form.get('grant_type')=='authorization_code':
            import re
            if not re.fullmatch(r'[A-Za-z0-9._~-]{43,128}',str(form.get('code_verifier',''))):
                return auth_error(message='Invalid PKCE verifier')
        return await sdk_token.handle(request)
    async def register(request):
        try:
            if request.headers.get('Content-Type','').split(';')[0]!='application/json': return auth_error()
            return await sdk_register.handle(request)
        except (ValueError,TypeError): return auth_error('invalid_client_metadata')
    async def revoke(request):
        err=await form_auth(request)
        if err: return err
        form=await request.form()
        if 'client_secret' not in form: request._form=FormData([*form.multi_items(),('client_secret','')])
        return await sdk_revoke.handle(request)
    async def consent(request):
        handle=request.query_params.get('request','')
        try:
            unlocked=False
            if request.method=='POST':
                if request.headers.get('Origin')!=origin: return auth_error(message='Consent origin denied')
                if request.headers.get('content-type','').split(';')[0]!='application/x-www-form-urlencoded': return auth_error(message='Consent form required')
                fields=await request.form()
                if any(len(fields.getlist(k))>1 for k in ('request','csrf','owner_token','decision')): return auth_error(message='Duplicate consent field')
                handle=str(fields.get('request',''))
                csrf=str(fields.get('csrf','')); cookie=request.cookies.get('emcp_consent','')
                if not handle or not csrf or not cookie or not hmac.compare_digest(csrf.encode(),cookie.encode()):
                    return auth_error(message='Invalid consent session')
                decision=fields.get('decision')
                if decision=='unlock':
                    key=client_key(request)
                    allowed,retry=owner_fail_limiter.allow(key,record=False)
                    if not allowed:
                        return HTMLResponse('<h1>Too many attempts</h1><p>Try again shortly.</p>',429,headers={'Retry-After':str(retry)})
                    if not admin or not hmac.compare_digest(str(fields.get('owner_token','')).encode(),admin.encode()):
                        owner_fail_limiter.allow(key,record=True)
                        return HTMLResponse('<h1>Owner authentication failed</h1><p>Go back and try again.</p>',401)
                    unlocked=True
                elif decision in ('approve','deny'):
                    try:
                        proof=json.loads(store.crypto.decrypt(request.cookies.get('emcp_owner_consent','').encode(),ttl=180))
                        if proof!={'request':handle,'csrf':csrf}: raise ValueError()
                    except Exception: return auth_error(message='Owner consent session expired')
                    client_id,params=auth.consent_info(handle); client=await auth.get_client(client_id)
                    if client is None: raise Denied('Client registration missing')
                    url=auth.finish_consent(handle,client,fields.getlist('account'),fields.getlist('permission'),decision=='approve')
                    result=RedirectResponse(url,status_code=303)
                    for name in ('emcp_consent','emcp_owner_consent'): result.delete_cookie(name,path='/consent')
                    return result
                else: return auth_error(message='Explicit consent decision required')
            client_id,params=auth.consent_info(handle); client=await auth.get_client(client_id)
            if client is None: raise Denied('Client registration missing')
            csrf=secrets.token_urlsafe(32)
            if unlocked:
                checks=''.join(f'<label class="consent-choice"><input name="account" type="checkbox" value="{escape(a["id"],quote=True)}"> {escape(a["label"])} · {escape(a["identity"])} <small>{escape(a["mode"])}</small></label>' for a in store.accounts())
                perms=''.join(f'<label class="consent-choice"><input name="permission" type="checkbox" value="{p}"'+(' checked' if p in ('search','read') else '')+f'> {p}</label>' for p in ('search','read','reply','comment'))
                note='Live writes are disabled in read-only mode.' if not store.live_writes else 'Reply and comment permissions only allow proposals. An owner must still approve each consequential write.'
                form=f'<h2>Accounts</h2>{checks}<h2>Operations</h2>{perms}<p>{escape(note)}</p><div class="row"><button name="decision" value="deny">Deny access</button><button class="primary" name="decision" value="approve">Authorize selected access</button></div>'
            else:
                form='<p>Unlock as the deployment owner before account identities or permissions are displayed.</p><label>Owner token<input type="password" name="owner_token" autocomplete="off" required></label><button class="primary" name="decision" value="unlock">Unlock consent</button>'
            template=(STATIC/'consent.html').read_text(encoding='utf-8')
            badge='HTTPS METADATA CLIENT (CIMD)' if is_cimd_client_id(client_id) else 'UNVERIFIED CLIENT NAME (DCR)'
            replacements={'CLIENT_BADGE':badge,'CLIENT_NAME':escape(client.client_name or 'Unnamed client'),'CLIENT_ID':escape(client_id),'REDIRECT':escape(str(params.redirect_uri)),'RESOURCE':escape(auth.resource),'HANDLE':escape(handle,quote=True),'CSRF':csrf,'FORM':form}
            import re
            html=re.sub(r'\{\{([A-Z_]+)\}\}',lambda m:replacements[m.group(1)],template)
            callback=urlsplit(str(params.redirect_uri)); callback_origin=f'{callback.scheme}://{callback.netloc}'
            # Browser form-action may also govern redirects after POST. Permit only the exact
            # registered callback origin, and keep referrers within the broker origin.
            result=HTMLResponse(html,headers={'Content-Security-Policy':BASE_CSP+"; form-action 'self' "+callback_origin,'Referrer-Policy':'same-origin'})
            result.set_cookie('emcp_consent',csrf,max_age=600,httponly=True,secure=remote,samesite='strict',path='/consent')
            if unlocked:
                proof=store.crypto.encrypt(json.dumps({'request':handle,'csrf':csrf}).encode()).decode()
                result.set_cookie('emcp_owner_consent',proof,max_age=180,httponly=True,secure=remote,samesite='strict',path='/consent')
            else: result.delete_cookie('emcp_owner_consent',path='/consent')
            return result
        except (Denied,ValueError):
            return HTMLResponse('<h1>Authorization unavailable</h1><p>Request expired or invalid. Retry from your MCP client.</p>',400)
    async def mcp_endpoint(request):
        t=bearer(request)
        try:
            # The hosted HTTPS endpoint accepts audience-bound OAuth access tokens only.
            if remote and not t.startswith('emcp_at_'): return unauthorized()
            grant=auth.authenticate_mcp(t)
        except Denied: return unauthorized()
        if request.method!='POST': return JSONResponse({'error':'Use POST'},405,headers={'Allow':'POST'})
        try: body=await json_input(request)
        except (ValueError,TypeError): return rpc_error(None,-32700,'Invalid JSON',400)
        return await run_in_threadpool(mcp_response,request,store,grant,body)
    async def owner_api(request):
        try:
            owner(request)
            a=await json_input(request)
            op=request.path_params['op']
            if op=='status': data={'demo':store.demo,'live_writes':store.live_writes}
            elif op=='accounts': data=store.accounts()
            elif op=='grants': data=store.grants()
            elif op=='oauth_start': data={'url':provider_oauth.start(a['provider'],a['label'],a.get('write',False))}
            elif op=='connect': data={'id':await run_in_threadpool(store.connect,a['provider'],a['label'],a['token'],a.get('write',False))}
            elif op=='disconnect': data=await run_in_threadpool(store.disconnect,a['id'])
            elif op=='grant': data=store.create_grant(a['name'],a['accounts'],a['permissions'])
            elif op=='revoke': store.revoke(a['id']); data={'ok':True}
            elif op=='pending': data=store.pending()
            elif op=='approve': data=await run_in_threadpool(store.approve,a['id'])
            elif op=='reject': data=await run_in_threadpool(store.reject,a['id'])
            elif op=='audit': data=store.audit_log(a.get('limit',50))
            elif op=='purge': data=await run_in_threadpool(store.purge_expired,True)
            else: return JSONResponse({'error':'Not found'},404)
            return JSONResponse(data)
        except TooManyRequests as e: return JSONResponse({'error':'Too many failed owner authentication attempts'},429,headers={'Retry-After':str(e.retry)})
        except Denied as e: return JSONResponse({'error':str(e)},401)
        except (ValueError,KeyError,TypeError,ProviderError) as e: return JSONResponse({'error':str(e) if isinstance(e,(ProviderError,ValueError)) else 'Invalid request or unavailable item'},400)
        except Exception: return JSONResponse({'error':'Internal operation failed'},500)
    async def api(request):
        try:
            grant=store.auth(bearer(request))
            a=await json_input(request)
            return JSONResponse(await run_in_threadpool(dispatch,store,grant,request.path_params['op'],a))
        except Denied as e: return JSONResponse({'error':str(e)},401)
        except (ValueError,KeyError,TypeError,ProviderError) as e: return JSONResponse({'error':str(e) if isinstance(e,ProviderError) else 'Invalid request or unavailable item'},400)
        except Exception: return JSONResponse({'error':'Internal operation failed'},500)
    async def callback(request):
        if store.demo:
            return JSONResponse({'error':'Live account connections are disabled in demo mode'},403)
        try:
            await run_in_threadpool(provider_oauth.finish,request.path_params['provider'],request.query_params.get('state',''),request.query_params.get('code',''))
            return Response('Account connected. Close this tab and refresh the owner console.',media_type='text/plain')
        except Exception: return JSONResponse({'error':'Provider connection failed or expired; retry from owner console'},400)
    async def healthz(request):
        return JSONResponse({'status':'ok'})
    async def static_file(request):
        file={'/':'accounts.html','/preview':'accounts.html','/console':'index.html','/app.js':'app.js','/style.css':'style.css'}[request.url.path]
        media_type={'.html':'text/html','.js':'text/javascript','.css':'text/css'}[pathlib.Path(file).suffix]
        return Response((STATIC/file).read_bytes(),media_type=media_type)

    routes=[
        Route('/healthz',healthz,methods=['GET']),
        Route('/.well-known/oauth-authorization-server',metadata_route),
        *create_protected_resource_routes(AnyHttpUrl(auth.resource),[issuer],[SCOPE],resource_name='EverythingMCP'),
        Route('/authorize',authorize,methods=['GET','POST']),
        Route('/token',token,methods=['POST']),
        Route('/register',register,methods=['POST']),
        Route('/revoke',revoke,methods=['POST']),
        Route('/consent',consent,methods=['GET','POST']),
        Route('/mcp',mcp_endpoint,methods=['GET','POST','DELETE']),
        Route('/api/owner/{op}',owner_api,methods=['POST']),
        Route('/api/{op}',api,methods=['POST']),
        Route('/oauth/callback/{provider}',callback),
        Mount('/ui',app=StaticFiles(directory=STATIC/'ui')),
        *[Route(path,static_file) for path in ('/','/preview','/console','/app.js','/style.css')]
    ]
    app=Starlette(routes=routes)
    app.state.auth=auth
    # Never trust a forwarded host supplied by a client; enforce configured public host.
    async def guard(request,call_next):
        try:
            path=request.url.path
            expected=urlsplit(origin).netloc
            incoming=request.headers.get('origin')
            strict=path.startswith('/api/') or path=='/consent'
            origins={origin} if strict else {origin,*allowed_origins}
            if request.headers.get('host')!=expected or (incoming is not None and incoming not in origins):
                response=JSONResponse({'error':'Host or origin denied'},403)
            else:
                key=client_key(request)
                limiter=None
                if path=='/register' and request.method=='POST': limiter=register_limiter
                elif path in ('/authorize','/token','/revoke','/consent'): limiter=oauth_limiter
                elif path=='/mcp' or path.startswith('/api/'): limiter=api_limiter
                allowed,retry=limiter.allow(key) if limiter else (True,0)
                if not allowed:
                    response=JSONResponse({'error':'rate_limit_exceeded','error_description':'Too many requests'},429,headers={'Retry-After':str(retry)})
                elif request.method in ('POST','PUT','PATCH'):
                    # A bounded body protects SDK form and JSON parsing, including chunked requests.
                    size=0; chunks=[]
                    async for chunk in request.stream():
                        size+=len(chunk)
                        if size>MAX_BODY: break
                        chunks.append(chunk)
                    if size>MAX_BODY: response=JSONResponse({'error':'Request too large'},413)
                    else:
                        request._body=b''.join(chunks)
                        response=await call_next(request)
                else: response=await call_next(request)
        except Exception:
            response=JSONResponse({'error':'Internal operation failed'},500)
        response.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','X-Frame-Options':'DENY'})
        if 'Referrer-Policy' not in response.headers: response.headers['Referrer-Policy']='no-referrer'
        if 'Content-Security-Policy' not in response.headers: response.headers['Content-Security-Policy']=BASE_CSP+"; form-action 'self'"
        if remote: response.headers['Strict-Transport-Security']='max-age=31536000'
        return response
    app.add_middleware(BaseHTTPMiddleware,dispatch=guard)
    # CORS is opt-in for explicitly known client web origins. No cross-origin owner authentication.
    if allowed_origins:
        app.add_middleware(CORSMiddleware,allow_origins=list(allowed_origins),allow_methods=['GET','POST','DELETE'],allow_headers=['Authorization','Content-Type','MCP-Protocol-Version','Mcp-Method','Mcp-Name'],expose_headers=['WWW-Authenticate'])
    return app

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--db',default=None,help='SQLite database path (defaults: everythingmcp.sqlite, or everythingmcp-demo.sqlite in --demo)')
    p.add_argument('--key',default=None,help='Fernet key path (defaults: broker.key, or broker-demo.key in --demo)')
    p.add_argument('--port',type=int,default=8765)
    p.add_argument('--demo',action='store_true')
    p.add_argument('--enable-live-writes',action='store_true',help='Opt in to live reply/comment proposals and approvals (disabled by default in beta)')
    p.add_argument('--public-origin',help='Exact HTTPS origin for a reviewed TLS reverse proxy; service remains bound to loopback')
    p.add_argument('--allow-mcp-origin',action='append',default=[],help='Explicit browser client origin (optional)')
    p.add_argument('--backup',metavar='DIR',help='Write verified database and key backup to DIR and exit')
    p.add_argument('--verify-backup',metavar='DIR',help='Verify backup checksums and decryption in DIR and exit')
    p.add_argument('--restore',metavar='DIR',help='Restore database and key from backup DIR and exit')
    p.add_argument('--purge-expired',action='store_true',help='Delete expired pending proposals, OAuth codes, consent rows, and expired/revoked tokens, then vacuum and exit')
    p.add_argument('--force',action='store_true',help='Allow overwriting existing target files during --backup or --restore')
    args=p.parse_args()
    db_path=args.db or ('everythingmcp-demo.sqlite' if args.demo else 'everythingmcp.sqlite')
    key_path=args.key or ('broker-demo.key' if args.demo else 'broker.key')
    if args.backup:
        manifest=backup_installation(db_path,key_path,args.backup,force=args.force)
        print(f"Backup verified and written to {args.backup} (schema v{manifest['schema_version']})")
        return
    if args.verify_backup:
        manifest=verify_backup(args.verify_backup)
        print(f"Backup valid in {args.verify_backup} (schema v{manifest['schema_version']})")
        return
    if args.restore:
        info=restore_installation(args.restore,db_path,key_path,force=args.force)
        print(f"Restored {info['db']} and {info['key']} (schema v{info['schema_version']})")
        return
    if args.purge_expired:
        key=pathlib.Path(key_path)
        if not key.exists() or not pathlib.Path(db_path).exists():
            raise SystemExit('Database or key not found')
        store=Store(db_path,key.read_bytes(),demo=args.demo,live_writes=args.enable_live_writes)
        counts=store.purge_expired(vacuum=True)
        print(f"Purged expired records: {json.dumps(counts)}")
        return
    key=pathlib.Path(key_path)
    if not key.exists():
        key.parent.mkdir(parents=True,exist_ok=True)
        fd=os.open(key,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'wb') as f: f.write(Fernet.generate_key())
    store=Store(db_path,key.read_bytes(),demo=args.demo,live_writes=args.enable_live_writes)
    if args.demo and store.has_mode('live'):
        raise SystemExit('Refusing to start demo mode against a database containing live accounts')
    if not args.demo and store.has_mode('demo'):
        raise SystemExit('Refusing to start live mode against a database containing demo accounts; pass --demo or use separate --db/--key')
    if args.demo: store.seed()
    store.purge_expired(vacuum=False)
    admin=os.environ.get('EMCP_OWNER_TOKEN') or getpass.getpass('Owner access token (minimum 24 characters): ')
    if len(admin)<24: raise SystemExit('Owner token too short')
    origin=args.public_origin or 'http://127.0.0.1:'+str(args.port)
    u=urlsplit(origin)
    if args.public_origin and (u.scheme!='https' or not u.hostname or u.username or u.password or u.path or u.query or u.fragment):
        raise SystemExit('--public-origin must be an exact HTTPS origin, no trailing slash or path')
    if args.public_origin and args.demo: raise SystemExit('Do not expose synthetic demo deployment remotely')
    logging.getLogger('mcp.server.auth').setLevel(logging.CRITICAL)
    mode_desc='demo mode; live connections disabled' if args.demo else ('live writes enabled' if args.enable_live_writes else 'live read-only beta')
    print(f'EverythingMCP at {origin} ({mode_desc})',flush=True)
    uvicorn.run(create_app(store,admin,origin,args.allow_mcp_origin),host='127.0.0.1',port=args.port,access_log=False,proxy_headers=False)

if __name__=='__main__': main()
