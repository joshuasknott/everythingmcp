"""Fresh account settings and an isolated transport at the HTTP boundary."""
import json
import unittest
from unittest.mock import patch

import httpx

from everythingmcp import sources
from everythingmcp.sources import net


class AccountsFixture(unittest.TestCase):
    def setUp(self):
        self.pending = []
        self.requests = []
        self.enterContext(patch.object(net, '_transport', httpx.MockTransport(self.respond)))

    def reply(self, value, status=200, **headers):
        if not isinstance(value, (str, bytes)):
            value = json.dumps(value)
        self.pending.append((status, value.encode() if isinstance(value, str) else value, headers))

    def respond(self, request):
        self.requests.append(request)
        self.assertFalse(request.headers.get('cookie'))
        status, data, headers = self.pending.pop(0)
        return httpx.Response(status, stream=httpx.ByteStream(data), headers=headers)

    def connect(self, provider, **values):
        adapter = sources.ADAPTERS[provider]
        identity, credential = adapter.authorize(values, 'fixture-owner-secret', None)
        self.assertTrue(identity)
        return adapter, credential
