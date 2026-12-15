import json
import os
import sys
import threading
import time
import unittest
from unittest.mock import patch

from everythingmcp.tool_sources import Turn, ToolError, discover, invoke, validate_config
from test_google_mcp import FakeGoogleMCPServer


SCHEMA = {'type':'object','properties':{'text':{'type':'string'}}, 'required':['text'],
          'additionalProperties':False}
LOCAL = dict(kind='local', command=sys.executable, args=['-I', '-c',
    "import sys,os,json;print(json.dumps([json.load(sys.stdin),os.getenv('EMCP_GOOGLE_CLIENT_SECRET')]))"],
    name='echo', description='Show input', input_schema=SCHEMA)
STDIO = """
import sys, json
for line in sys.stdin:
    m=json.loads(line)
    if 'id' not in m:continue
    if m['method']=='initialize':
        r={'protocolVersion':m['params']['protocolVersion'],'serverInfo':{'name':'test','version':'1'},'capabilities':{'tools':{}}}
    elif m['method']=='tools/list':
        r={'tools':[{'name':'test','description':'Sample','inputSchema':{'type':'object'}}]}
    else:
        r={'content':[{'type':'text','text':m['params']['arguments']['value']}]}
    print(json.dumps(dict(jsonrpc='2.0',id=m['id'],result=r)),flush=True)
"""


def run(config, tool, args):
    return invoke(config, tool, args, emit=lambda *_:None, cancel=threading.Event())


class ToolSources(unittest.TestCase):
    def test_stdio_state_is_scoped_to_one_turn_per_source(self):
        script = STDIO.replace('import sys, json','import sys, json\nstate=[]').replace(
            "r={'content'", "state.append(m['params']['arguments']['value'])\n        r={'content'").replace(
            "'text':m['params']['arguments']['value']", "'text':','.join(state)")
        config=validate_config(dict(kind='stdio',command=sys.executable,args=['-I','-c',script]))
        tool,=discover(config)['tools']
        first=Turn(threading.Event())
        second=Turn(threading.Event())
        self.addCleanup(first.close)
        self.addCleanup(second.close)
        def call(turn, value, source='browser'):
            return invoke(config,dict(tool,source_id=source),{'value':value},cancel=threading.Event(),
                          emit=lambda *_:None,turn=turn)['text']
        self.assertEqual(call(first,'navigate'),'navigate')
        self.assertEqual(call(second,'different'),'different')
        self.assertEqual(call(first,'other','another'),'other')
        self.assertEqual(call(first,'click'),'navigate,click')
        first.close()
        self.assertTrue(all(s.ended.is_set() for s in first.sessions.values()))
        with self.assertRaisesRegex(ToolError,'stopped'):
            call(first,'after')
        self.assertEqual(call(second,'inspect'),'different,inspect')

    def test_cancel_or_timeout_never_reopens_tool_session(self):
        for interrupt in (False,True):
            with self.subTest(interrupt=interrupt):
                script=STDIO.replace("r={'content'", "import time\n        time.sleep(20)\n        r={'content'")
                config=validate_config(dict(kind='stdio',command=sys.executable,args=['-I','-c',script],timeout=2))
                tool,=discover(config)['tools']
                cancel=threading.Event()
                turn=Turn(threading.Event())
                self.addCleanup(turn.close)
                def call():
                    invoke(config,dict(tool,source_id='site'),{'value':'wait'},
                           emit=lambda *_: cancel.set() if interrupt else None, cancel=cancel,turn=turn)
                with self.assertRaisesRegex(ToolError,'cancelled|timed out'):
                    call()
                cancel.clear()
                start=time.monotonic()
                with self.assertRaisesRegex(ToolError,'closed'):
                    call()
                self.assertLess(time.monotonic()-start,1)
                turn.close()
                self.assertTrue(turn.sessions['site'].ended.is_set())

    def test_http_turn_initializes_once_and_still_verifies_every_call(self):
        calls=[]
        def respond(name,args):
            calls.append(name)
            return False,{'status':'ok'}
        server=FakeGoogleMCPServer(respond)
        self.addCleanup(server.close)
        config=validate_config(dict(kind='http',url=server.url))
        tools={t['name']:dict(t,source_id='notes') for t in discover(config)['tools']}
        turn=Turn(threading.Event())
        self.addCleanup(turn.close)
        def call(tool):
            invoke(config,tool,{},emit=lambda *_:None,cancel=threading.Event(),turn=turn)
        self.assertEqual(server.initializations,1)
        call(tools['find_notes'])
        with self.assertRaisesRegex(ToolError,'definition changed'):
            call(dict(tools['read_note'],signature='changed'))
        call(tools['read_note'])
        self.assertEqual(server.initializations,2)
        self.assertEqual(calls,['find_notes','read_note'])

    def test_local_fixed_command_and_isolation(self):
        config = validate_config(LOCAL)
        tool, = discover(config)['tools']
        with patch.dict(os.environ, {'EMCP_GOOGLE_CLIENT_SECRET':'do-not-leak'}):
            self.assertEqual(run(config, tool, {'text':'✓'})['data'], [{'text':'✓'}, None])
        for value in [{'text':'a','command':'b'}, {}, {'text':1}]:
            with self.assertRaises(ToolError):
                run(config, tool, value)
        with self.assertRaisesRegex(ToolError, 'timed out'):
            run(dict(config, args=['-c','import time; time.sleep(60)'], timeout=1), tool, {'text':'a'})
        with self.assertRaisesRegex(ToolError, 'credential'):
            run(dict(config, env={'EMCP_GOOGLE_CLIENT_SECRET':'secret-marker'}), tool, {'text':'a'})

    def test_reject_ambiguous_config(self):
        for spec in [{'kind':'stdio','command':'node'}, {**LOCAL,'shell':True},
                     {**LOCAL,'env':{'SECRET':42}}, {**LOCAL,'input_schema':{'type':'number'}},
                     {'kind':'http','url':'https://host','token':'emcp_abc'},
                     {'kind':'http','url':'http://elsewhere.test'},
                     {'kind':'http','url':'https://name@host/'},
                     {'kind':'http','url':'https://example.test/path?secret=123'}]:
            with self.subTest(kind=spec['kind']), self.assertRaises(ValueError):
                validate_config(spec)

    def test_real_stdio_discovery_dispatch_and_changed_definition(self):
        config = validate_config(dict(kind='stdio', command=sys.executable, args=['-I','-c',STDIO]))
        tool, = discover(config)['tools']
        self.assertEqual(run(config, tool, {'value':'ready'})['text'], 'ready')
        config['args'][-1] = STDIO.replace('Sample', 'Different')
        with self.assertRaisesRegex(ToolError, 'definition changed'):
            run(config, tool, {'value':'private'})

    def test_http_discovery_and_dispatch(self):
        calls = []
        def respond(name, args):
            calls.append((name,args))
            return False, {'text':'done'}
        server = FakeGoogleMCPServer(respond)
        self.addCleanup(server.close)
        config = validate_config(dict(kind='http',url=server.url,token='sample-credential'))
        tools = discover(config)['tools']
        self.assertFalse(calls)
        tool = next(t for t in tools if t['name']=='find_notes')
        self.assertEqual(json.loads(run(config,tool,{'q':'checkout'})['text']), {'text':'done'})
        self.assertEqual(calls,[('find_notes',{'q':'checkout'})])
        self.assertEqual(set(server.seen_auth), {'Bearer sample-credential'})
