"""Run the checkout prompt through an installed Codex app-server and a disposable Hitch.

The CLI, MCP, ACP subprocesses and Chromium are real. All model decisions,
test accounts, deliveries and the shop are simulated. The portable mode
uses three scripted agents. With --installed-agents only Devin is a stand-in.

Run with the project dependencies, Playwright Chromium and Codex CLI on PATH.
Tested with 0.177.4. The fixture checks that version's code-mode event format.
By default a simulated operator confirms each matching Codex tool request once
and both review steps. Pass --interactive to pause at both review steps.
"""
import argparse
import asyncio
from contextlib import contextmanager, ExitStack
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
from queue import Empty, Queue
import secrets
import shutil
import sys
from tempfile import TemporaryDirectory
import threading
import time

from playwright.async_api import async_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests'), str(ROOT / 'tests/fixtures')]
from agent_vendor_check import CODEX_MODEL, Gateway
from checkout_lab import Lab, MAIL
from check_hitch import open_owner
from conversation_plan import Plan, PROMPT, CONFIRM, RECEIPTS
from everythingmcp.agents.process import local_env, local_process


class Model(Gateway):
    def do_POST(self):
        if self.path != '/v1/responses' or self.headers.get('Authorization') != 'Bearer ' + self.server.key:
            return self.send_error(403)
        return super().do_POST()

    def codex(self, body):
        try:
            self.respond(body, self.server.plan.next(body))
        except Exception as error:
            self.server.failure = error
            self.send_error(400)

    def respond(self, body, item):
        count = self.server.count = self.server.count + 1
        response = dict(id=f'resp_{count}', object='response', model=body['model'], status='in_progress', output=[])
        if isinstance(item, str):
            part = dict(type='output_text', text=item, annotations=[])
            item = dict(id=f'msg_{count}', type='message', role='assistant', status='completed', content=[part])
            start = dict(item, status='in_progress', content=[])
            delta = dict(type='response.output_text.delta', item_id=item['id'], content_index=0, delta=part['text'])
        else:
            start = dict(item, status='in_progress', input='')
            delta = dict(type='response.custom_tool_call_input.delta', item_id=item['id'], delta=item['input'])
        final = dict(response, status='completed', output=[item],
                     usage=dict(input_tokens=56, output_tokens=24, total_tokens=80))
        self.stream(
            dict(type='response.created', sequence_number=0, response=response),
            dict(type='response.output_item.added', sequence_number=1, output_index=0, item=start),
            dict(delta, sequence_number=2, output_index=0),
            dict(type='response.output_item.done', sequence_number=3, output_index=0, item=item),
            dict(type='response.completed', sequence_number=4, response=final),
        )


@contextmanager
def gateway():
    with ThreadingHTTPServer(('127.0.0.1', 0), Model) as server:
        server.count, server.failure, server.plan = 0, None, Plan()
        server.key = secrets.token_urlsafe(24)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join(4)


