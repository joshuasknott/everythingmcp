"""Narrow projections for Hitch setup transfer. Never serialize a database row."""
import json
import re
import sqlite3

from . import agents, budgets, oauth_apps, registry, sources
from .agents import endpoints


_LOCAL = {'acp', 'docker_acp', 'stdio', 'local'}
_AGENT_KINDS = {entry['kind'] for entry in agents.CATALOG}
# Some providers accept temporary access tokens in their API-key field.
# Do not offer to copy those fields or ambiguous bearer tokens.
_KEY_PROVIDERS = set(budgets.APIS) - {'vertex', 'compatible', 'bedrock'}
_LAUNCH = {'command', 'args', 'cwd', 'home'}
_PAT = re.compile(r'(?:ghp_[A-Za-z0-9]{36}|github_pat_[a-zA-Z0-9_]{30,240})')
_SECRET_FLAG = re.compile(r'password|secret|(?:api|access)[_-]?key|token|authorization|bearer |'
                          r'(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-)[A-Za-z0-9_-]{12,}', re.I)
_SENSITIVE = {'access_token','refresh_token','api_key','client_secret','token','password','smtp_password'}


def _repeated(value, source):
    """Do not accidentally copy a key echoed into URLs, labels or arguments."""
    for key, member in source.items():
        if isinstance(member, dict):
            if _repeated(value, member):
                return True
            if key == 'env' and any(isinstance(v, str) and len(v) >= 8
                                    and registry.encode(v)[1:-1] in value for v in member.values()):
                return True
        elif (key in _SENSITIVE and isinstance(member, str) and len(member) >= 8
              and registry.encode(member)[1:-1] in value):
            return True
    return False


