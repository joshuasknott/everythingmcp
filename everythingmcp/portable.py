"""Owner-only passphrase-encrypted transfer, isolated from backup/restore.

A package carries setup instructions, never a database or authority. Opening
it returns a summary. Staging re-encrypts only selected entries with this
installation's key. Activation requires an independent, per-entry decision.
"""
import base64
from collections import OrderedDict
import json
import secrets
import threading
import time

from cryptography.exceptions import InvalidTag, UnsupportedAlgorithm
from cryptography.fernet import InvalidToken
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

from . import client_files, portable_items as items, registry


_PREFIX = 'HITCH-SETUP-1.'
_MAX_FILE = 900_000  # ASCII, inside the bounded 1 MB owner request
_MAX_ROWS = 256
_KDF = threading.BoundedSemaphore(1)
_CACHE = threading.Lock()
_RESTORE = threading.Lock()


def _passphrase(text, admin):
    if (not isinstance(text, str) or not 16 <= len(text.strip()) <= 256 or len(set(text)) < 8
            or not text.isprintable() or admin in text or text.startswith(('emcp_', 'hbridge_', 'hitch_'))):
        raise ValueError('Use a new passphrase of 16–256 characters with at least eight distinct characters.')
    return text.encode('utf-8')


def _cipher(passphrase, salt):
    # Fixed RFC 9106 second recommended option. Never accept cost parameters
    # from an untrusted file, and bound simultaneous KDF allocations.
    if not _KDF.acquire(timeout=3):
        raise ValueError('Another transfer is running. Wait a moment and try again.')
    try:
        key = Argon2id(salt=salt, length=32, iterations=3, lanes=4, memory_cost=65536).derive(passphrase)
        return AESGCM(key)
    except UnsupportedAlgorithm:
        raise ValueError('This build does not support encrypted transfer. Update Hitch and try again.') from None
    finally:
        _KDF.release()


def _encrypt(entries, passphrase):
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    plain = registry.encode({'entries':entries}).encode('utf-8')
    if len(plain) > 670000:
        raise ValueError('Choose fewer connections. This setup is too large for one package.')
    ciphertext = _cipher(passphrase, salt).encrypt(nonce, plain, _PREFIX.encode())
    return _PREFIX + base64.b64encode(salt + nonce + ciphertext).decode('ascii')


def _decrypt(content, passphrase, admin):
    if not isinstance(content, str) or not content.startswith(_PREFIX) or len(content) > _MAX_FILE:
        raise ValueError('Choose a Hitch setup package up to 900 KB.')
    try:
        encoded = content[len(_PREFIX):]
        data = base64.b64decode(encoded, validate=True)
        if len(data) <= 44 or base64.b64encode(data).decode('ascii') != encoded:
            raise ValueError()
        plain = _cipher(passphrase, data[:16]).decrypt(data[16:28], data[28:], _PREFIX.encode())
        document = client_files.parse(plain.decode('utf-8'))[0]
        entries = document['entries']
        if (set(document) != {'entries'} or not isinstance(entries, list)
                or not 1 <= len(entries) <= _MAX_ROWS):
            raise ValueError()
        for entry in entries:
            items.validate(entry, admin)
        return entries
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError, InvalidTag):
        # Never echo parsing context, raw file contents or supplied values.
        raise ValueError('Could not open this package. Check the passphrase, file and supported settings.') from None


def _inventory(store):
    with store.db() as db:
        db.execute('BEGIN')
        current = [items.summary(entry, key) for key, entry in items.collect(store, db)]
        staged = []
        for row in db.execute('SELECT id,payload FROM hitch_portable ORDER BY rowid DESC'):
            entry = registry.open_data(store, 'portable:' + row['id'], row['payload'])
            staged.append(items.summary(entry, row['id']))
    return {'available':current, 'staged':staged}


def _choose(entries, selected):
    if not isinstance(selected, list) or not 1 <= len(selected) <= _MAX_ROWS:
        raise ValueError('Select one or more connections to transfer.')
    result = []
    used = set()
    for choice in selected:
        if (not isinstance(choice, dict) or choice.keys() - {'id','credentials','launch'}
                or not isinstance(choice.get('id'), str) or choice['id'] not in entries or choice['id'] in used
                or any(type(choice.get(k, False)) is not bool for k in ('credentials', 'launch'))):
            raise ValueError('The selection changed. Review your entries and try again.')
        used.add(choice['id'])
        result.append(items.project(entries[choice['id']], credentials=choice.get('credentials', False),
                                    launch=choice.get('launch', False)))
    return result


