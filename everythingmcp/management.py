"""Management requests. No bearer used by MCP is accepted on these routes."""
import hmac
import json

from . import agents, api_tools, clients, directories, events, extensions, mappings, oauth_apps, registry, samples, tool_login, tool_oauth, tool_sources


OPERATIONS = {
    *tool_login.OPERATIONS, *oauth_apps.OPERATIONS, *extensions.OPERATIONS, *directories.OPERATIONS,
    *api_tools.OPERATIONS, *mappings.OPERATIONS, 'events',
    'add_agent', 'probe_agent', 'remove_agent', 'add_source', 'probe_source', 'remove_source',
    'set_access', 'demo_setup', 'task_decision', 'discover_agent',
    'agent_budget', 'set_agent_budget', 'connect_source_account', 'client_transfer', 'portable', 'connection_library',
}


def source_accounts(store):
    if not store.local_extensions:
        return []
    from . import sources
    return [v for v in sources.catalogue() if not v['supports_write'] or store.live_writes]


def local_accounts(store):
    if not store.local_extensions:
        return []
    from .office import SERVICES
    return (source_accounts(store) + [dict(id=key, name=service.name) for key, service in SERVICES.items()]
            + [events.definition(), dict(id=mappings.PROVIDER,name='Tool mapping')])


def snapshot(runtime):
    if not runtime.enabled:
        return dict(enabled=False, configurable=False, agents=[], tools=[], tasks=[])
    with runtime.store.db() as db:
        profiles, tools = registry.catalog(db)
        skipped_tools = {}
        for row in db.execute("SELECT id,public FROM hitch_connections WHERE role='source'"):
            skipped = json.loads(row['public']).get('skipped')
            if skipped:
                skipped_tools[row['id']] = skipped
        signins = {}
        for source in {tool['source_id'] for tool in tools.values() if tool['kind'] == 'http'}:
            auth = registry.profile(runtime.store, db, source).get('oauth')
            if auth:
                signins[source] = dict(issuer=auth['issuer'], scope=auth['scope'], expires=auth['expires'],
                                       renewable=bool(auth['refresh_token']))
        for row in db.execute('SELECT id,policy FROM hitch_limits'):
            policy = json.loads(row['policy'])
            if row['id'] in profiles:
                profiles[row['id']]['limits'] = {k:policy[k] for k in ('route','tier','monthly_tasks')}
        # Only the owner needs the endpoint for a probe confirmation.
        # This must not become part of the shared model catalogue.
        for identity, agent in profiles.items():
            if agent['kind'] in agents.OWNER_ENDPOINTS:
                agent.update(agents.owner_endpoint(registry.profile(runtime.store, db, identity)))
    if not hasattr(runtime, 'installed'):
        runtime.installed = {} if runtime.store.demo else clients.installed_agents()
    return dict(enabled=True, configurable=not runtime.store.demo, installed=runtime.installed,
                connection_library=bool(runtime.store.local_extensions and not runtime.store.demo),
                events=events.summary(runtime.store) if runtime.store.local_extensions else None,
                agents=list(profiles.values()),
                tools=list(tools.values()), tool_signins=signins, skipped_tools=skipped_tools, tasks=runtime.owner_tasks(), providers=agents.CATALOG)


def _credentials(value, admin):
    if isinstance(value, dict):
        for v in value.values():
            _credentials(v, admin)
    elif isinstance(value, list):
        for v in value:
            _credentials(v, admin)
    elif isinstance(value, str) and (hmac.compare_digest(value.encode(), admin.encode())
            or value.startswith(('emcp_', 'hbridge_', 'hevt_'))):
        raise ValueError('Do not give a Hitch credential to a provider or command')


