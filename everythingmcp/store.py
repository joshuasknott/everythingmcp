import sqlite3, os, secrets, hashlib, json, pathlib, contextlib, time, threading
from cryptography.fernet import Fernet, InvalidToken
from . import drafts
from .office import SERVICES
from .adapters import ADAPTERS,CAPABILITIES,FIXTURES,ProviderError
from .access import validate_policy, new_grant, decode_grant, allowed_item, search_result, sort_key

class Denied(Exception): pass
def digest(s): return hashlib.sha256(s.encode()).hexdigest()
def uid(): return secrets.token_urlsafe(18)
SCHEMA_VERSION = 11

class Store:
    def __init__(self,path,key,demo=False,live_writes=False,*,catalog=None,team_policy=None):
        self.path=path; self.crypto=Fernet(key)
        self.revision=uid()
        self.catalog={} if demo else dict(catalog or {})
        self.team_policy=team_policy
        self.local_extensions=team_policy is None and not demo
        if team_policy is not None and (live_writes or demo):
            raise ValueError('Team workspaces are read-only')
        self.refresh_locks=[threading.Lock() for _ in range(64)]
        self.demo=bool(demo); self.live_writes=bool(live_writes)
        with self.db() as c:
            version=c.execute('PRAGMA user_version').fetchone()[0]
            if version>SCHEMA_VERSION: raise RuntimeError('Database schema is newer than this server')
            if version>=6:
                drafts.verify_key(c,self.crypto)
            elif version or c.execute("SELECT 1 FROM sqlite_master WHERE name='accounts'").fetchone():
                # Never migrate or re-encrypt a previous installation under a
                # different key. Early databases have no explicit verifier.
                from .backup import _verify_db_and_key
                _verify_db_and_key(path,key)
            c.executescript(pathlib.Path(__file__).with_name('schema.sql').read_text(encoding='utf-8'))
            if version<2: c.executescript((pathlib.Path(__file__).parent/'migrations'/'002_mcp_oauth.sql').read_text(encoding='utf-8'))
            if version<3: c.executescript((pathlib.Path(__file__).parent/'migrations'/'003_access.sql').read_text(encoding='utf-8'))
            if version<4: c.executescript((pathlib.Path(__file__).parent/'migrations'/'004_hitch.sql').read_text(encoding='utf-8'))
            if version<5:
                c.create_function('hitch_digest', 1, digest)
                c.executescript((pathlib.Path(__file__).parent/'migrations'/'005_safety.sql').read_text(encoding='utf-8'))
            if version<6:
                c.create_function('hitch_verifier',0,lambda: self.crypto.encrypt(drafts.KEY_CHECK))
                c.create_function('hitch_draft',8,lambda *values: drafts.encrypt(self.crypto,*values))
                c.executescript((pathlib.Path(__file__).parent/'migrations'/'006_drafts.sql').read_text(encoding='utf-8'))
            if version<7:
                c.executescript((pathlib.Path(__file__).parent/'migrations'/'007_defaults.sql').read_text(encoding='utf-8'))
            if version<8:
                c.executescript((pathlib.Path(__file__).parent/'migrations'/'008_budget.sql').read_text(encoding='utf-8'))
            if version<9:
                c.executescript((pathlib.Path(__file__).parent/'migrations'/'009_oauth_apps.sql').read_text(encoding='utf-8'))
            if version<10:
                c.executescript((pathlib.Path(__file__).parent/'migrations'/'010_portable.sql').read_text(encoding='utf-8'))
            if version<11:
                c.executescript((pathlib.Path(__file__).parent/'migrations'/'011_events.sql').read_text(encoding='utf-8'))
            if team_policy is not None:
                c.execute('BEGIN IMMEDIATE')
                for row in c.execute("SELECT * FROM active_grants").fetchall():
                    g=decode_grant(row)
                    try:
                        lifetime=(g['ends_at'] or 0)-(row['created_at'] or 0)
                        self.policy(c,g['accounts'],g['permissions'],g['restrictions'],lifetime,g['access'])
                    except ValueError:
                        c.execute('UPDATE grants SET revoked=1 WHERE id=?',(g['id'],))
    def enabled(self,provider):
        if provider not in ADAPTERS and provider not in self.catalog and not self.local_extensions:
            return False
        return self.team_policy is None or provider in self.team_policy['providers']
    def policy(self,c,accounts,permissions,restrictions,duration,access=None):
        policy=validate_policy(c,accounts,permissions,restrictions,duration,access)
        requested={'reply','comment'}.intersection(permissions)
        if requested:
            selected=set(accounts)
            eligible=set()
            for row in c.execute('SELECT id,mode,capabilities FROM accounts'):
                if row['id'] not in selected: continue
                if row['mode']=='live' and not self.live_writes:
                    raise ValueError('Live write permissions are disabled in read-only mode')
                eligible.update(json.loads(row['capabilities']))
            if not requested <= eligible:
                raise ValueError('Choose accounts with consent for the requested actions')
        if self.team_policy is not None:
            if policy['access']: raise ValueError('Delegation is disabled by team policy')
            providers=dict(c.execute('SELECT id,provider FROM accounts'))
            if any(not self.enabled(providers[k]) for k in accounts):
                raise ValueError('Connector disabled by team policy')
            if not set(permissions)<={'search','read'}:
                raise ValueError('Team permissions are read-only')
            if not 0<duration<=self.team_policy['max_seconds']:
                raise ValueError('Choose a grant duration within the team limit')
        return policy
    @contextlib.contextmanager
    def db(self):
        c=sqlite3.connect(self.path,timeout=10); c.row_factory=sqlite3.Row; c.execute('PRAGMA foreign_keys=ON')
        c.execute('PRAGMA secure_delete=ON')
        try:
            with c: yield c
            if c.total_changes:
                self.revision=uid()
        finally: c.close()
    def has_mode(self,mode):
        with self.db() as c:
            if c.execute('SELECT 1 FROM accounts WHERE mode=? LIMIT 1',(mode,)).fetchone(): return True
            return any(('demo' if json.loads(row['public'])['kind']=='demo' else 'live') == mode
                       for row in c.execute('SELECT public FROM hitch_connections'))
    def seed(self):
        with self.db() as c:
            for id,provider,label,identity in [('demo-work-gmail','gmail','Work Gmail','work@example.test'),('demo-personal-gmail','gmail','Personal Gmail','personal@example.test'),('demo-gdrive','gdrive','Work Drive','work@example.test'),('demo-gcalendar','gcalendar','Work Calendar','work@example.test'),('demo-outlook','outlook','Work Outlook','work@outlook.example.test'),('demo-github','github','Work GitHub','demo-dev'),('demo-offline','outlook','Offline test account','offline@example.test')]:
                c.execute('INSERT OR IGNORE INTO accounts VALUES(?,?,?,?,?,?,NULL)',(id,provider,label,identity,'demo',json.dumps(CAPABILITIES[provider])))
    def _caps(self, row, grant):
        if not self.enabled(row['provider']): return []
        if row['provider']=='tool_mapping':
            from . import mappings
            return mappings.capabilities(self,grant,row)
        return json.loads(row['capabilities'])
    def accounts(self,g=None):
        with self.db() as c:
            rows=c.execute('SELECT id,provider,label,identity,mode,capabilities FROM accounts ORDER BY label').fetchall()
            reconnect=set()
            if g is None and not self.demo and self.team_policy is None:
                for account in c.execute("SELECT id,capabilities,secret FROM accounts WHERE provider='gmail' AND mode='live'"):
                    if self._gmail_login(account): reconnect.add(account['id'])
        result=[]
        for r in rows:
            if g is not None and r['id'] not in g['accounts']: continue
            caps=self._caps(r,g)
            if r['mode']=='live' and not self.live_writes:
                caps=[op for op in caps if op in ('search','read')]
            item={**dict(r),'capabilities':caps}
            if g is not None: item['allowed_operations']=[cap for cap in caps if cap in g['permissions']]
            elif r['id'] in reconnect: item['can_reconnect']=True
            result.append(item)
        return result
    def adapter(self,provider):
        if not self.enabled(provider): raise ProviderError('Connector disabled by team policy')
        if provider in ADAPTERS: return ADAPTERS[provider]
        if provider in self.catalog: return self.catalog[provider]
        if self.local_extensions:
            if provider=='webhook_inbox':
                from . import events
                return events.Account(self)
            if provider in SERVICES: return SERVICES[provider].adapter
            from . import sources
            if provider in sources.ADAPTERS: return sources.ADAPTERS[provider]
        raise ProviderError('Connector unavailable. Check the installed catalog.')
    def connect(self,provider,label,token,write=False,oauth=None,caps=None):
        if self.demo: raise Denied('Live account connections are disabled in demo mode')
        if provider not in ADAPTERS and provider not in self.catalog and not (self.local_extensions and provider in SERVICES):
            raise ValueError('Unsupported connector')
        if provider in SERVICES and (write or caps and not set(caps)<={'search','read'}): raise Denied('Read-only connector')
        if not isinstance(token,str) or not token.strip() or token.startswith('emcp_'):
            raise ValueError('Use a separate provider credential')
        if write and not set(CAPABILITIES.get(provider,())) & {'reply','comment'}: raise Denied('Read-only connector')
        if not isinstance(label,str) or not label.strip() or len(label)>100: raise ValueError('Invalid account label')
        capabilities=caps if caps is not None else (CAPABILITIES[provider] if write else ['search','read'])
        if (write or (set(capabilities)&{'reply','comment'})) and not self.live_writes:
            raise Denied('Live writes are disabled in read-only mode')
        if provider=='gmail' and oauth is not None and set(capabilities)=={'search','read'}:
            from .google_mcp import google_identity
            identity,subject=google_identity(token,verified_subject=True)
            oauth={**oauth,'google_sub':subject}
        else:
            identity=self.adapter(provider).identity(token)
        return self._save_account(provider,label,identity,capabilities,oauth or {'access_token':token})
    def _gmail_login(self,row):
        if not row or set(json.loads(row['capabilities']))!={'search','read'} or not row['secret']:
            return None
        try:
            data=json.loads(self.crypto.decrypt(row['secret']))
        except (InvalidToken,ValueError):
            return None
        return data if isinstance(data,dict) and 'refresh_token' in data and 'expires' in data else None
    def gmail_target(self,account_id):
        if self.demo or self.team_policy is not None or not isinstance(account_id,str):
            raise ProviderError('Open the live local installation to reconnect Gmail.')
        with self.db() as db:
            row=db.execute("SELECT * FROM accounts WHERE id=? AND provider='gmail' AND mode='live'",(account_id,)).fetchone()
        login=self._gmail_login(row)
        if not login:
            raise ProviderError('Choose a read-only Gmail account originally connected through Google sign-in.')
        return dict(id=account_id,label=row['label'],identity=row['identity'],oauth_app=login.get('oauth_app'),
                    fingerprint=hashlib.sha256(row['secret']).digest())
    def renew_gmail(self,target,login):
        from .google_mcp import google_identity
        account=target['id']
        if self.demo or self.team_policy is not None:
            raise ProviderError('Reconnection requires a local live account')
        email,subject=google_identity(login['access_token'],verified_subject=True)
        if email!=target['identity']:
            raise ProviderError('Google returned a different account. Reconnect with the original address.')
        # Serialize with token refresh. The account, permissions or credential
        # may have changed while the provider's sign-in page was open.
        with self.refresh_locks[hash(account) % len(self.refresh_locks)], self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute("SELECT * FROM accounts WHERE id=? AND provider='gmail' AND mode='live'",(account,)).fetchone()
            old=self._gmail_login(row)
            if (not old or row['identity']!=email or row['label']!=target['label']
                    or hashlib.sha256(row['secret']).digest()!=target['fingerprint']):
                raise ProviderError('The Gmail connection changed or was removed. Return to Accounts and check it again.')
            if login.get('oauth_app')!=old.get('oauth_app'):
                raise ProviderError('Reconnect using the original application.')
            if old.get('google_sub',subject)!=subject:
                raise ProviderError('Google returned a different account. Use the original Google sign-in.')
            encrypted=self.crypto.encrypt(json.dumps({**login,'google_sub':subject,'gmail_reconnected':True}).encode())
            db.execute('UPDATE accounts SET secret=? WHERE id=?',(encrypted,account))
            db.execute("INSERT INTO audit(grant_id,account_id,event,outcome) VALUES('owner',?,'reconnect','ok')",(account,))
        return account
    def connect_repository(self,repository,label):
        from .github_cli import Repository
        if self.demo or self.team_policy is not None or not self.enabled('github'):
            raise Denied('Use a local live broker to connect GitHub CLI')
        if not isinstance(label,str) or not label.strip() or len(label)>100: raise ValueError('Invalid account label')
        binding=Repository.connect(repository)
        return self._save_account('github',label,binding.identity,['search','read'],{'gh_repository':binding.repo})
    def _save_account(self,provider,label,identity,capabilities,secret):
        id=uid()
        try:
            with self.db() as c:
                c.execute('INSERT INTO accounts VALUES(?,?,?,?,?,?,?)',(id,provider,label.strip(),identity,'live',json.dumps(capabilities),self.crypto.encrypt(json.dumps(secret).encode())))
                if secret.get('oauth_app'):
                    if not self.local_extensions or not c.execute('SELECT 1 FROM hitch_oauth_apps WHERE id=?',(secret['oauth_app'],)).fetchone():
                        raise ProviderError('Sign-in settings changed. Start the connection again.')
                    c.execute('INSERT INTO hitch_oauth_links VALUES(?,?)',(id, secret['oauth_app']))
                c.execute("INSERT INTO audit(grant_id,account_id,event,outcome) VALUES('owner',?,'connect','ok')",(id,))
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
            for g in c.execute('SELECT id,accounts,restrictions,access FROM grants').fetchall():
                accts=[x for x in json.loads(g['accounts']) if x!=account_id]
                if len(accts)!=len(json.loads(g['accounts'])):
                    limits=json.loads(g['restrictions'])
                    limits.pop(account_id,None)
                    empty=not accts and not json.loads(g['access'])
                    c.execute("""UPDATE grants SET accounts=?,restrictions=?,
                        permissions=CASE WHEN ? THEN '[]' ELSE permissions END,
                        revoked=CASE WHEN ? THEN 1 ELSE revoked END WHERE id=?""",
                        (json.dumps(accts),json.dumps(limits),not accts,empty,g['id']))
                    c.execute("INSERT INTO audit(grant_id,account_id,event,outcome) VALUES(?,?,'access','removed')",(g['id'],account_id))
            for row in c.execute('SELECT * FROM profiles').fetchall():
                settings=json.loads(row['settings'])
                if account_id not in settings['accounts']: continue
                settings['accounts'].remove(account_id)
                settings.get('restrictions',{}).pop(account_id,None)
                if not settings['accounts']: settings['permissions']=[]
                if not settings['accounts'] and not settings.get('access'):
                    c.execute('DELETE FROM profiles WHERE name=?',(row['name'],))
                else:
                    c.execute('UPDATE profiles SET settings=? WHERE name=?',(json.dumps(settings),row['name']))
            c.execute('DELETE FROM accounts WHERE id=?',(account_id,))
            c.execute('INSERT INTO audit(grant_id,account_id,event,outcome) VALUES(?,?,?,?)',('owner',account_id,'disconnect','deleted'))
        with self.db() as c:
            c.execute('VACUUM')
        return {'ok':True,'id':account_id}
    def create_grant(self,name,accounts,permissions,restrictions=None,duration=0,shortcut=None,access=None):
        if not isinstance(name,str) or not name.strip() or len(name)>100: raise ValueError('Invalid grant name')
        if shortcut is not None and (not self.demo or shortcut not in ('work','personal')):
            raise ValueError('Unknown demo shortcut')
        name=name.strip()
        token='emcp_'+secrets.token_urlsafe(32); id=uid()
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            policy=self.policy(c,accounts,permissions,restrictions,duration,access)
            origin='demo:'+shortcut if shortcut else 'manual'
            if shortcut:
                # A shortcut has a single active slot. Rotate its in-memory
                # credential only if the original policy is still identical.
                row=c.execute("SELECT * FROM active_grants WHERE origin=?",(origin,)).fetchone()
                if row:
                    previous=decode_grant(row)
                    if (all(previous[k]==policy[k] for k in ('accounts','permissions','restrictions','access'))
                            and not previous['ends_at'] and not duration):
                        c.execute("UPDATE grants SET digest=? WHERE id=?",(digest(token),row['id']))
                        c.execute("INSERT INTO audit(grant_id,event,outcome) VALUES(?,'grant','rotated')",(row['id'],))
                        return {'id':row['id'],'token':token}
                    c.execute("UPDATE grants SET revoked=1 WHERE id=?",(row['id'],))
            elif c.execute("SELECT 1 FROM active_grants WHERE origin IN ('manual','legacy') AND name=? COLLATE NOCASE",(name,)).fetchone():
                raise ValueError('An active grant already has this name. Choose another name or revoke it first.')
            new_grant(c,id,name,digest(token),policy,origin)
        return {'id':id,'token':token}
    def save_profile(self,name,accounts,permissions,restrictions=None,duration=0,access=None):
        if not isinstance(name,str) or not name.strip() or len(name)>80: raise ValueError('Enter a profile name')
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            policy=self.policy(c,accounts,permissions,restrictions,duration,access)
            if not c.execute("INSERT OR IGNORE INTO profiles VALUES(?,?)",(name.strip(),json.dumps(policy))).rowcount:
                raise ValueError('Profile name already in use')
            c.execute("INSERT INTO audit(grant_id,event,outcome) VALUES('owner','profile','created')")
        return {'ok':True}
    def profiles(self):
        with self.db() as c:
            return [dict(name=r['name'],**json.loads(r['settings'])) for r in c.execute('SELECT * FROM profiles ORDER BY name')]
    def delete_profile(self,name):
        with self.db() as c:
            if c.execute("DELETE FROM profiles WHERE name=?",(name,)).rowcount:
                c.execute("INSERT INTO audit(grant_id,event,outcome) VALUES('owner','profile','deleted')")
        return {'ok':True}
    def grants(self):
        with self.db() as c:
            return [dict(r,access=json.loads(r['access'])) for r in c.execute('SELECT id,name,accounts,permissions,access,revoked,restrictions,ends_at,origin,created_at,COALESCE(ends_at<=unixepoch(),0) AS expired FROM grants ORDER BY rowid DESC')]
    def revoke(self,id):
        with self.db() as c: c.execute('UPDATE grants SET revoked=1 WHERE id=?',(id,))
    def revoke_all(self):
        with self.db() as c:
            count=c.execute('UPDATE grants SET revoked=1 WHERE revoked=0').rowcount
            c.execute("DELETE FROM mcp_consent")
            c.execute("INSERT INTO audit(grant_id,event,outcome) VALUES('owner','revoke_all','ok')")
        return {'count':count}
    def auth(self,t):
        with self.db() as c: r=c.execute('SELECT * FROM active_grants WHERE digest=?',(digest(t),)).fetchone()
        if not r: raise Denied('Invalid or revoked grant. Check whether access has expired.')
        return decode_grant(r)
    def _account(self,g,id,cap):
        if id not in g['accounts'] or cap not in g['permissions']: raise Denied('Grant does not allow account or operation')
        with self.db() as c:
            r=c.execute('SELECT a.* FROM accounts a JOIN active_grants g ON g.id=? WHERE a.id=?',(g['id'],id)).fetchone()
        if not r or cap not in self._caps(r,g): raise Denied('Account lacks consent for this operation')
        return r
    def _credential(self,a):
        from .oauth import exchange,credential
        with self.refresh_locks[hash(a['id']) % len(self.refresh_locks)]:
            with self.db() as c: current=c.execute('SELECT secret,capabilities FROM accounts WHERE id=?',(a['id'],)).fetchone()
            if current is None: raise Denied('Account disconnected')
            d=json.loads(self.crypto.decrypt(current['secret']))
            if a['provider']=='github' and set(d)=={'gh_repository'}:
                from .github_cli import Repository
                if self.team_policy is not None or self.demo:
                    raise Denied('GitHub CLI requires a local live service')
                return Repository(d['gh_repository'],a['identity'])
            if d.get('expires',time.time()+120)<time.time()+60:
                if not d.get('refresh_token'): raise ProviderError('Reconnect required')
                options={'store':self, 'app':d['oauth_app']} if d.get('oauth_app') else {}
                reply=exchange(a['provider'],{'grant_type':'refresh_token','refresh_token':d['refresh_token']},**options)
                if a['provider'] in SERVICES and 'scope' in reply:
                    from .oauth import scopes
                    scopes(a['provider'],reply,[])
                new=credential(reply,d)
                if a['provider']=='gmail' and set(json.loads(current['capabilities']))=={'search','read'}:
                    from .google_mcp import google_identity
                    from .oauth import check_gmail_read_scopes
                    if d.get('gmail_reconnected') and 'scope' in reply: check_gmail_read_scopes(reply)
                    identity,subject=google_identity(new['access_token'],verified_subject=True)
                    if subject!=d.get('google_sub',subject): raise ProviderError('Refreshed Google account mismatch')
                    new['google_sub']=subject
                    if d.get('gmail_reconnected'): new['gmail_reconnected']=True
                else:
                    identity=self.adapter(a['provider']).identity(new['access_token'])
                if identity!=a['identity']: raise ProviderError('Refreshed account identity mismatch')
                with self.db() as c:
                    if not c.execute('UPDATE accounts SET secret=? WHERE id=? AND secret=?',
                            (self.crypto.encrypt(json.dumps(new).encode()),a['id'],current['secret'])).rowcount:
                        raise ProviderError('Account changed during refresh. Try again.')
                d=new
            return d['access_token']
    def _decorate(self,a,x,*,can_read=True):
        result={**{k:v for k,v in x.items() if not k.startswith('_')},'account_id':a['id'],
                'account_label':a['label'],'account_identity':a['identity'],'provider':a['provider'],'mode':a['mode']}
        if can_read and a['provider']=='gmail' and a['mode']=='live' and not result.get('url'):
            from urllib.parse import quote
            account=quote(a['identity'],safe='')
            item=quote(str(x.get('thread') or x['native_id']),safe='')
            result['url']=f'https://mail.google.com/mail/u/{account}/#all/{item}'
        return result
    def diagnose(self,account_id):
        with self.db() as c:
            a=c.execute('SELECT * FROM accounts WHERE id=?',(account_id,)).fetchone()
        if not a: raise ValueError('Account not found')
        if a['provider']=='tool_mapping':
            from . import mappings
            result=mappings.diagnose(self,a)
            self._audit({'id':'owner'},account_id,'diagnostic',result['status'])
            return result
        try:
            if a['mode']=='demo':
                if account_id=='demo-offline': raise ProviderError('Simulated provider outage')
            elif self.adapter(a['provider']).identity(self._credential(a))!=a['identity']:
                raise ProviderError('Account identity changed. Reconnect the original account.')
        except (ProviderError,Denied) as exc:
            result={'status':'unavailable','message':str(exc)}
        except Exception:
            result={'status':'unavailable','message':'Identity check failed. Check the connection and try again.'}
        else:
            result={'status':'ok','message':'Demo identity available' if a['mode']=='demo' else 'Provider confirmed the account identity'}
        self._audit({'id':'owner'},account_id,'diagnostic',result['status'])
        return result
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
                    if a['provider']=='tool_mapping':
                        from . import mappings
                        values,next=mappings.search(self,g,a,q,cursor)
                    else:
                        adapter=self.adapter(a['provider'])
                        limits=g['restrictions'].get(id)
                        if limits and hasattr(adapter,'scoped_search'):
                            values,next=adapter.scoped_search(self._credential(a),q,cursor,limits)
                        else:
                            values,next=adapter.search(self._credential(a),q,cursor)
                    if next: next=self.crypto.encrypt(json.dumps({'account':id,'query':q,'grant':g['id'],'cursor':next}).encode()).decode()
                self._account(g,id,'search')
                self._audit(g,id,'search','ok')
                can_read='read' in g['permissions'] and 'read' in self._caps(a,g)
                return [self._decorate(a,search_result(x,can_read=can_read),can_read=can_read)
                        for x in values if allowed_item(g,a,x)],{'account_id':id,'status':'ok','cursor':next}
            except (Denied,ProviderError) as e:
                self._audit(g,id,'search','unavailable'); return [],{'account_id':id,'status':'unavailable','reason':str(e)}
            except Exception:
                self._audit(g,id,'search','error'); return [],{'account_id':id,'status':'unavailable','reason':'Provider response failed'}
        with ThreadPoolExecutor(max_workers=6) as pool: results=list(pool.map(run,dict.fromkeys(ids)))
        return {'items':sorted([x for batch,_ in results for x in batch],key=sort_key,reverse=True),'accounts':[s for _,s in results]}
    def read(self,g,id,native):
        a=self._account(g,id,'read')
        if a['provider']=='github' and not allowed_item(g,a,{'native_id':native}):
            raise Denied('Item outside the permitted repositories')
        if a['mode']=='demo':
            x=next((x for x in FIXTURES.get(id,[]) if x['native_id']==native),None)
            if not x: raise ValueError('Item not found')
        elif a['provider']=='tool_mapping':
            from . import mappings
            x=mappings.read(self,g,a,native)
        else: x=self.adapter(a['provider']).read(self._credential(a),native)
        self._account(g,id,'read')
        if x['native_id']!=native or not allowed_item(g,a,x):
            self._audit(g,id,'read','denied')
            raise Denied('Item unavailable within this grant')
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
        expires=min(int(time.time())+900,g['ends_at'] or float('inf'))
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            self._account(g,id,action)
            encrypted=drafts.encrypt(self.crypto,p,g['id'],id,native,action,expires,body,json.dumps(preview))
            c.execute('INSERT INTO pending VALUES(?,?,?,?,?,?,?,?,?)',(p,g['id'],id,native,action,encrypted,expires,'pending','{}'))
            c.execute("INSERT INTO audit(grant_id,account_id,event,outcome) VALUES(?,?,?,'proposed')",(g['id'],id,action))
        return {'proposal_id':p,'item':x,'action':action,'body':body,'sender':preview['sender'],
                'from_identity':a['identity'],'recipient':preview['recipient'],'expires':expires,
                'state':'pending','status':'Awaiting owner review in Hitch.' +
                (' Poll action_status with this proposal_id.' if g.get('receipts') else '')}
    def action_receipt(self,g,proposal_id,wait=0,*,cancel=False,stop=None):
        deadline=time.monotonic()+wait
        while True:
            with self.db() as c:
                if cancel: c.execute('BEGIN IMMEDIATE')
                args=(proposal_id,g['id'])
                receipt=c.execute("""SELECT r.* FROM hitch_receipts r JOIN active_grants g ON g.id=r.grant_id
                    WHERE r.id=? AND r.grant_id=? AND r.expires>unixepoch()""",args).fetchone()
                if receipt is None:
                    receipt=c.execute("""SELECT p.* FROM pending p JOIN active_grants g ON g.id=p.grant_id
                        WHERE p.id=? AND p.grant_id=?""",args).fetchone()
                if not receipt or receipt['account_id'] not in g['accounts']:
                    raise Denied('Proposal unavailable to this app or expired')
                state=receipt['state']
                if state=='pending' and receipt['expires']<=time.time(): state='expired'
                if cancel and state=='pending':
                    c.execute("UPDATE pending SET state='cancelled',body='',preview='{}' WHERE id=?",(proposal_id,))
                    c.execute("INSERT INTO audit(grant_id,account_id,event,outcome) VALUES(?,?,'proposal','withdrawn')",
                              (g['id'],receipt['account_id']))
                    state='cancelled'
                if cancel or state not in ('pending','processing') or time.monotonic()>=deadline or (stop and stop.is_set()):
                    return dict(proposal_id=proposal_id,account_id=receipt['account_id'],state=state)
            time.sleep(.15)
    def pending(self):
        with self.db() as c:
            return [drafts.reveal(self.crypto,r) for r in c.execute("""
                SELECT p.*,a.label,a.identity,a.mode,g.name AS grant_name FROM pending p
                JOIN accounts a ON p.account_id=a.id JOIN active_grants g ON g.id=p.grant_id
                WHERE p.state='pending' AND p.expires>unixepoch() ORDER BY p.expires""")]
    def approve(self,id):
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            p=c.execute("SELECT * FROM pending WHERE id=? AND state IN ('pending','cancelled') AND expires>?",(id,int(time.time()))).fetchone()
            if not p: raise ValueError('Proposal expired or already processed')
            g=c.execute('SELECT * FROM active_grants WHERE id=?',(p['grant_id'],)).fetchone()
            if not g or p['state']!='pending': raise Denied('Originating grant revoked or expired')
            p=drafts.reveal(self.crypto,p)
            g=decode_grant(g)
            a=self._account(g,p['account_id'],p['action'])
            if a['mode']=='live' and not self.live_writes: raise Denied('Live writes are disabled in read-only mode')
            c.execute("UPDATE pending SET state='processing' WHERE id=?",(id,))
        outcome=None
        try:
            if a['mode']=='live':
                token=self._credential(a); current=self.adapter(a['provider']).read(token,p['native_id'])
                try:
                    if current['native_id']!=p['native_id'] or not allowed_item(g,a,current):
                        raise ProviderError('Target outside policy')
                    current_preview=self._preview(p['action'],self._decorate(a,current),'live')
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
                    self._account(g,p['account_id'],p['action'])
                    if p['expires']<=time.time(): raise Denied('Proposal expired')
                    kwargs={'verified':current} if a['provider'] in ('gmail','imap_smtp') else {}
                    self.adapter(a['provider']).action(token,p['native_id'],p['action'],p['body'],**kwargs)
                    outcome='sent'
            else:
                outcome='simulated'
        except Denied:
            outcome='cancelled'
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
            c.execute("UPDATE pending SET state='rejected' WHERE id=?",(id,))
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
            from . import events
            expired_events=events.purge(c)
            if expired_events: counts['hitch_events']=expired_events
            for table in ('hitch_tasks','hitch_previews','hitch_receipts','hitch_retired'):
                count=c.execute(f"""DELETE FROM {table} WHERE expires<=?
                    OR grant_id NOT IN (SELECT id FROM active_grants)""",(now_ts,)).rowcount
                if count: counts[table]=count
            c.execute("""UPDATE pending SET state='expired' WHERE state='pending' AND expires<=?""",(now_ts,))
            # A crash during delivery has an unknown outcome. Never retry it.
            c.execute("""INSERT INTO audit(grant_id,account_id,event,outcome)
                         SELECT grant_id,account_id,action,'uncertain_or_failed' FROM pending
                         WHERE state='processing' AND expires<=?""",(now_ts-3600,))
            counts['pending']=c.execute("""DELETE FROM pending WHERE
                (state='processing' AND expires<=?) OR
                (state!='processing' AND (expires<=? OR state!='pending'
                 OR grant_id NOT IN (SELECT id FROM active_grants)))""",(now_ts-3600,now_ts)).rowcount
            counts['mcp_consent']=c.execute('DELETE FROM mcp_consent WHERE expires<=?',(now_ts,)).rowcount
            counts['mcp_codes']=c.execute('DELETE FROM mcp_codes WHERE expires<=?',(now_ts,)).rowcount
            counts['mcp_tokens']=c.execute("DELETE FROM mcp_tokens WHERE expires<=? OR (consumed=1 AND kind='access') OR grant_id NOT IN (SELECT id FROM active_grants)",(now_ts,)).rowcount
        if vacuum and sum(counts.values())>0:
            with self.db() as c:
                c.execute('VACUUM')
        return counts
