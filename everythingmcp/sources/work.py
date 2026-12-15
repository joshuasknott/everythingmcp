"""Project, board and space boundaries for work accounts."""
import json
import re
from urllib.parse import parse_qs, urlsplit

from .core import Field, ProviderError, Source, fingerprint, identifier, matches, password, record
from .net import api, basic, bearer, fetch, origin, plain

_OUTSIDE = 'Choose an item in the selected project, board or space.'
_NUM = r'[0-9]{1,32}'
_TRELLO = r'[a-f0-9]{24}'
_TODOIST = r'[A-Za-z0-9_-]{1,80}'


def _task(native, name, text, date, url, due=None, *, kind='task'):
    detail = f'Due · {due}\n{text or ""}'.strip() if due else text
    return record(native, name, detail, date, kind, url=url)


class Todoist(Source):
    id = 'todoist'
    name = 'Todoist'
    category = 'Projects'
    guide = ('Connect one Todoist project. Search active tasks and read their descriptions and due dates. '
             'Use a dedicated API token or read-only OAuth access token.')
    fields = (Field('project','Project ID',hint='Enter the project ID used by the current Todoist API.'), password())
    base = 'https://api.todoist.com/api/v1'

    def _get(self, s, path, **params):
        return api(self.base + path, headers=bearer(s['token']), params=params)

    def identity(self, s):
        project = identifier(s['project'], _TODOIST)
        user = self._get(s,'/user')
        if self._get(s, '/projects/'+project)['id'] != project:
            raise ProviderError(_OUTSIDE)
        return f'{user["id"]} · Project {project}'

    @staticmethod
    def _row(s, task):
        if task.get('project_id') != s['project'] or task.get('checked') or task.get('is_deleted'):
            raise ProviderError(_OUTSIDE)
        key = identifier(task['id'], _TODOIST)
        due = task.get('due') or {}
        return _task(key, task.get('content'), task.get('description'), task.get('updated_at'),
                     'https://app.todoist.com/app/task/'+key, due.get('datetime') or due.get('date'))

    def search(self, s, q, cursor):
        args = dict(project_id=s['project'],limit=15)
        if cursor:
            args['cursor'] = cursor
        page = self._get(s, '/tasks', **args)
        return [r for r in (self._row(s,t) for t in page['results']) if matches(r,q)], page.get('next_cursor')

    def read(self, s, native):
        return self._row(s, self._get(s,'/tasks/'+identifier(native,_TODOIST)))


class Asana(Source):
    id = 'asana'
    name = 'Asana'
    category = 'Projects'
    guide = ('Use a read-only OAuth token or a dedicated personal access token for one Asana project. '
             'Search task names, descriptions and due dates. Comments and attachments are excluded.')
    fields = (Field('project','Project ID','number',limit=32), password())
    base = 'https://app.asana.com/api/1.0'
    columns = 'gid,name,notes,due_on,due_at,modified_at,permalink_url,projects.gid'

    def _get(self, s, path, **params):
        return api(self.base + path, headers=bearer(s['token']), params=params)

    def identity(self, s):
        user = self._get(s, '/users/me')['data']
        project = self._get(s, '/projects/'+s['project'], opt_fields='gid')['data']
        if project['gid'] != s['project']:
            raise ProviderError(_OUTSIDE)
        return f'{user["gid"]} · Project {s["project"]}'

    @staticmethod
    def _row(s, task):
        if not any(p['gid']==s['project'] for p in task.get('projects', [])):
            raise ProviderError(_OUTSIDE)
        url = task.get('permalink_url') or ''
        if not url.startswith('https://app.asana.com/'):
            url = ''
        return _task(identifier(task['gid'], _NUM), task['name'], task.get('notes'),
                     task.get('modified_at'), url, task.get('due_at') or task.get('due_on'))

    def search(self, s, q, cursor):
        args = dict(limit=15, opt_fields=self.columns)
        if cursor:
            args['offset'] = cursor
        data = self._get(s,'/projects/'+s['project']+'/tasks', **args)
        rows = [self._row(s,t) for t in data['data']]
        return [r for r in rows if matches(r,q)], (data.get('next_page') or {}).get('offset')

    def read(self, s, native):
        task = self._get(s, '/tasks/'+identifier(native,_NUM), opt_fields=self.columns)
        return self._row(s,task['data'])


