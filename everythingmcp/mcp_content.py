"""Grant-scoped MCP resources and prompts backed by installed, audited tool tasks.

Discovery uses saved definitions only. No process, credentials or upstream
connection are needed until an authorized app explicitly asks for content.
"""
import hashlib

from cryptography.fernet import InvalidToken

from . import registry, requests
from .store import Denied
from .tool_sources import ToolError, validate_arguments


METHODS = {'resources/list', 'resources/templates/list', 'resources/read', 'prompts/list', 'prompts/get'}
PAGE_SIZE = 50


class ContentError(ValueError):
    def __init__(self, message, code=-32602):
        self.code = code
        super().__init__(message)


def _allowed(runtime, grant):
    if (not runtime or not runtime.enabled or runtime.closed.is_set()
            or not grant.get('access', {}).get('tools')):
        return []
    with runtime.store.db() as db:
        tools = registry.selected(db, requests.permitted(db, grant))[1]
    return [t for t in tools if t.get('entry_type') in ('resource', 'prompt')
            and t['permission'] == 'allow' and not t.get('requires_review')]


def capabilities(runtime, grant):
    result = {'tools': {}}
    try:
        for tool in _allowed(runtime, grant):
            result[tool['entry_type'] + 's'] = {}
    except Denied:
        pass
    return result


def _alias(tool):
    if tool['entry_type'] == 'resource':
        return 'hitch://resource/' + tool['id']
    return tool['name'][:80] + '_' + tool['id']


def _item(tool):
    # Never advertise an upstream URL as an alternative fetch target.
    info = tool['metadata']
    title = tool['label'] + ' / ' + info['name']
    if tool['entry_type'] == 'resource':
        return dict(info, uri=_alias(tool), name=title, title=title, description=tool['description'])
    return dict(info, name=_alias(tool), title=title, description=tool['description'])


def _page(runtime, grant, group, tools, params):
    if params.keys() - {'_meta', 'cursor'}:
        raise ContentError('Use only a listed continuation cursor.')
    start = 0
    fingerprint = hashlib.sha256(registry.encode([t['id'] for t in tools]).encode()).hexdigest()
    binding = 'content:' + grant['id'] + ':' + group + ':' + fingerprint
    if 'cursor' in params:
        cursor = params['cursor']
        try:
            if not isinstance(cursor, str) or len(cursor) > 1000 or not tools:
                raise ValueError
            start = registry.open_data(runtime.store, binding, cursor.encode())
            if not 0 < start < len(tools):
                raise ValueError
        except (InvalidToken, ValueError, TypeError):
            raise ContentError('Invalid or outdated cursor. List again.') from None
    items, size = [], 0
    for tool in tools[start:start + PAGE_SIZE]:
        item = _item(tool)
        size += len(registry.encode(item).encode())
        if size > 490_000:
            break
        items.append(item)
    result = {group: items}
    if start + len(items) < len(tools):
        result['nextCursor'] = registry.seal(runtime.store, binding, start + len(items)).decode()
    return result


def _request(runtime, grant, group, tools, params):
    resource = group == 'resources'
    name = 'uri' if resource else 'name'
    if params.keys() - ({'_meta', name} if resource else {'_meta', name, 'arguments'}):
        raise ContentError('Unexpected parameters for this request.')
    target = next((t for t in tools if params.get(name) == _alias(t)), None)
    if target is None:
        modern = 'io.modelcontextprotocol/protocolVersion' in params.get('_meta', {})
        raise ContentError('Select an item available to this app. For review use discover and invoke_tool.',
                           -32002 if resource and not modern else -32602)
    arguments = params.get('arguments', {})
    try:
        validate_arguments(target, arguments)
    except (ToolError, TypeError, ValueError):
        raise ContentError('Use the listed prompt arguments, with string values.') from None

    task = runtime.submit(grant, 'tool', dict(tool_id=target['id'], arguments=arguments))
    status = runtime.status(grant, task['id'], wait=20)
    if status['state'] in ('queued', 'running'):
        raise ContentError('Still working. Use task_status with id ' + task['id'] + ' instead of resubmitting.', -32603)
    if status['state'] != 'completed':
        raise ContentError(status.get('error') or 'Request stopped or unavailable.', -32603)
    return status['result']['data']


def dispatch(runtime, grant, method, params):
    group = method.partition('/')[0]
    try:
        tools = [t for t in _allowed(runtime, grant) if t['entry_type'] + 's' == group]
        if method == 'resources/templates/list':
            # Dynamic URIs are not covered by a grant to a concrete resource.
            return _page(runtime, grant, 'resourceTemplates', [], params)
        if method in ('resources/list', 'prompts/list'):
            return _page(runtime, grant, group, tools, params)
        return _request(runtime, grant, group, tools, params)
    except ContentError:
        raise
    except Denied:
        raise ContentError('Access changed. Discover available connections again.') from None
    except Exception:
        raise ContentError('Unable to retrieve content. Check connection health and access.', -32603) from None
