"""Sign an already platform-signed release. Keep the private key offline."""
import argparse
import base64
import getpass
import hashlib
import json
from pathlib import Path
import sys
import time

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from everythingmcp.updates import payload, release_version, MAX_PACKAGE


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('package',type=Path)
    p.add_argument('version')
    p.add_argument('--encrypted-pem',required=True,type=Path)
    args=p.parse_args()
    release_version(args.version)
    platform={'.dmg':'darwin','.msi':'win32'}.get(args.package.suffix)
    if not platform or args.package.stem!='EverythingMCP-'+args.version:
        p.error('Name the release EverythingMCP-VERSION.msi or EverythingMCP-VERSION.dmg')
    size=args.package.stat().st_size
    if not 0<size<=MAX_PACKAGE:
        p.error('Unexpected package size')
    key=serialization.load_pem_private_key(args.encrypted_pem.read_bytes(),
        password=getpass.getpass('Release key password: ').encode())
    if not isinstance(key,Ed25519PrivateKey):
        p.error('An Ed25519 signing key is required')
    with args.package.open('rb') as handle:
        record=dict(platform=platform,version=args.version,size=size,
                    sha256=hashlib.file_digest(handle,'sha256').hexdigest(),expires=int(time.time())+30*86400)
    record['signature']=base64.b64encode(key.sign(payload(record))).decode()
    with (args.package.parent/(platform+'.json')).open('x',encoding='utf-8') as out:
        json.dump(record,out,indent=2)


if __name__=='__main__':
    main()
