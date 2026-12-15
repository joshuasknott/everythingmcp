"""Owner-initiated, read-only discovery in the public MCP and ACP registries.

Directory data is untrusted. Build a reviewed draft from a small set of
known launch patterns. Never execute, download or follow a listing here.
"""
import asyncio
from pathlib import Path
import re

import httpx

from .agents.endpoints import public_url
from .agents.network import PublicTransport, read_json
from .agents.profiles import AgentError
from .programs import Programs

OPERATIONS = {'search_directory'}
MCP = 'https://registry.modelcontextprotocol.io/v0.1/servers'
ACP = 'https://cdn.agentclientprotocol.com/registry/v1/latest/registry.json'
_SOURCES = {'mcp': MCP, 'acp': ACP}
_PAGE = 20
_NPM = r'(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*'
_PYPI = r'[a-zA-Z0-9](?:[a-zA-Z0-9._-]*[a-zA-Z0-9])?'
_RELEASE = r'(?:0|[1-9][0-9]{0,8})\.(?:0|[1-9][0-9]{0,8})\.(?:0|[1-9][0-9]{0,8})'
_CURSOR = re.compile(r'[A-Za-z0-9_./@:+~-]{1,512}')
_PROTOCOL_ARGS = {'acp', '--acp', '--acp-mode', 'agent', 'stdio', '--stdio', '--mode', '--transport',
                  '--protocol', '--mode=stdio', '--transport=stdio', '--protocol=acp',
                  'exec', '--output-format', 'acp-daemon', '-x'}
_PUBLIC = {'npx': {'https://registry.npmjs.org'}, 'uvx': {'https://pypi.org', 'https://pypi.org/simple'}}


def _text(value, limit=180):
    if not isinstance(value, str):
        return ''
    value = ' '.join(value.split())
    return value if value.isprintable() and len(value) <= limit else ''


def _listing_url(value):
    try:
        return public_url(value)
    except ValueError:
        return ''


async def _load(kind, params):
    url = _SOURCES[kind]
    headers = {'User-Agent': 'Hitch', 'Accept': 'application/json', 'Accept-Encoding': 'identity'}
    async with asyncio.timeout(15):
        async with httpx.AsyncClient(headers=headers, trust_env=False, follow_redirects=False,
                                     transport=PublicTransport(url), timeout=10) as client:
            return await read_json(client, 'GET', url, params=params)


def _runners():
    # Only installed launchers are considered. On Windows use Node directly,
    # never cmd.exe or a shell shim. Do not ask npm or uv to resolve a name.
    programs = Programs()
    result = {}
    if programs.node:
        folder = Path(programs.node).parent
        for modules in (folder / 'node_modules', folder.parent / 'lib' / 'node_modules'):
            script = modules / 'npm' / 'bin' / 'npx-cli.js'
            if script.is_file():
                result['npx'] = (programs.node, [str(script)])
                break
    for name in ('npx', 'uvx'):
        if name not in result and (path := programs.native(name)):
            result[name] = (str(path), [])
    return result


def _literal_args(settings):
    args = []
    for item in settings:
        if not isinstance(item, dict) or item.get('isSecret') or item.get('variables') or item.get('isRepeated'):
            return None
        if item.get('type') == 'named':
            args.append(item.get('name'))
        elif item.get('type') != 'positional' or not item.get('value'):
            return None
        if 'value' in item:
            args.append(item['value'])
    return args


def _block(reason):
    return {'blocked': reason}


def _package(runners, runner, name, version, args, names):
    if (runner not in _PUBLIC or not isinstance(name, str) or len(name) > 192
            or not re.fullmatch(_NPM if runner == 'npx' else _PYPI, name) or '..' in name
            or not isinstance(version, str) or not re.fullmatch(_RELEASE, version)):
        return _block('Requires a public npm or PyPI package pinned to an exact stable x.y.z version.')
    if (not isinstance(args, list) or len(args) > 10
            or not all(isinstance(a, str) and a in _PROTOCOL_ARGS for a in args)):
        return _block('Custom arguments require manual setup. Inspect the publisher’s instructions.')
    if runner == 'npx':
        spec = name + '@' + version
        invocation = ['--yes', '--ignore-scripts', '--registry=https://registry.npmjs.org/', '--', spec]
        missing = 'Install Node.js with npm and check the registry again.'
    else:
        spec = name + '==' + version
        invocation = ['--no-config', '--no-build', '--default-index', 'https://pypi.org/simple',
                      '--from', spec, name]
        missing = 'Install uv with uvx and check the registry again.'
    if runner not in runners:
        return _block(f'{spec} needs {runner}. {missing}')
    command, prefix = runners[runner]
    fields = [n for n in names if isinstance(n, str) and re.fullmatch('[a-zA-Z_][a-zA-Z0-9_]{0,99}', n)]
    return dict(label=runner + ' · ' + spec, command=command, args=[*prefix, *invocation, *args],
                variables=fields[:24], runner=runner)


def _acp_choice(runners, runner, info, version):
    if runner not in ('npx', 'uvx'):
        return _block('Binary releases require manual installation. Verify the publisher and checksum first.')
    if not isinstance(info, dict) or set(info) - {'package', 'args', 'env'}:
        return _block('Custom package settings require manual setup.')
    spec = info.get('package')
    separator = '@' if runner == 'npx' else '=='
    if not isinstance(spec, str) or not spec.endswith(separator + version):
        return _block('The package pin must match the advertised agent version.')
    env = info.get('env', {})
    if not isinstance(env, dict):
        return _block('Unexpected environment configuration.')
    return _package(runners, runner, spec.rsplit(separator, 1)[0], version, info.get('args', []), list(env))


