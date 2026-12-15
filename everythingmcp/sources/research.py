"""Bibliographic metadata. No account linking, publisher downloads or citation invention."""
from datetime import datetime, timedelta, timezone
import re
from threading import Lock
import time
from urllib.parse import quote

from .core import Field, ProviderError, Source, fingerprint, identifier, password, record
from .net import api, plain, xml

_DOI = r'10\.[0-9]{4,9}/[^\s]{1,450}'
_ARXIV = r'(?:[0-9]{4}\.[0-9]{4,5}|[a-zA-Z-]+(?:\.[A-Za-z]+)?/[0-9]{7})(?:v[1-9][0-9]*)?'
_ATOM = '{http://www.w3.org/2005/Atom}'
_OPEN = '{http://a9.com/-/spec/opensearch/1.1/}'


def _citation(native, title, authors, abstract, date, *, doi='', url='', venue='', kind='article'):
    lines = []
    author_text = ', '.join(filter(None, authors))
    if author_text:
        lines.append(author_text)
    if venue:
        lines.append(venue)
    if re.fullmatch(_DOI, doi):
        lines.append('DOI ' + doi)
        url = url or 'https://doi.org/' + quote(doi, safe='/')
    if abstract:
        lines.append(abstract)
    row = record(native, title, '\n\n'.join(lines), date, kind, sender=author_text, url=url)
    if abstract:
        row['_snippet'] = ' '.join(abstract.split())[:220]
    return row


class _Research(Source):
    auth_label = 'Public index'
    category = 'Research'

    def identity(self, settings):
        # Confirm an accessible, non-empty public index. Never treat a
        # successful public request as verification of a personal identity.
        rows, _ = self.search(settings, '', None)
        if not rows:
            raise ProviderError('The public index returned no records. Retry later.')
        return self.name + ' · Public index'


class ArXiv(_Research):
    id = 'arxiv'
    name = 'arXiv'
    guide = ('Search the public arXiv index for preprints. Read abstracts and follow source links. '
             'Queries go to arXiv. Leave three seconds between requests.')
    _lock = Lock()
    _resume = 0

    def _query(self, params):
        with self._lock:
            delay = self._resume - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            try:
                data = xml('https://export.arxiv.org/api/query', params=params,
                           headers={'Accept':'application/atom+xml'})
            finally:
                self._resume = time.monotonic() + 3
        rows = []
        for entry in data.findall(_ATOM + 'entry'):
            native = (entry.findtext(_ATOM + 'id') or '').split('/abs/')[-1]
            if native == 'error' or not re.fullmatch(_ARXIV, native):
                raise ProviderError('arXiv could not process that query. Try a shorter phrase.')
            rows.append(_citation(native, ' '.join(entry.findtext(_ATOM + 'title').split()),
                [author.findtext(_ATOM + 'name') for author in entry.findall(_ATOM + 'author')],
                ' '.join((entry.findtext(_ATOM + 'summary') or '').split()),
                entry.findtext(_ATOM + 'published'), doi=entry.findtext('{http://arxiv.org/schemas/atom}doi') or '',
                url='https://arxiv.org/abs/' + native, kind='preprint'))
        return rows, int(data.findtext(_OPEN + 'totalResults') or len(rows))

    def search(self, settings, q, cursor):
        offset, recent = cursor or (0, '')
        terms = q.strip().replace('"', ' ').replace('\\', ' ').strip()
        args = {'start':offset, 'max_results':15}
        if not terms:
            if not recent:
                now = datetime.now(timezone.utc)
                first = now - timedelta(days=14)
                recent = f'submittedDate:[{first:%Y%m%d}0000 TO {now:%Y%m%d}2359]'
            args['search_query'] = recent
            args['sortBy'], args['sortOrder'] = 'submittedDate', 'descending'
        else:
            args['search_query'] = 'all:"' + terms + '"'
        rows, total = self._query(args)
        after = offset + len(rows)
        return rows, [after, recent] if rows and after < min(total, 30000) else None

    def read(self, settings, native):
        rows, _ = self._query({'id_list':identifier(native, _ARXIV), 'max_results':1})
        if not rows:
            raise ProviderError('The selected arXiv record is unavailable.')
        return rows[0]


class Crossref(_Research):
    id = 'crossref'
    name = 'Crossref'
    guide = ('Find published works in the public Crossref index. Read citation details and abstracts where supplied. '
             'Queries go to Crossref.')
    base = 'https://api.crossref.org/works'

    @staticmethod
    def _item(data):
        doi = identifier(data['DOI'], _DOI)
        parts = (data.get('published') or {}).get('date-parts', [[]])[0]
        date = '-'.join(str(n).zfill(2) for n in parts if n)
        authors = [a.get('name') or ' '.join(filter(None, (a.get('given'), a.get('family'))))
                   for a in data.get('author', [])]
        return _citation(doi, plain((data.get('title') or [doi])[0]), authors,
                         plain(data.get('abstract')), date, doi=doi,
                         venue=(data.get('container-title') or [data.get('publisher')])[0])

    def search(self, settings, q, cursor):
        args = {'rows':15, 'cursor':cursor or '*'}
        if q:
            args['query.bibliographic'] = q
        page = api(self.base, params=args)['message']
        rows = [self._item(work) for work in page['items']]
        return rows, page.get('next-cursor') if len(rows) == 15 else None

    def read(self, settings, native):
        path = quote(identifier(native, _DOI), safe='')
        return self._item(api(self.base + '/' + path)['message'])


