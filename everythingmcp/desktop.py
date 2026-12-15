"""Single-user menu-bar app. Starting at login is an explicit tray preference."""
import os
import json
from pathlib import Path
import plistlib
import secrets
import socket
import sys
import subprocess
import tempfile
import threading
import time
import webbrowser

from cryptography.fernet import Fernet
import httpx
import uvicorn

from .backup import automatic_backup, restore_snapshot, upgrade_backup, _verify_db_and_key
from .oauth import CONFIG
from .server import STATIC, INFO, HitchServer, create_app
from .updates import stage_update
from .upstream import load_catalog
from .store import Store, SCHEMA_VERSION


def data_dir():
    if sys.platform == 'win32':
        return Path(os.environ['LOCALAPPDATA'])/'EverythingMCP'
    if sys.platform == 'darwin':
        return Path.home()/'Library/Application Support/EverythingMCP'
    raise RuntimeError('Use the CLI on this platform')


def startup_file():
    if sys.platform == 'win32':
        return Path(os.environ['APPDATA'])/'Microsoft/Windows/Start Menu/Programs/Startup/EverythingMCP.lnk'
    return Path.home()/'Library/LaunchAgents/app.everythingmcp.desktop.plist'


def _mac_login_entry(executable):
    return plistlib.dumps({'Label':'app.everythingmcp.desktop',
        'ProgramArguments':[str(executable),'--background'],'RunAtLoad':True})


def upgrade_mac_login(path, executable):
    """Only rewrite the exact opt-in item made by the old sibling bundle."""
    if executable.parts[-4:] != ('Hitch.app', 'Contents', 'MacOS', 'Hitch'):
        return False
    old = executable.parents[3]/'EverythingMCP.app/Contents/MacOS/EverythingMCP'
    previous = _mac_login_entry(old)
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size != len(previous):
            return False
        if path.read_bytes() != previous:
            return False
        with tempfile.TemporaryDirectory(dir=path.parent) as temporary:
            staged = Path(temporary)/path.name
            staged.write_bytes(_mac_login_entry(executable))
            staged.chmod(0o600)
            if path.is_symlink() or path.read_bytes() != previous:
                return False
            staged.replace(path)
        return True
    except OSError:
        # A missing, managed or read-only login item must not block startup.
        return False


def set_startup(enabled, *, destination=None):
    if not getattr(sys, 'frozen', False):
        raise RuntimeError('Start at login requires the installed app.')
    path = destination if destination is not None else startup_file()
    if not enabled:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True,exist_ok=True)
    if sys.platform == 'win32':
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        try:
            link = win32com.client.Dispatch('WScript.Shell').CreateShortcut(str(path))
            link.TargetPath = sys.executable
            link.Arguments = '--background'
            link.Save()
        finally:
            pythoncom.CoUninitialize()
    else:
        path.write_bytes(_mac_login_entry(sys.executable))


def credential_store():
    if sys.platform == 'win32':
        from keyring.backends.Windows import WinVaultKeyring as Backend
    else:
        from keyring.backends.macOS import Keyring as Backend
    return Backend()


def vault_key(db, *, create=True):
    backend = credential_store()
    value = backend.get_password('EverythingMCP', 'desktop-db-key')
    if not value:
        if not create or db.exists() or any((db.parent/'backups').glob('*.emcp-backup')):
            raise RuntimeError('The desktop database key is missing. Restore it from your recovery copy.')
        value = Fernet.generate_key().decode('ascii')
        backend.set_password('EverythingMCP','desktop-db-key',value)
        if backend.get_password('EverythingMCP','desktop-db-key') != value:
            raise RuntimeError('Could not confirm the database key in your system credential store.')
    return value.encode('ascii')


def load_oauth_apps(backend):
    for prefix in {p[0] for p in CONFIG.values()}:
        names = ['EMCP_'+prefix+'_CLIENT_'+suffix for suffix in ('ID','SECRET')]
        if any(name in os.environ for name in names):
            continue
        saved = backend.get_password('EverythingMCP', 'oauth-'+prefix)
        if saved:
            client_id, secret = json.loads(saved)
            os.environ.update(dict(zip(names, (client_id,secret))))


def setup_app(prefix):
    from tkinter import messagebox, simpledialog
    services = [pid for pid, config in CONFIG.items() if config[0] == prefix]
    if not services:
        raise RuntimeError('Unknown OAuth provider')
    callbacks = '\n'.join('http://127.0.0.1:8765/oauth/callback/'+pid for pid in services)
    client_id = simpledialog.askstring('Configure '+prefix, 'Register the callback for each service you use.\n\n'
        +callbacks+'\n\nEnter the OAuth application client ID.')
    if not client_id or not client_id.strip():
        return
    secret = simpledialog.askstring('Configure '+prefix, 'Enter the client secret. Saving replaces any previous '+prefix+
        ' application in the system credential store.',show='*')
    if secret and secret.strip():
        credential_store().set_password('EverythingMCP','oauth-'+prefix,json.dumps([client_id.strip(),secret.strip()]))
        messagebox.showinfo('Hitch','Application saved. Quit and reopen Hitch to use these credentials.')


