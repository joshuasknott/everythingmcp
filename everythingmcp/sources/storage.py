"""Cloud storage accounts. Constrain every read to the selected folder or bucket prefix."""
import json
from pathlib import PurePosixPath
import re
from urllib.parse import quote, urlencode, urlsplit

from .core import Field, ProviderError, Source, fingerprint, identifier, matches, password, record, valid_link
from .net import api, bearer, fetch, xml

_LIMIT = 4_000_000
_TEXT = {'txt','md','rst','json','csv','tsv','xml','yaml','yml','log'}
_OFFICE = {'docx','xlsx','pptx'}
_OUTSIDE = 'Choose an item in the selected storage location.'
_CHANGED = 'The file changed during the read. Search for it again.'


def _file(native, name, size, date, url, download=None):
    row = record(native, name, f'{size} bytes', date, 'file', url=url)
    if download is None:
        return row
    ext = PurePosixPath(name).suffix.lower().lstrip('.')
    if ext not in (_TEXT | _OFFICE) or size > _LIMIT:
        row.update(partial=True, summary=f'{size} bytes. Open the source link to view this file.')
        return row
    raw = download()
    if len(raw) != size:
        raise ProviderError(_CHANGED)
    if ext in _OFFICE:
        from ..office.documents import office_text
        text = office_text(raw, ext)
    else:
        if b'\0' in raw:
            raise ProviderError('This file is binary. Open it through its source link.')
        try:
            text = raw.decode('utf-8-sig')
        except UnicodeError:
            raise ProviderError('Open this file at its source. Text reads require UTF-8.') from None
    return record(native, name, text, date, 'file', url=url)


class Dropbox(Source):
    id = 'dropbox'
    name = 'Dropbox'
    category = 'Files and knowledge'
    guide = ('Use a dedicated access token with account_info.read, files.metadata.read and files.content.read. '
             'Find direct files by name and read text or Office files up to 4 MB. Reconnect when the token expires.')
    fields = (Field('folder','Dropbox folder', placeholder='/Reports', hint='Use a single folder path or / for the root.'),
              password())
    root = 'https://api.dropboxapi.com/2/'

    def prepare(self, s, store):
        path = s['folder']
        if not path.startswith('/') or '\\' in path or path != '/' and any(
                v in ('', '.', '..') for v in path[1:].split('/')):
            raise ValueError('Use a Dropbox folder path such as /Reports.')
        return s

    def _request(self, s, path, body):
        return api(self.root + path, method='POST', content=json.dumps(body).encode(),
                   headers={**bearer(s['token']), 'Content-Type':'application/json'})

    def _verify(self, s):
        if s['folder'] == '/':
            s['parent'] = ''
            return
        meta = self._request(s, 'files/get_metadata', {'path':s['folder']})
        if (meta.get('.tag') != 'folder' or meta.get('id') != s.get('folder_id', meta['id'])
                or meta.get('path_lower') != s.get('parent', meta['path_lower'])):
            raise ProviderError('This Dropbox folder moved or changed. Check it and reconnect.')
        s.update(parent=meta['path_lower'], folder_id=meta['id'])

    def identity(self, s):
        user = self._request(s, 'users/get_current_account', None)
        self._verify(s)
        return f'{user["email"]} · {fingerprint(user["account_id"], s["parent"])}'

    @staticmethod
    def _file(s, data, *, read=False):
        if (data.get('.tag','file') != 'file' or data.get('symlink_info')
                or data['path_lower'].rpartition('/')[0] != s['parent']):
            raise ProviderError(_OUTSIDE)
        native = identifier(data['id'], r'id:[a-zA-Z0-9_-]{1,256}')

        def download():
            args = json.dumps({'path':native}, ensure_ascii=True)
            raw, headers = fetch('https://content.dropboxapi.com/2/files/download', method='POST', limit=_LIMIT,
                headers={**bearer(s['token']), 'Dropbox-API-Arg':args, 'Accept':'application/octet-stream'})
            received = json.loads(headers['Dropbox-API-Result'])
            if any(received[k] != data[k] for k in ('id','rev','path_lower')) or received.get('symlink_info'):
                raise ProviderError(_CHANGED)
            return raw

        parent = data['path_display'].rpartition('/')[0]
        url = 'https://www.dropbox.com/home' + quote(parent) + '?' + urlencode({'preview':data['name']})
        return _file(native, data['name'], int(data['size']), data.get('server_modified'), url,
                     download if read else None)

    def search(self, s, q, cursor):
        self._verify(s)
        data = (self._request(s, 'files/list_folder/continue', {'cursor':cursor}) if cursor else
                self._request(s, 'files/list_folder', {'path':s['parent'],'limit':15,'recursive':False}))
        entries = [self._file(s, value) for value in data['entries']
                   if value.get('.tag')=='file' and not value.get('symlink_info')]
        return [row for row in entries if matches(row,q)], data['cursor'] if data.get('has_more') else None

    def read(self, s, native):
        self._verify(s)
        data = self._request(s, 'files/get_metadata', {'path':identifier(native, r'id:[a-zA-Z0-9_-]{1,256}')})
        if data.get('id') != native:
            raise ProviderError(_OUTSIDE)
        return self._file(s, data, read=True)


