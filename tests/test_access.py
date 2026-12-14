import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet

from everythingmcp.access import sort_key
from everythingmcp.adapters import ADAPTERS
from everythingmcp.store import Store, Denied


class AccessTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(str(Path(tmp.name) / 'access.sqlite'), Fernet.generate_key(), demo=True)
        self.store.seed()

    def test_limits_and_exact_reads(self):
        for account, native, permitted, other in [
            ('demo-work-gmail', 'g-101', 'Label_1', 'Label_2'),
            ('demo-gdrive', 'drv-101', 'folder-1', 'unrelated'),
            ('demo-outlook', 'o-201', 'folder-2', 'folder-1'),
            ('demo-github', 'example/product#42', 'Example/Product', 'example/another')
        ]:
            for limit in [permitted, other]:
                with self.subTest(account=account, limit=limit):
                    token = self.store.create_grant(account + limit, [account], ['search', 'read'],
                                                    {account: [limit]})['token']
                    grant = self.store.auth(token)
                    results = self.store.search(grant)['items']
                    if limit == permitted:
                        self.assertEqual([x['native_id'] for x in results], [native])
                        result = self.store.read(grant, account, native)
                        self.assertNotIn('_containers', result)
                        self.assertTrue(result['summary'])
                    else:
                        self.assertEqual(results, [])
                        with self.assertRaises(Denied):
                            self.store.read(grant, account, native)

    def test_projection_and_scoped_dispatch(self):
        live = Store(self.store.path + '-live', Fernet.generate_key(), live_writes=True)
        outlook = ADAPTERS['outlook']
        with patch.object(outlook, 'identity', return_value='owner'):
            account = live.connect('outlook', 'Inbox', 'token', write=True)
        grant = live.auth(live.create_grant('reader', [account], ['search'], {account:['folder']})['token'])
        message = outlook.convert({'id':'msg', 'subject':'Example', 'body':{'content':'PRIVATE'},
                                   'bodyPreview':'snippet', 'parentFolderId':'folder', 'replyTo':[],
                                   'from':{'emailAddress':{'address':'reply@example.test'}}})
        self.assertEqual(message['summary'], 'PRIVATE')
        with patch.object(outlook, 'search', return_value=([message, {**message, '_containers':None}], None)):
            results = live.search(grant)['items']
            self.assertEqual(len(results), 1)
            self.assertNotIn('PRIVATE', json.dumps(results))
            self.assertEqual(results[0]['summary'], '')
            reader = live.auth(live.create_grant('full', [account], ['search','read'], {account:['folder']})['token'])
            self.assertEqual(live.search(reader)['items'][0]['summary'],'snippet')
            self.assertNotIn('reply_to', results[0])
        writer = live.auth(live.create_grant('sender', [account], ['read','reply'], {account:['folder']})['token'])
        with patch.object(outlook, 'read', side_effect=[message, {**message, '_containers':['another']}]), patch.object(outlook,'action') as send:
            p = live.propose(writer, account, 'msg', 'reply', 'draft')
            self.assertEqual(live.approve(p['proposal_id'])['status'], 'target_unverified')
            send.assert_not_called()

    def test_gmail_source_links_require_read_and_use_the_right_mailbox(self):
        live = Store(self.store.path+'-live', Fernet.generate_key())
        adapter = ADAPTERS['gmail']
        with patch.object(adapter, 'identity', return_value='two+work@example.test'):
            account=live.connect('gmail','Two','fixture')
        row={'native_id':'dup','kind':'email','title':'Subject','summary':'private','_snippet':'short'}
        with patch.object(adapter,'search',return_value=([row],None)):
            limited=live.auth(live.create_grant('Limited',[account],['search'])['token'])
            self.assertNotIn('url',live.search(limited)['items'][0])
            full=live.auth(live.create_grant('Full',[account],['search','read'])['token'])
            self.assertEqual(live.search(full)['items'][0]['url'],
                             'https://mail.google.com/mail/u/two%2Bwork%40example.test/#all/dup')

    def test_invalid_scopes_never_default_to_full_access(self):
        for restriction in [[], [''], ['*'], ['../product'], ['foo/*'], ['org/..']]:
            with self.assertRaises(ValueError):
                self.store.create_grant('invalid', ['demo-github'], ['search'], {'demo-github':restriction})
        with self.assertRaises(ValueError):
            self.store.create_grant('invalid', ['demo-gcalendar'], ['search'], {'demo-gcalendar':['missing']})
        self.assertEqual(self.store.grants(), [])

    def test_github_repository_limits_apply_before_paging_and_after_response(self):
        live=Store(self.store.path+'-live',Fernet.generate_key())
        adapter=ADAPTERS['github']
        with patch.object(adapter,'identity',return_value='work'):
            account=live.connect('github','Work','fixture')
        repositories=[f'shop/repo{i:02d}' for i in range(11)]
        grant=live.auth(live.create_grant('Issues',[account],['search','read'],{account:repositories})['token'])
        denied={'native_id':'elsewhere/site#1','title':'Excluded'}
        allowed={'native_id':'shop/repo10#1','title':'Checkout'}
        with patch.object(adapter,'search',side_effect=[([denied],'2'),([],None),([allowed],None)]) as search:
            first=live.search(grant,'checkout')
            self.assertFalse(first['items'])
            page_two=live.search(grant,'checkout',cursors={account:first['accounts'][0]['cursor']})
            last=live.search(grant,'checkout',cursors={account:page_two['accounts'][0]['cursor']})
            self.assertEqual(last['items'][0]['title'],'Checkout')
            self.assertIsNone(last['accounts'][0]['cursor'])
            query='checkout '+' '.join('repo:'+r for r in repositories[:10])
            self.assertEqual([call.args[1:] for call in search.call_args_list],
                             [(query,None),(query,'2'),('checkout repo:shop/repo10',None)])
            denied=live.search(grant,'repo:elsewhere/site checkout')
            self.assertEqual(denied['accounts'][0]['status'],'unavailable')
            self.assertEqual(search.call_count,3)
        with patch.object(adapter,'search',return_value=([],None)) as search:
            live.search(grant,'repo:Shop/repo04 checkout')
            search.assert_called_once_with('fixture','repo:Shop/repo04 checkout',None)

    def test_expiry_and_emergency_stop(self):
        account = 'demo-work-gmail'
        grant = self.store.create_grant('Temporary', [account], ['read','reply'], duration=3600)
        g = self.store.auth(grant['token'])
        self.assertAlmostEqual(g['ends_at'], time.time()+3600, delta=3)
        p = self.store.propose(g, account, 'g-101', 'reply', 'private reply')
        with self.store.db() as db:
            db.execute("UPDATE grants SET ends_at=1")
        self.assertEqual(self.store.pending(), [])
        with self.assertRaises(Denied):
            self.store.approve(p['proposal_id'])
        with self.assertRaises(Denied):
            self.store.auth(grant['token'])
        with self.assertRaises(Denied):
            self.store.read(g, account, 'g-101')
        self.store.create_grant('New', [account], ['search'])
        with self.assertRaises(ValueError):
            self.store.create_grant('new', [account], ['search'])
        self.assertEqual(self.store.revoke_all()['count'], 2)
        with self.store.db() as db:
            self.assertEqual(db.execute('SELECT body FROM pending').fetchone()[0], '')
        outcomes = [e['outcome'] for e in self.store.audit_log() if e['event']=='grant']
        self.assertEqual(outcomes.count('created'), 2)
        self.assertEqual(outcomes.count('revoked'), 2)

    def test_absolute_date_order(self):
        self.assertGreater(sort_key({'date':'2026-12-14T00:00:00Z'}), sort_key({'date':'2026-12-14T01:00:00+02:00'}))
        self.assertLess(sort_key({'date':'unknown'}), sort_key({'date':'2026-12-14'}))
