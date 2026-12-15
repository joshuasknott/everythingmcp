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
from everythingmcp.agents.acp import _Channel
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
        if os.name == 'nt':
            for profile_dir in home, agent_home:
                for child in ('AppData/Roaming','AppData/Local'):
                    (profile_dir/child).mkdir(parents=True)
        # No cloud model calls or provider sign-in. No personal environment.
        settings = dict(HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9',
                        NO_PROXY='localhost,127.0.0.1', DO_NOT_TRACK='1', GIT_ALLOW_PROTOCOL='file')
        env = local_env(home, settings)
        if os.name == 'nt':
            env.update(APPDATA=str(home/'AppData/Roaming'),LOCALAPPDATA=str(home/'AppData/Local'))

        def cli(*args, stdin='', required=True):
            result = subprocess.run([str(binary),*args], cwd=work, env=env, capture_output=True,
                                    input=stdin, timeout=30, text=True, encoding='utf-8', errors='replace',
                                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if result.returncode:
                print(args[0], 'exit', result.returncode, flush=True)
                if os.getenv('GITHUB_ACTIONS') == 'true':
                    # Only the fresh, credential-free test runner can report startup errors.
                    for line in result.stderr.splitlines()[:5]:
                        if not any(mark in line.lower() for mark in ('http', 'token', 'key=', 'bearer')):
                            print('CLI diagnostic', line[:180], flush=True)
                if required:
                    result.check_returncode()
            return result.stdout

        print(cli('--version').strip(), flush=True)
        profile = dict(kind='acp', command=str(binary), args=['acp','--process-model','in-process'],
                       cwd=str(work), home=str(agent_home), env=settings)
        receive = _Channel._next
        def trace(channel):
            message = receive(channel)
            result = message.get('result',{})
            if 'method' in message:
                print('ACP event', message['method'],flush=True)
            else:
                print('ACP envelope',sorted(message),'id type',type(message.get('id')).__name__,
                      'error',message.get('error',{}).get('code'),
                      'fields',list(result) if isinstance(result,dict) else type(result).__name__,flush=True)
                if isinstance(result,dict):
                    print('ACP metadata', result.get('protocolVersion'),
                          'auth',[(m.get('type'),m.get('id')) for m in result.get('authMethods') or []],
                          'session',type(result.get('sessionId')).__name__,
                          'options',[(o.get('id'),o.get('type'),o.get('category'),o.get('currentValue'),
                                      len(o.get('options') or [])) for o in result.get('configOptions') or []],
                          'model keys',list(result.get('models') or {}),flush=True)
            return message
        with patch.object(_Channel,'_next',trace):
            checked = agents.probe_profile(profile)
        print('ACP check:', checked['message'], 'Methods:', checked['auth_methods'],
              'Models advertised:', len(checked['models']), flush=True)
        if not checked['ok'] and 'Sign in' not in checked['message']:
            init = dict(jsonrpc='2.0', id=1, method='initialize',
                        params=dict(protocolVersion=1,clientCapabilities={}))
            output = cli(*profile['args'], stdin=json.dumps(init)+'\n', required=False)
            print('ACP startup response lines:',len(output.splitlines()),flush=True)
            for line in output.splitlines()[:2]:
                try:
                    print('Startup envelope',list(json.loads(line)),flush=True)
                except ValueError:
                    print('Non-JSON startup output',len(line),flush=True)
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
        if not checked['ok'] and 'Sign in' not in checked['message']:
            raise RuntimeError('Expected an ACP session or an explicit request to sign in')
        print('PASS. Real CLI discovery and ACP setup only. No prompt, model call or sign-in attempted.')


if __name__ == '__main__':
    main()
