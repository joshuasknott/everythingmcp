"""Hitch agent adapters. Call these from a broker worker, never the HTTP event loop."""
import json
import threading

from .acp import acp_call
from .docker_acp import docker_call
from .endpoints import endpoint
from .models import model_call
from .profiles import AgentCancelled, AgentError, CATALOG, public_profile, validate_profile

__all__ = ['AgentCancelled', 'AgentError', 'CATALOG', 'DISCOVERABLE', 'OWNER_ENDPOINTS',
           'owner_endpoint', 'public_profile', 'validate_profile',
           'run_agent', 'probe_profile']

DISCOVERABLE = ('acp', 'docker_acp', 'local_chat', *(p['kind'] for p in CATALOG if p.get('discovery')))
OWNER_ENDPOINTS = ('local_chat', *(p['kind'] for p in CATALOG if p.get('endpoint')))


def owner_endpoint(profile):
    """Owner-only probe confirmation details, kept out of grant catalogues."""
    if profile['kind'] == 'local_chat':
        return {'port': profile['port']}
    return {'endpoint': endpoint(profile)}


def _check_output(result, profile, servers):
    # A broken adapter might echo a raw launch environment or API key. This
    # catches verbatim reflections only. Local programs must still be trusted.
    secrets = [profile.get('api_key', ''), *profile.get('env', {}).values()]
    secrets.extend(value['value'] for server in servers for value in server.get('env', []))
    try:
        payload = json.dumps(result, ensure_ascii=False, allow_nan=False)
        payload.encode()
    except (ValueError, TypeError):
        raise AgentError('The provider returned an invalid result') from None
    if any(len(value) >= 8 and json.dumps(value, ensure_ascii=False)[1:-1] in payload for value in secrets):
        raise AgentError('The agent reflected a private configuration value. Result withheld.')
    return result


def run_agent(profile, prompt, *, emit, cancel, mcp_servers=()):
    """Execute a single task with exactly the owner-selected profile and bridges."""
    profile = validate_profile(profile)
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 256_000:
        raise ValueError('Use a non-empty agent request of up to 256,000 characters')
    if cancel.is_set():
        raise AgentCancelled('Cancelled before dispatch')
    if profile['kind'] == 'acp':
        result = acp_call(profile, prompt, emit, cancel, mcp_servers)
    elif profile['kind'] == 'docker_acp':
        if mcp_servers:
            raise AgentError('Offline Docker profiles cannot receive shared tools')
        result = docker_call(profile, prompt, emit, cancel)
    else:
        if mcp_servers:
            raise AgentError('This model API profile does not accept delegated MCP tools')
        result = model_call(profile, prompt, emit, cancel)
    if cancel.is_set():
        raise AgentCancelled('Agent turn cancelled')
    return _check_output(result, profile, mcp_servers)


def probe_profile(profile):
    """Check a configured profile on explicit request, without a generation."""
    profile = validate_profile(profile, discovering=True)
    profile['timeout'] = min(profile['timeout'], 30)
    args = (profile, None, lambda kind, detail: None, threading.Event())
    try:
        if profile['kind'] == 'acp':
            result = acp_call(*args, ())
        elif profile['kind'] == 'docker_acp':
            result = docker_call(*args)
        else:
            result = model_call(*args)
        return _check_output(result, profile, ())
    except AgentError as exc:
        return dict(ok=False, message=str(exc), model='', models=[], auth_methods=[])
