"""One implicit-TLS mailbox, stable UID bindings and an optional single-recipient reply."""
from contextlib import contextmanager
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import formatdate, make_msgid
import hashlib
import imaplib
import re
import smtplib
import ssl

from .core import Field, ProviderError, Source, fingerprint, identifier, password, record
from .net import hostname, plain

_MAX_MESSAGE = 256 * 1024
_IMAP_PORT = 993
_SMTP_PORT = 465
_UID = r'[1-9][0-9]{0,9}'
_NATIVE = rf'({_UID}):({_UID}):[a-f0-9]{{64}}'
_ADDRESS = r'[a-zA-Z0-9_+%-]+(?:\.[a-zA-Z0-9_+%-]+)*@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+'
_NO_REPLY = 'Cannot verify one original message, sender and reply destination.'


def _tls():
    return ssl.create_default_context()


class _Mailbox(imaplib.IMAP4_SSL):
    """Cap server literals even when a server ignores the requested partial."""
    received = 0

    def read(self, size):
        self.received += size
        if size > _MAX_MESSAGE or self.received > 15 * _MAX_MESSAGE:
            raise ProviderError('The mail server returned more data than requested.')
        return super().read(size)


def _ok(reply):
    status, values = reply
    if status != 'OK':
        raise ProviderError('The mail server declined the read. Check access to the selected folder.')
    return values


@contextmanager
def _open(settings):
    try:
        with _Mailbox(settings['host'], _IMAP_PORT, ssl_context=_tls(), timeout=10) as client:
            client.login(settings['username'], settings['password'])
            _ok(client.select(settings['folder'], readonly=True))
            epoch = identifier(client.response('UIDVALIDITY')[1][0].decode(), _UID)
            if epoch != settings.get('epoch', epoch):
                raise ProviderError('The server replaced this mailbox. Check the account and reconnect.')
            yield client, epoch
    except imaplib.IMAP4.error:
        raise ProviderError('Check IMAP access, the mailbox name and the dedicated app password.') from None


def _single(message, header):
    entries = message.get_all(header, [])
    if len(entries) != 1 or entries[0].defects or len(entries[0].addresses) != 1:
        return ''
    address = entries[0].addresses[0].addr_spec
    return address if re.fullmatch(_ADDRESS, address) and len(address) <= 254 else ''


def _mail(s, raw, native, truncated):
    message = BytesParser(policy=policy.default).parsebytes(raw)
    part = message.get_body(preferencelist=('plain','html'))
    text = ''
    if part:
        try:
            text = part.get_content()
        except (LookupError, UnicodeError):
            text = (part.get_payload(decode=True) or b'').decode('utf-8', 'replace')
        if part.get_content_type() == 'text/html':
            text = plain(text)
    subject = str(message.get('Subject', ''))
    sender = _single(message, 'From')
    row = record(native, subject, text, message.get('Date'), 'email',
                 sender=sender or str(message.get('From','')), partial=truncated)
    if not s.get('smtp_host') or truncated or message.defects:
        return row
    # Refuse multi-recipient reply headers, list and automated mail,
    # delegated senders and ambiguous account aliases. Never reply-all.
    recipient = _single(message, 'Reply-To') if 'Reply-To' in message else sender
    refs = message.get_all('Message-ID', [])
    addressed = [a.addr_spec.casefold() for key in ('To','Cc') for h in message.get_all(key, [])
                 if not h.defects for a in h.addresses]
    if (not sender or not recipient or recipient.casefold() == s['username'].casefold()
            or s['username'].casefold() not in addressed
            or 'Sender' in message and _single(message, 'Sender') != sender
            or 'List-Id' in message or 'List-Post' in message
            or str(message.get('Auto-Submitted','no')).lower() != 'no'
            or len(message.get_all('Subject', [])) != 1 or not 0 < len(subject) <= 290
            or not subject.isprintable() or len(refs) != 1 or refs[0].defects
            or not re.fullmatch(r'<[A-Za-z0-9_+%=-][A-Za-z0-9._+%=-]{0,200}@[A-Za-z0-9.-]{1,200}>', str(refs[0]))):
        return row
    row.update(reply_to=recipient, _message_id=str(refs[0]), _mailbox=s['username'])
    return row


def _fetch(s, client, epoch, uids):
    if not uids:
        return []
    data = _ok(client.uid('FETCH', ','.join(uids), f'(UID RFC822.SIZE BODY.PEEK[]<0.{_MAX_MESSAGE}>)'))
    found = {}
    for i, entry in enumerate(data):
        if not isinstance(entry, tuple):
            continue
        head, raw = entry
        # IMAP servers can return the UID before or after the literal.
        tail = data[i+1] if i+1 < len(data) and isinstance(data[i+1], bytes) else b''
        header = head + b' ' + tail
        ids = re.findall(rb'\bUID ([0-9]+)\b', header)
        sizes = re.findall(rb'\bRFC822\.SIZE ([0-9]+)\b', header)
        if len(ids) != 1 or len(sizes) != 1 or not re.search(rb'BODY\[\](?:<0>)? \{[0-9]+\}$', head):
            raise ProviderError('The server did not return an exact message identifier.')
        uid, size = ids[0].decode(), int(sizes[0])
        if uid not in uids or uid in found or len(raw) != min(size, _MAX_MESSAGE):
            raise ProviderError('The mail server returned an unexpected message.')
        native = epoch + ':' + uid + ':' + hashlib.sha256(raw).hexdigest()
        found[uid] = _mail(s, raw, native, size > len(raw))
    return [found[uid] for uid in uids if uid in found]


