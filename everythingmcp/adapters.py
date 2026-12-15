import base64, os, re
from datetime import datetime, timezone
from email.utils import getaddresses

from .provider import api, item, query, segment, ProviderError
from .connectors import READ_ONLY
from .samples import FIXTURES as CHECKOUT_FIXTURES

def _clean_header(val): return re.sub(r'[\r\n]+',' ',str(val)).strip()

def _google_endpoint(base):
    if base.endswith('/mcp/v1') and os.environ.get('EMCP_GOOGLE_MCP_MODE','').strip().lower()=='self':
        return base+'self'
    return base

class Gmail:
    endpoint='https://gmailmcp.googleapis.com/mcp/v1'
    def _transport(self):
        value=os.environ.get('HITCH_GMAIL_TRANSPORT','').strip().lower() or 'auto'
        if value not in ('auto','mcp','rest'):
            raise ProviderError('Choose auto, mcp or rest for HITCH_GMAIL_TRANSPORT')
        return value
    def _fallback(self,transport,error):
        # Only Workspace MCP HTTP 403 supports a same-account REST read.
        # Do not reinterpret login failures, tool errors, quota or timeouts.
        return (transport=='auto' and self.endpoint=='https://gmailmcp.googleapis.com/mcp/v1'
                and str(error)=='Consent or provider access denied')
    def identity(self,t):
        from .google_mcp import google_identity
        return google_identity(t)
    def _headers_map(self,x):
        raw_headers=(x.get('payload') or {}).get('headers') or x.get('headers')
        if isinstance(raw_headers,dict):
            return {str(k).lower():str(v) for k,v in raw_headers.items() if v is not None}
        if isinstance(raw_headers,list):
            return {str(v['name']).lower():str(v['value']) for v in raw_headers if isinstance(v,dict) and 'name' in v and 'value' in v}
        return {}
    def _plain_body(self,p):
        if not isinstance(p,dict): return ''
        if p.get('mimeType')=='text/plain' and p.get('body',{}).get('data'):
            s=p['body']['data']; return base64.urlsafe_b64decode(s+'='*(-len(s)%4)).decode(errors='replace')
        return '\n'.join(filter(None,(self._plain_body(q) for q in p.get('parts',[]))))
    def _convert_message(self,x):
        h=self._headers_map(x)
        sender=(h.get('from') or x.get('from') or x.get('sender') or '').strip()
        reply_raw=(h.get('reply-to') or x.get('replyTo') or x.get('reply_to') or '').strip()
        reply_to=reply_raw or sender
        subject=(h.get('subject') or x.get('subject') or x.get('title') or '').strip()
        body=(x.get('plainTextBody') or x.get('textBody') or x.get('bodyText') or (x.get('body') if isinstance(x.get('body'),str) else '') or self._plain_body(x.get('payload')) or x.get('snippet') or '')
        if 'internalDate' in x and str(x['internalDate']).isdigit():
            date=datetime.fromtimestamp(int(x['internalDate'])/1000,timezone.utc).isoformat()
        else:
            date=str(x.get('date') or x.get('receivedDateTime') or h.get('date') or '')
        return item(x['id'],subject,body,date,'email',sender=sender,reply_to=reply_to,thread=x.get('threadId',''),message_id=h.get('message-id',x.get('messageId','')),
                    url=x.get('webLink') or x.get('webViewLink') or '',
                    _containers=x.get('labelIds'), _snippet=x.get('snippet'))
    def read(self,t,i):
        from . import gmail_rest
        mode=self._transport()
        if mode=='rest':
            return gmail_rest.read(t,i,self._convert_message)
        try:
            return self._mcp_read(t,i)
        except ProviderError as error:
            if not self._fallback(mode,error): raise
            return gmail_rest.read(t,i,self._convert_message)
    def _mcp_read(self,t,i):
        from .google_mcp import call_google_mcp
        res=call_google_mcp(_google_endpoint(self.endpoint),t,'get_message',{'id':str(i),'messageFormat':'PLAIN_TEXT'})
        msg=res.get('message') if isinstance(res.get('message'),dict) else res
        if not isinstance(msg,dict) or 'id' not in msg:
            raise ProviderError('Unexpected Gmail MCP message response')
        return self._convert_message(msg)
    def search(self,t,q,cursor):
        from . import gmail_rest
        from .google_mcp import call_google_mcp
        mode=self._transport()
        if isinstance(cursor,dict) and 'gmail_rest' in cursor and mode=='mcp':
            raise ProviderError('Gmail search transport changed. Restart the search.')
        if mode=='rest' or (isinstance(cursor,dict) and 'gmail_rest' in cursor):
            return gmail_rest.search(t,q,cursor,self._convert_message)
        args={'maxResults':10,'q':q or 'in:inbox','view':'THREAD_VIEW_MINIMAL'}
        if cursor: args['pageToken']=cursor
        ordered=[]
        def missing(res):
            for th in res.get('threads',[])[:10]:
                msgs=th.get('messages') or []
                if msgs:
                    latest=msgs[-1]
                    if 'id' not in latest: continue
                    if any(k in latest for k in ('payload','headers','subject','snippet','from','plainTextBody','textBody')):
                        ordered.append(latest)
                    else:
                        ordered.append('message')
                        yield 'get_message', {'id':str(latest['id']),'messageFormat':'PLAIN_TEXT'}
                elif 'id' in th:
                    ordered.append('thread')
                    yield 'get_thread', {'id':str(th['id'])}
        try:
            res,extras=call_google_mcp(_google_endpoint(self.endpoint),t,'search_threads',args,followups=missing)
        except ProviderError as error:
            if not self._fallback(mode,error): raise
            return gmail_rest.search(t,q,cursor,self._convert_message)
        fetched=iter(extras)
        items=[]
        for entry in ordered:
            if entry=='message':
                full=next(fetched)
                entry=full.get('message') or full
            elif entry=='thread':
                full=next(fetched)
                msgs=(full.get('thread') or full).get('messages') or []
                if not msgs: continue
                entry=msgs[-1]
            items.append(self._convert_message(entry))
        page=res.get('nextPageToken')
        if page is not None and not isinstance(page,str): raise ProviderError('Unexpected Gmail MCP page token')
        return items,page
    def action(self,t,i,action,body,*,verified=None):
        from .google_mcp import call_google_mcp
        x=verified if verified is not None else self._mcp_read(t,i)
        if not x.get('reply_to'): raise ProviderError('Reply destination cannot be verified')
        addrs=[addr for _,addr in getaddresses([x['reply_to']]) if addr] or [_clean_header(x['reply_to'])]
        args={
            'to':addrs,
            'subject':'Re: '+_clean_header(x['title']),
            'body':body,
            'replyToMessageId':str(i),
        }
        if x.get('thread'): args['replyThreadId']=x['thread']
        return call_google_mcp(_google_endpoint(self.endpoint),t,'send_message',args)

