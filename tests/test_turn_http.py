"""Use a real MCP client inside an isolated ACP process with no application credentials."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest

from cryptography.fernet import Fernet
import httpx

from everythingmcp import management, registry, requests
from everythingmcp.agents.acp import _session_servers
from everythingmcp.server import MODERN, PREFIX
from everythingmcp.store import Store, Denied
from http_fixture import LiveServer
from test_agent_acp import agent
from test_tool_sources import LOCAL


class TurnBridge(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.store=Store(self.root/'live.sqlite',Fernet.generate_key())
        self.server=LiveServer(self.store,'fixture-owner')
        self.addCleanup(self.server.close)
        self.runtime=self.server.server.config.app.state.runtime
        self.http=httpx.Client(base_url=self.server.base,trust_env=False,timeout=5)
        self.addCleanup(self.http.close)
        self.agent=management.manage(self.runtime,'add_agent',dict(label='Synthetic',confirm=True,
            profile=agent('--mcp-http','--tool','first','--arguments','{"text":"local input"}',
                          '--log',str(self.root/'log'),timeout=40)),'fixture-owner')['id']
        self.tool=self.install('One',LOCAL)
        self.other=self.install('Other',dict(LOCAL,name='hidden'))
        self.access=dict(agents={self.agent:'allow'},tools={self.tool:'ask',self.other:'allow'},
                         agent_tools={self.agent:[self.tool]})
        self.client=self.store.create_grant('Test client',[],[],access=self.access)
        self.grant=self.store.auth(self.client['token'])

    def install(self,label,config):
        return management.manage(self.runtime,'add_source',dict(label=label,config=config,confirm=True),
                                 'fixture-owner')['tools'][0]['id']

    def start(self):
        parent=self.runtime.submit(self.grant,'agent',dict(prompt='Smoke',agent_id=self.agent,tools=[self.tool]))
        deadline=time.monotonic()+28
        while time.monotonic()<deadline:
            for task in self.runtime.owner_tasks():
                if task['kind']=='tool' and task['state']=='awaiting_approval':
                    with self.runtime.lock:
                        ticket=next(iter(self.runtime.tickets))
                    self.assertEqual(task['arguments'],{'text':'local input'})
                    self.assertIn('mcp_http',(self.root/'log').read_text())
                    return parent['id'],task['id'],ticket
                if task['id']==parent['id'] and task['state']=='failed':
                    self.fail(str(task.get('error')))
            time.sleep(.07)
        self.fail('The child did not reach review')

    def post(self, token, method='tools/list', params=None, *, path='/bridge/mcp', modern=False, **headers):
        params={} if params is None else params
        if modern:
            params['_meta']={PREFIX+'protocolVersion':MODERN,PREFIX+'clientInfo':{'name':'fixture','version':'3'},
                             PREFIX+'clientCapabilities':{}}
            headers.update({'MCP-Protocol-Version':MODERN,'Mcp-Method':method})
        return self.http.post(path,headers={'Authorization':'Bearer '+token,**headers},
            json=dict(jsonrpc='2.0',id=72,method=method,params=params))

    def test_authorized_only_until_parent_ends(self):
        parent,child,ticket=self.start()
        self.assertEqual(self.post(self.client['token']).status_code,403)
        self.assertEqual(self.post('fixture-owner').status_code,403)
        self.assertEqual(self.post(ticket,path='/mcp').status_code,401)
        self.assertEqual(self.post(ticket,Origin=self.server.base).status_code,403)
        for modern in [False,True]:
            with self.subTest(modern=modern):
                metadata=self.post(ticket,'server/discover' if modern else 'initialize',modern=modern)
                self.assertEqual(metadata.json()['result']['capabilities'],{'tools':{}})
                tools=self.post(ticket,modern=modern).json()['result']['tools']
                self.assertEqual([x['name'] for x in tools],['echo'])
                self.assertNotIn(self.client['token'],str(tools))
                self.assertIn('error',self.post(ticket,'resources/list',modern=modern).json())
                for blocked in ('hidden','discover','accounts','start_agent'):
                    response=self.post(ticket,'tools/call',dict(name=blocked,arguments={}),
                                       modern=modern,**{'Mcp-Name':blocked})
                    self.assertIn('error',response.json())
        self.runtime.decide(child,'approve')
        result=self.runtime.status(self.grant,parent,wait=12)
        self.assertEqual(result['state'],'completed',result)
        self.assertIn('local input',result['result']['text'])
        self.assertNotIn(ticket,json.dumps(result))
        self.assertEqual(self.post(ticket).status_code,403)

    def test_cancel_immediately_retires_child_access(self):
        parent,child,ticket=self.start()
        self.runtime.decide(parent,'cancel',self.grant)
        self.assertEqual(self.post(ticket).status_code,403)
        with self.assertRaises((ValueError,Denied)):
            self.runtime.decide(child,'approve')
        self.assertEqual(self.runtime.status(self.grant,parent)['state'],'cancelled')

    def test_revocation_while_waiting_removes_the_route(self):
        _,_,ticket=self.start()
        self.store.revoke(self.grant['id'])
        self.assertEqual(self.post(ticket).status_code,403)

    def test_direct_only_operations_rejected_even_for_stored_pairs(self):
        with self.store.db() as db:
            source=registry.catalog(db)[1][self.tool]['source_id']
            public=json.loads(db.execute('SELECT public FROM hitch_connections WHERE id=?',(source,)).fetchone()[0])
            public['tools'][0].update(direct_only=True,requires_review=True,upstream_name='original/name')
            public.update(skipped={'count':1,'reasons':{'name':1}})
            db.execute('UPDATE hitch_connections SET public=? WHERE id=?',(json.dumps(public),source))
        self.assertEqual(management.snapshot(self.runtime)['skipped_tools'][source]['count'],1)
        with self.store.db() as db:
            with self.assertRaises(ValueError):
                registry.validate_access(db,self.access)
            self.assertEqual(registry.selected(db,self.access)[0][0]['tools'],[])
            with self.assertRaises(Denied):
                requests.prepare(self.store,db,self.grant,'agent',dict(prompt='Cannot',agent_id=self.agent,tools=[self.tool]))
            _,label,_,payload,permission=requests.prepare(self.store,db,self.grant,'tool',
                                               dict(tool_id=self.tool,arguments={'text':'test'}))
        self.assertEqual((label,payload['name'],permission),('One / original/name','original/name','ask'))

    def test_http_capability_is_explicit(self):
        stdio={'name':'hitch','command':'example','args':[],'env':[]}
        for capability in [None,{}, {'http':1}, {'http':'true'}, {'sse':True}]:
            result=_session_servers({'agentCapabilities':{'mcpCapabilities':capability}},[stdio],None)
            self.assertEqual(result,[stdio])
