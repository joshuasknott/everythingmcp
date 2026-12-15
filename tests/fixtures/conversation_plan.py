"""Scripted model for the real Codex conversation test.

The generator only sees the Responses input. Every opaque ID it uses must come
from a tool result in the conversation. No broker, owner or provider API access.
"""
import json
import re

from agent_vendor_check import CODEX_MODEL


PROMPT = (
    'Find reports of checkout failures across my work Gmail and both Outlook inboxes. '
    'Match them to issues in my work GitHub. Show me the relevant excerpts before sharing them. '
    'Ask Devin to investigate the code and Antigravity to reproduce the bug using my browser tool '
    'on the test site. Have Claude compare their findings, then draft a reply from the account '
    'that received each report. Let me review the drafts before sending.'
)
CONFIRM = (
    'Share those four excerpts with Devin and Antigravity. Give Claude their results. '
    'Show me all three drafts here and wait for review.'
)
RECEIPTS = (
    'I reviewed the Gmail and Work Outlook drafts in Hitch. Withdraw the University draft '
    'and tell me what happened to all three.'
)


def completed(task):
    for _ in range(16):
        result = yield 'task_status', dict(id=task['id'], wait_seconds=5)
        if result['state'] not in ('queued', 'running'):
            assert result['state'] == 'completed', (result['label'], result['state'], result.get('error'))
            return result
    raise TimeoutError('An isolated task took too long')


def dialogue():
    catalog = yield 'discover', {}
    mail = {a['id']: a['identity'] for a in catalog['accounts'] if a['provider'] in ('gmail', 'outlook')}
    github, = (a['id'] for a in catalog['accounts'] if a['provider'] == 'github')
    assert len(mail) == 3 and len(catalog['accounts']) == 4
    agents = {a['label'].split()[0]: a['id'] for a in catalog['agents']}
    profile = next(a for a in catalog['agents'] if a['id'] == agents['Antigravity'])
    agy_model = 'fixture-deep' if 'fixture-deep' in profile['models'] else profile['model']
    tool, = catalog['tools']
    assert tool['name'] == 'test_checkout'
    reports = yield 'search', dict(accounts=list(mail), query='checkout')
    issues = yield 'search', dict(accounts=[github], query='checkout')
    assert len(reports['items']) == 3 and len(issues['items']) == 1
    assert {i['native_id'] for i in reports['items']} == {'report-7'}
    assert {i['account_id'] for i in reports['items']} == set(mail)
    issue, = issues['items']
    assert issue['native_id'] == 'shop/web#418' and issue['account_id'] == github
    refs = []
    for row in [*reports['items'], issue]:
        ref = {k: row[k] for k in ('account_id', 'native_id')}
        item = yield 'read', ref
        assert item['account_identity'] == row['account_identity']
        refs.append(dict(ref, excerpt=item['summary']))
    preview = yield 'preview_share', dict(sources=refs)
    assert not preview['shared'] and len(preview['sources']) == 4
    assert not (yield 'list_tasks', {})
    lines = [f"The three saved-card reports match {issue['native_id']}. Here are the excerpts for review."]
    for source, ref in zip(preview['sources'], refs, strict=True):
        assert all(source[k] == v for k, v in ref.items()) and source['url'].startswith('https://')
        lines.append(f"- [{source['account_label']}]({source['url']}) — {source['excerpt']}")
    lines.append('May I share these four excerpts with Devin and Antigravity, then give Claude their findings?')
    yield '\n'.join(lines)

    share = preview['share_id']
    devin = yield 'start_agent', dict(agent_id=agents['Devin'], share_id=share,
                                      prompt='Investigate the code behind the reported checkout issue.')
    agy = yield 'start_agent', dict(agent_id=agents['Antigravity'], share_id=share, model=agy_model,
                                    prompt='Reproduce on the test store.', tools=[tool['id']])
    running = yield 'task_status', dict(id=agy['id'])
    assert running['state'] in ('queued', 'running')
    finding = yield from completed(devin)
    repro = yield from completed(agy)
    assert not finding['tools'] and finding['model'] == 'fixture-fast' and finding['target'] == agents['Devin']
    assert repro['progress'] and repro['model'] == agy_model and repro['target'] == agents['Antigravity']
    for result in (finding, repro):
        assert set(s['account_id'] for s in result['sources']) == {*mail, github}
    child, = repro['tool_calls']
    assert child['target'] == tool['id'] and child['state'] == 'completed'
    tool_result = (yield from completed(child))['result']
    proof = tool_result.get('data') or json.loads(tool_result['text'])
    assert proof['http_status'] == 409 and proof['browser'] == 'Chromium' and proof['saved_card']
    previous = [finding['id'], repro['id']]
    claude = yield 'start_agent', dict(agent_id=agents['Claude'], from_tasks=previous,
                                       prompt='Compare the findings and draft a reply.')
    comparison = yield from completed(claude)
    assert comparison['from_tasks'] == previous and comparison['target'] == agents['Claude']
    assert comparison['model'] == catalog['default_model']
    combined = comparison['result']['text']
    code = finding['result']['text']
    observed = repro['result']['text']
    assert issue['native_id'] in code and proof['result'] in observed
    if agy_model == 'fixture-deep':
        assert all(json.dumps(text, ensure_ascii=False) in combined for text in (code, observed))
        assert len({re.search(r'PID (\d+)', x['result']['text'])[1] for x in (finding, repro, comparison)}) == 3
    else:
        # The installed adapters don't echo prompts or process IDs. The two
        # loopback gateways independently verify their actual request bodies.
        assert issue['native_id'] in combined and str(proof['http_status']) in combined
    draft = combined.split('Draft: ', 1)[1].splitlines()[0]
    cause = code.splitlines()[0].split(' · ', 1)[1]
    cause = cause.replace(issue['native_id'], f"[{issue['native_id']}]({issue['url']})")
    summary = combined.split(' · ', 1)[-1].split('Draft: ', 1)[0].strip()
    lines = [f"Devin ({finding['model']}) — {cause}",
             f"Antigravity ({repro['model']}) ran {tool['name']} in {proof['browser']} and received "
             f"HTTP {proof['http_status']}, {proof['result']}.",
             f"Claude ({comparison['model']}) — {summary}",
             'Three replies are waiting for your review. Nothing has been sent.']
    proposals = {}
    for row in reports['items']:
        account = row['account_id']
        proposal = yield 'propose_action', dict(action='reply', account_id=account, native_id=row['native_id'],
                                               body=draft)
        assert proposal['from_identity'] == mail[account] and proposal['recipient'] == row['sender']
        assert proposal['state'] == 'pending' and proposal['body'] == draft
        proposals[mail[account]] = proposal
        lines.append(f"- From {mail[account]} to {proposal['recipient']} — {proposal['body']}")
    lines.append(f"[Review in Hitch]({proposal['approval_url']})")
    yield '\n'.join(lines)

    states = {'help@shop.example.test': 'sent', 'ops@shop.example.test': 'rejected',
              'store@uni.example.test': 'cancelled'}
    lines = ['Here are the three fixture receipts.']
    for identity, state in states.items():
        p = proposals[identity]
        target = dict(proposal_id=p['proposal_id'])
        if state == 'cancelled':
            cancelled = yield 'cancel_action', target
            assert cancelled['state'] == state
        receipt = yield 'action_status', target
        assert receipt['account_id'] == p['item']['account_id'] and receipt['state'] == state
        lines.append(f"- {identity} to {p['recipient']} — {receipt['state']}")
    yield '\n'.join(lines)


