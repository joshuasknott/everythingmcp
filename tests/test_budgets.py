"""Simulated providers, actual Hitch task workers and SQLite accounting."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet

from everythingmcp import agents, budgets, management, mcp_tools, registry
from everythingmcp.store import Store
from everythingmcp.tasks import Runtime


class Budgets(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / 'usage.sqlite', Fernet.generate_key())
        self.runtime = Runtime(self.store, 'http://127.0.0.1:8765')
        self.addCleanup(self.runtime.close)
        mock = patch('everythingmcp.tasks.agents.run_agent')
        self.ai = mock.start()
        self.addCleanup(mock.stop)
        self.ai.return_value = dict(text='Test result', metadata=dict(usage=dict(input_tokens=4, output_tokens=2)))
        self.a, self.b, self.private = [self.profile(label) for label in ['A','B','Private']]
        self.app = self.grant(self.a, self.b)

    def profile(self, label, kind='openai'):
        return management.manage(self.runtime, 'add_agent',
            dict(label=label, confirm=True, profile=dict(kind=kind, api_key='synthetic-key', model='fixture',
                                                       max_output_tokens=100)), 'owner')['id']

    def grant(self, *ids):
        result = self.store.create_grant('Tester ' + registry.key(), [], [], access=dict(default_agent=ids[0],
            agents={identity:'allow' for identity in ids}))
        return self.store.auth(result['token'])

    def usage(self, target):
        return management.manage(self.runtime,'agent_budget',dict(id=target),'owner')

    def save(self, target, **updates):
        stats = self.usage(target)
        return management.manage(self.runtime, 'set_agent_budget',
            dict(id=target, revision=stats['revision'], confirm=True, policy={**stats['policy'], **updates}), 'owner')

    def submit(self, app=None, **args):
        return mcp_tools.dispatch(self.runtime, app or self.app, 'start_agent', dict(prompt='Test', **args))

    def wait(self, request, app=None):
        return self.runtime.status(app or self.app, request['id'], 5)

    def test_caps_share_capacity_across_apps_and_pending_reviews(self):
        self.save(self.a, monthly_tasks=1)
        other = self.grant(self.a)
        req1 = self.submit(review=True)
        req2 = self.submit(other, review=True)
        self.assertFalse(self.usage(self.a)['months'])
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda task:self.runtime.decide(task['id'], 'approve'), [req1,req2]))
        results = [self.wait(req1), self.wait(req2, other)]
        self.assertCountEqual([r['state'] for r in results], ['completed','failed'])
        self.assertIn('limit', next(r['error'] for r in results if r['state']=='failed'))
        self.assertEqual(self.ai.call_count, 1)
        self.assertEqual(self.usage(self.a)['months'][0]['tasks'], 1)
        with self.assertRaises(budgets.Limit):
            self.submit()
        with self.assertRaises(budgets.Limit):
            self.submit(other)
        self.assertEqual(self.wait(self.submit(agent_id=self.b))['state'], 'completed')
        with self.store.db() as db:
            db.execute("UPDATE hitch_usage SET started = unixepoch('now','start of month','-1 day')")
        self.assertEqual(self.wait(self.submit())['state'],'completed')
        self.assertEqual([m['tasks'] for m in self.usage(self.a)['months']], [1,1])

    def test_cost_settlement_and_shared_budget_survive_removal(self):
        # 132 estimated input tokens and a 100 token output allowance.
        self.save(self.a, input_rate='1',output_rate='2',provider_usd='0.00034')
        self.save(self.b, input_rate='1',output_rate='2')
        pending = self.submit(review=True)
        self.assertNotIn('estimate_usd',pending)
        self.assertEqual(self.runtime.owner_tasks()[0]['estimate_usd'], '0.000332')
        self.runtime.decide(pending['id'],'approve')
        self.assertEqual(self.wait(pending)['state'],'completed')
        self.assertEqual(self.usage(self.a)['months'][0]['usd'],'0.000008')
        self.ai.side_effect = agents.AgentError('fixture failure')
        failed = self.wait(self.submit(agent_id=self.b))
        self.assertEqual(failed['state'],'failed')
        self.assertEqual(self.usage(self.b)['months'][0]['held'],1)
        with self.assertRaises(budgets.Limit):
            self.runtime.submit(self.app, 'retry', dict(confirm=True), retry=failed['id'])
        registry.remove(self.store, self.b, 'agent')
        self.assertEqual(self.usage(self.a)['provider_total'],'0.00034')
        with self.assertRaises(budgets.Limit):
            self.submit(self.grant(self.a))
        with self.assertRaisesRegex(budgets.Limit,'requires rates'):
            self.submit(self.grant(self.private))
        self.assertEqual(self.ai.call_count, 2)

    def test_explicit_routing_and_review_without_hidden_retry(self):
        self.assertNotIn('routes',mcp_tools.dispatch(self.runtime,self.app,'discover',{}))
        self.save(self.a, input_rate='3', output_rate='4', route='coding')
        self.save(self.b, input_rate='1', output_rate='2', route='coding')
        self.save(self.private, route='coding', input_rate='0.1',output_rate='0.2')
        exposed = mcp_tools.dispatch(self.runtime,self.app,'discover',{})
        self.assertNotIn(self.private, str(exposed))
        self.assertNotIn('input_rate',str(exposed))
        self.assertEqual({r['agent_id'] for r in exposed['routes']},{self.a,self.b})
        with self.assertRaises(ValueError):
            self.submit(route='coding', agent_id=self.b)
        with self.assertRaises(ValueError):
            self.submit(route='coding',model='other')
        with self.assertRaises(ValueError):
            self.submit(route='coding',tools=['private'])
        with self.assertRaises(ValueError):
            self.submit(route='browser')
        pending = self.submit(route='coding',request_id='route-test')
        self.assertEqual((pending['target'],pending['state']), (self.b, 'awaiting_approval'))
        self.ai.assert_not_called()
        self.ai.side_effect = agents.AgentError('Simulated outage')
        self.runtime.decide(pending['id'],'approve')
        self.assertEqual(self.wait(pending)['state'],'failed')
        self.assertEqual(self.ai.call_count, 1)
        self.assertEqual(self.submit(route='coding', request_id='route-test')['id'], pending['id'])
        new = self.submit(route='coding')
        self.assertEqual((new['target'],new['state']), (self.a,'awaiting_approval'))
        self.assertEqual(self.submit(review=True)['target'], self.a)
        self.assertEqual(self.ai.call_count, 1)

    def test_backup_and_changed_limits_during_review(self):
        self.save(self.a, route='review', monthly_tasks=0)
        self.save(self.b, route='review', tier='backup')
        with self.assertRaises(budgets.Limit):
            self.submit()
        task = self.submit(route='review')
        self.assertEqual(task['routing']['tier'],'backup')
        self.assertEqual(task['target'], self.b)
        self.save(self.b, route='coding')
        self.runtime.decide(task['id'],'approve')
        self.assertIn('changed', self.wait(task)['error'])
        self.ai.assert_not_called()

    def test_confirmation_and_rate_validation(self):
        view = self.usage(self.b)
        self.save(self.a,provider_usd='9')
        with self.assertRaisesRegex(ValueError,'Reopen'):
            budgets.manage(self.store,dict(id=self.b,policy=view['policy'],confirm=True,revision=view['revision']),
                           save=True)
        for invalid in [dict(monthly_tasks=False),dict(monthly_tasks=-1),dict(monthly_tasks=1.2),
                        dict(route='internal'),dict(tier='unknown'),dict(monthly_usd='0.2'),
                        dict(input_rate='1'),dict(input_rate='0',output_rate='0'),dict(unexpected='1'),
                        dict(provider_usd='-1'),dict(provider_usd='0.0000001'),dict(provider_usd='nan')]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.save(self.a,**invalid)
        self.assertEqual(self.usage(self.b)['policy']['provider_usd'],'9')
        self.save(self.a,input_rate='0.100001',output_rate='1.25',monthly_usd='0.000001')
        with self.assertRaisesRegex(budgets.Limit,'profile'):
            self.submit()
        self.ai.assert_not_called()
