"""Read-only integration checks with test credentials or the signed-in GitHub CLI."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from unittest.mock import patch

from cryptography.fernet import Fernet

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from everythingmcp.adapters import ADAPTERS
from everythingmcp.store import Store, Denied

CORE = ('gmail','gdrive','gcalendar','outlook','github')


def _exercise(broker, account, query, repository):
    restrictions = {account: [repository]} if repository else None
    grant = broker.create_grant('Integration test', [account], ['search', 'read'],
                                restrictions=restrictions, duration=300)
    try:
        scope = broker.auth(grant['token'])
        page = broker.search(scope, query)
        if page['accounts'][0]['status'] != 'ok':
            return 'search failed'
        if not page['items']:
            return 'search empty, read unverified'
        native = page['items'][0]['native_id']
        result = broker.read(scope, account, native)
        if result['native_id'] != native or result['account_id'] != account:
            return 'unexpected read target'
    finally:
        broker.revoke(grant['id'])
    # A disconnect would also invalidate this grant, so check revocation first.
    try:
        broker.auth(grant['token'])
    except Denied:
        return 'passed'
    return 'revocation failed'


def check(provider, token, *, query='', repository=None):
    if not token:
        return 'missing test credential'
    with tempfile.TemporaryDirectory() as tmp:
        broker = Store(str(Path(tmp) / 'check.sqlite'), Fernet.generate_key())
        account = broker.connect(provider, 'Integration test', token)
        try:
            return _exercise(broker, account, query, repository)
        finally:
            broker.disconnect(account)


def github_cli():
    """Exercise the broker and GitHub adapter, keeping authentication inside gh."""
    repo = 'python/cpython'
    query = 'repo:' + repo + ' is:issue is:open'

    def get(base, path, token, method='GET', data=None, headers=None):
        if (base != 'https://api.github.com' or method != 'GET' or data is not None
                or not (path == '/user' or path.startswith('/search/issues?')
                        or re.fullmatch('/repos/' + repo + r'/issues/[1-9][0-9]*', path))):
            raise ValueError('Only approved GitHub reads are available to this check')
        response = subprocess.run(
            ['gh', 'api', '--hostname', 'github.com', '--method', 'GET', path],
            env={**os.environ, 'GH_PROMPT_DISABLED': '1'}, stdin=subprocess.DEVNULL,
            capture_output=True, check=True, timeout=25)
        return json.loads(response.stdout)

    with patch('everythingmcp.adapters.api', get):
        return check('github', 'cli-managed', query=query, repository=repo)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    source=parser.add_mutually_exclusive_group()
    source.add_argument('--provider',action='append',choices=sorted(ADAPTERS))
    source.add_argument('--github-cli',action='store_true',
                        help='Use gh for GitHub identity and a public issue, without exporting its token')
    args=parser.parse_args()
    if args.github_cli:
        try:
            result=github_cli()
        except (OSError, subprocess.SubprocessError):
            result='check GitHub CLI installation, sign-in and network'
        except Exception:
            result='connection or read failed'
        print('github (gh transport)',result)
        return int(result!='passed')
    failed=False
    for provider in args.provider or CORE:
        try:
            result=check(provider,os.getenv('EMCP_TEST_'+provider.upper()+'_TOKEN'))
        except Exception:
            result='connection or read failed'
        print(provider,result)
        failed |= result!='passed'
    return int(failed)


if __name__=='__main__':
    sys.exit(main())
