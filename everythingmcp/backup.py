"""Verified SQLite + Fernet key backup and restore helpers."""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import sqlite3
import tempfile
from cryptography.fernet import Fernet, InvalidToken
from . import drafts


def automatic_backup(db_path, key_bytes, folder, *, day=None):
    """Daily encrypted snapshot. Keep seven snapshots and never place a key beside them."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    when = day or datetime.now(timezone.utc).date()
    destination = folder / ('daily-' + when.isoformat() + '.emcp-backup')
    cipher = Fernet(key_bytes)
    if destination.is_file() and cipher.extract_timestamp(destination.read_bytes()):
        return destination
    _write_snapshot(db_path, key_bytes, destination)
    for old in sorted(folder.glob('daily-????-??-??.emcp-backup'), reverse=True)[7:]:
        if old != destination and not old.is_symlink():
            # Only expire files authenticated by this installation.
            try:
                cipher.extract_timestamp(old.read_bytes())
            except InvalidToken:
                continue
            old.unlink()
    return destination


def _write_snapshot(db_path, key_bytes, destination, *, expected_version=None):
    cipher = Fernet(key_bytes)
    with tempfile.TemporaryDirectory(dir=destination.parent) as work:
        path = Path(work) / 'copy.sqlite'
        _sqlite_copy(db_path, path)
        version = _verify_db_and_key(path, key_bytes)
        if expected_version is not None and version != expected_version:
            raise ValueError('The database changed during the backup. Reopen Hitch.')
        with closing(sqlite3.connect(path)) as db:
            if db.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
                raise ValueError('Hitch could not verify the database copy.')
        staged = Path(work) / 'copy.emcp-backup'
        staged.write_bytes(cipher.encrypt(path.read_bytes()))
        if cipher.decrypt(staged.read_bytes()) != path.read_bytes():
            raise ValueError('Backup verification failed')
        os.replace(staged, destination)


def upgrade_backup(db_path, key_bytes, folder, before, after):
    """Always preserve the last pre-migration state outside the daily rotation."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    path = folder / f'upgrade-v{before}-to-v{after}-{stamp}-{secrets.token_hex(5)}.emcp-backup'
    _write_snapshot(db_path, key_bytes, path, expected_version=before)
    return path


def restore_snapshot(snapshot, key_bytes, target):
    """Restore to an unused path only. Old grants are invalidated on recovery."""
    target = Path(target)
    data = Fernet(key_bytes).decrypt(Path(snapshot).read_bytes())
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        db = Path(tmp) / 'restored.sqlite'
        db.write_bytes(data)
        _verify_db_and_key(db, key_bytes)
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("UPDATE grants SET revoked=1")
            conn.execute("DELETE FROM pending")
            # A sender might have been removed since the snapshot. Recover its
            # retained events, then require the owner to issue a new signing key.
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hitch_events'").fetchone():
                cipher = Fernet(key_bytes)
                for account, blob in conn.execute("SELECT id,secret FROM accounts WHERE provider='webhook_inbox'").fetchall():
                    config = json.loads(cipher.decrypt(blob))
                    config['signing_key'] = None
                    conn.execute('UPDATE accounts SET secret=? WHERE id=?', (cipher.encrypt(json.dumps(config).encode()), account))
            for table in ("mcp_tokens","mcp_codes","mcp_consent"):
                if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                    conn.execute('DELETE FROM ' + table)
        os.link(db, target)
    return target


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
            raise ValueError('Database is missing Hitch tables')
        if version >= 6:
            drafts.verify_key(conn,fernet)
            conn.row_factory=sqlite3.Row
            for row in conn.execute("SELECT * FROM pending WHERE state IN ('pending','processing')"):
                drafts.reveal(fernet,row)
        for (secret,) in conn.execute('SELECT secret FROM accounts WHERE secret IS NOT NULL').fetchall():
            fernet.decrypt(secret)
        if 'hitch_events' in tables:
            for (payload,) in conn.execute('SELECT payload FROM hitch_events WHERE payload IS NOT NULL'):
                fernet.decrypt(payload)
        if 'hitch_portable' in tables:
            for (payload,) in conn.execute('SELECT payload FROM hitch_portable'):
                fernet.decrypt(payload)
        if 'hitch_oauth_apps' in tables:
            for (secret,) in conn.execute('SELECT credentials FROM hitch_oauth_apps'):
                fernet.decrypt(secret)
        if 'mcp_clients' in tables:
            for (meta,) in conn.execute('SELECT encrypted_metadata FROM mcp_clients').fetchall():
                fernet.decrypt(meta)
        if 'hitch_connections' in tables:
            for table, columns in [('hitch_connections', 'config'), ('hitch_previews', 'data'),
                                   ('hitch_tasks', 'payload,output,events')]:
                for values in conn.execute(f'SELECT {columns} FROM {table}'):
                    for blob in values:
                        if blob is not None:
                            fernet.decrypt(blob)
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