def recover(root, db):
    from tkinter import filedialog, messagebox
    snapshot = filedialog.askopenfilename(title='Recover encrypted backup',initialdir=root/'backups',
        filetypes=[('Hitch backup','*.emcp-backup')])
    if not snapshot:
        return
    key = vault_key(db,create=False)
    target = root/('recovered-'+secrets.token_hex(5)+'.sqlite')
    restore_snapshot(snapshot,key,target)
    messagebox.showinfo('Recovered a separate database',
        f'{target}\n\nAll recovered grants, pending actions and event signing keys were invalidated. '
        'To use this copy, quit Hitch, keep your current desktop.sqlite in a safe location, '
        'then rename the recovered file to desktop.sqlite and reopen the app.')
    webbrowser.open(root.as_uri())


class LocalServer:
    def __init__(self, db, key=None, port=8765, demo=False, catalog=None, *, live_writes=False):
        # Reserve the port before first-run key generation. A second launcher
        # must never create a competing key for the same installation.
        self.sock = socket.socket()
        try:
            if sys.platform=='win32':
                self.sock.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
            else:
                # Permit a restart on the same loopback port while previous
                # TCP connections finish TIME_WAIT. Reserve the listener now
                # so a second live instance cannot bind before vault setup.
                self.sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            self.sock.bind(('127.0.0.1',port))
            self.sock.listen(128)
        except OSError:
            self.sock.close()
            raise RuntimeError('The dashboard port is busy. Quit the other broker and reopen Hitch.') from None
        try:
            self.owner = secrets.token_urlsafe(36)
            self.key = key if key is not None else vault_key(db)
            if Path(db).exists():
                version=_verify_db_and_key(db,self.key)
                if version<SCHEMA_VERSION and not demo:
                    upgrade_backup(db,self.key,Path(db).parent/'backups',version,SCHEMA_VERSION)
            self.store = Store(str(db), self.key, demo=demo, catalog=catalog, live_writes=live_writes and not demo)
            if demo and self.store.has_mode('live'):
                raise RuntimeError('Use a separate database for the demo')
            if demo:
                self.store.seed()
            elif self.store.has_mode('demo'):
                raise RuntimeError('Unexpected demo data in desktop database')
            self.store.purge_expired(vacuum=False)
        except Exception:
            self.sock.close()
            raise
        self.url = 'http://127.0.0.1:' + str(self.sock.getsockname()[1])
        config = uvicorn.Config(create_app(self.store,self.owner,self.url),log_config=None,access_log=False,
                                proxy_headers=False,loop='asyncio',http='h11',ws='none')
        self.server = HitchServer(config)
        self.thread = threading.Thread(target=self.server.run,kwargs={'sockets':[self.sock]},daemon=True)

    def __enter__(self):
        self.thread.start()
        deadline=time.monotonic()+12
        while self.thread.is_alive() and not self.server.started and time.monotonic()<deadline:
            time.sleep(.03)
        if not self.server.started:
            self.close()
            raise RuntimeError('Local service could not start')
        return self

    def close(self):
        self.server.should_exit=True
        self.thread.join(timeout=10)
        self.sock.close()

    def __exit__(self,*_):
        self.close()


def tray_image():
    from PIL import Image
    png = STATIC/'ui/assets/tray.png'
    if not png.is_file():
        png = STATIC.parent/'marketing/assets/brand.png'
    with Image.open(png) as image:
        return image.convert('RGBA')


def smoke(*, native=False):
    # No user database, real startup folder, browser or clipboard access.
    from .sources.selfcheck import check_dependencies
    check_dependencies()
    import pystray
    import pyperclip
    import tkinter
    credential_store()  # Construct only. Never read or write credentials in a smoke test.
    if sys.platform=='win32':
        import win32com.client
        import win32timezone  # imported dynamically by pywin32 on vault reads
    tray_image()
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp)/'test.sqlite'
        key = Fernet.generate_key()
        with LocalServer(db,key,port=0,demo=True) as broker, httpx.Client(base_url=broker.url,trust_env=False) as client:
            for url in ['/','/ui/app.js','/ui/assets/brand.svg','/healthz']:
                client.get(url).raise_for_status()
            snap = client.post('/api/owner/snapshot',headers={'Authorization':'Bearer '+broker.owner},json={})
            if len(snap.json()['accounts']) != 7:
                raise RuntimeError('Unexpected dashboard state')
            backup = automatic_backup(db,key,Path(tmp)/'backups')
            restore_snapshot(backup,key,Path(tmp)/'copy.sqlite')
            if native:
                check_native(Path(tmp),broker,db,key)


