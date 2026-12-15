"""Google read-only accounts with service-specific native IDs and scopes."""
from ..connectors import ReadOnly
from ..google_mcp import google_identity
from ..provider import ProviderError, api, query
from .common import ExactRead, checked, fields, match, record

_GOOGLE = '.googleapis.com'


def _get(token, host, path, **params):
    return api('https://' + host + _GOOGLE, path + (query(params) if params else ''), token)


def _page(token, host, path, cursor=None, **params):
    if cursor:
        params['pageToken'] = cursor
    data = _get(token, host, path, **params)
    return data, data.get('nextPageToken')


def _fragments(obj, depth=0):
    """Only take text runs. Ignore external embeds, script and thumbnail URLs."""
    if depth > 32:
        raise ProviderError('This document has deeply nested objects. Open the original to review it.')
    if isinstance(obj, dict):
        if 'textRun' in obj:
            yield str(obj['textRun'].get('content', ''))
        for child in obj.values():
            yield from _fragments(child, depth + 1)
    elif isinstance(obj, list):
        for child in obj:
            yield from _fragments(child, depth + 1)


def _tabs(tabs, depth=0):
    if depth > 32:
        raise ProviderError('Open this deeply nested document in Google Docs.')
    for tab in tabs:
        # Traverse the documented parent/child structure in display order.
        # An embedded object or suggestion is not a separate document body.
        body = tab.get('documentTab', tab).get('body', {})
        text = ''.join(_fragments(body)).strip()
        yield fields(tab.get('title'), text)
        yield from _tabs(tab.get('childTabs', []), depth+1)


def _sheet_values(token, native, tabs):
    # Never issue a range query on an object or external data-source sheet.
    ranges = []
    partial = len(tabs) > 5
    for tab in tabs[:5]:
        grid = tab.get('gridProperties') or {}
        if tab.get('sheetType','GRID') != 'GRID':
            partial = True
            continue
        rows = grid.get('rowCount',200)
        columns = grid.get('columnCount',26)
        if rows < 1 or columns < 1:
            partial = True
            continue
        partial |= rows > 200 or columns > 26
        corner = chr(ord('A')+min(26,columns)-1)+str(min(200,rows))
        ranges.append("'" + tab['title'].replace("'", "''") + "'!A1:" + corner)
    if not ranges:
        return '', partial
    path = '/v4/spreadsheets/' + native + '/values:batchGet'
    data = api(
        'https://sheets.googleapis.com', path + query([('ranges', r) for r in ranges]), token)
    if data.get('spreadsheetId') != native or len(data.get('valueRanges',[])) != len(ranges):
        raise ProviderError('The spreadsheet or its tabs changed. Search again.')
    return '\n\n'.join(fields(sheet.get('range') or label, *(
        '\t'.join(str(v) for v in row) for row in sheet.get('values', [])))
        for sheet,label in zip(data['valueRanges'],ranges)), partial


class Google(ExactRead, ReadOnly):
    family = 'GOOGLE'

    def identity(self, token):
        return google_identity(token)


