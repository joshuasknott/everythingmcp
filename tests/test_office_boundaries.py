"""Realistic provider variations and fail-closed checks. No external calls."""
from unittest.mock import patch
import unittest

import httpx

from everythingmcp.access import search_result
from everythingmcp.office import SERVICES, google, graph
from everythingmcp.provider import ProviderError


def reader(service):
    return SERVICES[service].adapter


class GoogleReaders(unittest.TestCase):
    def test_document_tabs_and_nested_tables_follow_parent_order(self):
        def body(text):
            return {'body':{'content':[{'table':{'tableRows':[{'tableCells':[{
                'content':[{'paragraph':{'elements':[{'textRun':{'content':text}}]}}]}]}]}}]}}

        child = dict(title='Second',documentTab=body('Two'))
        parent = dict(childTabs=[child],title='First',documentTab=body('One'),
                      metadata={'textRun':{'content':'Not a document body'}})
        with patch.object(google,'_get',return_value=dict(documentId='doc',tabs=[parent])):
            row = reader('gdocs').read('token','doc')
        self.assertEqual(row['summary'],'First\nOne\n\nSecond\nTwo')
        self.assertEqual(row['url'],'https://docs.google.com/document/d/doc/edit')

    def test_reject_wrong_ids_and_removed_items(self):
        for key,native,reply in (
            ('gdocs','doc',dict(documentId='other')),
            ('gslides','slides',dict(presentationId='other')),
            ('gcontacts','people/c1',dict(resourceName='people/c2')),
            ('gmeet','conferenceRecords/r',dict(name='conferenceRecords/r2')),
            ('gtasks','inbox:t',dict(id='t',deleted=True)),
            ('gtasks','inbox:t',dict(id='other')),
            ('gchat','spaces/one/messages/a',dict(name='spaces/one/messages/a',deleteTime='2026-12-01')),
            ('gchat','spaces/one/messages/a',dict(name='spaces/two/messages/a')),
        ):
            with self.subTest(key=key), patch.object(google,'_get',return_value=reply):
                with self.assertRaises(ProviderError):
                    reader(key).read('fixture',native)

    def test_grid_sizes_and_incomplete_batches(self):
        tabs = [dict(title="O'Brien",sheetType='GRID',gridProperties=dict(rowCount=13,columnCount=4)),
                dict(title='Chart',sheetType='OBJECT'),dict(title='Feed',sheetType='DATA_SOURCE'),
                dict(title='Large',sheetType='GRID',gridProperties=dict(rowCount=900,columnCount=43))]
        meta = dict(spreadsheetId='abc',properties={'title':'Budget'},
                    sheets=[{'properties':s} for s in tabs])
        reply = dict(spreadsheetId='abc',valueRanges=[dict(values=[['£1.23','Test']]),{'values':[]}])
        with patch.object(google,'api',side_effect=[meta,reply]) as api:
            data = reader('gsheets').read('fixture','abc')
            request = httpx.URL(api.call_args.args[0]+api.call_args.args[1])
            self.assertEqual(request.params.get_list('ranges'),["'O''Brien'!A1:D13","'Large'!A1:Z200"])
        self.assertTrue(data['truncated'])
        self.assertIn('£1.23\tTest',data['summary'])
        for bad in [dict(reply,spreadsheetId='another'),dict(reply,valueRanges=[])]:
            with patch.object(google,'api',side_effect=[meta,bad]), self.assertRaises(ProviderError):
                reader('gsheets').read('fixture','abc')

    def test_search_only_contact_without_name_keeps_details_private(self):
        contact = dict(resourceName='people/c7',emailAddresses=[{'value':'address@example.test'}],
                       phoneNumbers=[{'value':'5551234'}])
        with patch.object(google,'_get',return_value={'connections':[contact]}) as request:
            rows,_ = reader('gcontacts').search('fixture','',None)
            self.assertEqual(request.call_args.kwargs['sources'],'READ_SOURCE_TYPE_CONTACT')
        metadata = search_result(rows[0],can_read=False)
        self.assertEqual(metadata['title'],'Unnamed contact')
        self.assertNotIn('address@example.test',str(metadata))
        self.assertNotIn('5551234',str(metadata))
        self.assertIn('5551234',rows[0]['summary'])

    def test_partial_drive_search_and_cross_collection_rows(self):
        with patch.object(google,'_get',return_value={'incompleteSearch':True}), self.assertRaises(ProviderError):
            reader('gdocs').search('fixture','',None)
        pages = [{'spaces':[{'name':'spaces/team'}]}, {'messages':[dict(name='spaces/other/messages/msg')]}]
        with patch.object(google,'_get',side_effect=pages), self.assertRaises(ProviderError):
            reader('gchat').search('fixture','',None)
        with patch.object(reader('youtube'),'playlist',return_value='mine'), patch.object(
                google,'_get',return_value={'items':[{'snippet':{'playlistId':'other'}}]}), self.assertRaises(ProviderError):
            reader('youtube').search('fixture','',None)


