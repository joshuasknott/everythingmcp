"""Opt-in real inference with a trusted llama-server binary and local GGUF model."""
import argparse
import asyncio
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import httpx
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
from checkout_lab import Lab, FIXTURES, codex, poll, sdk


@contextmanager
def inference(root, binary, model):
    """Use a fresh model server and a one-run credential. No inherited model settings."""
    token = secrets.token_hex(32)
    path = root / 'local.key'
    path.write_text(token + '\n', encoding='ascii')
    with socket.socket() as port_check:
        port_check.bind(('127.0.0.1', 0))
        port = port_check.getsockname()[1]
    env = {k: v for k, v in os.environ.items() if k.upper() in
           ('PATH', 'TEMP', 'TMP', 'SYSTEMROOT', 'COMSPEC', 'WINDIR', 'PATHEXT')}
    env.update(HOME=str(root), USERPROFILE=str(root), HF_HUB_OFFLINE='1', OMP_NUM_THREADS='2')
    if sys.platform == 'linux':
        env['LD_LIBRARY_PATH'] = str(binary.parent)
    command = [str(binary), '--model', str(model), '--alias', 'checkout-reader',
               '--host', '127.0.0.1', '--port', str(port), '--offline', '--no-webui',
               '--api-key-file', str(path), '--parallel', '1', '--ctx-size', '4096',
               '--threads', '2', '--threads-batch', '2', '--temp', '0', '--seed', '42']
    with (root / 'server.log').open('wb') as log:
        process = subprocess.Popen(command, cwd=root, env=env, stdin=subprocess.DEVNULL,
                                   stdout=log, stderr=subprocess.STDOUT,
                                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            with httpx.Client(trust_env=False, timeout=2) as client:
                deadline = time.monotonic() + 90
                while process.poll() is None and time.monotonic() < deadline:
                    try:
                        if client.get(f'http://127.0.0.1:{port}/health').status_code == 200:
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(.25)
                else:
                    detail = (root / 'server.log').read_text(encoding='utf-8', errors='replace')
                    raise RuntimeError('llama-server startup failed. ' + detail[-700:].replace(token, '[hidden]'))
                assert process.poll() is None
                assert client.get(f'http://127.0.0.1:{port}/v1/models').status_code == 401
            yield dict(kind='local_chat', port=port, api_key=token, timeout=75)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=8)


async def check(lab, profile, use_codex):
    async with async_playwright() as pw:
        exe = os.getenv('EMCP_TEST_CHROMIUM') or pw.chromium.executable_path
    owner = lab.owner
    options = owner('discover_agent', profile=profile, confirm=True)
    assert options['ok'] and 'checkout-reader' in options['models'], options['message']
    assert not owner('snapshot')['hitch']['agents']
    name = 'checkout-reader'
    agent = owner('add_agent', label='Local review', confirm=True,
                  profile=dict(profile, model=name, max_output_tokens=192))['id']
    assert owner('probe_agent', id=agent, confirm=True)['ok']
    assert owner('snapshot')['hitch']['agents'][0]['port'] == profile['port']
    config = dict(kind='stdio', command=sys.executable,
                  args=['-I', str(FIXTURES / 'browser_mcp.py'), '--site', lab.site],
                  env={'EMCP_TEST_CHROMIUM': exe}, timeout=45)
    source = owner('add_source', label='Checkout browser', config=config, confirm=True)
    tool, = [t['id'] for t in source['tools'] if t['name'] == 'test_checkout']
    grant = owner('grant', name='App', accounts=[], permissions=[], duration=300,
                  access=dict(agents={agent: 'allow'}, tools={tool: 'allow'},
                              default_agent=agent, default_model=name))
    client = codex(lab.base, grant['token'], lab.root / 'codex') if use_codex else sdk(lab.base, grant['token'])
    async with client as call:
        view = await call('discover')
        public, = view['agents']
        assert not public['tools'] and not public['supports_tools'] and not view['accounts']
        assert 'port' not in public and profile['api_key'] not in json.dumps(view)
        await call('start_agent', model='unshared', prompt='Wrong model', denied=True)
        await call('start_agent', tools=[tool], prompt='Wrong access', denied=True)
        attempts = []
        for saved, status in ((True, 409), (False, 201)):
            task = await call('invoke_tool', tool_id=tool, arguments=dict(saved_card=saved))
            completed = await poll(call, task)
            output = completed['result']
            row = output.get('data') or json.loads(output['text'])
            assert row['http_status'] == status and row['saved_card'] is saved
            print('Chromium', status, row['result'], flush=True)
            attempts.append(task['id'])
        task = await call('start_agent', from_tasks=attempts, review=True, prompt=(
            'Read the two checkout results below. For each result state the exact http_status number '
            'and the result message. Use one short line per result.'))
        assert task['state'] == 'awaiting_approval'
        pending, = [r for r in owner('snapshot')['hitch']['tasks'] if r['id'] == task['id']]
        assert pending['model'] == name
        assert pending['from_tasks'] == attempts
        assert all(str(code) in pending['prompt'] for code in (409, 201))
        owner('task_decision', id=task['id'], decision='approve')
        done = await poll(call, task)
        answer = done['result']
        assert answer['model'] == name and answer['metadata']['usage']['output_tokens'] > 0
        assert profile['api_key'] not in json.dumps(done)
        print('Local inference returned to', 'Codex' if use_codex else 'MCP SDK',
              answer['metadata']['usage'], flush=True)
        # Escape model-generated text so it cannot become a CI log command.
        print('Answer', json.dumps(answer['text'], ensure_ascii=True)[:800], flush=True)
        assert '409' in answer['text'] and '201' in answer['text']
        assert lab.orders == [True, False] and not lab.deliveries
    owner('revoke', id=grant['id'])
    owner('remove_agent', id=agent)
    owner('remove_source', id=source['id'])
    print('PASS. Real local inference on two actual Chromium results. No cloud inference or personal profiles.')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', type=Path, required=True, help='Trusted llama-server executable')
    parser.add_argument('--model', type=Path, required=True, help='Local GGUF instruction model')
    parser.add_argument('--codex', action='store_true', help='Use a disposable Codex thread')
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        directory = Path(tmp)
        with inference(directory, args.binary.resolve(strict=True), args.model.resolve(strict=True)) as local:
            with Lab(directory) as fixture:
                asyncio.run(check(fixture, local, args.codex))