def _export(store, selected, passphrase, admin):
    with store.db() as db:
        db.execute('BEGIN')
        entries = _choose(dict(items.collect(store, db)), selected)
    for entry in entries:
        try:
            items.validate(entry, admin)
        except (KeyError, ValueError, TypeError, RecursionError):
            raise ValueError('A selected connection cannot be transferred. Check its settings or try a smaller selection.') from None
    return dict(content=_encrypt(entries, passphrase), count=len(entries))


def _preview(runtime, data, admin):
    entries = _decrypt(data.get('content'), _passphrase(data.get('passphrase'), admin), admin)
    key = registry.key()
    options = {registry.key():entry for entry in entries}
    sealed = registry.seal(runtime.store, 'review:' + key, options)
    # Keep only a short-lived encrypted selection on the local service. No
    # passphrase, key or decrypted settings survive in the browser or cache.
    with _CACHE:
        if not hasattr(runtime, '_portable_previews'):
            runtime._portable_previews = OrderedDict()
        cache = runtime._portable_previews
        now = time.monotonic()
        while cache and (len(cache) >= 4 or next(iter(cache.values()))[0] <= now):
            cache.popitem(last=False)
        cache[key] = (now + 600, sealed)
    return {'review':key, 'entries':[items.summary(entry, identity) for identity, entry in options.items()]}


def _stage(runtime, data):
    key = data.get('review')
    with _CACHE:
        cache = getattr(runtime, '_portable_previews', {})
        entry = cache.get(key) if isinstance(key, str) else None
        if not entry or entry[0] <= time.monotonic():
            raise ValueError('This review expired. Open the encrypted package again.')
        store = runtime.store
        options = registry.open_data(store, 'review:' + key, entry[1])
        chosen = _choose(options, data.get('selected'))
        with store.db() as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT count(*) FROM hitch_portable').fetchone()[0] + len(chosen) > _MAX_ROWS:
                raise ValueError('Remove unused staged entries or choose fewer connections.')
            for item in chosen:
                identity = registry.key()
                payload = registry.seal(store, 'portable:' + identity, item)
                db.execute('INSERT INTO hitch_portable VALUES (?,?)', (identity, payload))
            db.execute("INSERT INTO audit(grant_id,event,outcome) VALUES('owner','portable','staged')")
        del cache[key]
    return {'count':len(chosen)}


def _read(store, identity):
    with store.db() as db:
        row = db.execute('SELECT payload FROM hitch_portable WHERE id=?', (identity,)).fetchone()
    if not row:
        raise ValueError('This imported entry was removed. Refresh and try again.')
    return registry.open_data(store, 'portable:' + identity, row[0])


def manage(runtime, data, admin):
    store = runtime.store
    if (not runtime.enabled or not store.local_extensions or store.demo or store.team_policy is not None
            or data.get('confirm') is not True):
        raise ValueError('Confirm this transfer on a local live Hitch installation.')
    action = data.get('action')
    try:
        if action == 'inventory':
            return _inventory(store)
        if action == 'export':
            return _export(store, data.get('selected'), _passphrase(data.get('passphrase'), admin), admin)
        if action == 'preview':
            return _preview(runtime, data, admin)
        if action == 'stage':
            return _stage(runtime, data)
        if action == 'discard':
            with _CACHE:
                getattr(runtime, '_portable_previews', {}).pop(data.get('review'), None)
            return {'ok':True}
        identity = data.get('id')
        if not isinstance(identity, str):
            raise ValueError('Choose an imported entry to review.')
        if action == 'inspect':
            return items.details(_read(store, identity), identity)
        if action in ('restore', 'remove'):
            # Provider checks and named-app registration use separate store
            # transactions. Two open windows cannot consume one entry twice.
            if not _RESTORE.acquire(blocking=False):
                raise ValueError('Another setup is being saved. Wait a moment and try again.')
            try:
                if action == 'remove':
                    with store.db() as db:
                        db.execute('DELETE FROM hitch_portable WHERE id=?', (identity,))
                    return {'ok':True}
                entry = _read(store, identity)
                items.validate(entry, admin)
                return items.restore(store, identity, entry, data, admin)
            finally:
                _RESTORE.release()
    except (InvalidToken, json.JSONDecodeError, UnicodeError, KeyError, TypeError, RecursionError, OverflowError):
        raise ValueError('Could not read this setup. Check the entry and try again.') from None
    raise ValueError('Choose a supported transfer action.')
