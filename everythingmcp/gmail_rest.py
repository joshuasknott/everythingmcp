"""Gmail read operations using the current account's existing OAuth credential."""
import base64
from concurrent.futures import ThreadPoolExecutor
from email.errors import HeaderParseError
from email.message import Message
from email.policy import default
from html.parser import HTMLParser
import re

from .provider import api, ProviderError, query

BASE = 'https://gmail.googleapis.com/gmail/v1/users/me'
PAGE_SIZE = 10
THREAD_FIELDS = 'id,messages(id,threadId,labelIds,snippet,internalDate,payload(headers))'


def _get(path, token):
    try:
        return api(BASE, path, token)
    except ProviderError as exc:
        if str(exc) == 'Consent or provider access denied':
            raise ProviderError('Gmail denied this read. Check that your Google project enables the Gmail API '
                                'and that this account has gmail.readonly consent and permission to use it.') from None
        raise


class _Text(HTMLParser):
    """Extract readable text only. Never render markup or fetch external resources."""
    def __init__(self):
        super().__init__()
        self.output = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('head','style','script','template','noscript'):
            self.skip += 1
        elif not self.skip and tag in ('p','br','div','li','h1','h2','h3','tr','td','blockquote'):
            self.output.append('\n')

    def handle_endtag(self, tag):
        if tag in ('head','style','script','template','noscript'):
            self.skip = max(0,self.skip-1)

    def handle_data(self, data):
        if not self.skip:
            self.output.append(data)

    def result(self):
        return '\n'.join(line.strip() for line in ''.join(self.output).splitlines() if line.strip())


def _headers(part, name):
    return [str(header.get('value') or '') for header in part.get('headers', [])
            if isinstance(header,dict) and str(header.get('name','')).lower() == name]


def _reply_to(part):
    # A blank or duplicate Reply-To must not silently redirect to From.
    values = _headers(part,'reply-to') or _headers(part,'from')
    if len(values) != 1 or any(c in values[0] for c in '\r\n\0'):
        return ''
    try:
        parsed = default.header_factory('Reply-To', values[0])
        if parsed.defects or len(parsed.addresses) != 1:
            return ''
        address = parsed.addresses[0]
        return address.addr_spec if address.username and address.domain else ''
    except (ValueError, IndexError, AttributeError, HeaderParseError):
        return ''


def _text(part, depth=0):
    """Prefer the text alternative and omit named or attached parts."""
    if not isinstance(part,dict) or depth > 20 or part.get('filename'):
        return ''
    if any(v.lower().lstrip().startswith('attachment') for v in _headers(part,'content-disposition')):
        return ''
    kind = str(part.get('mimeType','')).lower()
    if kind.startswith('multipart/'):
        children = part.get('parts') or []
        if kind == 'multipart/alternative':
            children = sorted(children, key=lambda child: child.get('mimeType') != 'text/plain')
            for child in children:
                value = _text(child, depth+1)
                if value.strip():
                    return value
            return ''
        return '\n'.join(filter(None, (_text(child, depth+1) for child in children)))
    body = part.get('body') or {}
    data = body.get('data')
    if kind not in ('text/plain','text/html') or body.get('attachmentId') or not data:
        return ''
    try:
        raw = base64.b64decode(data + '='*(-len(data)%4), altchars=b'-_', validate=True)
    except (ValueError, TypeError):
        return ''
    info = Message()
    info['Content-Type'] = next(iter(_headers(part,'content-type')), kind)
    try:
        text = raw.decode(info.get_content_charset('utf-8'), errors='replace')
    except (ValueError, LookupError, TypeError):
        text = raw.decode(errors='replace')
    if kind == 'text/html':
        parser = _Text()
        parser.feed(text)
        parser.close()
        return parser.result()
    return text


def _id(value):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,256}',value):
        raise ProviderError('Invalid Gmail item ID')
    return value


def _convert(message, convert, *, full):
    _id(message.get('id'))
    _id(message.get('threadId'))
    part = message.get('payload') or {}
    # Only pass the projected headers into the shared adapter. Avoid its
    # permissive recursive body fallback, which can include attachments.
    clean = {k:message[k] for k in ('id','threadId','labelIds','snippet','internalDate') if k in message}
    clean['headers'] = part.get('headers', [])
    if full:
        clean['plainTextBody'] = _text(part)
    item = convert(clean)
    item['reply_to'] = _reply_to(part)
    return item


def read(token, message_id, convert):
    message = _get('/messages/' + _id(message_id) + '?format=full', token)
    if not isinstance(message,dict) or message.get('id') != message_id:
        raise ProviderError('Gmail returned a different message')
    return _convert(message, convert, full=True)


def search(token, text, cursor, convert):
    params = dict(q=text or 'in:inbox', maxResults=PAGE_SIZE, fields='threads(id),nextPageToken')
    if cursor:
        if not isinstance(cursor,dict) or not isinstance(cursor.get('gmail_rest'),str):
            raise ProviderError('Gmail search transport changed. Restart the search.')
        params['pageToken'] = cursor['gmail_rest']
    result = _get('/threads' + query(params), token)
    if not isinstance(result,dict) or not isinstance(result.get('threads',[]), list):
        raise ProviderError('Unexpected Gmail thread list')
    ids = [_id(thread.get('id')) for thread in result.get('threads', [])[:PAGE_SIZE]]
    page = result.get('nextPageToken')
    if page is not None and not isinstance(page,str):
        raise ProviderError('Unexpected Gmail page token')

    def load(thread_id):
        # Fetch just the per-message labels, headers and snippets. A thread
        # snippet can belong to a different message with different labels.
        path = '/threads/' + thread_id + query(dict(format='full', fields=THREAD_FIELDS))
        try:
            thread = _get(path, token)
        except ProviderError as exc:
            if str(exc) == 'Provider HTTP 404':  # Deleted after listing.
                return None
            raise
        if not isinstance(thread,dict) or thread.get('id') != thread_id:
            raise ProviderError('Gmail returned a different thread')
        messages = thread.get('messages') or []
        if not messages:
            return None
        _, latest = max(enumerate(messages), key=lambda pair: (int(pair[1].get('internalDate',0)),pair[0]))
        if latest.get('threadId') != thread_id:
            raise ProviderError('Gmail message does not belong to this thread')
        return _convert(latest,convert,full=False)

    with ThreadPoolExecutor(max_workers=3) as pool:
        items = [item for item in pool.map(load,ids) if item is not None]
    return items, ({'gmail_rest':page} if page else None)
