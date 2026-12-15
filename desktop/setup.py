"""Run in desktop/ with bdist_msi on Windows or bdist_dmg on macOS."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tomllib

from cx_Freeze import Executable, setup
from PIL import Image

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
version = tomllib.loads((root/'pyproject.toml').read_text())['project']['version']
windows = sys.platform == 'win32'
icon = Path('build') / ('hitch.ico' if windows else 'hitch.icns')
icon.parent.mkdir(exist_ok=True)
with Image.open(root/'marketing/assets/brand.png') as mark:
    mark.save(icon)
from scripts.license_inventory import desktop_notices
from scripts.release_feed import release_settings
notices = icon.parent / 'THIRD-PARTY-NOTICES.txt'
desktop_notices(notices)
if not any(line.startswith('psycopg-binary ') for line in notices.read_text(encoding='utf-8').splitlines()):
    raise RuntimeError('The desktop notices are missing the PostgreSQL binary driver.')

options = {
    'build_exe': {
        'packages': ['everythingmcp','uvicorn','mcp','pystray','keyring.backends',
                     'httpx','jsonschema_specifications','anyio','starlette','multipart',
                     'psycopg','psycopg_binary','pymysql','pymongo','bson','dns','redis',
                     'defusedxml','botocore','jmespath','yaml',
                     'python_multipart','pydantic','cryptography','certifi','httpcore'],
        'includes': ['win32com.client','pythoncom','win32api','pywintypes','win32timezone'] if windows else ['AppKit','Foundation','PyObjCTools.AppHelper'],
        'excludes': ['playwright', 'test', 'pytest', 'numpy', 'tkinter.test'],
        # Hitch uses only the SigV4 signer. Keep the Python modules in
        # library.zip to avoid copying the entire AWS service catalogue.
        'zip_include_packages': ['botocore'],
        'include_files': [
            (root/'LICENSE','LICENSE.txt'),
            (notices,'THIRD-PARTY-NOTICES.txt'),
            (root/'static','lib/everythingmcp/static'),
            (root/'everythingmcp/schema.sql','lib/everythingmcp/schema.sql'),
            (root/'everythingmcp/migrations','lib/everythingmcp/migrations'),
            (root/'marketing/assets/brand.png','lib/everythingmcp/static/ui/assets/tray.png'),
        ],
        'include_msvcr': windows,
    },
}
commands = {}
config = release_settings(required=False)
for previous in icon.parent.glob('exe.*/lib/everythingmcp/update-feed.json'):
    if not config or json.loads(previous.read_bytes()) != config:
        raise ValueError('The frozen build uses different update settings. Build from a clean checkout.')
if config:
    settings = Path('build/update-feed.json')
    settings.write_text(json.dumps(config),encoding='utf-8')
    options['build_exe']['include_files'].append((settings,'lib/everythingmcp/update-feed.json'))
if windows:
    options['bdist_msi'] = {
        'upgrade_code':'{805E074B-4627-4F1C-BCDC-B964158B21AF}',
        'initial_target_dir':r'[LocalAppDataFolder]Programs\EverythingMCP',
        'directories':[('ProgramMenuFolder','TARGETDIR','.')],
        'all_users':False, 'add_to_path':False,
        'install_icon':str(icon),
    }
else:
    options['bdist_mac'] = {
        'bundle_name':'Hitch',
        'iconfile':str(icon),
        'plist_items':[('CFBundleIdentifier','app.everythingmcp.desktop'),('LSUIElement',True),
                       ('CFBundleShortVersionString',version)],
    }
    options['bdist_dmg'] = {'applications_shortcut':True}
    if os.getenv('EMCP_MAC_SIGN_IDENTITY'):
        from cx_Freeze import bdist_mac

        class SignedMac(bdist_mac):
            # In 8.7.4 the default signing command ignores nonzero results and
            # verifies without failing the build. Keep its inside-out order.
            def _codesign_file(self, file_path):
                subprocess.run(['/usr/bin/codesign', '--force', '--sign', self.codesign_identity,
                                '--timestamp', '--options', 'runtime', file_path], check=True, timeout=180)

            def _verify_signature(self):
                self._codesign_file(self.bundle_dir)
                subprocess.run(['/usr/bin/codesign', '--verify', '--deep', '--strict', self.bundle_dir],
                               check=True, timeout=180)

        commands['bdist_mac'] = SignedMac
        options['bdist_mac'].update(codesign_identity=os.environ['EMCP_MAC_SIGN_IDENTITY'],
            codesign_options='runtime',codesign_timestamp=True,codesign_verify=True)
executables = [
    Executable('launch.py', target_name='Hitch', base='gui' if windows else None,
               icon=str(icon) if windows else None, shortcut_name='Hitch' if windows else None,
               shortcut_dir='ProgramMenuFolder' if windows else None),
    # ACP needs actual stdio handles even when the tray is a Windows GUI app.
    Executable('bridge_launch.py', target_name='HitchBridge'),
    Executable('cli_launch.py', target_name='HitchCLI'),
]
if windows:
    # Existing opt-in login shortcuts still target this path after an MSI upgrade.
    executables.append(Executable('launch.py', target_name='EverythingMCP', base='gui', icon=str(icon)))
setup(name='Hitch', version=version, description='Connect your apps to accounts, agents and tools',
      author='Hitch', license='MIT', options=options, executables=executables, cmdclass=commands)
