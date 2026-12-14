"""Optional Codex and Claude ACP transport check with scripted loopback model responses."""
import argparse
import asyncio
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import shutil
import sys
import tempfile
import threading
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
from everythingmcp.store import Store
from http_fixture import LiveServer

TOOL = 'mcp__hitch__check_checkout'
FINDING = 'Codex found the synthetic checkout tool.'
REPRODUCTION = 'HTTP 502 on checkout at https://checkout.example.test'
CODEX_MODEL = 'gpt-6-luna'


class Gateway(BaseHTTPRequestHandler):
    """Return predetermined events. Neither CLI receives live inference credentials."""
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def handle(self):
        try:
            super().handle()
        except (ConnectionResetError, BrokenPipeError):
            pass

    def reply(self, data, kind='application/json'):
        raw = data.encode()
        self.send_response(200)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Connection', 'close')
        self.end_headers()
        self.wfile.write(raw)

    def stream(self, *events):
        data = ''.join("event: " + e['type'] + "\ndata: " + json.dumps(e) + "\n\n" for e in events)
        self.reply(data, 'text/event-stream')

    def do_GET(self):
        # Only the HTTP/SSE fallback is implemented by this fixture.
        self.send_error(426 if urlsplit(self.path).path == '/v1/responses' else 404)

    def do_POST(self):
        path = urlsplit(self.path).path
        if path == '/v1/messages/count_tokens':
            return self.reply('{"input_tokens":9}')
        size = int(self.headers.get('Content-Length', '0'))
        if not 0 < size <= 2_000_000:
            return self.send_error(400)
        body = json.loads(self.rfile.read(size))
        if path == '/v1/messages':
            return self.claude(body)
        if path == '/v1/responses':
            return self.codex(body)
        self.send_error(404)

    def claude(self, body):
        messages = body.get('messages', [])
        main = FINDING in json.dumps(messages) and TOOL in {t.get('name') for t in body.get('tools', [])}
        if main:
            self.server.handoff = True
        results = [block for message in messages if isinstance(message.get('content'), list)
                   for block in message['content'] if block.get('type') == 'tool_result'
                   and block.get('tool_use_id') == 'tool_hitch' and not block.get('is_error')]
        if main and REPRODUCTION in json.dumps(results):
            self.server.reproduction = True
        if main and not self.server.called:
            self.server.called = True
            block = dict(type='tool_use', id='tool_hitch', name=TOOL, input={})
            delta = dict(type='input_json_delta', partial_json='{"site":"https://checkout.example.test"}')
            reason = 'tool_use'
        else:
            block, reason = dict(type='text', text=''), 'end_turn'
            delta = dict(type='text_delta', text=REPRODUCTION if self.server.reproduction else 'Synthetic reply')
        message = dict(id='msg_hitch', model=body['model'], type='message', role='assistant', content=[],
                       stop_reason=None, stop_sequence=None, usage=dict(input_tokens=9, output_tokens=0))
        if not body.get('stream'):
            return self.reply(json.dumps(dict(message, stop_reason='end_turn',
                                              content=[dict(type='text', text='Synthetic reply')])))
        self.stream(
            dict(type='message_start', message=message),
            dict(type='content_block_start', index=0, content_block=block),
            dict(type='content_block_delta', index=0, delta=delta),
            dict(type='content_block_stop', index=0),
            dict(type='message_delta', delta=dict(stop_reason=reason, stop_sequence=None), usage=dict(output_tokens=5)),
            dict(type='message_stop'),
        )

    def codex(self, body):
        # The pinned Codex CLI exposes its deferred tool directory through code mode.
        # Query names only. The delegated tool call is performed by Claude Code below.
        outputs = [item for item in body['input'] if item.get('type') == 'custom_tool_call_output'
                   and item.get('call_id') == 'call_hitch']
        if any(block.get('text') == json.dumps([TOOL]) for item in outputs for block in item['output']):
            self.server.discovered = True
        response = dict(id='resp_hitch', object='response', model=body['model'], status='in_progress', output=[])
        if body['model'] == CODEX_MODEL and not self.server.listed:
            self.server.listed = True
            item = dict(id='ctc_hitch', type='custom_tool_call', name='exec', namespace='functions',
                        call_id='call_hitch', status='completed',
                        input=f'text(ALL_TOOLS.filter(t => t.name === "{TOOL}").map(t => t.name))')
            start = dict(item, status='in_progress', input='')
            delta = dict(type='response.custom_tool_call_input.delta', item_id=item['id'], delta=item['input'])
        else:
            text = FINDING if self.server.discovered else 'Synthetic reply'
            part = dict(type='output_text', text=text, annotations=[])
            item = dict(id='msg_hitch', type='message', role='assistant', status='completed', content=[part])
            start = dict(item, status='in_progress', content=[])
            delta = dict(type='response.output_text.delta', item_id=item['id'], content_index=0, delta=text)
        final = dict(response, status='completed', output=[item],
                     usage=dict(input_tokens=9, output_tokens=5, total_tokens=14))
        self.stream(
            dict(type='response.created', sequence_number=0, response=response),
            dict(type='response.output_item.added', sequence_number=1, output_index=0, item=start),
            dict(delta, sequence_number=2, output_index=0),
            dict(type='response.output_item.done', sequence_number=3, output_index=0, item=item),
            dict(type='response.completed', sequence_number=4, response=final),
        )


