import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from everythingmcp.agents import public_profile, validate_profile
from everythingmcp.agents.process import local_env, local_process, private_folders


class LocalProcessTests(unittest.TestCase):
    def test_work_does_not_contain_settings_or_temp(self):
        with private_folders() as (work, settings, scratch):
            with patch.dict(os.environ, {'PATH':os.pathsep.join(['','.', 'bin', str(Path(sys.executable).parent)])}):
                env = local_env(settings, temporary=scratch)
            self.assertEqual(env['PATH'], str(Path(sys.executable).parent))
            Path(settings, 'sample').write_text('fixture')
            Path(scratch, 'temp').touch()
            self.assertEqual(os.listdir(work), [])
            self.assertEqual(env['TMPDIR'], scratch)
            self.assertNotEqual(env['USERPROFILE'], work)
            with private_folders() as other:
                self.assertFalse(set(other).intersection({work, settings, scratch}))
        self.assertFalse(any(Path(p).exists() for p in (work, settings, scratch)))

    def test_private_launch_settings_and_minimal_environment(self):
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {
            'EMCP_ADMIN_TOKEN': 'synthetic-owner', 'OPENAI_API_KEY': 'synthetic-unrelated',
        }):
            profile = validate_profile(dict(kind='acp', command=sys.executable, home=home, cwd=home,
                                            env={'SAMPLE_KEY': 'private-value'}, args=['-I', 'run.py']))
            self.assertEqual(public_profile(profile), dict(kind='acp', model='', models=[], timeout=180,
                                                           supports_tools=True))
            env = local_env(home, profile['env'])
            self.assertEqual(env['HOME'], home)
            self.assertEqual(env['USERPROFILE'], home)
            self.assertNotIn('EMCP_ADMIN_TOKEN', env)
            self.assertNotIn('OPENAI_API_KEY', env)
            self.assertEqual(env['SAMPLE_KEY'], 'private-value')
            self.assertEqual(env['APPDATA'],home)
            if os.name == 'nt':
                # Ask a real native child where it will read profile settings.
                script = """
import ctypes as c
import os
from pathlib import Path
for code, folder in ((26,'Roaming'), (28,'Local')):
    buf = c.create_unicode_buffer(1024)
    assert c.windll.shell32.SHGetFolderPathW(0,code,0,0,buf) == 0
    assert Path(buf.value).samefile(Path(os.environ['HOME'])/'AppData'/folder)
"""
                subprocess.run([sys.executable,'-I','-c',script], env=env, cwd=home,
                               check=True,timeout=10,creationflags=subprocess.CREATE_NO_WINDOW)

    def test_explicit_executable_and_valid_environment(self):
        for override in ({'command': 'python'}, {'command': None}, {'args': '--version'},
                         {'args': ['bad\0input']}, {'cwd': '../here'}, {'home': 'relative'},
                         {'env': {'a': '1', 'A': '2'}}, {'env': {'b;key': 4}}, {'auth_method': '\n'},
                         {'models': ['not-chosen']}, {'args': [4]}, {'timeout': '60'}):
            with self.subTest(override=override), self.assertRaises(ValueError):
                validate_profile({'kind': 'acp', 'command': sys.executable, **override})

    def test_descendants_are_reaped_when_parent_crashes(self):
        # The child signals readiness over the parent stdout, then keeps a local
        # port open. Parent exit alone must not leave this busy process behind.
        child = ('import socket,time; s=socket.socket(); s.bind(("127.0.0.1",0)); s.listen(); '
                 'print(s.getsockname()[1],flush=True); time.sleep(8)')
        launcher = ('import sys,subprocess; '
                    'subprocess.Popen([sys.executable,"-I","-c",sys.argv[1]])')
        with tempfile.TemporaryDirectory() as home:
            with local_process(sys.executable, ['-I', '-c', launcher, child],
                               cwd=Path(home), env=local_env(home)) as parent:
                port = int(parent.stdout.readline())
                self.assertEqual(parent.wait(timeout=5), 0)
            end = time.monotonic() + 3
            while True:
                try:
                    with socket.socket() as test:
                        test.bind(('127.0.0.1', port))
                except OSError:
                    if time.monotonic() >= end:
                        self.fail('Orphaned child still listening after parent exit')
                    time.sleep(.05)
                    continue
                break
