"""Verify a built Hitch DMG and run a private copy of its application."""
import argparse
import hashlib
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile


def verify(image, native=False, *, inspect_payload=None):
    if sys.platform != 'darwin' or image.suffix != '.dmg' or not image.is_file():
        raise SystemExit('Provide a Hitch disk image on macOS.')
    subprocess.run(['hdiutil', 'verify', str(image)], check=True, timeout=120)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        mounted = root / 'mount'
        mounted.mkdir()
        dest = root / 'Applications' / 'Hitch.app'
        dest.parent.mkdir()
        subprocess.run(['hdiutil', 'attach', '-readonly', '-nobrowse', '-noautoopen',
                        '-mountpoint', str(mounted), str(image)], check=True, timeout=120)
        try:
            source = mounted / 'Hitch.app'
            if source.is_symlink() or not source.is_dir():
                raise RuntimeError('The disk image has no Hitch application')
            subprocess.run(['ditto', str(source), str(dest)], check=True, timeout=90)
        finally:
            subprocess.run(['hdiutil', 'detach', str(mounted)], check=True, timeout=60)
        bundle = dest / 'Contents'
        settings = plistlib.loads((bundle / 'Info.plist').read_bytes())
        if settings['CFBundleIdentifier'] != 'app.everythingmcp.desktop' or not settings['LSUIElement']:
            raise RuntimeError('Unexpected background application identity')
        programs = bundle / 'MacOS'
        for name in ('Hitch', 'HitchCLI', 'HitchBridge'):
            if not os.access(programs / name, os.X_OK):
                raise RuntimeError(f'{name} is missing or not executable')
        notices = next(bundle.rglob('THIRD-PARTY-NOTICES.txt'))
        if 'pystray' not in notices.read_text(encoding='utf-8'):
            raise RuntimeError('Third-party notices are missing')
        print('Verified the copied app bundle, executables and notices.', flush=True)
        if inspect_payload is not None:
            inspect_payload(dest)
        command = [str(programs / 'Hitch'), '--self-test']
        if native:
            command.append('--native-test')
        env = dict(os.environ, TMPDIR=tmp, TEMP=tmp, TMP=tmp)
        for attempt in range(3 if native else 1):
            result = subprocess.run(command, env=env, cwd=root, capture_output=True, timeout=90)
            if result.returncode or b'Traceback (most recent call last)' in result.stderr:
                print(result.stderr.decode(errors='replace')[-2000:], flush=True)
                log = root / 'hitch-self-test.log'
                if log.is_file():
                    print(log.read_text(errors='replace')[-2000:], flush=True)
                raise RuntimeError('The application reported a native startup or shutdown error')
            print('Application self-test passed.', attempt + 1, 'Native checks enabled:', native, flush=True)
        subprocess.run([sys.executable, str(Path(__file__).with_name('check_package.py').resolve()),
                        str(programs / 'HitchCLI')], check=True, timeout=240)
    with image.open('rb') as stream:
        print('DMG SHA-256', hashlib.file_digest(stream, 'sha256').hexdigest())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('--native', action='store_true', help='Try a temporary Keychain item, login plist and hidden tray')
    args = parser.parse_args()
    verify(args.image.resolve(), args.native)
