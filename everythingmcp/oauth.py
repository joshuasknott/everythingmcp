"""Provider OAuth code exchanges; no provider secrets in MCP responses."""
import os,time,secrets,hashlib,base64,json,threading
from urllib.parse import urlencode
from urllib.request import Request,build_opener,HTTPRedirectHandler
from .adapters import ProviderError
from .office import SERVICES
CONFIG={
 'gmail':('GOOGLE','https://accounts.google.com/o/oauth2/v2/auth','https://oauth2.googleapis.com/token',['openid','email','https://www.googleapis.com/auth/gmail.readonly'],'https://www.googleapis.com/auth/gmail.send'),
 'gdrive':('GOOGLE','https://accounts.google.com/o/oauth2/v2/auth','https://oauth2.googleapis.com/token',['openid','email','https://www.googleapis.com/auth/drive.readonly'],None),
 'gcalendar':('GOOGLE','https://accounts.google.com/o/oauth2/v2/auth','https://oauth2.googleapis.com/token',['openid','email','https://www.googleapis.com/auth/calendar.events.readonly'],None),
 'outlook':('MICROSOFT','https://login.microsoftonline.com/common/oauth2/v2.0/authorize','https://login.microsoftonline.com/common/oauth2/v2.0/token',['offline_access','User.Read','Mail.Read'],'Mail.Send'),
 'onedrive':('MICROSOFT','https://login.microsoftonline.com/common/oauth2/v2.0/authorize','https://login.microsoftonline.com/common/oauth2/v2.0/token',['offline_access','User.Read','Files.Read'],None),
 'teams':('MICROSOFT','https://login.microsoftonline.com/organizations/oauth2/v2.0/authorize','https://login.microsoftonline.com/organizations/oauth2/v2.0/token',['offline_access','User.Read','Chat.Read'],None),
 'github':('GITHUB','https://github.com/login/oauth/authorize','https://github.com/login/oauth/access_token',['read:user'],'public_repo')
}
PROVIDER_META=(
 ('gmail','Gmail','gmail.svg',('red','blue','green','yellow')),
 ('outlook','Outlook','outlook.svg',('sky',)),
 ('github','GitHub','github.svg',('ink',)),
 ('gcalendar','Google Calendar','calendar.svg',('indigo','yellow')),
 ('gdrive','Google Drive','drive.svg',('green','yellow','blue')),
 ('onedrive','OneDrive','onedrive.svg',('sky',)),
 ('teams','Teams','teams.svg',('indigo',)),
 ('slack','Slack','slack.svg',('cyan','pink','yellow','green')),
 ('notion','Notion','notion.svg',('ink',)),
 ('linear','Linear','linear.svg',('lavender',)),
 ('gitlab','GitLab','gitlab.svg',('red','yellow')),
 ('stripe','Stripe','stripe.svg',('indigo',)),
)
GUIDES={
 'slack':'Use a Slack user token with search:read and history access for the intended conversations. Thread-only replies may be unavailable.',
 'notion':'Use an integration token with read content access. Share the pages with the integration. Searches match page titles. Reads show the first 100 top-level text blocks.',
 'linear':'Use a read-only personal API key or OAuth token. Searches match issue titles.',
 'gitlab':'Use a GitLab.com token with read_api. Search project issues or leave the query blank for assigned issues.',
 'stripe':'Use a restricted Stripe key with account and invoice read access. Start with a test key. Search filters invoice numbers, status and amounts one page at a time.',
 'teams':'Use a work or school account. Searches cover the latest 20 messages per chat, four chats per page. Channel messages are excluded.',
 'onedrive':'Search file names and read metadata. Open files in OneDrive to see their contents.',
}
PROVIDER_BY_ID={pid:(name,icon,stripes) for pid,name,icon,stripes in PROVIDER_META}

def _policy(provider):
    if provider in CONFIG: return CONFIG[provider]
    if provider in SERVICES: return SERVICES[provider].config(CONFIG)
    raise ProviderError('Unknown provider')


