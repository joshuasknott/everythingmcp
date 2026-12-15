"""Disposable stdio MCP fixture. Recording is local to each temporary test."""
import json
import os
from pathlib import Path
import sys


trace = Path(sys.argv[1])
setting = Path(sys.argv[2])
uri = 'https://example.org/checkout.md'
for line in sys.stdin:
    request = json.loads(line)
    if 'id' not in request:
        continue
    method = request['method']
    params = request.get('params', {})
    mode = setting.read_text()
    with trace.open('a') as file:
        file.write(method + '\n')
    if method == 'initialize':
        capabilities = dict(resources={}, prompts={})
        if mode != 'content-only':
            capabilities['tools'] = {}
        result = dict(protocolVersion=params['protocolVersion'], capabilities=capabilities,
                      serverInfo=dict(name='test', version='1'))
    elif method == 'tools/list':
        result = dict(tools=[dict(name='ping', inputSchema=dict(type='object'))])
    elif method == 'tools/call':
        assert params['name'] == 'ping'
        result = dict(content=[dict(type='text', text='pong')])
    elif method == 'resources/list':
        resource = dict(name='Checkout log', uri=uri, mimeType='text/markdown', description='Synthetic test')
        if mode == 'changed':
            resource['description'] = 'New source definition'
        if not params.get('cursor'):
            result = dict(resources=[resource], nextCursor='again')
        else:
            second = dict(name='Internal', uri='file:///private/path/sample.txt')
            result = dict(resources=[resource if mode == 'duplicate' else second])
    elif method == 'resources/read':
        if params['uri'] != uri:
            result = dict(contents=[dict(uri=params['uri'], mimeType='image/png', blob='aGk=')])
        else:
            message = {'secret':os.getenv('KEY'), 'large':'X' * 515000}.get(mode, 'Checkout report')
            item = dict(uri=uri, mimeType='text/markdown', text=message, _meta=dict(private='hidden'))
            if mode == 'wrong':
                item.update(uri='file:///private/path/sample.txt')
            result = dict(contents=[item])
    elif method == 'prompts/list':
        result = dict(prompts=[dict(name='Review', description='Review the issue',
            arguments=[dict(name='issue', required=True, description='Issue number')])])
    elif method == 'prompts/get':
        assert params['name'] == 'Review'
        text = 'Review #' + params['arguments']['issue']
        result = dict(messages=[
            dict(role='user', content=dict(type='text', text=text, _meta=dict(private='hidden'))),
            dict(role='assistant', content=dict(type='resource_link', uri=uri, name='Log')),
            dict(role='assistant', content=dict(type='image', data='aGk=', mimeType='image/png'))])
    else:
        raise AssertionError('Method not authorized by the fixture')
    print(json.dumps(dict(id=request['id'], jsonrpc='2.0', result=result)), flush=True)
