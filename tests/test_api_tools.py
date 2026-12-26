"""Use the real HTTP broker and a disposable API. Nothing leaves loopback."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet

from everythingmcp import api_tools, openapi, registry
from everythingmcp.store import Store
import test_tasks


SPEC = """openapi: 3.1.0
info:
  title: Issues
  version: "1"
servers:
  - url: https://service.example.test/v2
components:
  securitySchemes:
    auth:
      type: apiKey
      in: header
      name: X-Auth
  parameters:
    Id:
      in: path
      name: id
      schema: {type: string}
  schemas:
    Review:
      type: object
      properties:
        text: {type: string, maxLength: 30}
      required: [text]
security:
  - auth: []
paths:
  /issues/{id}:
    parameters:
      - $ref: '#/components/parameters/Id'
    get:
      operationId: issue
      summary: Find an issue
      parameters:
        - name: filter
          in: query
          schema: {type: string}
    patch:
      operationId: updateIssue
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/Review'
  /not-installed:
    get:
      operationId: ignored
  /external:
    get:
      operationId: unsupported
      parameters:
        - $ref: 'https://other.example.test/schema'
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def receive(self):
        n = int(self.headers.get('Content-Length','0'))
        body = self.rfile.read(n)
        self.server.calls.append((self.command,self.path,body,self.headers.get('X-Auth')))
        if 'redirect' in self.path:
            self.send_response(302)
            self.send_header('Location','/do-not-follow')
            self.end_headers()
            return
        payload = {'ok':True,'source':'confirmed','id':42}
        if 'reflect' in self.path:
            payload['key'] = self.headers.get('X-Auth')
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_PATCH = do_GET = do_POST = receive


