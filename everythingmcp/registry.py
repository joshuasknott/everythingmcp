"""Owner-installed connections and exact per-app sharing rules.

Connection IDs are immutable. Reinstalling a tool with the same name never
restores old grants. The public catalogue is built separately from secrets.
"""
import json
import secrets
import sqlite3


def key():
    return secrets.token_urlsafe(18)


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def seal(store, identity, value):
    return store.crypto.encrypt(encode([identity, value]).encode())


def open_data(store, identity, blob):
    binding, value = json.loads(store.crypto.decrypt(blob))
    if binding != identity:
        raise ValueError("Stored data does not match this connection or task")
    return value


def catalog(db):
    agents, tools = {}, {}
    for row in db.execute('SELECT id,role,label,public FROM hitch_connections ORDER BY label'):
        info = json.loads(row['public'])
        if row['role'] == 'agent':
            agents[row['id']] = dict(info, id=row['id'], label=row['label'])
        else:
            for tool in info['tools']:
                tools[tool['id']] = dict(tool, source_id=row['id'], label=row['label'], kind=info['kind'])
    return agents, tools


def profile(store, db, connection_id):
    row = db.execute('SELECT config FROM hitch_connections WHERE id=?', (connection_id,)).fetchone()
    if not row:
        raise ValueError('Connection unavailable')
    return open_data(store, connection_id, row['config'])


def selected(db, access):
    agents, tools = catalog(db)
    return ([dict(item, permission=access['agents'][i],
                  tools=[t for t in access.get('agent_tools', {}).get(i, []) if t in tools and not tools[t].get('direct_only')])
             for i, item in agents.items() if i in access.get('agents', {})],
            [dict(item, permission=access['tools'][i]) for i, item in tools.items() if i in access.get('tools', {})])


def validate_access(db, access):
    if access is None:
        return {}
    fields = {'agents', 'tools', 'agent_tools', 'default_agent', 'default_model'}
    if not isinstance(access, dict) or not access.keys() <= fields:
        raise ValueError('Invalid app access settings')
    agents = access.get('agents', {})
    tools = access.get('tools', {})
    shares = access.get('agent_tools', {})
    default, model = access.get('default_agent', ''), access.get('default_model', '')
    if not all(isinstance(x, dict) for x in (agents, tools, shares)) or not all(
            isinstance(x, str) for x in (default, model)):
        raise ValueError('Invalid grants or defaults')
    if any(x not in ('ask', 'allow') for x in [*agents.values(), *tools.values()]):
        raise ValueError('Choose ask or allow for each connection')
    if not shares.keys() <= agents.keys() or (default and default not in agents) or (model and not default):
        raise ValueError('Select a shared agent for tools and defaults')
    if not (agents or tools):
        return {}
    available, installed = catalog(db)
    if not agents.keys() <= available.keys() or not tools.keys() <= installed.keys():
        raise ValueError('Unknown or removed agent or tool')
    if any(policy=='allow' and installed[identity].get('requires_review') for identity,policy in tools.items()):
        raise ValueError('These tools require review every time. Choose Ask for API changes, webhooks and flagged MCP operations.')
    if model and model not in available[default].get('models', []):
        raise ValueError('Choose an allowed model for the selected agent')
    pairs = {}
    for agent, ids in shares.items():
        if (not isinstance(ids, list) or not all(isinstance(x, str) for x in ids)
                or not set(ids) <= tools.keys() or (ids and not available[agent].get('supports_tools'))):
            raise ValueError('Choose only shared tools for a compatible agent')
        if any(installed[identity].get('direct_only') for identity in ids):
            raise ValueError('This tool needs a direct, reviewed request from the app. Remove it from the agent’s tools.')
        if ids:
            pairs[agent] = sorted(set(ids))
    return dict(agents=agents, tools=tools, agent_tools=pairs, default_agent=default, default_model=model)


