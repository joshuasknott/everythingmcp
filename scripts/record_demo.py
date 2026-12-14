"""Record a real Hitch permission change and MCP approval with disposable demo data.

Requires Playwright 1.65+, Chromium and FFmpeg. Use --check to exercise the
workflow without recording or changing the website.
"""
import argparse
import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

from cryptography.fernet import Fernet
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from playwright.async_api import async_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
from everythingmcp import registry, samples
from everythingmcp.store import Store
from http_fixture import LiveServer

ASSETS = ROOT / 'marketing/assets'
SIZE = {'width': 1280, 'height': 960}


def timestamp(seconds):
    minutes, millis = divmod(round(seconds * 1000), 60_000)
    hours, minutes = divmod(minutes, 60)
    return f'{hours:02d}:{minutes:02d}:{millis / 1000:06.3f}'


async def request_reply(session):
    async def call(name, **arguments):
        response = await session.call_tool(name, arguments)
        if response.isError:
            raise RuntimeError(f'Demo request failed at {name}')
        return json.loads(response.content[0].text)

    await session.initialize()
    connections = await call('discover')
    agent, = connections['agents']
    tool, = connections['tools']
    assert agent['label'] == 'Antigravity (demo)' and agent['tools'] == [tool['id']]
    matches = await call('search', query='checkout')
    assert len(matches['items']) == 4
    report = next(item for item in matches['items'] if item['account_id'] == 'checkout-gmail')
    target = {k: report[k] for k in ('account_id', 'native_id')}
    task = await call('start_agent', agent_id=agent['id'], tools=[tool['id']],
                      prompt='Check the saved-card flow with the example browser.')
    done = await call('task_status', id=task['id'], wait_seconds=10)
    assert done['state'] == 'completed' and '409' in done['result']['text']
    assert done['tool_calls'][0]['state'] == 'completed'
    draft = await call('propose_action', **target, action='reply',
                       body='Thanks for flagging this. We reproduced the saved-card problem on our test site. '
                            'We’ll follow up when a fix is ready.')
    assert draft['recipient'] == 'jules@example.test'
    return draft['proposal_id']


