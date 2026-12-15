"""Lossless edits of the user-level JSON and JSON-with-comments MCP formats."""
import json
import os
from pathlib import Path
import re
import sys


# Copilot Global is shared with VS Code's Copilot harness on the same host.
# Local-harness and workspace configurations are distinct destinations.
EXTRA_CLIENTS = {
    'copilot': ('VS Code · Copilot', '.copilot/mcp-config.json', 'copilot'),
    'vscode': ('VS Code · Local', 'Code/User/mcp.json', 'code'),
    'windsurf': ('Windsurf', '.codeium/windsurf/mcp_config.json', 'windsurf'),
    'zed': ('Zed', 'zed/settings.json', 'zed'),
    'jetbrains': ('JetBrains Air', '.jetbrains/mcp/mcp.json', 'air'),
    'junie': ('JetBrains Junie', '.junie/mcp/mcp.json', 'junie'),
    'claude_desktop': ('Claude Desktop', 'Claude/claude_desktop_config.json', None),
    'opencode': ('OpenCode', 'opencode/opencode.json', 'opencode'),
    'gemini': ('Gemini CLI', '.gemini/settings.json', 'gemini'),
}
JSONC = {'zed', 'vscode', 'opencode'}
GROUPS = {'vscode': ('servers',), 'zed': ('context_servers',), 'opencode': ('mcp', 'servers'),
          'codex': ('mcp_servers',)}


def _directory(name, fallback, home):
    override = None if home is not None else os.getenv(name)
    if override:
        path = Path(override)
        if not path.is_absolute() or str(path).startswith(('\\\\', '//')) or '..' in path.parts:
            raise ValueError('Check your local settings directory or use manual setup.')
        return path
    return fallback


def extra_path(client, home):
    root = home or Path.home()
    relative = EXTRA_CLIENTS[client][1]
    if client == 'copilot':
        return _directory('COPILOT_HOME', root/'.copilot', home) / 'mcp-config.json'
    if client == 'opencode':
        path = _directory('XDG_CONFIG_HOME', root/'.config', home) / relative
        if not path.exists() and path.with_suffix('.jsonc').exists():
            return path.with_suffix('.jsonc')
        return path
    if client in ('vscode', 'claude_desktop', 'zed'):
        if sys.platform == 'win32':
            return _directory('APPDATA', root/'AppData/Roaming', home) / relative
        if sys.platform == 'darwin' and client != 'zed':
            return root/'Library/Application Support'/relative
        return _directory('XDG_CONFIG_HOME', root/'.config', home) / relative
    return root / relative


def display_path(client, path, home):
    for variable in ('COPILOT_HOME', 'APPDATA', 'XDG_CONFIG_HOME'):
        if home is None and (base := os.getenv(variable)) and path.is_relative_to(base):
            key = '%' + variable + '%' if os.name == 'nt' else '$' + variable
            return key + '/' + path.relative_to(base).as_posix()
    return '~/' + path.relative_to(home or Path.home()).as_posix()


def groups(client, data):
    if client == 'opencode' and isinstance(mcp := data.get('mcp'), dict) and mcp:
        # V1 put server names directly under mcp. Never create an unrecognised
        # mixed layout or reinterpret a V1 server named "servers" as a V2 group.
        legacy = [name for name, entry in mcp.items() if isinstance(entry, dict)
                  and isinstance(entry.get('type'), str) and entry['type'] in ('local', 'remote')]
        if legacy:
            if len(legacy) != len(mcp):
                raise ValueError('Mixed OpenCode versions. Review your MCP settings in OpenCode first.')
            return ('mcp',)
    return GROUPS.get(client, ('mcpServers',))


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('Duplicate configuration keys. Resolve them before adding a server.')
    return result


def _invalid_constant(_):
    raise ValueError('Non-standard number in settings.')


_decoder = json.JSONDecoder(object_pairs_hook=_unique, parse_constant=_invalid_constant)
_token = re.compile(r'"(?:[^"\\]|\\.)*"|//[^\r\n]*|/\*.*?\*/|[",/]', re.S)
_trailing = re.compile(r'\s*[\]}]')


def _mask(text):
    """Blank JSONC comments and trailing commas outside strings, keeping offsets."""
    chars = list(text)
    commas = []
    for match in _token.finditer(text):
        token = match.group()
        if token == ',':
            commas.append(match.start())
        elif token in ('"', '/'):
            raise ValueError('Incomplete JSON string or comment.')
        elif token[0] == '/':
            chars[match.start():match.end()] = ' ' * len(token)
    stripped = ''.join(chars)
    for index in commas:
        if _trailing.match(stripped, index + 1):
            chars[index] = ' '
    return ''.join(chars)


def parse(text, *, comments=False):
    """Return the parsed object and a position-compatible standard JSON copy."""
    view = _mask(text) if comments else text
    data = _decoder.decode(view)
    if not isinstance(data, dict):
        raise ValueError('Use a JSON object for client settings.')
    return data, view


def _object_start(view, groups):
    """Find a specific nested object without a search through quoted values."""
    whitespace = re.compile(r'\s*')

    def skip(at):
        return whitespace.match(view, at).end()

    pos = skip(0)
    for key in groups:
        pos = skip(pos + 1)
        while view[pos] != '}':
            name, pos = _decoder.raw_decode(view, pos)
            pos = skip(skip(pos) + 1)
            if name == key:
                break
            _, pos = _decoder.raw_decode(view, pos)
            pos = skip(pos)
            if view[pos] == ',':
                pos = skip(pos + 1)
        else:
            raise ValueError('Cannot locate the existing client settings')
    if view[pos] != '{':
        raise ValueError('Unsupported configuration format')
    return pos


def insert(original, view, data, groups, entry, *, comments=False):
    """Insert a single item, preserving the rest of the original file verbatim."""
    parent = data
    path = (*groups, 'hitch')
    for depth, key in enumerate(path):
        if key not in parent:
            break
        parent = parent[key]
    else:
        raise ValueError('Client already configured')
    start = _object_start(view, path[:depth]) + 1
    new = entry
    for group in reversed(path[depth + 1:]):
        new = {group: new}
    newline = '\r\n' if '\r\n' in original else '\n'
    prefix = '  ' * (depth + 1)
    value = json.dumps(new, indent=2).replace('\n', newline + prefix)
    fragment = newline + prefix + json.dumps(key) + ': ' + value
    if parent:
        fragment += ','
    if original[start:start + 1] not in ('\r', '\n'):
        fragment += newline + (prefix if parent else prefix[:-2])
    updated = original[:start] + fragment + original[start:]
    parent[key] = new
    if parse(updated, comments=comments)[0] != data:
        raise ValueError('Cannot safely merge the existing client settings')
    return updated
