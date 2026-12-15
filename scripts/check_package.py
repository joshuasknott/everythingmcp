"""Check installed account scopes and the ACP-to-MCP helper on disposable local fixtures."""
import argparse
import asyncio
from contextlib import closing, contextmanager
import os
from pathlib import Path
import secrets
import socket
import sqlite3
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


async def account_checks(app):
    """Use the packaged owner API and two real MCP sessions with no external credentials."""
    root = app.home.resolve(strict=True)
    folder = root/'Notes'
    folder.mkdir()
    (folder/'checkout.md').write_text('Checkout failed in the fixture.',encoding='utf-8')
    db_path = root/'reports.sqlite'
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute('CREATE TABLE articles(id INTEGER PRIMARY KEY,title TEXT,body TEXT,hidden TEXT)')
        db.execute('INSERT INTO articles VALUES (1,?,?,?)', ('Report', 'Checkout failed twice.', 'private column'))
    notes = app.owner('connect_source_account',provider='local_files',label='Notes',confirm=True,
                      settings={'path':str(folder)})['id']
    reports = app.owner('connect_source_account',provider='sqlite',label='Reports',confirm=True,
                        settings={'path':str(db_path),'table':'articles'})['id']
    main = app.owner('grant',name='Both accounts',accounts=[notes,reports],permissions=['search','read'])
    limited = app.owner('grant',name='Notes only',accounts=[notes],permissions=['search','read'])
    async with sdk(app.base,main['token']) as first, sdk(app.base,limited['token']) as second:
        items = (await first('search',query='checkout'))['items']
        assert {i['account_id'] for i in items} == {notes,reports}
        assert 'private column' not in str(items)
        assert [a['id'] for a in await second('accounts')] == [notes]
        await second('read', account_id=reports, native_id='1', denied=True)
        assert (await second('read', account_id=notes, native_id='checkout.md'))['title'] == 'checkout.md'
        app.owner('revoke',id=limited['id'])
        revoked = httpx.post(app.base+'/mcp',headers={'Authorization':'Bearer '+limited['token']},
                             json=dict(jsonrpc='2.0',method='tools/list',id=1),trust_env=False)
        assert revoked.status_code == 401
        record = await first('read',account_id=reports,native_id='1')
        assert record['summary'] == 'Checkout failed twice.' and 'private column' not in str(record)
    return main['token'], reports


async def restored_accounts(app, token, reports):
    async with sdk(app.base,token) as accounts:
        restored = await accounts('read',account_id=reports,native_id='1')
        assert restored['summary'] == 'Checkout failed twice.'
        print('The original account grant survived restart and returned the selected SQLite fields.',flush=True)


async def start_agent(app, home, *, http=False):
    tool,=app.owner('add_source', label='Local test', confirm=True,
        config=dict(kind='stdio',command=sys.executable, args=['-I',str(FIXTURES/'agent_tool.py')],
                    env={'TEST_RUN_ID':'bridge-test'}))['tools']
    target=tool['id']
    log=home/'agent-events.txt'
    agent=app.owner('add_agent',label='Disposable agent',confirm=True,profile=dict(kind='acp',
        command=sys.executable,model='fixture-fast',timeout=90,
        args=['-I',str(FIXTURES/'agent_acp.py'),*(['--mcp-http'] if http else []),'--log',str(log),'--wait','2','--tool','first',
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
    return grant, work, pending, target, log


async def check(command, home, *, accounts_only=False, http=False):
    app=Installation(command,home)
    with app.run():
        assert not app.owner('snapshot')['accounts']
        token, reports = await account_checks(app)
        if not accounts_only:
            grant, work, pending, target, log = await start_agent(app, home, http=http)
    if not accounts_only:
        print('Stopped packaged Hitch during the ACP request.',flush=True)
    with app.run():
        await restored_accounts(app, token, reports)
        if accounts_only:
            return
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
            if http:
                assert 'mcp_http' in log.read_text(encoding='utf-8')
            print('Recovered without replay. Approved retry used', 'native MCP HTTP' if http else 'the installed stdio bridge',
                  'and returned the fixture finding.')


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('Use a Python interpreter with assertions enabled')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cli',type=Path,help='Path to HitchCLI or an installed hitch executable')
    selection=parser.add_mutually_exclusive_group()
    selection.add_argument('--accounts-only',action='store_true',help='Only exercise local accounts and grant isolation')
    selection.add_argument('--http-only',action='store_true',help='Test accounts and ACP with the native HTTP transport')
    args=parser.parse_args()
    for mode in (['accounts'] if args.accounts_only else ['http'] if args.http_only else ['stdio','http']):
        with TemporaryDirectory() as tmp:
            asyncio.run(check(str(args.cli.resolve(strict=True)),Path(tmp),accounts_only=mode=='accounts',http=mode=='http'))
            if args.accounts_only:
                print('Passed packaged folder, SQLite and independent grant checks. Skipped the agent bridge.')
