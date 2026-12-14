"""Exercise the optional live runner with no account, CLI or network access."""
from contextlib import redirect_stdout
from io import StringIO
import json
import subprocess
import sys
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from scripts import check_live


class LiveRunner(unittest.TestCase):
    def api(self, args, **kwargs):
        self.assertEqual(args[:-1], ['gh', 'api', '--hostname', 'github.com', '--method', 'GET'])
        url = urlsplit(args[-1])
        item = dict(number=7, title='private title', body='private body',
                    repository_url='https://api.github.com/repos/python/cpython')
        if url.path == '/user':
            result = {'id': 7, 'login': 'private login'}
        elif url.path == '/search/issues':
            self.assertEqual(parse_qs(url.query)['q'], ['repo:python/cpython is:issue is:open'])
            result = {'items': [item], 'total_count': 1}
        else:
            self.assertEqual(url.path, '/repos/python/cpython/issues/7')
            result = item
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps(result).encode())

    def test_cli_uses_only_get_and_hides_provider_data(self):
        output = StringIO()
        with patch.object(sys, 'argv', ['check_live.py', '--github-cli']), \
             patch.object(check_live.subprocess, 'run', side_effect=self.api) as calls, \
             redirect_stdout(output):
            self.assertEqual(check_live.main(), 0)
        self.assertEqual(calls.call_count, 3)
        self.assertEqual(output.getvalue(), 'github (gh transport) passed\n')

    def test_disconnect_cannot_mask_a_failed_revocation(self):
        with patch.object(check_live.subprocess, 'run', side_effect=self.api), \
             patch.object(check_live.Store, 'revoke', return_value=None):
            self.assertEqual(check_live.github_cli(), 'revocation failed')

    def test_cli_failure_hides_private_errors(self):
        output = StringIO()
        with patch.object(sys, 'argv', ['check_live.py', '--github-cli']), \
             patch.object(check_live.subprocess, 'run', side_effect=OSError('private details')), \
             redirect_stdout(output):
            self.assertEqual(check_live.main(), 1)
        self.assertNotIn('private', output.getvalue())
