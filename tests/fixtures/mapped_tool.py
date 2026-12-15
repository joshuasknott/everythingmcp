"""Disposable JSON-RPC stdio server for read-only mapping integration checks."""
import json
import sys


def tool(name, prop, read_only):
    schema = {'type': 'object', 'properties': {prop: {'type': 'string'}}, 'required': [prop]}
    return {'name': name, 'description': 'Synthetic project fixture.', 'inputSchema': schema,
            'annotations': {'readOnlyHint': read_only, 'destructiveHint': not read_only}}


for line in sys.stdin:
    req = json.loads(line)
    if 'id' not in req:
        continue
    method = req['method']
    if method == 'initialize':
        result = dict(protocolVersion=req['params']['protocolVersion'], capabilities=dict(tools={}),
                      serverInfo=dict(name='fixture', version='1.0'))
    elif method == 'tools/list':
        result = dict(tools=[tool('search', 'q', True), tool('read', 'id', True), tool('post', 'msg', False)])
    elif method == 'tools/call':
        op = req['params']['name']
        args = req['params']['arguments']
        item = dict(id='s-42', title='Failed checkout', body='Test report', ignored='unmapped private text')
        if op == 'search':
            data = {'entries': [item] if args['q'] == 'checkout' else []}
            result = dict(content=[dict(type='text', text=json.dumps(data))])
        elif op == 'read':
            assert args['id'] == 's-42'
            result = dict(content=[], structuredContent=item)
        else:
            raise AssertionError('Unapproved tool')
    else:
        raise AssertionError('Unknown method')
    print(json.dumps(dict(id=req['id'], jsonrpc='2.0', result=result)), flush=True)
