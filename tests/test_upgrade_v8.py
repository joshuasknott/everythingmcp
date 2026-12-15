"""Hitch 2.1.1 → 3.0. Build a v8 installation without invoking the new Store.

The schema and migrations up through 008 are unchanged from 70a2e76. Insert
the old wire formats directly so the fixture never silently acquires a new
grant, role, spending policy, tool annotation, agent model or encryption field.
Everything lives in a temporary directory. No keyring, profile or service
credentials from the machine are used.
"""
import asyncio
from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet, InvalidToken
import httpx

from everythingmcp import (
    agents, backup, budgets, clients, events, management, mcp_content, oauth, registry, requests, server,
    tool_sources,
)
from everythingmcp.desktop import LocalServer
from everythingmcp.mcp_auth import BrokerAuth
from everythingmcp.store import SCHEMA_VERSION, Store, Denied
from everythingmcp.tasks import Runtime


SCHEMA = Path(__file__).resolve().parents[1]/'everythingmcp'
ORIGIN = 'http://127.0.0.1:8765'
TOKEN = 'emcp_upgrade_fixture'
OAUTH = 'emcp_at_upgrade_fixture'
KEY = 'fixture-api-key-211'
ACCESS = dict(agents={'coding':'ask','analysis':'allow'},tools={'browser':'ask'},
              agent_tools={'coding':['browser']}, default_agent='coding',default_model='pinned')
REPOS = {'work':['team/checkout']}


def encode(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':'))


def sha(text):
    return sha256(text.encode()).hexdigest()


