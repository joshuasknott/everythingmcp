"""Local, explicitly bound inputs. Never interpret client text as a path or SQL."""
from contextlib import closing
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import sqlite3
import stat
import time

from .core import Field, ProviderError, Source, fingerprint, matches, record

_CHANGED = 'The selected file or folder is unavailable or changed. Check it and reconnect.'
_TEXT_LIMIT = 512 * 1024
_DATABASE_LIMIT = 32 * 1024 * 1024
_BLOCKED = stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM


def _file_id(info):
    # On Windows DirEntry.stat does not include the file ID. Always stat
    # direct paths or descriptors when checking identity.
    return fingerprint(info.st_dev, info.st_ino, getattr(info, 'st_birthtime_ns', 0))


def _ordinary(info):
    return (stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_ino
            and not getattr(info, 'st_file_attributes', 0) & _BLOCKED)


def _inspect(path, folder):
    if (not path.is_absolute() or str(path).startswith(('//', '\\\\')) or '..' in path.parts
            or not path.name or ':' in str(path)[len(path.anchor):]):
        raise ProviderError('Choose an absolute local path without network shares or parent references.')
    if os.name == 'nt':
        import ctypes
        # Exclude mapped network drives as well as UNC paths.
        if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 6):
            raise ProviderError('Choose a local drive.')
    try:
        info = path.lstat()
        if (not info.st_ino or (not stat.S_ISDIR(info.st_mode) if folder else not _ordinary(info))
                or any(p.is_symlink() or p.is_junction() for p in (path, *path.parents))):
            raise ProviderError(_CHANGED)
        return info
    except OSError:
        raise ProviderError(_CHANGED) from None


def _bound(settings, folder):
    path = Path(settings['path'])
    if _file_id(_inspect(path, folder)) != settings['binding']:
        raise ProviderError(_CHANGED)
    return path


def _bytes(path, before, limit):
    if not _ordinary(before) or before.st_size > limit:
        raise ProviderError('Choose a smaller, regular file without links.')
    flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    try:
        with os.fdopen(os.open(path, flags), 'rb') as stream:
            opened = os.fstat(stream.fileno())
            if not _ordinary(opened) or not os.path.samestat(before, opened):
                raise ProviderError(_CHANGED)
            raw = stream.read(limit + 1)
            after = os.fstat(stream.fileno())
            if (len(raw) != before.st_size or after.st_mtime_ns != before.st_mtime_ns
                    or not _ordinary(after) or not os.path.samestat(after, path.lstat())):
                raise ProviderError(_CHANGED)
            return raw
    except OSError:
        raise ProviderError(_CHANGED) from None


def _candidate(name):
    return (name.isprintable() and not name.startswith(('.', '~')) and len(name) <= 255
            and not any(char in name for char in '/\\:')
            and Path(name).suffix.lower() in {'.txt', '.md', '.rst', '.csv', '.tsv'})


class LocalFiles(Source):
    id = 'local_files'
    name = 'Local files'
    category = 'Files and knowledge'
    auth_label = 'Local folder'
    guide = ('Choose a dedicated folder. Apps you approve can access current and future UTF-8 text, Markdown, '
             'reStructuredText, CSV and TSV files up to 512 KiB directly inside it. Subfolders and links stay out.')
    fields = (Field('path', 'Folder path', hint='Use the full local path. Keep credentials and private exports elsewhere.',
                    limit=2048),)

    def prepare(self, settings, store):
        path = Path(settings['path'])
        info = _inspect(path, True)
        if (path == Path.home() or path == Path(store.path).resolve().parent
                or path.name.startswith('.') or getattr(info, 'st_file_attributes', 0) & _BLOCKED):
            raise ProviderError('Use a dedicated visible folder outside your Hitch data directory.')
        return dict(settings, binding=_file_id(info))

    def identity(self, settings):
        path = _bound(settings, True)
        with os.scandir(path) as entries:
            next(entries, None)
        return 'Local folder · ' + settings['binding']

    def read(self, settings, native):
        root = _bound(settings, True)
        if not _candidate(native):
            raise ProviderError('Choose a supported text file directly inside the shared folder.')
        path = root / native
        before = _inspect(path, False)
        if path.resolve(strict=True).name != native:
            raise ProviderError('Use the exact file name, including its case.')
        raw = _bytes(path, before, _TEXT_LIMIT)
        _bound(settings, True)
        if b'\x00' in raw:
            raise ProviderError('Choose a UTF-8 text file.')
        try:
            text = raw.decode('utf-8-sig')
        except UnicodeError:
            raise ProviderError('Choose a UTF-8 text file.') from None
        return record(native, native, text, datetime.fromtimestamp(before.st_mtime, timezone.utc).isoformat(), 'file')

    def search(self, settings, q, cursor):
        root = _bound(settings, True)
        names = []
        with os.scandir(root) as entries:
            for i, entry in enumerate(entries):
                if i >= 10000:
                    raise ProviderError('Choose a dedicated folder with up to 10,000 entries.')
                if _candidate(entry.name) and (not cursor or entry.name > cursor):
                    names.append(entry.name)
        names.sort()
        rows = []
        for name in names[:15]:
            try:
                row = self.read(settings, name)
            except (ProviderError, OSError):
                # A single unreadable, linked or non-text entry is not a
                # reason to lose the remaining files on this page.
                continue
            if matches(row, q):
                rows.append(row)
        _bound(settings, True)
        return rows, names[14] if len(names) > 15 else None


