"""Explicit provider contracts. Only compatible APIs and A2A take owner-supplied URLs."""
import re
from urllib.parse import urlsplit


def _entry(kind, name, endpoint, guide, **extras):
    return dict(kind=kind, name=name, supports_tools=False, endpoint=endpoint,
                discovery=True, guide=guide, **extras)


# Templates are also shown on the trusted owner screen before sending credentials.
PROVIDERS = {p['kind']: p for p in (
    _entry('a2a', 'Remote agent · A2A', '{rpc_url}',
           'Use an Agent2Agent JSON-RPC service with a public agent card. Enter its HTTPS address, then check the card to confirm the task endpoint.'),
    _entry('compatible', 'OpenAI-compatible API', '{base_url}',
           'Use a trusted public HTTPS API base including its version path. This server receives the key and prompts. It must support listing models and text chat.'),
    _entry('gemini', 'Google Gemini', 'https://generativelanguage.googleapis.com/v1beta',
           'Use a Gemini API key from Google AI Studio and a text model that supports generateContent.'),
    _entry('xai', 'Grok · xAI', 'https://api.x.ai/v1',
           'Use an xAI inference key and a Grok model with Chat Completions support.'),
    _entry('deepseek', 'DeepSeek', 'https://api.deepseek.com',
           'Use a DeepSeek API key and an available chat model.'),
    _entry('mistral', 'Mistral AI', 'https://api.mistral.ai/v1',
           'Use your Mistral workspace key and a chat model.'),
    _entry('qwen', 'Qwen · Alibaba Cloud', 'https://{workspace}.{region}.maas.aliyuncs.com/compatible-mode/v1',
           'Use a Model Studio workspace ID and matching regional API key. Choose a Qwen model with non-streaming chat support.',
           regions=['ap-southeast-1', 'ap-northeast-1', 'eu-central-1', 'cn-beijing', 'cn-hongkong']),
    _entry('cohere', 'Cohere', 'https://api.cohere.com/v2',
           'Use a Cohere key with access to Chat v2.'),
    _entry('openrouter', 'OpenRouter', 'https://openrouter.ai/api/v1',
           'OpenRouter selects an upstream host for the chosen model. Hitch disables fallback providers. Review routing and privacy settings in OpenRouter.'),
    _entry('groq', 'Groq', 'https://api.groq.com/openai/v1',
           'Use a GroqCloud API key and a chat model for your organization.'),
    _entry('together', 'Together AI', 'https://api.together.ai/v1',
           'Use a Together AI key and a chat model ID including its organization.'),
    _entry('fireworks', 'Fireworks AI', 'https://api.fireworks.ai/inference/v1',
           'Choose a Fireworks serverless chat model. Your key needs access to the public Fireworks model catalogue.'),
    _entry('azure_openai', 'Azure OpenAI', 'https://{resource}.openai.azure.com/openai/v1',
           'Use an Azure OpenAI resource key. Enter the exact deployment name as model ID. A catalogue check cannot confirm a deployment name.'),
    _entry('bedrock', 'Amazon Bedrock', 'https://bedrock-runtime.{region}.amazonaws.com',
           'Use a Bedrock API key with Converse and list access. Model discovery contacts bedrock.{region}.amazonaws.com. Inference profiles can route across regions.'),
    _entry('vertex', 'Vertex AI · Gemini', 'https://{vertex_host}/v1/projects/{project}/locations/{region}/publishers/google',
           'Use a Google Cloud OAuth access token. It expires and Hitch cannot renew it. Google’s publisher list does not confirm access in your project.'),
    _entry('ollama', 'Ollama', 'http://127.0.0.1:{port}/api',
           'Use the Ollama server on this computer. Choose a downloaded text model. Disable cloud features on the server for strictly local use.', port=11434),
    _entry('lm_studio', 'LM Studio', 'http://127.0.0.1:{port}/v1',
           'Start the LM Studio local server and choose a chat model. Use an API token if required.', port=1234),
    _entry('vllm', 'vLLM', 'http://127.0.0.1:{port}/v1',
           'Use an already running vLLM server on this computer. The served model needs a chat template.', port=8000),
)}
PAID_APIS = tuple(k for k, v in PROVIDERS.items() if 'port' not in v and k != 'a2a')