class GraphReaders(unittest.TestCase):
    def test_exact_id_is_required_for_every_read(self):
        for key,native,other in (
            ('mscalendar','event','different'),
            ('sharepoint','a.test,123,456','b.test,123,456'),
            ('mstodo','inbox:task','other'),
            ('onenote','note','other'),
            ('word','file','other'),
        ):
            with self.subTest(key=key), patch.object(graph,'api',return_value={'id':other}):
                with self.assertRaises(ProviderError):
                    reader(key).read('fixture',native)

    def test_canonical_onedrive_search_and_exact_pagination_scope(self):
        path = "/me/drive/root/search(q='job%20notes')"
        cursor = graph._BASE + "/me/drive/root/search(query='job notes')&skipToken=one%3D"
        self.assertEqual(graph._page_path(path,cursor),path+'?skipToken=one%3D')
        for bad in [cursor.replace('/me/','/users/u/'), cursor.replace('job notes','other'),
                    cursor.replace('graph.microsoft.com','example.test'),cursor+'#unexpected']:
            with self.assertRaises(ProviderError):
                graph._page_path(path,bad)

    def test_preauthenticated_download_headers_bounds_and_redirects(self):
        requests = []
        note_url = graph._BASE+'/me/onenote/pages/note/content'
        download = 'https://files.sharepoint.com/dl?tempauth=private'
        def serve(request):
            requests.append(request)
            return httpx.Response(200,stream=httpx.ByteStream(b'sample'))

        with patch.object(graph.httpx,'HTTPTransport',return_value=httpx.MockTransport(serve)):
            with self.assertNoLogs('httpx',level='INFO'):
                self.assertEqual(graph._raw(download,None,10),b'sample')
                self.assertEqual(graph._raw(note_url,'token',10),b'sample')
            self.assertNotIn('authorization',requests[0].headers)
            self.assertNotIn('cookie',requests[0].headers)
            self.assertEqual(requests[1].headers['authorization'],'Bearer token')
            for url,token in ((download,'secret'),(note_url+'/../other','secret'),
                              ('https://files.sharepoint.com:99999/file',None),(download+'#redirect',None)):
                with self.assertRaises(ProviderError):
                    graph._raw(url,token,10)
            self.assertEqual(len(requests),2)
            with self.assertRaises(ProviderError):
                graph._raw(download,None,5)
        def redirect(request):
            return httpx.Response(302,headers={'Location':'https://other.example.test'})

        with patch.object(graph.httpx,'HTTPTransport',return_value=httpx.MockTransport(redirect)):
            with self.assertRaises(ProviderError):
                graph._raw(download,None,100)

    def test_removed_remote_and_changed_files_are_refused(self):
        signed = 'https://files.sharepoint.com/item?tempauth=private'
        item = {'id':'a','name':'notes.docx','file':{},'size':10,
                'webUrl':signed,'@microsoft.graph.downloadUrl':signed}
        source = reader('word')
        self.assertFalse(source.convert(item)['url'])
        for bad in (dict(item,file=None),dict(item,deleted={}),dict(item,folder={}),dict(item,remoteItem={})):
            with patch.object(graph,'api',return_value=bad), patch.object(graph,'_raw') as raw:
                with self.assertRaises(ProviderError):
                    source.read('fixture','a')
                raw.assert_not_called()
        with patch.object(graph,'api',return_value=item), patch.object(graph,'_raw',return_value=b'wrong'):
            with self.assertRaisesRegex(ProviderError,'file changed'):
                source.read('fixture','a')
