"""Approved LMS API credentials, scoped to one course and one resource category."""
from datetime import datetime, timezone
import json
import re
from urllib.parse import urlencode, urlsplit

from .core import Field, ProviderError, Source, fingerprint, identifier, matches, password, record
from .net import api, bearer, fetch, origin, plain

_ID = r'[1-9][0-9]{0,19}'
_MISSING = 'The item is unavailable in this course.'
_SITE = Field('site', 'Institution URL', 'url', placeholder='https://learn.university.edu',
              hint='Use your institution’s trusted HTTPS site. Never paste browser cookies or a sign-in URL.')


def _number(value):
    return identifier(str(value), _ID)


def _course(kind, label='Course ID'):
    return (_SITE, Field('course', label, 'number', limit=20),
            Field('resource','Course material', default='Assignments', options=('Assignments', kind)),
            password('Institution API token',hint='Use a separate approved read-only token. Reconnect when it expires.'))


def _due(when, text):
    return f'Due · {when}\n{text}'.strip() if when else text


class _Course(Source):
    category = 'University'
    auth_label = 'API token'

    def prepare(self, s, store):
        parsed = urlsplit(s['site'])
        if self.id == 'moodle' and re.fullmatch(r'/[A-Za-z0-9_/-]+/?', parsed.path):
            site = origin(parsed.scheme + '://' + parsed.netloc) + parsed.path.rstrip('/')
            if parsed.query or parsed.fragment or '//' in parsed.path:
                raise ValueError('Use the direct HTTPS Moodle installation address.')
            s['site'] = site
        else:
            s['site'] = origin(s['site'])
        _number(s['course'])
        return s

    def identity(self, s):
        user = self._verify(s)
        self.search(s, '', None)
        return f'{self.name} · {user} · Course {s["course"]} · {s["resource"]} · {fingerprint(s["site"])}'

    def search(self, s, q, cursor):
        offset = int(cursor or 0)
        rows = [r for r in self._records(s) if matches(r, q)]
        return rows[offset:offset+15], offset+15 if len(rows) > offset+15 else None

    def read(self, s, native):
        _number(native)
        for row in self._records(s):
            if row['native_id'] == native:
                return row
        raise ProviderError(_MISSING)


def _visible(entry):
    return not (entry.get('IsHidden') or entry.get('IsLocked') or entry.get('IsBroken'))


def _topics(module, path=()):
    if not _visible(module):
        return
    for topic in module.get('Topics', []):
        if _visible(topic):
            yield path, topic
    for child in module.get('Modules', []):
        yield from _topics(child, (*path, child['Title']))


class Brightspace(_Course):
    id = 'brightspace'
    name = 'Brightspace (D2L)'
    guide = ('Connect one course using a university-approved OAuth access token. '
             'Read assignment instructions and due dates or browse visible topic titles and module paths. '
             'Submissions, grades and attachments stay outside the connection.')
    fields = _course('Course topics', 'Course org unit ID')

    def _verify(self, s):
        versions = api(s['site'] + '/d2l/api/versions/')
        for component in ('lp','le'):
            match = next((v for v in versions if v['ProductCode'].lower() == component), None)
            if not match or not re.fullmatch(r'[0-9]{1,4}\.[0-9]{1,4}', match['LatestVersion']):
                raise ProviderError('The site did not advertise compatible Brightspace API versions.')
            s[component] = match['LatestVersion']
        user = api(f'{s["site"]}/d2l/api/lp/{s["lp"]}/users/whoami', headers=bearer(s['token']))
        return _number(user['Identifier'])

    def _records(self, s):
        base = f'{s["site"]}/d2l/api/le/{s["le"]}/{s["course"]}'
        if s['resource'] == 'Assignments':
            items = api(base+'/dropbox/folders/', headers=bearer(s['token']))
            if not isinstance(items, list):
                raise ProviderError(_MISSING)
            for assignment in items:
                if not _visible(assignment):
                    continue
                key = _number(assignment['Id'])
                instructions = assignment.get('CustomInstructions') or {}
                text = instructions.get('Text') or plain(instructions.get('Html'))
                due = assignment.get('DueDate')
                url = f'{s["site"]}/d2l/lms/dropbox/user/folder_submit_files.d2l?db={key}&ou={s["course"]}'
                yield record(key, assignment['Name'], _due(due,text), due, 'assignment', url=url)
        else:
            contents = api(base+'/content/toc', headers=bearer(s['token']))
            if not isinstance(contents.get('Modules'), list):
                raise ProviderError(_MISSING)
            for path, topic in _topics(contents):
                key = _number(topic['TopicId'])
                text = ' / '.join(path)
                for prop, label in (('StartDateTime','Opens'),('EndDateTime','Closes')):
                    if topic.get(prop):
                        text += f'\n{label} · {topic[prop]}'
                url = f'{s["site"]}/d2l/le/content/{s["course"]}/viewContent/{key}/View'
                yield record(key,topic['Title'],text,topic.get('LastModifiedDate'),'topic',url=url,partial=True)