# Do not permit escaped delimiters, user info, private routes, or numeric hosts.
_LABEL = r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:+@~-]*(?:/[A-Za-z0-9][A-Za-z0-9._:+@~-]*)*')


def public_url(value):
    error = 'Use a public HTTPS address without credentials, query, fragment or encoded characters'
    if not isinstance(value, str) or not 1 <= len(value) <= 512 or not re.fullmatch(r'[!-~]+', value):
        raise ValueError(error)
    try:
        parts = urlsplit(value)
        host, port = parts.hostname, parts.port
    except ValueError:
        raise ValueError(error) from None
    if (not host or len(host) > 253 or parts.scheme != 'https'
            or not re.fullmatch(rf'(?:{_LABEL}\.)+[a-z]{{2,63}}', host)
            or host.endswith(('.local', '.internal', '.localhost', '.lan', '.home', '.arpa'))
            or port is not None and port != 443 and port < 1024
            or parts.netloc.lower() != host + (f':{port}' if port else '')
            or any(mark in value for mark in '?#')
            or not re.fullmatch(r'(?:/[a-zA-Z0-9._~-]+)*/?', parts.path)
            or any(piece in ('.', '..') for piece in parts.path.split('/'))):
        raise ValueError(error)
    return 'https://' + host + (f':{port}' if port and port != 443 else '') + parts.path


def model_id(kind, value):
    if not isinstance(value, str) or len(value) > 256 or not _ID.fullmatch(value):
        return False
    if kind in ('gemini', 'vertex', 'bedrock', 'azure_openai') and '/' in value:
        return False
    if kind == 'ollama' and value.lower().endswith(('-cloud', ':cloud', '@cloud')):
        return False
    if kind == 'qwen' and not value.lower().startswith('qwen'):
        return False
    if kind == 'openrouter' and (value.lower() in ('openrouter/auto', 'openrouter/free')
                                 or '@' in value or value.lower().endswith(':online')):
        return False
    return True


def extra_fields(kind):
    return {
        'compatible': {'base_url', 'token_field'},
        'qwen': {'workspace', 'region'},
        'azure_openai': {'resource'},
        'vertex': {'project', 'region'},
        'bedrock': {'region'}
    }.get(kind, {'port'} if 'port' in PROVIDERS[kind] else set())


def settings(profile):
    kind = profile['kind']
    result = {}
    info = PROVIDERS[kind]
    if 'port' in info:
        port = profile.get('port', info['port'])
        if type(port) is not int or not 1024 <= port <= 65535:
            raise ValueError('Choose a local port from 1024 to 65535')
        result['port'] = port
    if kind == 'compatible':
        result['base_url'] = public_url(profile.get('base_url')).rstrip('/')
        field = profile.get('token_field', 'max_completion_tokens')
        if field not in ('max_completion_tokens', 'max_tokens'):
            raise ValueError('Choose the output limit parameter supported by this API')
        result['token_field'] = field
    for field in ('workspace', 'resource', 'project', 'region'):
        if field not in extra_fields(kind):
            continue
        value = profile.get(field)
        if not isinstance(value, str) or not re.fullmatch(_LABEL, value):
            raise ValueError(f'Enter a valid {field} identifier using lowercase letters, digits and hyphens')
        if field == 'region':
            if 'regions' in info and value not in info['regions']:
                raise ValueError('Choose a supported regional endpoint')
            if kind == 'bedrock' and not re.fullmatch(r'[a-z]{2}-[a-z]+-\d+', value):
                raise ValueError('Choose a commercial AWS region, for example us-east-1')
            if kind == 'vertex' and value != 'global' and not re.fullmatch(r'[a-z]+-[a-z]+\d+', value):
                raise ValueError('Choose global or a Google Cloud region, for example us-central1')
        result[field] = value
    return result


def endpoint(profile):
    info = PROVIDERS[profile['kind']]
    region = profile.get('region')
    vertex_host = ('' if region == 'global' else f'{region}-') + 'aiplatform.googleapis.com'
    return info['endpoint'].format(vertex_host=vertex_host, **profile)
