"""Drive reciprocal Codex and Claude Code delegation with local model fixtures.

Requires installed Codex, Claude Code, Node, Playwright Chromium and the two
ACP packages in a separate node_modules directory. See docs/cross-apps.md.
No personal profile, real model inference, login or external shop is needed.
"""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests'), str(ROOT / 'tests/fixtures')]
from check_conversation import codex, executable
from checkout_lab import ACCOUNTS, FIXTURES, Lab
from cross_apps_models import AGAIN, CODEX_MODEL, FIRST, PREFIX, SECOND, TOOL, gateway, read_block
from everythingmcp.agents.process import local_env, local_process

OFFLINE = dict(NO_BROWSER='1', DISABLE_ERROR_REPORTING='1', GIT_ALLOW_PROTOCOL='file',
               HTTP_PROXY='http://127.0.0.1:1', HTTPS_PROXY='http://127.0.0.1:1',
               NO_PROXY='127.0.0.1,localhost')
ALLOWED = ['discover', 'accounts', 'list_tasks', 'start_agent', 'task_status']


def claude_executable(command):
    binary = shutil.which(command)
    if not binary:
        raise RuntimeError('Provide the installed Claude Code CLI with --claude')
    path = Path(binary).resolve(strict=True)
    if os.name == 'nt' and path.suffix.lower() == '.cmd':
        path = path.parent / 'node_modules/@anthropic-ai/claude-code/bin/claude.exe'
    if not path.is_file() or (os.name == 'nt' and path.suffix.lower() != '.exe'):
        raise RuntimeError('Provide the native Claude Code executable with --claude')
    return path


def versions(args, root):
    home = root / 'versions'
    home.mkdir()
    env = local_env(home, dict(OFFLINE, CODEX_HOME=str(home), CLAUDE_CONFIG_DIR=str(home)))
    for label, command in [('Node', shutil.which('node')), ('Codex', args.codex),
                           ('Claude Code', args.claude), ('Claude Agent SDK binary', args.claude_agent)]:
        result = subprocess.run([command, '--version'], cwd=home, env=env, timeout=20, check=True,
                                capture_output=True, text=True)
        print(label, result.stdout.strip())
    for package in ['@agentclientprotocol/codex-acp', '@agentclientprotocol/claude-agent-acp',
                    '@anthropic-ai/claude-agent-sdk']:
        meta = args.node_modules / package / 'package.json'
        print(package, json.loads(meta.read_text(encoding='utf-8'))['version'])


def install_agent(lab, args, endpoint, *, is_codex):
    package = 'codex-acp' if is_codex else 'claude-agent-acp'
    entry = (args.node_modules / '@agentclientprotocol' / package / 'dist/index.js').resolve(strict=True)
    home = lab.root / package
    home.mkdir()
    if is_codex:
        config = home / '.codex'
        config.mkdir()
        api = endpoint.url + '/v1'
        (config / 'config.toml').write_text(
            f'openai_base_url="{api}"\ncli_auth_credentials_store="file"\n'
            'sandbox_mode="read-only"\n[analytics]\nenabled=false\n', encoding='utf-8')
        env = dict(OFFLINE, CODEX_PATH=str(args.codex), CODEX_HOME=str(config), OPENAI_BASE_URL=api,
                   CODEX_API_KEY=endpoint.key)
        label, auth, model = 'Codex', 'api-key', CODEX_MODEL
    else:
        config = home / '.claude'
        config.mkdir()
        (config / 'settings.json').write_text(json.dumps({
            'permissions': {'defaultMode': 'default', 'allow': [PREFIX + TOOL]}}), encoding='utf-8')
        env = dict(OFFLINE, CLAUDE_CODE_EXECUTABLE=str(args.claude_agent), CLAUDE_CONFIG_DIR=str(config),
                   ENABLE_TOOL_SEARCH='false', ANTHROPIC_API_KEY=endpoint.key, ANTHROPIC_BASE_URL=endpoint.url)
        label, auth, model = 'Claude Code', '', 'sonnet'
    profile = dict(kind='acp', command=shutil.which('node'), args=[str(entry)], env=env, home=str(home),
                   timeout=90, auth_method=auth, model=model)
    return lab.owner('add_agent', label=label, profile=profile, confirm=True)['id']


def setup(lab, args, codex_agent, claude_agent, chromium):
    for key, provider, label, _ in ACCOUNTS:
        if key in ('checkout-gmail', 'checkout-github', 'personal', 'private-github'):
            lab.accounts[key] = lab.owner('connect', provider=provider, label=label, token=lab.keys[key])['id']
    config = dict(kind='stdio', command=sys.executable, timeout=45, env={'EMCP_TEST_CHROMIUM': chromium},
                  args=['-I', str(FIXTURES / 'browser_mcp.py'), '--site', lab.site])
    source = lab.owner('add_source', label='Checkout browser', config=config, confirm=True)
    tool = next(t['id'] for t in source['tools'] if t['name'] == TOOL)
    codex_id = install_agent(lab, args, codex_agent, is_codex=True)
    claude_id = install_agent(lab, args, claude_agent, is_codex=False)

    def grant(name, peer, accounts):
        access = dict(agents={peer: 'allow'}, tools={tool: 'allow'}, agent_tools={peer: [tool]})
        return lab.owner('grant', name=name, accounts=accounts, permissions=['search', 'read'] if accounts else [],
                         duration=600, access=access)

    lab.full = grant('Codex client', claude_id, [lab.accounts[k] for k in ('checkout-gmail', 'checkout-github')])
    lab.small = grant('Claude Code client', codex_id, [])
    return tool