class OpenAlex(_Research):
    id = 'openalex'
    name = 'OpenAlex'
    guide = ('Search public OpenAlex works and read metadata and available abstracts. Queries go to OpenAlex. '
             'Use the public quota or supply your own API key. Key usage can incur charges.')
    auth_label = 'Optional key'
    fields = (password('API key', required=False, hint='Optional. Check limits on the OpenAlex account first.'),)
    base = 'https://api.openalex.org/works'

    def identity(self, settings):
        name = super().identity(settings)
        if settings['token']:
            name += ' · Key ' + fingerprint(settings['token'])
        return name

    def _get(self, settings, path='', **params):
        if settings['token']:
            params['api_key'] = settings['token']
        return api(self.base + path, params=params)

    @staticmethod
    def _item(data):
        key = identifier(data['id'].removeprefix('https://openalex.org/'), r'W[0-9]+')
        authors = [a['author'].get('display_name') for a in data.get('authorships', [])]
        index = data.get('abstract_inverted_index') or {}
        # Sort supplied positions. Never allocate an array from an index value.
        words = {}
        for word, positions in index.items():
            for position in positions:
                if type(position) is int and 0 <= position < 20000:
                    words[position] = word[:512]
        abstract = ' '.join(words[p] for p in sorted(words))
        venue = ((data.get('primary_location') or {}).get('source') or {}).get('display_name')
        return _citation(key, data.get('title') or data.get('display_name'), authors, abstract,
                         data.get('publication_date'), doi=(data.get('doi') or '').removeprefix('https://doi.org/'),
                         url='https://openalex.org/' + key, venue=venue)

    def search(self, settings, q, cursor):
        args = {'per_page':15, 'cursor':cursor or '*'}
        if q:
            args['search'] = q
        data = self._get(settings, **args)
        rows = [self._item(work) for work in data['results']]
        return rows, data['meta'].get('next_cursor') if rows else None

    def read(self, settings, native):
        return self._item(self._get(settings, '/' + identifier(native, r'W[0-9]+')))


class Zotero(_Research):
    id = 'zotero'
    name = 'Zotero'
    auth_label = 'Library key'
    guide = ('Use a dedicated read-only Zotero API key for one user or group library. '
             'Find titles and authors, read citation details and text notes. Attachments are excluded.')
    fields = (Field('library', 'Library type', options=('User', 'Group'), default='User'),
              Field('library_id', 'Library ID', 'number', hint='Enter a numeric Zotero user ID or group ID.', limit=20),
              password('Zotero API key'))

    @staticmethod
    def _get(settings, path='', **params):
        library = 'users' if settings['library'] == 'User' else 'groups'
        base = 'https://api.zotero.org/' + library + '/' + settings['library_id'] + '/items'
        return api(base + path, params=params,
                   headers={'Zotero-API-Key':settings['token'], 'Zotero-API-Version':'3'})

    def identity(self, settings):
        if not isinstance(self._get(settings, limit=1), list):
            raise ProviderError('Check the Zotero library ID and API key permissions.')
        return 'Zotero · ' + settings['library'] + ' library ' + settings['library_id']

    @staticmethod
    def _item(row):
        data = row['data']
        if data['itemType'] == 'attachment':
            raise ProviderError('Attachment files are outside this connection.')
        authors = [a.get('name') or ' '.join(filter(None, (a.get('firstName'), a.get('lastName'))))
                   for a in data.get('creators', [])]
        title = data.get('title') or row.get('meta', {}).get('creatorSummary') or 'Zotero note'
        link = row.get('links', {}).get('alternate', {}).get('href') or ''
        if not link.startswith(('https://www.zotero.org/', 'https://zotero.org/')):
            link = ''
        return _citation(identifier(row['key'], r'[A-Z0-9]{8}'), title, authors,
                         data.get('abstractNote') or plain(data.get('note')), data.get('date') or data.get('dateModified'),
                         doi=data.get('DOI') or '', url=link, venue=data.get('publicationTitle'), kind=data['itemType'])

    def search(self, settings, q, cursor):
        offset = int(cursor or 0)
        args = dict(start=offset, limit=15, itemType='-attachment')
        if q:
            args.update(q=q, qmode='titleCreatorYear')
        page = self._get(settings, **args)
        rows = [self._item(row) for row in page if row['data']['itemType'] != 'attachment']
        return rows, offset + 15 if len(page) == 15 else None

    def read(self, settings, native):
        return self._item(self._get(settings, '/' + identifier(native, r'[A-Z0-9]{8}')))