class Client:
    def __init__(self, process, server, home):
        self.process, self.server = process, server
        self.counter, self.messages = 0, Queue()
        self.calls, self.outputs, self.approved = [], [], set()
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()
        self.call('initialize', dict(clientInfo=dict(name='hitch_conversation', version='1'),
                                     capabilities=dict(experimentalApi=True)))
        self.send(dict(method='initialized', params={}))
        started = self.call('thread/start', dict(ephemeral=True, cwd=str(home), sandbox='read-only',
                                                 approvalPolicy='on-request', model=CODEX_MODEL))
        self.thread = started['thread']['id']
        assert started['modelProvider'] == 'fixture' and started['model'] == CODEX_MODEL

    def read(self):
        try:
            for line in self.process.stdout:
                self.messages.put(json.loads(line))
        finally:
            self.messages.put(None)

    def send(self, obj):
        self.process.stdin.write((json.dumps(obj) + '\n').encode())
        self.process.stdin.flush()

    def receive(self, deadline):
        try:
            message = self.messages.get(timeout=max(0, deadline - time.monotonic()))
        except Empty:
            raise TimeoutError('Timed out waiting for the Codex app-server') from None
        if self.server.failure:
            raise self.server.failure
        if not message:
            raise RuntimeError('Codex terminated unexpectedly')
        if 'method' in message and 'id' in message:
            if message['method'] != 'mcpServer/elicitation/request':
                raise RuntimeError('Unexpected request from Codex ' + message['method'])
            self.review_call(message)
        return message

    def review_call(self, message):
        # Respond once to the exact pending synthetic call. No session or persistent consent.
        params = message['params']
        meta = params['_meta']
        assert params['threadId'] == self.thread and params['serverName'] == 'hitch'
        assert params['turnId'] == self.turn_id
        assert params['mode'] == 'form' and meta['codex_approval_kind'] == 'mcp_tool_call'
        index = len(self.calls)
        assert index not in self.approved and len(self.server.plan.calls) == index + 1
        assert (meta['tool_name'], meta['tool_params']) == self.server.plan.calls[index]
        self.approved.add(index)
        self.send(dict(id=message['id'], result=dict(action='accept', content={})))

    def call(self, method, params):
        self.counter += 1
        self.send(dict(id=self.counter, method=method, params=params))
        deadline = time.monotonic() + 45
        while True:
            message = self.receive(deadline)
            if 'method' not in message and message.get('id') == self.counter:
                if 'error' in message:
                    raise RuntimeError(method + ' failed')
                return message['result']

    def turn(self, text):
        print('\nFixture user\n' + text, flush=True)
        result = self.call('turn/start', dict(threadId=self.thread, input=[dict(type='text', text=text)]))
        self.turn_id = turn = result['turn']['id']
        deadline = time.monotonic() + 130
        final, user = None, None
        while True:
            event = self.receive(deadline)
            method, params = event.get('method'), event.get('params', {})
            if method == 'item/completed':
                item = params['item']
                assert params['threadId'] == self.thread and params['turnId'] == turn
                if item['type'] == 'userMessage':
                    user = item['content'][0]['text']
                elif item['type'] == 'mcpToolCall':
                    assert item['server'] == 'hitch' and item['status'] == 'completed', item['tool']
                    self.calls.append((item['tool'], item['arguments']))
                    self.outputs.append(json.loads(item['result']['content'][0]['text']))
                    print('  Hitch / ' + item['tool'], flush=True)
                elif item['type'] == 'agentMessage':
                    final = item['text']
            if method == 'turn/completed' and params['turn']['id'] == turn:
                assert params['turn']['status'] == 'completed' and final and user == text
                assert self.calls == self.server.plan.calls
                assert self.outputs == self.server.plan.outputs
                assert final == self.server.plan.answers[-1]
                print('\nCodex (scripted local model)\n' + final, flush=True)
                return final


def executable(command):
    located = shutil.which(command)
    if not located:
        raise RuntimeError('Install Codex or pass --codex /absolute/path/to/codex')
    path = Path(located).resolve(strict=True)
    if os.name == 'nt' and path.suffix.lower() == '.cmd':
        npm = path.parent / 'node_modules/@openai/codex'
        path = next(npm.rglob('codex.exe'), path)
    if os.name == 'nt' and path.suffix.lower() != '.exe':
        raise RuntimeError('Pass an absolute path to codex.exe')
    return path


@contextmanager
def codex(command, home, server, lab):
    config = home / '.codex'
    config.mkdir(parents=True)
    api = f'http://127.0.0.1:{server.server_port}/v1'
    (config/'config.toml').write_text(
        'cli_auth_credentials_store="file"\nmcp_oauth_credentials_store="file"\n'
        'model_provider="fixture"\n[model_providers.fixture]\nname="Fixture"\n'
        f'base_url="{api}"\nwire_api="responses"\nenv_key="TEST_MODEL_TOKEN"\n'
        'request_max_retries=0\nstream_max_retries=0\n[analytics]\nenabled=false\n'
        f'[mcp_servers.hitch]\nurl="{lab.base}/mcp"\nbearer_token_env_var="TEST_HITCH_GRANT"\n',
        encoding='utf-8')
    temporary = home / 'tmp'
    temporary.mkdir()
    env = local_env(home, dict(CODEX_HOME=str(config), TEST_MODEL_TOKEN=server.key, OPENAI_BASE_URL=api,
                               TEST_HITCH_GRANT=lab.full['token'], GIT_ALLOW_PROTOCOL='file',
                               HTTP_PROXY='http://127.0.0.1:1', HTTPS_PROXY='http://127.0.0.1:1',
                               NO_PROXY='127.0.0.1,localhost', TEMP=str(temporary), TMP=str(temporary),
                               TMPDIR=str(temporary)))
    with local_process(command, ['--disable', 'plugins', 'app-server', '--stdio'], cwd=home, env=env) as proc:
        client = Client(proc, server, home)
        try:
            yield client
        finally:
            proc.stdin.close()
            client.reader.join(3)


