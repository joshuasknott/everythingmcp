"""Entirely disposable local installation for the cross-client acceptance run."""
import asyncio
from contextlib import asynccontextmanager, contextmanager, ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from queue import Queue
import secrets
import subprocess
import sys
import threading
import time
from unittest.mock import patch

from cryptography.fernet import Fernet
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from everythingmcp import samples
from everythingmcp.adapters import ADAPTERS
from everythingmcp.desktop import LocalServer

FIXTURES = Path(__file__).resolve().parent / 'fixtures'
EXTRA = [('personal', 'gmail', 'Personal Gmail', 'personal@example.test'),
         ('archive', 'gmail', 'Archive Gmail', 'archive@example.test')]
ACCOUNTS = samples.ACCOUNTS + EXTRA
MAIL = ['checkout-gmail','checkout-outlook','checkout-university']


class TestSite(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.path != '/checkout':
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.end_headers()
        self.wfile.write(b"""<!doctype html><title>Hitch checkout test store</title>
        <h1>Checkout</h1><label><input id="card" type="checkbox">Use saved card</label>
        <button>Place order</button><output role="status"></output>
        <script>document.querySelector('button').onclick=async()=>{
          const r=await fetch('/orders',{method:'POST',body:document.getElementById('card').checked?'saved':'new'})
          document.querySelector('output').textContent=await r.text()
        }</script>""")

    def do_POST(self):
        if self.path != '/orders':
            self.send_error(404)
            return
        saved = self.rfile.read(int(self.headers.get('Content-Length', '0'))) == b'saved'
        self.server.orders.append(saved)
        self.send_response(409 if saved else 201)
        self.end_headers()
        self.wfile.write(b'Payment session expired' if saved else b'Order placed')


class Synthetic:
    """The provider boundary is the only account seam. No real endpoint exists."""
    def __init__(self, lab, provider):
        self.lab, self.provider = lab, provider

    def _identity(self, token):
        return next((i,identity) for i,p,_,identity in ACCOUNTS if p==self.provider and self.lab.keys[i]==token)

    def identity(self, token):
        return self._identity(token)[1]

    def search(self, token, query, cursor):
        i, _ = self._identity(token)
        self.lab.reads.add(i)
        return [r for r in samples.FIXTURES.get(i, []) if query.casefold() in
                (r['title']+' '+r['summary']).casefold()], None

    def read(self, token, native):
        i, _ = self._identity(token)
        self.lab.reads.add(i)
        return next(r for r in samples.FIXTURES[i] if r['native_id']==native)

    def action(self, token, native, action, body, **_):
        i, _ = self._identity(token)
        self.lab.deliveries.append((i,native,action,body))


class Lab:
    def __init__(self, root):
        self.root = root
        self.key = Fernet.generate_key()
        self.stack = ExitStack()
        self.keys = {i:secrets.token_urlsafe(24) for i,*_ in ACCOUNTS}
        self.reads, self.deliveries, self.accounts, self.agents = set(), [], {}, {}
        self.server = None

    def __enter__(self):
        try:
            site = self.stack.enter_context(ThreadingHTTPServer(('127.0.0.1',0),TestSite))
            site.orders = self.orders = []
            self.site = f'http://127.0.0.1:{site.server_port}'
            thread = threading.Thread(target=site.serve_forever, daemon=True)
            thread.start()
            self.stack.callback(thread.join, 3)
            self.stack.callback(site.shutdown)
            self.stack.enter_context(patch.dict(ADAPTERS, {p:Synthetic(self,p) for _,p,*_ in ACCOUNTS}))
            self.start(0)
            return self
        except BaseException:
            self.stack.close()
            raise

    def start(self, port):
        self.server = self.stack.enter_context(LocalServer(
            self.root / 'checkout.sqlite', self.key, port=port, live_writes=True))
        self.base = self.server.url

    def restart(self):
        port = int(self.base.rsplit(':',1)[1])
        self.server.close()
        self.start(port)

    def __exit__(self, *_):
        self.stack.close()

    def owner(self, operation, **data):
        response = httpx.post(self.base+'/api/owner/'+operation, json=data, timeout=60, trust_env=False,
                              headers={'Origin':self.base,'Authorization':'Bearer '+self.server.owner})
        if not response.is_success:
            raise AssertionError(f'{operation}: {response.status_code} {response.json().get("error")}')
        return response.json()

    def setup(self, browser_path, *, installed=None):
        for i, provider, label, _ in ACCOUNTS:
            response = self.owner('connect',provider=provider,label=label,token=self.keys[i],write=i in MAIL)
            self.accounts[i] = response['id']
        config = dict(kind='stdio', command=sys.executable, args=[
            '-I',str(FIXTURES/'browser_mcp.py'),'--site',self.site],
            env={'EMCP_TEST_CHROMIUM':browser_path}, timeout=45)
        source = self.owner('add_source', label='Checkout browser', config=config, confirm=True)
        self.tool = next(t['id'] for t in source['tools'] if t['name']=='test_checkout')
        self.excluded = next(t['id'] for t in source['tools'] if t['name']=='excluded_admin')
        profiles = {
            'Devin': ('The saved-card flow reuses a stale session in shop/web#418.', .5),
            'Antigravity': ('Ran the reproduction.', .4),
            'Claude': ('Both findings point to a stale session. Refresh it before retrying. '
                       'Draft: Thank you for the report. We reproduced the issue with saved cards. '
                       'Entering the card again is a temporary workaround.', .2),
            'Standby': ('This request should be stopped.', 40),
        }
        connections = dict(installed or {})
        for name, (answer,wait) in profiles.items():
            if installed and name != 'Devin':
                continue
            args = ['-I',str(FIXTURES/'agent_acp.py'),'--name',name,'--answer',answer,'--wait',str(wait),
                    '--tool','first','--arguments','{"saved_card":true}']
            if name == 'Antigravity':
                args.append('--mcp-http')
            if installed:
                args.append('--prompt-digest')
            connections[name] = dict(kind='acp',command=sys.executable, args=args, timeout=75, model='fixture-fast',
                                     models=['fixture-fast','fixture-deep'])
        for name, profile in connections.items():
            self.agents[name] = self.owner('add_agent',label=name+' · isolated',profile=profile,confirm=True)['id']
        browser_agents = ('Antigravity',) if installed else ('Devin','Antigravity')
        access = dict(agents={i:'allow' for i in self.agents.values()}, tools={self.tool:'allow'},
                      default_agent=self.agents['Claude'],
                      default_model=installed['Claude']['model'] if installed else 'fixture-deep',
                      agent_tools={self.agents[k]:[self.tool] for k in browser_agents})
        self.full = self.owner('grant',name='Codex',accounts=[self.accounts[i] for i in MAIL+['checkout-github']],
                               permissions=['search','read','reply'],access=access,duration=3600)

    def add_small(self):
        self.small = self.owner('grant',name='Second app',accounts=[],permissions=[],
                                access={'tools':{self.tool:'allow'}},duration=3600)


@asynccontextmanager
async def sdk(base, token):
    async with httpx.AsyncClient(headers={'Authorization':'Bearer '+token},trust_env=False,timeout=45) as client:
        async with streamable_http_client(base+'/mcp',http_client=client) as (reader,writer,_):
            async with ClientSession(reader,writer) as session:
                await session.initialize()

                async def call(name, *, denied=False, **args):
                    if name=='tools/list':
                        return {t.name for t in (await session.list_tools()).tools}
                    result=await session.call_tool(name,arguments=args)
                    text=result.content[0].text
                    assert result.isError==denied, (name, text[:180])
                    return text if denied else json.loads(text)

                yield call


@asynccontextmanager
async def codex(base, token, home):
    """Real Codex app-server thread reusing its own MCP connection, no model calls."""
    config=home/'.codex'
    config.mkdir(parents=True,exist_ok=True)
    (config/'config.toml').write_text(
        'mcp_oauth_credentials_store="file"\n[analytics]\nenabled=false\n'
        f'[mcp_servers.hitch]\nurl="{base}/mcp"\nbearer_token_env_var="TEST_HITCH_GRANT"\n',
        encoding='utf-8')
    env={k:v for k,v in os.environ.items() if k.upper() in ('PATH','PATHEXT','SYSTEMROOT','TEMP','TMP','WINDIR','COMSPEC')}
    env.update(CODEX_HOME=str(config),HOME=str(home),USERPROFILE=str(home),TEST_HITCH_GRANT=token,
               APPDATA=str(home),LOCALAPPDATA=str(home),GIT_ALLOW_PROTOCOL='file')
    proc=subprocess.Popen(['codex','--disable','plugins','app-server','--stdio'],cwd=home,env=env,
        stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding='utf-8')
    messages=Queue()
    def read():
        for line in proc.stdout:
            messages.put(json.loads(line))
        messages.put(None)
    worker=threading.Thread(target=read,daemon=True)
    worker.start()
    counter=0

    def send(method, params, notify=False):
        nonlocal counter
        counter+=1
        request=dict(jsonrpc='2.0',method=method,params=params)
        if not notify:
            request['id']=counter
        proc.stdin.write(json.dumps(request)+'\n')
        proc.stdin.flush()
        while not notify:
            reply=messages.get(timeout=50)
            if not reply:
                raise RuntimeError('Codex closed before returning a response')
            if reply.get('id')==counter:
                if 'error' in reply:
                    raise RuntimeError('Codex request failed: '+method)
                return reply['result']

    try:
        send('initialize',dict(clientInfo=dict(name='hitch_acceptance',version='2'),capabilities=dict(experimentalApi=True)))
        send('initialized',{},True)
        info=send('thread/start',dict(ephemeral=True,cwd=str(home),sandbox='read-only',approvalPolicy='never'))
        thread_id=info['thread']['id']
        status=send('mcpServerStatus/list',dict(threadId=thread_id,serverName='hitch',detail='toolsAndAuthOnly'))
        tools=set(status['data'][0]['tools'])
        async def call(name, *, denied=False, **args):
            if name=='tools/list':
                return tools
            result=await asyncio.to_thread(send,'mcpServer/tool/call',
                dict(threadId=thread_id,server='hitch',tool=name,arguments=args))
            text=result['content'][0]['text']
            assert bool(result.get('isError'))==denied, (name,text[:180])
            return text if denied else json.loads(text)
        yield call
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=6)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait(timeout=5)
        worker.join(timeout=2)
        proc.stdout.close()


async def poll(call, task):
    deadline = time.monotonic()+80
    while time.monotonic()<deadline:
        task=await call('task_status',id=task['id'],wait_seconds=5)
        if task['state'] not in ('queued','running'):
            assert task['state']=='completed', (task['label'],task['state'],task.get('error'))
            return task
    raise TimeoutError('Task did not complete')
