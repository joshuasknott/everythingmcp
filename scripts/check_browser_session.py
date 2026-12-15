"""Prove that delegated browser tools share a page only within one ACP task.

Requires the project dependencies and Playwright Chromium. Uses a temporary
Hitch installation, two scripted ACP profiles, one FastMCP stdio registration,
and a real headless browser on a disposable local shop. All decisions are
scripted with synthetic owner credentials.
"""
import asyncio
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import time

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
from checkout_lab import FIXTURES, Lab, poll, sdk


STEPS = ('navigate', 'set_input', 'click')


def setup(lab, chromium):
    config = dict(kind='stdio', command=sys.executable, timeout=45, env={'EMCP_TEST_CHROMIUM': chromium},
                  args=['-I', str(FIXTURES / 'session_browser.py'), '--site', lab.site, '--markers', str(lab.root)])
    source = lab.owner('add_source', label='Checkout session', config=config, confirm=True)
    tools = {t['name']: t['id'] for t in source['tools']}
    assert set(tools) == set(STEPS)
    agents = {}
    for label, saved in [('Saved card', True), ('New card', False)]:
        sequence = [['navigate', {}], ['set_input', {'saved_card': saved}], ['click', {}]]
        args = ['-I', str(FIXTURES / 'agent_acp.py'), '--name', label, '--tool-sequence', json.dumps(sequence)]
        profile = dict(kind='acp', command=sys.executable, args=args, model='fixture-fast', timeout=120)
        agents[saved] = lab.owner('add_agent', label=label, profile=profile, confirm=True)['id']
    access = dict(agents={a: 'allow' for a in agents.values()},
                  agent_tools={a: list(tools.values()) for a in agents.values()},
                  tools={t: 'allow' if name == 'navigate' else 'ask' for name, t in tools.items()})
    grant = lab.owner('grant', name='Session test', accounts=[], permissions=[], access=access, duration=600)
    return agents, tools, grant['token']


async def wait_for_review(call, lab, parent, tool, arguments):
    deadline = time.monotonic() + 55
    while time.monotonic() < deadline:
        task = await call('task_status', id=parent, wait_seconds=2)
        assert task['state'] in ('running', 'queued'), ('Unexpected agent state', task['state'], task.get('error'))
        children = task.get('tool_calls', [])
        if children and children[-1]['state'] == 'awaiting_approval':
            child = children[-1]
            assert all(c['state'] == 'completed' for c in children[:-1])
            assert task['approval_url'] == lab.base + '/#activity'
            assert child['target'] == tool and child['parent'] == parent
            snapshot = await asyncio.to_thread(lab.owner, 'snapshot')
            pending = next(t for t in snapshot['hitch']['tasks'] if t['id'] == child['id'])
            assert pending['arguments'] == arguments and pending['parent'] == parent
            return child['id'], children
    raise TimeoutError('The delegated call did not reach owner review')


async def result(call, child):
    status = await call('task_status', id=child['id'])
    assert status['state'] == 'completed' and status['parent'] == child['parent']
    value = status['result']
    return value.get('data') or json.loads(value['text'])


def marker(lab, page):
    return lab.root / (page['document'] + '.closed')


async def check_teardown(lab, page):
    end = time.monotonic() + 8
    path = marker(lab, page)
    while time.monotonic() < end:
        if path.is_file() and path.read_text(encoding='ascii') == str(page['server']):
            return
        await asyncio.sleep(.1)
    raise AssertionError('Browser failed to shut down')


