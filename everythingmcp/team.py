"""Operator-managed workspaces on separate HTTPS hosts behind a local proxy."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re

from cryptography.fernet import Fernet
from starlette.responses import PlainTextResponse
import uvicorn

from .adapters import ADAPTERS
from .backup import _verify_db_and_key
from .server import create_app
from .store import Store


class Team:
    def __init__(self, config, data, env):
        self.apps = {}
        if not isinstance(config,dict) or set(config)!={'members','policies'}:
            raise ValueError('Provide members and policies')
        policies = config['policies']
        if not isinstance(policies,dict) or not policies:
            raise ValueError('Provide named team policies')
        for rule in policies.values():
            if (not isinstance(rule,dict) or set(rule)!={'providers','max_seconds'}
                    or not isinstance(rule['providers'],list) or not rule['providers']
                    or not set(rule['providers'])<=ADAPTERS.keys()
                    or type(rule['max_seconds']) is not int or not 3600<=rule['max_seconds']<=2592000):
                raise ValueError('Each policy needs known connectors and a grant cap of one hour to 30 days')
        members = config['members']
        if not isinstance(members,list) or not members:
            raise ValueError('Provide at least one team member')
        secrets = set()
        validated = {}
        ids = set()
        for m in members:
            if not isinstance(m,dict) or set(m)!={'id','host','policy'} or m['policy'] not in policies:
                raise ValueError('Provide a member ID, host and policy')
            name, host = m['id'],m['host']
            if not re.fullmatch(r'[a-z][a-z0-9_]{0,31}',name) or name in ids:
                raise ValueError('Use a unique lowercase member ID')
            if not re.fullmatch(r'(?:[a-z0-9][a-z0-9-]{0,61}\.)+[a-z]{2,63}',host) or host in validated:
                raise ValueError('Each member needs a unique HTTPS hostname')
            ids.add(name)
            prefix='EMCP_'+name.upper()
            token=env.get(prefix+'_OWNER','')
            key=env.get(prefix+'_KEY','')
            if (len(token)<32 or not token.isascii() or not token.isprintable() or token!=token.strip()
                    or not key or token==key or {token,key}&secrets):
                raise ValueError('Provide distinct owner tokens and Fernet keys for every member')
            Fernet(key.encode('ascii'))
            secrets.update((token,key))
            suffix=hashlib.sha256(host.encode()).hexdigest()[:20]
            path=Path(data)/(name+'-'+suffix+'.sqlite')
            if path.is_symlink():
                raise ValueError('Workspace database must be a regular file')
            if path.exists():
                _verify_db_and_key(path,key.encode())
            validated[host]=(token,key,path,policies[m['policy']])
        Path(data).mkdir(parents=True,exist_ok=True,mode=0o700)
        for host,(token,key,path,policy) in validated.items():
            store=Store(str(path),key.encode(),team_policy=policy)
            if store.has_mode('demo'):
                raise ValueError('Demo data is not allowed in a hosted workspace')
            store.purge_expired(vacuum=False)
            self.apps[host]=create_app(store,token,'https://'+host)

    async def __call__(self,scope,receive,send):
        if scope['type']=='lifespan':
            while True:
                event=await receive()
                if event['type']=='lifespan.startup':
                    await send({'type':'lifespan.startup.complete'})
                if event['type']=='lifespan.shutdown':
                    await send({'type':'lifespan.shutdown.complete'})
                    return
        if scope['type']=='websocket':
            await send({'type':'websocket.close','code':1008})
            return
        hosts=[v.decode('latin1') for k,v in scope['headers'] if k.lower()==b'host']
        app=self.apps.get(hosts[0]) if len(hosts)==1 else None
        if app is None:
            app=PlainTextResponse('Unknown workspace',status_code=421)
        await app(scope,receive,send)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--config',required=True,type=Path)
    p.add_argument('--data',required=True,type=Path)
    p.add_argument('--port',type=int,default=8765)
    args=p.parse_args()
    config=json.loads(args.config.read_text(encoding='utf-8-sig'))
    app=Team(config,args.data,os.environ)
    uvicorn.run(app,host='127.0.0.1',port=args.port,access_log=False,proxy_headers=False,ws='none')


if __name__=='__main__':
    main()
