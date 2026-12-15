"""Disposable, loopback-only fixtures on a GitHub-hosted Linux runner."""
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import secrets
import subprocess
from tempfile import TemporaryDirectory
import time

from cryptography.fernet import Fernet

from everythingmcp import sources
from everythingmcp.store import Store, Denied

HOST = '127.0.0.1'
TRANSPORT = 'Local only (127.0.0.1)'


@contextmanager
def container(image, port, env, *command):
    # Credentials travel in the runner environment only. The digest pins
    # the exact Docker Official Image and each port is random and local.
    name = 'hitch-fixture-' + secrets.token_hex(10)
    args = ['docker','run','--detach','--name',name,'--publish',f'{HOST}::{port}']
    if image.startswith('redis@'):
        # The entrypoint uses a private umask. Create the fixture config
        # as the same unprivileged user that reads it at server startup.
        args += ['--user', 'redis']
    for key in env:
        args += ['--env',key]
    try:
        subprocess.run([*args, image, *command], check=True, env={**os.environ,**env},
                       stdout=subprocess.DEVNULL, timeout=300)
        address = subprocess.check_output(['docker','port',name,str(port)+'/tcp'], text=True).strip()
        host, _, mapped = address.partition(':')
        assert host == HOST and mapped.isdigit()
        yield int(mapped)
    finally:
        subprocess.run(['docker','rm','--force','--volumes',name], check=False,
                       stdout=subprocess.DEVNULL, timeout=20)


def ready(open_db):
    deadline = time.monotonic() + 120
    while True:
        try:
            return open_db()
        except Exception:
            if time.monotonic() > deadline:
                raise RuntimeError('Database fixture failed to start') from None
            time.sleep(2)


def exercise(provider, port, password, **settings):
    with TemporaryDirectory() as root:
        store = Store(Path(root)/'test.sqlite', Fernet.generate_key())
        settings.update(host=HOST, port=str(port), transport=TRANSPORT, user='reader', password=password)
        request = dict(provider=provider, label=provider, settings=settings, confirm=True)
        account = sources.connect(store, request, '')['id']
        grant = store.create_grant('Reader', [account], ['search','read'])
        client = store.auth(grant['token'])
        assert store.diagnose(account)['status'] == 'ok'
        rows, cursor = [], None
        for _ in range(10):
            page = store.search(client, 'example', cursors={account:cursor} if cursor else {})
            assert page['accounts'][0]['status'] == 'ok', page['accounts']
            rows.extend(page['items'])
            cursor = page['accounts'][0]['cursor']
            if not cursor:
                break
        assert len({r['native_id'] for r in rows}) == 19
        assert all(r['account_id'] == account and r['provider'] == provider for r in rows)
        row = store.read(client, account, rows[0]['native_id'])
        assert 'Example text' in row['summary'] and 'private' not in str(row).lower()
        assert password not in str(row)
        store.revoke(grant['id'])
        try:
            store.read(client, account, rows[0]['native_id'])
        except Denied:
            pass
        else:
            raise AssertionError('Revocation should prevent further reads')
        print('PASS', provider, 'isolated role, 19 scoped results, exact read and revocation', flush=True)


def postgres():
    import psycopg
    from psycopg import sql
    admin, password = secrets.token_hex(24), secrets.token_hex(24)
    # postgres:17-alpine
    with container('postgres@sha256:69bacad2d537e24ac7f3e54cf875c3f0c2e8a985a40db3f63d27ab777748cd67',
                   5432, {'POSTGRES_DB':'articles','POSTGRES_PASSWORD':admin}) as port:
        with ready(lambda: psycopg.connect(host=HOST,port=port,dbname='articles',user='postgres',
                                           password=admin,connect_timeout=3)) as db:
            db.execute('CREATE TABLE docs (id int PRIMARY KEY, title text, body text, hidden text)')
            db.execute("INSERT INTO docs SELECT n,'Test','Example text','Private' FROM generate_series(1,19) AS n")
            db.execute(sql.SQL('CREATE USER reader WITH PASSWORD {}').format(sql.Literal(password)))
            db.execute('GRANT SELECT(id,title,body) ON docs TO reader')
        exercise('postgresql', port, password, database='articles',table='docs')


def mysql():
    import pymysql
    admin, password = secrets.token_hex(24), secrets.token_hex(24)
    # mysql:8.4
    with container('mysql@sha256:2eefa37102820b382a2655dd5f0d3c237dc9e7101881cf8606f0552b134676ac',
                   3306, {'MYSQL_DATABASE':'articles','MYSQL_ROOT_HOST':'%','MYSQL_ROOT_PASSWORD':admin}) as port:
        with ready(lambda: pymysql.connect(host=HOST,port=port,database='articles',user='root',
                  password=admin,connect_timeout=3,ssl_disabled=True,autocommit=True)) as db, db.cursor() as c:
            c.execute('CREATE TABLE docs (id int PRIMARY KEY, title text, body text, hidden text)')
            c.executemany('INSERT INTO docs VALUES (%s,%s,%s,%s)',
                          [(i,'Test','Example text','Private') for i in range(1,20)])
            c.execute("CREATE USER 'reader'@'%%' IDENTIFIED BY %s", (password,))
            c.execute("GRANT SELECT(id,title,body) ON articles.docs TO 'reader'@'%'")
        exercise('mysql', port, password, database='articles',table='docs')


def mongo():
    from pymongo import MongoClient
    admin, password = secrets.token_hex(24), secrets.token_hex(24)
    # mongo:8.0
    with container('mongo@sha256:a41c17abd625b1417858c7c316906cf295f219a8d2fa19340b96be04b3233908',
                   27017, {'MONGO_INITDB_ROOT_USERNAME':'setup','MONGO_INITDB_ROOT_PASSWORD':admin}) as port:
        with MongoClient(HOST,port,username='setup',password=admin,serverSelectionTimeoutMS=5000) as client:
            ready(lambda:client.admin.command('ping'))
            client.articles.docs.insert_many([dict(title='Test',body='Example text',hidden='Private') for _ in range(19)])
            client.articles.command('createUser','reader',pwd=password,roles=['read'])
        exercise('mongodb', port, password, database='articles', auth_source='articles',collection='docs')


def redis():
    from redis import Redis
    admin, password = secrets.token_hex(24), secrets.token_hex(24)
    # redis:7-alpine
    with container('redis@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe',
                   6379, {'REDIS_KEY':admin}, 'sh','-ec',
                   'printf "requirepass %s\\n" "$REDIS_KEY" >/tmp/redis.conf; exec docker-entrypoint.sh redis-server /tmp/redis.conf') as port:
        with Redis(host=HOST, port=port, password=admin, socket_connect_timeout=3, protocol=2) as db:
            ready(db.ping)
            db.mset({'docs:'+str(i):'Example text' for i in range(19)})
            db.set('other:1','Example private')
            db.execute_command('ACL','SETUSER','reader','on','>'+password,'~docs:*',
                               '+scan','+type','+getrange','+ping','+select')
        exercise('redis', port, password, prefix='docs:')


if __name__ == '__main__':
    if not __debug__ or os.getenv('RUNNER_ENVIRONMENT') != 'github-hosted':
        raise SystemExit('Use the isolated database workflow on a GitHub-hosted runner.')
    with ThreadPoolExecutor(max_workers=4) as pool:
        checks = [pool.submit(check) for check in (postgres, mysql, mongo, redis)]
        for check in checks:
            check.result()
