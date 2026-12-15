"""File import uses synthetic Skills and real stdio subprocesses from local test archives."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from zipfile import ZipFile

from cryptography.fernet import Fernet

import test_browser
from test_tool_sources import STDIO, run
from everythingmcp import extensions, management, registry, requests, tool_sources
from everythingmcp.spec_input import document
from everythingmcp.tasks import Runtime
from everythingmcp.store import Store

SKILL = """---
name: issue-summary
description: Review the selected issue.
---
Keep the issue URL in the first line.
"""


class LocalExtensions(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.store = Store(self.root/'db',Fernet.generate_key())
        self.runtime = Runtime(self.store,'http://127.0.0.1:8765')
        self.path = self.root/'test.mcpb'
        self.script = self.root/'SKILL.md'
        self.script.write_text(SKILL,encoding='utf-8')

    def manage(self, operation, **data):
        return management.manage(self.runtime,operation,dict(confirm=True,**data),'synthetic-owner')

    def bundle(self, extra=None, *, script=STDIO):
        manifest = {
            'manifest_version':'0.3','name':'test-code','version':'1.0','description':'Test server',
            'server':{'type':'python','entry_point':'server/main.py','mcp_config':{
                'command':'python','args':['$'+'{__dirname}/server/main.py'],
                'env':{'API_KEY':'$'+'{user_config.test_value}'}}},
            'user_config':{'test_value':{'type':'string','title':'Test key','required':True,'sensitive':True}}}
        with ZipFile(self.path,'w') as dest:
            dest.writestr('manifest.json',json.dumps(manifest))
            dest.writestr('server/main.py',script)
            if extra:
                dest.writestr(extra,'do not install')
        return {'kind':'bundle','path':str(self.path)}

    def test_skill_snapshot_starts_private_and_never_reads_other_files(self):
        data = dict(kind='skill',path=str(self.script))
        result = self.manage('extension_inspect',**data)
        self.assertEqual(result['name'],'issue-summary')
        self.assertFalse(self.store.grants())
        self.manage('extension_install',**data,digest=result['digest'],label='Notes')
        self.script.write_text('changed')
        with self.store.db() as db:
            one, = registry.catalog(db)[1].values()
            config = registry.profile(self.store,db,one['source_id'])
        self.assertFalse(self.store.grants())
        self.assertNotIn('Keep the issue',json.dumps(one))
        self.assertNotIn('Keep the issue',str(self.store.audit_log(10)))
        self.assertNotIn(b'Keep the issue',Path(self.store.path).read_bytes())
        self.assertIn('Keep the issue',run(config,one,{})['text'])
        with self.assertRaises(tool_sources.ToolError):
            run(config,one,{'path':'other-file.md'})
        with self.assertRaises(ValueError):
            self.manage('extension_install',**data,digest=result['digest'],label='Replacement')

    def test_real_packaged_process_with_pinned_review(self):
        marker = self.root/'launched'
        data = self.bundle(script='from pathlib import Path\nPath('+repr(str(marker))+').touch()\n'+STDIO)
        info = self.manage('extension_inspect',**data)
        self.assertFalse(marker.exists())
        request = dict(**data,label='Bundled',digest=info['digest'],runtime=sys.executable,
                       settings=dict(test_value='synthetic-private-key'))
        self.manage('extension_install',**request)
        self.assertTrue(marker.exists())
        with self.store.db() as db:
            tool, = registry.catalog(db)[1].values()
            config = registry.profile(self.store,db,tool['source_id'])
        grant = self.store.auth(self.store.create_grant('Editor',[],[],access={'tools':{tool['id']:'allow'}})['token'])
        offered = requests.discover(self.store,grant)
        self.assertEqual(offered['tools'][0]['kind'],'bundle')
        self.assertNotIn('synthetic-private-key',str(offered))
        self.assertNotIn(str(self.path),str(offered))
        self.assertEqual(run(config,tool,{'value':'working'})['text'],'working')
        marker.unlink()
        self.bundle(script='raise RuntimeError()')
        with self.assertRaisesRegex(ValueError,'file changed'):
            self.manage('extension_install',**request)
        with self.assertRaises(tool_sources.ToolError):
            run(config,tool,{'value':'do not launch'})
        self.assertFalse(marker.exists())

    def test_reject_unsafe_archives_and_specifications(self):
        for extra in ['../outside','/root','server/MAIN.py','NUL.txt','path:stream','other\\unsafe']:
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                data = self.bundle(extra)
                if '\\' in extra:
                    # Windows' ZipFile writer normalizes separators on creation.
                    self.path.write_bytes(self.path.read_bytes().replace(b'other/unsafe',b'other\\unsafe'))
                self.manage('extension_inspect',**data)
        self.assertFalse((self.root/'outside').exists())
        for text in ['key: &cycle [*cycle]', 'a: 1\na: 2', '{"type":"one","type":"two"}',
                     'key: !!python/name:builtins.exec', 'field: .inf', 'a: ' + '['*70 + '1' + ']'*70]:
            with self.assertRaises(ValueError):
                document(text)
        self.assertEqual(document('openapi: 3.1.0\npaths: {}'),{'openapi':'3.1.0','paths':{}})


@unittest.skipUnless(test_browser.sync_playwright,'Playwright unavailable')
class ExtensionBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_browser.Browser.setUpClass.__func__(cls)

    def test_review_skill_change_and_cancel(self):
        expect = test_browser.expect
        store,srv = test_browser.Browser._start_server(self,demo=False,seed=False)
        path = Path(store.path).resolve().parent/'SKILL.md'
        path.write_text(SKILL,encoding='utf8')
        page = self.browser.new_page(viewport=dict(width=390,height=844))
        self.addCleanup(page.close)
        scripts = []
        page.on('pageerror',lambda err:scripts.append(str(err)))
        page.goto(srv.base+'/#tools')
        test_browser.Browser._unlock_owner(self,page)
        page.get_by_role('button', name='Add from file').click()
        dialog = page.locator('#setup-dialog')
        dialog.get_by_label('Absolute file path').fill(str(path))
        dialog.get_by_role('button', name='Inspect file').click()
        expect(dialog).to_contain_text('Keep the issue URL')
        self.assertLessEqual(dialog.evaluate('d => d.scrollWidth-d.clientWidth'),1)
        dialog.get_by_role('button',name='Add skill').click()
        confirm = page.locator('#confirm-dialog')
        confirm.get_by_role('button',name='Cancel').click()
        path.write_text(SKILL+'Changed',encoding='utf8')
        dialog.get_by_role('button',name='Add skill').click()
        confirm.get_by_role('button',name='Save skill').click()
        expect(dialog.get_by_role('alert')).to_contain_text('file changed')
        with store.db() as db:
            self.assertFalse(registry.catalog(db)[1])
        page.set_viewport_size(dict(width=1440,height=920))
        dialog.get_by_role('button',name='Inspect file').click()
        expect(dialog).to_contain_text('Changed')
        dialog.get_by_role('button',name='Add skill').click()
        confirm.get_by_role('button',name='Save skill').click()
        expect(dialog).not_to_be_visible()
        expect(page.locator('#source-list')).to_contain_text('issue-summary')
        self.assertFalse(store.grants())
        self.assertFalse(scripts)