def _label(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 100 or not value.isprintable():
        raise ValueError('Use a recognizable portable entry label.')
    return value.strip()


def _fields(kind):
    source = sources.ADAPTERS[kind].source if kind in sources.ADAPTERS else None
    return {field.key: field for field in source.fields} if source else {}


def _password(field):
    return field.type == 'password' and field.key in ('password', 'smtp_password')


def _agent_fields(kind):
    fields = {'model', 'models', 'timeout'}
    if kind == 'acp':
        return fields | {'auth_method'}
    if kind == 'docker_acp':
        return fields | {'image'}
    if kind == 'a2a':
        return fields | {'protocol', 'rpc_url'}
    if kind == 'local_chat':
        return fields | {'port', 'max_output_tokens'}
    extra = endpoints.extra_fields(kind) if kind in endpoints.PROVIDERS else set()
    return fields | {'max_output_tokens'} | extra


def _source_fields(kind):
    if kind in ('skill', 'bundle'):
        return {'digest'}
    if kind == 'local':
        return {'timeout', 'name', 'description', 'input_schema'}
    return {'timeout', 'url'} if kind == 'http' else {'timeout'}


def _launch(raw):
    values = {k:raw[k] for k in _LAUNCH if k in raw}
    text = registry.encode(values)
    return {} if _SECRET_FLAG.search(text) or _repeated(text, raw) else values


def _entry(role, kind, label, settings, private=None, limits=None):
    return dict(role=role, kind=kind, label=_label(label), settings=settings,
                private=private or {}, limits=limits)


def _account(store, row):
    kind = row['provider']
    settings, private = {}, {}
    if row['application']:
        settings['applicationLabel'] = row['application']
    raw = json.loads(store.crypto.decrypt(row['secret'])) if row['secret'] else {}
    # OAuth grants always have a richer record. Do not move any part of it.
    if isinstance(raw, dict) and set(raw) == {'access_token'}:
        token = raw['access_token']
        if kind == 'github' and isinstance(token, str) and _PAT.fullmatch(token):
            private['pat'] = token
        elif isinstance(token, dict) and token.get('source') == kind and kind in sources.ADAPTERS:
            fields = _fields(kind)
            saved = token.get('settings', {})
            options = {}
            for name, field in fields.items():
                value = saved.get(name)
                if not isinstance(value, str):
                    continue  # machine-specific bindings are rebuilt at setup time
                if _password(field) and value and not sources.ADAPTERS[kind].source.supports_write:
                    private[name] = value
                elif field.type != 'password':
                    options[name] = value
            if options:
                settings['fields'] = options
    if _repeated(registry.encode([row['label'], settings]), raw):
        return None
    return _entry('account', kind, row['label'], settings, private)


def _connection(store, db, row):
    raw = registry.profile(store, db, row['id'])
    kind = raw['kind']
    if kind in ('demo', 'openapi', 'webhook'):
        return None
    agent = row['role'] == 'agent'
    allowed = _agent_fields(kind) if agent else _source_fields(kind)
    settings = {k:raw[k] for k in allowed if k in raw}
    if kind == 'http' and (_SECRET_FLAG.search(settings.get('url', '')) or
                           _repeated(registry.encode(settings.get('url', '')), raw)):
        settings.pop('url', None)
    if kind in _LOCAL:
        settings.update(_launch(raw))
    if _repeated(registry.encode([row['label'], settings]), raw):
        return None
    private = {}
    if agent and kind in _KEY_PROVIDERS and raw.get('api_key'):
        private['api_key'] = raw['api_key']
    limit = budgets.portable_snapshot(db, row['id'], kind) if agent else None
    return _entry(row['role'], kind, row['label'], settings, private, limit)


def collect(store, db):
    """Only explicitly typed secret fields ever become eligible for export."""
    for row in db.execute('SELECT * FROM hitch_oauth_apps ORDER BY label'):
        saved = registry.open_data(store, 'oauth:' + row['id'], row['credentials'])
        if _repeated(registry.encode(row['label']), saved):
            continue
        private = {k:saved[k] for k in ('client_id', 'client_secret')}
        yield row['id'], _entry('application', row['family'], row['label'], {}, private)
    for row in db.execute("""SELECT a.*,o.label AS application FROM accounts a
            LEFT JOIN hitch_oauth_links l ON l.account=a.id LEFT JOIN hitch_oauth_apps o ON o.id=l.application
            WHERE a.mode='live' AND a.provider NOT IN ('webhook_inbox','tool_mapping') ORDER BY a.label"""):
        entry = _account(store, row)
        if entry:
            yield row['id'], entry
    for row in db.execute('SELECT id,role,label FROM hitch_connections ORDER BY label'):
        entry = _connection(store, db, row)
        if entry:
            yield row['id'], entry


def project(item, *, credentials=False, launch=False):
    settings = {k:v for k,v in item['settings'].items() if launch or k not in _LAUNCH}
    return dict(item, private=item['private'] if credentials else {}, settings=settings)


def summary(item, identity):
    fields = item['settings']
    return dict(id=identity, role=item['role'], kind=item['kind'], label=item['label'],
                credentials=bool(item['private']), launch=bool(fields.keys() & _LAUNCH),
                limits=bool(item['limits']))


def details(item, identity):
    data = summary(item, identity)
    data['settings'] = item['settings']
    if item['limits']:
        snapshot = item['limits']
        data['policy'] = snapshot['policy']
        data['usage'] = dict(month=snapshot['month'], tasks=snapshot['tasks'],
                             usd=budgets._usd(snapshot['estimate']), provider=budgets._usd(snapshot['total']))
    return data


def _check_strings(value, admin):
    if isinstance(value, dict):
        for key, item in value.items():
            _check_strings(key, admin)
            _check_strings(item, admin)
    elif isinstance(value, list):
        for item in value:
            _check_strings(item, admin)
    elif isinstance(value, str):
        if (len(value) > 65536 or '\0' in value or admin and admin in value
                or 'emcp_' in value or 'hbridge_' in value):
            raise ValueError('Reserved credential or unsupported value in package.')


def validate(item, admin):
    """Treat even authenticated packages as untrusted, never portable authority."""
    if not isinstance(item, dict) or set(item) != {'role','kind','label','settings','private','limits'}:
        raise ValueError('Unexpected portable entry.')
    _check_strings(item, admin)
    role, kind = item['role'], item['kind']
    settings, private = item['settings'], item['private']
    if (not isinstance(kind, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,100}', kind)
            or not isinstance(settings, dict) or not isinstance(private, dict)
            or any(not isinstance(v, str) or not v or len(v) > 8192 or not v.isprintable() for v in private.values())
            or len(registry.encode(item).encode()) > 160000):
        raise ValueError('Unsupported settings.')
    if role == 'account':
        _label(item['label'])
    else:
        registry.check_label(item['label'])
    if role != 'agent' and item['limits'] is not None:
        raise ValueError('Unexpected spending settings.')
    if role == 'agent' and kind in _AGENT_KINDS:
        budgets.validate_snapshot(kind, item['limits'])
        allowed = _agent_fields(kind)
        if private and (kind not in _KEY_PROVIDERS or set(private) != {'api_key'}):
            raise ValueError('Unsupported provider key.')
        profile = {key:value for key,value in settings.items() if key not in _LAUNCH}
        if kind in ('acp','docker_acp'):
            # An executable on another platform may not be a valid path here.
            # Never test or resolve paths from a package during import.
            if not isinstance(profile.get('models'), list) or not isinstance(profile.get('model'), str):
                raise ValueError('Missing agent models.')
        else:
            agents.validate_profile(dict(profile, kind=kind, api_key=private.get('api_key', 'review-key')))
    elif role == 'source' and kind in ('http','stdio','local','skill','bundle') and not private:
        allowed = _source_fields(kind)
        if kind in ('skill', 'bundle') and not re.fullmatch('[a-f0-9]{64}', settings.get('digest','')):
            raise ValueError('Missing extension digest.')
    elif role == 'application' and kind in oauth_apps.FAMILIES:
        allowed = set()
        if private and set(private) != {'client_id','client_secret'}:
            raise ValueError('Unsupported sign-in settings.')
    elif role == 'account':
        allowed = {'applicationLabel','fields'}
        if 'applicationLabel' in settings:
            registry.check_label(settings['applicationLabel'])
        fields = _fields(kind)
        options = settings.get('fields', {})
        if (not isinstance(options, dict) or any(key not in fields or fields[key].type == 'password'
                or not isinstance(value, str) or len(value) > fields[key].limit or not value.isprintable()
                for key, value in options.items())):
            raise ValueError('Unrecognized connector settings.')
        if private and kind == 'github':
            if set(private) != {'pat'} or not _PAT.fullmatch(private['pat']):
                raise ValueError('Unsupported GitHub credential.')
        elif private and (kind not in sources.ADAPTERS or sources.ADAPTERS[kind].source.supports_write
                          or any(key not in fields or not _password(fields[key]) for key in private)):
            raise ValueError('Unsupported account credential.')
    else:
        raise ValueError('Unsupported connection type.')
    if role in ('agent', 'source') and kind in _LOCAL:
        allowed |= _LAUNCH
        if settings.keys() & _LAUNCH and not _launch(settings):
            raise ValueError('Remove inline secrets from launch arguments.')
    if set(settings) - allowed:
        raise ValueError('Unrecognized portable settings.')
    for key in settings.keys() - {'models','args','input_schema','fields','timeout','port','max_output_tokens'}:
        if not isinstance(settings[key], str) or len(settings[key]) > 8192 or not settings[key].isprintable():
            raise ValueError('Unexpected configuration text.')
    for key in ('args','models'):
        if key in settings and (not isinstance(settings[key], list) or len(settings[key]) > 128
                or any(not isinstance(x, str) or not x.isprintable() or len(x) > 8192 for x in settings[key])):
            raise ValueError('Unexpected argument list.')
    if any(type(settings[key]) is not int for key in ('timeout','max_output_tokens','port') if key in settings):
        raise ValueError('Expecting numeric settings.')
    # Even a hand-crafted archive cannot use a credential as a display label.
    public = registry.encode(dict(item, private={}))
    if any(len(secret) >= 8 and registry.encode(secret)[1:-1] in public for secret in private.values()):
        raise ValueError('Private fields must be separate from setup information.')


def _agent(store, identity, item, provided, label):
    kind = item['kind']
    allowed = {'command', 'args', 'home', 'cwd', 'env'} if kind == 'acp' else (
        {'command'} if kind == 'docker_acp' else {'api_key'})
    if set(provided) - allowed or (provided and item['private']):
        raise ValueError('Only supply missing sign-in or launch settings.')
    profile = agents.validate_profile(dict(item['settings'], kind=kind, **item['private']) | provided)
    public = agents.public_profile(profile)
    target = registry.key()
    with store.db() as db:
        db.execute('BEGIN IMMEDIATE')
        if not db.execute('DELETE FROM hitch_portable WHERE id=?', (identity,)).rowcount:
            raise ValueError('This entry has already been restored or removed.')
        if db.execute('SELECT count(*) FROM hitch_connections').fetchone()[0] >= 128:
            raise ValueError('Remove an unused connection before adding another.')
        try:
            db.execute('INSERT INTO hitch_connections VALUES(?,?,?,?,?)',
                       (target, 'agent', registry.check_label(label), registry.encode(public),
                        registry.seal(store, target, profile)))
        except sqlite3.IntegrityError:
            raise ValueError('Use a unique profile name. Existing profiles are never replaced.') from None
        budgets.restore_private(db, target, kind, item['limits'])
        db.execute("INSERT INTO audit(grant_id,event,outcome) VALUES('owner','portable_agent','connected')")
    return {'id': target}


def restore(store, identity, item, data, admin):
    role, kind = item['role'], item['kind']
    provided = data.get('provided', {})
    if not isinstance(provided, dict):
        raise ValueError('Review the supplied settings.')
    _check_strings(provided, admin)
    label = _label(data.get('label', item['label']))
    private = item['private']
    if role == 'agent':
        return _agent(store, identity, item, provided, label)
    if role == 'application':
        fields = private or provided
        if set(fields) != {'client_id','client_secret'} or (private and provided):
            raise ValueError('Enter the client ID and secret for this sign-in application.')
        result = oauth_apps.manage(store, 'oauth_app_add',
                                   dict(confirm=True, family=kind, label=label, **fields))
    elif role == 'account' and private and not provided:
        if not store.enabled(kind):
            raise ValueError('Enable this connector before restoring its settings.')
        if kind == 'github':
            account = store.connect(kind, label, private['pat'], write=False, caps=['search','read'])
        else:
            adapter = sources.ADAPTERS[kind]
            settings = {**item['settings']['fields'], **private}
            name, credential = adapter.authorize(settings, admin, store)
            account = store._save_account(kind, label, name, ['search','read'], {'access_token':credential})
        result = {'id': account}
    else:
        raise ValueError('Use the regular sign-in or connection review for this item.')
    with store.db() as db:
        db.execute('DELETE FROM hitch_portable WHERE id=?', (identity,))
    return {'id': result['id']}
