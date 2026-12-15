"""Owner-only discovery of local integrations and editable MCP setup drafts.

There is deliberately no installer here. A selection can produce only the
editable, non-credential fields used by the ordinary connection review. Raw
profiles, aliases, arguments with inline secrets and auth headers never enter
the discovery response or a browser-side cache.
"""
from collections import OrderedDict
import hashlib
import os
from pathlib import Path
import re
import secrets
import stat
import threading
import time
import tomllib
from urllib.parse import urlsplit

from . import client_files, clients, stdio_auth
from .programs import Programs


_LIMIT = 250
_LIFETIME = 600
_LOCK = threading.Lock()
_SKILLS = (
    ('.agents/skills', 'Shared skills'), ('.codex/skills', 'Codex'),
    ('.claude/skills', 'Claude Code'), ('.gemini/skills', 'Gemini CLI'),
    ('.copilot/skills', 'GitHub Copilot'), ('.cursor/skills', 'Cursor'),
    ('.config/opencode/skills', 'OpenCode'),
)
_AGENTS = {'codex':'Codex', 'claude':'Claude Code', 'devin':'Devin', 'antigravity':'Antigravity'}
_URLS = ('url', 'serverUrl', 'httpUrl')
_LABELS = {
    'github':'GitHub', 'gitlab':'GitLab', 'slack':'Slack', 'notion':'Notion', 'linear':'Linear',
    'sentry':'Sentry', 'figma':'Figma', 'playwright':'Playwright', 'context7':'Context7',
    'filesystem':'Filesystem', 'postgres':'Postgres', 'browser':'Browser', 'fetch':'Fetch',
    'memory':'Memory', 'stripe':'Stripe', 'atlassian':'Atlassian', 'vercel':'Vercel',
}
_SECRET = re.compile(r'(?:token|secret|password|private|api[_-]?key|auth|bearer|emcp_|hbridge_|'
                     r'sk[_-]|gh[pousr]_|github_pat_|xox[baprs]-|[a-z0-9]{28,})', re.I)
_LAUNCHERS = {'python', 'python3', 'node', 'uvx', 'npx', 'bunx', 'uv', 'deno', 'docker'}
_SAFE_ARGS = {'-y', '--yes', '--stdio', 'stdio', '--transport', '-m', '--no-install',
              '--headless', '--isolated', 'mcp', 'serve', 'run', '-i', '--rm'}
_PACKAGE = re.compile(
    r'(?:@(?:modelcontextprotocol/server-(?:filesystem|github|memory|everything|sequential-thinking)'
    r'|playwright/mcp|upstash/context7-mcp)|mcp-server-(?:fetch|time|git)|chrome-devtools-mcp)'
    r'(?:@(?:latest|\d+(?:\.\d+){0,2}))?')
_OMITTED = {
    'env': 'environment variables', 'env_vars': 'environment variables', 'environment': 'environment variables',
    'headers': 'HTTP headers', 'http_headers': 'HTTP headers', 'env_http_headers': 'HTTP headers',
    'bearer_token_env_var': 'bearer token', 'token': 'bearer token', 'oauth': 'sign-in settings',
    'cwd': 'working folder', 'tools': 'tool filters', 'enabled_tools': 'tool filters',
    'disabled_tools': 'tool filters', 'excludeTools': 'tool filters', 'includeTools': 'tool filters',
    'disabledTools': 'tool filters', 'alwaysAllow': 'approval rules', 'trust': 'approval rules',
}


def _private(value, admin):
    return bool((admin and admin in value) or _SECRET.search(value)
                or any(not c.isprintable() for c in value))


def _safe_url(url, admin):
    if (not isinstance(url, str) or len(url) > 2048 or _private(url, admin)
            or not re.fullmatch(r'https?://[a-zA-Z0-9.\[\]:-]+(?:/(?:v[1-9]/)?(?:mcp/?)?)?', url)):
        return False
    try:
        parsed = urlsplit(url)
        return bool(parsed.hostname and parsed.port != 0 and
                    (parsed.scheme == 'https' or parsed.hostname in ('127.0.0.1', '::1')))
    except ValueError:
        return False


