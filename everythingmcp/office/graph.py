"""Microsoft Graph read projections with explicit fields and per-service paths."""
from html.parser import HTMLParser
from urllib.parse import urlsplit

import httpx

from ..connectors import Microsoft
from ..provider import ProviderError, api, segment, query
from .common import checked, fields, match, record
from .documents import office_text

_BASE = Microsoft.base
_ID = r'[A-Za-z0-9_!=~-]+'
_NOTE = r'[A-Za-z0-9_!=-]+'
_SITE = r'[a-zA-Z0-9.-]+,[0-9A-Fa-f-]+,[0-9A-Fa-f-]+'


def _raw(url, token, limit):
    # No ambient headers or redirects. The accessor for a preauthenticated
    # file download never receives the Graph OAuth token.
    headers = {'Accept-Encoding':'identity'}
    if token:
        if not url.startswith(_BASE + '/me/onenote/pages/'):
            raise ProviderError('Unexpected note address')
        headers['Authorization'] = 'Bearer ' + token
    else:
        parsed = urlsplit(url)
        if (parsed.scheme != 'https' or parsed.port not in (None, 443) or parsed.username is not None
                or not parsed.hostname or '\\' in url or not url.isascii() or not url.isprintable()
                or not parsed.hostname.endswith(('.sharepoint.com','.1drv.com','.onedrive.com','.sharepoint.us'))):
            raise ProviderError('Open the original file. This download host is outside the Office reader.')
    try:
        data = bytearray()
        with httpx.stream('GET',url,headers=headers,follow_redirects=False,trust_env=False,timeout=15) as res:
            if res.status_code != 200:
                raise ProviderError('This content is unavailable. Check sign-in or follow the original link.')
            for part in res.iter_raw(65536):
                data.extend(part)
                if len(data) > limit:
                    raise ProviderError('File exceeds read limits. Open the original file.')
        return bytes(data)
    except (ValueError, OSError, httpx.HTTPError):
        raise ProviderError('Unable to read this file. Search again or open the original link.') from None


class Graph(Microsoft):
    family = 'MICROSOFT'

    def rows(self, token, path, params, cursor, **kwargs):
        source = path + query(params)
        if cursor:
            if (not isinstance(cursor,str) or len(cursor) > 8192 or not cursor.isprintable() or '\\' in cursor
                    or not cursor.startswith(_BASE + path + '?') or '#' in cursor):
                raise ProviderError('This result page has expired. Search again.')
            source = cursor[len(_BASE):]
        data = api(_BASE, source, token, **kwargs)
        return data['value'], data.get('@odata.nextLink')


class Calendar(Graph):
    path = '/me/calendar/events'
    headers = {'Prefer':'outlook.body-content-type="text", IdType="ImmutableId"'}

    def convert(self, event):
        start = event.get('start', {})
        end = event.get('end', {})
        body = event.get('body',{}).get('content') or event.get('bodyPreview','')
        text = fields('Cancelled' if event.get('isCancelled') else '', start.get('dateTime'), start.get('timeZone'),
                      end.get('dateTime'), event.get('location',{}).get('displayName'), body)
        return record(checked(event['id'],_ID),event.get('subject'),text,start.get('dateTime'),'event',
                      sender=event.get('organizer',{}).get('emailAddress',{}).get('address'), link=event.get('webLink'))

    def search(self, token, q, cursor):
        rows,nxt = self.rows(token,self.path,{'$top':30,'$select':'id,subject,start,end,organizer,location,webLink,bodyPreview,isCancelled',
                                            '$orderby':'start/dateTime desc'},cursor,headers=self.headers)
        return match([self.convert(row) for row in rows], q), nxt

    def read(self, token, native):
        return self.convert(api(_BASE,self.path + '/' + segment(checked(native,_ID)),token,headers=self.headers))


class SharePoint(Graph):
    def convert(self, site):
        return record(checked(site['id'],_SITE),site.get('displayName') or site.get('name'),
                      site.get('description'), site.get('lastModifiedDateTime'),'site',link=site.get('webUrl'))

    def search(self, token, q, cursor):
        rows,nxt = self.rows(token, '/sites', {'search':q or '*'}, cursor)
        return [self.convert(row) for row in rows], nxt

    def read(self, token, native):
        return self.convert(api(_BASE, '/sites/' + checked(native,_SITE), token))


