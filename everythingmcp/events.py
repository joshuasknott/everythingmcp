"""Owner-created local event inboxes.

A sender has exactly one capability, to submit a signed message to its inbox.
Receiving a message never executes a command, starts a task or opens a URL.
Event text is untrusted input and can only be read under the applicable grant.
"""
from datetime import datetime, timezone
import hashlib
import hmac
import json
import re
import secrets
import time
from urllib.parse import urlsplit

from cryptography.fernet import InvalidToken
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from . import client_files, registry
from .provider import ProviderError, item

PROVIDER = 'webhook_inbox'
_LIMIT = 250
_SKEW = 300
_SIZE = 32768
_ID = re.compile(r'[a-zA-Z0-9_-]{24}')
_RETENTION = (1, 24, 168, 720)
_FORWARD_HEADERS = ('origin', 'authorization', 'forwarded', 'x-forwarded-for', 'x-forwarded-host',
                    'x-forwarded-proto', 'x-real-ip', 'via', 'content-encoding')


def definition():
    return {'id':PROVIDER, 'name':'Event inbox'}


def _enabled(store):
    return store.local_extensions and not store.demo and store.team_policy is None


def _local(runtime):
    return (runtime.enabled and _enabled(runtime.store)
            and re.fullmatch(r'http://127\.0\.0\.1:[1-9][0-9]{0,4}', runtime.origin))


def purge(db):
    return db.execute('DELETE FROM hitch_events WHERE expires<=unixepoch()').rowcount


def summary(store):
    if not _enabled(store):
        return None
    with store.db() as db:
        row = db.execute("""SELECT count(*) AS count, COALESCE(SUM(pending),0) AS pending
                            FROM hitch_events WHERE payload IS NOT NULL AND expires>unixepoch()""").fetchone()
        return {'count':row['count'], 'pending':row['pending']}


def _sign(key, account, stamp, body):
    data = f'POST\n/events/{account}\n{stamp}\n'.encode('ascii') + body
    return 'v1=' + hmac.new(key.encode('ascii'), data, hashlib.sha256).hexdigest()


def _open(store, row):
    try:
        config = json.loads(store.crypto.decrypt(row['secret']))
        if not isinstance(config, dict) or config.get('access_token') != row['id']:
            raise ValueError()
        return config
    except (InvalidToken, TypeError, ValueError):
        raise ProviderError('Cannot read this event inbox. Check your installation key.') from None


def _row(db, account):
    if not isinstance(account, str) or not _ID.fullmatch(account):
        return None
    return db.execute("""SELECT id,identity,label,secret FROM accounts
                         WHERE id=? AND provider=? AND mode='live'""", (account, PROVIDER)).fetchone()


def _text(value, limit, *, multiline=False):
    if (not isinstance(value, str) or not 1 <= len(value) <= limit or not value.strip()
            or any(not c.isprintable() and not (multiline and c in '\n\r\t') for c in value)):
        raise ValueError('Check the event text.')
    return value.strip()


def _message(body, admin, key):
    record = client_files.parse(body.decode('utf-8'))[0]
    if (set(record) - {'id','title','body','source','url'}
            or not isinstance(record.get('id'), str)
            or not re.fullmatch(r'[a-zA-Z0-9._:-]{1,128}', record['id'])):
        raise ValueError()
    message = dict(title=_text(record.get('title'), 240), body=_text(record.get('body'), 16000, multiline=True))
    if 'source' in record:
        message['source'] = _text(record['source'], 100)
    if 'url' in record:
        value = _text(record['url'], 2048)
        url = urlsplit(value)
        if (url.scheme != 'https' or not url.hostname or url.port == 0 or url.username is not None
                or url.password is not None or not re.fullmatch(r'[!-~]+', value)
                or any(c in value for c in '\\?#')):
            raise ValueError()
        message['url'] = value
    for value in (record['id'], *message.values()):
        if (admin and admin in value) or any(token in value for token in (key, 'hevt_', 'emcp_', 'hbridge_')):
            raise ValueError()
    return record['id'], message


