"""Contract and isolation checks. All provider traffic is synthetic."""
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from cryptography.fernet import Fernet
import httpx

from everythingmcp import oauth, provider
from everythingmcp.office import SERVICES, graph
from everythingmcp.office.documents import office_text
from everythingmcp.office.graph import _raw
from everythingmcp.provider import ProviderError
from everythingmcp.store import Store, Denied
from everythingmcp.tasks import Runtime


def archive(files):
    stream = BytesIO()
    with ZipFile(stream, 'w') as dest:
        for key,text in files.items():
            dest.writestr(key, text)
    return stream.getvalue()


SAMPLE = {
    'word':{'word/document.xml':'<doc><p><r><t>Delivery evidence</t></r></p></doc>'},
    'excel':{'xl/workbook.xml':'<workbook xmlns:r="urn:rels"><sheets><sheet name="Sales" r:id="r1"/></sheets></workbook>',
             'xl/_rels/workbook.xml.rels':'<Relationships><Relationship Id="r1" Type="urn:test/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
             'xl/sharedStrings.xml':'<sst><si><t>Delivery evidence</t></si></sst>',
             'xl/worksheets/sheet1.xml':'<rows><c t="s" r="B1"><v>0</v></c><c r="B2"><f>NO_EXECUTE()</f><v>8</v></c></rows>'},
    'powerpoint':{'ppt/presentation.xml':'<presentation xmlns:r="urn:rels"><sldIdLst><sldId r:id="r2"/><sldId r:id="r10"/></sldIdLst></presentation>',
                  'ppt/_rels/presentation.xml.rels':'<Relationships><Relationship Id="r2" Type="urn:test/slide" Target="slides/slide2.xml"/><Relationship Id="r10" Type="urn:test/slide" Target="slides/slide10.xml"/></Relationships>',
                  'ppt/slides/slide2.xml':'<root><p><t>Delivery evidence</t></p></root>',
                  'ppt/slides/slide10.xml':'<root><p><t>Closing</t></p></root>'}
}


