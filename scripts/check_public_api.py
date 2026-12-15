"""Try the documented OpenAPI example in an isolated broker. One anonymous public GET."""
import argparse
import asyncio
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from cryptography.fernet import Fernet
import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests')]
from checkout_lab import codex, poll, sdk
from everythingmcp.desktop import LocalServer


async def check(root, use_codex):
    repo = 'joshuasknott/everythingmcp'
    text = (ROOT/'examples/hitch-repository.yaml').read_text(encoding='utf-8')
    with LocalServer(root/'isolated.sqlite', Fernet.generate_key(), port=0) as broker, \
         httpx.Client(base_url=broker.url, trust_env=False, timeout=30,
                      headers={'Origin':broker.url, 'Authorization':'Bearer '+broker.owner}) as owner:
        def manage(op, **body):
            return owner.post('/api/owner/'+op, json=body).raise_for_status().json()

        report = manage('api_review', document=text, confirm=True)
        operation, = report['operations']
        assert (operation['name'],operation['method'],operation['path']) == ('hitch_repository','GET','/repos/'+repo)
        assert not operation['auth'] and not report['skipped']
        source = manage('api_install', label='Hitch on GitHub', base='https://api.github.com', document=text,
                        digest=report['digest'], selected=[operation['name']], auth={'type':'none'}, confirm=True)
        tool, = manage('snapshot')['hitch']['tools']
        assert tool['source_id'] == source['id']
        grant = manage('grant', name='Example viewer', accounts=[], permissions=[],
                       access={'tools':{tool['id']:'ask'}}, duration=300)
        client = codex(broker.url,grant['token'],root/'codex') if use_codex else sdk(broker.url,grant['token'])
        async with client as call:
            visible = await call('discover')
            assert [t['id'] for t in visible['tools']] == [tool['id']] and not visible['agents']
            assert 'propose_action' not in await call('tools/list')
            await call('invoke_tool', tool_id=tool['id'], arguments={'repo':'other'}, denied=True)
            args = dict(tool_id=tool['id'], arguments={}, request_id='hitch-example')
            task = await call('invoke_tool', **args)
            assert task['state'] == 'awaiting_approval'
            review, = [t for t in manage('snapshot')['hitch']['tasks'] if t['id'] == task['id']]
            assert review['destination'] == 'api.github.com' and not review['arguments']
            assert 'GET /repos/'+repo in review['operation']
            manage('task_decision', id=task['id'], decision='approve')
            result = (await poll(call,task))['result']
            assert result['status'] == 200 and result['data']['full_name'] == repo
            assert result['data']['html_url'] == 'https://github.com/'+repo
            assert (await call('invoke_tool', **args))['id'] == task['id']
            print('Approved one fixed GET. Original client received the project and source URL. Retry reused the task.')
        manage('revoke', id=grant['id'])
        manage('remove_source', id=source['id'])
        assert not manage('snapshot')['hitch']['tools']
        print('Removed the example grant and connection. No login or model request.')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--codex', action='store_true', help='Use a temporary Codex client instead of the Python SDK')
    with TemporaryDirectory() as tmp:
        asyncio.run(check(Path(tmp), parser.parse_args().codex))
