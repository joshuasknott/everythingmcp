"""Field, cursor and output limits shared by read-only service adapters."""
import re
from urllib.parse import urlsplit

from ..provider import item, ProviderError

TEXT_LIMIT = 100_000


class ExactRead:
    """Require the provider's returned resource to match the requested ID."""
    def read(self, token, native):
        try:
            row = self._read(token, native)
        except (KeyError, AttributeError, IndexError, TypeError, ValueError):
            raise ProviderError('The provider returned an incomplete item. Search again.') from None
        if row.get('native_id') != native:
            raise ProviderError('The selected item changed or no longer belongs to this account. Search again.')
        return row


def checked(value, pattern=r'[a-zA-Z0-9_=-]+'):
    if not isinstance(value, str) or len(value) > 1024 or not re.fullmatch(pattern, value):
        raise ProviderError('Invalid item for this service')
    return value


def fields(*values):
    return '\n'.join(str(value) for value in values if value)


def match(items, needle):
    return [entry for entry in items if needle.casefold() in fields(
        entry['title'], entry['summary'], entry['date'], entry.get('sender')).casefold()]


def record(native, title, text, date, kind, *, link='', sender='', partial=False):
    if link:
        try:
            target = urlsplit(link)
            if (target.scheme != 'https' or target.username is not None or not target.hostname
                    or not link.isprintable() or '\\' in link or len(link) > 2048):
                link = ''
        except (ValueError, TypeError):
            link = ''
    text = text or ''
    row = item(native, (title or '')[:512], text[:TEXT_LIMIT], date, kind,
               sender=(sender or '')[:512], url=link or '', _snippet=text[:220])
    if partial or len(text) > TEXT_LIMIT:
        row['truncated'] = True
    return row
