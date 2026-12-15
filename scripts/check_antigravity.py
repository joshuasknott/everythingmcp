"""Check Antigravity CLI configuration and ACP discovery using synthetic data."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from queue import Queue
from unittest.mock import patch
from cryptography.fernet import Fernet

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from everythingmcp import clients, server
from everythingmcp.store import Store
from http_fixture import LiveServer


def probe(exe,env,home,observed,*,revoked):
    observed.clear()
    process=subprocess.Popen([str(exe.resolve()),'acp','--process-per-session','--disable-telemetry'],
        cwd=home,env=env,stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,encoding='utf-8')
    messages=Queue()
    def listen():
        for line in process.stdout:
            messages.put(json.loads(line))
    threading.Thread(target=listen,daemon=True).start()
    try:
        for ident,method,params in [
            (1,'initialize',dict(protocolVersion=1,clientCapabilities={},clientInfo={'name':'hitch','version':'2.0'})),
            (2,'session/new',dict(cwd=str(home),mcpServers=[])),
        ]:
            process.stdin.write(json.dumps(dict(jsonrpc='2.0',id=ident,method=method,params=params))+'\n')
            process.stdin.flush()
            while True:
                response=messages.get(timeout=15)
                if response.get('id')==ident:
                    if 'error' in response:
                        raise RuntimeError('Antigravity session setup failed at '+method)
                    break
        for _ in range(60):
            if revoked and 401 in observed:
                break
            if ('tools/list',200) in observed and ('server/discover',200) in observed:
                break
            time.sleep(.1)
        if revoked:
            if 401 not in observed or 200 in observed:
                raise RuntimeError('Expected rejection after revocation')
        elif not {('tools/list',200),('server/discover',200)}<=set(observed) or 400 in observed:
            raise RuntimeError('Discovery or tool listing failed')
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=10)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary',type=Path,default=shutil.which('agy'))
    exe=parser.parse_args().binary
    if not exe and os.getenv('LOCALAPPDATA'):
        exe=Path(os.environ['LOCALAPPDATA'])/'agy/bin/agy.exe'
    if not exe or not exe.is_file():
        parser.error('Pass --binary pointing to the installed agy command')
    with tempfile.TemporaryDirectory() as tmp:
        env={k:v for k,v in os.environ.items() if k.upper() in ('PATH','PATHEXT','SYSTEMROOT','WINDIR','COMSPEC')}
        env.update(HOME=tmp,USERPROFILE=tmp,APPDATA=tmp,LOCALAPPDATA=tmp,TMP=tmp,TEMP=tmp,
                   XDG_CONFIG_HOME=tmp,AGY_DISABLE_AUTO_UPDATE='1',GIT_ALLOW_PROTOCOL='file',
                   GEMINI_API_KEY='synthetic-test-only',GOOGLE_GEMINI_BASE_URL='http://127.0.0.1:9')
        home=Path(tmp)
        config_file=home/'.gemini/antigravity-cli/settings.json'
        config_file.parent.mkdir(parents=True)
        config_file.write_text(json.dumps({'modelProvider':'gemini'}),encoding='utf-8')
        store=Store(str(home/'sample.sqlite'),Fernet.generate_key(),demo=True)
        store.seed()
        observed=[]
        def observe(method,path,status):
            if method=='POST' and path=='/mcp':
                observed.append(status)
        dispatch=server.mcp_response
        def capture(request,broker,grant,body,runtime):
            response=dispatch(request,broker,grant,body,runtime)
            observed.append((body.get('method'),response.status_code))
            return response
        with patch.object(server,'mcp_response',capture),closing(LiveServer(store,'synthetic-owner-for-acceptance',observer=observe)) as srv:
            url=srv.base+'/mcp'
            clients.configure('antigravity',url,home=home)
            result=subprocess.run([str(exe.resolve()),'mcp','list'],env=env,cwd=tmp,timeout=15,
                                  capture_output=True,encoding='utf-8',errors='replace',check=True)
            if not re.search(r'^hitch\s+http\s+enabled\s+'+re.escape(url)+r'\s*$',result.stdout,re.M):
                raise RuntimeError('Generated MCP configuration was not recognised')
            path=clients._path('antigravity',home)
            config=json.loads(path.read_text())
            grant=store.create_grant('Antigravity',['demo-work-gmail'],['search','read'],duration=300)
            config['mcpServers']['hitch']['headers']={'Authorization':'Bearer '+grant['token']}
            path.write_text(json.dumps(config))
            try:
                probe(exe,env,home,observed,revoked=False)
            finally:
                store.revoke(grant['id'])
            probe(exe,env,home,observed,revoked=True)
            print('Antigravity CLI recognised the HTTP endpoint, discovered tools via ACP and was denied after revocation.')


if __name__=='__main__':
    main()