def _receive(store, admin, account, stamp, signature, body):
    # Verify while holding the same transaction as rotation and revocation.
    # A retired sender cannot win a race and enqueue after the owner stops it.
    with store.db() as db:
        db.execute('BEGIN IMMEDIATE')
        now = int(time.time())
        row = _row(db, account)
        config = _open(store, row) if row else {}
        key = config.get('signing_key')
        if (not key or abs(now - int(stamp)) > _SKEW
                or not hmac.compare_digest(signature, _sign(key, account, stamp, body))):
            return JSONResponse({'error':'Signature unavailable or expired.'}, 401)
        try:
            external, message = _message(body, admin, key)
        except (TypeError, ValueError, RecursionError, OverflowError):
            return JSONResponse({'error':'Check event fields and size.'}, 400)
        purge(db)
        dedupe = hmac.new(config['dedupe_key'].encode('ascii'), external.encode('ascii'), hashlib.sha256).hexdigest()
        if db.execute('SELECT 1 FROM hitch_events WHERE account=? AND dedupe=?', (account, dedupe)).fetchone():
            return JSONResponse({'accepted':True, 'duplicate':True}, 202)
        count, active = db.execute('SELECT count(*),count(payload) FROM hitch_events WHERE account=?',
                                   (account,)).fetchone()
        if active >= _LIMIT or count >= 2 * _LIMIT:
            return JSONResponse({'error':'Inbox at capacity. Clear saved events or retry later.'}, 429)
        match = config['match'].casefold()
        pending = int(config['review'] and (not match or match in
                      (message['title'] + '\n' + message['body']).casefold()))
        event = registry.key()
        encrypted = registry.seal(store, 'event:' + account + ':' + event, message)
        db.execute("""INSERT INTO hitch_events(account,id,dedupe,created,expires,pending,payload)
                      VALUES(?,?,?,?,?,?,?)""",
                   (account, event, dedupe, now, now + config['hours'] * 3600, pending, encrypted))
    return JSONResponse({'accepted':True, 'duplicate':False}, 202)


def receiver(runtime, admin):
    """POST endpoint separate from the owner, app and OAuth routes."""
    async def receive(request):
        if not _local(runtime) or not request.client or request.client.host != '127.0.0.1':
            return JSONResponse({'error':'Unavailable'}, 404)
        account = request.path_params['inbox']
        if (not _ID.fullmatch(account) or request.scope.get('raw_path') != ('/events/' + account).encode()
                or request.url.query or any(name in request.headers for name in _FORWARD_HEADERS)):
            return JSONResponse({'error':'Only direct local senders are accepted.'}, 403)
        if (len(request.headers.getlist('content-type')) != 1 or
                request.headers['content-type'].partition(';')[0].strip().lower() != 'application/json'):
            return JSONResponse({'error':'Use application/json.'}, 415)
        stamps = request.headers.getlist('x-hitch-timestamp')
        signatures = request.headers.getlist('x-hitch-signature')
        if (len(stamps) != 1 or not re.fullmatch('[0-9]{10}', stamps[0])
                or len(signatures) != 1 or not re.fullmatch('v1=[0-9a-f]{64}', signatures[0])):
            return JSONResponse({'error':'Signature unavailable or expired.'}, 401)
        body = await request.body()
        if len(body) > _SIZE:
            return JSONResponse({'error':'Use a JSON body of at most 32 KiB.'}, 413)
        return await run_in_threadpool(_receive, runtime.store, admin, account, stamps[0], signatures[0], body)
    return receive


def _unseal(store, row):
    try:
        return registry.open_data(store, 'event:' + row['account'] + ':' + row['id'], row['payload'])
    except (InvalidToken, TypeError, ValueError):
        raise ProviderError('This event can no longer be read.') from None


