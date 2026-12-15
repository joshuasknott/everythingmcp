"""Cloud transport fixtures. Never contact a provider or the AWS credentials chain."""
import json
import os
from unittest.mock import patch

from everythingmcp.provider import ProviderError
from source_fixture import AccountsFixture


class Storage(AccountsFixture):
    def test_dropbox_direct_files_with_download_revision_and_ancestry(self):
        folder = {'.tag':'folder','id':'id:folder','path_lower':'/reports'}
        doc = {'.tag':'file','id':'id:article','rev':'123','name':'Essay.md','size':4,
               'path_display':'/Reports/Essay.md','path_lower':'/reports/essay.md'}
        self.reply({'email':'me@example.org','account_id':'dbid:example'})
        self.reply(folder)
        source, profile = self.connect('dropbox',folder='/Reports',token='fixture-token')
        self.reply(folder)
        self.reply({'entries':[doc], 'cursor':'next-page','has_more':True})
        rows,more = source.search(profile,'essay',None)
        self.assertEqual(more,'next-page')
        self.assertIn('preview=Essay.md',rows[0]['url'])
        for data in (doc,dict(doc,rev='changed')):
            self.reply(folder)
            self.reply(doc)
            self.reply('text', **{'Dropbox-API-Result':json.dumps(data)})
            if data == doc:
                result = source.read(profile,rows[0]['native_id'])
                self.assertEqual(result['summary'],'text')
                self.assertEqual(self.requests[-1].url.host,'content.dropboxapi.com')
            else:
                with self.assertRaisesRegex(ProviderError,'changed'):
                    source.read(profile,'id:article')
        self.reply(folder)
        self.reply(dict(doc,path_lower='/personal/essay.md'))
        with self.assertRaises(ProviderError):
            source.read(profile,'id:article')
        self.assertEqual(self.requests[-1].url.path,'/2/files/get_metadata')

    def test_box_marker_single_anonymous_signed_download_and_untrusted_hosts(self):
        file = dict(type='file',id='777',parent={'id':'42'},item_status='active',file_version={'id':'93'},
                    name='hello.txt',size=4)
        self.reply(dict(id='12',login='reader@example.test'))
        self.reply(dict(type='folder',id='42'))
        source, profile = self.connect('box',folder='42',token='box-fixture-key')
        self.reply(dict(entries=[file],next_marker='marker-next'))
        rows, more = source.search(profile,'hello','marker-one')
        self.assertEqual(self.requests[-1].url.params['marker'],'marker-one')
        self.assertEqual(more,'marker-next')
        self.reply(file)
        self.reply('',302,location='https://dl.boxcloud.com/file/1?signature=private')
        self.reply('body')
        row = source.read(profile, rows[0]['native_id'])
        self.assertNotIn('authorization', self.requests[-1].headers)
        self.assertEqual(self.requests[-2].url.params['version'], '93')
        self.assertEqual(row['summary'],'body')
        self.assertNotIn('signature',str(row))
        for link in ('https://evil.example/content','https://dl.boxcloud.com.other.test/file',
                     'https://user@dl.boxcloud.com/f','http://dl.boxcloud.com/f'):
            self.reply(file)
            self.reply('',302,location=link)
            with self.assertRaises(ProviderError):
                source.read(profile,'777')
            self.assertEqual(self.requests[-1].url.host, 'api.box.com')
        self.reply(dict(file,parent={'id':'43'}))
        with self.assertRaises(ProviderError):
            source.read(profile,'777')

    def test_s3_explicit_signature_bucket_owner_prefix_and_conditional_read(self):
        listing = """<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">
          <Name>my-bucket</Name><Prefix>reports/</Prefix>
          <Contents><Key>reports/file 1.txt</Key><Size>4</Size></Contents>
          <NextContinuationToken>next+key</NextContinuationToken></ListBucketResult>"""
        self.reply(listing)
        self.reply(listing)
        self.reply('', **{'Content-Length':'4','ETag':'"same"'})
        self.reply('text')
        with patch.dict(os.environ,AWS_ACCESS_KEY_ID='ignored-credential',AWS_SECRET_ACCESS_KEY='unrelated'):
            source, profile = self.connect('s3', region='eu-west-2', bucket='my-bucket', prefix='reports/',
                owner='123456789012', key='AKIATEST000000000000',secret='synthetic-fixture-secret',session='fixture-session')
            rows,more = source.search(profile,'file','token+one')
            self.assertEqual(more,'next+key')
            self.assertEqual(self.requests[1].url.params['continuation-token'],'token+one')
            result = source.read(profile,rows[0]['native_id'])
        self.assertEqual(result['summary'],'text')
        self.assertEqual([r.method for r in self.requests],['GET','GET','HEAD','GET'])
        self.assertEqual(self.requests[-1].headers['If-Match'],'"same"')
        self.assertEqual(self.requests[-1].url.raw_path,b'/reports/file%201.txt')
        for request in self.requests:
            self.assertEqual(request.url.host,'my-bucket.s3.eu-west-2.amazonaws.com')
            self.assertEqual(request.headers['x-amz-expected-bucket-owner'],'123456789012')
            self.assertEqual(request.headers['x-amz-security-token'],'fixture-session')
            self.assertIn('AWS4-HMAC-SHA256 Credential=AKIATEST', request.headers['authorization'])
            self.assertNotIn('synthetic-fixture-secret',str(request.headers))
        self.assertNotIn('x-amz',str(result))
        before = len(self.requests)
        for key in ('private/test.txt','reports/../private.txt','reports/./file.txt', 'reports\\test.txt'):
            with self.assertRaises(ProviderError):
                source.read(profile,key)
        self.assertEqual(len(self.requests),before)