class Plan:
    def __init__(self):
        self.script = dialogue()
        self.calls, self.outputs, self.answers = [], [], []
        self.pending = None

    def next(self, body):
        assert body['model'] == CODEX_MODEL and body['stream']
        items = body['input']
        text = json.dumps(items)
        for forbidden in ('emcp_', 'hbridge_', 'personal@example.test', 'private-dev', 'excluded_admin'):
            assert forbidden not in text, 'Unshared data reached the model'
        assert all(json.dumps(answer) in text for answer in self.answers), 'Prior turn missing from model context'
        prompt = (PROMPT, CONFIRM, RECEIPTS)[len(self.answers)]
        user = [x for x in items if x.get('role') == 'user'][-1]
        assert prompt in json.dumps(user)
        result = None
        if self.pending:
            output, = (x for x in items if x.get('call_id') == self.pending
                       and x['type'] == 'custom_tool_call_output')
            payload = json.loads(output['output'][-1]['text'])
            assert not payload.get('isError'), self.calls[-1][0]
            result = json.loads(payload['content'][0]['text'])
            self.outputs.append(result)
        step = self.script.send(result)
        if isinstance(step, str):
            self.pending = None
            self.answers.append(step)
            return step
        name, args = step
        self.calls.append((name, args))
        self.pending = f'call_{len(self.calls)}'
        return dict(id=f'ctc_{len(self.calls)}', type='custom_tool_call', name='exec', namespace='functions',
                    call_id=self.pending, status='completed',
                    input=f'text(await tools.mcp__hitch__{name}({json.dumps(args)}))')