def readiness(origin,*,extended=False):
    """Return non-secret OAuth readiness metadata for all supported beta providers."""
    base=origin.rstrip('/')
    items=[]
    providers=[(pid,name) for pid,name,_,_ in PROVIDER_META]
    if extended: providers.extend((pid,service.name) for pid,service in SERVICES.items())
    for pid,name in providers:
        if pid not in CONFIG and pid not in SERVICES:
            items.append({'id':pid,'name':name,'manual_only':True,'configured':False,
                          'guide':GUIDES[pid],'supports_write':False})
            continue
        prefix,_,_,read_scopes,write_scope=_policy(pid)
        env_vars=[f'EMCP_{prefix}_CLIENT_ID',f'EMCP_{prefix}_CLIENT_SECRET']
        configured=bool(os.environ.get(env_vars[0]) and os.environ.get(env_vars[1]))
        items.append({
            'id':pid,
            'name':name,
            **({'category':SERVICES[pid].category,'guide':SERVICES[pid].guide} if pid in SERVICES else {'guide':GUIDES.get(pid)}),
            'prefix':prefix,
            'configured':configured,
            'env_vars':env_vars,
            'callback_url':f'{base}/oauth/callback/{pid}',
            'supports_write':bool(write_scope),
            'read_scopes':list(read_scopes),
            'write_scope':write_scope,
        })
    return items
def config(provider,*,store=None,app=None):
    prefix,auth,token,scopes,write=_policy(provider)
    if app is not None:
        from . import oauth_apps
        cid,secret=oauth_apps.lookup(store,app,prefix)
    else:
        cid=os.environ.get('EMCP_'+prefix+'_CLIENT_ID'); secret=os.environ.get('EMCP_'+prefix+'_CLIENT_SECRET')
    if not cid or not secret: raise ProviderError('Provider OAuth application is not configured')
    return cid,secret,auth,token,scopes,write
def exchange(provider,params,**options):
    cid,secret,_,endpoint,_,_=config(provider,**options)
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs): return None
    try:
        req=Request(endpoint,data=urlencode({'client_id':cid,'client_secret':secret,**params}).encode(),headers={'Accept':'application/json','Content-Type':'application/x-www-form-urlencoded'})
        with build_opener(NoRedirect).open(req,timeout=15) as r: d=json.loads(r.read(1000000))
        if not d.get('access_token'): raise ValueError()
        return d
    except Exception: raise ProviderError('OAuth exchange failed; reconnect or check provider consent') from None
def scopes(provider,d,requested):
    raw=d.get('scope')
    actual=set(raw.replace(',',' ').split()) if isinstance(raw,str) else set(requested)
    if provider in SERVICES:
        service=SERVICES[provider]
        required=set(service.scopes)
        if service.adapter.family=='GOOGLE':
            required={'https://www.googleapis.com/auth/'+s for s in required}
        else:
            required={s.lower() for s in required}
            actual={s.split('/')[-1].lower() for s in actual}
        if not required<=actual: raise ProviderError('Read consent not granted')
        return ['search','read']
    if provider=='github':
        if 'read:user' not in actual: raise ProviderError('Read consent not granted')
        return ['search','read']+(['comment'] if 'public_repo' in actual and 'public_repo' in requested and 'comment' in requested else [])
    if provider in ('onedrive','teams'):
        required={'onedrive':'files.read','teams':'chat.read'}[provider]
        if required not in {s.split('/')[-1].lower() for s in actual}: raise ProviderError('Read consent not granted')
        return ['search','read']
    if provider=='gdrive':
        if 'https://www.googleapis.com/auth/drive.readonly' not in actual: raise ProviderError('Read consent not granted')
        return ['search','read']
    if provider=='gcalendar':
        if 'https://www.googleapis.com/auth/calendar.events.readonly' not in actual: raise ProviderError('Read consent not granted')
        return ['search','read']
    if provider=='gmail': read='https://www.googleapis.com/auth/gmail.readonly'; write='https://www.googleapis.com/auth/gmail.send'
    else:
        actual={x.split('/')[-1].lower() for x in actual}; read='mail.read'; write='mail.send'
    if read not in actual: raise ProviderError('Read consent not granted')
    return ['search','read']+(['reply'] if write in actual and write in {x.lower() if provider=='outlook' else x for x in requested} else [])
def credential(d,old=None):
    return {**({'oauth_app':old['oauth_app']} if old and old.get('oauth_app') else {}),'access_token':d['access_token'],'refresh_token':d.get('refresh_token') or (old or {}).get('refresh_token'),'expires':int(time.time())+int(d.get('expires_in',31536000))}