def manage(runtime, operation, data, admin):
    if not runtime.enabled:
        raise ValueError('Open your local Hitch service to manage agents and tools')
    store = runtime.store
    if operation in ('agent_budget','set_agent_budget'):
        from . import budgets
        return budgets.manage(store, data, save=operation == 'set_agent_budget')
    if operation == 'demo_setup':
        return samples.setup(store)
    if operation == 'task_decision':
        return runtime.decide(data['id'], data['decision'])
    if operation == 'set_access':
        if data.get('confirm') is not True:
            raise ValueError('Confirm these sharing changes first')
        return registry.set_access(store, data['id'], data['access'], data.get('expected_access'))
    role = operation.split('_')[-1]
    if operation.startswith('remove_'):
        return registry.remove(store, data['id'], role)
    if data.get('confirm') is not True:
        raise ValueError('Review and confirm this connection before launching it')
    if operation.startswith('probe_'):
        with store.db() as db:
            row = db.execute('SELECT public FROM hitch_connections WHERE id=? AND role=?',
                             (data['id'], role)).fetchone()
            if not row:
                raise ValueError('Connection unavailable')
            public = json.loads(row['public'])
            config = registry.profile(store, db, data['id'])
        if store.demo or config['kind'] == 'demo':
            return dict(ok=True, message='Synthetic connection ready. No external requests.')
        if role == 'agent':
            return agents.probe_profile(config)
        try:
            result = tool_sources.discover(tool_oauth.prepare(store, data['id'], config))
        except tool_sources.ToolError as exc:
            return dict(ok=False, message=str(exc))
        matches = {t['signature'] for t in result['tools']} == {t['signature'] for t in public['tools']}
        if not matches:
            return dict(ok=False, message='The tool list has changed. Review it and reconnect this source.')
        if config['kind'] in ('openapi','webhook'):
            return dict(ok=True, message='Saved API definition verified. No request sent.')
        if config['kind'] == 'skill':
            return dict(ok=True, message='Saved instructions are readable. No scripts executed.')
        return dict(ok=True, message='Local command found. No call made.' if config['kind'] == 'local'
                    else 'MCP connection ready. Installed definitions match.')
    if store.demo:
        raise ValueError('External connections are disabled in demo mode')
    _credentials(data, admin)
    if operation == 'connection_library':
        from . import presets
        return presets.catalogue(runtime)
    if operation in mappings.OPERATIONS:
        return mappings.manage(runtime, operation, data, admin)
    if operation == 'events':
        return events.manage(runtime, data, admin)
    if operation in api_tools.OPERATIONS:
        return api_tools.manage(runtime, operation, data, admin)
    if operation in directories.OPERATIONS:
        return directories.manage(runtime, operation, data)
    if operation in extensions.OPERATIONS:
        return extensions.manage(runtime, operation, data, admin)
    if operation == 'portable':
        from . import portable
        return portable.manage(runtime, data, admin)
    if operation == 'client_transfer':
        from . import client_transfer
        return client_transfer.manage(runtime, data, admin)
    if operation in oauth_apps.OPERATIONS:
        return oauth_apps.manage(store, operation, data)
    if operation == 'connect_source_account':
        from . import sources
        return sources.connect(store, data, admin)
    if operation in tool_login.OPERATIONS:
        return tool_login.manager(runtime).manage(operation, data)
    if operation == 'discover_agent':
        # Probe the proposed launch settings without applying any model choice.
        # In particular, an obsolete typed ID must not block rediscovery.
        profile = data.get('profile')
        if not isinstance(profile, dict) or profile.get('kind') not in agents.DISCOVERABLE:
            raise ValueError('Choose a provider that supports discovery')
        config = agents.validate_profile({**profile, 'model': '', 'models': []}, discovering=True)
        result = agents.probe_profile(config)
        # The adapter catches reflected secrets in replies. Also withhold a
        # short variable (such as a PIN) returned verbatim as a selectable ID.
        offered = {result.get('model'), *result.get('models', []), *result.get('auth_methods', [])}
        if any(value and value in offered for value in [config.get('api_key'), *config.get('env', {}).values()]):
            return dict(ok=False, message='The agent reflected a private value. Options withheld.')
        return result
    label = registry.check_label(data['label'])
    if operation == 'add_agent':
        config = agents.validate_profile(data['profile'])
        public = agents.public_profile(config)
        identity = registry.install(store, role, label, config, public)
        return dict(public, id=identity, label=label)
    if operation == 'add_source':
        config = tool_sources.validate_config(data['config'])
        public = tool_sources.discover(config)
        identity = registry.install(store, role, label, config, public)
        with store.db() as db:
            tools = registry.catalog(db)[1]
        return dict(id=identity, tools=[t for t in tools.values() if t['source_id']==identity])
    raise ValueError('Unknown management operation')
