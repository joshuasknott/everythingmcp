"""Mixed-quality MCP catalogues, exact dispatch and private omissions on both transports."""
import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet
import httpx

from everythingmcp import management, modern_mcp, registry, requests, tool_catalog, tool_sources as sources
from everythingmcp.store import Denied, Store
from everythingmcp.tasks import Runtime


URL = 'https://mcp.example.org/operations'
CONFIG = dict(kind='http', url=URL, public_only=True, timeout=10)
NAME = 'Service:Query/Projects'
PRIVATE = 'skip-this-private-description'
IMPLICIT = dict(properties=dict(id={'$ref':'#/$defs/record'}), required=['id'], additionalProperties=False,
                **{'$defs':dict(record=dict(type='integer', minimum=1))})
NORMAL = dict(name='projects', inputSchema={'type':'object'}, description='Select a project')
ADAPTED = dict(name=NAME, inputSchema=IMPLICIT, description='Read a project',
               outputSchema=dict(type='object', required=['id']), annotations={'readOnlyHint':True})
MIXED = [NORMAL, ADAPTED, dict(name='read:details', inputSchema=dict(type='object')),
         dict(name='list_projects', inputSchema=IMPLICIT),
         dict(name='invalid\0name', inputSchema=dict(type='object')),
         dict(name='invalid\u202ealias', inputSchema=dict(type='object')),
         dict(name='invalid\u2067alias', inputSchema=dict(type='object')),
         dict(name='missing', description=PRIVATE),
         dict(name='invalid_schema', inputSchema={'type':'object','required':False}),
         dict(name='wrong_schema', inputSchema=dict(type='array')),
         dict(name='broken_output', inputSchema=dict(type='object'), outputSchema=dict(type='unknown'))]


class Fixture:
    def __init__(self):
        self.pages = [copy.deepcopy(MIXED)]
        self.calls = []
        self.response = {'id':11}

    def __call__(self, request):
        data = json.loads(request.content)
        params = data.get('params', {})
        method = data['method']
        if method == 'server/discover':
            result = dict(supportedVersions=[modern_mcp.VERSION], capabilities=dict(tools={}))
        elif method == 'initialize':
            result = dict(protocolVersion=params['protocolVersion'], capabilities=dict(tools={}),
                          serverInfo=dict(name='test', version='1.0'))
        elif method == 'notifications/initialized':
            return httpx.Response(202)
        elif method == 'tools/list':
            page = int(params.get('cursor', '0'))
            result = dict(tools=self.pages[page])
            if page + 1 < len(self.pages):
                result['nextCursor'] = str(page + 1)
        elif method == 'tools/call':
            self.calls.append((params['name'], params['arguments'], request.headers.get('Mcp-Name')))
            result = dict(content=[], structuredContent=self.response)
        else:
            raise AssertionError('Unknown method')
        if 'Mcp-Method' in request.headers:
            result['resultType'] = 'complete'
        return httpx.Response(200, json=dict(id=data['id'], jsonrpc='2.0', result=result))