def _absolute(value, admin):
    return (isinstance(value, str) and len(value) <= 4096 and not value.replace('\\', '/').startswith('//')
            and Path(value).is_absolute() and '..' not in Path(value).parts
            and not _private(value.removeprefix('/private/'), admin)
            and not set(value).intersection('$%{}"<>|?*'))


def _command(entry, programs, admin):
    command, args = entry.get('command'), entry.get('args', [])
    if isinstance(command, list) and command and 'args' not in entry:
        command, args = command[0], command[1:]
    if not isinstance(command, str) or not isinstance(args, list) or len(args) > 128:
        return {}, ['launch settings']
    if command in _LAUNCHERS and programs is not None:
        # Only look up known runtime names. In particular never expand a shell
        # command, interpolate environment references or resolve a supplied UNC.
        command = programs.native(command)
    if (not _absolute(command, admin) or
            (os.name == 'nt' and Path(command).suffix.lower() not in ('.exe', '.com'))):
        return {}, ['executable and arguments']
    if Path(command).stem.lower() in ('sh', 'bash', 'zsh', 'powershell', 'pwsh', 'cmd', 'wscript', 'cscript'):
        return {}, ['shell command']
    for arg in args:
        if not isinstance(arg, str) or _private(arg, admin):
            return {}, ['executable and arguments']
        if arg in _SAFE_ARGS or _PACKAGE.fullmatch(arg):
            continue
        if _absolute(arg, admin) and Path(arg).suffix in ('.py', '.mjs', '.js', '.cjs'):
            continue
        # Never launch a partially stripped command. A missing directory or
        # safety flag could broaden the program's effective permissions.
        return {}, ['executable and arguments']
    return dict(command=command, args=args), []


def _draft(entry, programs, admin):
    if not isinstance(entry, dict):
        return None
    local = 'command' in entry
    addresses = [entry[k] for k in _URLS if k in entry]
    transport = entry.get('type', entry.get('kind'))
    if local and (addresses or transport not in (None, 'local', 'stdio')):
        return None
    if not local and (len(addresses) != 1 or transport not in (None, 'http', 'remote', 'streamable-http')):
        return None
    omitted = sorted({note for key, note in _OMITTED.items() if entry.get(key)})
    known = {*_URLS, *_OMITTED, 'type', 'kind', 'command', 'args', 'enabled', 'disabled',
             'timeout', 'timeoutSeconds', 'tool_timeout_sec'}
    if entry.keys() - known:
        omitted.append('other app-specific options')
    if local:
        initial, missing = _command(entry, programs, admin)
        omitted.extend(missing)
    elif _safe_url(addresses[0], admin):
        initial = {'url': addresses[0]}
    else:
        initial = {}
        omitted.append('server address')
    # Only transfer explicit seconds. Host-specific timeout values can be
    # expressed in milliseconds or apply to startup alone.
    seconds = entry.get('tool_timeout_sec', entry.get('timeoutSeconds'))
    if type(seconds) is int and 1 <= seconds <= 600:
        initial['timeout'] = seconds
    elif 'timeout' in entry:
        omitted.append('app timeout')
    return dict(kind='stdio' if local else 'http', initial=initial, omitted=omitted)


def _tables(data, client):
    if client:
        for key in client_files.groups(client, data):
            data = data.get(key, {})
            if not isinstance(data, dict):
                raise ValueError('Invalid server collection')
        return [data]
    tables = [data[key] for key in ('mcpServers', 'mcp_servers', 'servers', 'context_servers')
              if isinstance(data.get(key), dict)]
    if 'mcp' in data and isinstance(data['mcp'], dict):
        mcp = data['mcp']
        tables.append(mcp.get('servers', mcp))
    if tables and all(isinstance(table, dict) for table in tables):
        return tables
    if isinstance(data.get('config'), dict):
        data = data['config']
    if 'command' in data or any(key in data for key in _URLS):
        return [{'': data}]
    raise ValueError('No server collection')


