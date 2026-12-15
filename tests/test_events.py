"""Local-only event intake, normal MCP grants, owner review and recovery."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import hmac
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet
import httpx

from everythingmcp import backup, clients, events, management
from everythingmcp.provider import ProviderError
from everythingmcp.store import Store, Denied
from everythingmcp.tasks import Runtime
from http_fixture import LiveServer


OWNER = 'local-only-event-owner-fixture'
SAMPLE = dict(id='failure-001', title='Checkout failed', source='Local test',
              body='Unexpected response from payment fixture. Test #1',
              url='https://example.org/report/123')


def wire(path, key, body, timestamp=None):
    if not isinstance(body, bytes):
        body = json.dumps(body, ensure_ascii=False, separators=(',',':')).encode()
    stamp = str(int(time.time()) if timestamp is None else timestamp)
    message = b'POST\n' + path.encode() + b'\n' + stamp.encode() + b'\n' + body
    signature = hmac.new(key.encode(), message, hashlib.sha256).hexdigest()
    return dict(content=body, headers={'Content-Type':'application/json', 'X-Hitch-Timestamp':stamp,
                                       'X-Hitch-Signature':'v1=' + signature})


class EventInbox(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.key = Fernet.generate_key()
        self.store = Store(self.root / 'service.db', self.key)
        self.enterContext(patch.object(clients, 'installed_agents', return_value={}))
        self.server = LiveServer(self.store, OWNER)
        self.addCleanup(self.server.close)
        self.http = self.enterContext(httpx.Client(base_url=self.server.base, trust_env=False))
        self.inbox = self.owner('create', label='Work', review=True, match='CHECKOUT')
        self.account, self.key1 = self.inbox['id'], self.inbox['key']
        self.path = '/events/' + self.account

    def owner(self, action, status=200, **fields):
        result = self.http.post('/api/owner/events', headers={'Origin':self.server.base,
                                'Authorization':'Bearer ' + OWNER},
                                json={'confirm':True, 'action':action, **fields})
        self.assertEqual(result.status_code, status)
        self.assertEqual(result.headers['cache-control'], 'no-store')
        return result.json()

    def mcp(self, grant, name, **arguments):
        response = self.http.post('/mcp', headers={'Authorization':'Bearer ' + grant['token']},
                                   json={'jsonrpc':'2.0','id':1,'method':'tools/call',
                                         'params':{'name':name,'arguments':arguments}})
        self.assertEqual(response.status_code, 200)
        contents = response.json()['result']
        return contents if contents.get('isError') else json.loads(contents['content'][0]['text'])

    def deliver(self, body=SAMPLE, status=202, *, inbox=None, stamp=None):
        path = '/events/' + (inbox or self.inbox)['id']
        result = self.http.post(path, **wire(path, (inbox or self.inbox)['key'], body, stamp))
        self.assertEqual(result.status_code, status)
        self.assertNotIn(self.key1, result.text)
        self.assertNotIn(SAMPLE['body'], result.text)
        return result.json()

    def test_mcp_grants_isolate_inboxes_review_is_inert(self):
        grant = self.store.create_grant('Work only', [self.account], ['search','read'])
        other = self.owner('create', label='Private')
        limited = self.store.create_grant('Metadata', [self.account], ['search'])
        self.assertEqual(self.deliver(), {'accepted':True, 'duplicate':False})
        self.deliver(dict(SAMPLE, title='Not work', body='Private data'), inbox=other)
        accounts = self.mcp(grant, 'accounts')
        self.assertEqual([(x['provider'],x['id'],x['allowed_operations']) for x in accounts],
                         [('webhook_inbox',self.account,['search','read'])])
        self.assertNotIn(self.key1, str(accounts))
        self.assertTrue(self.mcp(grant, 'search', accounts=[other['id']])['isError'])
        hit, = self.mcp(grant, 'search', query='CHECKOUT')['items']
        self.assertEqual((hit['account_label'],hit['sender'],hit['url']), ('Work',SAMPLE['source'],SAMPLE['url']))
        self.assertTrue(hit['untrusted'])
        ref = dict(account_id=self.account, native_id=hit['native_id'])
        value = self.mcp(grant, 'read', **ref)
        self.assertTrue(value['untrusted'])
        self.assertEqual(value['summary'], SAMPLE['body'])
        self.assertNotIn('failure-001', str(value))
        self.assertEqual(self.mcp(grant,'search',query='Private')['items'], [])
        metadata, = self.mcp(limited,'search',query='checkout')['items']
        self.assertEqual(metadata['summary'], '')
        self.assertNotIn('url',metadata)
        self.assertTrue(self.mcp(limited,'read',**ref)['isError'])
        self.assertTrue(self.mcp(grant,'propose_action',**ref,action='reply',body='Test')['isError'])
        self.assertEqual(events.summary(self.store), {'pending':1,'count':2})
        self.assertEqual(self.store.pending(), [])
        with self.store.db() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM hitch_tasks').fetchone()[0],0)
        ref = dict(id=self.account, event=hit['native_id'])
        self.owner('read', id=other['id'], event=ref['event'], status=400)
        self.owner('reviewed', id=other['id'], event=ref['event'], status=400)
        self.assertEqual(self.owner('read', **ref)['summary'], SAMPLE['body'])
        self.assertEqual(events.summary(self.store)['pending'], 1)
        self.owner('reviewed', **ref)
        self.assertEqual(events.summary(self.store)['pending'], 0)
        self.assertFalse(self.owner('recent',id=self.account)['entries'][0]['pending'])
        self.owner('disconnect',id=self.account)
        self.assertEqual(events.summary(self.store)['count'],1)
        with self.assertRaises(Denied):
            self.store.auth(grant['token'])
        self.deliver(status=401)

    def test_signed_bytes_freshness_local_policy_and_body_validation(self):
        self.owner('create', label='Unconfirmed', confirm=False, status=400)
        self.owner('settings',id=self.account,hours=72,status=400)
        self.owner('settings',id=self.account,hours=True,status=400)
        self.owner('settings',id=self.account,review=1,status=400)
        self.owner('settings',id=self.account,review=False,match='test',status=400)
        self.owner('create',label=self.key1,status=400)
        for t in (-400, 400):
            self.deliver(status=401, stamp=int(time.time())+t)
        request = wire(self.path, self.key1, SAMPLE)
        for name, value, status in (
                ('X-Hitch-Signature','v1='+'0'*64,401), ('X-Hitch-Timestamp','001',401),
                ('X-Forwarded-For','127.0.0.1',403), ('Origin',self.server.base,403),
                ('Authorization','Bearer ' + OWNER,403), ('Content-Encoding','gzip',403),
                ('Content-Type','text/plain',415)):
            response = self.http.post(self.path, content=request['content'],
                                      headers={**request['headers'],name:value})
            self.assertEqual(response.status_code, status)
        for name in ('Content-Type','X-Hitch-Signature','X-Hitch-Timestamp'):
            headers = [*request['headers'].items(), (name,request['headers'][name])]
            response = self.http.post(self.path, content=request['content'], headers=headers)
            self.assertIn(response.status_code,(401,415))
        self.assertEqual(self.http.post(self.path + '?x=1', **request).status_code,403)
        self.assertEqual(self.http.post(self.path, headers=request['headers'],
                                       content=request['content']+b' ').status_code,401)
        other = self.owner('create', label='Extra')
        self.assertEqual(self.http.post('/events/' + other['id'], **request).status_code,401)
        self.assertEqual(self.http.post('/api/owner/events', json={'action':'list','confirm':True},
                           headers={'Origin':self.server.base,'Authorization':'Bearer '+self.key1}).status_code,401)
        for data in (b'{}',b'[]',b'\xff',b'{"id":"a","title":"x","title":"y","body":"ok"}',
                     dict(SAMPLE,id='no spaces'),dict(SAMPLE,command='something'),dict(SAMPLE,title='x\n'),
                     dict(SAMPLE,body=OWNER),dict(SAMPLE,title=self.key1),dict(SAMPLE,body=' \n\r\t '),
                     dict(SAMPLE,body='x'*16001),dict(SAMPLE,url='http://example.org/'),
                     dict(SAMPLE,url='https://name@host.org/'),dict(SAMPLE,url='https://host.org/?token=x')):
            self.deliver(data, status=400)
        self.deliver(b'X' * 32769, status=413)
        self.assertEqual(events.summary(self.store),{'count':0, 'pending':0})
        self.deliver(dict(SAMPLE, body='Reçu 🚩\n行 2'))

    def test_duplicate_delivery_rotation_clear_then_revocation(self):
        with ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(lambda _: self.deliver(), range(8)))
        self.assertEqual(sum(not item['duplicate'] for item in results),1)
        old = self.owner('recent', id=self.account)['entries'][0]
        new = self.owner('rotate',id=self.account)
        self.assertNotEqual(self.key1, new['key'])
        self.deliver(status=401)
        rotated = dict(id=self.account,key=new['key'])
        self.assertTrue(self.deliver(dict(SAMPLE,body='different'),inbox=rotated)['duplicate'])
        self.assertEqual(self.owner('read',id=self.account,event=old['id'])['summary'], SAMPLE['body'])
        self.owner('clear',id=self.account)
        self.assertTrue(self.deliver(inbox=rotated)['duplicate'])
        self.owner('read',id=self.account,event=old['id'],status=400)
        self.assertEqual(events.summary(self.store),{'count':0,'pending':0})
        with self.store.db() as db:
            self.assertIsNone(db.execute('SELECT payload FROM hitch_events').fetchone()[0])
        self.deliver(dict(SAMPLE,id='second'),inbox=rotated)
        self.owner('stop',id=self.account)
        self.deliver(dict(SAMPLE,id='third'),inbox=rotated,status=401)
        info, = self.owner('list')['inboxes']
        self.assertFalse(info['receiving'])
        self.assertEqual(info['count'],1)
        self.assertNotIn(new['key'],str(info))

    def test_retention_only_shortens_and_bounds_older_pages(self):
        grant = self.store.create_grant('Reader',[self.account],['search','read'])
        with patch.object(events,'_LIMIT',21):
            for index in range(21):
                self.deliver(dict(SAMPLE,id=str(index),title=f'Test {index}'))
            self.deliver(status=429)
        first = self.owner('recent',id=self.account)
        self.assertEqual(len(first['entries']),20)
        last, = self.owner('recent',id=self.account,before=first['next'])['entries']
        self.assertEqual(last['title'],'Test 0')
        self.owner('recent',id=self.account,before=-1,status=400)
        hit = self.mcp(grant,'search',query='test')
        self.assertEqual(len(hit['items']),20)
        cursor = {self.account:hit['accounts'][0]['cursor']}
        self.assertEqual(self.mcp(grant,'search',query='test',cursors=cursor)['items'][0]['title'],'Test 0')
        self.assertEqual(self.mcp(grant,'search',query='different',cursors=cursor)['accounts'][0]['status'],'unavailable')
        self.owner('settings',id=self.account,hours=1,review=True,match='')
        self.owner('settings',id=self.account,hours=720,review=True)
        self.deliver()
        self.assertEqual(events.summary(self.store)['pending'],1)
        flagged, = self.owner('recent',id=self.account,flagged=True)['entries']
        self.assertEqual(flagged['title'], SAMPLE['title'])
        self.owner('recent',id=self.account,flagged='yes',status=400)
        with self.store.db() as db:
            counts = dict(db.execute('SELECT expires-created, COUNT(*) FROM hitch_events GROUP BY 1'))
            self.assertEqual(counts,{3600:21,2592000:1})
            db.execute('UPDATE hitch_events SET expires=unixepoch()-1')
        with self.assertRaises(ProviderError):
            events.Account(self.store).read(self.account,last['id'])
        self.assertEqual(self.mcp(grant,'search')['items'],[])
        self.assertEqual(self.owner('recent',id=self.account)['entries'],[])
        self.assertEqual(events.summary(self.store),{'pending':0,'count':0})
        with self.store.db() as db:
            events.purge(db)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM hitch_events').fetchone()[0],0)

    def test_restart_backup_privacy_and_portable_exclusion(self):
        self.deliver()
        owner = self.http.post('/api/owner/snapshot', json={},
                          headers={'Origin':self.server.base, 'Authorization':'Bearer ' + OWNER})
        self.assertEqual(owner.json()['hitch']['events'],{'pending':1,'count':1})
        runtime = self.server.server.config.app.state.runtime
        inventory = management.manage(runtime,'portable',dict(action='inventory',confirm=True),OWNER)
        self.assertEqual(inventory['available'],[])
        key_file = self.root/'key'
        key_file.write_bytes(self.key)
        backup.backup_installation(self.store.path,key_file,self.root/'backup')
        backup.verify_backup(self.root/'backup')
        db_path = self.root/'backup'/'everythingmcp.sqlite'
        raw = db_path.read_bytes()
        for text in (self.key1, SAMPLE['body'], SAMPLE['title'], SAMPLE['source'], SAMPLE['id'], SAMPLE['url']):
            self.assertNotIn(text,owner.text)
            self.assertFalse(text.encode() in raw)
        restored = Store(db_path,self.key)
        values, _ = events.Account(restored).search(self.account,'checkout')
        self.assertEqual(values[0]['summary'],SAMPLE['body'])
        with restored.db() as db:
            db.execute('UPDATE hitch_events SET payload=?',(b'bad payload',))
        with self.assertRaisesRegex(ValueError,'decrypt'):
            backup.backup_installation(db_path,key_file,self.root/'broken')

    def test_inbox_unavailable_in_demo_or_remote_modes(self):
        for n, (mode, origin) in enumerate(((True,'http://127.0.0.1:8765'),(False,'https://example.org'))):
            store = Store(self.root/f'mode{n}.db',Fernet.generate_key(),demo=mode)
            runtime = Runtime(store,origin)
            self.addCleanup(runtime.close)
            with self.assertRaises(ValueError):
                events.manage(runtime,dict(confirm=True,action='create',label='Inbox'),OWNER)
            self.assertIsNone(events.summary(store))
            with self.assertRaises(ProviderError):
                events.Account(store).search(self.account,'')
