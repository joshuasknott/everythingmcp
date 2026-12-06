"""Verified SQLite + Fernet key backup and restore helpers."""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from cryptography.fernet import Fernet, InvalidToken


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _verify_db_and_key(db_path, key_bytes):
    fernet = Fernet(key_bytes)
    uri = Path(db_path).resolve().as_uri() + '?mode=ro'
    with closing(sqlite3.connect(uri, uri=True, timeout=10)) as conn:
        version = conn.execute('PRAGMA user_version').fetchone()[0]
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if 'accounts' not in tables or 'grants' not in tables:
            raise ValueError('Database is missing EverythingMCP tables')
        for (secret,) in conn.execute('SELECT secret FROM accounts WHERE secret IS NOT NULL').fetchall():
            fernet.decrypt(secret)
        if 'mcp_clients' in tables:
            for (meta,) in conn.execute('SELECT encrypted_metadata FROM mcp_clients').fetchall():
                fernet.decrypt(meta)
    return version


def _write_key_file(path, key_bytes):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'wb') as f:
        f.write(key_bytes)


def _sqlite_copy(src_path, dst_path):
    dst_path = Path(dst_path)
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(src_path), timeout=10)) as src, closing(sqlite3.connect(str(dst_path), timeout=10)) as dst:
        src.backup(dst)


def backup_installation(db_path, key_path, backup_dir, force=False):
    db_path = Path(db_path)
    key_path = Path(key_path)
    backup_dir = Path(backup_dir)
    if not db_path.is_file():
        raise FileNotFoundError(f'Database not found: {db_path}')
    if not key_path.is_file():
        raise FileNotFoundError(f'Key file not found: {key_path}')

    key_bytes = key_path.read_bytes()
    try:
        version = _verify_db_and_key(db_path, key_bytes)
    except (InvalidToken, ValueError) as exc:
        raise ValueError('Key does not match or cannot decrypt the database') from exc

    backup_db = backup_dir / 'everythingmcp.sqlite'
    backup_key = backup_dir / 'broker.key'
    manifest_path = backup_dir / 'manifest.json'
    if not force and any(p.exists() for p in (backup_db, backup_key, manifest_path)):
        raise FileExistsError(f'Backup target already contains files: {backup_dir}; pass --force to overwrite')

    backup_dir.mkdir(parents=True, exist_ok=True)
    _sqlite_copy(db_path, backup_db)
    _write_key_file(backup_key, key_bytes)

    manifest = {
        'format': 1,
        'schema_version': version,
        'created_utc': datetime.now(timezone.utc).isoformat(),
        'files': {
            'everythingmcp.sqlite': {'sha256': _sha256_file(backup_db), 'size': backup_db.stat().st_size},
            'broker.key': {'sha256': _sha256_file(backup_key), 'size': backup_key.stat().st_size},
        },
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    return manifest


def verify_backup(backup_dir):
    backup_dir = Path(backup_dir)
    manifest_path = backup_dir / 'manifest.json'
    if not manifest_path.is_file():
        raise FileNotFoundError(f'Backup manifest not found: {manifest_path}')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    files = manifest.get('files') or {}
    for name in ('everythingmcp.sqlite', 'broker.key'):
        entry = files.get(name)
        target = backup_dir / name
        if not entry or not target.is_file():
            raise FileNotFoundError(f'Missing backup file: {target}')
        if target.stat().st_size != entry.get('size') or _sha256_file(target) != entry.get('sha256'):
            raise ValueError(f'Backup checksum mismatch for {name}')
    key_bytes = (backup_dir / 'broker.key').read_bytes()
    try:
        _verify_db_and_key(backup_dir / 'everythingmcp.sqlite', key_bytes)
    except (InvalidToken, ValueError) as exc:
        raise ValueError('Backup key failed to decrypt backup database') from exc
    return manifest


def restore_installation(backup_dir, db_path, key_path, force=False):
    manifest = verify_backup(backup_dir)
    backup_dir = Path(backup_dir)
    db_path = Path(db_path)
    key_path = Path(key_path)
    if not force and (db_path.exists() or key_path.exists()):
        raise FileExistsError('Target database or key already exists; pass --force to overwrite')

    _sqlite_copy(backup_dir / 'everythingmcp.sqlite', db_path)
    _write_key_file(key_path, (backup_dir / 'broker.key').read_bytes())
    _verify_db_and_key(db_path, key_path.read_bytes())
    return {'db': str(db_path), 'key': str(key_path), 'schema_version': manifest['schema_version']}
