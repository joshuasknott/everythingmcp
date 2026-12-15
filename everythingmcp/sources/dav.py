"""One CalDAV or CardDAV collection per account. No discovery redirects or cross-collection hrefs."""
from datetime import datetime
import re
from urllib.parse import quote, unquote, urlsplit
from xml.sax.saxutils import escape

from .core import Field, ProviderError, Source, fingerprint, matches, password, record
from .net import basic, origin, xml

_D = '{DAV:}'
_BAD_PATH = 'Use the exact HTTPS collection URL without redirects, credentials or traversal.'
_BAD_ITEM = 'The server returned an item outside the selected collection.'


def _leaf(value):
    if (not value or value in ('.','..') or any(c in value for c in '/\\%?#')
            or not value.isprintable() or len(value) > 512):
        raise ProviderError(_BAD_ITEM)
    return quote(value, safe='@-._~')


def _collection(url):
    parsed = urlsplit(url)
    site = origin(parsed.scheme + '://' + parsed.netloc)
    parts = parsed.path.rstrip('/').split('/')
    if (len(parts) < 2 or parts[0] or '?' in url or '#' in url or '\\' in url or '//' in parsed.path):
        raise ValueError(_BAD_PATH)
    return site + '/' + '/'.join(_leaf(unquote(v, errors='strict')) for v in parts[1:]) + '/'


def _entry(base, href):
    target, root = urlsplit(href), urlsplit(base)
    if (not href or not href.isprintable() or href.startswith('//') or '?' in href or '#' in href
            or (target.netloc or target.scheme) and
               (target.netloc.lower() != root.netloc or target.scheme != 'https')):
        raise ProviderError(_BAD_ITEM)
    raw = target.path
    decoded = unquote(raw, errors='strict')
    path = unquote(root.path)
    if decoded.rstrip('/') == path.rstrip('/'):
        return None
    if raw.startswith('/'):
        if not decoded.startswith(path):
            raise ProviderError(_BAD_ITEM)
        decoded = decoded[len(path):]
    _leaf(decoded)
    return decoded


def _components(content, target):
    """Unfold content lines and collect only text properties on the selected component."""
    stack, fields = [], {}
    for line in re.sub(r'\r?\n[ \t]', '', content).splitlines():
        key, _, value = line.partition(':')
        params = key.split(';')
        key = params[0].upper().split('.')[-1]
        if key == 'BEGIN':
            stack.append(value.upper())
        elif key == 'END':
            if not stack or stack[-1] != value.upper():
                raise ProviderError('The server returned malformed calendar or contact data.')
            if stack == target:
                yield fields
                fields = {}
            stack.pop()
        elif stack == target:
            if key not in ('SUMMARY','DESCRIPTION','LOCATION','DTSTART','DTEND','RRULE','ORGANIZER',
                           'FN','ORG','TITLE','EMAIL','TEL','NOTE','ADR','REV','STATUS'):
                continue
            value = re.sub(r'\\([nN,;\\])', lambda match: '\n' if match[1] in ('n','N') else match[1], value)
            if key in ('DTSTART','DTEND'):
                zone = next((p[5:] for p in params if p.startswith('TZID=')), '')
                value = _date(value) + (' ' + zone if zone else '')
            if value:
                fields.setdefault(key, []).append(value)


def _date(raw):
    for fmt in ('%Y%m%dT%H%M%SZ', '%Y%m%dT%H%M%S', '%Y%m%d'):
        try:
            dt = datetime.strptime(raw, fmt)
            return dt.date().isoformat() if len(raw)==8 else dt.isoformat() + ('Z' if raw.endswith('Z') else '')
        except ValueError:
            pass
    return raw


def _detail(fields, labels):
    return '\n'.join(f'{label} · {text}' for key, label in labels for text in fields.get(key, []))