class ApiBroker(unittest.TestCase):
    connect = test_tasks.Tasks.connect
    disconnect = test_tasks.Tasks.disconnect
    manage = test_tasks.Tasks.manage
    rpc = test_tasks.Tasks.rpc

    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory()))/'hitch.sqlite'
        self.store = Store(self.path,Fernet.generate_key())
        self.connect()
        self.addCleanup(self.disconnect)
        self.api = self.enterContext(ThreadingHTTPServer(('127.0.0.1',0),Handler))
        self.api.calls = []
        self.base = 'http://127.0.0.1:'+str(self.api.server_port)+'/project'
        server = threading.Thread(target=self.api.serve_forever,daemon=True)
        server.start()
        self.addCleanup(self.api.shutdown)
        self.token = 'secret-never-issued-to-clients'
        self.options = dict(document=SPEC,label='Work issues',confirm=True,base=self.base,
                            auth=dict(type='header',name='X-Auth',token=self.token),selected=['issue','updateIssue'])
        report = self.manage('api_review',document=SPEC,confirm=True)
        self.assertEqual(len(report['skipped']),1)
        self.assertIn('local component',report['skipped'][0]['reason'])
        self.options['digest'] = report['digest']

    def install(self):
        reply = self.manage('api_install',**self.options)
        self.assertEqual(reply['count'],2)
        self.assertFalse(self.api.calls)
        with self.store.db() as db:
            installed = {t['name']:t['id'] for t in registry.catalog(db)[1].values()}
        self.assertEqual(set(installed),{'issue','updateIssue'})
        self.read,self.write = installed['issue'],installed['updateIssue']
        self.client=self.store.create_grant('Editor',[],[],access=dict(tools={self.read:'allow',self.write:'ask'}))
        self.other=self.store.create_grant('Viewer',[],[],access=dict(tools={self.read:'allow'}))
        self.assertNotIn(self.token,str(self.rpc('discover')))
        self.assertNotIn(self.token,str(self.manage('snapshot')))
        self.assertNotIn(self.token.encode(),self.path.read_bytes())

    def test_revoke_during_tool_preparation_prevents_dispatch(self):
        self.install()
        prepared = threading.Event()
        workers = []

        def revoke(store, source, config):
            workers.append(threading.current_thread())
            store.revoke(self.client['id'])
            prepared.set()
            return config

        with patch('everythingmcp.tool_oauth.prepare', side_effect=revoke):
            self.rpc('invoke_tool', tool_id=self.read, arguments={'id':'12'})
            self.assertTrue(prepared.wait(5))
            workers[0].join(5)
            self.assertFalse(workers[0].is_alive())
        self.assertFalse(self.api.calls)

    def test_separate_read_write_approval_progress_and_identity(self):
        self.install()
        with self.assertRaisesRegex(ValueError,'require review'):
            self.store.create_grant('Unsafe',[],[],access=dict(tools={self.write:'allow'}))
        self.rpc('invoke_tool',tool_id=self.write,arguments={},client=self.other,denied=True)
        self.rpc('invoke_tool',tool_id=self.write,arguments={'id':'12','body':{'other':1}},denied=True)
        self.rpc('invoke_tool',tool_id=self.read,arguments={'id':'12','target':'other'},denied=True)
        read = self.rpc('invoke_tool',tool_id=self.read,arguments={'id':'12','filter':'red&blue'})
        status = self.rpc('task_status',id=read['id'],wait_seconds=5)
        self.assertEqual(status['state'],'completed',status)
        self.assertTrue(status['result']['data']['ok'])
        self.assertTrue(status['progress'])
        self.assertEqual(self.api.calls,[('GET','/project/issues/12?filter=red%26blue',b'',self.token)])
        draft=dict(tool_id=self.write,arguments=dict(id='12',body={'text':'Exact approved message'}),request_id='one')
        first=self.rpc('invoke_tool',**draft)
        self.assertEqual(first['state'],'awaiting_approval')
        self.rpc('task_status',id=first['id'],client=self.other,denied=True)
        self.assertEqual(len(self.api.calls),1)
        owner=next(x for x in self.manage('snapshot')['hitch']['tasks'] if x['id']==first['id'])
        self.assertIn('PATCH /issues/',owner['operation'])
        self.assertEqual(owner['arguments'],draft['arguments'])
        self.assertEqual(owner['destination'],'127.0.0.1:'+str(self.api.server_port))
        self.manage('task_decision',id=first['id'],decision='approve')
        result=self.rpc('task_status',id=first['id'],wait_seconds=5)
        self.assertEqual(result['state'],'completed',result)
        self.assertEqual(result['result']['data']['source'],'confirmed')
        self.assertEqual(self.rpc('invoke_tool',**draft)['id'],first['id'])
        # Replaying the same request must also be safe across a broker restart.
        self.disconnect()
        self.connect()
        self.assertEqual(self.rpc('invoke_tool',**draft)['id'],first['id'])
        self.assertEqual(len(self.api.calls),2)
        self.assertEqual(self.api.calls[1][:2],('PATCH','/project/issues/12'))
        self.assertEqual(json.loads(self.api.calls[1][2]),draft['arguments']['body'])
        self.assertNotIn(self.token,str(result))

    def test_webhook_privacy_and_rejection(self):
        private='hook-private-test-token'
        self.manage('webhook_install',base=self.base+'/'+private,label='Notify',confirm=True)
        with self.store.db() as db:
            tool,=registry.catalog(db)[1].values()
        self.client=self.store.create_grant('Editor',[],[],access={'tools':{tool['id']:'ask'}})
        self.assertNotIn(private,str(self.rpc('discover')))
        self.assertNotIn(private,str(self.manage('snapshot')))
        for decision in ['reject','approve']:
            task=self.rpc('invoke_tool',tool_id=tool['id'],arguments={'body':{'event':'issue'}})
            self.assertFalse(self.api.calls)
            self.assertEqual(task['state'],'awaiting_approval')
            self.manage('task_decision',id=task['id'],decision=decision)
            result=self.rpc('task_status',id=task['id'],wait_seconds=5)
            self.assertEqual(result['state'],'completed' if decision=='approve' else 'rejected',result)
        self.assertEqual(len(self.api.calls),1)
        self.assertEqual(self.api.calls[0][0],'POST')

    def test_drift_redirect_reflection_and_path_boundaries(self):
        for changes in [dict(auth={'type':'none'}),dict(selected=['missing']),dict(document=SPEC+'\n'),
                        dict(base=self.http.base+'/mcp'),dict(base='http://192.168.1.4/api'),
                        dict(base='https://fake.local/api'),dict(base='https://safe.example.test?query=x')]:
            self.manage('api_install',status=400,**{**self.options,**changes})
        self.install()
        for value in ['..','x/y','%2f','../x','a\\b','reflect','redirect']:
            with self.subTest(value=value):
                task=self.rpc('invoke_tool',tool_id=self.read,arguments=dict(id=value))
                result=self.rpc('task_status',id=task['id'],wait_seconds=5)
                self.assertEqual(result['state'],'failed',result)
                self.assertNotIn(self.token,str(result))
        self.assertEqual(len(self.api.calls),2)
        self.assertFalse(any('do-not-follow' in call[1] for call in self.api.calls))

    def test_no_httpx_info_log_for_private_paths_or_query_credentials(self):
        import asyncio
        endpoint=self.base+'/private-webhook-address'
        with self.assertNoLogs('httpx', level='INFO'):
            for target,params in ((endpoint,{}),(self.base,{'auth':self.token})):
                status,_=asyncio.run(api_tools._send('GET',target,params,{},None,limit=8192,timeout=5))
                self.assertEqual(status,200)
        self.assertIn('private-webhook-address',self.api.calls[0][1])
        self.assertIn(self.token,self.api.calls[1][1])

    def test_unsafe_and_recursive_documents_are_not_fetched(self):
        with patch('everythingmcp.api_tools._send') as client:
            for text in ('openapi: 3.1.0\npaths: {}',SPEC.replace('openapi: 3.1.0','swagger: 2.0'),
                         SPEC.replace('/issues/{id}','/../{id}').replace('/not-installed','//host')):
                with self.assertRaises(ValueError):
                    openapi.analyze(text)
            with self.assertRaises(ValueError):
                api_tools.load_api(self.base,self.http.base)
        client.assert_not_called()
