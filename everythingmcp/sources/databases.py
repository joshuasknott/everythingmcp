"""Fixed read-only database projections. No SQL, expressions or connection strings from a client."""
from contextlib import contextmanager
import os
import re
import ssl

from .core import Field, ProviderError, Source, fingerprint, matches, password, record
from .local import TABLE_FIELDS, check_columns, row_item
from .net import hostname

_LOOPBACK = 'Local only (127.0.0.1)'
_TABLE_ERROR = 'Choose one base table with a single primary key and two readable text columns.'


def _server(port):
    return (Field('host', 'Database host', hint='Use a trusted single host, without a port or connection string.'),
            Field('port', 'Port', 'number', default=str(port), limit=5),
            Field('transport', 'Connection security', options=('Verified TLS', _LOOPBACK), default='Verified TLS',
                  hint='An unencrypted connection is available only for the exact local address 127.0.0.1.'),
            Field('user', 'Read-only username', limit=128),
            password('Database password', key='password'))


_DATABASE = Field('database', 'Database', limit=63)


def _names(settings, *fields):
    if any(not re.fullmatch(r'[a-zA-Z_][a-zA-Z0-9_-]{0,62}', settings[key]) for key in fields):
        raise ValueError('Use simple names with letters, numbers, underscores or hyphens.')


class _Database(Source):
    category = 'Databases'
    auth_label = 'Read-only user'

    def prepare(self, settings, store):
        settings['host'] = hostname(settings['host'])
        if settings['transport'] == _LOOPBACK and settings['host'] != '127.0.0.1':
            raise ValueError('Use verified TLS for remote databases.')
        if not 1 <= int(settings['port']) <= 65535:
            raise ValueError('Enter a port between 1 and 65535.')
        return settings

    @staticmethod
    def _scope(settings):
        return fingerprint({k:v for k, v in settings.items() if k not in ('password', 'transport')})


class _SQL(_Database):
    def prepare(self, settings, store):
        _names(settings, 'database')
        check_columns(settings)
        return super().prepare(settings, store)

    def _select(self, s, mode, value=None):
        table, key, title, body = check_columns(s)
        with self._cursor(s) as cursor:
            user = self._check(cursor, s)
            # Identifiers are owner-only, bounded and checked even on read.
            # Values go through native parameter binding. Search phrases
            # never become patterns, expressions or SQL fragments.
            delim = self.delimiter
            table, key, title, body = [delim + name + delim for name in (table, key, title, body)]
            if self.id == 'postgresql':
                table = '"' + s['schema'] + '".' + table
            key_expr = f'CAST({key} AS {self.cast})'
            sql = f'SELECT LEFT({key_expr},513), LEFT({title},300), LEFT({body},100001) FROM {table}'
            if mode == 'read':
                cursor.execute(sql + f' WHERE {key_expr}=%s LIMIT 2', (value,))
            elif mode == 'search':
                cursor.execute(sql + f' ORDER BY {key} LIMIT 16 OFFSET %s', (value,))
            else:
                cursor.execute(sql + ' LIMIT 1')
            return user, [row_item(row) for row in cursor.fetchall()]

    def identity(self, settings):
        user, _ = self._select(settings, 'check')
        return f'{user} · {settings["table"]} · {self._scope(settings)}'

    def search(self, settings, q, cursor):
        offset = int(cursor or 0)
        _, rows = self._select(settings, 'search', offset)
        return [row for row in rows[:15] if matches(row, q)], offset + 15 if len(rows) > 15 else None

    def read(self, settings, native):
        _, rows = self._select(settings, 'read', native)
        if len(rows) != 1:
            raise ProviderError('Choose one existing primary key.')
        return rows[0]


