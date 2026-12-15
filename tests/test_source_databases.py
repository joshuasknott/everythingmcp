"""Checks for query, credential and scope boundaries independent of the installed-engine workflow."""
from unittest.mock import patch
import unittest

from everythingmcp.sources import ADAPTERS, databases
from everythingmcp.provider import ProviderError


class DatabaseAccounts(unittest.TestCase):
    def test_desktop_dependencies_load_offline(self):
        from everythingmcp.sources.selfcheck import check_dependencies
        with patch('socket.socket.connect',side_effect=AssertionError('Unexpected network access')) as dial:
            check_dependencies()
            dial.assert_not_called()

    def setUp(self):
        self.settings = dict(user='reader', password='test-secret', host='demo.example', database='articles',
                             table='notes')

    def test_closed_connection_settings(self):
        for provider in ('mysql','postgresql','mongodb','redis'):
            source = ADAPTERS[provider]
            base = self.settings.copy()
            if provider == 'mongodb':
                base.pop('table')
                base['collection'] = 'articles'
            if provider == 'redis':
                base.pop('table')
                base.update(database='0',prefix='articles:')
            for change in [dict(host='host1,host2'),dict(host='host/database'),dict(host='user@host'),
                           dict(port='0'),dict(transport=databases._LOOPBACK),dict(ssl='off'),
                           dict(query='select a from table'),dict(password='test-owner')]:
                with self.subTest(provider=provider, change=change), self.assertRaises(ValueError):
                    source.authorize({**base,**change}, 'test-owner', None)

    def test_owner_columns_only(self):
        for key,value in [('table','articles.notes'),('key','A+B'),('title','a, b'),('body','title FROM t')]:
            for provider in ('mysql','postgresql'):
                with self.assertRaises(ValueError):
                    ADAPTERS[provider].authorize({**self.settings,key:value},'',None)
        with self.assertRaises(ValueError):
            ADAPTERS['postgresql'].authorize({**self.settings,'schema':'a,b'},'',None)

    def test_remote_sql_never_receives_client_expressions(self):
        for provider in ('mysql','postgresql'):
            adapter = ADAPTERS[provider]
            with patch.object(adapter.source,'_cursor') as start, patch.object(adapter.source,'_check',return_value='reader'):
                cursor = start.return_value.__enter__.return_value
                cursor.fetchall.return_value = [('9','A','A report')]
                _, credential = adapter.authorize(self.settings, '', None)
                query = "user's search %_"
                self.assertEqual(adapter.search(credential,query,None), ([],None))
                self.assertNotIn(query, str(cursor.execute.call_args))
                cursor.fetchall.return_value = []
                with self.assertRaises(ProviderError):
                    adapter.read(credential,query)
                sql, params = cursor.execute.call_args.args
                self.assertTrue(sql.startswith('SELECT '))
                self.assertNotIn(query,sql)
                self.assertEqual(params,(query,))
                self.assertNotIn('password', sql)

    def test_mongo_primitives_only(self):
        self.assertEqual(databases.MongoDB._key('str:exact'), 'exact')
        self.assertEqual(databases.MongoDB._key('int:12'), 12)
        with self.assertRaises(ProviderError):
            databases.MongoDB._key('{"$gt":0}')
        with self.assertRaises(ValueError):
            ADAPTERS['mongodb'].authorize(dict(user='reader',host='site.test',database='main',
                    password='example-pass',collection='posts', title='metadata.private'),'',None)

    def test_redis_scope_and_oversized_scan_pages(self):
        adapter = ADAPTERS['redis']
        config = dict(user='test',password='redis-test-password',host='site.test',prefix='allowed:')
        with self.assertRaises(ValueError):
            adapter.authorize(dict(config,prefix='*'),'',None)
        with patch.object(adapter.source,'_client') as connection:
            client = connection.return_value.__enter__.return_value
            _, credentials = adapter.authorize(config,'',None)
            client.scan.return_value = (0,[b'foreign:1']+[f'allowed:{i}'.encode() for i in range(18)])
            pipe = client.pipeline.return_value.__enter__.return_value
            pipe.execute.side_effect = [[b'notes']*15,[b'notes']*3]
            first, more = adapter.search(credentials,'notes',None)
            second, done = adapter.search(credentials,'notes',more)
            self.assertEqual([len(first),len(second),done],[15,3,None])
            self.assertNotIn('foreign', str(pipe.getrange.call_args_list))
            with self.assertRaises(ProviderError):
                adapter.read(credentials,'foreign:1')
            client.getrange.assert_not_called()

    def test_driver_errors_are_sanitized(self):
        with patch.object(databases.Postgres,'_cursor',side_effect=RuntimeError('test-secret')):
            with self.assertRaises(ProviderError) as caught:
                ADAPTERS['postgresql'].authorize(self.settings,'',None)
            self.assertNotIn('test-secret', str(caught.exception))