def check_label(label):
    if (not isinstance(label, str) or not 1 <= len(label.strip()) <= 80
            or not label.isprintable()):
        raise ValueError('Give the connection a short, recognizable name')
    return label.strip()


def install(store, role, label, config, public):
    label = check_label(label)
    connection_id = key()
    if store.team_policy is not None or (config['kind'] == 'demo') != store.demo:
        raise ValueError('Connection is unavailable in this mode')
    if role == 'source':
        public = dict(public, tools=[dict(spec, id=key()) for spec in public['tools']])
    with store.db() as db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute('SELECT COUNT(*) FROM hitch_connections').fetchone()[0] >= 128:
            raise ValueError('Remove an unused connection before adding another')
        try:
            db.execute('INSERT INTO hitch_connections VALUES(?,?,?,?,?)',
                       (connection_id, role, label, encode(public), seal(store, connection_id, config)))
        except sqlite3.IntegrityError:
            raise ValueError('Use a unique connection label') from None
        db.execute("INSERT INTO audit(grant_id,event,outcome) VALUES('owner',?,'connected')", (role,))
    return connection_id


def set_access(store, grant_id, access, expected_access=None):
    if store.team_policy is not None:
        raise ValueError('Delegation is disabled by team policy')
    with store.db() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT * FROM active_grants WHERE id=?', (grant_id,)).fetchone()
        if not row:
            raise ValueError('Grant is no longer active')
        if expected_access is not None and json.loads(row['access']) != expected_access:
            raise ValueError('Sharing changed in another window. Reopen the grant and review the new settings.')
        clean = validate_access(db, access)
        if not clean and not json.loads(row['accounts']):
            raise ValueError('Choose at least one connection or revoke the grant')
        if json.loads(row['access']) != clean:
            db.execute('UPDATE grants SET access=? WHERE id=?', (encode(clean), grant_id))
            db.execute("INSERT INTO audit(grant_id,event,outcome) VALUES(?,'sharing','changed')", (grant_id,))
    return {'ok': True}


def _without(access, retired):
    for section in ('agents', 'tools'):
        access[section] = {i: v for i, v in access[section].items() if i not in retired}
    if not (access['agents'] or access['tools']):
        return {}
    if access['default_agent'] in retired:
        access.update(default_agent='', default_model='')
    access['agent_tools'] = {i: sorted(set(ids) - retired) for i, ids in access['agent_tools'].items()
                             if i not in retired and set(ids) - retired}
    return access


def remove(store, connection_id, role):
    with store.db() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT * FROM hitch_connections WHERE id=? AND role=?',
                         (connection_id, role)).fetchone()
        if not row:
            raise ValueError('Connection unavailable')
        retired = {connection_id} | {t['id'] for t in json.loads(row['public']).get('tools', [])}
        for item in db.execute('SELECT id,accounts,access FROM grants').fetchall():
            access = json.loads(item['access'])
            if not retired.intersection([*access.get('agents', {}), *access.get('tools', {})]):
                continue
            clean = _without(access, retired)
            revoke = not (clean or json.loads(item['accounts']))
            db.execute('UPDATE grants SET access=?, revoked=MAX(revoked,?) WHERE id=?',
                       (encode(clean), int(revoke), item['id']))
        for item in db.execute('SELECT name,settings FROM profiles').fetchall():
            policy = json.loads(item['settings'])
            access = policy.get('access', {})
            if not retired.intersection([*access.get('agents', {}), *access.get('tools', {})]):
                continue
            policy['access'] = _without(access, retired)
            if not policy['accounts'] and not policy['access']:
                db.execute('DELETE FROM profiles WHERE name=?', (item['name'],))
            else:
                db.execute('UPDATE profiles SET settings=? WHERE name=?', (encode(policy), item['name']))
        db.execute('DELETE FROM hitch_connections WHERE id=?', (connection_id,))
        db.execute("INSERT INTO audit(grant_id,event,outcome) VALUES('owner',?,'removed')", (role,))
    return {'ok': True}
