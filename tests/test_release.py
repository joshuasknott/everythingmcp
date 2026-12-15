"""Release checks use synthetic packages and disposable Ed25519 keys only."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import httpx

from everythingmcp import __version__
from scripts import check_release, release_feed, release_manifest


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.directory = self.root / 'output'
        self.directory.mkdir()
        self.key = Ed25519PrivateKey.generate()
        self.env = {'EMCP_UPDATE_PUBLIC_KEY':release_feed.public_key(self.key),
                    'EMCP_UPDATE_BASE':'https://updates.example.test/hitch/'}
        self.settings = release_feed.release_settings(env=self.env)
        self.version = __version__

    def package(self, platform):
        path = self.directory / release_feed.package_name(platform, self.version)
        path.write_bytes((platform.encode()+b' synthetic package')*10_000)
        return path, release_feed.sha256(path)

    def test_optional_feed_and_embedded_pins(self):
        self.assertIsNone(release_feed.release_settings(required=False,env={}))
        for changes in [{'EMCP_UPDATE_BASE':''}, {'EMCP_UPDATE_PUBLIC_KEY':''},
                        {'EMCP_UPDATE_BASE':'http://example.test/'},
                        {'EMCP_UPDATE_BASE':'https://secret@example.test/'},
                        {'EMCP_UPDATE_BASE':'https://example.test/ spaces/'},
                        {'EMCP_UPDATE_PUBLIC_KEY':'BAD!'}]:
            with self.assertRaises(ValueError):
                release_feed.release_settings(required=False,env={**self.env, **changes})
        path = self.root / 'lib/everythingmcp/update-feed.json'
        path.parent.mkdir(parents=True)
        with self.assertRaises(ValueError):
            release_feed.check_embedded(self.root,self.settings)
        path.write_text(json.dumps(self.settings))
        release_feed.check_embedded(self.root,self.settings)
        with self.assertRaises(ValueError):
            release_feed.check_embedded(self.root,dict(self.settings,key='wrong'))

    def test_key_creation_and_offline_command(self):
        key_path = self.root / 'private.pem'
        password = 'temporary-test-password'
        with self.assertRaises(ValueError):
            release_feed.generate_key(key_path,'short')
        with self.assertRaises(ValueError):
            release_feed.generate_key(release_feed.ROOT/'private.pem',password)
        public = release_feed.generate_key(key_path,password)
        with self.assertRaises(FileExistsError):
            release_feed.generate_key(key_path,password)
        with self.assertRaises(TypeError):
            serialization.load_pem_private_key(key_path.read_bytes(),password=None)
        package, digest = self.package('win32')
        env = dict(self.env,EMCP_UPDATE_PUBLIC_KEY=public)
        argv = ['release_manifest.py',str(package),self.version,'--sha256',digest,'--encrypted-pem',str(key_path)]
        with patch.dict(os.environ,env), patch.object(sys,'argv',argv), \
                patch('getpass.getpass',return_value=password):
            release_manifest.main()
            with self.assertRaises(FileExistsError):
                release_manifest.main()
            with patch.object(sys,'argv',['check_release.py','verify','--platform','win32',
                                          '--directory',str(self.directory),'--sha256',digest]):
                check_release.main()
        contents = list(self.directory.iterdir())
        self.assertEqual({i.name for i in contents},{package.name,'win32.json'})
        self.assertNotIn(password,(self.directory/'win32.json').read_text())

    def test_replay_both_platforms_with_wrong_key_digest_metadata_and_bytes(self):
        for platform in release_feed.EXTENSIONS:
            with self.subTest(platform=platform):
                package,digest = self.package(platform)
                def sign():
                    return release_feed.signed_record(package,self.version,digest,self.key,self.settings)
                def replay(record):
                    release_feed.check_feed(self.settings,platform,self.version,digest,
                                            directory=self.directory,record=record)
                record = sign()
                replay(record)
                with self.assertRaises(ValueError):
                    release_feed.signed_record(package,self.version,digest,Ed25519PrivateKey.generate(),self.settings)
                with self.assertRaises(ValueError):
                    release_feed.signed_record(package,self.version,'0'*64,self.key,self.settings)
                with self.assertRaises(InvalidSignature):
                    replay(dict(record,version='2.9.9'))
                with patch('scripts.release_feed.time.time',return_value=1):
                    stale = sign()
                with self.assertRaises(ValueError):
                    replay(stale)
                package.write_bytes(b'tampered package')
                with self.assertRaises(ValueError):
                    replay(record)

    def test_published_mode_requires_expected_digest_and_rejects_redirects(self):
        package,digest = self.package('darwin')
        record = release_feed.signed_record(package,self.version,digest,self.key,self.settings)
        seen = []
        def serve(request):
            seen.append(request.url.path)
            if request.url.path.endswith('.json'):
                return httpx.Response(200,json=record)
            return httpx.Response(200,content=package.read_bytes())
        def replay(expected,handler=serve):
            release_feed.check_feed(self.settings,'darwin',self.version,expected,
                                    transport=httpx.MockTransport(handler))
        replay(digest)
        self.assertEqual(seen,['/hitch/darwin.json','/hitch/'+package.name])
        with self.assertRaises(ValueError):
            replay('0'*64)
        with self.assertRaises(httpx.HTTPStatusError):
            replay(digest,lambda r:httpx.Response(302,headers={'Location':'https://other.example.test/'}))

    def test_untrusted_installer_never_reaches_extraction(self):
        for platform, gate, tool, pin in [('win32','check_windows','verify_msi','A'*40),
                                          ('darwin','check_apple','verify_dmg','APPLETEAM1')]:
            package,_ = self.package(platform)
            target = self.root/'checked'
            with patch.dict(os.environ,self.env),patch.object(sys,'platform',platform), \
                    patch.object(check_release,gate,side_effect=ValueError('Wrong publisher')), \
                    patch.object(getattr(check_release,tool),'verify') as extract:
                with self.assertRaisesRegex(ValueError,'publisher'):
                    check_release.prepare(package,target,pin,build=self.directory)
                extract.assert_not_called()
            self.assertFalse(target.exists())

    def test_native_gate_checks_inner_binaries_and_feed_before_copying(self):
        for platform, security, verifier, pin in [('win32','check_windows','verify_msi','B'*40),
                                                ('darwin','check_apple','verify_dmg','APPLETEAM1')]:
            package,digest = self.package(platform)
            target = self.root / ('reviewed-' + platform)
            payload = self.root / ('payload-' + platform)
            root = payload/'Contents/Resources' if platform == 'darwin' else payload
            embedded = root/'lib/everythingmcp/update-feed.json'
            embedded.parent.mkdir(parents=True)
            def extract(*args, native, inspect_payload):
                self.assertTrue(native)
                inspect_payload(payload)
            with patch.dict(os.environ,self.env), patch.object(sys,'platform',platform), \
                    patch.object(check_release,security) as gate, \
                    patch.object(check_release,'check_version') as version, \
                    patch.object(getattr(check_release,verifier),'verify',side_effect=extract):
                with self.assertRaisesRegex(ValueError,'packaged update URL'):
                    check_release.prepare(package,target,pin,build=self.directory)
                self.assertFalse(target.exists())
                version.assert_not_called()
                gate.reset_mock()
                embedded.write_text(json.dumps(self.settings))
                released=check_release.prepare(package,target,pin,build=self.directory)
                self.assertEqual(release_feed.sha256(released),digest)
                self.assertEqual(gate.call_count,5 if platform=='win32' else 2)
                self.assertTrue(all(c.args[1]==pin for c in gate.call_args_list))
                self.assertEqual(version.call_args.args[1],self.version)

    def test_verifiers_enforce_pin_and_apple_ticket(self):
        with patch.object(subprocess,'run') as run, patch.dict(os.environ,{'SystemRoot':str(self.root)}):
            with self.assertRaises(ValueError):
                check_release.check_windows(self.root/'fake.msi','not-a-thumbprint')
            with self.assertRaises(ValueError):
                check_release.check_apple(self.root/'fake.dmg','not-a-team-id',image=True)
            run.assert_not_called()
            check_release.check_windows(self.root/'fake.msi','B'*40)
            self.assertEqual(run.call_args.kwargs['env']['HITCH_RELEASE_PIN'],'B'*40)
            self.assertTrue(run.call_args.kwargs['check'])
            run.reset_mock()
            check_release.check_apple(self.root/'fake.dmg','APPLETEAM1',image=True)
            calls = run.call_args_list
            self.assertIn('APPLETEAM1',str(calls[0].args))
            self.assertIn('stapler',calls[1].args[0])
            self.assertIn('--assess',calls[2].args[0])
            self.assertTrue(all(c.kwargs['check'] for c in calls))
            check_release.check_apple(self.root/'Hitch.app','APPLETEAM1')
            self.assertIn('app.everythingmcp.desktop',str(run.call_args.args))