class Box(Source):
    id = 'box'
    name = 'Box'
    category = 'Files and knowledge'
    guide = ('Use a read-only Box access token. Search direct files by name in one folder and read text or '
             'Office files up to 4 MB. Reconnect when the token expires.')
    fields = (Field('folder','Box folder ID','number', hint='Find this number in the folder URL. Use 0 for the root.', limit=40),
              password())
    base = 'https://api.box.com/2.0'
    columns = 'id,type,name,size,modified_at,file_version,parent,item_status'

    def _get(self, s, path, **params):
        return api(self.base + path, headers=bearer(s['token']), params=params)

    def identity(self, s):
        user = self._get(s, '/users/me', fields='id,login')
        folder = self._get(s, '/folders/' + s['folder'], fields='id,type')
        if folder.get('type') != 'folder' or folder.get('id') != s['folder']:
            raise ProviderError(_OUTSIDE)
        return f'{user["login"]} · {fingerprint(user["id"], s["folder"])}'

    def _file(self, s, data, *, read=False):
        if (data.get('type') != 'file' or (data.get('parent') or {}).get('id') != s['folder']
                or data.get('item_status') != 'active'):
            raise ProviderError(_OUTSIDE)
        native = identifier(data['id'], r'[0-9]+')

        def download():
            version = identifier(data['file_version']['id'], r'[0-9]+')
            raw, headers = fetch(self.base + '/files/' + native + '/content', params={'version':version},
                statuses=(200,302), limit=_LIMIT,
                headers={**bearer(s['token']), 'Accept':'application/octet-stream'})
            if location := headers.get('location'):
                if not valid_link(location) or urlsplit(location).netloc.lower() != 'dl.boxcloud.com':
                    raise ProviderError('Open this file in Box. The download host could not be verified.')
                # A single signed Box download receives no OAuth header or cookies.
                raw, _ = fetch(location, headers={'Accept':'application/octet-stream'}, limit=_LIMIT)
            return raw

        return _file(native, data['name'], int(data['size']), data.get('modified_at'),
                     'https://app.box.com/file/' + native, download if read else None)

    def search(self, s, q, cursor):
        params = dict(usemarker='true', limit=15, fields=self.columns)
        if cursor:
            params['marker'] = cursor
        page = self._get(s, '/folders/' + s['folder'] + '/items', **params)
        rows = [self._file(s, f) for f in page['entries'] if f.get('type') == 'file']
        return [row for row in rows if matches(row,q)], page.get('next_marker')

    def read(self, s, native):
        meta = self._get(s, '/files/' + identifier(native, r'[0-9]+'), fields=self.columns)
        if meta.get('id') != native:
            raise ProviderError(_OUTSIDE)
        return self._file(s, meta, read=True)


