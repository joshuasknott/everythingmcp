"""Exercise a disposable Hitch CLI and two independent Python MCP client processes.

By default all sources are local fixtures. --public-crossref permits anonymous
lookups of a fixed public phrase and one DOI, without any private data or keys.
"""
import argparse
import asyncio
from contextlib import asynccontextmanager, closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import quote


QUERY = 'general relativity'
HERE = Path(__file__).resolve()


async def worker():
    """Only a loopback URL and this one client's bearer arrive on the private pipe."""
    import httpx
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    def send(value):
        print(json.dumps(value, allow_nan=False), flush=True)

    config = json.loads(sys.stdin.readline())
    endpoint = 'http://127.0.0.1:' + str(int(config['port'])) + '/mcp'
    headers = {'Authorization':'Bearer '+config['token']}
    async with httpx.AsyncClient(headers=headers,trust_env=False,timeout=45) as http:
        async with streamable_http_client(endpoint,http_client=http) as (reader,writer,_):
            async with ClientSession(reader,writer) as session:
                await session.initialize()
                send({'pid':os.getpid()})
                while line := await asyncio.to_thread(sys.stdin.readline):
                    name, args = json.loads(line)
                    if name == 'tools/list':
                        send({'value':[t.name for t in (await session.list_tools()).tools]})
                    elif name == 'status':
                        result = await http.post(endpoint,json=dict(jsonrpc='2.0',id=1,method='tools/list'))
                        send({'value':result.status_code})
                    else:
                        result = await session.call_tool(name,arguments=args)
                        text = result.content[0].text
                        send({'error':text} if result.isError else {'value':json.loads(text)})


@asynccontextmanager
async def client(app,grant,name):
    home = app.home/name
    home.mkdir(exist_ok=True)
    env = {k:v for k,v in os.environ.items() if k.upper() in
           ('SYSTEMROOT','COMSPEC','WINDIR','PATH','PATHEXT','LANG')}
    env.update(dict.fromkeys(('HOME','USERPROFILE','APPDATA','LOCALAPPDATA','TEMP','TMP','TMPDIR'),str(home)))
    proc = await asyncio.create_subprocess_exec(sys.executable,'-I',str(HERE),'--client',
        cwd=home,env=env,stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,
        limit=3_000_000,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))

    async def request(value):
        proc.stdin.write((json.dumps(value)+'\n').encode())
        await proc.stdin.drain()
        reply = await asyncio.wait_for(proc.stdout.readline(),65)
        if not reply:
            raise RuntimeError('MCP client exited before replying')
        return json.loads(reply)

    async def call(operation, *, denied=False, **args):
        response = await request([operation,args])
        if denied:
            expected = {'search':'Search scope denied','read':'Grant does not allow account or operation'}
            assert response.get('error') == expected.get(operation,'Tool is not available to this grant'), (
                name,operation,'expected explicit permission denial')
        else:
            assert 'value' in response, (name,operation,'unexpected failure')
        return response.get('value')

    try:
        hello = await request(dict(port=app.port,token=grant['token']))
        # Windows venv launchers can create a separate interpreter process.
        # Use the PID that actually initialized the SDK session.
        yield hello['pid'],call
    finally:
        proc.stdin.close()
        try:
            await asyncio.wait_for(proc.wait(),12)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise
        if proc.returncode != 0:
            raise RuntimeError(f'{name} failed with exit code {proc.returncode}')


def digest(paths):
    return [(p.stat().st_mtime_ns,hashlib.sha256(p.read_bytes()).digest()) for p in paths]


def prepare(app,public):
    def connect(kind,label,**settings):
        return app.owner('connect_source_account',provider=kind,label=label,
                         settings=settings,confirm=True)['id']

    notes = {}
    paths = []
    for label in ('Work','University','Personal'):
        folder = app.home/label
        folder.mkdir()
        path = folder/'brief.md'
        path.write_text(f'{label} notes on {QUERY}.',encoding='utf-8')
        paths.append(path)
        notes[label] = connect('local_files', label,path=str(folder))
    database = app.home/'papers.sqlite'
    paths.append(database)
    with closing(sqlite3.connect(database)) as db, db:
        db.execute('CREATE TABLE records(id INTEGER PRIMARY KEY,title TEXT,body TEXT,secret TEXT)')
        db.execute('INSERT INTO records VALUES(1,?,?,?)',('Library',QUERY+' references.','excluded field'))
    library = connect('sqlite','Library',table='records',path=str(database))
    research = connect('crossref','Public metadata') if public else None
    visible = [notes['Work'],notes['University'],library] + ([research] if public else [])
    primary = app.owner('grant',name='Main reader',accounts=visible,permissions=['search','read'])
    limited = app.owner('grant',name='Study app',accounts=[notes['University']],permissions=['search','read'])
    return notes,library,research,paths,primary,limited