class Canvas(_Course):
    id = 'canvas'
    name = 'Canvas LMS'
    guide = ('Connect a single Canvas course with a read-only API token. Browse published assignments or pages. '
             'Read assignment instructions or page text without submissions, attachments or grades.')
    fields = _course('Pages')

    def _verify(self, s):
        user = api(s['site']+'/api/v1/users/self/profile',headers=bearer(s['token']))
        return _number(user['id'])

    @staticmethod
    def _base(s):
        resource = 'assignments' if s['resource'] == 'Assignments' else 'pages'
        return f'{s["site"]}/api/v1/courses/{s["course"]}/{resource}'

    @staticmethod
    def _row(s, data):
        if data.get('published') is False or data.get('locked_for_user') or str(data.get('course_id',s['course']))!=s['course']:
            raise ProviderError(_MISSING)
        course = f'{s["site"]}/courses/{s["course"]}'
        if s['resource'] == 'Pages':
            key = _number(data['page_id'])
            slug = data['url'] if re.fullmatch(r'[a-zA-Z0-9_-]{1,255}',data['url']) else key
            return record(key,data['title'],plain(data.get('body')),data.get('updated_at'),'page',
                          url=f'{course}/pages/{slug}')
        key = _number(data['id'])
        due = data.get('due_at')
        return record(key,data['name'],_due(due,plain(data.get('description'))),due,'assignment',
                      url=f'{course}/assignments/{key}')

    def search(self, s, q, cursor):
        number = int(cursor or 1)
        raw, headers = fetch(self._base(s), headers=bearer(s['token']),
                             params={'page':number,'per_page':15})
        page = json.loads(raw)
        rows = [self._row(s, obj) for obj in page if obj.get('published') is not False and not obj.get('locked_for_user')]
        # Use only the existence of another page. Never replay the absolute
        # Link target, which can contain a credential or a different origin.
        more = 'rel="next"' in headers.get('link','')
        return [r for r in rows if matches(r,q)], number+1 if more else None

    def read(self, s, native):
        return self._row(s,api(self._base(s) + '/' + _number(native),headers=bearer(s['token'])))


class Moodle(_Course):
    id = 'moodle'
    name = 'Moodle'
    guide = ('Use a dedicated REST web service token approved by your institution. Read assignment descriptions '
             'and deadlines or visible activity summaries for one course. Downloads and submissions are excluded.')
    fields = _course('Activities')

    @staticmethod
    def _call(s, function, **params):
        args = dict(wstoken=s['token'], wsfunction=function, moodlewsrestformat='json', **params)
        data = api(s['site']+'/webservice/rest/server.php', method='POST',
                   headers={'Content-Type':'application/x-www-form-urlencoded'}, content=urlencode(args).encode())
        if isinstance(data,dict) and (data.get('exception') or data.get('errorcode') or data.get('warnings')):
            raise ProviderError('Check the Moodle service token, permitted functions and course access.')
        return data

    def _verify(self, s):
        return _number(self._call(s,'core_webservice_get_site_info')['userid'])

    def _records(self, s):
        if s['resource'] == 'Assignments':
            data = self._call(s,'mod_assign_get_assignments', **{'courseids[0]':s['course']})
            courses = data['courses']
            if len(courses)!=1 or str(courses[0]['id']) != s['course']:
                raise ProviderError(_MISSING)
            for item in courses[0]['assignments']:
                key = _number(item['cmid'])
                due = datetime.fromtimestamp(item['duedate'], timezone.utc).isoformat() if item.get('duedate') else ''
                yield record(key,item['name'],_due(due,plain(item.get('intro'))),due,'assignment',
                             url=f'{s["site"]}/mod/assign/view.php?id={key}')
        else:
            sections = self._call(s,'core_course_get_contents', courseid=s['course'],
                                  **{'options[0][name]':'excludecontents','options[0][value]':'1'})
            if not isinstance(sections,list):
                raise ProviderError(_MISSING)
            for section in sections:
                if not section.get('visible',True) or not section.get('uservisible',True):
                    continue
                for module in section['modules']:
                    if not module.get('visible',True) or not module.get('uservisible',True):
                        continue
                    key = _number(module['id'])
                    detail = section['name'] + '\n' + plain(module.get('description'))
                    yield record(key,module['name'],detail,kind='activity', partial=True,
                                 url=f'{s["site"]}/course/view.php?id={s["course"]}#module-{key}')
