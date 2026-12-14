"""Run the installed CLI and its ACP-to-MCP helper against disposable local fixtures."""
import argparse
import asyncio
from contextlib import contextmanager
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests')]
from checkout_lab import FIXTURES, poll, sdk


class Installation:
    def __init__(self, command, home):
        self.command = command
        self.home = home
        self.key = secrets.token_urlsafe(36)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            self.port = sock.getsockname()[1]
        self.base = f'http://127.0.0.1:{self.port}'

    @contextmanager
    def run(self):
        env = {k:v for k,v in os.environ.items() if k.upper() in
               ('SYSTEMROOT','COMSPEC','WINDIR','PATH','PATHEXT','TMP','TMPDIR','TEMP','LANG')}
        env.update(HITCH_OWNER_TOKEN=self.key, HOME=str(self.home), USERPROFILE=str(self.home),
                   APPDATA=str(self.home), LOCALAPPDATA=str(self.home))
        command = [self.command, '--db', 'test.sqlite', '--key', 'test.key', '--port', str(self.port)]
        with subprocess.Popen(command, env=env, cwd=self.home, stdin=subprocess.DEVNULL,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as proc:
            try:
                with httpx.Client(base_url=self.base, timeout=1, trust_env=False) as client:
                    deadline=time.monotonic()+45
                    while proc.poll() is None and time.monotonic()<deadline:
                        try:
                            if client.get('/healthz').status_code==200:
                                break
                        except httpx.TransportError:
                            pass
                        time.sleep(.1)
                    else:
                        raise RuntimeError('Packaged CLI did not start')
                    assert 'Hitch' in client.get('/').text
                yield
            finally:
                if proc.poll() is None:
                    # Simulate a hard interruption. The test agent exits on stdin EOF.
                    proc.kill()
                    proc.wait(timeout=15)

    def owner(self, op, **body):
        response=httpx.post(self.base+'/api/owner/'+op, json=body, timeout=60, trust_env=False,
                            headers={'Origin':self.base, 'Authorization':'Bearer '+self.key})
        assert response.status_code==200, (op,response.status_code,response.text[:160])
        return response.json()


async def check(command, home):
    app=Installation(command,home)
    with app.run():
        assert not app.owner('snapshot')['accounts']
        tool,=app.owner('add_source', label='Local test', confirm=True,
            config=dict(kind='stdio',command=sys.executable, args=['-I',str(FIXTURES/'agent_tool.py')],
                        env={'TEST_RUN_ID':'bridge-test'}))['tools']
        target=tool['id']
        log=home/'agent-events.txt'
        agent=app.owner('add_agent',label='Disposable agent',confirm=True,profile=dict(kind='acp',
            command=sys.executable,model='fixture-fast',timeout=90,
            args=['-I',str(FIXTURES/'agent_acp.py'),'--log',str(log),'--wait','2','--tool','first',
                  '--arguments','{"site":"https://checkout.example.test"}']))['id']
        grant=app.owner('grant',name='Only one agent', accounts=[], permissions=[],
                        access=dict(agents={agent:'allow'}, tools={target:'allow'},agent_tools={agent:[target]}))
        work=dict(agent_id=agent, prompt='Check checkout', tools=[target], request_id='interrupted-checkout')
        async with sdk(app.base,grant['token']) as call:
            pending=await call('start_agent',**work)
            deadline=time.monotonic()+25
            while time.monotonic()<deadline:
                if log.is_file() and 'session/prompt' in log.read_text(encoding='utf-8'):
                    break
                await asyncio.sleep(.05)
            else:
                raise RuntimeError('Fixture never received the prompt')
            assert (await call('task_status',id=pending['id']))['state']=='running'
    print('Stopped packaged Hitch during the ACP request.',flush=True)
    with app.run():
        async with sdk(app.base,grant['token']) as call:
            original=await call('start_agent',**work)
            assert original['state']=='interrupted' and original['id']==pending['id']
            assert len(await call('list_tasks'))==1
            retry=await call('retry_task',id=original['id'],confirm=True)
            assert retry['state']=='awaiting_approval'
            app.owner('task_decision',id=retry['id'],decision='approve')
            outcome=await poll(call,retry)
            assert outcome['retry_of']==original['id'] and outcome['model']=='fixture-fast'
            assert 'HTTP 502 on checkout at https://checkout.example.test' in outcome['result']['text']
            child,=outcome['tool_calls']
            assert child['state']=='completed' and child['target']==target
            assert log.read_text(encoding='utf-8').count('session/prompt')==2
            print('Recovered without replay. Approved retry used the installed bridge and returned the fixture finding.')


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('Use a Python interpreter with assertions enabled')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cli',type=Path,help='Path to HitchCLI or an installed hitch executable')
    args=parser.parse_args()
    with TemporaryDirectory() as tmp:
        asyncio.run(check(str(args.cli.resolve(strict=True)),Path(tmp)))
