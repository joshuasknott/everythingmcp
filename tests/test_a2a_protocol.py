"""Exercise public card discovery, isolated task state and cancellation over fake TLS."""
import asyncio
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet
import httpx

from everythingmcp import agents, management, mcp_tools
from everythingmcp.store import Denied, Store
from everythingmcp.tasks import Runtime


URL = 'https://agent.example/rpc/v1/'
TOKEN = 'synthetic-a2a-token'
ISSUE = 'Report on checkout failures.'


class RemoteAgent(unittest.TestCase):
    def setUp(self):
        self.profile = dict(kind='a2a', rpc_url=URL, protocol='1.0', api_key=TOKEN, timeout=5)
        self.card = dict(name='Remote fixture', defaultInputModes=['text/plain'], defaultOutputModes=['text/plain'],
                         skills=[dict(name='Inspect checkout')], capabilities={},
                         supportedInterfaces=[dict(url=URL, protocolBinding='JSONRPC', protocolVersion='1.0')],
                         securitySchemes=dict(login=dict(httpAuthSecurityScheme=dict(scheme='Bearer'))),
                         securityRequirements=[dict(schemes=dict(login=dict(list=[])))])
        self.events, self.calls, self.ids = [], [], []
        self.ready = threading.Event()
        self.received_cancel = threading.Event()
        self.cancel = threading.Event()
        self.status = 200
        self.enterContext(patch.object(asyncio.BaseEventLoop, 'getaddrinfo',
                                       return_value=[('', '', '', '', ('1.1.1.1', 443))]))

        async def request(transport, req):
            self.assertEqual(req.extensions['sni_hostname'], 'agent.example')
            self.assertEqual(req.url.host, '1.1.1.1')
            self.assertEqual(req.headers['host'], 'agent.example')
            self.assertNotIn('Cookie', req.headers)
            headers = {'Set-Cookie': 'session=other-agent', 'Location': 'https://elsewhere.example/rpc'}
            if req.method == 'GET':
                self.assertEqual(req.url.path, '/.well-known/agent-card.json')
                self.assertNotIn('Authorization', req.headers)
                return httpx.Response(self.status, json=self.card, headers=headers)
            self.assertEqual(req.url.path, '/rpc/v1/')
            self.assertEqual(req.headers['A2A-Version'], self.profile['protocol'])
            self.assertEqual(req.headers['Authorization'], 'Bearer ' + TOKEN)
            obj = json.loads(req.content)
            self.assertEqual(set(obj), {'jsonrpc', 'method', 'id', 'params'})
            self.assertEqual(obj['jsonrpc'], '2.0')
            self.assertNotIn(obj['id'], self.ids)
            self.ids.append(obj['id'])
            self.calls.append((obj['method'], obj['params']))
            self.assertNotIn(TOKEN, str(obj))
            if obj['method'] in ('GetTask', 'tasks/get'):
                self.assertEqual(obj['params'], dict(id='task-1', historyLength=0))
            if obj['method'] in ('CancelTask', 'tasks/cancel'):
                self.assertEqual(obj['params'], dict(id='task-1'))
                self.received_cancel.set()
                result = self.task('canceled')
            else:
                result = await self.response(obj)
            if isinstance(result, httpx.Response):
                return result
            return httpx.Response(200, headers=headers, json=dict(jsonrpc='2.0', id=obj['id'], result=result))
        self.enterContext(patch.object(httpx.AsyncHTTPTransport, 'handle_async_request', new=request))

    def task(self, state):
        legacy = self.profile['protocol'] == '0.3'
        task = dict(id='task-1', contextId='context-1',
                    status=dict(state=state if legacy else 'TASK_STATE_' + state.upper().replace('-', '_')))
        if legacy:
            task['kind'] = 'task'
        if state == 'completed':
            part = {'text': 'Checkout repro #42'}
            if legacy:
                part['kind'] = 'text'
            task.update(artifacts=[dict(parts=[part, {'url': 'http://127.0.0.1/private'}])],
                        history=[dict(role='user', parts=[dict(text='UNRELATED')])])
        return task

    async def response(self, obj):
        if obj['method'] == 'SendMessage':
            return {'task': self.task('submitted')}
        if obj['method'] == 'message/send':
            return self.task('submitted')
        self.ready.set()
        return self.task('working' if len(self.calls) < 3 else 'completed')

    def send(self, **kw):
        return agents.run_agent(self.profile, ISSUE, emit=lambda *e: self.events.append(e), cancel=self.cancel, **kw)

    def legacy(self):
        self.profile.update(protocol='0.3')
        self.card = dict(name='Remote fixture', defaultInputModes=['text'], defaultOutputModes=['text/plain'],
                         url=URL, protocolVersion='0.3.0', preferredTransport='JSONRPC',
                         security=[dict(token=[])], securitySchemes=dict(token=dict(type='http', scheme='bearer')))

    def test_versions_poll_progress_and_return_text_artifacts_only(self):
        for version in ('1.0', '0.3'):
            if version == '0.3':
                self.legacy()
            self.calls.clear()
            self.events.clear()
            checked = agents.probe_profile(self.profile)
            self.assertTrue(checked['ok'], checked)
            self.assertFalse(self.calls)
            result = self.send()
            self.assertEqual(result['text'], 'Checkout repro #42')
            self.assertEqual(result['metadata']['version'], version)
            self.assertIn('working', str(self.events))
            self.assertNotIn(TOKEN, str([result, self.events, checked]))
            self.assertNotIn('endpoint', agents.public_profile(self.profile))
            self.assertNotIn('rpc_url', agents.public_profile(self.profile))
            legacy = version == '0.3'
            self.assertEqual([m for m, _ in self.calls], ['message/send', 'tasks/get', 'tasks/get']
                             if legacy else ['SendMessage', 'GetTask', 'GetTask'])
            params = self.calls[0][1]
            msg = params['message']
            self.assertEqual(msg['role'], 'user' if legacy else 'ROLE_USER')
            self.assertEqual(msg['parts'], [{'kind': 'text', 'text': ISSUE}] if legacy else [{'text': ISSUE}])
            self.assertNotIn('taskId', msg)
            self.assertNotIn('contextId', msg)
            self.assertEqual(params['configuration'], dict(acceptedOutputModes=['text/plain', 'text/markdown'],
                             historyLength=0, **({'blocking': False} if legacy else {'returnImmediately': True})))

    def test_card_requires_matching_explicit_origin_path_and_version(self):
        interface = self.card['supportedInterfaces'][0]
        for change in (dict(url='https://bad.example/rpc'), dict(url='https://agent.example:8080/rpc'),
                       dict(url='https://agent.example//malformed'), dict(url='https://agent.example/path?token=private'),
                       dict(protocolBinding='GRPC'), dict(protocolVersion='2.0')):
            with self.subTest(change=change), patch.dict(interface, change), self.assertRaises(agents.AgentError):
                self.send()
        self.profile.update(rpc_url='https://agent.example')
        check = agents.probe_profile(self.profile)
        self.assertFalse(check['ok'])
        self.assertEqual(check['interfaces'], [dict(rpc_url=URL, protocol='1.0')])
        with self.assertRaisesRegex(agents.AgentError, 'changed'):
            self.send()
        self.assertFalse(self.calls)

    def test_reject_unsupported_auth_extension_modes_and_tool_powers(self):
        with self.assertRaises(agents.AgentError):
            self.send(mcp_servers=[dict(name='browser')])
        for update in (dict(model='alternate'), dict(models=['other']), dict(protocol='draft'),
                       dict(rpc_url='http://127.0.0.1:8080'), dict(max_output_tokens=512), dict(api_key='hbridge_x')):
            with self.assertRaises(ValueError):
                agents.validate_profile(dict(self.profile, **update))
        for change in (dict(defaultOutputModes=['image/png']), dict(securitySchemes={}),
                       dict(capabilities=dict(extensions=[dict(required=True)]))):
            with patch.dict(self.card, change), self.assertRaises(agents.AgentError):
                self.send()
        self.profile['api_key'] = ''
        self.assertFalse(agents.probe_profile(self.profile)['ok'])
        self.status = 307
        self.assertFalse(agents.probe_profile(self.profile)['ok'])
        self.assertFalse(self.calls)

    def test_direct_answer_isolated_and_no_retry_after_invalid_response(self):
        async def direct(obj):
            return dict(message=dict(role='ROLE_AGENT', parts=[dict(text='Answer')]))
        self.response = direct
        self.assertEqual(self.send()['text'], 'Answer')
        self.assertEqual(self.send()['text'], 'Answer')
        self.assertNotEqual(self.calls[0][1]['message']['messageId'], self.calls[1][1]['message']['messageId'])
        for result in (dict(task={}, message={}), dict(message=dict(role='ROLE_USER', parts=[dict(text='Answer')])),
                       dict(message=dict(role='ROLE_AGENT', parts=[dict(text=TOKEN)])),
                       dict(task=self.task('rejected')), dict(task=self.task('unknown')),
                       httpx.Response(200, json=dict(jsonrpc='2.0', id='different', result={'message': {}})),
                       httpx.Response(200, json=dict(error=dict(message=TOKEN))),
                       httpx.Response(307, headers={'Location': 'https://agent.example/private'})):
            async def broken(obj):
                return result
            self.calls.clear()
            self.response = broken
            with self.assertRaises(agents.AgentError) as raised:
                self.send()
            self.assertNotIn(TOKEN, str(raised.exception))
            self.assertEqual(len(self.calls), 1)

    def test_poll_rejects_context_change_and_does_not_fetch_history(self):
        async def wrong(obj):
            if obj['method'] == 'SendMessage':
                return dict(task=self.task('submitted'))
            return dict(self.task('completed'), contextId='other-context')
        self.response = wrong
        with self.assertRaisesRegex(agents.AgentError, 'context'):
            self.send()
        self.assertEqual([m for m, _ in self.calls], ['SendMessage', 'GetTask'])

    async def hanging(self, obj):
        if obj['method'] in ('SendMessage', 'message/send'):
            task = self.task('working')
            return dict(task=task) if obj['method'] == 'SendMessage' else task
        self.ready.set()
        await asyncio.sleep(30)

    def test_timeout_requests_remote_cancellation_once(self):
        self.legacy()
        self.profile['timeout'] = 2
        self.response = self.hanging
        with self.assertRaisesRegex(agents.AgentError, 'Timed out'):
            self.send()
        self.assertTrue(self.received_cancel.is_set())
        self.assertEqual([m for m, _ in self.calls], ['message/send', 'tasks/get', 'tasks/cancel'])

    def test_broker_cancel_interrupts_inflight_poll_only_for_starting_grant(self):
        self.response = self.hanging
        directory = self.enterContext(tempfile.TemporaryDirectory())
        store = Store(Path(directory) / 'owner.sqlite', Fernet.generate_key())
        runtime = Runtime(store, 'http://127.0.0.1:8765')
        self.addCleanup(runtime.close)
        identity = management.manage(runtime, 'add_agent', dict(label='Remote', confirm=True,
                                     profile=self.profile), 'owner')['id']

        def grant(name):
            return store.auth(store.create_grant(name, [], [], access=dict(agents={identity: 'allow'}))['token'])
        app, other = grant('First'), grant('Second')
        discovery = mcp_tools.dispatch(runtime, app, 'discover', {})
        self.assertNotIn(TOKEN, str(discovery))
        self.assertNotIn(URL, str(discovery))
        task = mcp_tools.dispatch(runtime, app, 'start_agent', dict(agent_id=identity, prompt=ISSUE))
        self.assertTrue(self.ready.wait(4))
        with self.assertRaises(Denied):
            mcp_tools.dispatch(runtime, other, 'cancel_task', dict(id=task['id']))
        self.assertFalse(self.received_cancel.is_set())
        mcp_tools.dispatch(runtime, app, 'cancel_task', dict(id=task['id']))
        self.assertTrue(self.received_cancel.wait(3))
        self.assertEqual([m for m, _ in self.calls], ['SendMessage', 'GetTask', 'CancelTask'])
        self.assertEqual(runtime.status(app, task['id'], 5)['state'], 'cancelled')