def claude_turn(lab, binary, endpoint, *, revoked=False):
    home = lab.root / 'claude-client'
    settings = home / 'fixture-mcp.json'
    if not revoked:
        home.mkdir()
        settings.write_text(json.dumps({'mcpServers': {'hitch': {
            'type': 'http', 'url': lab.base + '/mcp', 'headers': {'Authorization': 'Bearer ' + lab.small['token']},
        }}}), encoding='utf-8')
    env = local_env(home, dict(OFFLINE, CLAUDE_CONFIG_DIR=str(home), ENABLE_TOOL_SEARCH='false',
                               ANTHROPIC_BASE_URL=endpoint.url, ANTHROPIC_API_KEY=endpoint.key))
    prompt = 'Is Hitch still available in this session?' if revoked else SECOND
    args = ['-p', prompt, '--tools', '', '--strict-mcp-config', '--mcp-config', str(settings),
            '--permission-mode', 'dontAsk', '--no-session-persistence', '--max-turns', '18',
            '--model', 'sonnet', '--output-format', 'stream-json', '--verbose',
            '--allowedTools', *(PREFIX + n for n in ALLOWED)]
    print('\nFixture user\n' + prompt, flush=True)
    with local_process(binary, args, env=env, cwd=home) as proc:
        raw, _ = proc.communicate(timeout=125)
        assert not proc.returncode, 'Claude Code CLI failed'
    events = [json.loads(line) for line in raw.splitlines()]
    init, = (e for e in events if e.get('subtype') == 'init' and e['type'] == 'system')
    mcp, = (s for s in init['mcp_servers'] if s['name'] == 'hitch')
    available = {t.removeprefix(PREFIX) for t in init['tools'] if t.startswith(PREFIX)}
    blocks = [block for event in events if event['type'] in ('user', 'assistant')
              for block in event['message']['content']]
    calls = [(b['name'].removeprefix(PREFIX), b['input']) for b in blocks if b['type'] == 'tool_use']
    results = [read_block(b) for b in blocks if b['type'] == 'tool_result']
    if revoked:
        assert mcp['status'] != 'connected' and not available and not calls and not results
        print('Claude Code reported the connection unavailable and advertised zero Hitch tools.')
        return
    assert mcp['status'] == 'connected' and set(ALLOWED) <= available
    assert not {'search', 'read', 'propose_action'} & available
    assert calls == endpoint.plan.calls and results == endpoint.plan.outputs
    for name, _ in calls:
        print('  Hitch / ' + name)
    reply, = (e for e in events if e['type'] == 'result')
    assert not reply.get('is_error') and endpoint.plan.answers == [reply['result']]
    print('\nClaude Code (scripted local model)\n' + reply['result'], flush=True)


def verify(agent, client, saved, tool):
    assert agent.plan.calls == [(TOOL, {'saved_card': saved})]
    assert len(agent.plan.answers) == 1 and agent.plan.answers[0] in client.plan.answers[0]
    assert [args['tools'] for name, args in client.plan.calls if name == 'start_agent'] == [[tool]]
    if agent.plan.codex:
        assert agent.plan.reviewed, 'Expected a single structured review of the new-card action'


def main():
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--node-modules', type=Path, required=True)
    parser.add_argument('--codex', default='codex', help='Installed Codex CLI executable')
    parser.add_argument('--claude', default='claude', help='Installed Claude Code CLI executable')
    parser.add_argument('--claude-agent', type=Path, help='Claude agent SDK executable, defaults to its npm binary')
    args = parser.parse_args()
    args.codex = executable(args.codex)
    args.claude = claude_executable(args.claude)
    if not args.claude_agent:
        name = 'claude.exe' if os.name == 'nt' else 'claude'
        args.claude_agent = next((args.node_modules / '@anthropic-ai').glob('claude-agent-sdk-*/' + name), None)
    if not args.claude_agent or not shutil.which('node'):
        parser.error('Install Node and supply the Claude Agent SDK binary with --claude-agent')
    args.claude_agent = args.claude_agent.resolve(strict=True)
    with sync_playwright() as pw:
        chromium = os.getenv('EMCP_TEST_CHROMIUM') or pw.chromium.executable_path

    print('Real CLIs, ACP adapters and Chromium. All model decisions, accounts and purchases are synthetic.')
    with TemporaryDirectory() as tmp, Lab(Path(tmp)) as lab, ExitStack() as stack:
        versions(args, lab.root)
        client1 = stack.enter_context(gateway(codex=True, client=True))
        client2 = stack.enter_context(gateway(codex=False, client=True))
        agent1 = stack.enter_context(gateway(codex=True, client=False))
        agent2 = stack.enter_context(gateway(codex=False, client=False))
        tool = setup(lab, args, agent1, agent2, chromium)
        with codex(args.codex, lab.root / 'codex-client', client1, lab) as first:
            answer = first.turn(FIRST)
            verify(agent2, client1, True, tool)
            assert lab.orders == [True] and '409' in answer
            claude_turn(lab, args.claude, client2)
            verify(agent1, client2, False, tool)
            assert lab.orders == [True, False] and '201' in client2.plan.answers[0]
            assert lab.reads == {'checkout-gmail', 'checkout-github'}
            lab.owner('revoke', id=lab.small['id'])
            response = httpx.post(lab.base + '/mcp', trust_env=False, headers={
                'Authorization': 'Bearer ' + lab.small['token']}, json={'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'})
            assert response.status_code == 401
            print('Claude Code had no account access. Its revoked credential now returns HTTP 401.')
            claude_turn(lab, args.claude, client2, revoked=True)
            assert '409' in first.turn(AGAIN)
            assert lab.orders == [True, False] and not lab.deliveries
            print('PASS. Both agents reached the same browser registration. Codex retained its original thread.')


if __name__ == '__main__':
    main()
