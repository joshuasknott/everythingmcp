import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet
from starlette.testclient import TestClient
from everythingmcp.team import Team


class TeamTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data=Path(tmp.name)
        self.spec=json.loads((Path(__file__).parents[1]/'deploy/team.example.json').read_text())
        self.env={f'EMCP_{name}_{k}':Fernet.generate_key().decode()
                  for name in ('ALICE','BOB') for k in ('OWNER','KEY')}

    def call(self, client, op, data=None, name='alice', credential=None):
        token=credential or self.env['EMCP_'+name.upper()+'_OWNER']
        return client.post('https://'+name+'.mcp.example.invalid/api/'+op,json=data or {},
                           headers={'Authorization':'Bearer '+token})

    def test_separate_accounts_and_central_policy(self):
        with TestClient(Team(self.spec,self.data,self.env)) as client:
            self.assertEqual(self.call(client,'owner/snapshot',name='other',credential='bad').status_code,421)
            self.assertEqual(self.call(client,'owner/snapshot',name='bob',credential=self.env['EMCP_ALICE_OWNER']).status_code,401)
            connection=dict(provider='github',label='work',token='example')
            with patch('everythingmcp.adapters.GitHub.identity',return_value='demo-user') as identify:
                self.assertEqual(self.call(client,'owner/connect',connection,name='bob').status_code,400)
                account=self.call(client,'owner/connect',connection).json()['id']
                identify.assert_called_once()
            self.assertEqual(self.call(client,'owner/accounts',name='bob').json(),[])
            request=dict(name='reader',accounts=[account],permissions=['read'])
            for duration in (0,86401):
                self.assertEqual(self.call(client,'owner/grant',dict(request,duration=duration)).status_code,400)
            token=self.call(client,'owner/grant',dict(request,duration=86400)).json()['token']
            self.assertEqual(self.call(client,'session',credential=token).status_code,200)
            self.assertEqual(self.call(client,'session',name='bob',credential=token).status_code,401)
        self.spec['policies']['engineering']['max_seconds']=3600
        with TestClient(Team(self.spec,self.data,self.env)) as client:
            self.assertEqual(self.call(client,'session',credential=token).status_code,401)
            self.assertEqual(self.call(client,'owner/grants').json()[0]['revoked'],1)

    def test_no_partial_configuration_or_shared_secrets(self):
        with self.assertRaises(ValueError):
            Team(self.spec,self.data,{})
        with self.assertRaises(ValueError):
            Team(self.spec,self.data,dict(self.env,EMCP_ALICE_KEY=self.env['EMCP_BOB_KEY']))
        self.spec['members'][0]['host']=self.spec['members'][1]['host']
        with self.assertRaises(ValueError):
            Team(self.spec,self.data,self.env)
        self.assertFalse(list(self.data.iterdir()))
