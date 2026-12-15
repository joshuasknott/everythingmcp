"""Separate deterministic loopback model endpoints for each client and ACP agent.

The four scripts exchange no state. They must obtain task IDs, browser results
and one-time case references through the CLI's normal tool-result messages.
"""
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
import json
import re
import secrets
import threading

from agent_vendor_check import CODEX_MODEL, Gateway
from check_conversation import Model

PREFIX = 'mcp__hitch__'
TOOL = 'test_checkout'
FIRST = 'Ask Claude Code through Hitch to check the saved-card flow in the test shop.'
SECOND = 'Ask Codex through Hitch to try a new card in the same test shop.'
AGAIN = 'Check that I can still see my work connections and the original checkout result.'
MARKER = 'Disposable checkout case '


def complete(task):
    for _ in range(8):
        report = yield 'task_status', dict(id=task['id'], wait_seconds=12)
        if report['state'] not in ('queued', 'running'):
            assert report['state'] == 'completed', (report['state'], report.get('error'))
            return report
    raise TimeoutError('Delegation timed out')


def browser_answer(case, proof):
    return f"Case {case}. {proof['browser']} received HTTP {proof['http_status']}. {proof['result']}."


def app(codex):
    peer = 'Claude Code' if codex else 'Codex'
    catalog = yield 'discover', {}
    profile, = catalog['agents']
    tool, = catalog['tools']
    assert profile['label'] == peer and profile['kind'] == 'acp'
    assert tool['name'] == TOOL and profile['tools'] == [tool['id']]
    if codex:
        assert sorted(a['provider'] for a in catalog['accounts']) == ['github', 'gmail']
        reports = yield 'search', dict(query='checkout')
        assert {r['native_id'] for r in reports['items']} == {'shop/web#418', 'report-7'}
    else:
        assert catalog['accounts'] == []
        assert (yield 'accounts', {}) == []
        assert not (yield 'list_tasks', {})

    case = secrets.token_hex(8)
    prompt = MARKER + case + '. Use the checkout browser with ' + ('a saved card.' if codex else 'a new card.')
    task = yield 'start_agent', dict(agent_id=profile['id'], prompt=prompt, tools=[tool['id']])
    done = yield from complete(task)
    assert done['model'] == profile['model'] and done['target'] == profile['id']
    child, = done['tool_calls']
    assert child['state'] == 'completed' and child['target'] == tool['id'] and child['parent'] == task['id']
    output = (yield from complete(child))['result']
    proof = output.get('data') or json.loads(output['text'])
    assert proof['saved_card'] == codex and proof['http_status'] == (409 if codex else 201)
    text = done['result']['text'].strip()
    assert text == browser_answer(case, proof)
    yield f"{peer} ({done['model']}) used {tool['name']}. {text}"

    if codex:
        refreshed = yield 'discover', {}
        assert refreshed == catalog
        previous = yield 'task_status', dict(id=done['id'])
        assert previous['result'] == done['result']
        yield f"Both work accounts are still connected. Claude Code's original result is available. {text}"


def agent(codex, case):
    payload = yield TOOL, dict(saved_card=not codex)
    proof = payload.get('data', payload)
    assert proof['saved_card'] == (not codex) and proof['browser'] == 'Chromium'
    yield browser_answer(case, proof)


def read_block(block):
    content = block['content']
    if isinstance(content, list):
        content = content[0]['text']
    return json.loads(content)


