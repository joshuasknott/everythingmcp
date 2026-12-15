"""Read-only projections of explicitly shared tools into the unified account API."""
import hashlib
import json
import re
import sqlite3
import threading

from . import registry, requests, tool_oauth, tool_sources
from .adapters import ProviderError
from .agents.endpoints import public_url
from .store import Denied

OPERATIONS = {'add_mapping'}
PROVIDER = 'tool_mapping'
_KINDS = ('http', 'stdio', 'openapi')
_FIELDS = {'native_id', 'title', 'summary', 'url', 'date', 'sender'}
_KEY = re.compile(r'[a-zA-Z_][a-zA-Z0-9_-]{0,79}')
_PRIVATE = re.compile(r'(?:api[_-]?key|access[_-]?token|refresh[_-]?token|password|authorization|secret|'
                      r'credential|cookie|private[_-]?key|__proto__|prototype|constructor)', re.I)
_CREDENTIAL = re.compile(r'(?:^|\s)(?:emcp_|hitch_|hbridge_|ghp_|github_pat_|sk-[a-z0-9]{12}|bearer\s)', re.I)
_UNAVAILABLE = 'Mapped source unavailable or changed. Check the installed source and account.'
_DENIED = 'Grant this account operation and set its mapped tool to Allow in App access.'
_INVALID = 'The tool response did not match the selected fields. Check the mapping.'


def _selector(path):
    if not isinstance(path, str) or not 1 <= len(path) <= 256:
        raise ValueError('Enter a field path or $ for the response root')
    if path != '$' and (len(path.split('.')) > 12 or any(
            (not _KEY.fullmatch(key) and not re.fullmatch(r'[0-9]{1,4}', key)) or _PRIVATE.search(key)
            for key in path.split('.'))):
        raise ValueError('Use simple public field names separated by dots, for example results.items')
    return path


def _get(obj, path):
    if path == '$':
        return obj
    for name in path.split('.'):
        if isinstance(obj, dict) and name in obj:
            obj = obj[name]
        elif isinstance(obj, list) and name.isdigit() and int(name) < len(obj):
            obj = obj[int(name)]
        else:
            return None
    return obj


def _binding(config):
    # Bearer and refresh tokens on an OAuth connection rotate in place.
    # The reviewed target, client, issuer and scope still bind the mapping.
    stable = dict(config)
    if config.get('oauth'):
        stable.pop('token', None)
        stable['oauth'] = {k: v for k, v in config['oauth'].items()
                           if k not in ('refresh_token', 'expires', 'renew_at')}
    return hashlib.sha256(registry.encode(stable).encode()).hexdigest()


def _source(store, db, source):
    row = db.execute("SELECT public FROM hitch_connections WHERE id=? AND role='source'", (source,)).fetchone()
    if not row:
        raise ValueError(_UNAVAILABLE)
    public = json.loads(row['public'])
    config = registry.profile(store, db, source)
    if config['kind'] not in _KINDS or config['kind'] != public['kind']:
        raise ValueError(_UNAVAILABLE)
    return config, {tool['id']: tool for tool in public['tools']}


def _eligible(config, tools, identity):
    tool = tools.get(identity)
    if not tool or tool.get('read_only') is not True or tool.get('requires_review'):
        raise ValueError('Select only a reviewed GET operation or an MCP tool marked read-only.')
    if config['kind'] == 'openapi':
        from .api_tools import _operation
        if _operation(config, tool)['method'] != 'GET':
            raise ValueError('Only a GET operation can be mapped.')
    return tool


def _argument(tool, name):
    properties = tool['input_schema'].get('properties', {})
    if (not isinstance(name, str) or not _KEY.fullmatch(name) or _PRIVATE.search(name)
            or not isinstance(properties, dict) or not isinstance(properties.get(name), dict)):
        raise ValueError('Choose a named, non-secret input from the installed tool schema.')
    return properties[name].get('type')


