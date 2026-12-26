import json
from pathlib import Path
import tempfile
import unittest

from cryptography.fernet import Fernet
import httpx

from http_fixture import LiveServer
from everythingmcp.store import Store


class Tasks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'test.sqlite'
        self.store = Store(self.path, Fernet.generate_key(), demo=True)
        self.store.seed()
        self.connect()
        self.addCleanup(self.disconnect)
        self.manage('demo_setup')
        self.manage('demo_setup')
        snapshot = self.manage('snapshot')['hitch']
        self.assertEqual(len(snapshot['agents']), 3)
        self.agent, self.second = [a['id'] for a in snapshot['agents'][:2]]
        self.tool = snapshot['tools'][0]['id']
        self.access = dict(agents={self.agent:'allow',self.second:'ask'},tools={self.tool:'allow'},
                           agent_tools={self.agent:[self.tool]}, default_agent=self.agent, default_model='sample')
        self.client = self.manage('grant', name='Client', accounts=['checkout-gmail','checkout-outlook'],
                                  permissions=['read','search','reply'], access=self.access)
        self.small = self.manage('grant', name='Limited', accounts=[], permissions=[], access={
            'tools':{self.tool:'allow'}})
        self.legacy = self.store.create_grant('Original', ['demo-personal-gmail'], ['search'])

    def connect(self):
        self.http = LiveServer(self.store,'test-owner')
        self.browser = httpx.Client(base_url=self.http.base, trust_env=False,
            headers={'Origin':self.http.base,'Authorization':'Bearer test-owner'})

    def disconnect(self):
        self.browser.close()
        self.http.close()

    def manage(self, operation, status=200, **args):
        response = self.browser.post('/api/owner/'+operation, json=args)
        self.assertEqual(response.status_code, status, response.text[:100])
        return response.json()

    def rpc(self, operation, *, client=None, denied=False, **args):
        params = {} if operation=='tools/list' else {'name':operation, 'arguments':args}
        response = self.browser.post('/mcp', headers={'Authorization':'Bearer '+(client or self.client)['token']},
            json={'jsonrpc':'2.0','method':'tools/list' if not params else 'tools/call', 'id':1, 'params':params})
        self.assertEqual(response.status_code, 200, response.text[:100])
        result = response.json()['result']
        if not params:
            return {t['name'] for t in result['tools']}
        text = result['content'][0]['text']
        self.assertEqual(result['isError'],denied, text[:160])
        return text if denied else json.loads(text)

    def test_cross_account_delegation_preserves_same_native_id(self):
        sources = [dict(account_id=account, native_id='report-7', excerpt=excerpt)
                   for account, excerpt in [('checkout-gmail', 'My saved card'),
                                            ('checkout-outlook', 'A new card worked')]]
        preview = self.rpc('preview_share', sources=sources)
        self.assertFalse(preview['shared'])
        self.assertEqual([s['excerpt'] for s in preview['sources']], [s['excerpt'] for s in sources])
        run = self.rpc('start_agent', prompt='Compare reports', share_id=preview['share_id'],
                       tools=[self.tool])
        done = self.rpc('task_status', id=run['id'], wait_seconds=5)
        self.assertEqual(done['state'], 'completed')
        self.assertEqual([(s['account_id'], s['native_id']) for s in done['sources']],
                         [(s['account_id'], s['native_id']) for s in sources])
        self.assertEqual([call['state'] for call in done['tool_calls']], ['completed'])

    def test_handoff_and_explicit_review(self):
        self.assertEqual(self.rpc('tools/list',client=self.legacy), {'accounts','search'})
        self.assertNotIn('start_agent',self.rpc('tools/list',client=self.small))
        self.assertEqual(self.rpc('accounts',client=self.small),[])
        self.assertEqual(self.rpc('discover',client=self.small)['agents'],[])
        self.rpc('read',account_id='checkout-gmail',native_id='report-7',client=self.small,denied=True)
        self.rpc('preview_share',sources=[dict(account_id='checkout-gmail',native_id='report-7',excerpt='made up')],denied=True)
        self.rpc('preview_share',sources=[dict(account_id='checkout-university',native_id='report-7')],denied=True)
        self.rpc('start_agent',prompt='test',agent_id=self.second,tools=[self.tool],denied=True)
        self.rpc('start_agent',prompt='test',model='not-shared',denied=True)
        p=self.rpc('preview_share',sources=[dict(account_id='checkout-gmail',native_id='report-7',excerpt='My saved card')])
        self.assertFalse(p['shared'])
        self.assertEqual(self.rpc('list_tasks'),[])
        data=dict(prompt='Investigate privately',share_id=p['share_id'],tools=[self.tool],request_id='unique')
        run=self.rpc('start_agent',**data)
        self.assertEqual(self.rpc('start_agent',**data)['id'],run['id'])
        self.rpc('start_agent',prompt='different',request_id='unique',denied=True)
        done=self.rpc('task_status',id=run['id'],wait_seconds=3)
        self.assertEqual(done['state'],'completed',done)
        self.assertEqual(done['model'],'sample')
        self.assertIn('409',done['result']['text'])
        self.assertTrue(done['progress'])
        self.assertEqual(done['tool_calls'][0]['target'],self.tool)
        self.rpc('task_status',id=run['id'],client=self.small,denied=True)
        compare=self.rpc('start_agent',agent_id=self.second,prompt='Compare',from_tasks=[run['id']])
        self.assertEqual(compare['state'],'awaiting_approval')
        self.assertEqual(compare['approval_url'],self.http.base+'/#activity')
        task=next(t for t in self.manage('snapshot')['hitch']['tasks'] if t['id']==compare['id'])
        material=json.loads(task['prompt'].split('\n')[-1])
        self.assertEqual(material['previous_results'][0]['result'],done['result']['text'])
        self.assertNotIn(b'Investigate privately',self.path.read_bytes())
        self.assertNotIn(b'My saved card',self.path.read_bytes())
        self.manage('task_decision',id=compare['id'],decision='approve')
        self.manage('task_decision',id=compare['id'],decision='approve',status=400)
        outcome=self.rpc('task_status',id=compare['id'],wait_seconds=4)
        self.assertEqual(outcome['state'],'completed')
        self.assertIn('Draft reply',outcome['result']['text'])
        self.assertEqual(outcome['from_tasks'],[run['id']])

    def test_wait_through_owner_decision(self):
        from concurrent.futures import ThreadPoolExecutor
        import time
        work = self.rpc('start_agent', prompt='Test', review=True)
        with ThreadPoolExecutor(1) as pool:
            reading = pool.submit(self.rpc, 'task_status', id=work['id'], through_review=True, wait_seconds=5)
            time.sleep(.3)
            self.assertFalse(reading.done())
            self.manage('task_decision', id=work['id'], decision='approve')
            done = reading.result()
            self.assertEqual(done['state'], 'completed')
            self.assertTrue(done['result']['text'])
            self.rpc('task_status', id=work['id'], through_review=True, client=self.small, denied=True)
            pending = self.rpc('start_agent', prompt='Next', review=True)
            reading = pool.submit(self.rpc, 'task_status', id=pending['id'], through_review=True, wait_seconds=5)
            time.sleep(.25)
            self.manage('task_decision', id=pending['id'], decision='reject')
            self.assertEqual(reading.result()['state'], 'rejected')
        self.assertEqual(len(self.rpc('list_tasks')), 2)

    def test_nested_tool_approval_and_cancellation(self):
        self.access['tools'][self.tool]='ask'
        self.manage('set_access',id=self.client['id'],access=self.access,confirm=True)
        run=self.rpc('start_agent',prompt='Test',tools=[self.tool])
        pending=self.rpc('task_status',id=run['id'],wait_seconds=3)
        child,=pending['tool_calls']
        self.assertEqual(child['state'],'awaiting_approval')
        self.assertIn('approval_url',pending)
        self.rpc('cancel_task',client=self.small,id=child['id'],denied=True)
        self.manage('task_decision',id=child['id'],decision='approve')
        self.assertEqual(self.rpc('task_status',id=run['id'],wait_seconds=2)['state'],'completed')
        run=self.rpc('start_agent',prompt='Again',tools=[self.tool])
        child=self.rpc('task_status',id=run['id'],wait_seconds=3)['tool_calls'][0]
        self.assertEqual(self.rpc('cancel_task',id=run['id'])['state'],'cancelled')
        self.assertEqual(self.rpc('task_status',id=child['id'])['state'],'cancelled')
        self.manage('task_decision',id=child['id'],decision='approve',status=400)

    def test_interrupt_retry_and_owner_only(self):
        pending=self.rpc('start_agent',agent_id=self.second,prompt='Wait while offline')
        run=self.rpc('start_agent',prompt='Start')
        self.disconnect()
        self.connect()
        self.assertEqual(self.rpc('task_status',id=run['id'])['state'],'interrupted')
        self.assertEqual(self.rpc('task_status',id=pending['id'])['state'],'awaiting_approval')
        self.manage('task_decision',id=pending['id'],decision='reject')
        self.assertEqual(self.rpc('task_status',id=pending['id'])['state'],'rejected')
        self.rpc('retry_task',id=pending['id'],confirm=True,denied=True)
        retry=self.rpc('retry_task',id=run['id'],confirm=True)
        self.assertEqual(retry['state'],'awaiting_approval')
        self.assertEqual(retry['retry_of'],run['id'])
        r=self.browser.post('/api/owner/task_decision',json={'id':retry['id'],'decision':'approve'},
                            headers={'Authorization':'Bearer '+self.client['token']})
        self.assertEqual(r.status_code,401)
        self.manage('task_decision',id=retry['id'],decision='approve')
        self.assertEqual(self.rpc('task_status',id=retry['id'],wait_seconds=2)['state'],'completed')

    def test_proposals_preserve_receipts_and_ask(self):
        draft=dict(action='reply',body='Your order',native_id='report-7')
        self.assertIn('Ask',self.rpc('propose_action',**draft,denied=True))
        for account,decision,state in [('checkout-gmail','reject','rejected'),
                                       ('checkout-outlook','approve','simulated'),
                                       ('checkout-outlook','cancel','cancelled')]:
            proposal=self.rpc('propose_action',account_id=account,**draft)
            self.assertEqual(proposal['from_identity'],proposal['item']['account_identity'])
            token=proposal['proposal_id']
            self.assertEqual(self.rpc('action_status',proposal_id=token)['state'],'pending')
            if decision=='cancel':
                self.rpc('cancel_action',proposal_id=token)
            else:
                self.manage(decision,id=token)
            self.manage('purge')
            self.assertEqual(self.rpc('action_status',proposal_id=token)['state'],state)
            other=self.store.create_grant(token,[account],['read','reply'])
            self.rpc('action_status',client=other,proposal_id=token,denied=True)

    def test_revoke_and_replace(self):
        run=self.rpc('start_agent',agent_id=self.second,prompt='Never send')
        self.manage('set_access',id=self.client['id'],access={},expected_access={},confirm=True,status=400)
        self.manage('set_access',id=self.client['id'],access={},expected_access=self.access,confirm=True)
        self.manage('task_decision',id=run['id'],decision='approve',status=401)
        self.assertNotIn('discover',self.rpc('tools/list'))
        self.assertIn('search',self.rpc('tools/list'))
        call=self.rpc('invoke_tool',client=self.small,tool_id=self.tool,arguments={})
        self.assertEqual(self.rpc('task_status',client=self.small,id=call['id'],wait_seconds=2)['state'],'completed')
        self.manage('revoke',id=self.small['id'])
        self.assertEqual(self.browser.post('/mcp',json={},
            headers={'Authorization':'Bearer '+self.small['token']}).status_code,401)
        self.assertTrue(self.rpc('search',query='checkout')['items'])

    def test_defaults_apply_to_new_requests_only(self):
        from everythingmcp import requests
        original = self.store.auth(self.client['token'])
        args = dict(prompt='Original task', request_id='same-request')
        task = self.rpc('start_agent', **args)
        completed = self.rpc('task_status', id=task['id'], wait_seconds=3)
        self.assertEqual(completed['state'], 'completed')
        preview = self.rpc('preview_share', sources=[dict(account_id='checkout-gmail',native_id='report-7')])
        self.manage('set_access', id=self.client['id'], confirm=True,
                    access={**self.access, 'default_model':''})
        self.assertEqual(self.rpc('discover')['default_model'], '')
        self.assertEqual(self.rpc('start_agent', **args)['id'], task['id'])
        self.manage('set_access', id=self.client['id'], confirm=True,
                    access={**self.access, 'default_agent':self.second})
        with self.store.db() as db:
            pending = requests.prepare(self.store, db, original, 'agent', {'prompt':'Already in flight'})
        self.assertEqual(pending[0], self.agent)
        self.assertEqual(self.rpc('discover')['default_agent'], self.second)
        self.assertEqual(self.rpc('start_agent', **args)['target'], self.agent)
        new = self.rpc('start_agent', prompt='Compare', share_id=preview['share_id'], from_tasks=[task['id']])
        self.assertEqual((new['target'],new['state']), (self.second,'awaiting_approval'))
        self.manage('set_access', id=self.client['id'], access=self.access, confirm=True)
        self.assertEqual(self.rpc('task_status', id=new['id'])['target'], self.second)
        self.manage('task_decision',id=new['id'],decision='approve')
        done = self.rpc('task_status', id=new['id'], wait_seconds=3)
        self.assertEqual((done['target'],done['state']), (self.second,'completed'))

    def test_changed_sharing_cannot_replay_a_previous_request(self):
        args=dict(prompt='Retired',request_id='do-not-send-again')
        task=self.rpc('start_agent',**args)
        self.assertEqual(self.rpc('task_status',id=task['id'],wait_seconds=2)['state'],'completed')
        self.manage('set_access',id=self.client['id'],access={**self.access,'tools':{self.tool:'ask'}},confirm=True)
        self.assertEqual(self.rpc('list_tasks'),[])
        self.assertIn('retired',self.rpc('start_agent',denied=True,**args))
        self.assertNotIn(b'do-not-send-again',self.path.read_bytes())
