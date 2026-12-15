"""Gmail OAuth renewal with two synthetic identities. No external traffic."""
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

from cryptography.fernet import Fernet
import httpx

from everythingmcp import google_mcp, oauth
from everythingmcp.provider import ProviderError
from everythingmcp.store import Store
from http_fixture import LiveServer
from test_browser import OWNER, _resolve_chromium, expect, sync_playwright


class GmailReconnect(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, EMCP_GOOGLE_CLIENT_ID='qa-app', EMCP_GOOGLE_CLIENT_SECRET='synthetic'))
        self.person = dict(sub='first-subject', email='work@example.test', email_verified=True)
        self.reply = dict(access_token='fresh-token',refresh_token='fresh-refresh',expires_in=3600,
                          scope='openid https://www.googleapis.com/auth/userinfo.email https://www.googleapis.com/auth/gmail.readonly')
        self.enterContext(patch.object(google_mcp.urllib.request,'build_opener')).return_value.open = self.userinfo
        self.exchange = self.enterContext(patch.object(oauth,'exchange',return_value=self.reply))
        root = self.enterContext(TemporaryDirectory())
        self.store = Store(Path(root)/'renew.sqlite',Fernet.generate_key())
        self.server = LiveServer(self.store, OWNER)
        self.addCleanup(self.server.close)
        self.http = self.enterContext(httpx.Client(base_url=self.server.base, trust_env=False, headers={
            'Origin':self.server.base, 'Authorization':'Bearer '+OWNER}))
        self.login = dict(provider='gmail',label='Work')
        self.id = self.store.connect('gmail','Work','old-token',
            oauth=dict(access_token='old-token',refresh_token='old-refresh', expires=1))
        self.grant = self.store.create_grant('Codex',[self.id],['search','read'],{self.id:['INBOX']})
        self.access = self.store.auth(self.grant['token'])
        self.original = self.secret()

    def userinfo(self,request,**_):
        self.assertEqual(request.full_url,google_mcp.USERINFO_URL)
        self.assertIn(request.get_header('Authorization'),('Bearer old-token','Bearer fresh-token','Bearer new-token'))
        return BytesIO(json.dumps(self.person).encode())

    def secret(self):
        with self.store.db() as db:
            return db.execute('SELECT secret FROM accounts WHERE id=?',(self.id,)).fetchone()[0]

    def start(self):
        response = self.http.post('/api/owner/oauth_reconnect',json=dict(id=self.id,confirm=True))
        self.assertEqual(response.status_code,200)
        url = urlsplit(response.json()['url'])
        self.assertEqual(url.hostname,'accounts.google.com')
        params = parse_qs(url.query)
        self.assertEqual(params['scope'],['openid email https://www.googleapis.com/auth/gmail.readonly'])
        self.assertEqual(params['include_granted_scopes'],['false'])
        self.assertEqual(params['access_type'],['offline'])
        self.assertEqual(params['code_challenge_method'],['S256'])
        return params['state'][0]

    def finish(self,state,expected):
        res = self.http.get('/oauth/callback/gmail',params=dict(state=state,code='qa-code'))
        self.assertEqual(res.status_code,expected)
        self.assertNotIn('fresh-token',res.text)
        self.assertNotIn('fresh-refresh',res.text)
        return res.text

    def test_identity_restrictions_and_legacy_address_survive_reconnect(self):
        # Earlier versions only recorded the address alongside the token.
        with self.store.db() as db:
            legacy = self.store.crypto.encrypt(json.dumps(dict(access_token='old-token',
                refresh_token='old-refresh',expires=1)).encode())
            db.execute('UPDATE accounts SET secret=? WHERE id=?',(legacy,self.id))
        self.assertTrue(self.store.accounts()[0]['can_reconnect'])
        self.assertNotIn('can_reconnect',self.store.accounts(self.access)[0])
        state = self.start()
        self.assertIn('Gmail reconnected', self.finish(state,200))
        self.assertNotIn(b'fresh-token',self.secret())
        self.assertNotIn(b'first-subject',self.secret())
        self.assertEqual(self.access,self.store.auth(self.grant['token']))
        self.assertEqual(self.access['restrictions'],{self.id:['INBOX']})
        self.assertEqual(self.store.accounts()[0]['id'],self.id)
        self.assertEqual(self.store.accounts()[0]['label'],'Work')
        self.assertEqual(self.store.accounts()[0]['capabilities'],['search','read'])
        self.assertEqual(self.store._credential(self.store.accounts()[0]),'fresh-token')
        self.assertEqual(json.loads(self.store.crypto.decrypt(self.secret()))['google_sub'],'first-subject')
        self.finish(state,400)
        self.assertEqual(self.exchange.call_count,1)

    def test_explicit_owner_confirmation_and_normal_duplicate(self):
        url = '/api/owner/oauth_reconnect'
        self.assertEqual(httpx.post(self.server.base+url,json=dict(id=self.id,confirm=True),trust_env=False).status_code,401)
        for args in (dict(id=self.id),dict(id=self.id,confirm=True,write=True),dict(id='unknown',confirm=True)):
            self.assertEqual(self.http.post(url,json=args).status_code,400)
        with patch.object(self.store.adapter('gmail'),'identity',return_value='manual@example.test'):
            manual = self.store.connect('gmail','Manual','manual-token')
        self.assertEqual(self.http.post(url,json=dict(id=manual,confirm=True)).status_code,400)
        # A restart with live writes off hides a saved reply capability in
        # the UI. It must not make the underlying connection eligible.
        with patch.object(self.store,'live_writes',True), patch.object(
                self.store.adapter('gmail'),'identity',return_value='writer@example.test'):
            writer = self.store.connect('gmail','Writer','old-token',write=True,
                oauth=dict(access_token='old-token',refresh_token='old-refresh',expires=1))
        account = next(a for a in self.store.accounts() if a['id']==writer)
        self.assertNotIn('can_reconnect',account)
        self.assertEqual(self.http.post(url,json=dict(id=writer,confirm=True)).status_code,400)
        duplicate = self.http.post('/api/owner/oauth_start',json=self.login).json()['url']
        self.assertIn('already connected',self.finish(parse_qs(urlsplit(duplicate).query)['state'][0],400))
        self.assertEqual(self.original,self.secret())

    def test_wrong_subject_address_scope_and_missing_offline_token(self):
        for changes in (dict(email='other@example.test'), dict(sub='different-subject'),
                        dict(email_verified=False),dict(sub='')):
            with self.subTest(changes=changes), patch.dict(self.person,changes):
                self.finish(self.start(),400)
                self.assertEqual(self.original,self.secret())
        for changes in (dict(refresh_token=''),dict(scope=None),dict(scope='openid email'),
                        dict(scope=self.reply['scope']+' https://www.googleapis.com/auth/gmail.send')):
            with self.subTest(changes=changes), patch.dict(self.reply,changes):
                self.finish(self.start(),400)
                self.assertEqual(self.original,self.secret())
        self.assertEqual(self.store.auth(self.grant['token']),self.access)

    def test_deleted_replaced_or_changed_target_cannot_receive_a_callback(self):
        first, second = self.start(), self.start()
        self.finish(first,200)
        replacement = self.secret()
        self.assertIn('changed or was removed', self.finish(second,400))
        self.assertEqual(self.secret(),replacement)
        stale = self.start()
        self.store.disconnect(self.id)
        self.id = self.store.connect('gmail','Work','old-token',oauth=dict(access_token='old-token',
                                 refresh_token='old-refresh',expires=1))
        replacement = self.secret()
        self.finish(stale,400)
        self.assertEqual(self.secret(),replacement)

    def test_refresh_race_and_changed_subject_fail_closed(self):
        pending = self.start()
        self.assertEqual(self.store._credential(self.store.accounts()[0]),'fresh-token')
        rotated = self.secret()
        self.finish(pending,400)
        self.assertEqual(rotated,self.secret())
        self.reply.update(expires_in=30)
        self.finish(self.start(),200)
        current = self.secret()
        self.person['sub'] = 'another-account'
        with self.assertRaises(ProviderError):
            self.store._credential(self.store.accounts()[0])
        self.assertEqual(current,self.secret())

    @unittest.skipUnless(sync_playwright,'Playwright required')
    def test_owner_browser_wrong_account_then_recover(self):
        path, available = _resolve_chromium()
        if not available:
            self.skipTest('Chromium required')
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True,executable_path=path)
            page = browser.new_page(viewport=dict(width=1440,height=900))
            errors = []
            page.on('pageerror',lambda err: errors.append(str(err)))
            def consent(route):
                params = parse_qs(urlsplit(route.request.url).query)
                callback = self.server.base+'/oauth/callback/gmail?'+urlencode({
                    'state':params['state'][0],'code':'synthetic'})
                route.fulfill(status=302,headers={'Location':callback},body='')
            page.route('https://accounts.google.com/**',consent)
            for wrong in (True,False):
                self.person['email'] = 'other@example.test' if wrong else 'work@example.test'
                if not wrong:
                    page.set_viewport_size(dict(width=390,height=844))
                page.goto(self.server.base+'/#accounts')
                page.locator('#ownerToken').fill(OWNER)
                page.locator('#loadOwner').click()
                page.get_by_role('button',name='Reconnect',exact=True).click()
                dialog = page.locator('#confirm-dialog')
                expect(dialog).to_contain_text('work@example.test')
                expect(dialog).to_contain_text('stays read-only')
                self.assertTrue(dialog.evaluate('d=>d.scrollWidth<=d.clientWidth'))
                self.assertTrue(page.evaluate('document.documentElement.scrollWidth<=window.innerWidth'))
                dialog.get_by_role('button',name='Continue with Google').click()
                if wrong:
                    expect(page.locator('main')).to_contain_text('different account')
                    self.assertEqual(self.secret(),self.original)
                else:
                    expect(page.locator('main')).to_contain_text('Gmail reconnected')
                    self.assertNotEqual(self.secret(),self.original)
            browser.close()
            self.assertFalse(errors)
