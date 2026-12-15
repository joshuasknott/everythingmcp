from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet

from everythingmcp import github_cli
from everythingmcp.provider import ProviderError
from everythingmcp.store import Store, Denied


class GithubCLI(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.login = 'sample'
        self.repo = 'org/issues'
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(str(Path(temp.name)/'live.sqlite'), Fernet.generate_key(), live_writes=True)
        stub = patch.object(github_cli, '_get', self.get)
        stub.start()
        self.addCleanup(stub.stop)
        self.account = self.store.connect_repository('Org/Issues', 'Work')
        token = self.store.create_grant('Test', [self.account], ['search','read'])['token']
        self.grant = self.store.auth(token)

    def get(self, path):
        self.calls.append(path)
        if path == '/user':
            return {'id': 72, 'login': self.login}
        if path == '/repos/org/issues':
            return {'full_name': 'Org/Issues'}
        url = 'https://api.github.com/repos/' + self.repo
        entry = {'title': 'Closed checkout', 'number': 7, 'repository_url':url,
                 'body':'Test', 'url':url+'/issues/7', 'html_url':'https://github.com/'+self.repo+'/issues/7'}
        if path.startswith('/search/issues?'):
            return {'total_count':1,'items':[entry]}
        self.assertEqual(path,'/repos/org/issues/issues/7')
        return entry

    def test_scoped_even_without_app_restriction(self):
        found = self.store.search(self.grant, 'checkout')
        self.assertEqual(found['items'][0]['native_id'], 'org/issues#7')
        self.assertTrue(any('repo%3Aorg%2Fissues' in path for path in self.calls))
        item = self.store.read(self.grant, self.account, 'org/issues#7')
        self.assertEqual(item['summary'], 'Test')
        with self.assertRaises(ValueError):
            self.store.create_grant('Write', [self.account], ['read','comment'])
        with self.assertRaises(Denied):
            self.store.propose(self.grant, self.account,'org/issues#7','comment','body')
        with self.store.db() as c:
            secret = self.store.crypto.decrypt(c.execute('SELECT secret FROM accounts').fetchone()[0])
            self.assertNotIn(b'access_token', secret)

    def test_changed_identity_or_repository_denied(self):
        self.calls.clear()
        with self.assertRaises(ProviderError):
            self.store.read(self.grant,self.account,'other/issues#7')
        self.assertFalse(self.store.search(self.grant, 'repo:other/issues')['items'])
        self.assertFalse(self.calls)
        self.login='personal'
        with self.assertRaises(ProviderError):
            self.store.read(self.grant,self.account,'org/issues#7')
        self.assertEqual(self.calls, ['/user'])
        self.login='sample'
        self.repo='other/repository'
        self.assertFalse(self.store.search(self.grant, 'checkout')['items'])
        with self.assertRaises(ProviderError):
            self.store.read(self.grant,self.account,'org/issues#7')

    def test_bad_repository_names_never_reach_cli(self):
        self.calls.clear()
        for name in ('org/..', 'outside', 'a/b/c', 'a/b?other', '//', 'user/%2e%2e'):
            with self.assertRaises(ValueError):
                self.store.connect_repository(name,'Work')
        self.assertFalse(self.calls)