async def run(cli,home,public):
    sys.path.insert(0,str(HERE.parents[1]))
    from scripts.check_package import Installation
    app = Installation(cli,home)
    with app.run():
        assert not app.owner('accounts')
        notes,library,research,paths,primary,limited = prepare(app,public)
        before = digest(paths)
        work,shared,private = notes['Work'],notes['University'],notes['Personal']
        async with client(app,primary,'main') as (a,first), client(app,limited,'study') as (b,second):
            assert len({a,b,os.getpid()}) == 3
            print(f'Independent MCP clients {a} and {b}.',flush=True)
            identities = {x['id']:x for x in await first('accounts')}
            assert set(identities) == {work,shared,library} | ({research} if public else set())
            assert len({x['identity'] for x in identities.values()}) == len(identities)
            assert [x['id'] for x in await second('accounts')] == [shared]
            for call in (first,second):
                assert not set(await call('tools/list')) & {'propose_action','start_agent','invoke_tool'}
                await call('start_agent',agent_id='not-shared',prompt='Denied test',denied=True)
                await call('read',account_id=private,native_id='brief.md',denied=True)
                await call('search',accounts=[private],query=QUERY,denied=True)
                await call('propose_action',account_id=shared,native_id='brief.md',
                           action='reply',body='Denied test',denied=True)
            await second('read',account_id=work,native_id='brief.md',denied=True)
            await second('search',accounts=[library],query=QUERY,denied=True)
            assert (await second('read',account_id=shared,native_id='brief.md'))['summary'].startswith('University')
            # This constant is the only search term sent to an external API.
            results = await first('search',query=QUERY)
            assert {a['status'] for a in results['accounts']} == {'ok'}, 'A selected provider was unavailable'
            assert {i['account_id'] for i in results['items']} == set(identities)
            assert not any(s in str(results) for s in ('Personal notes','excluded field',str(home)))
            for row in results['items']:
                account = identities[row['account_id']]
                assert row['account_identity'] == account['identity']
                assert row['account_label'] == account['label'] and row['provider'] == account['provider']
            narrowed = await first('search',query=QUERY,accounts=[work,shared])
            assert {x['account_id'] for x in narrowed['accounts']} == {work,shared}
            assert {x['account_id'] for x in narrowed['items']} == {work,shared}
            assert {x['native_id'] for x in narrowed['items']} == {'brief.md'}
            for row in narrowed['items']:
                account = row['account_id']
                detail = await first('read',account_id=account,native_id=row['native_id'])
                assert detail['summary'] == f'{identities[account]["label"]} notes on {QUERY}.'
                assert detail['account_identity'] == row['account_identity']
            print('Same filename resolved to two approved identities. Personal denied to both readers.',flush=True)
            if public:
                paper = next(x for x in results['items'] if x['account_id']==research and x.get('url'))
                detail = await first('read',account_id=research,native_id=paper['native_id'])
                assert detail['url'] == paper['url'] == 'https://doi.org/'+quote(detail['native_id'],safe='/')
                assert detail['summary'] and detail['title'] == paper['title']
                assert detail['account_identity'] == identities[research]['identity']
                await second('read',account_id=research,native_id=paper['native_id'],denied=True)
                print('Live anonymous Crossref search and exact DOI read passed.',detail['url'],flush=True)
            folder = home/'Work'
            away = folder.rename(home/'Offline')
            try:
                partial = await first('search',query=QUERY,accounts=[work,shared,library])
                assert {a['account_id']:a['status'] for a in partial['accounts']} == {
                    work:'unavailable',shared:'ok',library:'ok'}
                assert {i['account_id'] for i in partial['items']} == {shared,library}
            finally:
                away.rename(folder)
            app.owner('revoke',id=limited['id'])
            assert await second('status') == 401
            assert (await first('read',account_id=work,native_id='brief.md'))['summary'].startswith('Work')
            print('One unavailable folder left both other sources usable. Revoked client received HTTP 401.',flush=True)
    with app.run():
        async with client(app,primary,'main') as (_,restored):
            assert {a['id']:a for a in await restored('accounts')} == identities
            detail = await restored('read',account_id=library,native_id='1')
            assert detail['summary'] == QUERY+' references.' and 'excluded field' not in str(detail)
            assert detail['account_identity'] == identities[library]['identity']
            assert (await restored('read',account_id=shared,native_id='brief.md'))['summary'].startswith('University')
        import httpx
        response = httpx.post(app.base+'/mcp',headers={'Authorization':'Bearer '+limited['token']},
                              json=dict(jsonrpc='2.0',id=2,method='tools/list'),trust_env=False)
        assert response.status_code == 401
        assert not app.owner('pending')
    assert digest(paths) == before
    print('Restart preserved original scope and revocation. No drafts or source changes.',flush=True)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Keep Python assertions enabled')
    if sys.argv[1:] == ['--client']:
        asyncio.run(worker())
    else:
        parser=argparse.ArgumentParser(description=__doc__)
        parser.add_argument('cli',type=Path,help='Trusted HitchCLI or installed hitch executable')
        parser.add_argument('--public-crossref',action='store_true',help='Include a live anonymous Crossref lookup')
        args=parser.parse_args()
        with TemporaryDirectory(prefix='hitch-native-') as tmp:
            asyncio.run(run(str(args.cli.resolve(strict=True)),Path(tmp).resolve(),args.public_crossref))