def legacy(path, key, version=8):
    """Simulate an encrypted, live-mode installation with no external dependencies."""
    cipher = Fernet(key)
    expires = int(time.time()) + 600

    def encrypted(value):
        return cipher.encrypt(encode(value).encode())

    with closing(sqlite3.connect(path)) as db, db:
        db.create_function('hitch_digest',1,sha)
        db.create_function('hitch_verifier',0,lambda: cipher.encrypt(b'Hitch local database key v1'))
        db.create_function('hitch_draft',8,lambda *fields: encrypted(['draft',*fields]))
        db.executescript((SCHEMA/'schema.sql').read_text(encoding='utf-8'))
        for n in range(2, version+1):
            script, = (SCHEMA/'migrations').glob(f'{n:03d}_*.sql')
            db.executescript(script.read_text(encoding='utf-8'))
        assert db.execute('PRAGMA user_version').fetchone()[0]==version
        db.execute("""INSERT INTO accounts VALUES('work','github','Work','fixture-work','live',
                      '["search","read","comment"]',?)""", (encrypted(dict(access_token='local-test-git')),))
        db.execute("""INSERT INTO accounts VALUES('personal','outlook','Personal','private@example.test','live',
                      '["search","read"]',?)""", (encrypted(dict(access_token='local-test-mail',
                          refresh_token='local-refresh',expires=expires)),))
        code = dict(kind='acp', model='unselected',models=['pinned','unselected'], timeout=120)
        direct = dict(kind='openai',model='fixture',models=['fixture'],timeout=60,max_output_tokens=64)
        for template,agent_id,secret in (
                (code,'coding',dict(command=sys.executable,args=['offline-agent.py'],env={'NO_NETWORK':'1'},
                                    home='',cwd='',auth_method='')),
                (direct,'analysis',dict(api_key=KEY))):
            info = dict(template,supports_tools=agent_id=='coding')
            db.execute('INSERT INTO hitch_connections VALUES(?,?,?,?,?)',
                       (agent_id,'agent',agent_id,encode(info),encrypted([agent_id,dict(template,**secret)])))
        fields = dict(name='run_test',description='Inspect the test site',input_schema={'type':'object'})
        extra = {'outputSchema':None,'annotations':None}
        tool = dict(fields,id='browser',signature=sha(encode([fields,extra])))
        public = dict(kind='http',tools=[tool])
        config = dict(kind='http',url='https://fixture.invalid/mcp',timeout=15,token='local-tool-token')
        db.execute('INSERT INTO hitch_connections VALUES(?,?,?,?,?)',
                   ('source','source','Browser',encode(public),encrypted(['source',config])))
        limits = dict(monthly_tasks=2,route='review',tier='preferred',input_rate=1_000_000,
                      output_rate=1_000_000,monthly_usd=250_000)
        db.execute("INSERT INTO hitch_limits VALUES('analysis','a',?)",(encode(limits),))
        db.execute("INSERT INTO hitch_provider_limits VALUES('openai','b',100000)")
        db.execute("""INSERT INTO hitch_usage(task,connection,provider,estimate,settled)
                   VALUES('dispatch','analysis','openai',100000,0)""")

        def grant(grant_id,token,permissions,access,*,seconds=0,revoked=0,origin='manual',receipts=1):
            db.execute("""INSERT INTO grants(id,name,digest,accounts,permissions,revoked,
                          restrictions,origin,created_at,ends_at,access,receipts)
                          VALUES(?,?,?,'["work"]',?,?,?,?,unixepoch(),unixepoch()+NULLIF(?,0),?,?)""",
                       (grant_id,grant_id,sha(token),encode(permissions),revoked,encode(REPOS),
                        origin,seconds,encode(access),receipts))
        grant('editor',TOKEN,['search','read','comment'],ACCESS)
        grant('old','old-token',['search'],{},origin='legacy',receipts=0)
        grant('client-login','unused',['search','read'],{},seconds=600,origin='oauth')
        grant('blocked','blocked-token',['search'],{},revoked=1)
        grant('expired','expired-token',['search'],{},seconds=-100)
        saved = dict(accounts=['work'],permissions=['search'],restrictions=REPOS,duration=600,access={})
        db.execute("INSERT INTO profiles VALUES('Read titles',?)",(encode(saved),))
        client = dict(client_id='local-client',client_name='Fixture',redirect_uris=['http://127.0.0.1:10999/cb'],
                      token_endpoint_auth_method='none',grant_types=['authorization_code','refresh_token'],
                      response_types=['code'])
        db.execute("INSERT INTO mcp_clients VALUES('local-client',?,unixepoch())",(encrypted(client),))
        for kind, token in (('access',OAUTH),('refresh','emcp_rt_fixture')):
            db.execute("""INSERT INTO mcp_tokens VALUES(?,?,'local-client','client-login',?,'family',
                          '["mcp"]',?,0)""",(sha(token),kind,ORIGIN+'/mcp',expires))
        db.execute("INSERT INTO mcp_codes VALUES('code','local-client','client-login','{}',?)",(expires,))
        db.execute("INSERT INTO mcp_consent VALUES('unused-consent','local-client','{}',?)",(expires,))

        for item, state in (('draft','pending'),('outbox','processing')):
            preview = dict(title='Checkout',sender='fixture',recipient='https://example.org/team/checkout/issues/8')
            message = ['draft',item,'editor','work','team/checkout#8','comment',expires,'draft text',encode(preview)]
            db.execute("""INSERT INTO pending VALUES(?,'editor','work','team/checkout#8','comment',?,?,?,'{}')""",
                       (item,encrypted(message),expires,state))
        db.execute("INSERT INTO hitch_previews VALUES('preview','editor',?,?)",
                   (expires,encrypted(['preview:preview',[{'excerpt':'Reviewed words'}]])))
        db.execute("INSERT INTO hitch_receipts VALUES('closed','editor','work','cancelled',?)",(expires,))
        payload = dict(prompt='Investigate #8',tools=[],tool_names=[],provider='acp')
        for state in ('running','queued','completed','awaiting_approval'):
            task = 'task-' + state
            output = encrypted(['output:'+task,{'text':'Saved answer'}]) if state=='completed' else None
            db.execute("""INSERT INTO hitch_tasks(id,grant_id,kind,target,label,model,state,expires,
                          request_key,fingerprint,payload,output,review_until)
                          VALUES(?,'editor','agent','coding','Coding','pinned',?,?,?,?,?,?,?)""",
                       (task,state,expires,sha(task),'fingerprint',encrypted(['task:'+task,payload]),
                        output,expires))


def version_of(path):
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
        return db.execute('PRAGMA user_version').fetchone()[0]


