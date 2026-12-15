"""Delegate one supervised Chromium check through the installed Antigravity ACP CLI.

All generation, owner decisions and purchases are simulated. Use --probe-only
to inspect ACP selectors, or --codex to run two turns in one Codex app-server
thread instead of using the MCP SDK. See docs/antigravity.md.
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests'), str(ROOT / 'tests/fixtures')]
from agy_gemini import CodexClient, FOLLOW_UP, MODEL, QUESTION, TOOL, dialogue, gemini, report
from check_conversation import codex, executable
from checkout_lab import FIXTURES, Lab, sdk
from cross_apps_models import gateway
from everythingmcp.agents.process import local_env


def agy_executable(command=None):
    path = command or shutil.which('agy')
    if not path and os.name == 'nt' and os.getenv('LOCALAPPDATA'):
        path = Path(os.environ['LOCALAPPDATA']) / 'agy/bin/agy.exe'
    if not path or not Path(path).is_file() or (os.name == 'nt' and Path(path).suffix.lower() != '.exe'):
        raise ValueError('Pass the installed native Antigravity CLI with --agy')
    return Path(path).resolve(strict=True)


def discover(lab, binary, endpoint, allow_native):
    home = lab.root / 'agy'
    cwd = lab.root / 'workspace'
    cwd.mkdir()
    config = home / '.gemini/antigravity-cli'
    config.mkdir(parents=True)
    # Limit the native agent rule to the single tool. Hitch still requires an
    # owner decision for each call. No Google account or machine login is used.
    settings = dict(modelProvider='gemini')
    if allow_native:
        settings.update(permissions={'allow': [f'mcp(hitch/{TOOL})']})
    (config / 'settings.json').write_text(json.dumps(settings), encoding='utf-8')
    env = dict(GEMINI_API_KEY=endpoint.key, GOOGLE_GEMINI_BASE_URL=endpoint.url,
               NO_BROWSER='1', GIT_ALLOW_PROTOCOL='file', NO_PROXY='127.0.0.1,localhost',
               HTTP_PROXY='http://127.0.0.1:1', HTTPS_PROXY='http://127.0.0.1:1')
    version = subprocess.run([binary, '--version'], cwd=cwd, env=local_env(home, env), timeout=20,
                             check=True, text=True, capture_output=True)
    print('Antigravity CLI', version.stdout.strip())
    profile = dict(kind='acp', command=str(binary), args=['acp', '--process-per-session', '--disable-telemetry'],
                   auth_method='gemini-api-key', env=env, home=str(home), cwd=str(cwd), timeout=90)
    result = lab.owner('discover_agent', profile=profile, confirm=True)
    assert result['ok'], result['message']
    assert profile['auth_method'] in result['auth_methods'] and not endpoint.called and not endpoint.auxiliary
    print('Authentication methods', ', '.join(result['auth_methods']))
    print('Models', ', '.join(result['models']))
    print('Default', result['model'])
    return profile, result['models']


def setup(lab, profile):
    with sync_playwright() as pw:
        chromium = os.getenv('EMCP_TEST_CHROMIUM') or pw.chromium.executable_path
    cfg = dict(kind='stdio', command=sys.executable, timeout=45, env={'EMCP_TEST_CHROMIUM': chromium},
               args=['-I', str(FIXTURES / 'browser_mcp.py'), '--site', lab.site])
    source = lab.owner('add_source', label='Checkout browser', config=cfg, confirm=True)
    tool = next(t['id'] for t in source['tools'] if t['name'] == TOOL)
    agent = lab.owner('add_agent', label='Antigravity', profile=dict(profile, model=MODEL), confirm=True)['id']
    access = dict(agents={agent: 'allow'}, tools={tool: 'ask'}, agent_tools={agent: [tool]})
    lab.full = lab.owner('grant', name='Test client', accounts=[], permissions=[], access=access, duration=600)


def approve(lab, endpoint, task):
    assert task['approval_url'] == lab.base + '/#activity'
    child, = task['tool_calls']
    pending, = (t for t in lab.owner('snapshot')['hitch']['tasks'] if t['state'] == 'awaiting_approval')
    assert pending['grant_id'] == lab.full['id'] and pending['parent'] == task['id'] and pending['id'] == child['id']
    assert pending['arguments'] == {'saved_card': True} and pending['target'] == child['target']
    assert endpoint.called and not endpoint.proof and not lab.orders
    print('Synthetic owner verified no purchase requests and approved the exact pending browser call.')
    assert lab.owner('task_decision', id=child['id'], decision='approve')['state'] == 'queued'


async def sdk_client(lab, endpoint, *, denial=False):
    script = dialogue(denial=denial)
    async with sdk(lab.base, lab.full['token']) as call:
        for turn in range(1 if denial else 2):
            step = next(script)
            while isinstance(step, tuple):
                name, args = step
                result = await call(name, **args)
                step = script.send(result)
            print(step)
            if not turn and not denial:
                await asyncio.to_thread(approve, lab, endpoint, result)
    return step


def codex_client(lab, endpoint, command):
    with gateway(codex=True, client=True) as responses:
        responses.plan = CodexClient()
        with codex(executable(command), lab.root / 'codex', responses, lab) as client:
            client.turn(QUESTION)
            approve(lab, endpoint, client.outputs[-1])
            return client.turn(FOLLOW_UP)


def main():
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--agy', help='Installed native Antigravity CLI executable')
    client = parser.add_mutually_exclusive_group()
    client.add_argument('--probe-only', action='store_true')
    client.add_argument('--native-denial', action='store_true', help='Omit the tool rule and expect ACP refusal')
    client.add_argument('--codex', nargs='?', const='codex', help='Use Codex, optionally passing its CLI path')
    args = parser.parse_args()
    try:
        path = agy_executable(args.agy)
    except ValueError as error:
        parser.error(str(error))
    print('Temporary profiles. All model responses, approvals and checkout data are scripted locally.')
    with TemporaryDirectory() as tmp, Lab(Path(tmp)) as lab, gemini() as endpoint:
        profile, models = discover(lab, path, endpoint, allow_native=not (args.native_denial or args.probe_only))
        if args.probe_only:
            print('PASS. The real ACP session advertised its options without generating a response.')
            return
        assert MODEL in models, 'This version did not offer the selector used by the fixture'
        setup(lab, profile)
        if args.native_denial:
            asyncio.run(sdk_client(lab, endpoint, denial=True))
            assert endpoint.called and not endpoint.proof and not lab.orders
            print('PASS. No native permission, no browser task and no purchase request.')
            return
        answer = codex_client(lab, endpoint, args.codex) if args.codex else asyncio.run(sdk_client(lab, endpoint))
        assert endpoint.proof['url'] == lab.site + '/checkout' and report(endpoint.proof) in answer
        assert lab.orders == [True] and not lab.reads and not lab.deliveries
        print('PASS. One Antigravity ACP task, one reviewed Chromium check, one result in the original client.')


if __name__ == '__main__':
    main()
