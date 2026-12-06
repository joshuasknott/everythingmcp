import base64, json, re, urllib.parse as url, urllib.request as request, urllib.error
from email.message import EmailMessage

class ProviderError(Exception): pass

def api(base, path, token, method='GET', data=None, headers=None):
    req=request.Request(base+path, data=json.dumps(data).encode() if data is not None else None, method=method, headers={'Authorization':'Bearer '+token,'Accept':'application/json','Content-Type':'application/json','User-Agent':'EverythingMCP/1.0',**(headers or {})})
    try:
        # Do not follow redirects: credentials must never be forwarded.
        class NoRedirect(request.HTTPRedirectHandler):
            def redirect_request(self,*args,**kwargs): return None
        with request.build_opener(NoRedirect).open(req,timeout=12) as r:
            raw=r.read(5_000_001)
            if len(raw)>5_000_000: raise ProviderError('Provider response too large')
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raise ProviderError({401:'Reconnect required',403:'Consent or provider access denied',429:'Provider rate limited'}.get(e.code,'Provider HTTP '+str(e.code))) from None
    except (TimeoutError,OSError,ValueError): raise ProviderError('Provider unavailable') from None

def query(d): return '?'+url.urlencode(d)
def segment(s): return url.quote(str(s),safe='')
def item(id,title,summary,date,kind,**extra): return dict(native_id=str(id),title=title or '(No subject)',summary=summary or '',date=date or '',kind=kind,**extra)

class Gmail:
    base='https://gmail.googleapis.com/gmail/v1/users/me'
    def identity(self,t): return api(self.base,'/profile',t)['emailAddress']
    def read(self,t,i):
        x=api(self.base,'/messages/'+segment(i)+ '?format=full',t)
        h={v['name'].lower():v['value'] for v in x['payload']['headers']}
        def plain(p):
            if p.get('mimeType')=='text/plain' and p.get('body',{}).get('data'):
                s=p['body']['data']; return base64.urlsafe_b64decode(s+'='*(-len(s)%4)).decode(errors='replace')
            return '\n'.join(filter(None,(plain(q) for q in p.get('parts',[]))))
        from datetime import datetime,timezone
        date=datetime.fromtimestamp(int(x['internalDate'])/1000,timezone.utc).isoformat()
        return item(x['id'],h.get('subject'),plain(x['payload']) or x.get('snippet'),date,'email',sender=h.get('from',''),reply_to=h.get('reply-to',h.get('from','')),thread=x['threadId'],message_id=h.get('message-id',''))
    def search(self,t,q,cursor):
        args={'maxResults':10,'q':q or 'in:inbox'}
        if cursor: args['pageToken']=cursor
        x=api(self.base,'/messages'+query(args),t)
        return [self.read(t,m['id']) for m in x.get('messages',[])],x.get('nextPageToken')
    def action(self,t,i,action,body):
        x=self.read(t,i)
        m=EmailMessage(); m['To']=x['reply_to']; m['Subject']='Re: '+x['title']
        if x['message_id']: m['In-Reply-To']=x['message_id']; m['References']=x['message_id']
        m.set_content(body)
        return api(self.base,'/messages/send',t,'POST',{'raw':base64.urlsafe_b64encode(m.as_bytes()).decode(),'threadId':x['thread']})

class Outlook:
    base='https://graph.microsoft.com/v1.0'
    headers={'Prefer':'IdType="ImmutableId", outlook.body-content-type="text"'}
    def identity(self,t):
        x=api(self.base,'/me',t); return x['id']+' / '+x.get('userPrincipalName','')
    def convert(self,x):
        return item(x['id'],x.get('subject'),x.get('body',{}).get('content',x.get('bodyPreview','')),x.get('receivedDateTime'),'email',sender=(x.get('from') or {}).get('emailAddress',{}).get('address',''))
    def read(self,t,i): return self.convert(api(self.base,'/me/messages/'+segment(i),t,headers=self.headers))
    def search(self,t,q,cursor):
        if cursor:
            if not cursor.startswith(self.base+'/me/'): raise ProviderError('Invalid provider cursor')
            path=cursor[len(self.base):]
        else:
            args={'$top':15}
            if q: args['$search']='"'+q.replace('"','')+'"'
            else: args['$orderby']='receivedDateTime desc'
            path=('/me/messages' if q else '/me/mailFolders/inbox/messages')+query(args)
        x=api(self.base,path,t,headers=self.headers)
        return [self.convert(m) for m in x.get('value',[])],x.get('@odata.nextLink')
    def action(self,t,i,action,body): return api(self.base,'/me/messages/'+segment(i)+'/reply',t,'POST',{'comment':body},self.headers)

class GitHub:
    base='https://api.github.com'
    def identity(self,t):
        x=api(self.base,'/user',t); return str(x['id'])+' / '+x['login']
    def convert(self,x):
        repo=x['repository_url'].split('/repos/',1)[1] if 'repository_url' in x else ''
        return item(repo+'#'+str(x['number']),x['title'],x.get('body'),x.get('updated_at'),'issue',sender=x.get('user',{}).get('login'),url=x.get('html_url'))
    def route(self,i):
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#[1-9][0-9]*',i): raise ProviderError('Invalid issue ID')
        repo,n=i.split('#'); return '/repos/'+repo+'/issues/'+n
    def read(self,t,i):
        path=self.route(i); x=api(self.base,path,t); x['repository_url']=self.base+path.split('/issues/')[0]; return self.convert(x)
    def search(self,t,q,cursor):
        if not q: q='is:open involves:@me'
        page=int(cursor or 1)
        x=api(self.base,'/search/issues'+query({'q':q,'per_page':15,'page':page,'sort':'updated','order':'desc'}),t)
        return [self.convert(m) for m in x['items']],str(page+1) if page*15<min(x['total_count'],1000) else None
    def action(self,t,i,action,body): return api(self.base,self.route(i)+'/comments',t,'POST',{'body':body})

FIXTURES={
 'demo-work-gmail':[item('g-101','Q4 roadmap review','Maya: Please review the revised roadmap before Thursday.','2026-12-04T09:15:00Z','email',sender='maya@example.test'),item('g-102','Design system handoff','The component audit is ready for review.','2026-12-03T12:00:00Z','email',sender='design@example.test')],
 'demo-personal-gmail':[item('g-101','Weekend plans','Dinner on Saturday?','2026-12-05T18:30:00Z','email',sender='friend@example.test')],
 'demo-outlook':[item('o-201','Budget approval','Finance needs your confirmation on the supplier quote.','2026-12-05T10:00:00Z','email',sender='finance@example.test')],
 'demo-github':[item('example/product#42','Improve retry handling','Add tests for partial account failure.','2026-12-04T14:00:00Z','issue',sender='dev-example')],
}
ADAPTERS={'gmail':Gmail(),'outlook':Outlook(),'github':GitHub()}
CAPABILITIES={'gmail':['search','read','reply'],'outlook':['search','read','reply'],'github':['search','read','comment']}
