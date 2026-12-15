"""Synthetic ACP v1 agent for isolated tests. No model, vendor login or network setup."""
import argparse
from contextlib import asynccontextmanager
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sys
import threading

sys.stdin.reconfigure(encoding='utf-8')
sys.stdout.reconfigure(encoding='utf-8')


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--name', default='Test agent')
parser.add_argument('--model', action='append')
parser.add_argument('--tool')
parser.add_argument('--mcp-http', action='store_true', help='Advertise and require ACP MCP over HTTP')
parser.add_argument('--tool-sequence', type=json.loads, help='Ordered [name, arguments] pairs on one bridge')
parser.add_argument('--arguments', default='{}')
parser.add_argument('--answer', default='Checked the report.')
parser.add_argument('--prompt-digest', action='store_true', help='Return a hash instead of echoing the prompt')
parser.add_argument('--wait', type=float, default=0)
parser.add_argument('--log', type=Path)
parser.add_argument('--mode', choices=['normal', 'permission', 'legacy', 'no-models', 'empty-options', 'refuse', 'auth',
                                       'malformed', 'crash', 'wrong-session', 'error', 'stall'],
                    default='normal')
args = parser.parse_args()
models = args.model or ['fixture-fast', 'fixture-deep']
model = models[0]
session = 'test-' + str(os.getpid())
servers = []
authenticated = False
cancelled = threading.Event()
write_lock = threading.Lock()


def log(event):
    if args.log:
        with args.log.open('a', encoding='utf-8') as stream:
            stream.write(f'{os.getpid()} {event}\n')


def send(**body):
    with write_lock:
        print(json.dumps(dict(jsonrpc='2.0', **body)), flush=True)


def update(kind, **data):
    send(method='session/update', params={'sessionId': session, 'update': {'sessionUpdate': kind, **data}})


def config():
    return [{'id': 'preset', 'category': 'model', 'type': 'select', 'name': 'Model',
             'currentValue': model, 'options': [{'group': 'test', 'name': 'Test models',
               'options': [{'name': value, 'value': value} for value in models]}]}]


@asynccontextmanager
async def transport(server):
    if args.mcp_http:
        from mcp.client.streamable_http import streamable_http_client
        import httpx
        assert set(server)=={'type','name','url','headers'} and server['type']=='http'
        assert server['url'].startswith('http://127.0.0.1:') and server['url'].endswith('/bridge/mcp')
        headers={row['name']:row['value'] for row in server['headers']}
        assert set(headers)=={'Authorization'} and headers['Authorization'].startswith('Bearer hbridge_')
        log('mcp_http')
        async with httpx.AsyncClient(headers=headers,trust_env=False,timeout=60) as http:
            async with streamable_http_client(server['url'],http_client=http) as (reader,writer,_):
                yield reader,writer
        return
    from mcp import StdioServerParameters
    from mcp.client.stdio import stdio_client
    params = StdioServerParameters(command=server['command'], args=server['args'],
                                   env={e['name']: e['value'] for e in server['env']})
    async with stdio_client(params) as streams:
        yield streams


async def invoke():
    from mcp import ClientSession
    if len(servers) != 1:
        raise RuntimeError('Expected one scoped MCP bridge')
    async with transport(servers[0]) as (reader, writer):
        async with ClientSession(reader, writer) as client:
            await client.initialize()
            tools = (await client.list_tools()).tools
            if args.tool_sequence:
                outputs = []
                for index, (name, arguments) in enumerate(args.tool_sequence):
                    if name not in {t.name for t in tools}:
                        raise RuntimeError('Tool is not available')
                    call = f'step-{index}'
                    update('tool_call', toolCallId=call, status='in_progress', title=name)
                    result = await client.call_tool(name, arguments)
                    if result.isError:
                        raise RuntimeError('Tool call failed')
                    outputs.append([name, json.loads(result.content[0].text)])
                    update('tool_call_update', toolCallId=call, status='completed')
                return json.dumps(outputs)
            requested = tools[0].name if args.tool == 'first' and len(tools) == 1 else args.tool
            if requested not in {t.name for t in tools}:
                raise RuntimeError('Tool is not available')
            result = await client.call_tool(requested, json.loads(args.arguments))
            if result.isError:
                raise RuntimeError('Tool call failed')
            return '\n'.join(block.text for block in result.content if block.type == 'text')