def setup(base, owner, gateway, tmp, args):
    gateway.listed = gateway.discovered = gateway.handoff = gateway.called = gateway.reproduction = False
    url = f'http://127.0.0.1:{gateway.server_port}'
    headers = {'Authorization': 'Bearer ' + owner, 'Origin': base}
    with httpx.Client(base_url=base, headers=headers, trust_env=False, timeout=45) as client:
        def post(operation, **data):
            r = client.post('/api/owner/' + operation, json=dict(data, confirm=True))
            r.raise_for_status()
            return r.json()

        source = post('add_source', label='Synthetic site', config={
            'kind': 'stdio', 'command': sys.executable,
            'args': ['-I', str(ROOT / 'tests/fixtures/agent_tool.py')], 'env': {'TEST_RUN_ID': 'bridge-test'},
        })
        tool = source['tools'][0]['id']
        agents = {}
        for name in ('codex-acp', 'claude-agent-acp'):
            home = tmp / name
            home.mkdir()
            env = dict(NO_BROWSER='1', DISABLE_ERROR_REPORTING='1', GIT_ALLOW_PROTOCOL='file',
                       HTTP_PROXY='http://127.0.0.1:1', HTTPS_PROXY='http://127.0.0.1:1',
                       NO_PROXY='127.0.0.1,localhost')
            if name == 'codex-acp':
                config = home / '.codex'
                config.mkdir()
                (config / 'config.toml').write_text(
                    f'openai_base_url="{url}/v1"\ncli_auth_credentials_store="file"\n'
                    'sandbox_mode="read-only"\n[analytics]\nenabled=false\n', encoding='utf-8')
                env.update(CODEX_PATH=str(args.codex), CODEX_HOME=str(config), OPENAI_BASE_URL=url + '/v1',
                           CODEX_API_KEY='synthetic-codex')
                auth, model = 'api-key', CODEX_MODEL
            else:
                config = home / '.claude'
                config.mkdir()
                (config / 'settings.json').write_text(json.dumps({
                    'permissions': {'defaultMode': 'default', 'allow': [TOOL]}}), encoding='utf-8')
                env.update(CLAUDE_CODE_EXECUTABLE=str(args.claude), CLAUDE_CONFIG_DIR=str(config),
                           ENABLE_TOOL_SEARCH='false', ANTHROPIC_API_KEY='synthetic-claude', ANTHROPIC_BASE_URL=url)
                auth, model = '', 'sonnet'
            js = args.node_modules / '@agentclientprotocol' / name / 'dist' / 'index.js'
            profile = dict(kind='acp', command=shutil.which('node'), args=[str(js)], env=env, home=str(home),
                           timeout=60, auth_method=auth, model=model)
            agents[name] = post('add_agent', label=name, profile=profile)['id']
        grant = post('grant', name='SDK verification', accounts=[], permissions=[], duration=300, access={
            'agents': {id: 'allow' for id in agents.values()}, 'tools': {tool: 'allow'},
            'agent_tools': {id: [tool] for id in agents.values()},
        })
        return grant['token']


async def exercise(base, token):
    headers = {'Authorization': 'Bearer ' + token}
    async with httpx.AsyncClient(headers=headers, trust_env=False, timeout=30) as client:
        async with streamable_http_client(base + '/mcp', http_client=client) as (rd, wr, _):
            async with ClientSession(rd, wr) as session:
                await session.initialize()

                async def call(name, **args):
                    response = await session.call_tool(name, args)
                    if response.isError:
                        raise RuntimeError(f'{name} failed')
                    return json.loads(response.content[0].text)

                catalog = await call('discover')
                agents = {a['label']: a['id'] for a in catalog['agents']}
                tool = catalog['tools'][0]['id']

                async def delegate(agent, prompt, **options):
                    task = await call('start_agent', agent_id=agents[agent], prompt=prompt, tools=[tool], **options)
                    while task['state'] in ('running', 'queued'):
                        task = await call('task_status', id=task['id'], wait_seconds=10)
                    if task['state'] != 'completed':
                        raise RuntimeError(f"{agent} ended in {task['state']}: " + task.get('error', ''))
                    return task

                first = await delegate('codex-acp', 'Check whether the synthetic checkout tool is available.')
                if FINDING not in first['result']['text'] or first['model'] != CODEX_MODEL:
                    raise RuntimeError('Codex did not discover the shared tool')
                print('Real Codex ACP discovered the scoped tool via a scripted Responses gateway.')
                second = await delegate('claude-agent-acp', 'Run the synthetic checkout test.', from_tasks=[first['id']])
                if (REPRODUCTION not in second['result']['text'] or second['model'] != 'sonnet'
                        or [t['state'] for t in second.get('tool_calls', [])] != ['completed']):
                    raise RuntimeError('Missing handoff or completed child tool result')
                print('Real Claude ACP received the handoff and ran the tool via a scripted Messages gateway.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('node-modules', 'codex', 'claude'):
        parser.add_argument('--' + key, type=lambda path: Path(path).resolve(strict=True), required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as home, ThreadingHTTPServer(('127.0.0.1', 0), Gateway) as gateway:
        worker = threading.Thread(target=gateway.serve_forever, daemon=True)
        worker.start()
        try:
            store = Store(str(Path(home) / 'isolated.sqlite'), Fernet.generate_key())
            owner = secrets.token_urlsafe(32)
            with closing(LiveServer(store, owner)) as broker:
                token = setup(broker.base, owner, gateway, Path(home), args)
                asyncio.run(exercise(broker.base, token))
            if not all([gateway.discovered, gateway.handoff, gateway.reproduction]):
                raise RuntimeError('Missing local model evidence')
            print('MCP client received both results. All prompts and responses were synthetic.')
        finally:
            gateway.shutdown()
            worker.join(3)


if __name__ == '__main__':
    main()
