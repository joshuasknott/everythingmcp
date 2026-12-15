"""Opt-in public Hitch site check. Only GET and HEAD requests, no form submissions."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import unittest

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
from test_marketing import MarketingBrowser


SITE = 'https://withhitch.vercel.app'
LEGACY = 'https://everythingmcp.vercel.app'


class DeployedSite(MarketingBrowser):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.url = SITE

    def test_live_deep_link_and_missing_route(self):
        # The standard website tests require one origin and no error responses.
        # This separate page deliberately crosses origins and requests a 404.
        page = self.browser.new_page(viewport=dict(width=390, height=844), has_touch=True)
        self.addCleanup(page.close)
        page.on('pageerror', lambda exc: self.errors.append(str(exc)))
        path = '/docs/?src=upgrade#checkout'
        response = page.goto(LEGACY + path, wait_until='networkidle')
        self.assertEqual(response.status, 200)
        self.assertEqual(page.url, SITE + path)
        self.assertTrue(page.locator('#checkout video').is_visible())
        response = page.goto(LEGACY + '/missing-page/', wait_until='networkidle')
        self.assertEqual(response.status, 404)
        self.assertEqual(page.url, SITE + '/missing-page/')
        page.get_by_role('link', name='Setup guide').click()
        self.assertEqual(page.url, SITE + '/docs/')


def verify_public_files(client):
    def git(*arguments):
        return subprocess.check_output(['git', *arguments], cwd=ROOT)

    revision = git('rev-parse', 'HEAD').decode().strip()
    paths = git('ls-tree', '-r', '--name-only', revision + ':marketing').decode().splitlines()
    paths.remove('vercel.json')

    def verify(path):
        expected = git('show', revision + ':marketing/' + path)
        response = client.get(SITE + '/' + path.removesuffix('index.html'))
        if response.status_code != 200 or response.content != expected:
            raise RuntimeError(f'Deployed file does not match {revision[:8]}: {path}')

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(verify, paths))
    print(f'{len(paths)} public files match {revision[:8]} byte for byte.', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compare', action='store_true', help='Check all deployed public files against Git HEAD')
    args = parser.parse_args()
    with httpx.Client(timeout=35, trust_env=False, follow_redirects=False) as client:
        for path in ('/', '/docs/', '/docs/?src=upgrade', '/assets/app-icon.svg', '/missing-page/'):
            res = client.get(LEGACY + path)
            if res.status_code != 308 or res.headers.get('location') != SITE + path:
                raise RuntimeError(f'Legacy redirect did not preserve {path}')
        print('Five legacy routes return permanent redirects to the matching Hitch URLs.', flush=True)
        if args.compare:
            verify_public_files(client)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(DeployedSite)
    outcome = unittest.TextTestRunner(verbosity=2).run(suite)
    if not outcome.wasSuccessful() or outcome.skipped or not outcome.testsRun:
        raise SystemExit(1)