def _parse(content, client=None):
    text = content.lstrip('\ufeff')
    if client == 'codex' or (not client and text.lstrip().startswith(('[', '#', 'mcp_servers'))):
        data = tomllib.loads(text)
    else:
        data = client_files.parse(text, comments=True)[0]
    return _tables(data, client)


def _own_entry(name, entry, endpoint):
    if name.lower() in ('hitch', 'everythingmcp'):
        return True
    if not isinstance(entry, dict):
        return False
    if any(value in (endpoint, endpoint + '/') for value in [entry.get(k) for k in _URLS]):
        return True
    args = entry.get('args')
    if isinstance(args, list) and endpoint in args:
        return True
    command = entry.get('command')
    if isinstance(command, list):
        if endpoint in command:
            return True
        command = command[0] if command else None
    return (isinstance(command, str) and Path(command).stem.lower() in
            ('hitch', 'hitchcli', 'hitchbridge', 'everythingmcp'))


def _rows(tables, source, endpoint, programs, admin):
    ordinal = 0
    for table in tables:
        for name, entry in table.items():
            ordinal += 1
            if _own_entry(name, entry, endpoint):
                continue
            draft = _draft(entry, programs, admin)
            label = _LABELS.get(name.lower())
            # Server names can themselves contain private data. Only the
            # canonical display strings above may replace a neutral ordinal.
            title = (label or 'Server') + ' · ' + str(ordinal)
            disabled = isinstance(entry, dict) and (entry.get('disabled') is True or entry.get('enabled') is False)
            issue = ''
            if disabled:
                issue = 'Enable this server in the original app before importing it.'
            elif not draft:
                issue = 'Use a Streamable HTTP or stdio configuration.'
            if draft and label:
                draft['initial']['label'] = label
            summary = dict(source=source, name=title, kind=draft['kind'] if draft else 'unknown',
                           private=bool(draft and draft['omitted']), disabled=disabled, issue=issue)
            yield summary, None if issue else draft


def _plain(path):
    return (path.is_absolute() and not str(path).startswith(('\\\\', '//')) and '..' not in path.parts
            and not any(p.is_symlink() or p.is_junction() for p in (*reversed(path.parents), path)))


def _signature(path, kind):
    if not _plain(path):
        raise ValueError('Linked file')
    meta = path.stat()
    if (not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or
            meta.st_size > (1_000_000 if kind == 'skill' else 128_000_000)):
        raise ValueError('Unexpected file')
    return meta.st_dev, meta.st_ino, meta.st_size, meta.st_mtime_ns


def _files(root, admin):
    """List fixed locations only. Never read skill bodies or open archives."""
    for relative, source in (*_SKILLS, ('Downloads', 'Downloads')):
        folder = root / relative
        bundle = relative == 'Downloads'
        kind = 'bundle' if bundle else 'skill'
        try:
            if not _plain(folder) or not folder.is_dir():
                continue
            ordinal = 0
            with os.scandir(folder) as entries:
                for count, row in enumerate(entries):
                    if count >= 2000:
                        break
                    if row.name.startswith('.') or _private(row.name, admin):
                        continue
                    if bundle and not row.name.lower().endswith('.mcpb'):
                        continue
                    if not bundle and not row.is_dir(follow_symlinks=False):
                        continue
                    path = Path(row.path) if bundle else Path(row.path)/'SKILL.md'
                    try:
                        signature = _signature(path, kind)
                    except (OSError, ValueError):
                        continue
                    ordinal += 1
                    name = ('Extension' if bundle else 'Skill') + ' · ' + str(ordinal)
                    yield dict(source=source, name=name, kind=kind), dict(kind=kind, path=str(path)), signature
        except OSError:
            continue


