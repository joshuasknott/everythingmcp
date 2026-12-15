"""One disposable, loopback-only Chromium page per FastMCP stdio session."""
import argparse
from contextlib import asynccontextmanager
import os
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import anyio
from mcp.server.fastmcp import Context, FastMCP


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--site', required=True)
parser.add_argument('--markers', type=Path, required=True)
args = parser.parse_args()
site = args.site
port = urlsplit(site).port
if not port or site != f'http://127.0.0.1:{port}':
    raise SystemExit('Only the loopback checkout fixture is accepted')


@asynccontextmanager
async def lifespan(_):
    state = SimpleNamespace(driver=None, browser=None, page=None, marker=None)
    try:
        yield state
    finally:
        # The stdio client closes stdin to end this session. Report cleanup
        # only after Playwright has stopped the browser and its driver.
        with anyio.CancelScope(shield=True):
            if state.browser:
                await state.browser.close()
                assert not state.browser.is_connected()
            if state.driver:
                await state.driver.stop()
            if state.marker:
                state.marker.write_text(str(os.getpid()), encoding='ascii')


mcp = FastMCP('Checkout session', lifespan=lifespan)


async def evidence(page):
    return dict(server=os.getpid(), document=await page.evaluate('window.checkoutDocument'),
                saved_card=await page.get_by_label('Use saved card').is_checked())


@mcp.tool()
async def navigate(ctx: Context) -> dict:
    """Open the disposable checkout in a fresh Chromium context."""
    from playwright.async_api import async_playwright

    state = ctx.request_context.lifespan_context
    if state.page:
        raise ValueError('This session already opened a page')
    state.driver = await async_playwright().start()
    state.browser = await state.driver.chromium.launch(executable_path=os.environ['EMCP_TEST_CHROMIUM'])
    page = state.page = await state.browser.new_page(service_workers='block')

    async def local(route):
        if route.request.url in (site + '/checkout', site + '/orders'):
            await route.continue_()
        else:
            await route.abort()

    await page.route('**/*', local)
    await page.goto(site + '/checkout')
    nonce = await page.evaluate('window.checkoutDocument = crypto.randomUUID()')
    state.marker = args.markers / (nonce + '.closed')
    return await evidence(page)


@mcp.tool()
async def set_input(ctx: Context, saved_card: bool) -> dict:
    """Choose a payment option on the open page."""
    page = ctx.request_context.lifespan_context.page
    if not page:
        raise ValueError('Checkout page unavailable')
    await page.get_by_label('Use saved card').set_checked(saved_card)
    return await evidence(page)


@mcp.tool()
async def click(ctx: Context) -> dict:
    """Press Place order, preserving the previous tool's choice on the page."""
    page = ctx.request_context.lifespan_context.page
    if not page:
        raise ValueError('Checkout page unavailable')
    async with page.expect_response(site + '/orders') as response:
        await page.get_by_role('button', name='Place order').click()
    status = page.get_by_role('status')
    await status.wait_for(state='visible')
    return dict(await evidence(page), http_status=(await response.value).status, result=await status.inner_text())


if __name__ == '__main__':
    mcp.run(transport='stdio')