class PageText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script','style','head'):
            self.hidden += 1
        elif tag in ('p','div','br','li','tr','h1','h2','h3'):
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag in ('script','style','head') and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


class Notebook(Graph):
    path = '/me/onenote/pages'

    def convert(self, page, body=''):
        return record(checked(page['id'],_NOTE),page.get('title'),body,page.get('lastModifiedDateTime'),
                      'note',link=page.get('links',{}).get('oneNoteWebUrl',{}).get('href'))

    def search(self, token, q, cursor):
        rows,nxt = self.rows(token,self.path,{'$top':50,'$select':'id,title,links,lastModifiedDateTime'},cursor)
        return match([self.convert(row) for row in rows], q), nxt

    def read(self, token, native):
        path = self.path + '/' + segment(checked(native,_NOTE))
        page = api(_BASE,path,token)
        if page['id'] != native:
            raise ProviderError('Note unavailable')
        data = _raw(_BASE + path + '/content',token,2_000_000)
        parser = PageText()
        parser.feed(data.decode('utf-8','replace'))
        parser.close()
        return self.convert(page, '\n'.join(s.strip() for s in ''.join(parser.parts).splitlines() if s.strip()))


class ToDo(Graph):
    path = '/me/todo/lists'

    def convert(self, parent, row):
        key = checked(parent,_ID) + ':' + checked(row['id'],_ID)
        details = fields(row.get('status'),(row.get('dueDateTime') or {}).get('dateTime'),
                         (row.get('body') or {}).get('content'))
        return record(key,row.get('title'),details,row.get('lastModifiedDateTime'),'task')

    def search(self, token, q, cursor):
        parent = (cursor or {}).get('parent')
        nxt = (cursor or {}).get('next')
        if not parent:
            lists,nxt = self.rows(token,self.path,{'$top':1},nxt)
            if not lists:
                return [], {'next':nxt} if nxt else None
            parent = checked(lists[0]['id'],_ID)
        path = self.path + '/' + segment(checked(parent,_ID)) + '/tasks'
        tasks,more = self.rows(token,path,{'$top':50},(cursor or {}).get('tasks'))
        follow = {'parent':parent,'tasks':more,'next':nxt} if more else ({'next':nxt} if nxt else None)
        return match([self.convert(parent, row) for row in tasks], q), follow

    def read(self, token, native):
        parent, _, task = checked(native,_ID + ':' + _ID).partition(':')
        path = self.path + '/' + segment(parent) + '/tasks/' + segment(task)
        return self.convert(parent, api(_BASE,path,token))


class OfficeFile(Graph):
    def __init__(self, ext):
        self.ext = ext

    def accepts(self, row):
        return ('file' in row and 'remoteItem' not in row
                and row.get('name','').casefold().endswith('.' + self.ext))

    def convert(self, row, text=None):
        return record(checked(row['id'],_ID),row['name'],text if text is not None else row.get('description'),
                      row.get('lastModifiedDateTime'),'file',link=row.get('webUrl'))

    def search(self, token, q, cursor):
        path = "/me/drive/root/search(q='" + segment((q or ('.' + self.ext)).replace("'","''")) + "')"
        rows,nxt = self.rows(token,path,{'$top':50},cursor)
        return [self.convert(row) for row in rows if self.accepts(row)],nxt

    def read(self, token, native):
        path = '/me/drive/items/' + segment(checked(native,_ID))
        data = api(_BASE,path,token)
        if data['id'] != native or not self.accepts(data):
            raise ProviderError('Choose a matching .' + self.ext + ' file in this OneDrive.')
        if not data.get('@microsoft.graph.downloadUrl') or data.get('size',0) > 12_000_000:
            raise ProviderError('Choose a downloadable file up to 12 MB, or use the original link.')
        blob = _raw(data['@microsoft.graph.downloadUrl'],None,12_000_000)
        return self.convert(data,office_text(blob,self.ext))