class Postgres(_SQL):
    id = 'postgresql'
    name = 'PostgreSQL'
    guide = ('Use a dedicated SCRAM user with SELECT access to one table. '
             'Share one integer, UUID or text key and two text columns. Hitch runs read-only transactions.')
    fields = (*_server(5432), _DATABASE, Field('schema', 'Schema', default='public', limit=63), *TABLE_FIELDS)
    delimiter, cast = '"', 'text'

    def prepare(self, settings, store):
        _names(settings, 'schema')
        return super().prepare(settings, store)

    @staticmethod
    @contextmanager
    def _cursor(s):
        import psycopg
        # Do not redirect a profile or select other credentials from a
        # process-global libpq service, address or authentication override.
        if any(os.environ.get(var) for var in ('PGSERVICE', 'PGHOSTADDR', 'PGSSLKEYLOGFILE',
                                               'PGSCRAMCLIENTKEY', 'PGSCRAMSERVERKEY')):
            raise ProviderError('Remove PostgreSQL service or host overrides before starting Hitch.')
        tls = s['transport'] != _LOOPBACK
        options = dict(sslmode='verify-full', sslrootcert='system') if tls else dict(sslmode='disable')
        with psycopg.connect(host=s['host'], port=int(s['port']), dbname=s['database'],
                user=s['user'], password=s['password'], connect_timeout=5, tcp_user_timeout=7000,
                gssencmode='disable', sslcertmode='disable', require_auth='scram-sha-256',
                application_name='Hitch', prepare_threshold=None,
                options='-c default_transaction_read_only=on -c statement_timeout=5000 -c search_path=pg_catalog',
                **options) as db, db.cursor() as cursor:
            cursor.execute('SET TRANSACTION READ ONLY')
            yield cursor

    @staticmethod
    def _check(cursor, s):
        _names(s, 'schema')
        cursor.execute("""
            SELECT current_user, a.attname, t.typname, a.attnum=i.indkey[0]
              FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
              JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid
              JOIN pg_catalog.pg_type t ON t.oid=a.atttypid
              JOIN pg_catalog.pg_index i ON i.indrelid=c.oid
             WHERE n.nspname=%s AND c.relname=%s AND c.relkind='r'
               AND i.indisprimary AND i.indnkeyatts=1 AND a.attgenerated=''
               AND a.attname IN (%s,%s,%s) AND t.typnamespace='pg_catalog'::regnamespace
        """, (s['schema'], s['table'], s['key'], s['title'], s['body']))
        columns = {name:(typ, primary, user) for user,name,typ,primary in cursor.fetchall()}
        text = {'text', 'varchar', 'bpchar'}
        if (not {s['key'],s['title'],s['body']} <= columns.keys() or not columns[s['key']][1]
                or columns[s['key']][0] not in text | {'int2','int4','int8','uuid'}
                or any(columns[s[key]][0] not in text for key in ('title', 'body'))):
            raise ProviderError(_TABLE_ERROR)
        return columns[s['key']][2]


class MySQL(_SQL):
    id = 'mysql'
    name = 'MySQL'
    guide = ('Use a dedicated MySQL 8 user with SELECT access to one InnoDB table. '
             'Share one integer or text key and two text columns. Hitch runs read-only transactions.')
    fields = (*_server(3306), _DATABASE, *TABLE_FIELDS)
    delimiter, cast = chr(96), 'CHAR'

    @staticmethod
    @contextmanager
    def _cursor(s):
        import pymysql
        tls = s['transport'] != _LOOPBACK
        with pymysql.connect(host=s['host'], port=int(s['port']), database=s['database'],
                user=s['user'], password=s['password'].encode(), charset='utf8mb4', local_infile=False,
                ssl=ssl.create_default_context() if tls else None, ssl_disabled=not tls,
                connect_timeout=5, read_timeout=7, write_timeout=5, program_name='Hitch') as db, db.cursor() as cursor:
            cursor.execute('SET SESSION MAX_EXECUTION_TIME=5000')
            cursor.execute('START TRANSACTION READ ONLY')
            try:
                yield cursor
            finally:
                db.rollback()

    @staticmethod
    def _check(cursor, s):
        cursor.execute("""
            SELECT CURRENT_USER(), c.column_name, c.data_type, c.column_key, c.extra
              FROM information_schema.columns c
              JOIN information_schema.tables t USING (table_schema,table_name)
             WHERE c.table_schema=DATABASE() AND c.table_name=%s AND t.table_type='BASE TABLE'
               AND t.engine='InnoDB'
        """, (s['table'],))
        info = cursor.fetchall()
        cols = {name:kind for _,name,kind,_,extra in info if ' GENERATED' not in extra}
        text = {'char','varchar','tinytext','text','mediumtext','longtext'}
        if ([name for _,name,_,key,_ in info if key=='PRI'] != [s['key']]
                or cols.get(s['key']) not in text | {'tinyint','smallint','mediumint','int','bigint'}
                or any(cols.get(s[key]) not in text for key in ('title','body'))):
            raise ProviderError(_TABLE_ERROR)
        return info[0][0]


