"""Opt-in live public reads. No sign-in, external writes, personal accounts or models."""
import argparse
import asyncio
import json
from pathlib import Path
import re
import secrets
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cryptography.fernet import Fernet
import httpx

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from checkout_lab import codex, poll, sdk
from everythingmcp import provider
from everythingmcp.adapters import ADAPTERS
from everythingmcp.desktop import LocalServer


async def check(root, use_codex):
    transport=provider._transport.handle_request
    calls=[]
    token=secrets.token_urlsafe(24)
    def anonymous(request):
        # Only a public repository search and a single public issue are in scope.
        url=request.url
        assert request.method=='GET' and url.scheme=='https' and url.host=='api.github.com'
        assert request.headers.pop('Authorization')=='Bearer '+token
        if url.path=='/search/issues':
            assert url.params['q']=='is:issue is:open repo:python/cpython'
            calls.append('search')
        else:
            assert re.fullmatch('/repos/python/cpython/issues/[1-9][0-9]*',url.path)
            calls.append('read')
        return transport(request)

    with LocalServer(root/'read-only.sqlite',Fernet.generate_key(),port=0) as broker, \
         patch.object(ADAPTERS['github'],'identity',return_value='Simulated public reader'), \
         patch.object(provider._transport,'handle_request',side_effect=anonymous):
        def manage(op,**body):
            r=httpx.post(broker.url+'/api/owner/'+op,json=body,timeout=60,trust_env=False,
                         headers={'Origin':broker.url,'Authorization':'Bearer '+broker.owner})
            assert r.is_success, (op, r.status_code, r.text[:140])
            return r.json()

        source=manage('add_source',label='Microsoft Learn',confirm=True,
                      config={'kind':'http','url':'https://learn.microsoft.com/api/mcp','timeout':45})
        tool,=[item for item in source['tools'] if item['name']=='microsoft_docs_search']
        tool_id=tool['id']
        assert 'query' in tool['input_schema']['properties']
        account=manage('connect',label='Public issues',provider='github',token=token)['id']
        grant=manage('grant',name='Public reference',accounts=[account],permissions=['search','read'],
                     restrictions={account:['python/cpython']},access={'tools':{tool_id:'allow'}},duration=300)
        client=codex(broker.url,grant['token'],root/'codex') if use_codex else sdk(broker.url,grant['token'])
        async with client as call:
            visible=await call('discover')
            assert [t['id'] for t in visible['tools']]==[tool_id] and not visible['agents']
            assert 'propose_action' not in await call('tools/list')
            result=await call('search',accounts=[account],query='is:issue is:open')
            assert result['items'], result['accounts'][0].get('reason','No public issues available')
            item=await call('read',account_id=account,native_id=result['items'][0]['native_id'])
            assert item['url'].startswith('https://github.com/python/cpython/issues/')
            await call('read',account_id=account,native_id='python/peps#1',denied=True)
            assert calls==['search','read']
            print('GitHub public search and issue read passed. Simulated identity, anonymous GETs only.',flush=True)
            request=await call('invoke_tool',tool_id=tool_id,arguments={'query':'Azure Storage blob versioning'})
            task=await poll(call,request)
            body=json.dumps(task['result'])
            assert 'https://learn.microsoft.com/' in body and 'versioning' in body.lower()
            print('Live Microsoft Learn MCP returned matching documentation and source links.',flush=True)
        manage('revoke',id=grant['id'])
        r=httpx.post(broker.url+'/mcp',trust_env=False,headers={'Authorization':'Bearer '+grant['token']},
                     json={'jsonrpc':'2.0','method':'tools/list','id':1})
        assert r.status_code==401
        manage('remove_source',id=source['id'])
        manage('disconnect',id=account)
        print('Revocation denied the original grant. Removed both disposable connections.')


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--codex',action='store_true',help='Use a disposable Codex thread in place of the SDK client')
    args=parser.parse_args()
    with TemporaryDirectory() as tmp:
        asyncio.run(check(Path(tmp),args.codex))
