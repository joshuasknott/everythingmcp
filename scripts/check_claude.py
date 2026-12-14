"""Check Claude Code's MCP transport and tool calls with a scripted local model."""
import argparse
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading

from cryptography.fernet import Fernet

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from everythingmcp import clients
from everythingmcp.store import Store
from http_fixture import LiveServer


def check_tools(binary,env,home,settings,store,grant):
    """Serve deterministic tool choices on loopback. No model or user account is used."""
    prefix='mcp__everythingmcp__'
    completed=threading.Event()
    events=[]

    class Gateway(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def do_POST(self):
            body=json.loads(self.rfile.read(int(self.headers['content-length'])))
            if self.path.startswith('/v1/messages/count_tokens'):
                self.send_response(200)
                self.send_header('Content-Type','application/json')
                self.end_headers()
                self.wfile.write(b'{"input_tokens":50}')
                return
            if not self.path.startswith('/v1/messages'):
                self.send_error(404)
                return
            tools={t['name'] for t in body.get('tools',[])}
            targets={t.removeprefix(prefix) for t in tools if t.startswith(prefix)}
            results={b['tool_use_id']:b for m in body['messages'] if isinstance(m.get('content'),list)
                     for b in m['content'] if b.get('type')=='tool_result'}
            block=dict(type='text',text='Local check finished')
            if targets:
                events.append((sorted(targets),len(results)))
                if targets=={'search','read','accounts'}:
                    if 'toolu_query' not in results:
                        block=dict(type='tool_use',id='toolu_query',name=prefix+'search',input={})
                    else:
                        search=json.dumps(results['toolu_query'])
                        if 'Q4 roadmap review' in search and 'Weekend plans' not in search:
                            if 'toolu_open' not in results:
                                block=dict(type='tool_use',id='toolu_open',name=prefix+'read',
                                           input={'account_id':'demo-work-gmail','native_id':'g-101'})
                            elif 'Maya:' in json.dumps(results['toolu_open']):
                                completed.set()
            self.respond(block,body)

        def respond(self,block,body):
            msg=dict(type='message',id='msg_test',role='assistant',model=body['model'],content=[],
                     stop_reason=None,stop_sequence=None,usage={'input_tokens':10,'output_tokens':0})
            reason='tool_use' if block['type']=='tool_use' else 'end_turn'
            self.send_response(200)
            self.send_header('Content-Type','text/event-stream' if body.get('stream') else 'application/json')
            self.end_headers()
            if not body.get('stream'):
                self.wfile.write(json.dumps({**msg,'content':[block],'stop_reason':reason}).encode())
                return
            def event(kind,**parts):
                data=json.dumps({'type':kind,**parts})
                self.wfile.write(f'event: {kind}\ndata: {data}\n\n'.encode())
            event('message_start',message=msg)
            if reason=='tool_use':
                start={**block,'input':{}}
                delta=dict(type='input_json_delta',partial_json=json.dumps(block['input']))
            else:
                start=dict(type='text',text='')
                delta=dict(type='text_delta',text=block['text'])
            event('content_block_start',index=0,content_block=start)
            event('content_block_delta',index=0,delta=delta)
            event('content_block_stop',index=0)
            event('message_delta',delta={'stop_reason':reason,'stop_sequence':None},usage={'output_tokens':10})
            event('message_stop')

    with ThreadingHTTPServer(('127.0.0.1',0),Gateway) as gateway:
        worker=threading.Thread(target=gateway.serve_forever,daemon=True)
        worker.start()
        try:
            local=dict(env,ANTHROPIC_BASE_URL=f'http://127.0.0.1:{gateway.server_port}',
                       ANTHROPIC_API_KEY='local-synthetic-fixture',ENABLE_TOOL_SEARCH='false')
            result=subprocess.run([binary,'-p','Test the synthetic inbox.','--tools','','--strict-mcp-config',
                '--mcp-config',str(settings),'--permission-mode','dontAsk','--no-session-persistence',
                '--allowedTools',prefix+'search',prefix+'read','--max-turns','4'],
                env=local,cwd=home,timeout=45,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        finally:
            gateway.shutdown()
            worker.join(2)
    audit={e['event'] for e in store.audit_log() if e['grant_id']==grant['id'] and e['outcome']=='ok'}
    if result.returncode or not completed.is_set() or not {'search','read'}<=audit:
        raise RuntimeError(f'Claude Code tool check failed with exit {result.returncode}, observed {events}, audit {audit}')
    print('Claude Code received a scoped search result and read a synthetic message using a local scripted gateway')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary',default=shutil.which('claude'))
    binary=parser.parse_args().binary
    if not binary:
        parser.error('Provide a Claude Code executable using --binary')
    with tempfile.TemporaryDirectory() as tmp:
        home=Path(tmp)
        store=Store(str(home/'test.sqlite'),Fernet.generate_key(),demo=True)
        store.seed()
        observed=[]
        def observe(method,path,status):
            if method=='POST' and path=='/mcp':
                observed.append(status)
        with closing(LiveServer(store,secrets.token_urlsafe(36),observer=observe)) as server:
            env={k:v for k,v in os.environ.items() if k.upper() in
                 ('PATH','PATHEXT','SYSTEMROOT','WINDIR','COMSPEC')}
            env.update(HOME=tmp,USERPROFILE=tmp,APPDATA=tmp,LOCALAPPDATA=tmp,TMP=tmp,TEMP=tmp,
                       CLAUDE_CONFIG_DIR=tmp,CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1',
                       DISABLE_TELEMETRY='1',DISABLE_ERROR_REPORTING='1',DISABLE_AUTOUPDATER='1',
                       GIT_ALLOW_PROTOCOL='file')
            clients.configure('claude',server.base+'/mcp',home=home)
            path=home/'.claude.json'
            initial=json.loads(path.read_text())
            def probe(expected):
                observed.clear()
                subprocess.run([binary,'mcp','list'],cwd=tmp,env=env,timeout=35,
                               stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                if expected not in observed or any(status!=expected for status in observed):
                    raise RuntimeError(f'Expected MCP HTTP {expected}, observed {observed}')
                print('Claude Code MCP probe returned HTTP',expected,flush=True)
            probe(401)
            grant=store.create_grant('Claude Code',['demo-work-gmail'],['search','read'],
                                     {'demo-work-gmail':['Label_1']},duration=300)
            initial['mcpServers']['everythingmcp']['headers']={'Authorization':'Bearer '+grant['token']}
            path.write_text(json.dumps(initial))
            try:
                probe(200)
                settings=home/'test-mcp.json'
                settings.write_text(json.dumps(initial))
                check_tools(binary,env,home,settings,store,grant)
            finally:
                store.revoke(grant['id'])
            probe(401)


if __name__=='__main__':
    main()