def _event(row, value):
    received = datetime.fromtimestamp(row['created'], timezone.utc).isoformat()
    fields = dict(sender=value.get('source', 'Local sender'), _snippet=value['body'][:220],
                  untrusted=True)
    if 'url' in value:
        fields['url'] = value['url']
    return item(row['id'], value['title'], value['body'], received, 'event', **fields)


class Account:
    """Use the same account binding, grant, cursor and projection as other providers."""
    def __init__(self, store):
        self.store = store

    def _account(self, db, account):
        row = _row(db, account) if _enabled(self.store) else None
        if not row:
            raise ProviderError('Event inbox unavailable.')
        return row

    def identity(self, account):
        with self.store.db() as db:
            return self._account(db, account)['identity']

    def search(self, account, query, cursor=None):
        if cursor is not None and (type(cursor) is not int or not 0 < cursor < 2**63):
            raise ProviderError('Invalid event cursor.')
        with self.store.db() as db:
            self._account(db, account)
            results = []
            query = query.casefold()
            for row in db.execute("""SELECT * FROM hitch_events WHERE account=?
                    AND payload IS NOT NULL AND expires>unixepoch() AND seq<? ORDER BY seq DESC""",
                    (account, cursor or (2**63 - 1))):
                value = _unseal(self.store, row)
                if query and not any(query in value.get(k,'').casefold() for k in ('title','body','source')):
                    continue
                results.append(_event(row, value))
                if len(results) == 20:
                    return results, row['seq']
        return results, None

    def read(self, account, native):
        if not isinstance(native, str) or not _ID.fullmatch(native):
            raise ProviderError('Event unavailable or expired.')
        with self.store.db() as db:
            self._account(db, account)
            row = db.execute("""SELECT * FROM hitch_events WHERE account=? AND id=?
                                AND payload IS NOT NULL AND expires>unixepoch()""", (account, native)).fetchone()
            if not row:
                raise ProviderError('Event unavailable or expired.')
            return _event(row, _unseal(self.store, row))


def _options(data):
    hours = data.get('hours', 24)
    review = data.get('review', False)
    match = data.get('match', '')
    if type(hours) is not int or hours not in _RETENTION or type(review) is not bool:
        raise ValueError('Choose a retention period and review preference.')
    if not isinstance(match, str) or len(match) > 100 or not match.isprintable() or (match and not review):
        raise ValueError('Use a short review phrase or leave it blank.')
    return dict(hours=hours, review=review, match=match.strip())


def _create(store, data):
    label = registry.check_label(data.get('label'))
    account = registry.key()
    signing = 'hevt_' + secrets.token_urlsafe(32)
    config = dict(access_token=account, signing_key=signing, dedupe_key=secrets.token_urlsafe(32),
                  **_options(data))
    blob = store.crypto.encrypt(registry.encode(config).encode())
    with store.db() as db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute('SELECT count(*) FROM accounts WHERE provider=?', (PROVIDER,)).fetchone()[0] >= 32:
            raise ValueError('Remove an unused event inbox before creating another.')
        db.execute("""INSERT INTO accounts(id,provider,label,identity,mode,capabilities,secret)
                      VALUES(?,?,?,?, 'live', ?,?)""", (account, PROVIDER, label, 'Local inbox · ' + account[:10],
                                                       '["search","read"]', blob))
        db.execute("""INSERT INTO audit(grant_id,account_id,event,outcome)
                      VALUES('owner',?, 'event_inbox','created')""", (account,))
    return {'id':account, 'key':signing}


