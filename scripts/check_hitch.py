"""Exercise Hitch through a real MCP client, with a disposable shop and no provider logins.

Run with --codex for a single actual Codex app-server thread. Default is the
official Python SDK, which is also used for the second independently scoped app.
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import time

import httpx
from playwright.async_api import async_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT),str(ROOT/'tests')]
from checkout_lab import Lab, MAIL, codex, poll, sdk


def note(text):
    print(text, flush=True)


def pid(task):
    return int(re.search(r'PID (\d+)', task['result']['text']).group(1))


async def open_owner(browser, lab, section, *, mobile=False):
    page = await browser.new_page(viewport=dict(width=390,height=844) if mobile else dict(width=1440,height=900))
    await page.goto(lab.base+'/#'+section)
    await page.locator('#ownerToken').fill(lab.server.owner)
    await page.locator('#loadOwner').click()
    await expect(page.locator('#owner-session-chip')).to_contain_text('Owner unlocked')
    assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    return page


async def investigate(lab, call):
    available = await call('tools/list')
    assert {'discover','start_agent','invoke_tool','task_status','propose_action','action_status'} <= available
    connections = await call('discover')
    assert len(connections['accounts']) == 4 and len(connections['agents']) == 4
    assert [t['id'] for t in connections['tools']] == [lab.tool]
    assert 'private-dev' not in json.dumps(connections) and 'personal@example.test' not in json.dumps(connections)
    await call('read',account_id=lab.accounts['personal'],native_id='report-7',denied=True)
    await call('search',accounts=[lab.accounts['private-github']],query='checkout',denied=True)
    await call('invoke_tool',tool_id=lab.excluded,arguments={},denied=True)
    await call('start_agent',agent_id=lab.agents['Claude'],tools=[lab.tool],prompt='Denied',denied=True)
    email = await call('search',accounts=[lab.accounts[i] for i in MAIL],query='checkout')
    issues = await call('search',accounts=[lab.accounts['checkout-github']],query='checkout')
    assert len(email['items']) == 3 and len(issues['items']) == 1
    assert len({x['account_id'] for x in email['items']}) == 3
    assert {x['native_id'] for x in email['items']} == {'report-7'}
    assert set(MAIL+['checkout-github']) == lab.reads
    refs = []
    messages = []
    for row in [*email['items'],*issues['items']]:
        source = {k:row[k] for k in ('account_id','native_id')}
        item = await call('read',**source)
        assert item['account_identity'] == row['account_identity'] and item['url'].startswith('https://')
        if item['kind']=='email':
            messages.append(item)
        refs.append(dict(source,excerpt=item['summary']))
    preview = await call('preview_share',sources=refs)
    assert not preview['shared'] and not await call('list_tasks')
    note('Three reports, same native ID, three distinct receiving accounts. Private accounts denied.')
    for row in preview['sources']:
        note(f"  {row['account_label']} | {row['excerpt']} | {row['url']}")
    note('The test user confirms the excerpts in the client. No agent received them before this step.')

    stopped = await call('start_agent',agent_id=lab.agents['Standby'],prompt='Wait for a decision.')
    first = await call('start_agent',agent_id=lab.agents['Devin'],prompt='Trace the failure in the supplied issue.',
                       share_id=preview['share_id'],request_id='investigate')
    second = await call('start_agent',agent_id=lab.agents['Antigravity'],model='fixture-deep',
                        prompt='Reproduce on the test store.',share_id=preview['share_id'],tools=[lab.tool])
    for _ in range(20):
        progress = await call('task_status',id=second['id'])
        if progress['state']=='running' and progress.get('progress'):
            break
        await asyncio.sleep(.1)
    assert progress['state']=='running' and progress.get('progress'), progress['state']
    assert (await call('cancel_task',id=stopped['id']))['state']=='cancelled'
    note('Progress observed inside the original client. Cancelled Standby while the other agents continued.')
    finding = await poll(call,first)
    repro = await poll(call,second)
    assert pid(finding) != pid(repro)
    assert 'shop/web#418' in finding['result']['text'] and '409' in repro['result']['text']
    assert 'No tool was shared' in finding['result']['text']
    assert {finding['model'],repro['model']} == {'fixture-fast','fixture-deep'}
    child, = repro['tool_calls']
    assert child['target']==lab.tool and child['state']=='completed'
    output = (await call('task_status',id=child['id']))['result']
    tool_result = output.get('data') or json.loads(output['text'])
    assert tool_result['http_status']==409 and tool_result['browser']=='Chromium'
    assert lab.orders == [True]
    note(f"Devin fixture (PID {pid(finding)}, fixture-fast) found #418. Antigravity fixture (PID {pid(repro)}, "
         "fixture-deep) used test_checkout. Chromium received 409, Payment session expired.")
    comparison = await poll(call, await call('start_agent',prompt='Compare both results and draft a response.',
        from_tasks=[first['id'],second['id']]))
    assert comparison['target']==lab.agents['Claude'] and comparison['model']=='fixture-deep'
    assert comparison['from_tasks']==[first['id'],second['id']]
    assert 'Payment session expired' in comparison['result']['text']
    assert 'shop/web#418' in comparison['result']['text']
    note(f"Claude fixture (PID {pid(comparison)}, saved default fixture-deep) received both findings.")
    follow = await poll(call, await call('start_agent',agent_id=lab.agents['Devin'],prompt='Check the workaround.',
                                        from_tasks=[comparison['id']],tools=[lab.tool]))
    assert 'temporary workaround' in follow['result']['text'] and follow['tool_calls'][0]['target']==lab.tool
    assert lab.orders == [True,True]
    note('Follow-up ran in a new ACP process with the same browser registration. No setup window was open.')

    draft = comparison['result']['text'].split('Draft: ',1)[1].splitlines()[0]
    ask = await call('propose_action',action='reply',native_id='report-7',body=draft,denied=True)
    assert 'Ask' in ask
    proposals = []
    for item in messages:
        p = await call('propose_action',action='reply',account_id=item['account_id'],
                       native_id=item['native_id'],body=draft)
        assert p['from_identity']==item['account_identity'] and p['recipient']==item['sender']
        assert (await call('action_status',proposal_id=p['proposal_id']))['state']=='pending'
        proposals.append(p)
        note(f"  Draft from {p['from_identity']} to {p['recipient']}: {p['body']}")
    assert not lab.deliveries
    return proposals, comparison


async def second_client(lab, call, comparison):
    lab.add_small()
    async with sdk(lab.base,lab.small['token']) as limited:
        assert await limited('accounts') == []
        catalog = await limited('discover')
        assert not catalog['accounts'] and not catalog['agents'] and len(catalog['tools'])==1
        assert 'search' not in await limited('tools/list')
        await limited('read',account_id=lab.accounts['checkout-gmail'],native_id='report-7',denied=True)
        await limited('task_status',id=comparison['id'],denied=True)
        await limited('invoke_tool',tool_id=lab.excluded,arguments={},denied=True)
        control = await poll(limited,await limited('invoke_tool',tool_id=lab.tool,arguments=dict(saved_card=False)))
        output = control['result']
        assert (output.get('data') or json.loads(output['text']))['http_status']==201 and lab.orders==[True,True,False]
    lab.owner('revoke',id=lab.small['id'])
    r = httpx.post(lab.base+'/mcp',headers={'Authorization':'Bearer '+lab.small['token']},
                   json=dict(jsonrpc='2.0',method='tools/list',id=1),trust_env=False)
    assert r.status_code==401
    assert len(await call('accounts'))==4
    assert (await call('task_status',id=comparison['id']))['state']=='completed'
    note('Second SDK client used the same tool (new card, HTTP 201), no accounts, no agents and no first-client results.')
    note('Revoked the second client. Its credential returned HTTP 401. First client retained its four accounts and result.')


async def approvals(lab, browser, call, proposals):
    # Exercise the owner-facing UI against the same broker. The local account
    # adapter only records mock deliveries, even when the receipt says "sent".
    page = await open_owner(browser,lab,'activity',mobile=True)
    await expect(page.locator('.proposal-card')).to_have_count(3)
    chosen = proposals[0]
    card = page.locator('.proposal-card').filter(has_text=chosen['from_identity'])
    await expect(card).to_contain_text(chosen['recipient'])
    await card.get_by_role('button',name='Approve reply').click()
    await page.locator('#confirm-dialog').get_by_role('button',name='Confirm approve').click()
    await expect(page.locator('.proposal-card')).to_have_count(2)
    await page.close()
    assert len(lab.deliveries)==1 and lab.accounts[lab.deliveries[0][0]]==chosen['item']['account_id']
    assert (await call('action_status',proposal_id=chosen['proposal_id']))['state']=='sent'
    lab.owner('reject',id=proposals[1]['proposal_id'])
    assert (await call('action_status',proposal_id=proposals[1]['proposal_id']))['state']=='rejected'
    assert (await call('cancel_action',proposal_id=proposals[2]['proposal_id']))['state']=='cancelled'
    assert len(lab.deliveries)==1
    task=await call('start_agent',prompt='Review my customer reply.',review=True)
    assert task['state']=='awaiting_approval'
    assert task['approval_url']==lab.base+'/#activity'
    assert task['id'] in [i['id'] for i in lab.owner('snapshot')['hitch']['tasks'] if i.get('prompt')=='Review my customer reply.']
    page = await open_owner(browser,lab,'activity')
    pending = page.locator('#pending-list [data-task-id="'+task['id']+'"]')
    await pending.get_by_role('button',name='Review task').click()
    await expect(page.locator('#confirm-dialog')).to_contain_text('Review my customer reply.')
    await page.locator('#confirm-dialog-ok').click()
    await expect(pending).to_have_count(0)
    await page.close()
    final = await poll(call,task)
    assert 'Draft:' in final['result']['text']
    note('Mobile owner review approved one simulated reply. The original client received sent, rejected and withdrawn states.')
    note('A separate owner-approved agent request returned its text directly to the same client.')


async def recovery(lab, call):
    # Stop the actual local service, then start a new instance on the same DB and URL.
    task = await call('start_agent',agent_id=lab.agents['Devin'],prompt='Check after a restart.',tools=[lab.tool])
    for _ in range(30):
        status = await call('task_status',id=task['id'])
        if status['state']=='running':
            break
        await asyncio.sleep(.05)
    assert status['state']=='running'
    await asyncio.to_thread(lab.restart)
    after = await call('task_status',id=task['id'])
    assert after['state']=='interrupted'
    assert not any(t['state']=='running' for t in await call('list_tasks'))
    attempt = await call('retry_task',id=task['id'],request_id='recover',confirm=True)
    assert attempt['state']=='awaiting_approval' and attempt['id'] != task['id']
    lab.owner('task_decision',id=attempt['id'],decision='approve')
    result = await poll(call,attempt)
    assert result['retry_of']==task['id'] and '409' in result['result']['text']
    assert len(lab.deliveries)==1
    note('Restart preserved credentials and reported interrupted. Explicit retry required fresh approval and succeeded.')


async def main(use_codex):
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    with TemporaryDirectory() as tmp, Lab(Path(tmp)) as lab:
        async with async_playwright() as pw:
            exe = os.getenv('EMCP_TEST_CHROMIUM') or pw.chromium.executable_path
            browser = await pw.chromium.launch(executable_path=exe)
            try:
                await asyncio.to_thread(lab.setup,exe)
                setup = await open_owner(browser,lab,'accounts')
                await expect(setup.locator('body')).to_contain_text('Work · Support')
                await setup.close()
                assert not browser.contexts
                name = 'Codex app-server thread' if use_codex else 'Python MCP SDK session'
                note('Setup closed. Using a real ' + name + ' with isolated accounts and scripted ACP agents.')
                client = (codex(lab.base,lab.full['token'],Path(tmp)/'codex') if use_codex
                          else sdk(lab.base,lab.full['token']))
                async with client as call:
                    proposals, comparison = await investigate(lab,call)
                    assert not browser.contexts
                    await second_client(lab,call,comparison)
                    await approvals(lab,browser,call,proposals)
                    await recovery(lab,call)
            finally:
                await browser.close()
        assert lab.reads==set(MAIL+['checkout-github'])
        note('PASS. No real mail, commercial model, external test site or personal settings used.')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--codex',action='store_true',help='Use the installed Codex CLI for the first app')
    asyncio.run(main(parser.parse_args().codex))
