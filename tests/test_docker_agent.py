"""Dedicated offline ACP profiles. No local engine or image required."""
import json
import os
from pathlib import Path
from types import SimpleNamespace
import threading
import unittest
from unittest.mock import patch

import test_browser

from everythingmcp.agents import AgentError, AgentCancelled, public_profile, validate_profile, run_agent, probe_profile
from everythingmcp.agents import docker_acp

CLI = 'docker.exe' if os.name=='nt' else 'docker'
DIGEST = 'sha256:'+'a'*64
CID = 'b'*64


class OfflineProfile(unittest.TestCase):
    def setUp(self):
        self.profile = dict(kind='docker_acp',command=str(Path.cwd()/CLI),image=DIGEST)
        self.host = dict(ReadonlyRootfs=True,Privileged=False,Tmpfs={'/tmp':'rw,nosuid,nodev,noexec,size=67108864,mode=1777'},
            NetworkMode='none',CapDrop=['ALL'],SecurityOpt=['no-new-privileges=true'],PidsLimit=128,
            Memory=2**30,NanoCpus=10**9,LogConfig={'Type':'none'})
        self.info = DIGEST+' linux clean'
        self.live = ''
        self.calls = []
        self.started = self.enterContext(patch.object(docker_acp,'local_process'))
        self.enterContext(patch.object(docker_acp,'_Channel'))
        self.turn = self.enterContext(patch.object(docker_acp,'_turn',return_value={'ok':True,'text':'result'}))
        self.enterContext(patch.object(docker_acp.subprocess,'run',side_effect=self.control))

    def control(self, command, **kwargs):
        self.assertEqual(command[:5],[self.profile['command'],'--host',docker_acp._HOST,'--config',kwargs['cwd']])
        self.assertEqual(kwargs['env']['HOME'], kwargs['cwd'])
        self.assertFalse({'DOCKER_HOST','HITCH_TEST_SECRET','DOCKER_CONFIG'}.intersection(kwargs['env']))
        args = command[5:]
        self.calls.append(args)
        if args[:2]==['image','inspect']:
            reply = self.info
        elif args[:2]==['container','create']:
            self.live = reply = CID
        elif args[:2]==['container','inspect']:
            reply = DIGEST+' 65534:65534 '+json.dumps(self.host)
        elif args[:2]==['container','ls']:
            reply = self.live
        elif args[:2]==['container','rm']:
            self.assertEqual(args,['container','rm','--force','--volumes',CID])
            reply = self.live = ''
        else:
            self.fail(str(args))
        return SimpleNamespace(returncode=0,stdout=reply.encode())

    def submit(self, **kwargs):
        return run_agent(self.profile,'PRIVATE PROMPT',emit=lambda *_:None,cancel=threading.Event(),**kwargs)

    def test_pin_and_allowlist(self):
        for image in ('latest','foo:1','-x@'+DIGEST,'repo:tag@'+DIGEST,DIGEST[:-1],DIGEST+' ',DIGEST.upper()):
            with self.assertRaises(ValueError):
                validate_profile(dict(self.profile,image=image))
        for field in ('args','env','home','cwd','api_key','auth_method','network','mounts'):
            with self.assertRaises(ValueError):
                validate_profile(dict(self.profile,**{field:'secret'}))
        for command in ('docker',str(Path.cwd()/'custom.exe')):
            with self.assertRaises(ValueError):
                validate_profile(dict(self.profile,command=command))
        profile = validate_profile(dict(self.profile,image='local:5000/test/review@'+DIGEST,model='local'))
        public = public_profile(profile)
        self.assertFalse(public['supports_tools'])
        self.assertEqual(public['models'],['local'])
        self.assertFalse({'command','image'}.intersection(public))
        with self.assertRaisesRegex(AgentError,'shared tools'):
            self.submit(mcp_servers=[{'name':'test'}])
        self.assertFalse(self.calls)

    def test_no_credentials_prompt_or_host_mounts(self):
        with patch.dict(os.environ,DOCKER_HOST='dummy',DOCKER_CONFIG='dummy',HITCH_TEST_SECRET='secret'):
            self.assertEqual(self.submit()['text'],'result')
        create = self.calls[1]
        for flag in ('--pull=never','--network=none','--read-only','--user=65534:65534','--cap-drop=ALL',
                     '--memory=1g','--cpus=1','--pids-limit=128','--rm','--log-driver=none'):
            self.assertIn(flag,create)
        self.assertFalse(any(x.startswith(('--mount','--volume','--device')) for x in create))
        self.assertIn('label='+create[3],self.calls[-1])
        self.assertFalse(self.live)
        self.assertNotIn('PRIVATE PROMPT',str(self.calls)+str(self.started.call_args))
        self.assertEqual(self.started.call_args.args[1][-5:],['container','start','--attach','--interactive',CID])
        self.assertEqual(self.turn.call_args.args[2:],('/tmp','PRIVATE PROMPT',()))

    def test_unsafe_image_or_container_never_starts(self):
        for info in (DIGEST+' linux volumes',DIGEST+' windows clean','sha256:'+'c'*64+' linux clean'):
            self.info = info
            self.assertFalse(probe_profile(self.profile)['ok'])
        self.assertTrue(all(call[:2]==['image','inspect'] for call in self.calls))
        self.info = DIGEST+' linux clean'
        for key,value in [('Binds',['/foo']),('NetworkMode','host'),('CapAdd',['ALL']),('Privileged',True),
                          ('PidsLimit',0),('ReadonlyRootfs',False),('SecurityOpt',[])]:
            with patch.dict(self.host,{key:value}):
                self.assertFalse(probe_profile(self.profile)['ok'])
                self.assertFalse(self.live)
        self.started.assert_not_called()

    def test_cancel_forces_labeled_cleanup(self):
        self.turn.side_effect = AgentCancelled('stopped')
        with self.assertRaises(AgentCancelled):
            self.submit()
        self.assertEqual(self.calls[-2][-1],CID)
        self.assertFalse(self.live)

    def test_cleanup_error_withholds_success(self):
        with patch.object(docker_acp._Docker,'cleanup',side_effect=AgentError('cleanup')):
            with self.assertRaisesRegex(AgentError,'cleanup'):
                self.submit()


