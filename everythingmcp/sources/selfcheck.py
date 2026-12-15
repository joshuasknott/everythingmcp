"""Offline probes for lazily imported packages in the frozen desktop build."""


def check_dependencies():
    import sqlite3
    from bson import BSON, ObjectId
    from defusedxml import ElementTree
    import psycopg
    import pymongo
    import pymysql
    import redis
    import yaml

    from . import ADAPTERS, catalogue
    from .storage import S3

    if {s['id'] for s in catalogue()} != set(ADAPTERS):
        raise RuntimeError('Account catalogue mismatch')
    if not hasattr(sqlite3.Connection, 'deserialize'):
        raise RuntimeError('SQLite snapshot support is unavailable')
    if psycopg.pq.__impl__ != 'binary' or psycopg.pq.version() < 170000:
        raise RuntimeError('PostgreSQL binary driver with current TLS support is unavailable')
    # Construct clients with no connections and verify representative codecs
    # without consulting real profiles or sending anything to a database.
    mysql = pymysql.connect(host='127.0.0.1', user='fixture', defer_connect=True, charset='utf8mb4')
    if mysql.open or 'Résumé'.encode(mysql.encoding) != 'Résumé'.encode('utf-8'):
        raise RuntimeError('MySQL codec unavailable')
    key = ObjectId('000000000000000000000001')
    with pymongo.MongoClient('127.0.0.1', connect=False, directConnection=True) as mongo:
        document = BSON.encode({'_id':key}, codec_options=mongo.codec_options)
        if document.decode()['_id'] != key:
            raise RuntimeError('MongoDB BSON support is unavailable')
    with redis.Redis(host='127.0.0.1', protocol=2) as client:
        if client.get_encoder().encode('notes') != b'notes':
            raise RuntimeError('Redis encoding support is unavailable')
    if ElementTree.fromstring(b'<dav/>', forbid_dtd=True).tag != 'dav':
        raise RuntimeError('DAV XML support is unavailable')
    if yaml.safe_load('openapi: 3.1.0')['openapi'] != '3.1.0':
        raise RuntimeError('OpenAPI YAML support is unavailable')
    # Hitch uses only the request signer. No AWS client, service catalogue,
    # credential provider or HTTP request is needed for this check.
    _, headers = S3._signed(dict(bucket='fixture',region='eu-west-2',owner='000000000000',
                                  key='OFFLINE',secret='offline fixture',session=''), 'HEAD', 'notes/a.txt')
    if not headers.get('Authorization','').startswith('AWS4-HMAC-SHA256 '):
        raise RuntimeError('S3 request signer unavailable')