async def review(browser, lab, drafts):
    page = await open_owner(browser, lab, 'activity', mobile=True)
    cards = page.locator('.proposal-card')
    await expect(cards).to_have_count(3)
    for identity, recipient, action, remaining in [
        ('store@uni.example.test', 'aria@example.test', None, 3),
        ('help@shop.example.test', 'jules@example.test', 'Approve reply', 2),
        ('ops@shop.example.test', 'finn@example.test', 'Reject', 1),
    ]:
        card = cards.filter(has_text=identity)
        body = await card.locator('.proposal-body').inner_text()
        assert body and f'From {identity} to {recipient} — {body}' in drafts
        await expect(card).to_contain_text(recipient)
        if not action:
            continue
        await card.get_by_role('button', name=action).click()
        await expect(page.locator('#confirm-dialog')).to_contain_text(recipient)
        await page.locator('#confirm-dialog-ok').click()
        await expect(cards).to_have_count(remaining)
    await page.close()
    assert len(lab.deliveries) == 1 and lab.deliveries[0][:3] == ('checkout-gmail', 'report-7', 'reply')
    assert lab.deliveries[0][3] in drafts


def pause(interactive, message):
    print('\nReview checkpoint — ' + message, flush=True)
    if interactive and input('Type yes to continue this synthetic test. ').strip() != 'yes':
        raise SystemExit('Stopped before confirmation.')


async def main():
    if not __debug__:
        raise RuntimeError('Re-run with assertions enabled')
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--codex', default='codex', help='Path to the installed Codex CLI (default: codex on PATH)')
    parser.add_argument('--interactive', action='store_true', help='Wait for keyboard confirmation at both reviews')
    parser.add_argument('--installed-agents', metavar='NODE_MODULES', type=Path,
                        help='Use Antigravity and the Claude ACP package here. See docs/installed-agents.md')
    parser.add_argument('--agy', help='Native Antigravity CLI path for --installed-agents')
    args = parser.parse_args()
    if args.agy and not args.installed_agents:
        parser.error('--agy requires --installed-agents')
    command = executable(args.codex)
    print('Using an installed Codex app-server. All model responses, accounts, purchases and deliveries are simulated.')
    print('Reviews will pause for input.' if args.interactive else 'Both review decisions are scripted.')
    with TemporaryDirectory() as tmp, Lab(Path(tmp)) as lab, gateway() as server, ExitStack() as stack:
        adapters = None
        if args.installed_agents:
            from checkout_agents import installed
            print('Real Antigravity CLI and Claude ACP adapter. Devin is a scripted ACP process.')
            adapters = stack.enter_context(installed(lab, args.installed_agents, args.agy))
        else:
            print('Devin, Antigravity and Claude are scripted ACP processes.')
        async with async_playwright() as pw:
            exe = os.getenv('EMCP_TEST_CHROMIUM') or pw.chromium.executable_path
            await asyncio.to_thread(lab.setup, exe, installed=adapters.profiles if adapters else None)
            browser = await pw.chromium.launch(executable_path=exe)
            try:
                setup = await open_owner(browser, lab, 'accounts')
                await setup.close()
                with codex(command, Path(tmp)/'client', server, lab) as client:
                    preview = await asyncio.to_thread(client.turn, PROMPT)
                    assert preview.count('https://') == 4 and not browser.contexts
                    assert lab.reads == set(MAIL + ['checkout-github']) and not lab.orders and not lab.deliveries
                    if adapters:
                        adapters.before_sharing()
                    pause(args.interactive, 'Confirm the four excerpts before any delegation.')
                    drafts = await asyncio.to_thread(client.turn, CONFIRM)
                    assert not browser.contexts and lab.orders == [True] and not lab.deliveries
                    assert lab.base + '/#activity' in drafts
                    if adapters:
                        adapters.verify(lab, client)
                    pause(args.interactive, 'Simulate approving Work Gmail, rejecting Work Outlook and withdrawing University.')
                    await review(browser, lab, drafts)
                    receipts = await asyncio.to_thread(client.turn, RECEIPTS)
                    assert all(state in receipts for state in ('sent', 'rejected', 'cancelled'))
                    assert len(lab.deliveries) == 1 and lab.reads == set(MAIL + ['checkout-github'])
                    assert len(server.plan.answers) == 3 and server.count == len(client.calls) + 3
                    print(f'\nPASS. One Codex thread, three turns, {len(client.calls)} real MCP tool events, '
                          f'{len(client.approved)} single-call Codex approvals. '
                          'No live model, email delivery, GitHub or external checkout.')
            finally:
                await browser.close()


if __name__ == '__main__':
    asyncio.run(main())
