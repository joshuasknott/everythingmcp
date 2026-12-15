"""Run in desktop/ with bdist_msi on Windows or bdist_dmg on macOS."""
from pathlib import Path
import json
import os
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
notices = icon.parent / 'THIRD-PARTY-NOTICES.txt'
desktop_notices(notices)

options = {
    'build_exe': {
        'packages': ['everythingmcp','uvicorn','mcp','pystray','keyring.backends',
                     'httpx','jsonschema_specifications','anyio','starlette','multipart',
                     'python_multipart','pydantic','cryptography','certifi','httpcore'],
        'includes': ['win32com.client','pythoncom','win32api','pywintypes','win32timezone'] if windows else ['AppKit','Foundation','PyObjCTools.AppHelper'],
        'excludes': ['playwright', 'test', 'pytest', 'numpy', 'tkinter.test'],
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
feed = os.environ.get('EMCP_UPDATE_BASE')
public_key = os.environ.get('EMCP_UPDATE_PUBLIC_KEY')
if feed or public_key:
    from everythingmcp.updates import validate_config
    config = {'base':feed,'key':public_key}
    validate_config(config)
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
        'plist_items':[('CFBundleIdentifier','app.everythingmcp.desktop'),('LSUIElement',True)],
    }
    options['bdist_dmg'] = {'applications_shortcut':True}
    if os.getenv('EMCP_MAC_SIGN_IDENTITY'):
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
      author='Hitch', license='MIT', options=options, executables=executables)
