import os,json,hmac, pathlib, argparse, getpass
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from cryptography.fernet import Fernet
from .store import Store,Denied
from .adapters import ProviderError,CAPABILITIES
from .oauth import OAuth
from urllib.parse import urlsplit,parse_qs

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

def handler(store,admin,origin):
    oauth=OAuth(store,origin)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def reply(self,status,data=None,kind='application/json'):
            raw=(json.dumps(data,ensure_ascii=False).encode() if kind=='application/json' else data) if data is not None else b''
            self.send_response(status); self.send_header('Content-Type',kind); self.send_header('Content-Length',str(len(raw)))
            self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Referrer-Policy','no-referrer'); self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers(); self.wfile.write(raw)
        def safe(self):
            if self.headers.get('Origin') not in (None,origin) or self.headers.get('Host')!=origin.split('://')[1]: raise Denied('Origin or host denied')
        def token(self):
            value=self.headers.get('Authorization',''); return value[7:] if value.startswith('Bearer ') else ''
        def owner(self):
            if not admin or not hmac.compare_digest(self.token(),admin): raise Denied('Owner authentication required')
        def do_GET(self):
            try:
                self.safe()
                if self.path.startswith('/oauth/callback/'):
                    u=urlsplit(self.path); q=parse_qs(u.query)
                    oauth.finish(u.path.split('/')[-1],q.get('state',[''])[0],q.get('code',[''])[0])
                    return self.reply(200,b'Account connected. Close this tab and refresh the owner console.','text/plain')
                if self.path=='/mcp': store.auth(self.token()); return self.reply(405,{'error':'SSE not supported; use POST'})
                if self.path in ('/','/app.js','/style.css'):
                    p=pathlib.Path(__file__).parents[1]/'static'/({'/':'index.html'}.get(self.path,self.path[1:]))
                    return self.reply(200,p.read_bytes(),{'/':'text/html; charset=utf-8','/app.js':'text/javascript','/style.css':'text/css'}[self.path])
                return self.reply(404,{'error':'Not found'})
            except Denied as e: self.reply(401,{'error':str(e)})
            except (ProviderError,ValueError): self.reply(400,{'error':'OAuth connection failed or expired; retry from owner console'})
            except Exception: self.reply(500,{'error':'Internal operation failed'})
        def do_POST(self):
            try:
                self.safe()
                if self.headers.get('Content-Type','').split(';')[0]!='application/json': return self.reply(415,{'error':'JSON required'})
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<=1000000: return self.reply(413,{'error':'Invalid size'})
                a=json.loads(self.rfile.read(n))
                if self.path=='/mcp':
                    g=store.auth(self.token())
                    if not isinstance(a,dict) or a.get('jsonrpc')!='2.0': return self.reply(400,{'error':'Invalid JSON-RPC'})
                    method=a.get('method'); ident=a.get('id'); p=a.get('params',{})
                    if method=='notifications/initialized' and 'id' not in a: return self.reply(202)
                    if method=='initialize':
                        version=p.get('protocolVersion')
                        result={'protocolVersion':version if version in ('2025-03-26','2025-06-18','2025-11-25') else '2025-11-25','capabilities':{'tools':{}},'serverInfo':{'name':'EverythingMCP','version':'1.0.0'}}
                    elif method=='ping': result={}
                    elif method=='tools/list':
                        result={'tools':[{'name':name,'description':desc,'inputSchema':{'type':'object','properties':props,'required':req,'additionalProperties':False},'annotations':{'readOnlyHint':name!='propose_action'}} for name,desc,props,req in TOOLS]}
                    elif method=='tools/call':
                        try:
                            data=dispatch(store,g,p['name'],p.get('arguments',{})); result={'content':[{'type':'text','text':json.dumps(data,ensure_ascii=False)}]}
                        except (Denied,ValueError,KeyError,ProviderError) as e: result={'content':[{'type':'text','text':str(e)}],'isError':True}
                    else: return self.reply(200,{'jsonrpc':'2.0','id':ident,'error':{'code':-32601,'message':'Method not found'}})
                    return self.reply(200,{'jsonrpc':'2.0','id':ident,'result':result})
                if self.path.startswith('/api/owner/'):
                    self.owner(); op=self.path.split('/')[-1]
                    if op=='accounts': data=store.accounts()
                    elif op=='grants': data=store.grants()
                    elif op=='oauth_start': data={'url':oauth.start(a['provider'],a['label'],a.get('write',False))}
                    elif op=='connect': data={'id':store.connect(a['provider'],a['label'],a['token'],a.get('write',False))}
                    elif op=='grant': data=store.create_grant(a['name'],a['accounts'],a['permissions'])
                    elif op=='revoke': store.revoke(a['id']); data={'ok':True}
                    elif op=='pending': data=store.pending()
                    elif op=='approve': data=store.approve(a['id'])
                    else: return self.reply(404,{'error':'Not found'})
                    return self.reply(200,data)
                if self.path.startswith('/api/'):
                    return self.reply(200,dispatch(store,store.auth(self.token()),self.path.split('/')[-1],a))
                return self.reply(404,{'error':'Not found'})
            except Denied as e: self.reply(401,{'error':str(e)})
            except (ValueError,KeyError,TypeError,ProviderError) as e: self.reply(400,{'error':str(e) if isinstance(e,(ProviderError,Denied)) else 'Invalid request or unavailable item'})
            except Exception: self.reply(500,{'error':'Internal operation failed'})
    return Handler

def main():
    p=argparse.ArgumentParser(); p.add_argument('--db',default='everythingmcp.sqlite'); p.add_argument('--key',default='broker.key'); p.add_argument('--port',type=int,default=8765); p.add_argument('--demo',action='store_true'); args=p.parse_args()
    key=pathlib.Path(args.key)
    if not key.exists():
        fd=os.open(key,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'wb') as f: f.write(Fernet.generate_key())
    store=Store(args.db,key.read_bytes())
    if args.demo: store.seed()
    admin=os.environ.get('EMCP_OWNER_TOKEN') or getpass.getpass('Owner access token (minimum 24 characters): ')
    if len(admin)<24: raise SystemExit('Owner token too short')
    origin='http://127.0.0.1:'+str(args.port)
    print('EverythingMCP at '+origin,flush=True)
    ThreadingHTTPServer(('127.0.0.1',args.port),handler(store,admin,origin)).serve_forever()

if __name__=='__main__': main()