def check_native(root, broker, db, key):
    import logging
    if not getattr(sys,'frozen',False):
        raise RuntimeError('Use a packaged build for the native check')
    # A random service prevents any interaction with the real keyring entry.
    backend=credential_store()
    service='Hitch test '+secrets.token_hex(18)
    username='synthetic'
    value=key.decode('ascii')
    backend.set_password(service,username,value)
    try:
        if backend.get_password(service,username)!=value:
            raise RuntimeError('Test key round trip failed')
    finally:
        backend.delete_password(service,username)
    if backend.get_password(service,username) is not None:
        raise RuntimeError('Test credential was not removed')
    shortcut=root/('test.lnk' if sys.platform=='win32' else 'test.plist')
    set_startup(True,destination=shortcut)
    if sys.platform=='win32':
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        try:
            link=win32com.client.Dispatch('WScript.Shell').CreateShortcut(str(shortcut))
            args=[link.TargetPath,link.Arguments]
            del link
        finally:
            pythoncom.CoUninitialize()
    else:
        args=plistlib.loads(shortcut.read_bytes())['ProgramArguments']
    # Shell links expand 8.3 paths such as RUNNER~1 into their long spelling.
    if not Path(args[0]).samefile(sys.executable) or args[1:]!=['--background']:
        raise RuntimeError('Startup entry points to an unexpected executable')
    set_startup(False,destination=shortcut)
    if shortcut.exists():
        raise RuntimeError('Startup entry was not removed')
    class NativeErrors(logging.Handler):
        failed = False

        def emit(self, record):
            self.failed = True

    # Some pystray backends catch an exception in the native run loop, log
    # it and return normally. Treat that as a failed packaged application.
    errors = NativeErrors(logging.ERROR)
    logger = logging.getLogger('pystray')
    logger.addHandler(errors)
    try:
        run_tray(broker,root,db,key,check_only=True)
        if errors.failed:
            raise RuntimeError('An error occurred in the native tray event loop')
    finally:
        logger.removeHandler(errors)
        errors.close()