def _backup_key(backup_dir, external_key):
    if external_key is None:
        return backup_dir / 'broker.key'
    external = Path(external_key)
    if external.resolve().is_relative_to(backup_dir.resolve()) or (backup_dir / 'broker.key').exists():
        raise ValueError('Choose separate key storage and a clean database backup directory')
    return external


def backup_installation(db_path, key_path, backup_dir, force=False, *, external_key=None):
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
    backup_key = _backup_key(backup_dir, external_key)
    protected = {key_path.resolve(), db_path.resolve()}
    if backup_db.resolve() in protected or backup_key.resolve() in protected:
        raise ValueError('Backup cannot replace a live file')
    manifest_path = backup_dir / 'manifest.json'
    if not force and any(p.exists() for p in (backup_db, backup_key, manifest_path)):
        raise FileExistsError(f'Backup target already contains files: {backup_dir}; pass --force to overwrite')

    backup_dir.mkdir(parents=True, exist_ok=True)
    _sqlite_copy(db_path, backup_db)
    _write_key_file(backup_key, key_bytes)

    manifest = {
        'format': 2 if external_key is not None else 1,
        'schema_version': version,
        'created_utc': datetime.now(timezone.utc).isoformat(),
        'files': {
            'everythingmcp.sqlite': {'sha256': _sha256_file(backup_db), 'size': backup_db.stat().st_size},
            'broker.key': {'sha256': _sha256_file(backup_key), 'size': backup_key.stat().st_size},
        },
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    return manifest


def verify_backup(backup_dir, *, external_key=None):
    backup_dir = Path(backup_dir)
    manifest_path = backup_dir / 'manifest.json'
    if not manifest_path.is_file():
        raise FileNotFoundError(f'Backup manifest not found: {manifest_path}')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    if (manifest.get('format') == 2) != (external_key is not None):
        raise ValueError('Supply the separate backup key for split backups only')
    backup_key = _backup_key(backup_dir, external_key)
    files = manifest.get('files') or {}
    for name in ('everythingmcp.sqlite', 'broker.key'):
        entry = files.get(name)
        target = backup_key if name == 'broker.key' else backup_dir / name
        if not entry or not target.is_file():
            raise FileNotFoundError(f'Missing backup file: {target}')
        if target.stat().st_size != entry.get('size') or _sha256_file(target) != entry.get('sha256'):
            raise ValueError(f'Backup checksum mismatch for {name}')
    key_bytes = backup_key.read_bytes()
    try:
        _verify_db_and_key(backup_dir / 'everythingmcp.sqlite', key_bytes)
    except (InvalidToken, ValueError) as exc:
        raise ValueError('Backup key failed to decrypt backup database') from exc
    return manifest


def restore_installation(backup_dir, db_path, key_path, force=False, *, external_key=None):
    manifest = verify_backup(backup_dir, external_key=external_key)
    backup_dir = Path(backup_dir)
    db_path = Path(db_path)
    key_path = Path(key_path)
    if not force and (db_path.exists() or key_path.exists()):
        raise FileExistsError('Target database or key already exists; pass --force to overwrite')

    _sqlite_copy(backup_dir / 'everythingmcp.sqlite', db_path)
    _write_key_file(key_path, _backup_key(backup_dir, external_key).read_bytes())
    _verify_db_and_key(db_path, key_path.read_bytes())
    return {'db': str(db_path), 'key': str(key_path), 'schema_version': manifest['schema_version']}
