import base64
import hashlib
import json
from pathlib import Path
import tempfile
import time
import unittest

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import httpx

from everythingmcp.updates import payload, stage_update


class UpdateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.private = Ed25519PrivateKey.generate()
        self.settings = {'base':'https://updates.example.test/releases/',
                         'key':base64.b64encode(self.private.public_key().public_bytes_raw()).decode()}
        self.package = b'synthetic release bytes'
        self.record = dict(version='1.3.0',platform='win32',expires=int(time.time())+7200,
                           sha256=hashlib.sha256(self.package).hexdigest(),size=len(self.package))
        self.calls=[]

    def check(self, *, valid=True, redirect=False, system='win32'):
        def serve(req):
            self.calls.append(req.url.path)
            if redirect:
                return httpx.Response(302,headers={'location':'https://unexpected.example.test'})
            if req.url.path.endswith('.json'):
                signature = self.private.sign(payload(self.record) if valid else b'invalid')
                return httpx.Response(200,json={**self.record,'signature':base64.b64encode(signature).decode()})
            return httpx.Response(200,content=self.package)
        return stage_update(self.settings,'1.2.0',self.folder,system=system,transport=httpx.MockTransport(serve))

    def test_newer_only_and_reuse(self):
        path = self.check()
        self.assertEqual(path.read_bytes(),self.package)
        self.assertEqual(path,self.check())
        self.assertEqual(self.calls.count('/releases/EverythingMCP-1.3.0.msi'),1)
        self.record['version']='1.1.0'
        self.assertIsNone(self.check())
        self.record.update(version='1.20.0',platform='darwin')
        self.assertEqual(self.check(system='darwin').suffix,'.dmg')
        self.record.update(version='2.0.0',platform='win32')
        self.assertEqual(self.check().name,'Hitch-2.0.0.msi')

    def test_malformed_stale_redirected_or_tampered(self):
        with self.assertRaises(InvalidSignature):
            self.check(valid=False)
        with self.assertRaises(httpx.HTTPStatusError):
            self.check(redirect=True)
        for change in [dict(expires=1),dict(platform='darwin'),dict(version='../1.2.1'),dict(sha256='broken'),dict(size=1)]:
            original=self.record.copy()
            self.record.update(change)
            with self.assertRaises(ValueError):
                self.check()
            self.record=original
        self.assertFalse(list(self.folder.iterdir()))