def _list(runtime):
    store = runtime.store
    with store.db() as db:
        rows = db.execute("""SELECT a.id,a.label,a.secret,COUNT(e.id) AS count,COALESCE(SUM(e.pending),0) AS pending,
                                MAX(e.created) AS latest FROM accounts a
                             LEFT JOIN hitch_events e ON e.account=a.id AND e.expires>unixepoch() AND e.payload IS NOT NULL
                             WHERE a.provider=? AND a.mode='live' GROUP BY a.id ORDER BY a.label""", (PROVIDER,))
        items = []
        for row in rows:
            config = _open(store, row)
            items.append(dict(id=row['id'], label=row['label'], count=row['count'], pending=row['pending'],
                              latest=row['latest'], receiving=bool(config['signing_key']),
                              hours=config['hours'], review=config['review'], match=config['match'],
                              url=runtime.origin + '/events/' + row['id']))
        return {'inboxes':items}


def _recent(store, account, before, flagged):
    if before is not None and (type(before) is not int or not 0 < before < 2**63):
        raise ValueError('Choose an event page.')
    if type(flagged) is not bool:
        raise ValueError('Choose an event filter.')
    with store.db() as db:
        if not _row(db, account):
            raise ValueError('Choose an available event inbox.')
        rows = db.execute("""SELECT * FROM hitch_events WHERE account=? AND payload IS NOT NULL
                              AND expires>unixepoch() AND seq<? AND pending>=? ORDER BY seq DESC LIMIT 21""",
                          (account, before or (2**63 - 1), int(flagged))).fetchall()
        entries = []
        for row in rows[:20]:
            value = _unseal(store, row)
            entries.append(dict(id=row['id'], created=row['created'], expires=row['expires'],
                                pending=bool(row['pending']), title=value['title'], source=value.get('source','')))
        return {'entries':entries, 'next':rows[19]['seq'] if len(rows) > 20 else None}


def manage(runtime, data, admin):
    if not _local(runtime) or data.get('confirm') is not True:
        raise ValueError('Confirm this action on the local installation.')
    store = runtime.store
    action = data.get('action')
    if action == 'create':
        return _create(store, data)
    if action == 'list':
        return _list(runtime)
    account = data.get('id')
    if action == 'recent':
        return _recent(store, account, data.get('before'), data.get('flagged', False))
    if action == 'read':
        value = Account(store).read(account, data.get('event'))
        return {k:v for k,v in value.items() if not k.startswith('_')}
    if action == 'disconnect':
        with store.db() as db:
            if not _row(db, account):
                raise ValueError('Choose an available event inbox.')
        return store.disconnect(account)
    with store.db() as db:
        db.execute('BEGIN IMMEDIATE')
        row = _row(db, account)
        if not row:
            raise ValueError('Choose an available event inbox.')
        config = _open(store, row)
        result = {'ok':True}
        if action == 'reviewed':
            event = data.get('event')
            if not isinstance(event, str) or not db.execute("""UPDATE hitch_events SET pending=0
                    WHERE account=? AND id=? AND expires>unixepoch() AND payload IS NOT NULL""",
                    (account,event)).rowcount:
                raise ValueError('This event expired or was removed.')
        elif action == 'clear':
            # Erase private content now. Keep a digest long enough that even
            # a future-skewed, already accepted signed request cannot replay.
            db.execute("""UPDATE hitch_events SET payload=NULL,pending=0,expires=MIN(expires, created+?)
                          WHERE account=?""", (2*_SKEW+1, account))
            purge(db)
        elif action in ('rotate','stop','settings'):
            if action == 'settings':
                config.update(_options(data))
                db.execute('UPDATE hitch_events SET expires=MIN(expires,created+?) WHERE account=?',
                           (config['hours'] * 3600, account))
                purge(db)
            else:
                config['signing_key'] = 'hevt_' + secrets.token_urlsafe(32) if action == 'rotate' else None
                if config['signing_key']:
                    result['key'] = config['signing_key']
            blob = store.crypto.encrypt(registry.encode(config).encode())
            db.execute('UPDATE accounts SET secret=? WHERE id=?', (blob, account))
        else:
            raise ValueError('Choose an event inbox action.')
        db.execute("""INSERT INTO audit(grant_id,account_id,event,outcome)
                      VALUES('owner',?, 'event_inbox',?)""", (account, action))
        return result
