"""App setup examines only the chosen local settings and never returns credentials."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet
from starlette.testclient import TestClient

from everythingmcp import clients
from everythingmcp.programs import Programs
from everythingmcp.server import create_app
from everythingmcp.store import Store

ORIGIN = 'http://127.0.0.1:8765'
URL = ORIGIN + '/mcp'
OWNER = 'synthetic-client-setup-token'
HEADERS = {'Origin': ORIGIN, 'Authorization': 'Bearer ' + OWNER}


class Onboarding(unittest.TestCase):
    def setUp(self):
        data = tempfile.TemporaryDirectory()
        self.addCleanup(data.cleanup)
        self.home = Path(data.name).resolve()
        self.config = self.home / '.codex/config.toml'

    def test_detection_when_tray_starts_without_path(self):
        if os.name == 'nt':
            root = self.home / 'AppData/Local'
            node = root / 'Programs/node-v22.23.4-win-x64/node.exe'
            modules = root / 'EverythingMCP/agents/node_modules'
            cli = node.parent / 'node_modules/@openai/codex/node_modules/@openai/codex-win32-x64/vendor/x86_64-pc-windows-msvc/bin/codex.exe'
            agy = root / 'agy/bin/agy.exe'
            devin = root / 'devin/cli/bin/devin.exe'
        else:
            node = self.home / '.local/bin/node'
            modules = node.parent.parent / 'lib/node_modules'
            cli = node.parent / 'codex'
            agy = node.parent / 'agy'
            devin = node.parent / 'devin'
        adapters = [modules / '@agentclientprotocol' / command / 'dist/index.js'
                    for command in ['codex-acp', 'claude-agent-acp']]
        for path in (node, cli, agy, devin, *adapters):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('fixture')
        with patch.object(subprocess, 'run') as run, patch.object(Path, 'read_bytes') as read:
            installed = clients.installed_agents(home=self.home, find={}.get)
            discovered = clients.discover(home=self.home, find={}.get)
            self.assertEqual(Programs(self.home, {}.get).native('codex'), str(cli))
            read.assert_not_called()
            run.assert_not_called()
        self.assertEqual({c['id'] for c in discovered if c['installed']}, {'codex','antigravity','devin'})
        self.assertEqual(installed['codex'], dict(command=str(node), args=[str(adapters[0])]))
        self.assertEqual(installed['claude'], dict(command=str(node), args=[str(adapters[1])]))
        self.assertEqual(installed['antigravity']['command'], str(agy))
        self.assertEqual(installed['devin']['command'], str(devin))
        if os.name == 'nt':
            bundled = root / 'EverythingMCP/agents/devin/bin/devin.exe'
            bundled.parent.mkdir(parents=True)
            bundled.write_text('alternate fixture')
            # Keep the existing user install first, support the isolated copy
            # if there is no standalone install or entry in PATH.
            self.assertEqual(Programs(self.home, {}.get).native('devin'), str(devin))
            devin.unlink()
            profile = clients.installed_agents(home=self.home, find={}.get)['devin']
            self.assertEqual(profile['command'], str(bundled))
            self.assertEqual(profile['args'], ['acp','--process-model','in-process'])

    def test_check_is_read_only_alias_safe_and_scoped(self):
        for client in clients.CLIENTS:
            path = clients._path(client, self.home)
            self.assertEqual(clients.check(client, URL, home=self.home)['result'], 'missing')
            self.assertFalse(path.exists())
            clients.configure(client, URL, home=self.home)
            data = (f'[mcp_servers."sensitive-alias"]\nurl="{URL}"\nenabled=false\n'
                    'http_headers={name="private-key"}\n' if client == 'codex' else
                    json.dumps({'mcpServers': {'sensitive-alias': {'url':URL,'disabled':True,
                                                                    'headers':{'name':'private-key'}}}}))
            path.write_text(data)
            result = clients.check(client, URL, home=self.home)
            self.assertEqual(result, dict(result='already configured', disabled=True, server=None))
            self.assertEqual(path.read_text(), data)
        for client, target in [('other', URL), ('codex','https://other.example/mcp')]:
            with self.assertRaises(ValueError):
                clients.check(client, target, home=self.home)

    def test_duplicate_endpoints_require_review_without_exposing_aliases(self):
        self.config.parent.mkdir()
        for names in [('hitch', 'everythingmcp'), ('hitch', 'private'), ('private', 'other')]:
            original = ''.join(f'[mcp_servers.{name}]\nurl="{URL}"\n' for name in names)
            self.config.write_text(original)
            for operation in (clients.check, clients.configure):
                result = operation('codex', URL, home=self.home)
                self.assertEqual(result, dict(result='already configured', duplicate=True,
                                              disabled=False, server=None))
                self.assertEqual(self.config.read_text(), original)
        self.config.write_text(f'[mcp_servers.everythingmcp]\nurl="{URL}"\n')
        self.assertEqual(clients.check('codex', URL, home=self.home)['server'], 'everythingmcp')

    def test_check_refuses_automatic_login_for_custom_settings(self):
        self.config.parent.mkdir()
        for extra in ['http_headers={Authorization="private"}', 'enabled=false', 'oauth={client_id="id"}',
                      'env_http_headers={Authorization="KEY"}', 'environment_id="remote"',
                      'bearer_token_env_var="SECRET"', f'[mcp_servers.hitch]\nurl="{URL}"']:
            self.config.write_text(f'[mcp_servers.everythingmcp]\nurl="{URL}"\n' + extra)
            result = clients.check('codex', URL, home=self.home)
            self.assertNotIn('login', result)
            self.assertNotIn('private', str(result))

    def test_confirmed_login_rechecks_program_and_endpoint(self):
        clients.configure('codex', URL, home=self.home)
        env = dict(CODEX_HOME=str(self.config.parent), HITCH_OWNER_TOKEN=OWNER, OPENAI_API_KEY='secret')
        with patch.dict(os.environ,env), patch.object(Programs,'native',return_value=sys.executable), \
                patch.object(subprocess,'run') as run:
            command = clients.check('codex', URL)['login']
            self.assertEqual(command, [sys.executable, 'mcp', 'login', 'hitch', '--oauth-client-registration', 'dcr'])
            for name, invite in [('codex',None), ('devin',command), ('codex',['not-codex']),
                                 ('codex',command+['--custom'])]:
                with self.assertRaises(ValueError):
                    clients.login(name, URL, invite)
            with patch.object(Programs,'native', return_value=None), self.assertRaises(ValueError):
                clients.login('codex', URL, command)
            original = self.config.read_text()
            self.config.write_text(original + 'enabled=false\n')
            with self.assertRaises(ValueError):
                clients.login('codex', URL, command)
            self.config.write_text(original)
            run.assert_not_called()
            with clients._login_lock, self.assertRaisesRegex(ValueError,'already open'):
                clients.login('codex', URL, command)
            run.side_effect = subprocess.TimeoutExpired('private invocation',180)
            with self.assertRaisesRegex(ValueError,'timed out') as error:
                clients.login('codex', URL, command)
            self.assertNotIn('private', str(error.exception))
            run.side_effect = None
            run.return_value.returncode = 1
            with self.assertRaisesRegex(ValueError,'Retry'):
                clients.login('codex', URL, command)
            run.return_value.returncode = 0
            self.assertEqual(clients.login('codex', URL, command), {'ok':True})
            self.assertEqual(command,run.call_args.args[0])
            opts=run.call_args.kwargs
            self.assertFalse(opts['shell'])
            self.assertEqual(opts['env']['CODEX_HOME'],env['CODEX_HOME'])
            self.assertNotIn('OPENAI_API_KEY',opts['env'])
            self.assertNotIn('HITCH_OWNER_TOKEN',opts['env'])
            self.assertEqual(opts['stdout'],subprocess.DEVNULL)
            self.assertEqual(opts['stderr'],subprocess.DEVNULL)

    def test_owner_routes_require_origin_review_and_live_local_installation(self):
        body = {'client':'codex','confirm':True,'login':['untrusted']}
        live = Store(str(self.home/'live.sqlite'), Fernet.generate_key(), demo=False)
        demo = Store(str(self.home/'demo.sqlite'), Fernet.generate_key(), demo=True)
        with patch.object(clients,'login') as start, patch.object(clients,'check') as check, \
                patch.object(clients,'installed_agents') as detect:
            with TestClient(create_app(live, OWNER, ORIGIN), base_url=ORIGIN) as client:
                for route in ('login_client','check_client','agent_paths'):
                    url = '/api/owner/' + route
                    for headers in ({}, {'Origin':ORIGIN}, {'Authorization':'Bearer '+OWNER},
                                    {**HEADERS, 'Origin':'https://other.example'}):
                        self.assertIn(client.post(url,headers=headers,json=body).status_code,(401,403))
                    if route != 'agent_paths':
                        for confirm in (1, False, None):
                            bad = client.post(url,headers=HEADERS,json=dict(body,confirm=confirm))
                            self.assertEqual(bad.status_code,400)
            origin = 'https://broker.example'
            with TestClient(create_app(live,OWNER,origin),base_url=origin) as remote:
                for route in ('login_client','check_client','agent_paths'):
                    response = remote.post('/api/owner/'+route,headers={**HEADERS,'Origin':origin},json=body)
                    self.assertEqual(response.status_code,403)
            with TestClient(create_app(demo,OWNER,ORIGIN),base_url=ORIGIN) as sample:
                for route in ('login_client','agent_paths'):
                    response = sample.post('/api/owner/'+route,headers=HEADERS,json=body)
                    self.assertEqual(response.status_code,400)
            start.assert_not_called()
            check.assert_not_called()
            detect.assert_not_called()
