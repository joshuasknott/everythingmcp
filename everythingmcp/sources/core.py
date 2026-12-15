"""Explicit owner settings and read-only calls for local, private account sources."""
from dataclasses import asdict, dataclass
import hashlib
import hmac
import json
import re
from typing import ClassVar
from urllib.parse import urlsplit

from ..provider import ProviderError, item


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    type: str = 'text'
    hint: str = ''
    placeholder: str = ''
    default: str = ''
    required: bool = True
    options: tuple[str, ...] = ()
    limit: int = 512

    def parse(self, value, admin):
        if not isinstance(value, str) or not value.isprintable() or len(value) > self.limit:
            raise ValueError(f'Check {self.label}. Use a single line up to {self.limit} characters.')
        if self.type != 'password':
            value = value.strip()
        if not value:
            if self.required:
                raise ValueError(f'Enter {self.label}.')
            return ''
        if (not value.strip() or value.strip().startswith(('emcp_', 'hitch_', 'hbridge_'))
                or admin and hmac.compare_digest(value.strip().encode(), admin.encode())):
            raise ValueError('Use a separate credential for the provider.')
        if self.options and value not in self.options:
            raise ValueError(f'Choose a listed value for {self.label}.')
        if self.type == 'number' and not re.fullmatch('[0-9]+', value):
            raise ValueError(f'Enter a whole number for {self.label}.')
        return value


def password(label='Access token', *, key='token', hint='', required=True):
    return Field(key, label, 'password', hint=hint, required=required, limit=8192)


def fingerprint(*parts):
    # Keep absolute paths, host names and private account settings out of
    # account lists while distinguishing different roots on the same host.
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:20]


def identifier(value, pattern=r'[A-Za-z0-9_-]{1,256}'):
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ProviderError('Invalid item identifier for this account.')
    return value


def valid_link(url):
    if not isinstance(url, str) or len(url) > 2048 or not url.isprintable() or '\\' in url:
        return ''
    try:
        parsed = urlsplit(url)
        if parsed.scheme == 'https' and parsed.hostname and parsed.username is None and parsed.port != 0:
            return url
    except ValueError:
        pass
    return ''


def record(native, title, text='', date='', kind='document', *, sender='', url='', partial=False):
    native = str(native)
    if not native or len(native) > 2048 or not native.isprintable():
        raise ProviderError('The provider returned an unsupported identifier.')
    body = str(text or '').replace('\x00', '')
    result = item(native, str(title or '(Untitled)')[:300], body[:100_000], str(date or '')[:128], kind,
                  _snippet=' '.join(body[:1000].split())[:220])
    if sender:
        result['sender'] = str(sender)[:300]
    if link := valid_link(url):
        result['url'] = link
    if partial or len(body) > 100_000:
        result['partial'] = True
    return result


def matches(row, q):
    return q.casefold() in '\n'.join(row.get(k, '') for k in ('title', 'summary', 'sender')).casefold()


class Source:
    """Implement identity, search and read. Each call receives one account's settings."""
    fields: ClassVar[tuple[Field, ...]] = ()
    auth_label = 'Access token'
    supports_write = False

    def prepare(self, settings, store):
        """Normalize and bind the scope before verifying it and saving it encrypted."""
        return settings

    def definition(self):
        return dict(id=self.id, name=self.name, category=self.category, guide=self.guide,
                    auth_label=self.auth_label, manual_only=True, configured=True, source_account=True,
                    supports_write=self.supports_write, fields=[asdict(field) for field in self.fields])


class Account:
    """Keep private settings out of metadata. Driver and server errors stay local."""
    def __init__(self, source):
        self.source = source

    def authorize(self, settings, admin, store, *, label=''):
        if not isinstance(settings, dict) or set(settings) - {f.key for f in self.source.fields}:
            raise ValueError('Unexpected account settings. Check the selected connector.')
        values = {f.key: f.parse(settings.get(f.key, f.default), admin) for f in self.source.fields}
        for field in self.source.fields:
            if field.type == 'password' and (secret := values[field.key].strip()):
                if label.strip() == secret or len(secret) >= 8 and secret in label:
                    raise ValueError('Keep credentials out of the account label.')
        settings = self.source.prepare(values, store)
        credential = dict(source=self.source.id, settings=settings)
        return self.identity(credential), credential

    def _call(self, credential, method, *args, **kwargs):
        if (not isinstance(credential, dict) or credential.get('source') != self.source.id
                or not isinstance(credential.get('settings'), dict)):
            raise ProviderError('Reconnect this account from local Hitch settings.')
        settings = credential['settings']
        try:
            result = getattr(self.source, method)(settings, *args, **kwargs)
            if method == 'identity' and (not isinstance(result, str) or not result
                                         or len(result) > 320 or not result.isprintable()):
                raise ProviderError('Unable to confirm the selected account.')
            # Do not return verbatim runs of reflected secret material.
            payload = json.dumps(result, ensure_ascii=False, allow_nan=False)
            payload.encode()
            for field in self.source.fields:
                secret = settings.get(field.key, '')
                if field.type == 'password' and len(secret) >= 8 and json.dumps(
                        secret, ensure_ascii=False)[1:-1] in payload:
                    raise ProviderError('The source returned private credentials. Result withheld.')
            return result
        except ProviderError:
            raise
        except (TimeoutError, ConnectionError):
            raise ProviderError('The account did not respond in time. Check the connection.') from None
        except Exception:
            raise ProviderError('Check the account settings, read permissions and source availability.') from None

    def identity(self, credential):
        return self._call(credential, 'identity')

    def search(self, credential, q, cursor):
        if not isinstance(q, str) or len(q) > 1000 or '\x00' in q:
            raise ProviderError('Use up to 1,000 searchable characters.')
        return self._call(credential, 'search', q, cursor)

    def read(self, credential, native):
        if not isinstance(native, str) or not native or len(native) > 2048 or not native.isprintable():
            raise ProviderError('Choose an exact item from this account.')
        result = self._call(credential, 'read', native)
        if result['native_id'] != native:
            raise ProviderError('The selected item changed or no longer belongs to this account.')
        return result

    def action(self, credential, *args, **kwargs):
        if not self.source.supports_write:
            raise ProviderError('This account is read-only.')
        return self._call(credential, 'action', *args, **kwargs)