async def run(lab, call, agents, tools):
    catalog = await call('discover')
    assert {a['id'] for a in catalog['agents']} == set(agents.values()) and not catalog['accounts']
    assert {t['id'] for t in catalog['tools']} == set(tools.values())
    assert len({t['source_id'] for t in catalog['tools']}) == 1
    approvals = set()

    async def start(saved):
        task = await call('start_agent', agent_id=agents[saved], prompt='Try checkout.', tools=list(tools.values()))
        return task['id']

    async def approve(child):
        assert child not in approvals
        assert (await asyncio.to_thread(lab.owner, 'task_decision', id=child, decision='approve'))['state'] == 'queued'
        approvals.add(child)

    async def opened(parent, saved):
        child, steps = await wait_for_review(call, lab, parent, tools['set_input'], {'saved_card': saved})
        assert len(steps) == 2 and steps[0]['target'] == tools['navigate']
        initial = await result(call, steps[0])
        assert initial['document'] and not initial['saved_card']
        assert not marker(lab, initial).exists(), 'Browser already closed before set_input'
        return initial, child

    # Both agents have an open page while neither has permission to set its input.
    parents = {saved: await start(saved) for saved in agents}
    pages, inputs, clicks = {}, {}, {}
    for saved, parent in parents.items():
        pages[saved], inputs[saved] = await opened(parent, saved)
    assert len({p['document'] for p in pages.values()}) == len({p['server'] for p in pages.values()}) == 2
    assert not lab.orders
    print('One registered source opened two independent browser pages. Both input requests are waiting.')

    for saved, parent in parents.items():
        await approve(inputs[saved])
        clicks[saved], children = await wait_for_review(call, lab, parent, tools['click'], {})
        assert len(children) == 3 and children[1]['id'] == inputs[saved]
        assert await result(call, children[1]) == dict(pages[saved], saved_card=saved)
        assert not marker(lab, pages[saved]).exists() and not lab.orders
    assert len({*inputs.values(), *clicks.values()}) == 4
    print('Both input approvals preserved the original documents. Neither approval authorized a click.')

    agent_pids = set()
    for saved, status, text in [(True, 409, 'Payment session expired'), (False, 201, 'Order placed')]:
        await approve(clicks[saved])
        done = await poll(call, {'id': parents[saved]})
        assert [step['target'] for step in done['tool_calls']] == [tools[name] for name in STEPS]
        clicked = await result(call, done['tool_calls'][-1])
        assert clicked == dict(pages[saved], saved_card=saved, http_status=status, result=text)
        answer = done['result']['text']
        agent_pids.add(re.search(r'PID (\d+)', answer)[1])
        assert pages[not saved]['document'] not in answer and text in answer
        outputs = json.loads(answer.splitlines()[-1])
        assert [name for name, _ in outputs] == list(STEPS)
        for (_, output), step in zip(outputs, done['tool_calls'], strict=True):
            assert output.get('data', output) == await result(call, step)
        await check_teardown(lab, pages[saved])
        if saved:
            assert lab.orders == [True] and not marker(lab, pages[False]).exists()
            assert (await call('task_status', id=clicks[False]))['state'] == 'awaiting_approval'
        print(f"Browser server {clicked['server']} returned HTTP {status}, {text}. Chromium closed.")
    assert len(agent_pids) == 2 and lab.orders == [True, False] and len(approvals) == 4

    # Reusing a profile must create a new page. Cancelling it while the child
    # waits for approval must also close the browser without placing an order.
    again = await start(True)
    fresh, pending = await opened(again, True)
    assert fresh['document'] not in {page['document'] for page in pages.values()}
    assert (await call('cancel_task', id=again))['state'] == 'cancelled'
    assert (await call('task_status', id=pending))['state'] == 'cancelled'
    await check_teardown(lab, fresh)
    assert lab.orders == [True, False]
    print('A later turn opened a fresh page and cancellation closed it.')

    # A pending owner decision blocks the agent's HTTP bridge. Shutdown must
    # release it before the HTTP server drains requests and releases the DB.
    interrupted = await start(False)
    active, pending = await opened(interrupted, False)
    assert active['document'] not in {fresh['document'], *(p['document'] for p in pages.values())}
    await asyncio.to_thread(lab.restart)
    await check_teardown(lab, active)
    assert (await call('task_status', id=interrupted))['state'] == 'interrupted'
    assert (await call('task_status', id=pending))['state'] == 'cancelled'
    assert not any(t['state'] in ('running', 'queued', 'awaiting_approval') for t in await call('list_tasks'))
    assert lab.orders == [True, False]
    print('PASS. Four separate approvals. Restart closed the active browser, cancelled the pending call '
          'and reported the interruption to the same client. No order was replayed.')


async def main():
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    async with async_playwright() as pw:
        chromium = os.getenv('EMCP_TEST_CHROMIUM') or pw.chromium.executable_path
    with TemporaryDirectory() as tmp, Lab(Path(tmp)) as lab:
        agents, tools, token = await asyncio.to_thread(setup, lab, chromium)
        async with sdk(lab.base, token) as call:
            await run(lab, call, agents, tools)


if __name__ == '__main__':
    asyncio.run(main())
