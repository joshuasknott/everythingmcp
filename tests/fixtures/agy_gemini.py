"""Scripted Gemini streaming responses for one loopback Antigravity ACP turn."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import secrets
import threading
from urllib.parse import urlsplit

from cross_apps_models import Plan, complete


MODEL = 'gemini-4-neon'
TOOL = 'test_checkout'
QUESTION = 'Ask Antigravity to reproduce a saved-card checkout failure on the test store.'
FOLLOW_UP = 'I approved the browser check. What did Antigravity find?'
PROMPT = 'Run the saved-card checkout once on the disposable shop using the shared browser.'


def report(proof):
    return f"{proof['browser']} received HTTP {proof['http_status']}. {proof['result']}."


def dialogue(*, denial=False):
    catalog = yield 'discover', {}
    agent, = catalog['agents']
    tool, = catalog['tools']
    assert not catalog['accounts'] and agent['label'] == 'Antigravity'
    assert agent['model'] == MODEL and tool['name'] == TOOL and agent['tools'] == [tool['id']]
    task = yield 'start_agent', dict(agent_id=agent['id'], prompt=PROMPT, tools=[tool['id']])
    for _ in range(8):
        waiting = yield 'task_status', dict(id=task['id'], wait_seconds=8)
        if denial and waiting['state'] == 'failed':
            assert not waiting.get('tool_calls')
            assert any(event['kind'] == 'permission' for event in waiting['progress'])
            yield 'Hitch declined an additional Antigravity permission request.'
            return
        assert waiting['state'] in ('running', 'queued'), (waiting['state'], waiting.get('error'))
        if waiting.get('tool_calls'):
            break
    assert not denial, 'The agent should have asked for native permission before calling the tool'
    child, = waiting['tool_calls']
    assert child['state'] == 'awaiting_approval' and child['parent'] == task['id'] and child['target'] == tool['id']
    yield 'Antigravity needs your approval to run the saved-card check. ' + waiting['approval_url']

    done = yield from complete(task)
    assert done['model'] == MODEL and done['target'] == agent['id'] and done['progress']
    assert done['result']['metadata']['permissions_declined'] == 0
    final, = done['tool_calls']
    assert final['state'] == 'completed' and final['id'] == child['id']
    result = (yield from complete(final))['result']
    proof = result.get('data') or json.loads(result['text'])
    assert done['result']['text'].strip() == report(proof)
    yield f"Antigravity ({MODEL}) used {tool['name']}. {report(proof)}"


class CodexClient(Plan):
    """Reuse the real-client Responses event format from check_cross_apps."""
    def __init__(self):
        super().__init__(codex=True, client=True)
        self.script = dialogue()

    def decide(self, messages, payload):
        context = json.dumps(messages)
        assert (FOLLOW_UP if self.answers else QUESTION) in context
        assert all(answer in context for answer in self.answers)
        assert not any(value in context for value in ('emcp_', 'hbridge_', 'excluded_admin'))
        if self.pending:
            self.outputs.append(payload)
        step = self.script.send(payload)
        if isinstance(step, str):
            self.answers.append(step)
            self.pending = None
        else:
            self.calls.append(step)
            self.pending = f'call_hitch_{len(self.calls)}'
        return step


class Gemini(BaseHTTPRequestHandler):
    # Do not log paths, headers or model request bodies.
    def log_message(self, *args):
        pass

    def do_POST(self):
        if self.headers.get('x-goog-api-key') != self.server.key:
            return self.send_error(403)
        try:
            path = urlsplit(self.path).path
            assert path.startswith('/v1beta/models/') and path.endswith(':streamGenerateContent')
            size = int(self.headers.get('Content-Length', '0'))
            assert 0 < size < 2_000_000
            body = json.loads(self.rfile.read(size))
            part = self.respond(path, body)
            result = dict(candidates=[dict(content=dict(role='model', parts=[part]), index=0, finishReason='STOP')],
                          usageMetadata=dict(promptTokenCount=6, candidatesTokenCount=3, totalTokenCount=9))
            raw = ('data: ' + json.dumps(result) + '\n\n').encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        except Exception as error:
            self.server.failure = self.server.failure or error
            self.send_error(400)

    def respond(self, path, body):
        encoded = json.dumps(body)
        for private in ('hbridge_', 'emcp_', 'excluded_admin', 'personal@example.test', 'private-dev', self.server.key):
            assert private not in encoded
        if not body.get('tools'):
            self.server.auxiliary += 1
            return dict(text='Saved card checkout')
        assert path == f'/v1beta/models/{MODEL}:streamGenerateContent'
        assert self.server.prompt in json.dumps(body['contents'])
        functions = [f['name'] for group in body['tools'] for f in group.get('functionDeclarations', [])]
        assert 'call_mcp_tool' in functions and TOOL in json.dumps(body['systemInstruction'])
        outputs = [part['functionResponse'] for turn in body['contents'] for part in turn['parts']
                   if 'functionResponse' in part]
        if not self.server.called:
            assert not outputs
            self.server.contents = body['contents']
            self.server.called = True
            return dict(functionCall=dict(name='call_mcp_tool',
                        args=dict(ServerName='hitch', ToolName=TOOL, Arguments={'saved_card': True})))
        response, = outputs
        assert self.server.proof is None and response['name'] == 'call_mcp_tool'
        value = json.loads(response['response']['output'])
        proof = value.get('data', value)
        assert proof['saved_card'] and proof['http_status'] == 409 and proof['browser'] == 'Chromium'
        assert proof['result'] == 'Payment session expired'
        self.server.proof = proof
        return dict(text=report(proof))


@contextmanager
def gemini(prompt=PROMPT):
    with ThreadingHTTPServer(('127.0.0.1', 0), Gemini) as server:
        server.url = f'http://127.0.0.1:{server.server_port}'
        server.key = 'invalid-fixture-' + secrets.token_hex(12)
        server.prompt, server.contents = prompt, None
        server.called, server.proof, server.failure, server.auxiliary = False, None, None, 0
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join(3)
            if server.failure:
                raise server.failure
