"""Protect draft text and the reviewed target until an owner makes a decision."""
import json

from cryptography.fernet import InvalidToken


BINDINGS = ('id','grant_id','account_id','native_id','action','expires')
KEY_CHECK = b'Hitch local database key v1'


def encrypt(crypto, *values):
    # SQLite calls this with six immutable attributes, then body and preview.
    return crypto.encrypt(json.dumps(['draft', *values], ensure_ascii=False).encode())


def reveal(crypto, row):
    marker, *data = json.loads(crypto.decrypt(row['body']))
    if marker != 'draft' or data[:-2] != [row[k] for k in BINDINGS]:
        raise InvalidToken('Draft no longer matches its original target')
    return dict(row, body=data[-2], preview=data[-1])


def verify_key(conn, crypto):
    entry = conn.execute('SELECT verifier FROM hitch_key WHERE id=1').fetchone()
    if entry is None or crypto.decrypt(entry[0]) != KEY_CHECK:
        raise InvalidToken('Database key does not match')