class S3(Source):
    id = 's3'
    name = 'Amazon S3'
    auth_label = 'AWS credentials'
    category = 'Files and knowledge'
    guide = ('Use a dedicated read-only credential with ListBucket and GetObject under one prefix. '
             'Search object names and read text or Office files up to 4 MB. AWS request and transfer charges can apply.')
    fields = (Field('region','AWS region',placeholder='eu-west-2', limit=40),
              Field('bucket','Bucket name',limit=63,hint='Use a standard regional bucket without dots.'),
              Field('owner','Bucket owner ID','number',limit=12,hint='The 12-digit AWS account ID for the bucket.'),
              Field('prefix','Folder prefix',placeholder='reports/',hint='Use a dedicated prefix ending in a slash.'),
              password('Access key ID',key='key'),password('Secret access key',key='secret'),
              password('Session token',key='session',required=False,hint='Required for temporary AWS credentials.'))

    def prepare(self, s, store):
        if (not re.fullmatch('[a-z0-9][a-z0-9-]{1,61}[a-z0-9]',s['bucket'])
                or not re.fullmatch('[a-z]{2}-[a-z]+-[1-9][0-9]?',s['region'])
                or not re.fullmatch('[0-9]{12}',s['owner'])):
            raise ValueError('Check the AWS region, standard bucket name and 12-digit owner ID.')
        if (not s['prefix'].endswith('/') or '\\' in s['prefix']
                or any(part in ('','.','..') for part in s['prefix'][:-1].split('/'))):
            raise ValueError('Use a specific folder prefix such as reports/.')
        if not re.fullmatch('[A-Z0-9]{16,128}',s['key']) or not re.fullmatch(r'[!-~]+',s['secret']):
            raise ValueError('Check the dedicated AWS credentials.')
        return s

    @staticmethod
    def _key(s, key):
        if (not key.startswith(s['prefix']) or not key.isprintable() or len(key.encode()) > 1024
                or '\\' in key or any(v in ('','.','..') for v in key.split('/'))):
            raise ProviderError(_OUTSIDE)
        return key

    @staticmethod
    def _signed(s, method, path='', *, params=None, extra=None):
        from botocore.auth import S3SigV4Auth
        from botocore.awsrequest import AWSRequest
        from botocore.credentials import Credentials
        base = f'https://{s["bucket"]}.s3.{s["region"]}.amazonaws.com/'
        url = base + quote(path, safe='/')
        if params:
            url += '?' + urlencode(params, quote_via=quote)
        # Explicit keys only. Never instantiate an SDK session or consult
        # ambient profiles, metadata services or the AWS credential chain.
        keys = Credentials(s['key'],s['secret'],s['session'] or None)
        request = AWSRequest(method=method, url=url, headers={'x-amz-expected-bucket-owner':s['owner'], **(extra or {})})
        S3SigV4Auth(keys,'s3',s['region']).add_auth(request)
        return url, dict(request.headers)

    def _list(self, s, cursor, limit):
        params = {'list-type':'2','prefix':s['prefix'],'max-keys':limit}
        if cursor:
            params['continuation-token'] = cursor
        url, headers = self._signed(s,'GET',params=params)
        page = xml(url, headers={**headers,'Accept':'application/xml'})
        if (page.findtext('{*}Name') != s['bucket'] or page.findtext('{*}Prefix') != s['prefix']
                or not page.tag.endswith('ListBucketResult')):
            raise ProviderError(_OUTSIDE)
        return page

    def identity(self, s):
        self._list(s,None,1)
        return f'S3 · {s["bucket"]} · {fingerprint(s["owner"], s["key"], s["prefix"])}'

    @staticmethod
    def _link(s, key):
        return 'https://s3.console.aws.amazon.com/s3/object/' + s['bucket'] + '?' + urlencode({
            'region':s['region'], 'prefix':key})

    def search(self, s, q, cursor):
        page = self._list(s,cursor,15)
        rows = []
        for entry in page.findall('{*}Contents'):
            key = entry.findtext('{*}Key')
            if key.endswith('/'):
                continue
            self._key(s,key)
            if q.casefold() in key.casefold():
                rows.append(_file(key, key, int(entry.findtext('{*}Size')), entry.findtext('{*}LastModified'),
                                  self._link(s,key)))
        return rows, page.findtext('{*}NextContinuationToken')

    def read(self, s, native):
        key = self._key(s,native)
        url, headers = self._signed(s,'HEAD',key)
        _, meta = fetch(url,method='HEAD',headers=headers)

        def download():
            url, signed = self._signed(s,'GET',key,extra={'If-Match':meta['ETag']})
            return fetch(url,headers=signed,limit=_LIMIT)[0]

        return _file(key, key, int(meta['Content-Length']), meta.get('Last-Modified'), self._link(s,key), download)
