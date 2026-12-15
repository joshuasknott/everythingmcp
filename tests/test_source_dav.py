"""The client never follows an untrusted href or expands calendar entities."""
from everythingmcp.provider import ProviderError
from everythingmcp.sources import ADAPTERS
from source_fixture import AccountsFixture


def page(entries, kind='caldav', home=True):
    replies = []
    if home:
        resource = 'calendar' if kind == 'caldav' else 'addressbook'
        entries = [('/selected/',f'<d:resourcetype><d:collection/><x:{resource}/></d:resourcetype>'), *entries]
    for path, body in entries:
        replies.append(f'<d:response><d:href>{path}</d:href><d:propstat><d:prop>{body}</d:prop>'
                       '<d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>')
    return (f'<d:multistatus xmlns:d="DAV:" xmlns:x="urn:ietf:params:xml:ns:{kind}">'
            + ''.join(replies) + '</d:multistatus>')


class DAVAccounts(AccountsFixture):
    def setUp(self):
        super().setUp()
        self.settings = dict(collection='https://dav.example/selected/',username='reader',password='fake-password')

    def test_scoped_calendar_provenance_folding_and_untrusted_alarms(self):
        event = ('<x:calendar-data>BEGIN:VCALENDAR\nBEGIN:VEVENT\nSUMMARY:Teaching\n'
                 'DTSTART;TZID=Europe/London:20270112T090000\nLOCATION:Room\\, 7\n'
                 'DESCRIPTION:Public de\n tails\\nLine two\nBEGIN:VALARM\nDESCRIPTION:Private alarm\nEND:VALARM\n'
                 'END:VEVENT\nEND:VCALENDAR</x:calendar-data>')
        path = '/selected/term%201.ics'
        self.reply(page([]),207)
        self.reply(page([(path,'<d:getetag>1</d:getetag>')]),207)
        self.reply(page([(path,event)],home=False),207)
        self.reply(page([(path,event)],home=False),207)
        adapter, credential = self.connect('caldav',**self.settings)
        rows, nxt = adapter.search(credential,'public details',None)
        self.assertFalse(nxt)
        item = adapter.read(credential, rows[0]['native_id'])
        self.assertEqual(item['native_id'], 'term 1.ics')
        self.assertEqual(item['url'], 'https://dav.example/selected/term%201.ics')
        self.assertIn('2027-01-12T09:00:00 Europe/London',item['summary'])
        self.assertIn('Room, 7', item['summary'])
        self.assertNotIn('Private alarm',item['summary'])
        self.assertEqual([r.method for r in self.requests],['PROPFIND','PROPFIND','REPORT','REPORT'])
        self.assertIn(b'<d:href>/selected/term%201.ics</d:href>',self.requests[-1].content)

    def test_addressbook_projections(self):
        card = ('<x:address-data>BEGIN:VCARD\nVERSION:3.0\nFN:Dr Example\n'
                'item1.EMAIL;TYPE=work:work@example.test\nTEL:01234\nPHOTO:OMIT\nEND:VCARD</x:address-data>')
        self.reply(page([],kind='carddav'),207)
        self.reply(page([('https://dav.example/selected/user.vcf',card)],kind='carddav',home=False),207)
        adapter, credential = self.connect('carddav',**self.settings)
        result = adapter.read(credential,'user.vcf')
        self.assertEqual(result['title'], 'Dr Example')
        self.assertIn('work@example.test',result['summary'])
        self.assertNotIn('OMIT',result['summary'])

    def test_cross_origin_siblings_and_encoded_traversal_denied(self):
        self.reply(page([]),207)
        adapter, credential = self.connect('caldav',**self.settings)
        for href in ('https://other.example/selected/user.ics','/other/user.ics','/selected/../user.ics',
                     '/selected/%2e%2e%2fuser.ics','/selected/%252fuser.ics','//other.example/selected/user.ics'):
            self.reply(page([(href,'<d:getetag>1</d:getetag>')]),207)
            with self.assertRaises(ProviderError):
                adapter.search(credential,'',None)
        for native in ('../user.ics', 'other/user.ics', '\\user.ics', '%2Fuser.ics'):
            with self.assertRaises(ProviderError):
                adapter.read(credential,native)
        self.assertTrue(all(r.url.host=='dav.example' and r.method=='PROPFIND' for r in self.requests))
        for url in ('https://example.org/', 'https://bad@dav.example/a/', 'https://dav.example/%2e%2e/',
                    'https://dav.example/selected/?token=test','http://example.org/a/'):
            with self.assertRaises((ProviderError, ValueError)):
                ADAPTERS['caldav'].authorize(dict(self.settings,collection=url),'',None)
