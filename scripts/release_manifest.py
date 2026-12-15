"""Sign an already platform-signed release. Keep the private key offline."""
import argparse
import json
from pathlib import Path
import sys

from cryptography.hazmat.primitives import serialization

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.release_feed import ROOT, check_feed, passphrase, release_settings, signed_record, sha256


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('package',type=Path)
    p.add_argument('version')
    p.add_argument('--encrypted-pem',required=True,type=Path)
    p.add_argument('--sha256', help='Exact digest from check_release.py prepare on the native signing host')
    args=p.parse_args()
    settings=release_settings()
    digest=args.sha256 or input('Verified release SHA-256: ').strip()
    if sha256(args.package)!=digest:
        p.error('This package does not match the verified release')
    if (args.encrypted_pem.resolve().is_relative_to(args.package.parent.resolve()) or
            args.encrypted_pem.resolve().is_relative_to(ROOT)):
        p.error('Keep private keys outside the update directory and source checkout')
    key=serialization.load_pem_private_key(args.encrypted_pem.read_bytes(),
        password=passphrase('Release key password: ').encode())
    record=signed_record(args.package,args.version,digest,key,settings)
    platform=record['platform']
    directory=args.package.parent
    check_feed(settings,platform,args.version,digest,directory=directory,record=record)
    manifest=directory/(platform+'.json')
    with manifest.open('x',encoding='utf-8') as out:
        json.dump(record,out,indent=2)
    check_feed(settings,platform,args.version,digest,directory=directory)
    print('Verified the signed manifest and package through Hitch staging.',manifest)


if __name__=='__main__':
    main()