class IMAP(Source):
    id = 'imap'
    name = 'IMAP mail'
    category = 'Mail and calendar'
    auth_label = 'App password'
    guide = ('Read one mailbox over verified TLS on port 993. Use a dedicated provider app password. '
             'Hitch leaves messages unread and ignores attachments.')
    fields = (Field('host','IMAP host', placeholder='imap.example.org', limit=253),
              Field('username','Email address', 'email', limit=254),
              password('IMAP app password', key='password'),
              Field('folder','Mailbox', default='INBOX', limit=40, hint='Use an ASCII mailbox name without spaces.'))

    def prepare(self, settings, store):
        settings['host'] = hostname(settings['host'])
        if not re.fullmatch(_ADDRESS, settings['username']):
            raise ValueError('Use one email address as the account login.')
        if not re.fullmatch('[A-Za-z0-9._/-]+', settings['folder']):
            raise ValueError('Use an ASCII mailbox name without spaces or wildcards.')
        if not settings['password'].isascii():
            raise ValueError('Use an ASCII app password for IMAP.')
        return settings

    def identity(self, settings):
        with _open(settings) as (_, epoch):
            settings['epoch'] = epoch
        return f'{settings["username"]} · {settings["folder"]} · {fingerprint(settings["host"])[:12]}'

    def search(self, settings, q, cursor):
        if not q.isprintable():
            raise ProviderError('Use a single-line IMAP search phrase.')
        with _open(settings) as (client, epoch):
            criteria = ['UID', '1:' + identifier(cursor, _UID)] if cursor else []
            if not q:
                criteria.append('ALL')
            elif q.isascii():
                criteria += ['TEXT', '"' + q.replace('\\','\\\\').replace('"','\\"') + '"']
            else:
                # IMAP rev1 non-ASCII strings use a synchronizing literal.
                client.literal = q.encode('utf-8')
                criteria = ['CHARSET', 'UTF-8', *criteria, 'TEXT']
            data = _ok(client.uid('SEARCH', *criteria))
            uids = [identifier(uid.decode(), _UID) for uid in (data[0] or b'').split()]
            uids.sort(key=int, reverse=True)
            batch = _fetch(settings, client, epoch, uids[:15])
            return batch, uids[15] if len(uids) > 15 else None

    def read(self, settings, native):
        epoch, uid, _ = identifier(native, _NATIVE).split(':')
        with _open(settings) as (client, active):
            if epoch != active:
                raise ProviderError('Select a message in the current mailbox.')
            records = _fetch(settings, client, epoch, [uid])
        if not records or records[0]['native_id'] != native:
            raise ProviderError('The selected message has changed or was removed. Search again.')
        return records[0]


@contextmanager
def _smtp(settings):
    try:
        with smtplib.SMTP_SSL(settings['smtp_host'], _SMTP_PORT, local_hostname='[127.0.0.1]',
                             timeout=10, context=_tls()) as server:
            server.login(settings['username'], settings['smtp_password'])
            yield server
    except smtplib.SMTPException:
        raise ProviderError('Check the SMTP submission service, login and sender permissions.') from None


class IMAPReply(IMAP):
    id = 'imap_smtp'
    name = 'IMAP with SMTP replies'
    supports_write = True
    guide = ('Use one email login for IMAP on port 993 and SMTP on 465 with verified TLS. '
             'Hitch checks both logins without sending. A separate reply grant lets apps submit one-recipient '
             'replies for your review. Choose IMAP mail for read-only access.')
    fields = (*IMAP.fields, Field('smtp_host', 'SMTP host', placeholder='smtp.example.org', limit=253),
              password('SMTP app password', key='smtp_password',
                       hint='Use a dedicated provider app password for this same email address.'))

    def prepare(self, settings, store):
        settings['smtp_host'] = hostname(settings['smtp_host'])
        if not settings['smtp_password'].isascii():
            raise ValueError('Use an ASCII app password for SMTP.')
        return super().prepare(settings, store)

    def identity(self, settings):
        identity = super().identity(settings)
        with _smtp(settings):
            pass
        return identity

    def action(self, settings, native, action, body, *, verified=None):
        # The broker re-reads the message after trusted approval. Require
        # that exact read, including its withheld Message-ID and mailbox.
        if (action != 'reply' or not isinstance(verified, dict) or verified.get('native_id') != native
                or verified.get('_mailbox') != settings['username'] or not verified.get('_message_id')
                or not re.fullmatch(_ADDRESS, verified.get('reply_to', ''))
                or identifier(native, _NATIVE).split(':')[0] != settings['epoch']):
            raise ProviderError(_NO_REPLY)
        if (not isinstance(body, str) or not body.strip() or len(body) > 20000
                or any(not ch.isprintable() and ch not in '\t\n' for ch in body.replace('\r\n', '\n'))):
            raise ProviderError('Write a plain text reply without hidden control characters.')
        sender, target = settings['username'], verified['reply_to']
        title = verified['title']
        msg = EmailMessage(policy=policy.SMTP)
        msg['From'] = sender
        msg['To'] = target
        msg['Subject'] = title if title.lower().startswith('re:') else 'Re: ' + title
        msg['Message-ID'] = make_msgid(domain=sender.split('@')[1])
        msg['In-Reply-To'] = msg['References'] = verified['_message_id']
        msg['Date'] = formatdate(localtime=False)
        msg.set_content(body, cte='quoted-printable')
        with _smtp(settings) as server:
            server.send_message(msg, from_addr=sender, to_addrs=[target])