def _operation(op, request, config, tools):
    search = op == 'search'
    extra = {'cursor_arg', 'cursor_path'} if search else set()
    required = {'tool', 'argument', 'items', 'fields'}
    if (not isinstance(request, dict) or not required <= request.keys() <= required | extra | {'fixed'}
            or not isinstance(request['tool'], str)):
        raise ValueError('Choose a tool, argument, response location and fields.')
    tool = _eligible(config, tools, request['tool'])
    field_type = _argument(tool, request['argument'])
    if field_type != 'string' and (search or field_type != 'integer'):
        raise ValueError('The search input must be text. A read ID may be text or an integer.')
    fields = request['fields']
    required_fields = {'native_id', 'title'} if search else {'native_id', 'title', 'summary'}
    if not isinstance(fields, dict) or not required_fields <= fields.keys() <= _FIELDS or '$' in fields.values():
        raise ValueError('Select item ID and title, plus a body for reading.')
    result = dict(tool=tool['id'], signature=tool['signature'], argument=request['argument'],
                  items=_selector(request['items']), fields={key:_selector(value) for key, value in fields.items()})
    cursor_key = request.get('cursor_arg', '')
    cursor_path = request.get('cursor_path', '')
    if cursor_key or cursor_path:
        if (not search or cursor_key == request['argument'] or not cursor_path
                or _argument(tool, cursor_key) not in ('string', 'integer')):
            raise ValueError('Select a separate optional cursor argument and the next cursor field.')
        result.update(cursor_arg=cursor_key, cursor_path=_selector(cursor_path))

    fixed = request.get('fixed', {})
    if (not isinstance(fixed, dict) or len(fixed) > 16 or request['argument'] in fixed or cursor_key in fixed
            or len(registry.encode(fixed)) > 2048):
        raise ValueError('Use up to 16 fixed arguments separate from the query, item ID and cursor.')
    for name, value in fixed.items():
        if (_argument(tool, name) not in ('string', 'integer', 'boolean', 'number')
                or type(value) not in (str, bool, int)
                or isinstance(value, str) and (not value.isprintable() or _CREDENTIAL.search(value))):
            raise ValueError('Use fixed text, integers or booleans. Keep credentials in the original source.')
    from jsonschema import Draft202012Validator
    from referencing import Registry
    # Validate static arguments without dereferencing external schemas. Dynamic
    # fields are checked against the full schema immediately before dispatch.
    schema = tool['input_schema']
    if not set(schema.get('required', [])) <= {*fixed, request['argument']}:
        raise ValueError('Supply the other required inputs as fixed arguments. Cursor inputs must be optional.')
    try:
        for name, value in fixed.items():
            Draft202012Validator(schema['properties'][name], registry=Registry()).validate(value)
    except Exception:
        raise ValueError('Fixed argument values must match the selected tool schema.') from None
    return dict(result, fixed=fixed)


def manage(runtime, operation, data, admin):
    store = runtime.store
    if operation not in OPERATIONS or not runtime.enabled or store.demo or data.get('confirm') is not True:
        raise ValueError('Open your local Hitch owner window and confirm this new mapped account.')
    if set(data) - {'confirm', 'source', 'label', 'identity', 'search', 'read'}:
        raise ValueError('Unexpected account mapping settings')
    source = data.get('source')
    if not isinstance(source, str):
        raise ValueError('Select an installed source.')
    label = registry.check_label(data.get('label'))
    identity = registry.check_label(data.get('identity'))
    if _CREDENTIAL.search(label) or _CREDENTIAL.search(identity):
        raise ValueError('Keep credentials out of labels.')
    account = registry.key()
    with store.db() as db:
        db.execute('BEGIN IMMEDIATE')
        config, tools = _source(store, db, source)
        # Keep secrets in one source. No literal credential in projected
        # fields, labels, arguments or the encrypted mapping.
        tool_sources._check_secrets(config, data)
        if admin and (admin in (label, identity) or len(admin) >= 8 and admin in registry.encode(data)):
            raise ValueError('Do not include a Hitch credential in a mapping.')
        operations = {'search': _operation('search', data.get('search'), config, tools)}
        if 'read' in data:
            operations['read'] = _operation('read', data['read'], config, tools)
        value = dict(source=source, binding=_binding(config), operations=operations)
        secret = registry.seal(store, 'mapping:' + account, value)
        try:
            db.execute('INSERT INTO accounts VALUES(?,?,?,?,?,?,?)',
                       (account, PROVIDER, label, identity, 'live', registry.encode(list(operations)), secret))
        except sqlite3.IntegrityError:
            raise ValueError('Choose a distinct identity for this mapped account.') from None
        db.execute("INSERT INTO audit(grant_id,account_id,event,outcome) VALUES('owner',?,'connect','ok')", (account,))
    return dict(id=account, capabilities=list(operations))


def _lookup(store, grant, account, op):
    if not store.local_extensions or store.demo or op not in ('search', 'read'):
        raise Denied(_UNAVAILABLE)
    with store.db() as db:
        db.execute('BEGIN')
        if grant is not None:
            access = requests.permitted(db, grant)
            if account['id'] not in grant['accounts'] or op not in grant['permissions']:
                raise Denied(_DENIED)
        row = db.execute("SELECT * FROM accounts WHERE id=? AND provider=? AND mode='live'",
                         (account['id'], PROVIDER)).fetchone()
        if not row or op not in json.loads(row['capabilities']):
            raise Denied(_UNAVAILABLE)
        mapping = registry.open_data(store, 'mapping:' + row['id'], row['secret'])
        spec = mapping['operations'][op]
        if grant is not None and access.get('tools', {}).get(spec['tool']) != 'allow':
            raise Denied(_DENIED)
        config, tools = _source(store, db, mapping['source'])
        tool = _eligible(config, tools, spec['tool'])
        if mapping['binding'] != _binding(config) or spec['signature'] != tool['signature']:
            raise Denied(_UNAVAILABLE)
    return mapping['source'], config, tool, spec


