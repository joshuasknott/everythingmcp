import sqlite3, os, secrets, hashlib, json, pathlib, contextlib, time, threading
from cryptography.fernet import Fernet
from .adapters import ADAPTERS,CAPABILITIES,FIXTURES,ProviderError

class Denied(Exception): pass
def digest(s): return hashlib.sha256(s.encode()).hexdigest()
def uid(): return secrets.token_urlsafe(18)
class Store:
    def __init__(self,path,key,demo=False,live_writes=False):
        self.path=path; self.crypto=Fernet(key); self.refresh_lock=threading.Lock()
        self.demo=bool(demo); self.live_writes=bool(live_writes)
        with self.db() as c:
            version=c.execute('PRAGMA user_version').fetchone()[0]
            if version>2: raise RuntimeError('Database schema is newer than this server')
            c.executescript(pathlib.Path(__file__).with_name('schema.sql').read_text(encoding='utf-8'))
            if version<2: c.executescript((pathlib.Path(__file__).parent/'migrations'/'002_mcp_oauth.sql').read_text(encoding='utf-8'))
    @contextlib.contextmanager
    def db(self):
        c=sqlite3.connect(self.path,timeout=10); c.row_factory=sqlite3.Row; c.execute('PRAGMA foreign_keys=ON')
        try:
            with c: yield c
        finally: c.close()
    def has_mode(self,mode):
        with self.db() as c: return bool(c.execute('SELECT 1 FROM accounts WHERE mode=? LIMIT 1',(mode,)).fetchone())
    def seed(self):
        with self.db() as c:
            for id,provider,label,identity in [('demo-work-gmail','gmail','Work Gmail','work@example.test'),('demo-personal-gmail','gmail','Personal Gmail','personal@example.test'),('demo-gdrive','gdrive','Work Drive','work@example.test'),('demo-gcalendar','gcalendar','Work Calendar','work@example.test'),('demo-outlook','outlook','Work Outlook','work@outlook.example.test'),('demo-github','github','Work GitHub','demo-dev'),('demo-offline','outlook','Offline test account','offline@example.test')]:
                c.execute('INSERT OR IGNORE INTO accounts VALUES(?,?,?,?,?,?,NULL)',(id,provider,label,identity,'demo',json.dumps(CAPABILITIES[provider])))
    def accounts(self,g=None):
        with self.db() as c: rows=c.execute('SELECT id,provider,label,identity,mode,capabilities FROM accounts ORDER BY label').fetchall()
        result=[]
        for r in rows:
            if g is not None and r['id'] not in g['accounts']: continue
            caps=json.loads(r['capabilities']); item={**dict(r),'capabilities':caps}
            if g is not None: item['allowed_operations']=[cap for cap in caps if cap in g['permissions']]
            result.append(item)
        return result
    def connect(self,provider,label,token,write=False,oauth=None,caps=None):
        if self.demo: raise Denied('Live account connections are disabled in demo mode')
        if provider not in ADAPTERS: raise ValueError('Unsupported connector')
        if not isinstance(label,str) or not label.strip() or len(label)>100: raise ValueError('Invalid account label')
        capabilities=caps if caps is not None else (CAPABILITIES[provider] if write else ['search','read'])
        if (write or (set(capabilities)&{'reply','comment'})) and not self.live_writes:
            raise Denied('Live writes are disabled in read-only mode')
        identity=ADAPTERS[provider].identity(token); id=uid()
        try:
            with self.db() as c: c.execute('INSERT INTO accounts VALUES(?,?,?,?,?,?,?)',(id,provider,label.strip(),identity,'live',json.dumps(capabilities),self.crypto.encrypt(json.dumps(oauth or {'access_token':token}).encode())))
        except sqlite3.IntegrityError:
            raise ValueError('This provider account is already connected') from None
        return id
    def disconnect(self,account_id):
        if not isinstance(account_id,str) or not account_id: raise ValueError('Invalid account ID')
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT id FROM accounts WHERE id=?',(account_id,)).fetchone()
            if not row: raise ValueError('Account not found')
            c.execute('DELETE FROM pending WHERE account_id=?',(account_id,))
            for g in c.execute('SELECT id,accounts FROM grants').fetchall():
                accts=[x for x in json.loads(g['accounts']) if x!=account_id]
                if len(accts)!=len(json.loads(g['accounts'])):
                    c.execute('UPDATE grants SET accounts=?, revoked=CASE WHEN ? THEN 1 ELSE revoked END WHERE id=?',(json.dumps(accts),1 if not accts else 0,g['id']))
            c.execute('DELETE FROM accounts WHERE id=?',(account_id,))
            c.execute('INSERT INTO audit(grant_id,account_id,event,outcome) VALUES(?,?,?,?)',('owner',account_id,'disconnect','deleted'))
        with self.db() as c:
            c.execute('VACUUM')
        return {'ok':True,'id':account_id}
    def create_grant(self,name,accounts,permissions):
        valid={a['id'] for a in self.accounts()}
        if not isinstance(name,str) or not name.strip() or len(name)>100 or not isinstance(accounts,list) or not isinstance(permissions,list) or not accounts or not set(accounts)<=valid or not permissions or not set(permissions)<= {'search','read','reply','comment'}: raise ValueError('Invalid grant')
        token='emcp_'+secrets.token_urlsafe(32); id=uid()
        with self.db() as c: c.execute('INSERT INTO grants VALUES(?,?,?,?,?,0)',(id,name,digest(token),json.dumps(accounts),json.dumps(permissions)))
        return {'id':id,'token':token}
    def grants(self):
        with self.db() as c: return [dict(r) for r in c.execute('SELECT id,name,accounts,permissions,revoked FROM grants')]
    def revoke(self,id):
        with self.db() as c: c.execute('UPDATE grants SET revoked=1 WHERE id=?',(id,))
    def auth(self,t):
        with self.db() as c: r=c.execute('SELECT * FROM grants WHERE digest=? AND revoked=0',(digest(t),)).fetchone()
        if not r: raise Denied('Invalid or revoked grant')
        return {**dict(r),'accounts':json.loads(r['accounts']),'permissions':json.loads(r['permissions'])}
    def _account(self,g,id,cap):
        if id not in g['accounts'] or cap not in g['permissions']: raise Denied('Grant does not allow account or operation')
        with self.db() as c: r=c.execute('SELECT * FROM accounts WHERE id=?',(id,)).fetchone()
        if not r or cap not in json.loads(r['capabilities']): raise Denied('Account lacks consent for this operation')
        return r
    def _credential(self,a):
        from .oauth import exchange,credential
        with self.refresh_lock:
            with self.db() as c: current=c.execute('SELECT secret FROM accounts WHERE id=?',(a['id'],)).fetchone()
            d=json.loads(self.crypto.decrypt(current['secret']))
            if d.get('expires',time.time()+120)<time.time()+60:
                if not d.get('refresh_token'): raise ProviderError('Reconnect required')
                new=credential(exchange(a['provider'],{'grant_type':'refresh_token','refresh_token':d['refresh_token']}),d)
                if ADAPTERS[a['provider']].identity(new['access_token'])!=a['identity']: raise ProviderError('Refreshed account identity mismatch')
                with self.db() as c: c.execute('UPDATE accounts SET secret=? WHERE id=?',(self.crypto.encrypt(json.dumps(new).encode()),a['id']))
                d=new
            return d['access_token']
    def _decorate(self,a,x): return {**x,'account_id':a['id'],'account_label':a['label'],'account_identity':a['identity'],'provider':a['provider'],'mode':a['mode']}
    def _audit(self,g,id,event,outcome):
        with self.db() as c: c.execute('INSERT INTO audit(grant_id,account_id,event,outcome) VALUES(?,?,?,?)',(g['id'],id,event,outcome))
    def search(self,g,q='',accounts=None,cursors=None):
        if not isinstance(q,str) or len(q)>1000 or (accounts is not None and not isinstance(accounts,list)) or (cursors is not None and not isinstance(cursors,dict)): raise ValueError('Invalid search')
        from concurrent.futures import ThreadPoolExecutor
        ids=g['accounts'] if accounts is None else accounts
        if 'search' not in g['permissions'] or not set(ids)<=set(g['accounts']): raise Denied('Search scope denied')
        def run(id):
            try:
                a=self._account(g,id,'search')
                if a['mode']=='demo':
                    if id=='demo-offline': raise ProviderError('Simulated provider outage')
                    values=[x for x in FIXTURES[id] if q.casefold() in (x['title']+' '+x['summary']).casefold()]; next=None
                else:
                    cursor=(cursors or {}).get(id)
                    if cursor:
                        try:
                            envelope=json.loads(self.crypto.decrypt(cursor.encode(),ttl=3600))
                            if envelope['account']!=id or envelope['query']!=q or envelope['grant']!=g['id']: raise ValueError()
                            cursor=envelope['cursor']
                        except Exception: raise ProviderError('Invalid or expired cursor') from None
                    values,next=ADAPTERS[a['provider']].search(self._credential(a),q,cursor)
                    if next: next=self.crypto.encrypt(json.dumps({'account':id,'query':q,'grant':g['id'],'cursor':next}).encode()).decode()
                self._audit(g,id,'search','ok')
                return [self._decorate(a,x) for x in values],{'account_id':id,'status':'ok','cursor':next}
            except (Denied,ProviderError) as e:
                self._audit(g,id,'search','unavailable'); return [],{'account_id':id,'status':'unavailable','reason':str(e)}
            except Exception:
                self._audit(g,id,'search','error'); return [],{'account_id':id,'status':'unavailable','reason':'Provider response failed'}
        with ThreadPoolExecutor(max_workers=6) as pool: results=list(pool.map(run,dict.fromkeys(ids)))
        return {'items':sorted([x for batch,_ in results for x in batch],key=lambda x:x['date'],reverse=True),'accounts':[s for _,s in results]}
    def read(self,g,id,native):
        a=self._account(g,id,'read')
        if a['mode']=='demo':
            x=next((x for x in FIXTURES.get(id,[]) if x['native_id']==native),None)
            if not x: raise ValueError('Item not found')
        else: x=ADAPTERS[a['provider']].read(self._credential(a),native)
        self._audit(g,id,'read','ok'); return self._decorate(a,x)
    def _preview(self,action,x,mode):
        if action=='reply':
            if mode=='live' and not (x.get('reply_to') or '').strip():
                raise ProviderError('Reply destination cannot be verified')
            recipient=x.get('reply_to') or x.get('sender','')
        else:
            recipient=x.get('url') or x.get('sender','')
        return {'title':x['title'],'sender':x.get('sender',''),'recipient':recipient,'url':x.get('url','')}
    def propose(self,g,id,native,action,body):
        if action not in ('reply','comment') or not id or not native or not body or len(body)>20000: raise ValueError('Explicit account, item and valid body required')
        a=self._account(g,id,action)
        if a['mode']=='live' and not self.live_writes: raise Denied('Live writes are disabled in read-only mode')
        x=self.read(g,id,native); preview=self._preview(action,x,a['mode']); p=uid()
        with self.db() as c: c.execute('INSERT INTO pending VALUES(?,?,?,?,?,?,?,?,?)',(p,g['id'],id,native,action,body,int(time.time())+900,'pending',json.dumps(preview)))
        self._audit(g,id,action,'proposed'); return {'proposal_id':p,'item':x,'action':action,'body':body,'sender':preview['sender'],'recipient':preview['recipient'],'status':'Awaiting human approval in dashboard; expires in 15 minutes'}
    def pending(self):
        with self.db() as c: return [dict(r) for r in c.execute("SELECT p.*,a.label,a.identity,a.mode FROM pending p JOIN accounts a ON p.account_id=a.id WHERE p.state='pending' AND p.expires>? ",(int(time.time()),))]
    def approve(self,id):
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            p=c.execute("SELECT * FROM pending WHERE id=? AND state='pending' AND expires>?",(id,int(time.time()))).fetchone()
            if not p: raise ValueError('Proposal expired or already processed')
            g=c.execute('SELECT * FROM grants WHERE id=? AND revoked=0',(p['grant_id'],)).fetchone()
            if not g: raise Denied('Originating grant revoked')
            g={**dict(g),'accounts':json.loads(g['accounts']),'permissions':json.loads(g['permissions'])}
            a=self._account(g,p['account_id'],p['action'])
            if a['mode']=='live' and not self.live_writes: raise Denied('Live writes are disabled in read-only mode')
            c.execute("UPDATE pending SET state='processing' WHERE id=?",(id,))
        outcome=None
        try:
            if a['mode']=='live':
                token=self._credential(a); current=ADAPTERS[a['provider']].read(token,p['native_id'])
                try:
                    current_preview=self._preview(p['action'],current,'live')
                except ProviderError:
                    outcome='target_unverified'
                else:
                    stored=json.loads(p['preview'])
                    if 'sender' not in stored:
                        current_compare={'title':current_preview['title'],'recipient':current_preview['recipient'],'url':current_preview['url']}
                    else:
                        current_compare=current_preview
                    if stored!=current_compare:
                        outcome='target_changed'
                if outcome is None:
                    ADAPTERS[a['provider']].action(token,p['native_id'],p['action'],p['body'])
                    outcome='sent'
            else:
                outcome='simulated'
        except Exception:
            outcome='uncertain_or_failed'
        with self.db() as c: c.execute('UPDATE pending SET state=? WHERE id=?',(outcome,id))
        self._audit(g,p['account_id'],p['action'],outcome)
        return {'status':outcome}
    def reject(self,id):
        if not isinstance(id,str) or not id: raise ValueError('Invalid proposal ID')
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            p=c.execute("SELECT * FROM pending WHERE id=? AND state='pending'",(id,)).fetchone()
            if not p: raise ValueError('Proposal expired or already processed')
            c.execute('DELETE FROM pending WHERE id=?',(id,))
            c.execute('INSERT INTO audit(grant_id,account_id,event,outcome) VALUES(?,?,?,?)',(p['grant_id'],p['account_id'],p['action'],'rejected'))
        return {'status':'rejected'}
    def audit_log(self,limit=50):
        try: lim=max(1,min(200,int(limit)))
        except (TypeError,ValueError): lim=50
        with self.db() as c:
            rows=c.execute(
                'SELECT u.id,u.at,u.grant_id,g.name AS grant_name,u.account_id,a.label AS account_label,u.event,u.outcome '
                'FROM audit u LEFT JOIN grants g ON g.id=u.grant_id LEFT JOIN accounts a ON a.id=u.account_id '
                'ORDER BY u.id DESC LIMIT ?',
                (lim,),
            ).fetchall()
        return [dict(r) for r in rows]
    def purge_expired(self,vacuum=True):
        now_ts=int(time.time())
        counts={}
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            counts['pending']=c.execute("DELETE FROM pending WHERE expires<=? OR state!='pending'",(now_ts,)).rowcount
            counts['mcp_consent']=c.execute('DELETE FROM mcp_consent WHERE expires<=?',(now_ts,)).rowcount
            counts['mcp_codes']=c.execute('DELETE FROM mcp_codes WHERE expires<=?',(now_ts,)).rowcount
            counts['mcp_tokens']=c.execute('DELETE FROM mcp_tokens WHERE expires<=? OR consumed=1 OR grant_id IN (SELECT id FROM grants WHERE revoked=1)',(now_ts,)).rowcount
        if vacuum and sum(counts.values())>0:
            with self.db() as c:
                c.execute('VACUUM')
        return counts