def answer(ident, text):
    if cancelled.wait(args.wait):
        return
    if args.prompt_digest:
        text = 'Prompt SHA-256 ' + hashlib.sha256(text.encode()).hexdigest()
    message = f'{args.name} ({model}, PID {os.getpid()}) · {args.answer}\n{text}'
    if args.tool and not servers:
        message += '\nNo tool was shared.'
    if args.tool_sequence or (args.tool and servers):
        if not args.tool_sequence:
            update('tool_call', toolCallId='call', status='in_progress', title='Fixture tool')
        try:
            message += '\n' + asyncio.run(invoke())
        except Exception:
            send(id=ident, error={'code': -32603, 'message': 'Test tool unavailable'})
            return
        log('tool_complete')
        if not args.tool_sequence:
            update('tool_call_update', toolCallId='call', status='completed')
    if not cancelled.is_set():
        update('agent_message_chunk', content={'type': 'text', 'text': message[:6]})
        update('agent_message_chunk', content={'type': 'text', 'text': message[6:]})
        send(id=ident, result={'stopReason': 'end_turn'})


for line in sys.stdin:
    request = json.loads(line)
    method, params = request['method'], request['params']
    log(method)
    if method == 'session/cancel':
        assert params['sessionId'] == session
        cancelled.set()
        send(id=prompt_id, result={'stopReason': 'cancelled'})
        continue
    ident = request['id']
    if method == 'initialize':
        assert params['protocolVersion'] == 1
        if args.mode == 'malformed':
            print('not JSON', flush=True)
            break
        if args.mode == 'stall':
            cancelled.wait(120)
        send(id=ident, result={'protocolVersion': 1, 'agentCapabilities': {'mcpCapabilities':{'http':True}} if args.mcp_http else {},
                               'agentInfo': {'name': args.name, 'version': '1.0'},
                               'authMethods': [{'id': 'devin-browser' if args.mode=='empty-options' else 'test-key', 'name': 'Test login'},
                                               {'id': 'terminal', 'type': 'terminal', 'name': 'Interactive'}]})
    elif method == 'authenticate':
        assert params['methodId'] == 'test-key'
        authenticated = True
        send(id=ident, result={})
    elif method == 'session/new':
        assert Path(params['cwd']).is_absolute()
        if args.mode == 'auth' and not authenticated:
            send(id=ident, error={'code': -32000, 'message': 'Private agent information'})
            continue
        servers = params['mcpServers']
        result = {'sessionId': session}
        if args.mode == 'legacy':
            result['models'] = {'currentModelId': model, 'availableModels': [
                {'modelId': m, 'name': m} for m in models]}
        elif args.mode == 'empty-options':
            result['configOptions'] = [{'id':'model', 'category':'model', 'name':'Model',
                                        'type':'select', 'currentValue':'', 'options':[]}]
        elif args.mode != 'no-models':
            result['configOptions'] = config()
        send(id=ident, result=result)
    elif method == 'session/set_config_option':
        assert params['configId'] == 'preset' and params['value'] in models
        if args.mode != 'refuse':
            model = params['value']
        send(id=ident, result={'configOptions': config()})
    elif method == 'session/set_model':
        assert params['modelId'] in models
        model = params['modelId']
        send(id=ident, result={})
    elif method == 'session/prompt':
        assert params['sessionId'] == session
        prompt_id = ident
        if args.mode == 'crash':
            sys.exit(5)
        if args.mode == 'error':
            send(id=ident, error={'code': -32603, 'message': 'Private agent information'})
            continue
        if args.mode == 'wrong-session':
            send(method='session/update', params={'sessionId': session + '-other', 'update': {
                'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': 'Unrelated'}}})
        if args.mode == 'permission':
            send(id=99, method='session/request_permission', params={'sessionId': session,
                 'options': [{'kind': 'allow_once', 'optionId': 'yes', 'name': 'Accept'}],
                 'toolCall': {'toolCallId': 'untrusted', 'title': 'Sensitive information'}})
            assert json.loads(next(sys.stdin))['result']['outcome'] == {'outcome': 'cancelled'}
            send(id=100, method='fs/read_text_file', params={'sessionId': session, 'path': 'sensitive'})
            assert json.loads(next(sys.stdin))['error']['code'] == -32601
            log('denied')
        update('agent_thought_chunk', content={'type': 'text', 'text': 'Private reasoning'})
        text = params['prompt'][0]['text']
        threading.Thread(target=answer, args=(ident, text), daemon=True).start()
    else:
        send(id=ident, error={'code': -32601, 'message': 'Unknown method'})