def run_tray(broker, root, db, key, *, check_only=False):
    import pyperclip
    import pystray
    from pystray import Menu, MenuItem
    stop = threading.Event()
    copied = threading.Event()
    feed = Path(__file__).with_name('update-feed.json')
    updates = root/'updates'
    update_status = ['Updates disabled for this build']
    if feed.is_file():
        update_status[0] = 'Checking for updates…'

    def open_dashboard():
        webbrowser.open(broker.url + '/#overview')

    def review():
        webbrowser.open(broker.url + '/#activity')

    def copy_owner():
        # Copy only on a deliberate menu selection. Never send the token in a URL.
        pyperclip.copy(broker.owner)
        copied.set()
        def expire():
            if pyperclip.paste()==broker.owner:
                pyperclip.copy('')
        timer = threading.Timer(45,expire)
        timer.daemon = True
        timer.start()

    def quit_app(icon):
        stop.set()
        icon.stop()

    def show_folder():
        webbrowser.open(root.as_uri())

    def dialog(*args):
        base = [sys.executable] if getattr(sys,'frozen',False) else [sys.executable,sys.argv[0]]
        subprocess.Popen([*base,*args],env={k:v for k,v in os.environ.items() if not k.startswith('EMCP_')})

    def provider_entry(prefix):
        return MenuItem(prefix.title(),lambda:dialog('--oauth-app',prefix))

    menu = Menu(
        MenuItem('Open Hitch', open_dashboard, default=True),
        MenuItem('Review approvals', review),
        MenuItem('Copy owner token (45 seconds)', copy_owner),
        Menu.SEPARATOR,
        MenuItem('Configure OAuth apps',Menu(*(provider_entry(p) for p in ('GOOGLE','MICROSOFT','GITHUB'))),
                 enabled=not broker.store.demo),
        MenuItem('Start at login', lambda: set_startup(not startup_file().exists()),
                 checked=lambda _:not check_only and startup_file().exists(),
                 enabled=bool(getattr(sys,'frozen',False)) and not broker.store.demo),
        MenuItem('Show data and backups', show_folder),
        MenuItem('Recover a backup copy…', lambda: dialog('--recover'), enabled=not broker.store.demo),
        MenuItem(lambda _:update_status[0],lambda:webbrowser.open(updates.as_uri()),
                 enabled=lambda _:updates.is_dir()),
        MenuItem('Quit Hitch', quit_app)
    )
    icon = pystray.Icon('Hitch',tray_image(),'Hitch',menu)

    def on_ui_thread(action, *args):
        if sys.platform == 'darwin':
            # pystray signals readiness on a worker before NSApplication.run.
            # AppKit must have entered its main loop before we show or stop
            # the status item. Defer later menu mutations there as well.
            from PyObjCTools import AppHelper
            AppHelper.callAfter(action, *args)
        else:
            action(*args)

    def approvals():
        previous = set()
        revision = None
        while not stop.wait(2):
            if revision == broker.store.revision:
                continue
            revision = broker.store.revision
            try:
                with broker.store.db() as db:
                    pending = {row[0] for row in db.execute("""
                        SELECT p.id FROM pending p JOIN active_grants g ON g.id=p.grant_id
                        WHERE p.state='pending' AND p.expires>unixepoch()
                        UNION ALL SELECT t.id FROM hitch_tasks t JOIN active_grants g ON g.id=t.grant_id
                        WHERE t.state='awaiting_approval' AND t.review_until>unixepoch()""")}
                notify = bool(pending - previous)
                previous = pending
                if notify and icon.HAS_NOTIFICATION:
                    icon.notify('Choose Review approvals in the Hitch menu.', 'Hitch needs your approval')
            except Exception:
                # Notifications are best effort. The originating client also gets the review URL.
                continue

    def maintenance():
        next_update = 0
        while not stop.is_set():
            try:
                automatic_backup(db,key,root/'backups')
                broker.store.purge_expired(vacuum=False)
                on_ui_thread(setattr, icon, 'title', 'Hitch')
            except Exception:
                on_ui_thread(setattr, icon, 'title', 'Hitch · Backup or cleanup failed')
            if not broker.thread.is_alive():
                on_ui_thread(setattr, icon, 'title', 'Hitch · Service stopped')
                break
            if not broker.store.demo and feed.is_file() and time.monotonic()>=next_update:
                try:
                    package = stage_update(json.loads(feed.read_text(encoding='utf-8')),INFO['version'],updates)
                    update_status[0] = ('Show downloaded '+package.name) if package else 'Hitch is current'
                    next_update = time.monotonic()+86400
                except Exception:
                    update_status[0] = 'Update check failed · Will retry'
                on_ui_thread(icon.update_menu)
            stop.wait(3600)

    def show_or_test(icon):
        if check_only:
            # Exercise the native message loop and menu while keeping the
            # icon hidden. No startup, updates or other user actions run.
            icon.update_menu()
            quit_app(icon)
            return
        icon.visible=True
        threading.Thread(target=maintenance,daemon=True).start()
        threading.Thread(target=approvals,daemon=True).start()
        if '--background' not in sys.argv:
            open_dashboard()

    def ready(icon):
        on_ui_thread(show_or_test, icon)

    try:
        icon.run(setup=ready)
        if check_only and not stop.is_set():
            raise RuntimeError('Tray setup failed')
    finally:
        stop.set()
        if copied.is_set() and pyperclip.paste() == broker.owner:
            pyperclip.copy('')


def main():
    if '--self-test' in sys.argv:
        try:
            smoke(native='--native-test' in sys.argv)
        except Exception:
            if not getattr(sys,'frozen',False):
                raise
            import traceback
            (Path(tempfile.gettempdir())/'hitch-self-test.log').write_text(traceback.format_exc())
            raise SystemExit(1)
        return
    try:
        if sys.argv[1:] == ['--demo']:
            with tempfile.TemporaryDirectory(prefix='hitch-demo-') as tmp:
                root = Path(tmp)
                db = root/'sample.sqlite'
                with LocalServer(db,key=Fernet.generate_key(),demo=True) as broker:
                    run_tray(broker,root,db,broker.key)
            return
        root=data_dir()
        root.mkdir(parents=True,exist_ok=True,mode=0o700)
        db=root/'desktop.sqlite'
        if sys.argv[1:] == ['--recover']:
            return recover(root,db)
        if len(sys.argv)==3 and sys.argv[1]=='--oauth-app':
            return setup_app(sys.argv[2])
        load_oauth_apps(credential_store())
        catalog=root/'connectors.json'
        with LocalServer(db,catalog=load_catalog(catalog if catalog.is_file() else None),
                         live_writes=sys.argv[1:]==['--enable-live-writes']) as broker:
            if sys.platform == 'darwin' and getattr(sys,'frozen',False):
                upgrade_mac_login(startup_file(), Path(sys.executable))
            run_tray(broker,root,db,broker.key)
    except Exception as exc:
        from tkinter import messagebox
        messagebox.showerror('Hitch',str(exc) if isinstance(exc,RuntimeError) else 'Could not start. Check your keychain and local data directory.')