class Plan:
    def __init__(self, *, codex, client):
        self.codex, self.client = codex, client
        self.calls, self.outputs, self.answers = [], [], []
        self.script = app(codex) if client else None
        self.pending, self.reviewed = None, False

    def decide(self, messages, payload):
        context = json.dumps(messages)
        for private in ('emcp_', 'hbridge_', 'private-dev', 'personal@example.test', 'excluded_admin'):
            assert private not in context, 'Unexpected private material in a model request'
        if not (self.codex and self.client):
            assert 'help@shop.example.test' not in context and 'work-dev' not in context
        if self.client:
            prompt = (AGAIN if self.answers else FIRST) if self.codex else SECOND
            assert prompt in context
        elif self.script is None:
            match = re.search(MARKER + r'([0-9a-f]{16})\.', context)
            assert match, 'Agent did not receive its case reference'
            self.script = agent(self.codex, match[1])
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

    def review(self, messages):
        # The Codex ACP adapter can request an independent structured review.
        # Only match the exact pending action on the disposable checkout.
        expected = dict(server='hitch', tool='mcp_tool_call', tool_name=TOOL, arguments={'saved_card': False})
        actions = []
        for block in messages[-1]['content']:
            try:
                action = json.loads(block.get('text', ''))
            except ValueError:
                continue
            if isinstance(action, dict) and 'tool' in action:
                actions.append(action)
        if (not self.codex or self.client or self.reviewed or not self.pending or actions != [expected]
                or self.calls != [(TOOL, expected['arguments'])]):
            return json.dumps({'outcome': 'deny', 'rationale': 'Unknown fixture action.'})
        self.reviewed = True
        return json.dumps(dict(outcome='allow', risk_level='low', user_authorization='high',
                               rationale='One synthetic new-card test against the isolated loopback fixture.'))

    def responses(self, body):
        messages = body['input']
        fmt = body.get('text', {}).get('format', {})
        if fmt.get('type') == 'json_schema':
            fields = fmt['schema']['properties']
            if set(fields) == {'title'}:
                return json.dumps(dict(title='Disposable checkout check'))
            assert 'outcome' in fields
            return self.review(messages)
        assert body['model'] == CODEX_MODEL and body['stream']
        result = None
        if self.pending:
            out, = (x for x in messages if x.get('call_id') == self.pending
                    and x['type'] == 'custom_tool_call_output')
            raw = json.loads(out['output'][-1]['text'])
            assert not raw.get('isError'), self.calls[-1][0]
            result = read_block(raw)
        step = self.decide(messages, result)
        if isinstance(step, str):
            return step
        name, args = step
        return dict(id=f'ctc_{len(self.calls)}', type='custom_tool_call', name='exec', namespace='functions',
                    call_id=self.pending, status='completed',
                    input=f'text(await tools.{PREFIX}{name}({json.dumps(args)}))')

    def messages(self, body):
        messages = body['messages']
        targets = {t['name'][len(PREFIX):] for t in body.get('tools', []) if t.get('name', '').startswith(PREFIX)}
        if not targets or (SECOND if self.client else MARKER) not in json.dumps(messages):
            return dict(type='text', text='Auxiliary fixture response')
        if self.client:
            assert 'search' not in targets and 'read' not in targets
        else:
            assert targets == {TOOL}
        result = None
        if self.pending:
            block, = (b for m in messages if isinstance(m.get('content'), list) for b in m['content']
                      if b['type'] == 'tool_result' and b.get('tool_use_id') == self.pending)
            assert not block.get('is_error'), self.calls[-1][0]
            result = read_block(block)
        step = self.decide(messages, result)
        if isinstance(step, str):
            return dict(type='text', text=step)
        name, args = step
        assert name in targets, 'Tool missing from the Claude session'
        return dict(type='tool_use', id=self.pending, name=PREFIX + name, input=args)


class Fixture(Gateway):
    def do_POST(self):
        if (self.headers.get('Authorization') != 'Bearer ' + self.server.key
                and self.headers.get('x-api-key') != self.server.key):
            return self.send_error(403)
        try:
            super().do_POST()
        except Exception as error:
            if not self.server.failure:
                self.server.failure = error
            self.send_error(400)

    def codex(self, body):
        assert self.server.plan.codex
        Model.respond(self, body, self.server.plan.responses(body))

    def claude(self, body):
        assert not self.server.plan.codex
        block = self.server.plan.messages(body)
        using = block['type'] == 'tool_use'
        self.server.count += 1
        message = dict(id=f'msg_{self.server.count}', model=body['model'], type='message', role='assistant',
                       content=[], stop_reason=None, stop_sequence=None, usage=dict(input_tokens=9, output_tokens=0))
        reason = 'tool_use' if using else 'end_turn'
        if not body.get('stream'):
            return self.reply(json.dumps(dict(message, content=[block], stop_reason=reason)))
        start = dict(block, input={}) if using else dict(block, text='')
        delta = (dict(type='input_json_delta', partial_json=json.dumps(block['input'])) if using
                 else dict(type='text_delta', text=block['text']))
        self.stream(
            dict(type='message_start', message=message),
            dict(type='content_block_start', index=0, content_block=start),
            dict(type='content_block_delta', index=0, delta=delta),
            dict(type='content_block_stop', index=0),
            dict(type='message_delta', delta=dict(stop_reason=reason, stop_sequence=None), usage=dict(output_tokens=5)),
            dict(type='message_stop'),
        )


@contextmanager
def gateway(*, codex, client):
    with ThreadingHTTPServer(('127.0.0.1', 0), Fixture) as server:
        server.count, server.failure, server.plan = 0, None, Plan(codex=codex, client=client)
        server.url = f'http://127.0.0.1:{server.server_port}'
        server.key = secrets.token_urlsafe(24)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join(3)
            if server.failure:
                raise server.failure