class MongoDB(_Database):
    id = 'mongodb'
    name = 'MongoDB'
    guide = ('Use a read-only SCRAM user for one collection on a single server. '
             'Hitch reads only the document ID and two top-level text fields.')
    fields = (*_server(27017), _DATABASE, Field('auth_source','Authentication database', default='admin', limit=63),
              Field('collection','Collection', limit=63), Field('title','Title field', default='title', limit=63),
              Field('body','Text field', default='body', limit=63))

    def prepare(self, settings, store):
        _names(settings, 'database', 'auth_source', 'collection', 'title', 'body')
        return super().prepare(settings, store)

    @staticmethod
    def _key(native):
        from bson import ObjectId
        kind, _, value = native.partition(':')
        if kind == 'oid' and re.fullmatch('[0-9a-f]{24}', value):
            return ObjectId(value)
        if kind == 'int' and re.fullmatch('-?[0-9]{1,19}', value):
            return int(value)
        if kind == 'str' and 0 < len(value) <= 512:
            return value
        raise ProviderError('Choose an exact MongoDB item ID.')

    @staticmethod
    def _item(row):
        from bson import ObjectId
        key = row['_id']
        if isinstance(key, ObjectId):
            prefix = 'oid'
        elif isinstance(key, str) and 0 < len(key) <= 512:
            prefix = 'str'
        elif isinstance(key, int) and not isinstance(key, bool):
            prefix = 'int'
        else:
            raise ProviderError('Use a collection with ObjectId, string or integer IDs.')
        return record(f'{prefix}:{key}', row.get('title'), row.get('body'), kind='document')

    def _rows(self, s, *, native=None, offset=0, count=16):
        from pymongo import MongoClient
        with MongoClient(s['host'], port=int(s['port']), username=s['user'], password=s['password'],
                authSource=s['auth_source'], authMechanism='SCRAM-SHA-256', tls=s['transport'] != _LOOPBACK,
                directConnection=True, retryReads=False, retryWrites=False,
                serverSelectionTimeoutMS=5000, socketTimeoutMS=7000, connectTimeoutMS=5000,
                timeoutMS=9000, appname='Hitch') as client:
            db = client[s['database']]
            pipeline = [{'$match':{'_id':self._key(native)}}] if native else [{'$sort':{'_id':1}}, {'$skip':offset}]
            pipeline += [{'$limit':count}, {'$project':{'_id':1,
                'title':{'$substrCP':['$' + s['title'], 0, 300]},
                'body':{'$substrCP':['$' + s['body'], 0, 100001]}}}]
            rows = db[s['collection']].aggregate(pipeline, maxTimeMS=5000, allowDiskUse=False)
            return [self._item(row) for row in rows]

    def identity(self, settings):
        self._rows(settings, count=1)
        return f'{settings["user"]} · {settings["collection"]} · {self._scope(settings)}'

    def search(self, settings, q, cursor):
        offset = int(cursor or 0)
        rows = self._rows(settings, offset=offset)
        return [r for r in rows[:15] if matches(r, q)], offset + 15 if len(rows) > 15 else None

    def read(self, settings, native):
        rows = self._rows(settings, native=native, count=1)
        if not rows:
            raise ProviderError('Document unavailable in this collection.')
        return rows[0]


class Redis(_Database):
    id = 'redis'
    name = 'Redis'
    guide = ('Search UTF-8 string keys and values under one prefix on a standalone Redis 6+ server. '
             'Use a dedicated account with PING, SELECT, SCAN, TYPE and GETRANGE access.')
    fields = (*_server(6379), Field('database', 'Database number', 'number', default='0', limit=5),
              Field('prefix', 'Key prefix', placeholder='articles:', limit=128,
                    hint='Choose a dedicated prefix ending in a colon. Avoid caches containing private sessions.'))

    def prepare(self, settings, store):
        if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,127}:', settings['prefix']):
            raise ValueError('Use a dedicated key prefix ending in a colon, without wildcards.')
        return super().prepare(settings, store)

    @staticmethod
    def _client(s):
        from redis import Redis as Client
        from redis.backoff import NoBackoff
        from redis.retry import Retry
        return Client(host=s['host'], port=int(s['port']), db=int(s['database']),
                      username=s['user'], password=s['password'], ssl=s['transport'] != _LOOPBACK,
                      socket_timeout=6, socket_connect_timeout=5, retry=Retry(NoBackoff(), 0), protocol=2)

    @staticmethod
    def _item(key, raw):
        if b'\x00' in raw:
            raise ProviderError('Choose a UTF-8 Redis string.')
        try:
            return record(key, key, raw.decode(), kind='string', partial=len(raw) >= 100001)
        except UnicodeError:
            raise ProviderError('Choose a UTF-8 Redis string.') from None

    def identity(self, settings):
        with self._client(settings) as client:
            client.ping()
            client.scan(cursor=0, match=settings['prefix']+'*', count=1, _type='string')
        return f'{settings["user"]} · {settings["prefix"]} · {self._scope(settings)}'

    def search(self, settings, q, cursor):
        position, pending = cursor or (0, [])
        prefix = settings['prefix']
        with self._client(settings) as client:
            if not pending:
                position, batch = client.scan(cursor=position, match=prefix+'*', count=15, _type='string')
                if len(batch) > 256:
                    raise ProviderError('Choose a narrower Redis prefix.')
                # SCAN COUNT is a hint. Retain only validated overflow keys
                # inside the encrypted, account-specific pagination cursor.
                for raw in batch:
                    try:
                        key = raw.decode()
                    except UnicodeError:
                        continue
                    if key.startswith(prefix) and key.isprintable() and len(key) <= 512:
                        pending.append(key)
            keys = pending[:15]
            if any(not key.startswith(prefix) for key in keys):
                raise ProviderError('Invalid Redis page for this account.')
            with client.pipeline(transaction=False) as pipe:
                for key in keys:
                    pipe.getrange(key, 0, 100000)
                values = pipe.execute()
        rows = []
        for key, raw in zip(keys, values):
            try:
                row = self._item(key, raw)
            except ProviderError:
                continue
            if matches(row, q):
                rows.append(row)
        pending = pending[15:]
        return rows, [position, pending] if pending or position else None

    def read(self, settings, native):
        if not native.startswith(settings['prefix']) or len(native) > 512:
            raise ProviderError('Choose a key under the selected Redis prefix.')
        with self._client(settings) as client:
            if client.type(native) != b'string':
                raise ProviderError('Choose an existing Redis string key.')
            return self._item(native, client.getrange(native, 0, 100000))