class OfficeAccounts(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = Store(self.home/'db',Fernet.generate_key(),live_writes=True)
        self.enterContext(patch('everythingmcp.office.google.google_identity',side_effect=lambda t:t.split(':')[1]+'@example.test'))
        self.enterContext(patch.object(provider, '_transport', httpx.MockTransport(self.handle)))
        self.enterContext(patch.object(graph, '_raw', side_effect=self.raw))
        self.requests = []
        self.ids = {}
        for key in SERVICES:
            for label in ['office', 'excluded']:
                self.ids[key,label] = self.store.connect(key,key+' '+label,key+':'+label)
        self.requests.clear()

    def raw(self, url, token, limit):
        if token:
            self.assertEqual(url,graph._BASE+'/me/onenote/pages/note-1/content')
            self.assertEqual(token,'onenote:office')
            return b'<html><head><title>Private title</title></head><body><p>Delivery evidence</p><script>no_script</script></body></html>'
        self.assertTrue(url.startswith('https://files.sharepoint.com/'))
        return archive(SAMPLE[url.rsplit('/',1)[-1]])

    def handle(self, req):
        self.assertEqual(req.method, 'GET')
        self.assertEqual(req.url.scheme,'https')
        token = req.headers['authorization'].removeprefix('Bearer ')
        key,label = token.split(':')
        self.requests.append((key,label))
        path = req.url.path
        args = req.url.params
        obj = self.data(key,label,req.url.host,path,args)
        return httpx.Response(200, stream=httpx.ByteStream(json.dumps(obj).encode()))

    def data(self, key, label, host, path, args):
        if SERVICES[key].adapter.family == 'MICROSOFT':
            self.assertEqual(host, 'graph.microsoft.com')
            self.assertTrue(path.startswith('/v1.0/'))
            path = path[5:]
            if path == '/me':
                return dict(id=label, userPrincipalName=label+'@example.test')
            if key == 'mscalendar':
                row = dict(id='event-1',subject='Delivery',body=dict(content='Delivery evidence'),start={'dateTime':'2026-12-01'})
                return {'value':[row]} if path == '/me/calendar/events' else row
            if key == 'mstodo':
                if path == '/me/todo/lists':
                    return {'value':[dict(id='inbox')]}
                row = dict(id='task-1',title='Delivery',body={'content':'Delivery evidence'})
                return {'value':[row]} if path == '/me/todo/lists/inbox/tasks' else row
            if key == 'sharepoint':
                row = dict(id='sample.sharepoint.com,aa,bb',name='Delivery',description='Delivery evidence')
                return {'value':[row]} if path == '/sites' else row
            if key == 'onenote':
                row = dict(id='note-1',title='Delivery')
                return {'value':[row]} if path == '/me/onenote/pages' else row
            if key in SAMPLE:
                ext = SERVICES[key].adapter.ext
                row = {'name':'Delivery.'+ext, 'id':'item-1','file':{},'@microsoft.graph.downloadUrl':'https://files.sharepoint.com/'+key}
                if 'search(' in path:
                    return {'value':[row, {**row, 'name':'foreign.txt'}, {**row, 'remoteItem':{}}]}
                self.assertEqual(path,'/me/drive/items/item-1')
                return row
        self.assertTrue(host.endswith('.googleapis.com'))
        run = dict(textRun=dict(content='Delivery evidence'))
        if path == '/drive/v3/files':
            self.assertIn(SERVICES[key].adapter.kind,args['q'])
            return {'files':[dict(id='file1',name='Delivery')]}
        if key == 'gdocs':
            self.assertEqual((host,path),('docs.googleapis.com','/v1/documents/file1'))
            return dict(documentId='file1',title='Delivery',tabs=[dict(body=[run])])
        if key == 'gsheets':
            self.assertEqual(host,'sheets.googleapis.com')
            if path.endswith('/values:batchGet'):
                self.assertEqual(args.get_list('ranges'),["'O''Brien'!A1:Z200","'Two'!A1:Z200"])
                return dict(spreadsheetId='file1',valueRanges=[dict(values=[['Delivery evidence', 12]]),dict(values=[])])
            return dict(spreadsheetId='file1',properties={'title':'Delivery'},
                        sheets=[dict(properties=dict(title=t)) for t in ("O'Brien","Two")])
        if key == 'gslides':
            self.assertEqual((host,path),('slides.googleapis.com','/v1/presentations/file1'))
            return dict(presentationId='file1',title='Delivery',slides=[dict(pageElements=[run])])
        if key == 'gcontacts':
            row = dict(resourceName='people/c123',names=[{'displayName':'Delivery'}],organizations=[{'name':'Delivery evidence'}])
            return dict(connections=[row]) if path.endswith('/connections') else row
        if key == 'gtasks':
            if path.endswith('/users/@me/lists'):
                return {'items':[dict(id='inbox')], 'nextPageToken':'next'}
            row = dict(id='task1',title='Delivery',notes='Delivery evidence')
            return dict(items=[row]) if path.endswith('/tasks') else row
        if key == 'gchat':
            if path == '/v1/spaces':
                return {'spaces':[dict(name='spaces/team')]}
            row = dict(name='spaces/team/messages/123.123',text='Delivery evidence')
            return dict(messages=[row]) if path.endswith('/messages') else row
        if key == 'gmeet':
            row = dict(name='conferenceRecords/r1',space='Delivery',startTime='Delivery evidence')
            return dict(conferenceRecords=[row]) if path.endswith('/conferenceRecords') else row
        if key == 'youtube':
            if path.endswith('/channels'):
                return {'items':[dict(contentDetails={'relatedPlaylists':{'uploads':'uploads1'}})]}
            row = dict(id='playlistItem1',snippet=dict(resourceId=dict(videoId='video1'),playlistId='uploads1',
                                                      description='Delivery evidence',title='Delivery'))
            return dict(items=[row])
        self.fail((key,host,path))

    def test_all_accounts_search_and_verified_reads_and_no_writes(self):
        ids = [self.ids[key,'office'] for key in SERVICES]
        grant = self.store.auth(self.store.create_grant('Editor',ids,['search','read'])['token'])
        result = self.store.search(grant,'Delivery')
        self.assertEqual(len(result['items']),len(SERVICES),result['accounts'])
        for row in result['items']:
            with self.subTest(service=row['provider']):
                key = row['provider']
                self.assertEqual(row['account_id'],self.ids[key,'office'])
                read = self.store.read(grant,row['account_id'],row['native_id'])
                self.assertIn('Delivery evidence',read['summary'])
                self.assertNotIn('sharepoint.com/'+key,json.dumps(read))
                self.assertNotIn('no_script',read['summary'])
                self.assertNotIn('NO_EXECUTE',read['summary'])
                with self.assertRaises(Denied):
                    self.store.read(grant,self.ids[key,'excluded'],row['native_id'])
                with self.assertRaises(Denied):
                    self.store.connect(key,'writer','test-token',True)
        self.assertEqual(set(self.requests),{(name,'office') for name in SERVICES})
        search = self.store.auth(self.store.create_grant('Metadata',ids,['search'])['token'])
        values = self.store.search(search,'Delivery')['items']
        self.assertEqual(len(values),len(SERVICES))
        self.assertTrue(all(not v['summary'] and 'url' not in v for v in values))
        Runtime(self.store,'https://host.example.test')
        for key in SERVICES:
            with self.assertRaises(Denied):
                self.store.read(grant,self.ids[key,'office'],'x')
            with self.assertRaises(ValueError):
                self.store.connect(key,'test','token')

    def test_service_scopes_and_failures(self):
        rows = {p['id']:p for p in oauth.readiness('http://127.0.0.1:8765',extended=True)}
        self.assertEqual(len(rows),len(SERVICES)+12)
        for key in SERVICES:
            with self.subTest(key=key):
                scopes = rows[key]['read_scopes']
                self.assertFalse(rows[key]['supports_write'])
                self.assertEqual(oauth.scopes(key,{'scope':' '.join(scopes)},scopes),['search','read'])
                with self.assertRaises(ProviderError):
                    oauth.scopes(key,{'scope':' '.join(scopes[:-1])},scopes)
                with self.assertRaises(ProviderError):
                    SERVICES[key].adapter.read('token','../../other-resource')
        with self.assertRaises(ProviderError):
            SERVICES['word'].adapter.search('word:office','Delivery','https://graph.microsoft.com/v1.0/me/mailFolders/inbox')
        for url in ('http://files.sharepoint.com/item','https://evil.example.test/file','https://evil.sharepoint.com@other.org/file'):
            with self.assertRaises(ProviderError):
                _raw(url,None,100)


class OfficeText(unittest.TestCase):
    def test_sheet_order_names_and_hidden_or_detached_content(self):
        data = {
            'xl/workbook.xml':"""
                <workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
                  xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
                  <sheets><sheet name="Costs" r:id="B" sheetId="7"/>
                          <sheet name="Private" state="veryHidden" r:id="C" sheetId="8"/>
                          <sheet name="Revenue" r:id="A" sheetId="3"/></sheets>
                </workbook>""",
            'xl/_rels/workbook.xml.rels':"""
                <Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
                  <Relationship Id="A" Type="urn:test/worksheet" Target="/xl/worksheets/sheet1.xml"/>
                  <Relationship Id="B" Type="urn:test/worksheet" Target="worksheets/sheet2.xml"/>
                  <Relationship Id="C" Type="urn:test/worksheet" Target="worksheets/sheet3.xml"/>
                </Relationships>""",
            'xl/worksheets/sheet1.xml':'<worksheet><c r="C3"><v>40</v></c></worksheet>',
            'xl/worksheets/sheet2.xml':'<worksheet><c r="A1" t="inlineStr"><is><t>Expenses</t></is></c></worksheet>',
            'xl/worksheets/sheet3.xml':'<worksheet><c r="A1"><v>Private</v></c></worksheet>',
            'xl/worksheets/sheet4.xml':'<worksheet><c r="A1"><v>Unlinked</v></c></worksheet>',
        }
        text = office_text(archive(data),'xlsx')
        self.assertEqual(text, 'Sheet 1 · Costs\nA1\tExpenses\nSheet 3 · Revenue\nC3\t40')
        rel = 'xl/_rels/workbook.xml.rels'
        for invalid in ('../worksheets/sheet1.xml','https://example.test/data','worksheets/sheet2.xml'):
            bad = {**data,rel:data[rel].replace('/xl/worksheets/sheet1.xml',invalid)}
            with self.assertRaises(ProviderError):
                office_text(archive(bad),'xlsx')

    def test_slide_display_order_and_hidden_content(self):
        data = {**SAMPLE['powerpoint'],'ppt/presentation.xml':"""
            <p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
              xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
              <p:sldIdLst>
                <p:sldId id="256" r:id="r10"/>
                <p:sldId id="257" r:id="r2"/>
              </p:sldIdLst>
            </p:presentation>""",
            'ppt/slides/slide1.xml':'<root><p><t>Unlinked text</t></p></root>'}
        text = office_text(archive(data),'pptx')
        self.assertEqual(text,'Slide 1\nClosing\nSlide 2\nDelivery evidence')
        data['ppt/slides/slide10.xml'] = '<root show="0"><p><t>Hidden text</t></p></root>'
        self.assertEqual(office_text(archive(data),'pptx'),'Slide 2\nDelivery evidence')
        rel = 'ppt/_rels/presentation.xml.rels'
        data[rel] = data[rel].replace('Id="r2"','Id="r2" TargetMode="External"')
        with self.assertRaises(ProviderError):
            office_text(archive(data),'pptx')

    def test_long_single_paragraph_is_bounded_and_reported(self):
        raw = archive({'word/document.xml':'<doc><p><t>'+'x'*500000+'</t></p></doc>'})
        row = SERVICES['word'].adapter.convert({'id':'x','name':'test.docx'},office_text(raw,'docx'))
        self.assertEqual(len(row['summary']),100000)
        self.assertTrue(row['truncated'])

    def test_limits_xml_and_malformed_input(self):
        sample = office_text(archive(SAMPLE['powerpoint']),'pptx')
        self.assertLess(sample.index('evidence'),sample.index('Closing'))
        for data in [b'invalid', archive({'word/document.xml':'<!DOCTYPE foo [<!ENTITY sample "sample">]><foo>&sample;</foo>'}),
                     archive({'word/document.xml':'<ok/>','../../unsafe':'no'})]:
            with self.assertRaises(ProviderError):
                office_text(data,'docx')
