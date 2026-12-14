import json
import os
import sys
import threading
import unittest
from unittest.mock import patch

from everythingmcp.tool_sources import ToolError, discover, invoke, validate_config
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
