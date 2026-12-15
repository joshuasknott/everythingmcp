"""Bounded HTTPS requests. No cookie jar, environment credentials, retries or redirects."""
import atexit
import base64
from html.parser import HTMLParser
import ipaddress
import json
import re
import time
from urllib.parse import urlsplit

from defusedxml import ElementTree
import httpx

from .. import __version__
from .core import ProviderError, valid_link

_transport = httpx.HTTPTransport(trust_env=False, retries=0,
    limits=httpx.Limits(max_connections=24, max_keepalive_connections=8, keepalive_expiry=15))
atexit.register(_transport.close)


def hostname(host):
    if host in ('127.0.0.1', '::1'):
        return host
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        if len(host) > 253 or any(not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', part)
                                  for part in host.split('.')):
            raise ValueError('Enter a host name without a scheme, path or port.') from None
        return host.lower()


def origin(value):
    if not valid_link(value):
        raise ValueError('Use an HTTPS address without credentials.')
    parsed = urlsplit(value)
    if (parsed.path not in ('', '/') or parsed.query or parsed.fragment or '?' in value or '#' in value
            or parsed.netloc.endswith(':') or '%' in parsed.netloc):
        raise ValueError('Enter the HTTPS site address without a path, query or fragment.')
    hostname(parsed.hostname)
    return 'https://' + parsed.netloc.lower()


def basic(username, secret):
    if ':' in username:
        raise ProviderError('Use a username without a colon.')
    return {'Authorization':'Basic ' + base64.b64encode(f'{username}:{secret}'.encode()).decode('ascii')}


def bearer(token):
    if not re.fullmatch(r'[!-~]+', token):
        raise ProviderError('Enter a valid single-line provider token.')
    return {'Authorization':'Bearer ' + token}


def fetch(url, *, method='GET', headers=None, params=None, content=None, json_body=None,
          limit=5_000_000, statuses=(200,)):
    if not valid_link(url) or '#' in url:
        raise ProviderError('The provider returned an unexpected address.')
    request = httpx.Request(method, url, params=params, content=content, json=json_body, headers={
        'Accept':'application/json', 'Accept-Encoding':'identity',
        'User-Agent':f'Hitch/{__version__} (+https://withhitch.vercel.app/)', **(headers or {})},
        extensions={'timeout':httpx.Timeout(12, connect=6).as_dict()})
    end = time.monotonic() + 20
    response = _transport.handle_request(request)
    try:
        if response.status_code not in statuses:
            raise ProviderError({
                401:'Reconnect with a current provider credential.',
                403:'The provider denied access. Check the selected scope and permissions.',
                404:'The requested account or item was not found.',
                429:'Provider rate limit reached. Pause before trying again.',
            }.get(response.status_code, 'The provider returned HTTP ' + str(response.status_code) + '.'))
        if response.headers.get('Content-Encoding', 'identity') != 'identity':
            raise ProviderError('The provider returned an unexpected encoding.')
        raw = bytearray()
        for chunk in response.iter_raw():
            if len(raw) + len(chunk) > limit:
                raise ProviderError('Response too large. Choose a narrower source.')
            if time.monotonic() > end:
                raise ProviderError('The provider took too long to respond.')
            raw.extend(chunk)
        return bytes(raw), response.headers
    finally:
        response.close()


def api(url, **kwargs):
    return json.loads(fetch(url, **kwargs)[0])


def xml(url, **kwargs):
    raw, _ = fetch(url, **kwargs)
    return ElementTree.fromstring(raw, forbid_dtd=True)


class _PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.ignored = False

    def handle_starttag(self, tag, attrs):
        if tag in ('style', 'script'):
            self.ignored = True
        elif tag in ('br', 'li', 'p', 'div', 'tr', 'h1', 'h2', 'h3', 'jats:p'):
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag in ('style', 'script'):
            self.ignored = False

    def handle_data(self, data):
        if not self.ignored:
            self.parts.append(data)


def plain(markup):
    parser = _PlainText()
    parser.feed((markup or '')[:250_000])
    parser.close()
    return '\n'.join(' '.join(line.split()) for line in ''.join(parser.parts).splitlines() if line.strip())