class _DAV(Source):
    category = 'Mail and calendar'
    auth_label = 'App password'
    fields = (Field('collection', 'Collection URL', 'url', placeholder='https://service.example.org/dav/collection/',
                    hint='Use the direct collection address from your provider. Keep secrets out of this URL.', limit=1800),
              Field('username', 'Username', limit=200),
              password('App password', key='password'))

    def prepare(self, settings, store):
        settings['collection'] = _collection(settings['collection'])
        return settings

    def _request(self, s, method, body, depth):
        root = xml(s['collection'], method=method, statuses=(207,), content=body.encode(),
                   headers={**basic(s['username'], s['password']), 'Depth':str(depth),
                            'Content-Type':'application/xml; charset=utf-8', 'Accept':'application/xml,text/xml'})
        if root.tag != _D + 'multistatus':
            raise ProviderError('Use the collection address from a compatible DAV service.')
        for response in root.findall(_D + 'response'):
            href = response.findtext(_D + 'href') or ''
            for props in response.findall(_D + 'propstat'):
                code = (props.findtext(_D + 'status') or '').split()
                if len(code) > 1 and code[1] == '200':
                    prop = props.find(_D + 'prop')
                    if prop is not None:
                        yield href, prop

    def _list(self, s, depth):
        body = ('<d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/><d:getetag/>'
                '</d:prop></d:propfind>')
        found, members = False, set()
        for href, prop in self._request(s, 'PROPFIND', body, depth):
            name = _entry(s['collection'], href)
            if name is None:
                if prop.find(f'{_D}resourcetype/{{{self.namespace}}}{self.resource}') is not None:
                    found = True
            elif depth and prop.find(f'{_D}resourcetype/{_D}collection') is None:
                members.add(name)
        if not found:
            raise ProviderError('Check the selected DAV collection type and app password.')
        return sorted(members)

    def identity(self, settings):
        self._list(settings, 0)
        return self.name + ' · ' + settings['username'] + ' · ' + fingerprint(settings['collection'])

    def _multi(self, s, names):
        if not names:
            return []
        base = s['collection']
        parts = [f'<d:href>{escape(urlsplit(base).path + _leaf(v))}</d:href>' for v in names]
        report = (f'<x:{self.resource}-multiget xmlns:d="DAV:" xmlns:x="{self.namespace}">'
                  f'<d:prop><d:getetag/><x:{self.data}/></d:prop>' + ''.join(parts) +
                  f'</x:{self.resource}-multiget>')
        result = {}
        for href, prop in self._request(s, 'REPORT', report, 0):
            name = _entry(base, href)
            if name not in names or name in result:
                raise ProviderError(_BAD_ITEM)
            content = prop.findtext(f'{{{self.namespace}}}{self.data}')
            if content:
                result[name] = self._item(name, content, base + _leaf(name))
        return [result[n] for n in names if result.get(n)]

    def search(self, settings, q, cursor):
        names = [n for n in self._list(settings, 1) if not cursor or n > cursor]
        rows = self._multi(settings, names[:15])
        return [r for r in rows if matches(r, q)], names[14] if len(names) > 15 else None

    def read(self, settings, native):
        _leaf(native)
        rows = self._multi(settings, [native])
        if not rows:
            raise ProviderError('Item unavailable in the selected collection.')
        return rows[0]


class CalDAV(_DAV):
    id = 'caldav'
    name = 'CalDAV'
    guide = ('Read events from one calendar using a dedicated app password. '
             'Recurring events appear as a series. No invitations are sent.')
    namespace, resource, data = 'urn:ietf:params:xml:ns:caldav', 'calendar', 'calendar-data'

    @staticmethod
    def _item(name, content, url):
        events = list(_components(content, ['VCALENDAR','VEVENT']))
        if not events:
            return None
        event = events[0]
        detail = _detail(event, [('DTSTART','Starts'),('DTEND','Ends'),('LOCATION','Location'),
                                 ('STATUS','Status'),('RRULE','Repeats'),('DESCRIPTION','Details')])
        return record(name, event.get('SUMMARY', ['Calendar event'])[0], detail,
                      event.get('DTSTART', [''])[0].split(' ')[0], 'event',
                      sender=event.get('ORGANIZER', [''])[0].removeprefix('mailto:'), url=url, partial=len(events)>1)


class CardDAV(_DAV):
    id = 'carddav'
    name = 'CardDAV'
    guide = ('Read names, contact details and notes from a single address book. '
             'Use a dedicated app password and the direct address book URL.')
    namespace, resource, data = 'urn:ietf:params:xml:ns:carddav', 'addressbook', 'address-data'

    @staticmethod
    def _item(name, content, url):
        contact = next(_components(content, ['VCARD']), None)
        if not contact:
            return None
        detail = _detail(contact, [('ORG','Organization'),('TITLE','Role'),('EMAIL','Email'),('TEL','Phone'),
                                   ('ADR','Address'),('NOTE','Notes')])
        return record(name, contact.get('FN', ['Contact'])[0], detail, _date(contact.get('REV',[''])[0]),
                      'contact', url=url)