TABLE_FIELDS = (
    Field('table', 'Table', placeholder='articles', limit=63),
    Field('key', 'Primary key column', default='id', limit=63),
    Field('title', 'Title column', default='title', limit=63),
    Field('body', 'Text column', default='body', limit=63),
)


def check_columns(settings):
    fields = [settings[field.key] for field in TABLE_FIELDS]
    if (not all(re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,62}', name) for name in fields)
            or fields[0].lower().startswith('sqlite_')):
        raise ValueError('Use exact table and column names with letters, digits and underscores.')
    return fields


def row_item(row):
    key, title, text = row
    if (not isinstance(key, (int, str)) or len(str(key)) > 512
            or not all(x is None or isinstance(x, str) for x in (title, text))):
        raise ProviderError('Choose a text or integer primary key and two text columns.')
    return record(key, title, text, kind='row')


class SQLite(Source):
    id = 'sqlite'
    name = 'SQLite'
    category = 'Databases'
    auth_label = 'Local snapshot'
    guide = ('Use a trusted, closed SQLite snapshot in rollback journal mode up to 32 MiB. '
             'Only the selected primary key, title and text from one regular table are shared.')
    fields = (Field('path', 'Database file', hint='Use the full local path to a .db, .sqlite or .sqlite3 file.',
                    limit=2048), *TABLE_FIELDS)

    def prepare(self, settings, store):
        check_columns(settings)
        path = Path(settings['path'])
        info = _inspect(path, False)
        if path.suffix.lower() not in ('.db', '.sqlite', '.sqlite3') or path.samefile(store.path):
            raise ProviderError('Choose a dedicated SQLite snapshot outside the Hitch database.')
        return dict(settings, binding=_file_id(info))

    @staticmethod
    def _select(settings, mode, value=None):
        path = _bound(settings, False)
        if any(Path(str(path) + suffix).exists() for suffix in ('-wal', '-journal', '-shm')):
            raise ProviderError('Choose a closed SQLite snapshot without an active journal.')
        # Compare the binding against the same stat result that the open
        # descriptor is checked against, including during file replacements.
        before = _inspect(path, False)
        if _file_id(before) != settings['binding']:
            raise ProviderError(_CHANGED)
        data = _bytes(path, before, _DATABASE_LIMIT)
        _bound(settings, False)
        if not data.startswith(b'SQLite format 3\x00') or data[18:20] != b'\x01\x01':
            raise ProviderError('Use a SQLite snapshot in rollback journal mode.')
        table, key, title, body = check_columns(settings)
        with closing(sqlite3.connect(':memory:')) as db:
            if not hasattr(db, 'deserialize'):
                raise ProviderError('This SQLite build cannot load in-memory snapshots.')
            db.deserialize(data)
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('PRAGMA temp_store=MEMORY')
            db.execute('PRAGMA query_only=ON')
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 2_000_000)
            db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
            deadline = time.monotonic() + 3
            db.set_progress_handler(lambda: int(time.monotonic() > deadline), 5000)
            tables = {r[1] for r in db.execute('PRAGMA main.table_list') if r[2] == 'table'}
            if table not in tables or {'accounts', 'grants', 'audit'} <= tables:
                raise ProviderError('Choose one regular table from a dedicated database.')
            schema = list(db.execute(f'PRAGMA main.table_xinfo("{table}")'))
            if ([r[1] for r in schema if r[5]] != [key]
                    or not {key, title, body} <= {r[1] for r in schema if r[6] == 0}):
                raise ProviderError('Check the single primary key and two ordinary column names.')

            def allow(op, name, column, database, trigger):
                if op == sqlite3.SQLITE_SELECT:
                    return sqlite3.SQLITE_OK
                if (op == sqlite3.SQLITE_READ and database == 'main' and not trigger
                        and name == table and column in {key, title, body}):
                    return sqlite3.SQLITE_OK
                if op == sqlite3.SQLITE_FUNCTION and column == 'substr':
                    return sqlite3.SQLITE_OK
                return sqlite3.SQLITE_DENY

            db.set_authorizer(allow)
            sql = (f'SELECT "{key}", substr("{title}",1,300), substr("{body}",1,100001) '
                   f'FROM main."{table}"')
            if mode == 'read':
                return db.execute(sql + f' WHERE CAST("{key}" AS TEXT)=? LIMIT 2', (value,)).fetchall()
            if mode == 'check':
                return db.execute(sql + ' LIMIT 1').fetchall()
            return db.execute(sql + f' ORDER BY "{key}" LIMIT 16 OFFSET ?', (value,)).fetchall()

    def identity(self, settings):
        for row in self._select(settings, 'check'):
            row_item(row)
        return 'SQLite · ' + settings['table'] + ' · ' + fingerprint(settings['binding'], check_columns(settings))

    def search(self, settings, q, cursor):
        offset = int(cursor or 0)
        rows = self._select(settings, 'search', offset)
        return [r for r in map(row_item, rows[:15]) if matches(r, q)], offset + 15 if len(rows) > 15 else None

    def read(self, settings, native):
        rows = self._select(settings, 'read', native)
        if len(rows) != 1:
            raise ProviderError('Choose one existing primary key.')
        return row_item(rows[0])