class Document(Google):
    def __init__(self, kind):
        self.kind = kind

    def search(self, token, q, cursor):
        where = "trashed = false and mimeType = 'application/vnd.google-apps." + self.kind + "'"
        if q:
            where += " and name contains '" + q.replace('\\','\\\\').replace("'", "\\'") + "'"
        data, nxt = _page(token, 'www', '/drive/v3/files', cursor, q=where, pageSize=25,
                          fields='nextPageToken,incompleteSearch,files(id,name,description,modifiedTime,webViewLink)',
                          supportsAllDrives='true', includeItemsFromAllDrives='true')
        if data.get('incompleteSearch'):
            raise ProviderError('Drive could not search every location. Try a narrower query.')
        return [record(checked(entry['id']), entry['name'], entry.get('description'), entry.get('modifiedTime'),
                       self.kind, link=entry.get('webViewLink')) for entry in data.get('files', [])], nxt

    def _read(self, token, native):
        native = checked(native)
        partial = False
        if self.kind == 'document':
            data = _get(token, 'docs', '/v1/documents/' + native, includeTabsContent='true')
            ident, title = data['documentId'], data.get('title')
            text = ('\n\n'.join(_tabs(data['tabs'])) if data.get('tabs')
                    else ''.join(_fragments(data.get('body'))).strip())
        elif self.kind == 'spreadsheet':
            data = _get(token, 'sheets', '/v4/spreadsheets/' + native,
                        fields='spreadsheetId,properties(title),sheets(properties(title,sheetType,gridProperties))')
            ident, title = data['spreadsheetId'], data['properties']['title']
            tabs = [sheet['properties'] for sheet in data.get('sheets', [])]
            if ident != native:
                raise ProviderError('The spreadsheet changed. Search again.')
            text,partial = _sheet_values(token, native, tabs)
        else:
            data = _get(token, 'slides', '/v1/presentations/' + native)
            ident, title = data['presentationId'], data.get('title')
            text = '\n\n'.join('Slide ' + str(i) + '\n' + ''.join(_fragments(s.get('pageElements'))).strip()
                               for i, s in enumerate(data.get('slides', []), 1))
        path = 'spreadsheets' if self.kind == 'spreadsheet' else self.kind
        return record(ident, title, text, '', self.kind, link='https://docs.google.com/' + path + '/d/' + native + '/edit',
                      partial=partial)


class Contacts(Google):
    mask = 'names,emailAddresses,phoneNumbers,organizations'

    def convert(self, person):
        native = checked(person['resourceName'], r'people/[a-zA-Z0-9_-]+')
        names = [name.get('displayName') for name in person.get('names', []) if name.get('displayName')]
        details = [row.get(key) for kind,key in (('emailAddresses','value'),('phoneNumbers','value'),('organizations','name'))
                   for row in person.get(kind, []) if row.get(key)]
        # Titles remain visible to search-only clients. Do not put a private
        # phone number or email address there when the contact has no name.
        title = (names or ['Unnamed contact'])[0]
        return record(native, title, fields(*details), '', 'contact')

    def search(self, token, q, cursor):
        data, nxt = _page(token, 'people', '/v1/people/me/connections', cursor, personFields=self.mask,
                          pageSize=100, sources='READ_SOURCE_TYPE_CONTACT')
        return match([self.convert(v) for v in data.get('connections', [])], q), nxt

    def _read(self, token, native):
        name = checked(native, r'people/[a-zA-Z0-9_-]+')
        return self.convert(_get(token, 'people', '/v1/' + name, personFields=self.mask,
                                 sources='READ_SOURCE_TYPE_CONTACT'))


class Meet(Google):
    def convert(self, data):
        key = checked(data['name'], r'conferenceRecords/[\w-]+')
        return record(key, data.get('space') or key, fields(key, data.get('startTime'), data.get('endTime')),
                      data.get('startTime'), 'meeting')

    def search(self, token, q, cursor):
        data, nxt = _page(token, 'meet', '/v2/conferenceRecords', cursor, pageSize=50)
        return match([self.convert(v) for v in data.get('conferenceRecords', [])], q), nxt

    def _read(self, token, native):
        return self.convert(_get(token, 'meet', '/v2/' + checked(native, r'conferenceRecords/[\w-]+')))


class Collection(Google):
    """A cursor tracks both pages so large lists or chat spaces don't lose rows."""

    def search(self, token, q, cursor):
        if cursor and cursor.get('parent'):
            parent, parent_next = cursor['parent'], cursor.get('next')
        else:
            page, parent_next = _page(token, self.host, self.path, (cursor or {}).get('next'), **self.options)
            rows = page.get(self.parents, [])
            parent = rows[0] if rows else None
        if not parent:
            return [], {'next':parent_next} if parent_next else None
        batch, nxt = self.children(token, parent, (cursor or {}).get('children'))
        if nxt:
            return match(batch, q), {'parent':parent, 'next':parent_next, 'children':nxt}
        return match(batch, q), {'next':parent_next} if parent_next else None


