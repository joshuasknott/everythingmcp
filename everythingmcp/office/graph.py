"""Microsoft Graph read projections with explicit fields and per-service paths."""
from contextlib import closing
from html.parser import HTMLParser
import re
from time import monotonic
from urllib.parse import unquote, urlsplit

import httpx

from ..connectors import Microsoft
from ..provider import ProviderError, api, segment, query
from .common import ExactRead, checked, fields, match, record
from .documents import office_text

_BASE = Microsoft.base
_ID = r'[A-Za-z0-9_!=~-]+'
_NOTE = r'[A-Za-z0-9_!=-]+'
_SITE = r'[a-zA-Z0-9.-]+,[0-9A-Fa-f-]+,[0-9A-Fa-f-]+'


def _raw(url, token, limit):
    # No ambient headers or redirects. The accessor for a preauthenticated
    # file download never receives the Graph OAuth token.
    headers = {'Accept-Encoding':'identity'}
    if (not isinstance(url,str) or len(url)>16384 or not url.isascii() or not url.isprintable()
            or any(c in url for c in (' ', '\\', '#'))):
        raise ProviderError('Unexpected Office content address')
    if token:
        if not re.fullmatch(re.escape(_BASE) + '/me/onenote/pages/' + _NOTE + '/content',url):
            raise ProviderError('Unexpected note address')
        headers['Authorization'] = 'Bearer ' + token
    else:
        try:
            parsed = urlsplit(url)
            valid = (parsed.scheme == 'https' and parsed.port in (None,443) and parsed.username is None
                     and parsed.hostname and re.fullmatch(r'[a-z0-9.-]+',parsed.hostname)
                     and parsed.hostname.endswith(('.sharepoint.com','.1drv.com','.onedrive.com','.sharepoint.us')))
        except ValueError:
            valid = False
        if not valid:
            raise ProviderError('Open the original file. This download host is outside the Office reader.')
    try:
        # The HTTPX high-level client logs full request URLs at INFO. The
        # download URL is a temporary access credential. Use the transport
        # directly so neither a logger nor a redirect can receive it.
        req = httpx.Request('GET',url,headers=headers,extensions={'timeout':httpx.Timeout(15,connect=6).as_dict()})
        deadline = monotonic()+30
        data = bytearray()
        with httpx.HTTPTransport(trust_env=False,retries=0) as transport, closing(transport.handle_request(req)) as res:
            if res.status_code != 200 or res.headers.get('content-encoding','identity')!='identity':
                raise ProviderError('This content is unavailable. Check sign-in or follow the original link.')
            for part in res.iter_raw(65536):
                if monotonic() > deadline:
                    raise ProviderError('The Office service took too long. Try again.')
                if len(data)+len(part) > limit:
                    raise ProviderError('File exceeds read limits. Open the original file.')
                data.extend(part)
        return bytes(data)
    except (ValueError, OSError, httpx.HTTPError):
        raise ProviderError('Unable to read this file. Search again or open the original link.') from None


def _page_path(path,cursor):
    error = 'This result page has expired. Search again.'
    if (not isinstance(cursor,str) or len(cursor)>8192 or not cursor.isprintable() or '\\' in cursor
            or '#' in cursor or not cursor.startswith(_BASE+'/')):
        raise ProviderError(error)
    route,sep,params = cursor[len(_BASE):].partition('?')
    if sep and route == path:
        return route+'?'+params
    if path.startswith('/me/drive/root/search('):
        # Graph may spell q= as query= and change percent-encoding on a
        # continuation. Never send the bearer to a different search scope.
        if not sep:
            route,sep,params = route.partition('&')
        if sep and unquote(route).replace('/search(query=', '/search(q=',1) == unquote(path):
            return path+'?'+params
    raise ProviderError(error)


class Graph(ExactRead, Microsoft):
    family = 'MICROSOFT'

    def rows(self, token, path, params, cursor, **kwargs):
        source = _page_path(path,cursor) if cursor else path + query(params)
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

    def _read(self, token, native):
        return self.convert(api(_BASE,self.path + '/' + segment(checked(native,_ID)),token,headers=self.headers))


class SharePoint(Graph):
    def convert(self, site):
        return record(checked(site['id'],_SITE),site.get('displayName') or site.get('name'),
                      site.get('description'), site.get('lastModifiedDateTime'),'site',link=site.get('webUrl'))

    def search(self, token, q, cursor):
        rows,nxt = self.rows(token, '/sites', {'search':q or '*'}, cursor)
        return [self.convert(row) for row in rows], nxt

    def _read(self, token, native):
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

    def _read(self, token, native):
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

    def _read(self, token, native):
        parent, _, task = checked(native,_ID + ':' + _ID).partition(':')
        path = self.path + '/' + segment(parent) + '/tasks/' + segment(task)
        return self.convert(parent, api(_BASE,path,token))


class OfficeFile(Graph):
    def __init__(self, ext):
        self.ext = ext

    def accepts(self, row):
        return (isinstance(row.get('file'),dict) and not {'remoteItem','folder','deleted'}.intersection(row)
                and row.get('name','').casefold().endswith('.' + self.ext))

    def convert(self, row, text=None):
        url = row.get('webUrl')
        if url == row.get('@microsoft.graph.downloadUrl'):
            url = ''
        return record(checked(row['id'],_ID),row['name'],text if text is not None else row.get('description'),
                      row.get('lastModifiedDateTime'),'file',link=url)

    def search(self, token, q, cursor):
        path = "/me/drive/root/search(q='" + segment((q or ('.' + self.ext)).replace("'","''")) + "')"
        rows,nxt = self.rows(token,path,{'$top':50},cursor)
        return [self.convert(row) for row in rows if self.accepts(row)],nxt

    def _read(self, token, native):
        path = '/me/drive/items/' + segment(checked(native,_ID))
        data = api(_BASE,path,token)
        if data['id'] != native or not self.accepts(data):
            raise ProviderError('Choose a matching .' + self.ext + ' file in this OneDrive.')
        if not data.get('@microsoft.graph.downloadUrl') or data.get('size',0) > 12_000_000:
            raise ProviderError('Choose a downloadable file up to 12 MB, or use the original link.')
        blob = _raw(data['@microsoft.graph.downloadUrl'],None,12_000_000)
        if data.get('size',len(blob)) != len(blob):
            raise ProviderError('The file changed during this read. Search again.')
        return self.convert(data,office_text(blob,self.ext))