class Upgrade211(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.path, self.key = self.root/'desktop.sqlite', Fernet.generate_key()
        legacy(self.path,self.key)
        self.enterContext(patch.object(clients,'installed_agents',return_value={}))
        self.enterContext(patch('everythingmcp.desktop.vault_key',side_effect=AssertionError('Unexpected vault use')))
        self.agent = self.enterContext(patch('everythingmcp.agents.run_agent',side_effect=AssertionError('No agent')))
        self.enterContext(patch('subprocess.Popen',side_effect=AssertionError('No process')))

    def test_grant_surface_and_saved_credentials_remain_exact(self):
        store = Store(self.path,self.key)
        runtime = Runtime(store,ORIGIN)
        self.addCleanup(runtime.close)
        work = store.auth(TOKEN)
        self.assertEqual(work['accounts'],['work'])
        self.assertEqual(work['access'],ACCESS)
        self.assertEqual(work['restrictions'],REPOS)
        for previous in ('blocked-token','expired-token'):
            with self.assertRaises(Denied):
                store.auth(previous)
        old = store.auth('old-token')
        self.assertFalse(old['receipts'])
        self.assertEqual({x['name'] for x in server.tool_defs(old,runtime)},{'accounts','search'})
        info = requests.discover(store,work)
        self.assertEqual({x['id']:x['permission'] for x in info['agents']},ACCESS['agents'])
        self.assertEqual(info['routes'],[dict(agent_id='analysis',route='review',tier='preferred')])
        self.assertEqual([(x['id'],x['permission']) for x in info['tools']],[('browser','ask')])
        self.assertEqual((info['default_agent'],info['default_model']),('coding','pinned'))
        self.assertEqual(info['accounts'][0]['allowed_operations'],['search','read'])
        self.assertEqual(store.action_receipt(work,'closed')['state'],'cancelled')
        with self.assertRaises(Denied):
            store.action_receipt(old,'closed')
        self.assertNotIn('local-tool-token',str(info))
        self.assertNotIn(KEY,str(info))
        self.assertNotIn('private@example.test',str(info))
        self.assertEqual(store.profiles()[0]['restrictions'],REPOS)
        self.assertEqual(mcp_content.capabilities(runtime,work),{'tools':{}})
        for kind in ('resources','prompts'):
            self.assertEqual(mcp_content.dispatch(runtime,work,kind+'/list',{})[kind],[])
        with store.db() as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],SCHEMA_VERSION)
            self.assertFalse(db.execute('PRAGMA foreign_key_check').fetchall())
            for table in ('hitch_oauth_apps','hitch_oauth_links','hitch_portable','hitch_events'):
                self.assertEqual(db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)
            direct = registry.profile(store,db,'analysis')
            self.assertEqual(direct['api_key'],KEY)
            self.assertEqual(agents.validate_profile(direct),direct)
            agent = registry.profile(store,db,'coding')
            self.assertEqual(agents.validate_profile(agent),agent)
            self.assertEqual(agent['args'],['offline-agent.py'])
            self.assertEqual(agent['env'],{'NO_NETWORK':'1'})
            source = registry.profile(store,db,'source')
            self.assertEqual(tool_sources.validate_config(source),source)
            for key in ('import_prompts','import_resources','modern'):
                self.assertNotIn(key,source)
            tool = registry.catalog(db)[1]['browser']
            expected = tool_sources.descriptor('run_test','Inspect the test site',{'type':'object'},
                                               extra={'outputSchema':None,'annotations':None})
            self.assertEqual(tool['signature'],expected['signature'])
            self.assertEqual(requests.prepare(store,db,work,'tool',dict(tool_id='browser'))[-1],'ask')
            request = requests.prepare(store,db,work,'agent',dict(prompt='Do not dispatch',tools=['browser'],
                                        share_id='preview',from_tasks=['task-completed']))
            self.assertEqual((request[0],request[2],request[-1]),('coding','pinned','ask'))
            self.assertEqual(request[3]['sources'],[{'excerpt':'Reviewed words'}])
            self.assertEqual(request[3]['handoffs'][0]['result'],'Saved answer')
            with self.assertRaises(Denied):
                requests.prepare(store,db,work,'agent',dict(prompt='No',agent_id='analysis',tools=['browser']))
            with self.assertRaises(Denied):
                requests.prepare(store,db,old,'agent',dict(prompt='No',agent_id='coding'))
        snapshot = management.snapshot(runtime)
        self.assertNotIn(KEY,str(snapshot))
        self.assertEqual(snapshot['events'],{'count':0,'pending':0})
        new = events.manage(runtime,dict(action='create',label='New',confirm=True),'fixture-owner')
        self.assertNotIn(new['id'],[x['id'] for x in store.accounts(work)])
        with self.assertRaises(Denied):
            store.read(work,new['id'],'ignore')
        self.assertEqual(Store(self.path,self.key).auth(TOKEN),work)

    def test_old_provider_and_profile_caps_still_stop_dispatch(self):
        store = Store(self.path,self.key)
        current = budgets.manage(store,{'id':'analysis'},save=False)
        self.assertEqual(current['months'][0]['held'],1)
        # A fixture created at the end of the month may fall in the previous period.
        same_month = current['months'][0]['month'] == current['month']
        self.assertEqual(float(current['provider_total']),0.1 if same_month else 0)
        self.assertEqual(float(current['policy']['monthly_usd']),0.25)
        self.assertEqual(current['revision'],'a.b')
        with store.db() as db:
            profile = registry.catalog(db)[0]['analysis']
            started = db.execute("SELECT started FROM hitch_usage WHERE task='dispatch'").fetchone()[0]
            with self.assertRaisesRegex(budgets.Limit,'provider'):
                budgets.quote(db,profile,'Still held',now=started)
            db.execute("UPDATE hitch_provider_limits SET ceiling=500000")
            with self.assertRaisesRegex(budgets.Limit,'profile'):
                budgets.quote(db,profile,'x'*160000,now=started)
            db.execute("""INSERT INTO hitch_usage(task,connection,provider,estimate,settled,started)
                          VALUES('another','analysis','openai',100,1,?)""",(started,))
            with self.assertRaisesRegex(budgets.Limit,'task limit'):
                budgets.quote(db,profile,'Short request',now=started)
        self.agent.assert_not_called()

    def test_new_signin_settings_leave_old_oauth_binding_and_app_visibility_unchanged(self):
        # Provide a simulated 2.1.1 vault application and intercept every token exchange.
        env = {'EMCP_MICROSOFT_CLIENT_ID':'legacy-id','EMCP_MICROSOFT_CLIENT_SECRET':'legacy-secret'}
        self.enterContext(patch.object(oauth,'os',SimpleNamespace(environ=env)))
        self.enterContext(patch('everythingmcp.github_cli.executable',return_value=None))
        exchange = self.enterContext(patch.object(oauth,'exchange',return_value={'access_token':'renewed'}))
        adapter = SimpleNamespace(identity=lambda _: 'private@example.test')
        self.enterContext(patch.dict('everythingmcp.store.ADAPTERS',outlook=adapter))
        with LocalServer(self.path,self.key,port=0) as app, httpx.Client(
                base_url=app.url,trust_env=False,timeout=5) as client:
            self.assertEqual(client.get('/healthz').json(),{'status':'ok'})
            def owner(operation,token=app.owner,**data):
                return client.post('/api/owner/'+operation,json=data,
                    headers={'Authorization':'Bearer '+token,'Origin':app.url})
            self.assertEqual(owner('readiness',TOKEN).status_code,401)
            readiness = owner('readiness').raise_for_status().json()
            self.assertEqual(readiness['mcp_endpoint'],app.url+'/mcp')
            self.assertEqual(readiness['oauth_apps'],[])
            self.assertNotIn('legacy-secret',str(readiness))
            self.assertFalse(readiness['live_writes'])
            providers = {x['id']:x for x in readiness['providers']}
            self.assertEqual(len(providers),len(readiness['providers']))
            self.assertIn('imap',providers)
            self.assertNotIn('imap_smtp',providers)
            self.assertFalse(providers['gmail']['configured'])
            for identity in ('outlook','mscalendar'):
                self.assertTrue(providers[identity]['configured'])
                self.assertEqual(providers[identity]['callback_url'],app.url+'/oauth/callback/'+identity)
            saved = owner('oauth_app_add',family='MICROSOFT',label='New sign-in',confirm=True,
                          client_id='new-id',client_secret='new-secret').raise_for_status().json()
            added = owner('readiness').raise_for_status().json()
            self.assertNotIn('new-secret',str(added))
            self.assertEqual(added['oauth_apps'],[saved])
            self.assertEqual(saved['accounts'],0)
            self.assertEqual(oauth.config('outlook',store=app.store,app=saved['id'])[:2],('new-id','new-secret'))
            self.assertEqual(oauth.config('outlook')[:2],('legacy-id','legacy-secret'))
            with app.store.db() as db:
                account = db.execute("SELECT * FROM accounts WHERE id='personal'").fetchone()
                expired = dict(json.loads(app.store.crypto.decrypt(account['secret'])),expires=1)
                db.execute("UPDATE accounts SET secret=? WHERE id='personal'",
                           (app.store.crypto.encrypt(encode(expired).encode()),))
            self.assertEqual(app.store._credential(account),'renewed')
            exchange.assert_called_once_with('outlook',dict(grant_type='refresh_token',refresh_token='local-refresh'))
            self.assertEqual([x['id'] for x in app.store.accounts(app.store.auth(TOKEN))],['work'])
            self.assertEqual(owner('readiness').json()['oauth_apps'],[saved])

    def test_oauth_bound_to_exact_resource_and_team_safety(self):
        store = Store(self.path,self.key)
        local = BrokerAuth(store,ORIGIN)
        active = local.authenticate_mcp(OAUTH)
        self.assertEqual(active['id'],'client-login')
        self.assertEqual(active['restrictions'],REPOS)
        self.assertEqual(active['access'],{})
        client = asyncio.run(local.get_client('local-client'))
        original = asyncio.run(local.load_refresh_token(client,'emcp_rt_fixture'))
        self.assertEqual(original.subject,active['id'])
        shifted = BrokerAuth(store,'http://127.0.0.1:9001')
        with self.assertRaises(Denied):
            shifted.authenticate_mcp(OAUTH)
        self.assertIsNone(asyncio.run(shifted.load_refresh_token(client,'emcp_rt_fixture')))
        remote = Runtime(store,'https://fixture.invalid')
        self.addCleanup(remote.close)
        self.assertFalse(remote.enabled)
        self.assertIsNone(events.summary(store))
        team = Store(self.path,self.key,team_policy=dict(providers=['github'],max_seconds=900))
        self.assertEqual(BrokerAuth(team,ORIGIN).authenticate_mcp(OAUTH),active)
        for token in (TOKEN,'old-token','expired-token','blocked-token'):
            with self.assertRaises(Denied):
                team.auth(token)
        stricter = Store(self.path,self.key,team_policy=dict(providers=['outlook'],max_seconds=900))
        with self.assertRaises(Denied):
            BrokerAuth(stricter,ORIGIN).authenticate_mcp(OAUTH)

    def test_checked_repo_projections_and_restart_with_readonly_desktop(self):
        work = dict(native_id='team/checkout#8', title='Checkout', summary='body', date='', kind='issue',
                    _snippet='body',url='https://example.org/team/checkout/issues/8')
        other = dict(work,native_id='private/site#8',title='Private')
        adapter = SimpleNamespace(search=lambda *_:([work,other],None),read=lambda *_:dict(work))
        with patch.dict('everythingmcp.store.ADAPTERS',github=adapter), LocalServer(self.path,self.key,port=0) as app:
            store = app.store
            runtime = app.server.config.app.state.runtime
            active = store.auth(TOKEN)
            self.assertEqual([x['native_id'] for x in store.search(active)['items']],['team/checkout#8'])
            metadata, = store.search(store.auth('old-token'))['items']
            self.assertEqual(metadata['summary'],'')
            self.assertNotIn('url',metadata)
            with self.assertRaises(Denied):
                store.read(active,'work','private/site#8')
            with self.assertRaises(Denied):
                store.read(active,'personal','private-personal-item')
            with self.assertRaisesRegex(Denied,'disabled'):
                store.approve('draft')
            self.assertEqual(store.pending()[0]['body'],'draft text')
            self.assertEqual(store.action_receipt(active,'outbox')['state'],'uncertain_or_failed')
            with httpx.Client(base_url=app.url,trust_env=False,timeout=5) as client:
                def call(name,**args):
                    response = client.post('/mcp',headers={'Authorization':'Bearer '+TOKEN},
                       json=dict(jsonrpc='2.0',id=1,method='tools/call',params=dict(name=name,arguments=args)))
                    self.assertEqual(response.status_code,200)
                    return json.loads(response.json()['result']['content'][0]['text'])
                self.assertEqual(call('discover')['default_model'],'pinned')
                self.assertEqual(call('task_status',id='task-completed')['result']['text'],'Saved answer')
                for state in ('running','queued'):
                    self.assertEqual(call('task_status',id='task-'+state)['state'],'interrupted')
                self.assertEqual(call('task_status',id='task-awaiting_approval')['state'],'awaiting_approval')
            runtime.decide('task-awaiting_approval','reject')
            self.assertEqual(runtime.status(active,'task-awaiting_approval')['state'],'rejected')
            self.agent.assert_not_called()
        with LocalServer(self.path,self.key,port=0) as restarted:
            self.assertEqual(restarted.store.auth(TOKEN),active)
            self.assertEqual(restarted.store.pending()[0]['body'],'draft text')
            self.assertEqual(restarted.store.action_receipt(active,'outbox')['state'],'uncertain_or_failed')

    def test_resume_partial_upgrade_wrong_keys_and_future_versions(self):
        for version in (8,9,10):
            path = self.root/f'stage-{version}.sqlite'
            legacy(path,self.key,version)
            before = path.read_bytes()
            with self.assertRaises(InvalidToken):
                Store(path,Fernet.generate_key())
            self.assertEqual(path.read_bytes(),before)
            self.assertEqual(Store(path,self.key).auth(TOKEN)['access'],ACCESS)
            self.assertEqual(version_of(path),SCHEMA_VERSION)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(f'PRAGMA user_version={SCHEMA_VERSION+1}')
        before = self.path.read_bytes()
        with self.assertRaisesRegex(RuntimeError,'newer'):
            Store(self.path,self.key)
        self.assertEqual(self.path.read_bytes(),before)

    def test_cli_split_backup_preserves_original_authority_offline(self):
        key_file, folder, split = self.root/'key',self.root/'backup',self.root/'safe'/'recovery.key'
        key_file.write_bytes(self.key)
        manifest = backup.backup_installation(self.path,key_file,folder,external_key=split)
        self.assertEqual(manifest['schema_version'],8)
        self.assertFalse((folder/'broker.key').exists())
        restored, recovered = self.root/'copy.db',self.root/'copy.key'
        backup.restore_installation(folder,restored,recovered,external_key=split)
        self.assertEqual(version_of(restored),8)
        copy = Store(restored,recovered.read_bytes())
        self.assertEqual(copy.auth(TOKEN)['restrictions'],REPOS)
        self.assertEqual(BrokerAuth(copy,ORIGIN).authenticate_mcp(OAUTH)['id'],'client-login')
        self.assertEqual(copy.pending()[0]['body'],'draft text')
        self.assertEqual(version_of(restored),SCHEMA_VERSION)
        self.assertEqual(version_of(self.path),8)

    def test_pre_upgrade_snapshot_is_current_distinct_and_recoverable(self):
        backups = self.root/'backups'
        day = datetime.now(timezone.utc).date()
        daily = backup.automatic_backup(self.path,self.key,backups,day=day)
        previous = daily.read_bytes()
        snapshots = {}
        for n in range(2):
            # Two independent upgrade attempts sharing a backup folder that day.
            source = self.path if n==0 else self.root/'second.sqlite'
            if n:
                legacy(source,self.key)
            label = 'New label '+str(n)
            with closing(sqlite3.connect(source)) as db, db:
                db.execute("UPDATE accounts SET label=? WHERE id='work'",(label,))
            with LocalServer(source,self.key,port=0) as app:
                self.assertEqual(app.store.auth(TOKEN)['access'],ACCESS)
            self.assertEqual(version_of(source),SCHEMA_VERSION)
            current = set(backups.glob(f'upgrade-v8-to-v{SCHEMA_VERSION}-*.emcp-backup'))
            snapshot, = current - snapshots.keys()
            self.assertEqual(daily.read_bytes(),previous)
            data = snapshot.read_bytes()
            snapshots[snapshot] = data
            raw = self.root/f'raw-{n}.sqlite'
            raw.write_bytes(Fernet(self.key).decrypt(data))
            self.assertEqual(version_of(raw),8)
            with closing(sqlite3.connect(raw)) as db:
                self.assertEqual(db.execute("SELECT label FROM accounts WHERE id='work'").fetchone()[0],label)
                self.assertEqual(db.execute("SELECT revoked FROM grants WHERE id='editor'").fetchone()[0],0)
                self.assertEqual(db.execute("SELECT state FROM pending WHERE id='outbox'").fetchone()[0],'processing')
        with LocalServer(self.path,self.key,port=0):
            pass
        self.assertEqual(set(backups.glob('upgrade-*.emcp-backup')),set(snapshots))
        for i in range(1,8):
            backup.automatic_backup(self.path,self.key,backups,day=day+timedelta(days=i))
        self.assertFalse(daily.exists())
        for path, contents in snapshots.items():
            self.assertEqual(path.read_bytes(),contents)
        target = self.root/'recovered.sqlite'
        with self.assertRaises(InvalidToken):
            backup.restore_snapshot(snapshot,Fernet.generate_key(),target)
        self.assertFalse(target.exists())
        untouched = self.path.read_bytes()
        with self.assertRaises(FileExistsError):
            backup.restore_snapshot(snapshot,self.key,self.path)
        self.assertEqual(self.path.read_bytes(),untouched)
        backup.restore_snapshot(snapshot,self.key,target)
        self.assertEqual(version_of(target),8)
        restored = Store(target,self.key)
        with self.assertRaises(Denied):
            restored.auth(TOKEN)
        with self.assertRaises(Denied):
            BrokerAuth(restored,ORIGIN).authenticate_mcp(OAUTH)
        with restored.db() as db:
            self.assertEqual(db.execute("SELECT label FROM accounts WHERE id='work'").fetchone()[0],label)
            self.assertEqual(db.execute("SELECT count(*) FROM grants WHERE revoked=0").fetchone()[0],0)
            for table in ('pending','mcp_tokens','mcp_codes','mcp_consent','hitch_previews','hitch_tasks','hitch_receipts'):
                self.assertEqual(db.execute('SELECT count(*) FROM '+table).fetchone()[0],0,table)
            self.assertEqual(registry.profile(restored,db,'analysis')['api_key'],KEY)
            self.assertEqual(db.execute('SELECT ceiling FROM hitch_provider_limits').fetchone()[0],100000)
        self.assertEqual(Store(self.path,self.key).auth(TOKEN)['access'],ACCESS)

    def test_desktop_stops_before_migration_when_snapshot_cannot_be_verified(self):
        original = self.path.read_bytes()
        # Simulate a storage or encryption fault after the SQLite copy succeeds.
        with patch.object(Fernet,'encrypt',return_value=b'corrupt'), self.assertRaises(InvalidToken):
            with LocalServer(self.path,self.key,port=0):
                self.fail('Broker started without a valid recovery point')
        self.assertEqual(self.path.read_bytes(),original)
        self.assertEqual(version_of(self.path),8)
        self.assertFalse(list((self.root/'backups').iterdir()))
        with LocalServer(self.path,self.key,port=0) as app:
            self.assertEqual(app.store.auth(TOKEN)['restrictions'],REPOS)

    def test_desktop_recovery_disables_event_senders_but_preserves_retained_messages(self):
        source = Runtime(Store(self.path,self.key),ORIGIN)
        self.addCleanup(source.close)
        owner = 'fixture-owner'
        inbox = events.manage(source,dict(action='create',label='Local reports',confirm=True,review=True),owner)
        account = inbox['id']

        def deliver(runtime,key,event):
            body = encode(dict(id=event,title='Checkout report',body='Offline fixture')).encode()
            stamp = str(int(time.time()))
            signature = events._sign(key,account,stamp,body)
            return events._receive(runtime.store,owner,account,stamp,signature,body).status_code

        self.assertEqual(deliver(source,inbox['key'],'report-1'),202)
        snapshot = backup.automatic_backup(self.path,self.key,self.root/'backups')
        events.manage(source,dict(action='stop',id=account,confirm=True),owner)
        recovered = backup.restore_snapshot(snapshot,self.key,self.root/'recovered.sqlite')
        restored = Runtime(Store(recovered,self.key),ORIGIN)
        self.addCleanup(restored.close)
        listing, = events.manage(restored,dict(action='list',confirm=True),owner)['inboxes']
        self.assertFalse(listing['receiving'])
        self.assertEqual(listing['pending'],1)
        report, = events.manage(restored,dict(action='recent',id=account,confirm=True),owner)['entries']
        self.assertEqual(report['title'],'Checkout report')
        self.assertEqual(deliver(restored,inbox['key'],'report-2'),401)
        new = events.manage(restored,dict(action='rotate',id=account,confirm=True),owner)
        self.assertNotEqual(inbox['key'],new['key'])
        self.assertEqual(deliver(restored,inbox['key'],'report-2'),401)
        self.assertEqual(deliver(restored,new['key'],'report-1'),202)
        self.assertEqual(events.summary(restored.store)['count'],1)
        self.assertEqual(deliver(restored,new['key'],'report-2'),202)
        self.assertEqual(events.summary(restored.store)['count'],2)
