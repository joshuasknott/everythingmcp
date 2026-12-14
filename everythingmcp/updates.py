"""Stage only authenticated, newer packages for the current desktop platform."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
import httpx

MAX_PACKAGE = 300_000_000


def release_version(value):
    if not isinstance(value,str) or not re.fullmatch(r'(0|[1-9]\d{0,4})(\.(0|[1-9]\d{0,4})){2}',value):
        raise ValueError('Invalid desktop version')
    return tuple(map(int,value.split('.')))


def payload(record):
    return json.dumps(record,sort_keys=True,separators=(',',':')).encode('ascii')


def chunks(client,url,limit):
    size = 0
    with client.stream('GET',url,headers={'Accept-Encoding':'identity'}) as response:
        response.raise_for_status()
        for data in response.iter_bytes(65536):
            size += len(data)
            if size > limit:
                raise ValueError('Update exceeds size limit')
            yield data


def validate_config(settings):
    base = settings['base']
    parsed = urlsplit(base)
    if (parsed.scheme!='https' or not parsed.hostname or parsed.username is not None
            or parsed.query or parsed.fragment or '\\' in base or not base.endswith('/')):
        raise ValueError('Updates require a fixed HTTPS directory')
    return Ed25519PublicKey.from_public_bytes(base64.b64decode(settings['key'],validate=True))


def stage_update(settings, current, folder, *, system=sys.platform, transport=None):
    key = validate_config(settings)
    base = settings['base']
    ext = {'win32':'msi','darwin':'dmg'}[system]
    with httpx.Client(trust_env=False,follow_redirects=False,timeout=20,transport=transport) as client:
        record = json.loads(b''.join(chunks(client,base+system+'.json',16384)))
        signature = base64.b64decode(record.pop('signature'),validate=True)
        key.verify(signature,payload(record))
        if record['platform']!=system or not time.time()<record['expires']<=time.time()+32*86400:
            raise ValueError('Stale or incompatible update')
        version = record['version']
        if release_version(version)<=release_version(current):
            return None
        if not 0<record['size']<=MAX_PACKAGE:
            raise ValueError('Invalid package size')
        name = ('Hitch' if release_version(version)>=(2,0,0) else 'EverythingMCP') + f'-{version}.{ext}'
        folder = Path(folder)
        folder.mkdir(parents=True,exist_ok=True,mode=0o700)
        dest = folder/name
        if dest.is_file() and not dest.is_symlink() and dest.stat().st_size==record['size']:
            with dest.open('rb') as handle:
                if hashlib.file_digest(handle,'sha256').hexdigest()==record['sha256']:
                    return dest
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            path = Path(tmp)/name
            digest = hashlib.sha256()
            with path.open('xb') as handle:
                for part in chunks(client,base+name,record['size']):
                    digest.update(part)
                    handle.write(part)
            if path.stat().st_size!=record['size'] or digest.hexdigest()!=record['sha256']:
                raise ValueError('Package integrity check failed')
            os.replace(path,dest)
        return dest
