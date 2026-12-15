"""Owner-defined execution profiles and their credential-free discovery view."""
from pathlib import Path
import os
import re

from .process import _path, validate_command
from . import endpoints


CATALOG = [
    {'kind': 'acp', 'name': 'Agent Client Protocol', 'supports_tools': True,
     'guide': 'Use a trusted local ACP v1 executable with its own login and working folder.'},
    {'kind': 'docker_acp', 'name': 'Offline ACP in Docker', 'supports_tools': False,
     'guide': 'Use a trusted local Linux image that runs an ACP v1 agent from its entry point. Each session starts offline without host folders, credentials or shared tools.'},
    {'kind': 'openai', 'name': 'OpenAI Responses', 'supports_tools': False, 'discovery': True,
     'guide': 'Use an API project key with model access. This bills the API project separately from Codex.'},
    {'kind': 'anthropic', 'name': 'Claude Messages', 'supports_tools': False, 'discovery': True,
     'guide': 'Use a Claude Developer API key scoped to one workspace and a model available there.'},
    {'kind': 'local_chat', 'name': 'Local model', 'supports_tools': False,
     'guide': 'Use a trusted llama.cpp-compatible server on this computer. The server controls how it handles your prompts.'},
    *endpoints.PROVIDERS.values(),
]


class AgentError(Exception):
    """A bounded, user-facing error. Never include provider bodies, stderr or secrets."""


class AgentCancelled(AgentError):
    """The requester or agent cancelled this turn."""


def _integer(value, low, high, label):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f'Use a whole number from {low} to {high} for {label}')
    return value


def valid_id(value):
    return (isinstance(value, str) and 0 < len(value) <= 256 and value.isprintable()
            and value.strip() == value)


def api_model_id(value):
    return isinstance(value, str) and bool(re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._:-]{0,255}', value))


def validate_profile(profile, *, discovering=False):
    if not isinstance(profile, dict) or profile.get('kind') not in tuple(p['kind'] for p in CATALOG):
        raise ValueError('Choose a supported agent or model provider')
    kind = profile['kind']
    acp = kind == 'acp'
    provider = endpoints.PROVIDERS.get(kind, {})
    local = kind == 'local_chat' or 'port' in provider
    fields = {'command', 'args', 'env', 'cwd', 'home', 'auth_method'} if acp else {'api_key', 'max_output_tokens'}
    if kind == 'docker_acp':
        fields = {'command','image'}
    if local:
        fields.add('port')
    if provider:
        fields.update(endpoints.extra_fields(kind))
    if kind == 'a2a':
        fields = {'rpc_url', 'protocol', 'api_key'}
    if set(profile) - fields - {'kind', 'model', 'models', 'timeout'}:
        raise ValueError('Unexpected fields for this agent profile')
    model = profile.get('model', '')
    models = profile.get('models', [])
    can_omit_model = acp or kind in ('docker_acp', 'a2a') or discovering
    if (not isinstance(models, list) or len(models) > 100 or any(not valid_id(m) for m in models)
            or not (valid_id(model) or can_omit_model and model == '' and not models)):
        raise ValueError('Choose a default model and up to 100 allowed model IDs')
    if models and model not in models:
        raise ValueError('Include the default model in the allowed models')
    timeout = _integer(profile.get('timeout', 180), 1, 3600, 'timeout in seconds')
    result = dict(kind=kind, model=model, models=list(dict.fromkeys(models or ([model] if model else []))),
                  timeout=timeout)
    if kind == 'docker_acp':
        command, image = profile.get('command'), profile.get('image')
        validate_command(command, [], {}, '')
        if not isinstance(command,str) or Path(command).name.lower() != ('docker.exe' if os.name=='nt' else 'docker'):
            raise ValueError('Choose the absolute path to your trusted Docker CLI')
        if (not isinstance(image,str) or len(image)>384 or not re.fullmatch(
                r'(?:[a-z0-9][a-z0-9.-]*(?::[0-9]+)?(?:/[a-z0-9][a-z0-9._-]*)*@)?sha256:[a-f0-9]{64}',image)):
            raise ValueError('Use a local sha256 image ID or a repository pinned with @sha256 and 64 lowercase hex digits')
        result.update(command=command,image=image)
    elif acp:
        command = profile.get('command')
        args, env = profile.get('args', []), profile.get('env', {})
        cwd, home = profile.get('cwd', ''), profile.get('home', '')
        if not all(isinstance(x, str) for x in (command, cwd, home)):
            raise ValueError('Use string paths for the executable, working folder and profile home')
        validate_command(command, args, env, cwd)
        if home:
            _path(home, 'the agent home directory')
        method = profile.get('auth_method', '')
        if method != '' and not valid_id(method):
            raise ValueError('Use an advertised authentication method ID')
        result.update(command=command, args=args.copy(), env=env.copy(), cwd=cwd, home=home, auth_method=method)
    else:
        if kind == 'a2a':
            if result['models']:
                raise ValueError('A2A agents choose their own model')
            protocol = profile.get('protocol', '1.0')
            if protocol not in ('1.0', '0.3'):
                raise ValueError('Choose a supported A2A JSON-RPC version')
            result.update(rpc_url=endpoints.public_url(profile.get('rpc_url')), protocol=protocol)
        elif provider:
            result.update(endpoints.settings(profile))
            if any(not endpoints.model_id(kind, m) for m in result['models']):
                raise ValueError('Use exact model IDs supported by this provider')
        elif any(not api_model_id(m) for m in result['models']):
            raise ValueError('Use exact API model IDs')
        if kind == 'local_chat':
            result['port'] = _integer(profile.get('port', 8080), 1024, 65535, 'local server port')
        key = profile.get('api_key', '')
        if (not isinstance(key, str) or (not local and kind != 'a2a' and not key) or not re.fullmatch(r'[!-~]{0,4096}', key)
                or key.startswith(('emcp_', 'hitch_', 'hbridge_'))):
            raise ValueError('Use a separate provider API key')
        if key and any(key == m or len(key) >= 8 and key in m for m in result['models']):
            raise ValueError('Do not use a provider credential as a model ID')
        result['api_key'] = key
        if kind != 'a2a':
            result['max_output_tokens'] = _integer(profile.get('max_output_tokens', 2048), 16, 64000,
                                                   'maximum output tokens')
    return result


def public_profile(profile):
    """Project only non-sensitive capability fields, never profile paths or arguments."""
    public = {k: profile[k] for k in ('kind', 'model', 'models', 'timeout', 'max_output_tokens', 'protocol')
              if k in profile}
    return {**public, 'supports_tools': profile['kind'] == 'acp'}
