"""Extract our locally built MSI into a fresh directory and test its payload."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def verify(package, build, native=False, *, inspect_payload=None):
    if os.name!='nt':
        raise RuntimeError('MSI verification requires Windows')
    if not package.is_file() or not all((build/name).is_file() for name in
            ('Hitch.exe','HitchCLI.exe','HitchBridge.exe','EverythingMCP.exe')):
        raise ValueError('Provide a built MSI and its matching frozen build directory')
    if package.suffix.lower()!='.msi':
        raise ValueError('Expected an MSI package')
    with tempfile.TemporaryDirectory() as tmp:
        target=Path(tmp)
        subprocess.run([str(Path(os.environ['WINDIR'])/'System32/msiexec.exe'),'/a',
                        str(package.resolve()),'/qn','/norestart','TARGETDIR='+str(target)],
                       check=True,timeout=180,creationflags=subprocess.CREATE_NO_WINDOW)
        expected={p.relative_to(build) for p in build.rglob('*') if p.is_file()}
        actual={p.relative_to(target) for p in target.rglob('*') if p.is_file() and p.suffix.lower()!='.msi'}
        if expected!=actual:
            raise RuntimeError(f'{len(expected-actual)} files missing and {len(actual-expected)} extra files')
        if digest(target/'LICENSE.txt') != digest(Path(__file__).resolve().parents[1]/'LICENSE'):
            raise RuntimeError('Packaged project licence differs from LICENSE')
        if 'pystray' not in (target/'THIRD-PARTY-NOTICES.txt').read_text(encoding='utf-8'):
            raise RuntimeError('Third-party notices are missing')
        for path in expected:
            if path.suffix.lower() in ('.sqlite','.key','.emcp-backup','.env') or path.name=='.env':
                raise RuntimeError('Unexpected local data in package')
            if digest(build/path)!=digest(target/path):
                raise RuntimeError('Unexpected difference in '+str(path))
        print('Verified',len(expected),'files against the frozen build')
        if inspect_payload is not None:
            inspect_payload(target)
        command=[str(target/'Hitch.exe'),'--self-test']
        if native:
            command.append('--native-test')
        # Read errors only from this isolated run, never a previous user's log.
        env=dict(os.environ,TEMP=str(target),TMP=str(target),TMPDIR=str(target))
        try:
            subprocess.run(command,cwd=target,env=env,check=True,timeout=75,creationflags=subprocess.CREATE_NO_WINDOW)
        except subprocess.CalledProcessError:
            log=target/'hitch-self-test.log'
            if log.is_file():
                print(log.read_text(errors='replace')[-2000:],flush=True)
            raise
        print('Extracted application passed', 'including native checks' if native else 'basic checks')
        if native:
            subprocess.run([sys.executable,str(Path(__file__).with_name('check_package.py').resolve()),
                            str(target/'HitchCLI.exe')],check=True,timeout=240,creationflags=subprocess.CREATE_NO_WINDOW)
        print('MSI SHA-256',digest(package))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package',type=Path)
    parser.add_argument('build',type=Path)
    parser.add_argument('--native',action='store_true',help='Exercise the hidden tray and a temporary shortcut and vault entry')
    args=parser.parse_args()
    verify(args.package,args.build,args.native)
