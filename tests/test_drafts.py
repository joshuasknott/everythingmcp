"""Upgrade and dispatch safety with private, temporary broker installations."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import time
import unittest

from cryptography.fernet import Fernet, InvalidToken

from everythingmcp.backup import _verify_db_and_key, restore_snapshot
from everythingmcp.desktop import LocalServer
from everythingmcp.store import Store, SCHEMA_VERSION, digest


class Reviews(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'desktop.sqlite'
        self.key = Fernet.generate_key()

    def legacy(self, version=3):
        package = Path(__file__).parents[1]/'everythingmcp'
        with closing(sqlite3.connect(self.path)) as db, db:
            for file in ['schema.sql','migrations/002_mcp_oauth.sql','migrations/003_access.sql',
                         'migrations/004_hitch.sql'][:version]:
                db.executescript((package/file).read_text(encoding='utf-8'))
            db.execute("INSERT INTO accounts VALUES('a','gmail','Work','work@example.test','live',?,?)",
                       ('["read","reply"]',Fernet(self.key).encrypt(b'{"access_token":"fake"}')))
            db.execute("INSERT INTO grants(id,name,digest,accounts,permissions) VALUES('g','A',?,'[\"a\"]','[\"read\",\"reply\"]')",
                       (digest('token'),))
            db.execute("INSERT INTO pending VALUES('p','g','a','n','reply',?,?,'pending',?)",
                       ('Private old text', int(time.time())+300,json.dumps({'title':'Private destination'})))

    def test_existing_installation_migrates_without_expanding_access(self):
        self.legacy()
        original = self.path.read_bytes()
        with self.assertRaises(InvalidToken):
            Store(self.path, Fernet.generate_key())
        self.assertEqual(self.path.read_bytes(), original)
        with LocalServer(self.path,self.key,port=0) as server:
            draft,=server.store.pending()
            self.assertEqual(draft['body'],'Private old text')
            self.assertEqual(json.loads(draft['preview']),{'title':'Private destination'})
            client=server.store.auth('token')
            self.assertFalse(client['access'] or client['receipts'])
            self.assertEqual(server.store.accounts(client)[0]['allowed_operations'],['read'])
        self.assertNotIn(b'Private old text', self.path.read_bytes())
        self.assertNotIn(b'Private destination', self.path.read_bytes())
        self.assertEqual(_verify_db_and_key(self.path,self.key),SCHEMA_VERSION)
        backup,=(self.path.parent/'backups').glob('*.emcp-backup')
        copy=self.path.with_name('recovery.sqlite')
        restore_snapshot(backup,self.key,copy)
        self.assertEqual(_verify_db_and_key(copy,self.key),3)
        restored=Store(copy,self.key)
        self.assertFalse(restored.pending())
        self.assertEqual(restored.grants()[0]['revoked'],1)
        reopened=Store(self.path,self.key)
        self.assertEqual(reopened.pending()[0]['body'],'Private old text')
        reopened.reject('p')
        self.assertEqual(reopened.pending(),[])

    def test_wrong_key_fails_even_before_first_profile(self):
        Store(self.path,self.key)
        with self.assertRaises(InvalidToken):
            Store(self.path,Fernet.generate_key())

    def test_early_hitch_request_id_is_hashed_exactly_once(self):
        self.legacy(4)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""INSERT INTO hitch_tasks(id,grant_id,kind,target,label,model,state,expires,request_key,
                fingerprint,payload) VALUES('task','g','agent','agent','Agent','test','cancelled',
                unixepoch()+1500,'original-request','hash',?)""",(Fernet(self.key).encrypt(b'[]'),))
        for _ in range(2):
            store=Store(self.path,self.key)
            with store.db() as db:
                self.assertEqual(db.execute('SELECT request_key FROM hitch_tasks').fetchone()[0],
                                 digest('original-request'))
        self.assertNotIn(b'original-request',self.path.read_bytes())

    def test_cannot_swap_envelopes_across_accounts_or_retain_consumed_body(self):
        store=Store(self.path,self.key,demo=True)
        store.seed()
        accounts=['demo-work-gmail','demo-personal-gmail']
        grant=store.auth(store.create_grant('Agent',accounts,['read','reply'])['token'])
        for account in accounts:
            store.propose(grant,account,'g-101','reply','Sensitive text '+account)
        self.assertNotIn(b'Sensitive text',self.path.read_bytes())
        a,b=store.pending()
        self.assertEqual(store.approve(b['id'])['status'],'simulated')
        with store.db() as db:
            self.assertEqual(db.execute("SELECT body FROM pending WHERE id=?",(b['id'],)).fetchone()[0],'')
            db.execute("UPDATE pending SET account_id=? WHERE id=?",(b['account_id'],a['id']))
        with self.assertRaises(InvalidToken):
            store.approve(a['id'])
        with self.assertRaises(InvalidToken):
            _verify_db_and_key(self.path,self.key)
