"""Normalise provider catalogues without copying arbitrary provider data into the UI."""
from urllib.parse import urlsplit

from .endpoints import model_id
from .network import client_for, read_json
from .profiles import AgentError, api_model_id


def _offer(choices, kind, name, *ceilings):
    valid = (api_model_id(name) if kind in ('openai', 'anthropic') else model_id(kind, name))
    if valid:
        ceilings = [n for n in ceilings if type(n) is int and n > 0]
        choices[name] = min(ceilings) if ceilings else None


def _chat_models(kind, doc):
    choices = {}
    rows = doc if isinstance(doc, list) else doc['data']
    for row in rows:
        if not isinstance(row, dict):
            continue
        if row.get('active') is False or (row.get('capabilities') or {}).get('completion_chat') is False:
            continue
        if kind == 'together' and row.get('type', 'chat') != 'chat':
            continue
        if kind == 'openrouter':
            modes = (row.get('architecture') or {}).get('output_modalities', ['text'])
            if 'text' not in modes or 'max_tokens' not in row.get('supported_parameters', ['max_tokens']):
                continue
        _offer(choices, kind, row.get('id'), row.get('max_output_tokens'), row.get('max_completion_tokens'),
               row.get('max_tokens'), (row.get('top_provider') or {}).get('max_completion_tokens'))
    return choices


async def _fireworks(client, model):
    choices = {}
    params = {'pageSize': 200}
    for _ in range(5):
        result = await read_json(client, 'GET', 'https://api.fireworks.ai/v1/accounts/fireworks/models',
                                 params=params)
        for row in result.get('models', []):
            if row.get('supportsServerless') and row.get('state', 'READY') == 'READY':
                _offer(choices, 'fireworks', row.get('name'))
        token = result.get('nextPageToken')
        if not token or model in choices or (not model and len(choices) >= 100):
            break
        if not isinstance(token, str) or len(token) > 4096:
            raise AgentError('Invalid provider page token')
        params['pageToken'] = token
    return choices


async def _bedrock(profile):
    choices = {}
    # The control plane and runtime are distinct AWS service origins.
    host = f"https://bedrock.{profile['region']}.amazonaws.com"
    async with client_for(profile, host) as client:
        result = await read_json(client, 'GET', 'foundation-models', params={'byOutputModality': 'TEXT'})
        for row in result.get('modelSummaries', []):
            if ('TEXT' in row.get('inputModalities', []) and 'TEXT' in row.get('outputModalities', [])
                    and 'ON_DEMAND' in row.get('inferenceTypesSupported', [])):
                _offer(choices, 'bedrock', row.get('modelId'))
        params = {'maxResults': 100}
        for _ in range(5):
            result = await read_json(client, 'GET', 'inference-profiles', params=params)
            for row in result.get('inferenceProfileSummaries', []):
                if row.get('status') == 'ACTIVE':
                    _offer(choices, 'bedrock', row.get('inferenceProfileId'))
            token = result.get('nextToken')
            if not token or profile['model'] in choices:
                break
            if not isinstance(token, str) or len(token) > 4096:
                raise AgentError('Invalid provider page token')
            params['nextToken'] = token
    return choices


async def _list(profile, client):
    kind = profile['kind']
    choices = {}
    if kind == 'ollama':
        doc = await read_json(client, 'GET', 'tags')
        for row in doc['models']:
            if not row.get('remote_host') and not row.get('remote_model'):
                _offer(choices, kind, row.get('model') or row.get('name'))
    elif kind == 'gemini':
        doc = await read_json(client, 'GET', 'models', params={'pageSize': 1000})
        for row in doc['models']:
            if 'generateContent' in row.get('supportedGenerationMethods', []):
                _offer(choices, kind, row['name'].removeprefix('models/'), row.get('outputTokenLimit'))
    elif kind == 'vertex':
        host = urlsplit(str(client.base_url)).netloc
        path = 'https://' + host + '/v1beta1/publishers/google/models'
        doc = await read_json(client, 'GET', path, params={'pageSize': 100})
        for row in doc.get('publisherModels', []):
            name = row['name'].removeprefix('publishers/google/models/')
            if name.startswith('gemini-'):
                _offer(choices, kind, name)
    elif kind == 'cohere':
        doc = await read_json(client, 'GET', 'https://api.cohere.com/v1/models',
                              params={'endpoint': 'chat', 'page_size': 1000})
        for row in doc['models']:
            if 'chat' in row.get('endpoints', ['chat']) and not row.get('is_deprecated'):
                _offer(choices, kind, row['name'])
    elif kind == 'qwen':
        host = urlsplit(str(client.base_url)).netloc
        params = {'name': 'qwen', 'page_size': 100}
        if profile['model']:
            params = {'model': profile['model']}
        doc = await read_json(client, 'GET', 'https://' + host + '/api/v1/models', params=params)
        for row in doc['output']['models']:
            _offer(choices, kind, row.get('model'), (row.get('model_info') or {}).get('max_output_tokens'))
    elif kind == 'fireworks':
        choices = await _fireworks(client, profile['model'])
    elif kind == 'bedrock':
        choices = await _bedrock(profile)
    else:
        path = 'models/user' if kind == 'openrouter' else 'models'
        doc = await read_json(client, 'GET', path, allow_list=kind == 'together',
                              limit=8_000_000 if kind == 'openrouter' else 2_000_000)
        choices = _chat_models(kind, doc)
    return choices


async def check(profile, client, *, discovery):
    kind, model = profile['kind'], profile['model']
    choices = await _list(profile, client)
    if profile.get('api_key') in choices:
        raise AgentError('The server reflected a private value. Options withheld.')
    if not choices:
        raise AgentError('No usable models were listed. Check the endpoint, credentials and model permissions.')
    if kind == 'azure_openai':
        # The resource catalogue lists models, not deployment names.
        return dict(ok=True, model='', models=[], auth_methods=[],
                    message='Azure returned its catalogue. Enter the deployment name manually. '
                            'This check cannot verify a deployment. No prompt was sent.')
    if model and model not in choices and kind != 'vertex':
        raise AgentError('The selected model was not listed. Check its exact ID and model access.')
    if choices.get(model) and profile['max_output_tokens'] > choices[model]:
        raise AgentError('The output limit exceeds the advertised model maximum')
    if not discovery:
        return
    if 'port' in profile and any(item not in choices for item in profile['models']):
        raise AgentError('Some allowed models are unavailable on this local server. Check the model IDs.')
    if kind == 'vertex':
        message = 'Google returned its publisher catalogue. Verify the exact model ID and project access separately.'
    elif kind == 'bedrock':
        message = 'AWS listed models and inference profiles. Verify Converse access and region routing separately.'
    else:
        message = 'The provider listed models. Check text generation support before sharing.'
    if len(choices) > 100:
        message += ' Showing the first 100 results.'
    return dict(ok=True, model=model if model in choices else '', models=list(choices)[:100],
                auth_methods=[], message=message + ' No prompt was sent.')