class ToolCatalog(unittest.TestCase):
    def setUp(self):
        self.fixture = Fixture()
        self.enterContext(patch('everythingmcp.agents.network.PublicTransport',
                                side_effect=lambda url:httpx.MockTransport(self.fixture)))

    def invoke(self, config, tool, args):
        return sources.invoke(config, tool, args, cancel=threading.Event(), emit=lambda *_:None)

    def test_valid_siblings_unchanged_and_exact_approved_name_on_the_wire(self):
        for modern in (False, True):
            with self.subTest(modern=modern):
                config = sources.validate_config(dict(CONFIG, modern=modern))
                result = sources.discover(config)
                self.assertEqual(result['skipped'], {'count':7,'reasons':{'name':3,'schema':3,'definition':1}})
                self.assertNotIn(PRIVATE, str(result))
                normal, changed, alias, schema = result['tools']
                prior = sources.descriptor('projects', NORMAL['description'], NORMAL['inputSchema'],
                                           extra=dict(outputSchema=None, annotations=None))
                self.assertEqual(normal, prior)
                for item in (changed, alias, schema):
                    self.assertTrue(item['requires_review'] and item['direct_only'])
                    self.assertNotIn('read_only', item)
                self.assertEqual(changed['upstream_name'], NAME)
                self.assertEqual(changed['input_schema'], dict(IMPLICIT, type='object'))
                self.assertNotIn('adapted_schema', alias)
                self.assertNotIn('upstream_name', schema)
                self.assertRegex(changed['name'], r'^op_Service_Query_Projects_[a-f0-9]{24}$')
                self.fixture.calls.clear()
                for change in (dict(upstream_name='Other'), dict(direct_only=False), dict(requires_review=False)):
                    with self.assertRaisesRegex(sources.ToolError, 'changed'):
                        self.invoke(config, dict(changed, **change), dict(id=11))
                for bad in ({}, dict(id=0), dict(id='1'), dict(id=2, extra=True)):
                    with self.assertRaisesRegex(sources.ToolError, 'schema'):
                        self.invoke(config, changed, bad)
                self.assertEqual(self.fixture.calls, [])
                self.assertEqual(self.invoke(config, changed, dict(id=11))['data'], dict(id=11))
                self.assertEqual(self.fixture.calls, [(NAME, dict(id=11), NAME if modern else None)])
                self.fixture.response = dict(unexpected='sensitive')
                with self.assertRaisesRegex(sources.ToolError, 'output schema'):
                    self.invoke(config, changed, dict(id=11))
                self.fixture.response = dict(id=11)
                self.fixture.pages[0][1]['inputSchema']['type'] = 'object'
                with self.assertRaisesRegex(sources.ToolError, 'changed'):
                    self.invoke(config, changed, dict(id=11))
                del self.fixture.pages[0][1]['inputSchema']['type']
                self.assertEqual(len(self.fixture.calls), 2)

    def test_no_implicit_acceptance_of_bad_catalogues(self):
        collision = dict(NORMAL, name=tool_catalog._alias(NAME))
        invalid = dict(name='Missing')
        for modern in (False, True):
            for pages in ([[ADAPTED], [collision]], [[NORMAL], [dict(name='projects')]], [[invalid]],
                          [[None]*256, [NORMAL]], [[None]*257], [[],]*32 + [[NORMAL]]):
                with self.subTest(modern=modern, pages=len(pages), count=len(pages[0])):
                    self.fixture.pages = pages
                    with self.assertRaises(sources.ToolError):
                        sources.discover(dict(CONFIG, modern=modern))
                    self.assertFalse(self.fixture.calls)

    def test_multiple_apps_cannot_delegate_or_inherit_access(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        store = Store(folder / 'catalog.sqlite', Fernet.generate_key())
        runtime = Runtime(store, 'http://127.0.0.1:8765')
        runtime.installed = {}
        self.addCleanup(runtime.close)
        source = management.manage(runtime,'add_source', dict(label='Projects', config=CONFIG, confirm=True),'owner')
        item = source['tools'][1]
        using = {item['id']:'ask'}
        other = {source['tools'][0]['id']:'allow'}
        grant = store.auth(store.create_grant('Owner app', [], [], access=dict(tools=using))['token'])
        guest = store.auth(store.create_grant('Guest', [], [], access=dict(tools=other))['token'])
        self.assertNotIn(NAME, str(requests.discover(store, guest)))
        self.assertNotIn('skipped', str(requests.discover(store, grant)))
        self.assertEqual(management.snapshot(runtime)['skipped_tools'][source['id']]['count'], 7)
        agent = registry.install(store, 'agent', 'Synthetic', dict(kind='acp'),
                                 dict(kind='acp', models=[], model='', supports_tools=True))
        with self.assertRaises(ValueError):
            registry.set_access(store, grant['id'], dict(tools={item['id']:'allow'}))
        with self.assertRaises(ValueError):
            registry.set_access(store, grant['id'], dict(tools=using, agents={agent:'ask'},
                                                        agent_tools={agent:[item['id']]}))
        args = dict(tool_id=item['id'], arguments=dict(id=11))
        with self.assertRaises(Denied):
            runtime.submit(guest, 'tool', args)
        job = runtime.submit(grant, 'tool', args)
        self.assertEqual(job['state'], 'awaiting_approval')
        self.assertIn(NAME, runtime.owner_tasks()[0]['label'])
        self.assertFalse(self.fixture.calls)
        runtime.decide(job['id'], 'approve')
        self.assertEqual(runtime.status(grant, job['id'], wait=5)['result']['data'], dict(id=11))
        with self.assertRaises(Denied):
            runtime.status(guest, job['id'])
        registry.remove(store, source['id'], 'source')
        replacement = management.manage(runtime,'add_source',
                                        dict(label='Projects', config=CONFIG, confirm=True),'owner')
        with self.assertRaises(Denied):
            runtime.submit(grant, 'tool', dict(args, tool_id=replacement['tools'][1]['id']))
        self.assertEqual(len(self.fixture.calls), 1)