async def walkthrough(server, owner, grant, directory=None):
    async with async_playwright() as api:
        browser = await api.chromium.launch(executable_path=os.getenv('EMCP_TEST_CHROMIUM'))
        page = await browser.new_page(viewport=SIZE, timezone_id='Europe/London', locale='en-GB')
        page.set_default_timeout(10000)
        await page.goto(server.base + '/#agents')
        await page.locator('#ownerToken').fill(owner)
        await page.locator('#loadOwner').click()
        await expect(page.locator('#agent-list .connection')).to_have_count(3)
        await page.evaluate('document.fonts.ready')
        if directory:
            # No unlock screen, generated bearer or provider credentials in the recording.
            await page.screenshot(path=directory/'demo-poster.jpg', quality=94)
            await page.screencast.start(path=directory/'capture.webm', size=SIZE, fps=30, quality=100)
            await page.screencast.show_actions(duration=700, style={'title': 'display:none'})

        cues = []
        start = monotonic()

        def caption(text):
            cues.append((monotonic() - start, text))

        async def hold(seconds=1.4):
            if directory:
                await asyncio.sleep(seconds)

        async def click(locator, delay=1.4):
            if isinstance(locator, str):
                locator = page.locator(locator)
            await locator.click()
            await hold(delay)

        caption('These agents use sample data. Each one starts private.')
        await hold(3)
        caption('One app can use the browser without access to any accounts.')
        await click('#tab-tools')
        await click('.tool-schema summary', 2.5)
        caption('Checkout review can search four accounts and propose replies.')
        await click('#tab-access', 3.2)
        card = page.locator('.grant-card', has_text='Checkout review')
        dialog = page.locator('#setup-dialog')
        await click(card.get_by_role('button', name='Edit access'))
        caption('Allow this app to use Antigravity and the browser.')
        for entry in ['Antigravity (demo)', 'Browser (demo) / test_checkout']:
            field = dialog.get_by_label(entry + ' access', exact=True)
            await field.select_option('allow')
            await hold(1.55)
        caption('Separately allow Antigravity to use this tool.')
        await click(dialog.get_by_label('Share Browser (demo) / test_checkout with Antigravity (demo)'), 2.3)
        await click(dialog.get_by_role('button', name='Review changes'), 2.75)
        await click('#confirm-dialog-ok')
        await expect(card).to_contain_text('Can use Browser (demo) / test_checkout')

        headers = {'Authorization': 'Bearer ' + grant}
        async with httpx.AsyncClient(headers=headers, trust_env=False) as client:
            async with streamable_http_client(server.base + '/mcp', http_client=client) as (read, write, _):
                async with ClientSession(read, write) as session:
                    caption('An MCP client runs a simulated checkout and proposes a reply.')
                    proposal = await request_reply(session)
                    await page.locator('#pending-badge').wait_for()
                    await hold(2)
                    await click('#manage', 1)
                    caption('Check the app, sender, recipient and draft in Activity.')
                    await expect(page.locator('#pending-list')).to_contain_text('jules@example.test')
                    await hold(3.4)
                    await click(page.get_by_role('button', name='Approve reply', exact=True), 3.4)
                    await click('#confirm-dialog-ok', .6)
                    receipt = await session.call_tool('action_status', {'proposal_id': proposal, 'wait_seconds': 5})
                    assert not receipt.isError and json.loads(receipt.content[0].text)['state'] == 'simulated'
                    caption('The original client received the simulated result. No email was sent.')
                    await expect(page.locator('#audit-list')).to_contain_text('simulated')
                    await hold(3.5)

        if directory:
            cues.append((monotonic() - start, ''))
            await page.screencast.stop()
            subtitles = ['WEBVTT', '']
            for (begin, text), (end, _) in zip(cues, cues[1:]):
                subtitles.extend([f'{timestamp(begin)} --> {timestamp(end)} line:2%', text, ''])
            (directory/'demo.vtt').write_text('\n'.join(subtitles), encoding='utf-8')
        await browser.close()


def encode(directory):
    binary = 'ffmpeg.exe' if os.name == 'nt' else 'ffmpeg'
    ffmpeg = shutil.which(binary) or next((ROOT/'video/node_modules/@remotion').glob('compositor-*/' + binary), None)
    if not ffmpeg:
        raise RuntimeError('Install FFmpeg with H.264 encoding to record the walkthrough')
    subprocess.run([ffmpeg, '-nostdin', '-v', 'error', '-i', directory/'capture.webm',
                    '-an', '-c:v', 'libx264', '-crf', '17', '-pix_fmt', 'yuv420p',
                    '-movflags', '+faststart', directory/'demo.mp4'], check=True)
    for name in ('demo.mp4', 'demo-poster.jpg', 'demo.vtt'):
        shutil.copyfile(directory/name, ASSETS/name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='exercise the workflow without writing media')
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        directory = Path(tmp)
        store = Store(str(directory/'demo.sqlite'), Fernet.generate_key(), demo=True)
        store.seed()
        samples.setup(store)
        with store.db() as db:
            browser_id, = registry.catalog(db)[1]
        store.create_grant('Browser only', [], [], access={'tools': {browser_id: 'allow'}})
        checkout = store.create_grant('Checkout review',
            ['checkout-gmail', 'checkout-outlook', 'checkout-university', 'checkout-github'],
            ['search', 'read', 'reply'])
        owner = secrets.token_urlsafe(32)
        with closing(LiveServer(store, owner)) as server:
            asyncio.run(walkthrough(server, owner, checkout['token'], None if args.check else directory))
        if not args.check:
            encode(directory)
    print('Verified the Hitch owner workflow and the original MCP client\'s simulated reply receipt.')


if __name__ == '__main__':
    main()
