"""Check Devin CLI on a disposable host without credentials or generation."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from everythingmcp import agents, clients
from everythingmcp.agents.process import local_env
from everythingmcp.desktop import LocalServer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', type=Path, required=True)
    binary = parser.parse_args().binary.resolve(strict=True)
    # Native programs can resolve OS folders independently of their environment.
    # Do not run this test on a machine with a pre-existing Devin profile.
    profiles = [clients._path('devin', None).parent, Path.home()/'.config/devin']
    if any(path.exists() for path in profiles):
        parser.error('Use a clean test runner without an existing Devin profile')
    with TemporaryDirectory(prefix='hitch-devin-') as tmp:
        root = Path(tmp).resolve()
        work, home, agent_home = (root/name for name in ('project','client','agent'))
        for path in work, home, agent_home:
            path.mkdir()
        # No cloud model calls or provider sign-in. No personal environment.
        settings = dict(HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9',
                        NO_PROXY='localhost,127.0.0.1', DO_NOT_TRACK='1', GIT_ALLOW_PROTOCOL='file')
        env = local_env(home, settings)
        if os.name == 'nt':
            env.update(APPDATA=str(home/'AppData/Roaming'),LOCALAPPDATA=str(home/'AppData/Local'))

        def cli(*args):
            return subprocess.run([str(binary),*args], cwd=work, env=env, capture_output=True,
                                  check=True, timeout=30, text=True, encoding='utf-8',
                                  creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)).stdout

        print(cli('--version').strip(), flush=True)
        profile = dict(kind='acp', command=str(binary), args=['acp','--process-model','in-process'],
                       cwd=str(work), home=str(agent_home), env=settings)
        checked = agents.probe_profile(profile)
        print('ACP check:', checked['message'], 'Methods:', checked['auth_methods'],
              'Models advertised:', len(checked['models']), flush=True)
        with LocalServer(root/'data.sqlite', key=Fernet.generate_key(), demo=True, port=0) as broker:
            endpoint = broker.url + '/mcp'
            with patch.dict(os.environ, env, clear=True):
                path = clients._path('devin', None)
                if not path.resolve().is_relative_to(root):
                    raise RuntimeError('Client settings must be in the disposable profile')
                clients.configure('devin', endpoint)
            records = json.loads(cli('mcp','list','--json','--process-model','in-process'))
            listing = json.dumps(records)
            print('MCP list:', len(records), 'entries. Registered URL found:',endpoint in listing, flush=True)
            if 'hitch' not in listing or endpoint not in listing:
                raise RuntimeError('Devin did not list the disposable Hitch endpoint')
        if (checked['ok'] or 'Sign in' not in checked['message'] or checked['models']
                or 'devin-browser' not in checked['auth_methods']):
            raise RuntimeError('Expected an empty profile to require sign-in and preserve devin-browser')
        print('PASS. Real CLI discovery and ACP setup only. No prompt, model call or sign-in attempted.')


if __name__ == '__main__':
    main()