@unittest.skipUnless(test_browser.sync_playwright,'Playwright unavailable')
class DockerBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_browser.Browser.setUpClass.__func__(cls)

    def test_offline_setup(self):
        expect = test_browser.expect
        store,srv = test_browser.Browser._start_server(self,demo=False,seed=False)
        page = test_browser.Browser._new_page(self)
        page.goto(srv.base+'/#agents')
        test_browser.Browser._unlock_owner(self,page)
        page.get_by_role('button',name='Add agent').click()
        form = page.locator('#setup-dialog')
        form.get_by_label('Agent or provider',exact=True).select_option('docker_acp')
        form.get_by_label('Connection name').fill('Offline reviewer')
        form.get_by_label('Docker CLI').fill(str(Path(store.path).parent/CLI))
        form.get_by_label('Pinned image').fill(DIGEST)
        expect(form.get_by_label('API key')).to_have_count(0)
        form.get_by_role('button',name='Check agent').click()
        confirm = page.locator('#confirm-dialog')
        expect(confirm).to_contain_text('No network')
        confirm.get_by_role('button',name='Run check').click()
        expect(form).to_contain_text('Check the Docker CLI')
        page.set_viewport_size(dict(width=390,height=844))
        self.assertLessEqual(form.evaluate('d => d.scrollWidth - d.clientWidth'),0)
        form.get_by_role('button',name='Review connection').click()
        expect(confirm).to_contain_text('No network')
        expect(confirm).to_contain_text(DIGEST)
        self.assertLessEqual(confirm.evaluate('d => d.scrollWidth - d.clientWidth'),0)
        confirm.get_by_role('button',name='Add profile').click()
        expect(page.locator('#agent-list')).to_contain_text('Offline ACP in Docker')
        expect(page.locator('#agent-list')).to_contain_text('Private')
        test_browser.Browser._assert_no_mobile_overflow(self,page)
        test_browser.Browser._assert_no_browser_storage(self,page)