def check_gmail_read_scopes(response):
    # Google can replace the email alias with its canonical scope in token replies.
    raw=response.get('scope')
    granted=set(raw.split()) if isinstance(raw,str) else set()
    if 'https://www.googleapis.com/auth/userinfo.email' in granted:
        granted.remove('https://www.googleapis.com/auth/userinfo.email')
        granted.add('email')
    if granted!=set(CONFIG['gmail'][3]):
        raise ProviderError('Google did not confirm the exact read-only Gmail scopes. Check consent and try again.')

class OAuth:
    def __init__(self,store,origin): self.store=store; self.origin=origin; self.states={}; self.lock=threading.Lock()
    def start(self,provider,label,write,app=None):
        return self._start(provider,label,write,None,app)
    def reconnect(self,account_id):
        target=self.store.gmail_target(account_id)
        return self._start('gmail',target['label'],False,target,target.get('oauth_app'))
    def _start(self,provider,label,write,target,app):
        if not self.store.enabled(provider): raise ProviderError('Connector disabled by team policy')
        if self.store.demo: raise ProviderError('Live account connections are disabled in demo mode')
        if write and not self.store.live_writes: raise ProviderError('Live writes are disabled in read-only mode')
        if provider not in CONFIG and (provider not in SERVICES or not self.store.local_extensions): raise ProviderError('Unknown provider')
        if provider in SERVICES and write: raise ProviderError('This connector is read-only')
        if not isinstance(label,str) or not label.strip() or len(label)>100: raise ValueError('Invalid account label')
        cid,_,auth,_,base,extra=config(provider,store=self.store,app=app)
        requested=base+([extra] if write and extra else [])
        verifier=secrets.token_urlsafe(48); state=secrets.token_urlsafe(32)
        challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        callback=self.origin+'/oauth/callback/'+provider
        with self.lock:
            self.states={k:v for k,v in self.states.items() if v[0]>time.time()}
            if len(self.states)>=100: raise ProviderError('Too many pending connections')
            self.states[state]=(time.time()+600,provider,label,write,verifier,requested,callback,target,app)
        args={'client_id':cid,'redirect_uri':callback,'response_type':'code','state':state,'code_challenge':challenge,'code_challenge_method':'S256','scope':' '.join(requested)}
        if _policy(provider)[0]=='GOOGLE': args.update(access_type='offline',prompt='consent select_account')
        if target: args.update(include_granted_scopes='false')
        if _policy(provider)[0]=='MICROSOFT': args.update(prompt='select_account')
        if provider=='github': args.update(prompt='select_account')
        return auth+'?'+urlencode(args)
    def consume_error(self,provider,state):
        """Consume a matching pending OAuth state on provider error callback and return its label."""
        if self.store.demo: raise ProviderError('Live account connections are disabled in demo mode')
        if not state: return None
        with self.lock: entry=self.states.pop(state,None)
        if not entry or entry[0]<time.time() or entry[1]!=provider: return None
        return entry[2]
    def finish(self,provider,state,code,*,with_result=False):
        if self.store.demo: raise ProviderError('Live account connections are disabled in demo mode')
        with self.lock: entry=self.states.pop(state,None)
        if not entry or entry[0]<time.time() or entry[1]!=provider or not code: raise ProviderError('Connection expired or invalid')
        _,_,label,write,verifier,requested,callback,target,app=entry
        if write and not self.store.live_writes: raise ProviderError('Live writes are disabled in read-only mode')
        options={'store':self.store,'app':app} if app is not None else {}
        d=exchange(provider,{'grant_type':'authorization_code','code':code,'redirect_uri':callback,'code_verifier':verifier},**options)
        login=credential(d)
        if app is not None: login['oauth_app']=app
        caps=scopes(provider,d,requested+(['comment'] if write else []))
        if target:
            check_gmail_read_scopes(d)
            if not isinstance(d.get('refresh_token'),str) or not d['refresh_token'].strip():
                raise ProviderError('Google did not return a new offline sign-in. Reconnect and grant offline access.')
            account=self.store.renew_gmail(target,login)
        else:
            account=self.store.connect(provider,label,d['access_token'],write,login,caps)
        return (account,bool(target)) if with_result else account
