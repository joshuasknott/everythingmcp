"""Record a scoped inbox and revocation in a fresh synthetic broker."""
from contextlib import closing
from pathlib import Path
import os
import secrets
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

from cryptography.fernet import Fernet
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
from everythingmcp.store import Store
from http_fixture import LiveServer

ASSETS = ROOT / 'marketing/assets'
SIZE = {'width': 1440, 'height': 900}


def record(directory, server, owner):
    with sync_playwright() as api, closing(api.chromium.launch()) as browser:
        ctx = browser.new_context(viewport=SIZE, record_video_size=SIZE, record_video_dir=directory,
                                  timezone_id='Europe/London', locale='en-GB')
        page = ctx.new_page()
        page.goto(server.base + '/#overview')
        page.locator('#ownerToken').fill(owner)
        page.locator('#loadOwner').click()
        page.locator('.access-matrix').wait_for()
        page.evaluate('document.fonts.ready')
        # Highlight the control about to be activated in the screen recording.
        page.evaluate("""() => document.styleSheets[0].insertRule(
            '.demo-focus {outline:4px solid #ffb200 !important; outline-offset:4px !important;}')""")

        def click(target, wait=1000):
            if isinstance(target, str):
                target = page.locator(target)
            target.scroll_into_view_if_needed()
            target.evaluate("node => node.classList.add('demo-focus')")
            page.wait_for_timeout(690)
            target.evaluate("node => node.classList.remove('demo-focus')")
            target.click()
            page.wait_for_timeout(wait)

        start = monotonic()
        page.screenshot(path=ASSETS / 'demo-poster.jpg', quality=91)
        page.wait_for_timeout(2400)
        click('#tab-accounts', 1600)
        click(page.get_by_role('button', name='Explore Work AI in Inbox'), 1700)
        page.locator('#q').press_sequentially('roadmap', delay=120)
        click('#search-submit')
        click(page.get_by_role('button', name='Open item', exact=True))
        page.locator('#detail textarea').press_sequentially('I can review the draft today.', delay=55)
        click(page.get_by_role('button', name='Request approval'))
        page.locator('#pending-badge').wait_for()
        click('#manage', 2100)
        click('#tab-access', 1100)
        click(page.locator('.grant-card', has_text='Work AI (demo)').get_by_role('button', name='Revoke'))
        click('#confirm-dialog-ok', 1700)
        click('#manage', 2300)
        assert page.locator('#pending-list').inner_text().startswith('No pending actions')
        assert 'revoked' in page.locator('#audit-list').inner_text()
        length = monotonic() - start
        ctx.close()
        return page.video.path(), length


def main():
    ffmpeg = shutil.which('ffmpeg') or next((ROOT/'video/node_modules/@remotion').glob(
        'compositor-*/ffmpeg' + ('.exe' if os.name == 'nt' else '')))
    with TemporaryDirectory() as tmp:
        store = Store(str(Path(tmp)/'demo.sqlite'), Fernet.generate_key(), demo=True)
        store.seed()
        store.create_grant('Research assistant', ['demo-work-gmail', 'demo-gdrive'],
                           ['search', 'read'], {'demo-work-gmail':['INBOX']})
        store.create_grant('Personal assistant', ['demo-personal-gmail'], ['search','read'])
        store.create_grant('Code reviewer', ['demo-github'], ['search','read','comment'])
        owner = secrets.token_urlsafe(32)
        with closing(LiveServer(store, owner)) as server:
            source, duration = record(tmp, server, owner)
        subprocess.run([ffmpeg, '-y', '-v', 'error', '-sseof', f'-{duration:.2f}', '-i', source,
                        '-an', '-c:v', 'libx264', '-crf', '17', '-pix_fmt', 'yuv420p',
                        '-movflags', '+faststart', ASSETS/'demo.mp4'], check=True)
        print(f'Demo recorded in {duration:.1f} seconds')


if __name__ == '__main__':
    main()