class GoogleDrive:
    endpoint='https://drivemcp.googleapis.com/mcp/v1'
    def identity(self,t):
        from .google_mcp import google_identity
        return google_identity(t)
    def _convert_file(self,f,content_text=None):
        owner=f.get('ownerName') or ((f.get('owners') or [{}])[0].get('emailAddress','') if isinstance(f.get('owners'),list) and f.get('owners') else '') or f.get('lastModifyingUserEmail','')
        summary=content_text if content_text is not None else (f.get('contentSnippet') or f.get('description') or f.get('mimeType',''))
        return item(
            f.get('id') or f.get('fileId'),
            f.get('name') or f.get('title'),
            summary,
            f.get('modifiedTime') or f.get('createdTime',''),
            'file',
            sender=owner,
            url=f.get('webViewLink',''),
            _containers=f.get('parents'), _snippet=f.get('contentSnippet'),
        )
    def search(self,t,q,cursor):
        from .google_mcp import call_google_mcp
        if q:
            escaped=q.replace('\\','\\\\').replace("'","\\'")
            drive_q=f"fullText contains '{escaped}' and trashed = false"
        else:
            drive_q='trashed = false'
        args={'query':drive_q,'pageSize':15}
        if cursor: args['pageToken']=cursor
        res=call_google_mcp(_google_endpoint(self.endpoint),t,'search_files',args)
        files=res.get('files') or []
        return [self._convert_file(f) for f in files if f.get('id') or f.get('fileId')],res.get('nextPageToken')
    def read(self,t,i):
        from .google_mcp import call_google_mcp
        def content(meta):
            obj=meta.get('file') or meta
            if str(obj.get('id') or obj.get('fileId'))!=str(i): raise ProviderError('Unexpected Drive file')
            yield 'read_file_content',{'fileId':str(i),'includeComments':True}
        meta,(content_res,)=call_google_mcp(_google_endpoint(self.endpoint),t,'get_file_metadata',{'fileId':str(i),'includeRichMetadata':True},followups=content)
        file_obj=meta.get('file') if isinstance(meta.get('file'),dict) else meta
        text=content_res.get('content') or content_res.get('text') or ''
        return self._convert_file(file_obj,content_text=text)
    def action(self,t,i,action,body):
        raise ProviderError('Google Drive writes are not supported')