class Tasks(Collection):
    host, path, parents, options = 'tasks', '/tasks/v1/users/@me/lists', 'items', {'maxResults':1}

    def convert(self, parent, data):
        if data.get('deleted'):
            raise ProviderError('This task is no longer available.')
        return record(checked(parent) + ':' + checked(data['id']), data.get('title'),
                      fields(data.get('notes'), data.get('status'), data.get('due')),
                      data.get('updated'), 'task', link=data.get('webViewLink'))

    def children(self, token, parent, cursor):
        ident = checked(parent['id'])
        data, nxt = _page(token, self.host, '/tasks/v1/lists/' + ident + '/tasks', cursor,
                          maxResults=100, showCompleted='true', showHidden='true')
        return [self.convert(ident, row) for row in data.get('items', []) if not row.get('deleted')], nxt

    def _read(self, token, native):
        parent, _, child = checked(native, r'[\w=-]+:[\w=-]+').partition(':')
        return self.convert(parent, _get(token, self.host, '/tasks/v1/lists/' + checked(parent) + '/tasks/' + checked(child)))


class Messages(Collection):
    host, path, parents, options = 'chat', '/v1/spaces', 'spaces', {'pageSize':1}
    pattern = r'spaces/[\w-]+/messages/[\w.-]+'

    def convert(self, data):
        name = checked(data['name'], self.pattern)
        if data.get('deleteTime') or name.rsplit('/',1)[-1] in ('.','..'):
            raise ProviderError('Choose an available message in the selected space.')
        sender = data.get('sender', {})
        return record(name, 'Message in ' + name.split('/')[1], data.get('text') or data.get('formattedText'),
                      data.get('createTime'), 'message', sender=sender.get('displayName') or sender.get('name'))

    def children(self, token, parent, cursor):
        space = checked(parent['name'], r'spaces/[\w-]+')
        data, nxt = _page(token, self.host, '/v1/' + space + '/messages', cursor, pageSize=50, orderBy='createTime DESC')
        if any(not m.get('name','').startswith(space+'/messages/') for m in data.get('messages',[])):
            raise ProviderError('The selected Chat space changed. Search again.')
        return [self.convert(v) for v in data.get('messages', []) if not v.get('deleteTime')], nxt

    def _read(self, token, native):
        name = checked(native, self.pattern)
        if name.rsplit('/',1)[-1] in ('.','..'):
            raise ProviderError('Invalid message ID')
        return self.convert(_get(token, self.host, '/v1/' + name))


class Uploads(Google):
    def convert(self, row):
        data = row['snippet']
        video = checked(data['resourceId']['videoId'])
        return record(checked(row['id']), data['title'], data.get('description'), data.get('publishedAt'),
                      'video', link='https://www.youtube.com/watch?v=' + video)

    def playlist(self, token):
        channels = _get(token,'youtube','/youtube/v3/channels', part='contentDetails', mine='true').get('items', [])
        if not channels:
            raise ProviderError('Select an account with a YouTube channel.')
        return checked(channels[0]['contentDetails']['relatedPlaylists']['uploads'])

    def search(self, token, q, cursor):
        playlist = self.playlist(token)
        data, nxt = _page(token,'youtube','/youtube/v3/playlistItems', cursor, part='snippet',
                          maxResults=50, playlistId=playlist)
        if any(row['snippet'].get('playlistId') != playlist for row in data.get('items',[])):
            raise ProviderError('The uploads playlist changed. Search again.')
        return match([self.convert(v) for v in data.get('items', [])], q), nxt

    def _read(self, token, native):
        data = _get(token,'youtube','/youtube/v3/playlistItems', part='snippet', id=checked(native))
        rows = data.get('items', [])
        if len(rows) != 1 or rows[0]['snippet'].get('playlistId') != self.playlist(token):
            raise ProviderError('Choose an upload from this account.')
        return self.convert(rows[0])