class Trello(Source):
    id = 'trello'
    name = 'Trello'
    category = 'Projects'
    auth_label = 'Key and token'
    guide = ('Use your Trello API key and a token with read access. Choose one board by its full ID or '
             'the short ID from its web address. Browse open cards and their descriptions.')
    fields = (Field('board','Board ID',limit=24), password('API key',key='key'), password('Read token'))
    base = 'https://api.trello.com/1'
    columns = 'id,idBoard,name,desc,due,url,dateLastActivity,closed'

    def _get(self, s, path, **params):
        key = identifier(s['key'], r'[a-zA-Z0-9_-]{16,256}')
        token = identifier(s['token'], r'[a-zA-Z0-9_-]{16,1024}')
        auth = f'OAuth oauth_consumer_key="{key}", oauth_token="{token}"'
        return api(self.base + path, headers={'Authorization':auth}, params=params)

    def identity(self, s):
        board = identifier(s['board'], r'(?:[a-zA-Z0-9]{8}|[a-f0-9]{24})')
        user = self._get(s, '/members/me', fields='id')
        result = self._get(s, '/boards/'+board, fields='id,shortLink')
        if board not in (result['id'],result.get('shortLink')) or result['id'] != s.get('board_id',result['id']):
            raise ProviderError(_OUTSIDE)
        s['board_id'] = identifier(result['id'], _TRELLO)
        return f'{user["id"]} · Board {s["board_id"]}'

    @staticmethod
    def _row(s, card):
        if card['idBoard'] != s['board_id'] or card.get('closed'):
            raise ProviderError(_OUTSIDE)
        link = card.get('url') or ''
        return _task(identifier(card['id'],_TRELLO), card.get('name'), card.get('desc'), card.get('dateLastActivity'),
                     link if link.startswith('https://trello.com/') else '', card.get('due'), kind='card')

    def search(self, s, q, cursor):
        page = self._get(s, '/boards/'+s['board_id']+'/cards', filter='open', fields=self.columns)
        offset = int(cursor or 0)
        rows = [self._row(s,c) for c in page if not c.get('closed')]
        rows = [r for r in rows if matches(r,q)]
        return rows[offset:offset+15], offset+15 if len(rows)>offset+15 else None

    def read(self, s, native):
        return self._row(s,self._get(s, '/cards/'+identifier(native,_TRELLO), fields=self.columns))


_SITE = Field('site','Atlassian site','url',placeholder='https://company.atlassian.net')
_TOKEN = (Field('mode','Token type',options=('Scoped','Classic'),default='Scoped',
                hint='Choose the type you created on your Atlassian account.'),
          Field('email','Atlassian email','email',limit=254),password('API token'))


class _Atlassian(Source):
    auth_label = 'API token'

    def prepare(self, s, store):
        s['site'] = origin(s['site'])
        if not re.fullmatch(r'https://[a-z0-9][a-z0-9-]{0,62}\.atlassian\.net', s['site']):
            raise ValueError('Use the exact site address ending in .atlassian.net.')
        return s

    def _verify(self, s):
        if s['mode']=='Scoped':
            data = api(s['site']+'/_edge/tenant_info')
            cloud = identifier(data['cloudId'],r'[a-fA-F0-9-]{36}')
            if cloud != s.get('cloud',cloud):
                raise ProviderError('The Atlassian cloud site changed. Reconnect the original site.')
            s['cloud'] = cloud
        user = self._get(s, self.user_path)
        return identifier(user['accountId'], r'[a-zA-Z0-9:_-]{1,128}')

    def _request(self, s, path, **params):
        base = f'https://api.atlassian.com/ex/{self.id}/{s["cloud"]}' if s['mode']=='Scoped' else s['site']
        return fetch(base+path, headers=basic(s['email'],s['token']), params=params)

    def _get(self, s, path, **params):
        return json.loads(self._request(s,path,**params)[0])


def _adf(node):
    if not isinstance(node,dict):
        return ''
    if node.get('type') == 'text':
        return node.get('text','')
    if node.get('type') == 'hardBreak':
        return '\n'
    parts = ''.join(_adf(child) for child in node.get('content',[]))
    return parts + ('\n' if node.get('type') in ('paragraph','heading','listItem','codeBlock') else '')