def capabilities(store, grant, account):
    result = []
    for operation in ('search', 'read'):
        try:
            _lookup(store, grant, account, operation)
        except Exception:
            continue
        result.append(operation)
    return result


def diagnose(store, account):
    if capabilities(store, None, account) != json.loads(account['capabilities']):
        return dict(status='unavailable', message=_UNAVAILABLE)
    return dict(status='ok', message='The installed read-only tool definitions match. '
                'No request was sent. The account identity is your label.')


def _scalar(value, field_type):
    if field_type == 'integer':
        if not re.fullmatch(r'-?(?:0|[1-9][0-9]{0,17})', str(value)):
            raise ProviderError('Expected a numeric item ID or cursor.')
        return int(value)
    return str(value)


def _native(value):
    if type(value) not in (int, str):
        raise ProviderError(_INVALID)
    value = str(value)
    if (not value.strip() or len(value) > 1024 or not value.isprintable()
            or _CREDENTIAL.search(value)):
        raise ProviderError(_INVALID)
    return value


def _project(data, fields, op, can_read):
    def field(name, size):
        value = _get(data, fields[name]) if name in fields else None
        if not isinstance(value, str) or _CREDENTIAL.search(value):
            return ''
        return value[:size].strip()
    result = dict(kind='record', native_id=_native(_get(data, fields['native_id'])), title=field('title', 512))
    if not result['title']:
        raise ProviderError(_INVALID)
    for name in ('sender', 'date'):
        if value := field(name, 256):
            result[name] = value
    if can_read:
        body = field('summary', 220 if op == 'search' else 64000)
        if op == 'read' and not body:
            raise ProviderError(_INVALID)
        result['_snippet' if op == 'search' else 'summary'] = body
        url = field('url', 2048)
        if url:
            try:
                result['url'] = public_url(url)
            except ValueError:
                pass
    return result


def _invoke(store, grant, account, op, value, cursor=None):
    if grant is None:
        raise Denied(_DENIED)
    try:
        source, config, tool, spec = _lookup(store, grant, account, op)
        args = dict(spec['fixed'])
        name = spec['argument']
        args[name] = _scalar(value, _argument(tool, name))
        if cursor is not None:
            if not spec.get('cursor_arg'):
                raise ProviderError('This mapping has no cursor.')
            name = spec['cursor_arg']
            args[name] = _scalar(_native(cursor), _argument(tool, name))
        tool_sources.validate_arguments(tool, args)
        config = tool_oauth.prepare(store, source, config)

        def verify(*ignored):
            # MCP lists tools before dispatch. Recheck after that handshake,
            # after each progress event, and again before returning any fields.
            _lookup(store, grant, account, op)

        verify()
        reply = tool_sources.invoke(config, tool, args, emit=verify, cancel=threading.Event())
        verify()
        data = reply.get('data')
        if data is None:
            data = json.loads(reply.get('text', ''))
        if not isinstance(data, (dict, list)):
            raise ProviderError(_INVALID)
        return data, spec
    except (Denied, ProviderError):
        raise
    except Exception:
        # Never expose arbitrary errors, raw payloads, schema snippets or paths.
        raise ProviderError('Mapped tool unavailable. Check the source, permissions and field selections.') from None


def search(store, grant, account, query, cursor):
    data, spec = _invoke(store, grant, account, 'search', query, cursor)
    entries = _get(data, spec['items'])
    if not isinstance(entries, list) or len(entries) > 100:
        raise ProviderError('Expected at most 100 mapped results. Check the list path or narrow the search.')
    can_read = 'read' in capabilities(store, grant, account)
    items = [_project(entry, spec['fields'], 'search', can_read) for entry in entries]
    next_cursor = _get(data, spec['cursor_path']) if spec.get('cursor_path') else None
    if next_cursor is not None and next_cursor != '':
        next_cursor = _native(next_cursor)
    return items, next_cursor


def read(store, grant, account, native):
    data, spec = _invoke(store, grant, account, 'read', _native(native))
    item = _project(_get(data, spec['items']), spec['fields'], 'read', True)
    if item['native_id'] != native:
        raise Denied('The mapped tool returned a different item.')
    return item
