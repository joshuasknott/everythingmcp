"""Prepare a verified CI build for download. No signing, publishing or uploads."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import tomllib


ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))['project']['version']


def collect(platform, commit, destination):
    if not re.fullmatch('[0-9a-f]{40}', commit):
        raise ValueError('Provide the full Git commit of the source')
    if platform == 'Python':
        packages = [ROOT / 'dist' / f'everythingmcp-{VERSION}{suffix}'
                    for suffix in ('-py3-none-any.whl', '.tar.gz')]
    else:
        pattern = 'dist/*.msi' if platform == 'Windows' else 'build/*.dmg'
        packages = list((ROOT / 'desktop').glob(pattern))
        if len(packages) != 1:
            raise ValueError('Build in a clean checkout with exactly one installer')
    destination.mkdir(parents=True, exist_ok=False)
    for package in packages:
        if package.is_symlink() or not package.is_file() or package.stat().st_size == 0:
            raise ValueError('Expected a nonempty package')
        name = f'Hitch-{VERSION}.dmg' if platform == 'macOS' else package.name
        shutil.copyfile(package, destination / name)
    shutil.copyfile(ROOT / 'LICENSE', destination / 'LICENSE.txt')
    guide = (ROOT / 'desktop/START-HERE.md').read_text(encoding='utf-8')
    guide = guide.replace('/blob/main/', '/blob/' + commit + '/').replace(
        'everythingmcp#live-provider-setup', f'everythingmcp/tree/{commit}#live-provider-setup')
    (destination / 'START-HERE.md').write_text(guide, encoding='utf-8', newline='\n')
    (destination / 'BUILD.txt').write_text(
        f'Hitch {VERSION} · {platform} · unsigned development build\n'
        f'https://github.com/joshuasknott/everythingmcp/commit/{commit}\n',
        encoding='utf-8', newline='\n')
    checks = []
    for path in sorted(destination.iterdir()):
        with path.open('rb') as handle:
            digest = hashlib.file_digest(handle, 'sha256').hexdigest()
        checks.append(f'{digest}  {path.name}\n')
    (destination / 'SHA256SUMS').write_text(''.join(checks), encoding='utf-8', newline='\n')
    print(''.join(checks), end='')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('platform', choices=('Windows', 'macOS', 'Python'))
    parser.add_argument('--commit', default=os.environ.get('GITHUB_SHA', ''))
    parser.add_argument('--output', type=Path, default=ROOT / 'dist' / 'download')
    args = parser.parse_args()
    collect(args.platform, args.commit, args.output)
