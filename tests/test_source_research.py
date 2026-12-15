"""Metadata, pagination, link handling and credentials without contacting real services."""
import json
from unittest.mock import patch

from everythingmcp.provider import ProviderError
from everythingmcp.sources import net
from source_fixture import AccountsFixture


class Research(AccountsFixture):
    def test_arxiv_versioned_records_and_recent_cursor(self):
        sample = """<feed xmlns="http://www.w3.org/2005/Atom"
                 xmlns:os="http://a9.com/-/spec/opensearch/1.1/">
            <os:totalResults>30</os:totalResults><entry>
            <id>http://arxiv.org/abs/astro-ph/0101234v3</id>
            <title>Formation</title><author><name>A Researcher</name></author>
            <summary>A test of gravity</summary><published>2001-01-04</published>
            </entry></feed>"""
        for _ in range(4):
            self.reply(sample)
        with patch('everythingmcp.sources.research.time.sleep') as wait:
            source, credential = self.connect('arxiv')
            rows, more = source.search(credential, '', None)
            self.assertEqual(rows[0]['url'], 'https://arxiv.org/abs/astro-ph/0101234v3')
            source.search(credential, '', more)
            first, following = (r.url.params for r in self.requests[1:3])
            self.assertEqual(first['search_query'], following['search_query'])
            self.assertTrue(first['search_query'].startswith('submittedDate:['))
            self.assertEqual(following['start'], '1')
            item = source.read(credential, rows[0]['native_id'])
            self.assertIn('gravity', item['summary'])
            self.assertEqual(self.requests[-1].url.params['id_list'], rows[0]['native_id'])
            self.assertTrue(wait.called)
        with self.assertRaises(ProviderError):
            source.read(credential, 'https://arxiv.org/example')

    def test_crossref_abstract_doi_scope_and_cursor(self):
        paper = dict(DOI='10.1234/example', title=['Evidence'], author=[{'given':'Test','family':'Writer'}],
                     abstract='<jats:p>Results &amp; figures</jats:p><script>hidden</script>')
        page = {'message':{'items':[paper]*15, 'next-cursor':'next'}}
        self.reply(page)
        self.reply(page)
        self.reply({'message':paper})
        source, credential = self.connect('crossref')
        rows, more = source.search(credential, 'evidence', 'older')
        self.assertEqual(more, 'next')
        self.assertEqual(self.requests[1].url.params['cursor'], 'older')
        item = source.read(credential, rows[0]['native_id'])
        self.assertEqual(item['summary'], 'Test Writer\n\nDOI 10.1234/example\n\nResults & figures')
        self.assertEqual(item['url'], 'https://doi.org/10.1234/example')
        self.assertIn(b'10.1234%2Fexample', self.requests[2].url.raw_path)
        with self.assertRaises(ProviderError):
            source.read(credential, '../other')

    def test_openalex_positions_bound_and_key_isolated(self):
        article = dict(id='https://openalex.org/W123', title='Gravity', doi='https://doi.org/10.1234/a',
                       abstract_inverted_index={'world':[1],'hello':[0],'outside':[5000000000]})
        self.reply({'results':[article], 'meta':{}})
        self.reply(article)
        source, credential = self.connect('openalex', token='openalex-key')
        row = source.read(credential, 'W123')
        self.assertEqual(row['_snippet'], 'hello world')
        self.assertEqual(self.requests[-1].url.params['api_key'], 'openalex-key')
        self.assertNotIn('openalex-key', json.dumps(row))
        self.reply(dict(article, title='openalex-key'))
        with self.assertRaisesRegex(ProviderError, 'withheld'):
            source.read(credential, 'W123')

    def test_zotero_group_and_user_credentials_do_not_mix(self):
        row = {'key':'ABCDEFG1', 'data':{'itemType':'note','note':'<div>Research note</div>'}}
        for _ in range(2):
            self.reply([])
        source, one = self.connect('zotero', token='one-user-key', library_id='1')
        _, two = self.connect('zotero', token='two-group-key', library_id='2', library='Group')
        self.reply([row])
        self.reply(row)
        rows, more = source.search(one, 'research', None)
        self.assertIsNone(more)
        self.assertIn('/users/1/items', self.requests[-1].url.path)
        self.assertEqual(self.requests[-1].headers['zotero-api-key'], 'one-user-key')
        result = source.read(two, rows[0]['native_id'])
        self.assertEqual(self.requests[-1].url.path, '/groups/2/items/ABCDEFG1')
        self.assertEqual(self.requests[-1].headers['zotero-api-key'], 'two-group-key')
        self.assertEqual(result['summary'], 'Research note')
        self.reply({'key':'ABCDEFG1','data':{'itemType':'attachment'}})
        with self.assertRaises(ProviderError):
            source.read(two, 'ABCDEFG1')

    def test_transport_blocks_redirects_large_bodies_xml_and_private_errors(self):
        self.reply('private error text', 302, location='https://example.invalid/other')
        self.reply('private error text', 429)
        self.reply(b'x'*16)
        for _ in range(3):
            with self.assertRaises(ProviderError) as caught:
                net.fetch('https://example.invalid/', limit=8)
            self.assertNotIn('private', str(caught.exception))
        self.assertEqual(len(self.requests), 3)
        self.reply('<!DOCTYPE x><x/>')
        from defusedxml.common import DTDForbidden
        with self.assertRaises(DTDForbidden):
            net.xml('https://example.invalid/')
        with self.assertRaises(ProviderError):
            net.fetch('http://example.invalid/')
        for origin in ('https://invalid:token@example.test', 'https://example.org/other',
                       'https://example.org?key=secret','https://example.org#part'):
            with self.assertRaises(ValueError):
                net.origin(origin)
