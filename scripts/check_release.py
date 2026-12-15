"""Check a signed Hitch release. Never publishes or installs a package."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from everythingmcp import __version__
from scripts import verify_dmg, verify_msi
from scripts.release_feed import (ROOT, EXTENSIONS, check_embedded, check_feed, generate_key,
                                  package_name, passphrase, release_settings, sha256)


def check_windows(path, publisher):
    if not re.fullmatch('[0-9a-fA-F]{40}', publisher):
        raise ValueError('Use the trusted Windows signing certificate thumbprint')
    powershell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    # The path is data. Only a fixed command runs under Windows PowerShell.
    command = """
$ErrorActionPreference = 'Stop'
$sig = Get-AuthenticodeSignature -LiteralPath $env:HITCH_RELEASE_PATH
if ($sig.Status -ne 'Valid' -or $sig.SignatureType -ne 'Authenticode' -or
    $sig.SignerCertificate.Thumbprint -ne $env:HITCH_RELEASE_PIN -or
    $null -eq $sig.TimeStamperCertificate) { throw 'Invalid signature, publisher or timestamp' }
"""
    # A parent pwsh 7 PSModulePath can shadow the Windows PowerShell 5.1
    # security module. Use the trusted system module directory explicitly.
    env = {k:v for k,v in os.environ.items() if k.upper() in {
        'SYSTEMROOT','WINDIR','SYSTEMDRIVE','USERPROFILE','APPDATA','LOCALAPPDATA',
        'PROGRAMFILES','PROGRAMDATA','TMP','TEMP'}}
    env.update(PSModulePath=str(powershell.parent / 'Modules'),
               HITCH_RELEASE_PATH=str(path),HITCH_RELEASE_PIN=publisher)
    subprocess.run([str(powershell), '-NoProfile', '-NonInteractive', '-Command', command],
                   env=env,
                   check=True, timeout=120)


def check_apple(path, team, *, image=False):
    if not re.fullmatch('[A-Z0-9]{10}',team):
        raise ValueError('Use the expected Apple Developer Team ID')
    requirement = (f'anchor apple generic and certificate leaf[subject.OU] = "{team}" '
                   'and certificate leaf[field.1.2.840.113635.100.6.1.13] exists')
    if not image:
        requirement += ' and identifier "app.everythingmcp.desktop"'
    subprocess.run(['/usr/bin/codesign','--verify','--strict','--deep','-R='+requirement,str(path)],
                   check=True, timeout=180)
    if image:
        subprocess.run(['/usr/bin/xcrun','stapler','validate',str(path)],check=True,timeout=120)
        subprocess.run(['/usr/sbin/spctl','--assess','--type','open','--context',
                        'context:primary-signature',str(path)],check=True,timeout=120)


def check_version(cli, version):
    run = subprocess.run([str(cli), '--version'],check=True,capture_output=True,text=True,timeout=30)
    if run.stdout.strip() != 'Hitch ' + version:
        raise ValueError('Version inside the package differs from the release')


def prepare(package, destination, publisher, *, build=None):
    """Verify trust before extraction, then check signed contents before launching."""
    settings = release_settings()
    version = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))['project']['version']
    if version != __version__:
        raise ValueError('Project and broker versions differ')
    system = sys.platform
    name = package_name(system, version)
    if package.suffix != EXTENSIONS[system] or destination.exists():
        raise ValueError('Provide the native package and a new empty destination path')
    digest = sha256(package)
    if system == 'win32':
        if not build:
            raise ValueError('Supply --build with the matching signed frozen directory')
        check_windows(package, publisher)

        def inspect(root):
            check_embedded(root, settings)
            for exe in ('Hitch.exe','HitchCLI.exe','HitchBridge.exe','EverythingMCP.exe'):
                check_windows(root / exe, publisher)
            check_version(root / 'HitchCLI.exe',version)

        verify_msi.verify(package, build, native=True, inspect_payload=inspect)
    else:
        check_apple(package, publisher, image=True)

        def inspect(app):
            check_apple(app,publisher)
            check_embedded(app / 'Contents/Resources',settings)
            check_version(app / 'Contents/MacOS/HitchCLI',version)

        verify_dmg.verify(package, native=True, inspect_payload=inspect)

    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    target = destination / name
    with package.open('rb') as source, target.open('xb') as out:
        shutil.copyfileobj(source,out)
    if sha256(target) != digest:
        raise ValueError('Release changed while it was being checked. Discard this copy.')
    print(f'Checked {name} for {system}. Transfer this digest separately to the offline signer.')
    print(digest)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action',required=True)
    key = actions.add_parser('keygen',help='Create an encrypted offline key outside the repository')
    key.add_argument('path',type=Path)
    package = actions.add_parser('prepare',help='Check publisher and actual payload on the build host')
    package.add_argument('package',type=Path)
    package.add_argument('directory',type=Path)
    package.add_argument('--publisher',required=True,help='Windows certificate thumbprint or Apple Team ID')
    package.add_argument('--build',type=Path,help='Matching frozen build directory on Windows')
    feed = actions.add_parser('verify',help='Replay either a local directory or the configured HTTPS feed')
    source = feed.add_mutually_exclusive_group(required=True)
    source.add_argument('--directory',type=Path)
    source.add_argument('--published',action='store_true',help='Download and stage from EMCP_UPDATE_BASE')
    feed.add_argument('--platform',required=True,choices=EXTENSIONS)
    feed.add_argument('--version',default=__version__)
    feed.add_argument('--sha256',required=True,help='Expected digest from prepare')
    args = parser.parse_args()
    if args.action == 'keygen':
        phrase = passphrase('New release key passphrase: ')
        if phrase != passphrase('Repeat passphrase: '):
            parser.error('Passphrases must match')
        print('EMCP_UPDATE_PUBLIC_KEY=' + generate_key(args.path,phrase))
    elif args.action == 'prepare':
        prepare(args.package.absolute(),args.directory,args.publisher,build=args.build)
    else:
        check_feed(release_settings(),args.platform,args.version,args.sha256,directory=args.directory)
        print('Verified the signed feed and staged the exact expected package in a temporary folder.')


if __name__ == '__main__':
    main()