class GoogleCalendar:
    endpoint='https://calendarmcp.googleapis.com/mcp/v1'
    def identity(self,t):
        from .google_mcp import google_identity
        return google_identity(t)
    def _convert_event(self,e):
        start=(e.get('start') or {}).get('dateTime') or (e.get('start') or {}).get('date') or ''
        end=(e.get('end') or {}).get('dateTime') or (e.get('end') or {}).get('date') or ''
        loc=e.get('location') or ''
        desc=e.get('description') or ''
        parts=[p for p in [f'When: {start} – {end}' if start else '',f'Location: {loc}' if loc else '',desc] if p]
        organizer=(e.get('organizer') or {}).get('email','') if isinstance(e.get('organizer'),dict) else str(e.get('organizer') or '')
        return item(
            e.get('id') or e.get('eventId'),
            e.get('summary') or '(Untitled event)',
            '\n'.join(parts),
            start,
            'event',
            sender=organizer,
            url=e.get('htmlLink',''),
        )
    def search(self,t,q,cursor):
        from .google_mcp import call_google_mcp
        if q:
            args={'query':q,'pageSize':15}
            if cursor: args['pageToken']=cursor
            res=call_google_mcp(_google_endpoint(self.endpoint),t,'search_events',args)
        else:
            args={'pageSize':15}
            if cursor: args['pageToken']=cursor
            res=call_google_mcp(_google_endpoint(self.endpoint),t,'list_events',args)
        events=res.get('events') or res.get('items') or []
        return [self._convert_event(e) for e in events if e.get('id') or e.get('eventId')],res.get('nextPageToken')
    def read(self,t,i):
        from .google_mcp import call_google_mcp
        res=call_google_mcp(_google_endpoint(self.endpoint),t,'get_event',{'eventId':str(i)})
        ev=res.get('event') if isinstance(res.get('event'),dict) else res
        if not isinstance(ev,dict) or not (ev.get('id') or ev.get('eventId')):
            raise ProviderError('Unexpected Google Calendar MCP response')
        return self._convert_event(ev)
    def action(self,t,i,action,body):
        raise ProviderError('Google Calendar writes are not supported')

class Outlook:
    base='https://graph.microsoft.com/v1.0'
    headers={'Prefer':'IdType="ImmutableId", outlook.body-content-type="text"'}
    def identity(self,t):
        x=api(self.base,'/me',t); return x['id']+' / '+x.get('userPrincipalName','')
    def convert(self,x):
        sender_addr=((x.get('from') or {}).get('emailAddress') or {}).get('address','').strip() or ((x.get('sender') or {}).get('emailAddress') or {}).get('address','').strip()
        reply_list=x.get('replyTo')
        extra={}
        if isinstance(reply_list,list):
            reply_addrs=[]
            valid=True
            for r in reply_list:
                addr=((r or {}).get('emailAddress') or {}).get('address','').strip() if isinstance(r,dict) else ''
                if not addr:
                    valid=False
                    break
                reply_addrs.append(addr)
            if valid:
                extra['reply_to']=', '.join(reply_addrs) if reply_addrs else sender_addr
        return item(x['id'],x.get('subject'),x.get('body',{}).get('content',x.get('bodyPreview','')),x.get('receivedDateTime'),'email',sender=sender_addr,
                    url=x.get('webLink',''), _containers=[x.get('parentFolderId')], _snippet=x.get('bodyPreview'), **extra)
    def read(self,t,i): return self.convert(api(self.base,'/me/messages/'+segment(i),t,headers=self.headers))
    def search(self,t,q,cursor):
        if cursor:
            if not cursor.startswith(self.base+'/me/'): raise ProviderError('Invalid provider cursor')
            path=cursor[len(self.base):]
        else:
            args={'$top':15,'$select':'id,subject,bodyPreview,receivedDateTime,from,sender,parentFolderId,webLink'}
            if q: args['$search']='"'+q.replace('"','')+'"'
            else: args['$orderby']='receivedDateTime desc'
            path=('/me/messages' if q else '/me/mailFolders/inbox/messages')+query(args)
        x=api(self.base,path,t,headers=self.headers)
        return [self.convert(m) for m in x.get('value',[])],x.get('@odata.nextLink')
    def action(self,t,i,action,body): return api(self.base,'/me/messages/'+segment(i)+'/reply',t,'POST',{'comment':body},self.headers)

