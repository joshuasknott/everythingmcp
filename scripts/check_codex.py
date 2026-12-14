"""Run a real Codex MCP client against synthetic accounts, without model calls."""
from contextlib import ExitStack
import itertools
import json
import os
from pathlib import Path
from queue import Queue
import re
import secrets
import ssl
import subprocess
import sys
import tempfile
import threading
from urllib.parse import urlsplit

import httpx
from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
from everythingmcp import clients
from everythingmcp.store import Store
from http_fixture import LiveServer


def consent(base, url, owner, context):
    if not url.startswith(base + '/authorize?'):
        raise ValueError('Expected local authorization URL')
    with httpx.Client(base_url=base, trust_env=False, verify=context, headers={'Origin':base}) as browser:
        location = browser.get(url).headers['location']
        if not location.startswith(base + '/consent?'):
            raise RuntimeError('Consent rejected by broker')
        def hidden(response):
            response.raise_for_status()
            return {k: re.search('name="'+k+'" value="([^"]+)"',response.text).group(1) for k in ('request','csrf')}
        page = browser.get(location)
        page = browser.post('/consent',data={**hidden(page),'decision':'unlock','owner_token':owner})
        redirect = browser.post('/consent',data={**hidden(page),'decision':'approve','account':'demo-work-gmail',
                                                  'permission':['search','read'],'limits.demo-work-gmail':'Label_1','duration':'3600'})
        callback = redirect.headers['location']
        if urlsplit(callback).hostname not in ('localhost','127.0.0.1'):
            raise RuntimeError('Unexpected callback origin')
        response = browser.get(callback)
        if response.status_code >= 400:
            raise RuntimeError('Callback failed')


def exercise(process, base, store, owner, cwd, observed, context):
    messages = Queue()
    def read():
        for line in process.stdout:
            messages.put(json.loads(line))
    threading.Thread(target=read,daemon=True).start()
    counter = itertools.count(1)
    def send(method, params, request=True):
        message = dict(jsonrpc="2.0",method=method,params=params)
        if request:
            message['id']=next(counter)
        process.stdin.write(json.dumps(message)+'\n')
        process.stdin.flush()
        if request:
            while True:
                reply=messages.get(timeout=25)
                if reply.get('id')==message['id']:
                    if 'error' in reply:
                        raise RuntimeError(method + ': ' + reply['error']['message'].split('?')[0][:180])
                    return reply['result']
    send('initialize',{'clientInfo':{'name':'emcp_test','version':'1'},'capabilities':{'experimentalApi':True}})
    send('initialized',{},False)
    login=send('mcpServer/oauth/login',{'name':'everythingmcp','clientRegistration':'dcr','timeoutSecs':45})
    consent(base, login['authorizationUrl'], owner, context)
    while True:
        notification = messages.get(timeout=25)
        if notification.get('method')=='mcpServer/oauthLogin/completed':
            if not notification['params']['success']:
                raise RuntimeError('OAuth exchange failed')
            break
    print('Codex DCR, consent and local OAuth callback passed', flush=True)
    info=send('thread/start',{'ephemeral':True,'cwd':str(cwd),'sandbox':'read-only','approvalPolicy':'never'})
    thread=info['thread']['id']
    result=send('mcpServerStatus/list',{'threadId':thread,'serverName':'everythingmcp','detail':'toolsAndAuthOnly'})
    tools=result['data'][0]['tools']
    if not {'accounts','search','read'}<=set(tools) or 'propose_action' in tools:
        raise RuntimeError('Unexpected tool listing: '+str(list(tools)))
    def call(tool, args):
        result=send('mcpServer/tool/call',{'server':'everythingmcp','threadId':thread,'tool':tool,'arguments':args})
        if result.get('isError'):
            raise RuntimeError('Tool returned an error')
        return json.loads(result['content'][0]['text'])
    found=call('search',{})
    if [(x['account_id'],x['native_id']) for x in found['items']] != [('demo-work-gmail','g-101')]:
        raise RuntimeError('Unexpected scoped results')
    item=call('read',{'account_id':'demo-work-gmail','native_id':'g-101'})
    if item['title']!='Q4 roadmap review':
        raise RuntimeError('Read failed')
    print('Codex tool listing, label-limited search and read passed',flush=True)
    store.revoke_all()
    observed.clear()
    try:
        call('search',{})
    except RuntimeError:
        if ('POST','/mcp',401) not in observed or ('POST','/mcp',200) in observed:
            raise RuntimeError('Expected a rejected request after revocation')
        print('Revocation stopped subsequent access (broker returned HTTP 401)')
    else:
        raise RuntimeError('Revocation failed')


def main():
    with tempfile.TemporaryDirectory() as tmp:
        home=Path(tmp)
        owner=secrets.token_urlsafe(32)
        store=Store(str(home/'demo.sqlite'),Fernet.generate_key(),demo=True)
        store.seed()
        observed=[]
        with ExitStack() as stack:
            config=home/'.codex'
            config.mkdir()
            (config/'config.toml').write_text('mcp_oauth_credentials_store = "file"\n[analytics]\nenabled = false\n')
            env={k:v for k,v in os.environ.items() if k.upper() in ('PATH','PATHEXT','SYSTEMROOT','TEMP','TMP','WINDIR','COMSPEC')}
            env.update(CODEX_HOME=str(config),HOME=tmp,USERPROFILE=tmp,GIT_ALLOW_PROTOCOL='file')
            caddy=os.getenv('EMCP_TEST_CADDY')
            def observe(*event):
                observed.append(event)
            if caddy:
                from test_https import make_tls, local_proxy
                make_tls(home)
                context=ssl.create_default_context(cafile=home/'ca.pem')
                base=local_proxy(stack,home,store,caddy,context,owner=owner,observer=observe)
                env['CODEX_CA_CERTIFICATE']=str(home/'ca.pem')
                with (config/'config.toml').open('a') as f:
                    f.write('\n[mcp_servers.everythingmcp]\nurl = "'+base+'/mcp"\n')
            else:
                context=True
                server=LiveServer(store,owner,observer=observe,loop='asyncio:SelectorEventLoop')
                stack.callback(server.close)
                base=server.base
                clients.configure('codex',base+'/mcp',home=home)
            process=subprocess.Popen(['codex','--disable','plugins','app-server','--stdio'],cwd=tmp,env=env,stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding='utf-8')
            try:
                exercise(process,base,store,owner,home,observed,context)
            finally:
                process.stdin.close()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    process.wait()


if __name__=='__main__':
    main()
