"""A real, deliberately narrow stdio MCP tool for the disposable checkout site."""
import argparse
import os
from urllib.parse import urlsplit

from mcp.server.fastmcp import FastMCP


parser = argparse.ArgumentParser()
parser.add_argument('--site', required=True)
site = parser.parse_args().site
parsed = urlsplit(site)
if not parsed.port or site != f'http://127.0.0.1:{parsed.port}':
    raise SystemExit('Only the local fixture origin is accepted')

mcp = FastMCP('Checkout lab')


@mcp.tool()
async def test_checkout(saved_card: bool = True) -> dict:
    """Run the checkout flow in a fresh Chromium profile on the local test store."""
    from playwright.async_api import async_playwright
    # Capture the normal browser cache path explicitly in the fixture config.
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path=os.getenv('EMCP_TEST_CHROMIUM') or None)
        try:
            page = await browser.new_page()
            async def restrict(route):
                if route.request.url.startswith(site + '/'):
                    await route.continue_()
                else:
                    await route.abort()
            await page.route('**/*', restrict)
            await page.goto(site + '/checkout')
            if saved_card:
                await page.get_by_label('Use saved card').check()
            async with page.expect_response(site + '/orders') as response:
                await page.get_by_role('button', name='Place order').click()
            status = page.get_by_role('status')
            await status.wait_for(state='visible')
            return {'url': page.url, 'http_status': (await response.value).status, 'result': await status.inner_text(),
                    'saved_card': saved_card, 'browser': 'Chromium'}
        finally:
            await browser.close()


@mcp.tool()
def excluded_admin() -> str:
    """Test-only canary. Never shared."""
    raise RuntimeError('Must never be invoked by this scenario')


if __name__ == '__main__':
    mcp.run(transport='stdio')