class Jira(_Atlassian):
    id = 'jira'
    name = 'Jira Cloud'
    category = 'Projects'
    guide = ('Connect one project. Browse issue titles, descriptions and reporters. '
             'Grant your token read access to your profile, project and issues.')
    fields = (_SITE,Field('project','Project key',placeholder='SHOP',limit=40),*_TOKEN)
    user_path = '/rest/api/3/myself'
    columns = 'summary,description,updated,project,reporter'

    def identity(self,s):
        key = identifier(s['project'],r'[A-Z][A-Z0-9_]{0,39}')
        user = self._verify(s)
        project = self._get(s,'/rest/api/3/project/'+key)
        if project['key'] != key or project['id'] != s.get('project_id',project['id']):
            raise ProviderError(_OUTSIDE)
        s['project_id'] = identifier(project['id'], _NUM)
        return f'{user} · {key} · {fingerprint(s["site"],s["project_id"])}'

    @staticmethod
    def _row(s, issue):
        fields = issue['fields']
        if fields['project']['id'] != s['project_id'] or fields['project']['key'] != s['project']:
            raise ProviderError(_OUTSIDE)
        key = identifier(issue['key'], s['project'] + '-[0-9]+')
        return record(key,fields['summary'],_adf(fields.get('description')).strip(),fields.get('updated'),
                      'issue',sender=(fields.get('reporter') or {}).get('displayName'),url=s['site']+'/browse/'+key)

    def search(self,s,q,cursor):
        args = dict(jql=f'project = {s["project_id"]} ORDER BY updated DESC', fields=self.columns, maxResults=15)
        if cursor:
            args['nextPageToken'] = cursor
        page = self._get(s,'/rest/api/3/search/jql',**args)
        rows = [self._row(s,issue) for issue in page['issues']]
        return [r for r in rows if matches(r,q)],page.get('nextPageToken')

    def read(self,s,native):
        key = identifier(native, s['project'] + '-[0-9]+')
        return self._row(s,self._get(s,'/rest/api/3/issue/'+key,fields=self.columns))


class Confluence(_Atlassian):
    id = 'confluence'
    name = 'Confluence Cloud'
    category = 'Files and knowledge'
    guide = ('Connect one space and search current page titles and text. Give the token read access to '
             'your profile, the space and its pages. Attachments and comments are excluded.')
    fields = (_SITE,Field('space','Space ID','number',limit=30),*_TOKEN)
    user_path = '/wiki/rest/api/user/current'

    def identity(self,s):
        user = self._verify(s)
        if self._get(s,'/wiki/api/v2/spaces/'+s['space'])['id'] != s['space']:
            raise ProviderError(_OUTSIDE)
        return f'{user} · Space {s["space"]} · {fingerprint(s["site"])}'

    @staticmethod
    def _row(s,page):
        if page.get('spaceId') != s['space'] or page.get('status')!='current':
            raise ProviderError(_OUTSIDE)
        key = identifier(page['id'],_NUM)
        return record(key,page['title'],plain(page['body']['storage']['value']),
                      (page.get('version') or {}).get('createdAt'),'page',
                      url=s['site']+'/wiki/pages/viewpage.action?pageId='+key)

    def search(self,s,q,cursor):
        params = {'status':'current','body-format':'storage','limit':15}
        if cursor:
            params['cursor'] = cursor
        raw, headers = self._request(s,'/wiki/api/v2/spaces/'+s['space']+'/pages',**params)
        data = json.loads(raw)
        rows = [self._row(s,page) for page in data['results']]
        link = (data.get('_links') or {}).get('next')
        if not link:
            match = re.search(r'<([^>]+)>;\s*rel="?next"?', headers.get('Link',''))
            link = match[1] if match else ''
        # Extract only the opaque cursor. Never call a provider-supplied link.
        after = parse_qs(urlsplit(link).query).get('cursor',[None])[0]
        return [r for r in rows if matches(r,q)],after

    def read(self,s,native):
        key = identifier(native,_NUM)
        return self._row(s,self._get(s,'/wiki/api/v2/pages/'+key,**{'body-format':'storage'}))