def _save(runtime, draft, check=None):
    if draft is None:
        return ''
    with _LOCK:
        now = time.monotonic()
        if not hasattr(runtime, '_client_drafts'):
            runtime._client_drafts = OrderedDict()
        cache = runtime._client_drafts
        while cache and (len(cache) >= 4 * _LIMIT or next(iter(cache.values()))[0] <= now):
            cache.popitem(last=False)
        key = secrets.token_urlsafe(24)
        cache[key] = (now + _LIFETIME, draft, check)
        return key


def _review(runtime, key, home):
    with _LOCK:
        value = getattr(runtime, '_client_drafts', {}).get(key) if isinstance(key, str) else None
    if not value or value[0] <= time.monotonic():
        raise ValueError('This review has expired. Find connections again.')
    _, draft, check = value
    try:
        if draft['kind'] in ('skill', 'bundle'):
            if _signature(Path(draft['path']), draft['kind']) != check:
                raise ValueError()
        elif check:
            client, digest = check
            _, content = clients.read_settings(client, home)
            if not content or hashlib.sha256(content).digest() != digest:
                raise ValueError()
    except (ValueError, OSError):
        raise ValueError('Settings changed. Find local connections again before reviewing.') from None
    return draft


def manage(runtime, data, admin, *, home=None):
    """No path, command, credential, endpoint or action supplied by an MCP app."""
    if not runtime.enabled or runtime.store.demo or data.get('confirm') is not True:
        raise ValueError('Confirm this action in your local Hitch installation.')
    endpoint = runtime.origin + '/mcp'
    stdio_auth.check_endpoint(endpoint)
    action = data.get('action')
    if action == 'stdio_login':
        client = data.get('client')
        if not isinstance(client, str) or client not in clients.STDIO_HOSTS:
            raise ValueError('Choose a local stdio app.')
        return clients.stdio_login(client, endpoint, home=home)
    if action == 'review':
        return _review(runtime, data.get('id'), home)
    if action not in ('scan', 'paste'):
        raise ValueError('Choose a configuration source.')
    result = {'entries': [], 'skipped': 0, 'truncated': False}
    programs = Programs(home, {}.get) if home is not None else Programs()

    def add(summary, draft, check=None):
        if len(result['entries']) >= _LIMIT:
            result['truncated'] = True
            return False
        result['entries'].append(dict(summary, id=_save(runtime, draft, check)))
        return True

    if action == 'paste':
        content = data.get('content')
        try:
            if not isinstance(content, str) or len(content.encode('utf-8')) > 250000:
                raise ValueError()
            tables = _parse(content)
            for summary, draft in _rows(tables, 'Configuration', endpoint, programs, admin):
                if not add(summary, draft):
                    break
        except (ValueError, TypeError, RecursionError, OverflowError):
            raise ValueError('Use JSON, JSONC or TOML with MCP servers, up to 250 KB. Check the format and try again.') from None
        return result

    for client, (source, _, _) in clients.ALL_CLIENTS.items():
        try:
            _, content = clients.read_settings(client, home)
            if not content:
                continue
            tables = _parse(content.decode('utf-8-sig'), client)
            check = client, hashlib.sha256(content).digest()
            for summary, draft in _rows(tables, source, endpoint, programs, admin):
                if not add(summary, draft, check):
                    return result
        except (OSError, ValueError, TypeError, RecursionError, OverflowError):
            result['skipped'] += 1
    installed = clients.installed_agents(home=home, find={}.get) if home is not None else clients.installed_agents()
    for key, preset in installed.items():
        if key in _AGENTS:
            if not add(dict(name=_AGENTS[key], kind='agent', source='Installed adapter'),
                       dict(kind='agent', preset=key, initial=preset, omitted=[])):
                return result
    for summary, draft, check in _files(home or Path.home(), admin):
        if not add(summary, draft, check):
            break
    return result