class GitHub:
    base='https://api.github.com'
    def identity(self,t):
        from .github_cli import Repository
        if isinstance(t,Repository): return t.check()
        x=api(self.base,'/user',t); return str(x['id'])+' / '+x['login']
    def convert(self,x):
        repo=x['repository_url'].split('/repos/',1)[1] if 'repository_url' in x else ''
        return item(repo+'#'+str(x['number']),x['title'],x.get('body'),x.get('updated_at'),'issue',sender=x.get('user',{}).get('login'),url=x.get('html_url'))
    def route(self,i):
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#[1-9][0-9]*',i): raise ProviderError('Invalid issue ID')
        repo,n=i.split('#')
        if any(part in ('.','..') for part in repo.split('/')): raise ProviderError('Invalid issue ID')
        return '/repos/'+repo+'/issues/'+n
    def read(self,t,i):
        from .github_cli import Repository
        path=self.route(i)
        x=t.read(path) if isinstance(t,Repository) else api(self.base,path,t)
        x['repository_url']=self.base+path.rsplit('/issues/',1)[0]
        return self.convert(x)
    def search(self,t,q,cursor):
        if not q: q='is:open involves:@me'
        page=int(cursor or 1)
        from .github_cli import Repository
        x=t.search(q,page) if isinstance(t,Repository) else api(self.base,'/search/issues'+query({'q':q,'per_page':15,'page':page,'sort':'updated','order':'desc'}),t)
        return [self.convert(m) for m in x['items']],str(page+1) if page*15<min(x['total_count'],1000) else None
    def scoped_search(self,t,q,cursor,repositories):
        # Apply the repository selection before pagination. Filtering only the
        # first page of a global search can hide every relevant work issue.
        requested={name.strip('"').lower() for name in re.findall(r'(?i)(?:^|\s)repo:(\S+)',q)}
        if requested:
            if not requested.issubset(repositories):
                raise ProviderError('Search repositories outside this grant')
            return self.search(t,q,cursor)
        offset, page = cursor if isinstance(cursor,list) else (0,cursor)
        group=repositories[offset:offset+10]
        query=' '.join([q.strip() or 'is:open',*('repo:'+repo for repo in group)])
        values,more=self.search(t,query,page)
        if more: return values,[offset,more]
        offset+=len(group)
        return values,([offset,None] if offset<len(repositories) else None)
    def action(self,t,i,action,body): return api(self.base,self.route(i)+'/comments',t,'POST',{'body':body})

FIXTURES={
 **CHECKOUT_FIXTURES,
 'demo-work-gmail':[item('g-101','Q4 roadmap review','Maya: Please review the revised roadmap before Thursday.','2026-12-04T09:15:00Z','email',sender='maya@example.test'),item('g-102','Design system handoff','The component audit is ready for review.','2026-12-03T12:00:00Z','email',sender='design@example.test')],
 'demo-personal-gmail':[item('g-101','Weekend plans','Dinner on Saturday?','2026-12-05T18:30:00Z','email',sender='friend@example.test')],
 'demo-gdrive':[item('drv-101','Q4 architecture notes.gdoc','Shared engineering notes covering workspace isolation and OAuth scopes.','2026-12-04T16:00:00Z','file',sender='maya@example.test',url='https://drive.google.com/file/d/drv-101/view')],
 'demo-gcalendar':[item('cal-101','Launch readiness sync','When: 2026-12-07T15:00:00Z – 2026-12-07T15:30:00Z\nReview release checklist and backup test.','2026-12-07T15:00:00Z','event',sender='work@example.test',url='https://calendar.google.com/event?eid=cal-101')],
 'demo-outlook':[item('o-201','Budget approval','Finance needs your confirmation on the supplier quote.','2026-12-05T10:00:00Z','email',sender='finance@example.test')],
 'demo-github':[item('example/product#42','Improve retry handling','Add tests for partial account failure.','2026-12-04T14:00:00Z','issue',sender='dev-example')],
}
FIXTURES['demo-work-gmail'][0]['_containers']=['INBOX','Label_1']
FIXTURES['demo-work-gmail'][1]['_containers']=['INBOX']
FIXTURES['demo-personal-gmail'][0]['_containers']=['INBOX']
FIXTURES['demo-gdrive'][0]['_containers']=['folder-1']
FIXTURES['demo-outlook'][0]['_containers']=['folder-2']
ADAPTERS={'gmail':Gmail(),'gdrive':GoogleDrive(),'gcalendar':GoogleCalendar(),'outlook':Outlook(),'github':GitHub()}
CAPABILITIES={'gmail':['search','read','reply'],'gdrive':['search','read'],'gcalendar':['search','read'],'outlook':['search','read','reply'],'github':['search','read','comment']}

ADAPTERS.update(READ_ONLY)
CAPABILITIES.update({name:['search','read'] for name in READ_ONLY})