def _mcp_choice(runners, package):
    if not isinstance(package, dict) or (package.get('transport') or {}).get('type') != 'stdio':
        return _block('This package requires manual setup. Only stdio packages can prefill a launch command.')
    runner = {'npm': 'npx', 'pypi': 'uvx'}.get(package.get('registryType'))
    if not runner:
        return _block('Use the publisher’s setup instructions for this package format.')
    base = package.get('registryBaseUrl', '')
    if (not isinstance(base, str) or base and base.rstrip('/') not in _PUBLIC[runner]
            or package.get('runtimeHint', runner) != runner):
        return _block('Custom registries and launchers require manual setup.')
    runtime = _literal_args(package.get('runtimeArguments', []))
    if runtime is None or (runtime and not (runner == 'npx' and runtime in (['-y'], ['--yes']))):
        return _block('Custom runtime arguments require manual setup.')
    args = _literal_args(package.get('packageArguments', []))
    names = [item.get('name') for item in package.get('environmentVariables', []) if isinstance(item, dict)]
    return _package(runners, runner, package.get('identifier'), package.get('version'), args, names)


def _remote(item):
    if not isinstance(item, dict) or item.get('type') != 'streamable-http':
        return _block('Only Streamable HTTP is available for remote MCP.')
    url = _listing_url(item.get('url'))
    if not url:
        return _block('Use a public HTTPS endpoint without placeholders, embedded credentials or query strings.')
    headers = item.get('headers', [])
    if not isinstance(headers, list) or any(not isinstance(h, dict) or
            (h.get('isRequired') and str(h.get('name')).lower() != 'authorization') for h in headers):
        return _block('A required custom header is unsupported.')
    return dict(label='Streamable HTTP', url=url, headers=bool(headers))


def _entry(kind, item, runners):
    if kind == 'mcp':
        meta = item['_meta']['io.modelcontextprotocol.registry/official']
        if meta.get('status') != 'active' or meta.get('isLatest') is not True:
            return
        server = item['server']
        identity = _text(server.get('name'), 255)
        title = _text(server.get('title'), 80) or identity.partition('/')[2][:80]
        publisher = identity.partition('/')[0]
        repo = (server.get('repository') or {}).get('url')
        options = [_remote(r) for r in server.get('remotes', [])[:6]]
        options.extend(_mcp_choice(runners, p) for p in server.get('packages', [])[:6])
    else:
        server = item
        identity = _text(server.get('id'))
        title = _text(server.get('name'), 80) or identity[:80]
        authors = server.get('authors', [])
        publisher = ', '.join(_text(a) for a in authors[:3]) if isinstance(authors, list) else ''
        repo = server.get('repository')
        version = _text(server.get('version'), 50)
        options = [_acp_choice(runners, name, info, version)
                   for name, info in list(server['distribution'].items())[:5]]
    if not identity or not title or not _text(server.get('version'), 50):
        return
    return dict(id=identity, title=title, version=_text(server['version'], 50), publisher=publisher or 'Unspecified',
                summary=_text(server.get('description'), 800), repository=_listing_url(repo),
                options=options or [_block('No supported distribution was listed.')])


def manage(runtime, operation, data):
    if (operation not in OPERATIONS or not runtime.enabled or runtime.store.demo
            or data.get('confirm') is not True):
        raise ValueError('Open the local owner window to search public registries')
    kind, query, cursor = data.get('kind'), data.get('query', ''), data.get('cursor', '')
    if (set(data) - {'kind', 'query', 'confirm', 'cursor'} or kind not in ('mcp', 'acp')
            or not isinstance(query, str) or not re.fullmatch(r'[A-Za-z0-9@._+ /-]{0,96}', query)
            or re.search(r'\b(?:emcp_|hitch_|hbridge_|ghp_|github_pat_|sk-|Bearer )', query, re.I)
            or not isinstance(cursor, str) or cursor and (kind != 'mcp' or not _CURSOR.fullmatch(cursor))):
        raise ValueError('Search by public package or project name only')
    query = query.strip()
    params = {}
    if kind == 'mcp':
        params = dict(version='latest', limit=_PAGE)
        if query:
            params['search'] = query
        if cursor:
            params['cursor'] = cursor
    try:
        doc = asyncio.run(_load(kind, params))
    except (AgentError, OSError, ValueError, httpx.HTTPError, RecursionError):
        raise ValueError('Registry unavailable. Check your network and try again.') from None
    key = 'servers' if kind == 'mcp' else 'agents'
    items = doc.get(key)
    if not isinstance(items, list):
        raise ValueError('The registry returned an unsupported catalogue')
    runners = _runners()
    rows = []
    for item in items[:_PAGE if kind == 'mcp' else 500]:
        try:
            entry = _entry(kind, item, runners)
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        if not entry:
            continue
        if kind == 'acp' and query.casefold() not in ' '.join(
                entry[k] for k in ('id', 'title', 'publisher', 'summary')).casefold():
            continue
        rows.append(entry)
    meta = doc.get('metadata')
    after = meta.get('nextCursor') if kind == 'mcp' and isinstance(meta, dict) else ''
    if not isinstance(after, str) or after == cursor or not _CURSOR.fullmatch(after):
        after = ''
    return dict(items=rows[:100], more=after, truncated=len(rows) > 100)
