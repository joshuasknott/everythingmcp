"""Agent2Agent text delegation, JSON-RPC 1.0 and 0.3. One new context per request."""
import asyncio
from contextlib import suppress
from urllib.parse import urlsplit
from uuid import uuid4

from .endpoints import public_url
from .network import client_for, read_json
from .profiles import AgentCancelled, AgentError, valid_id


_TEXT = ('text/plain', 'text/markdown', 'text')
_METHODS = {'1.0': ('SendMessage', 'GetTask', 'CancelTask'),
            '0.3': ('message/send', 'tasks/get', 'tasks/cancel')}
_ACTIVE = {'submitted': 'Remote agent accepted the task', 'working': 'Remote agent is working'}
_FAILED = {
    'failed': 'Remote agent failed. Check its status before retrying.',
    'rejected': 'The remote agent rejected this task.',
    'auth-required': 'The agent needs additional authentication. Check sign-in outside Hitch.',
    'input-required': 'The agent needs more input. Include the missing context in a new request.',
}


def _version(value):
    if value in ('1.0', '1.0.0'):
        return '1.0'
    if value in ('0.3', '0.3.0'):
        return '0.3'


def _interfaces(card, origin):
    interfaces = []
    for item in card.get('supportedInterfaces', []):
        interfaces.append((item.get('url'), item.get('protocolBinding'), _version(item.get('protocolVersion'))))
    if _version(card.get('protocolVersion')) == '0.3':
        interfaces.append((card.get('url'), card.get('preferredTransport', 'JSONRPC'), '0.3'))
        for item in card.get('additionalInterfaces', []):
            interfaces.append((item.get('url'), item.get('transport'), '0.3'))
    seen = []
    for url, transport, version in interfaces:
        if not version or transport != 'JSONRPC':
            continue
        try:
            url = public_url(url)
        except ValueError:
            continue
        choice = dict(rpc_url=url, protocol=version)
        if urlsplit(url).netloc == origin and choice not in seen:
            seen.append(choice)
    if not seen or len(seen) > 16:
        raise AgentError('No supported same-origin A2A JSON-RPC endpoint. Check the public agent card.')
    return seen


def _auth(card, has_key):
    requirements = card.get('securityRequirements', card.get('security', []))
    if not requirements:
        return
    methods = card.get('securitySchemes', {})
    for alternative in requirements:
        required = alternative.get('schemes', alternative)
        if not required:
            return
        if len(required) == 1:
            scheme = methods.get(next(iter(required)), {})
            http = scheme.get('httpAuthSecurityScheme') or (scheme if scheme.get('type') == 'http' else {})
            if str(http.get('scheme')).lower() == 'bearer':
                if not has_key:
                    continue
                return
    raise AgentError('This agent needs authentication. Hitch supports a dedicated HTTP bearer token only.')


def _check_card(card, profile):
    for field in ('defaultInputModes', 'defaultOutputModes'):
        if not any(m in _TEXT for m in card.get(field, [])):
            raise AgentError('This agent does not advertise text input and output.')
    if any(item.get('required') for item in card.get('capabilities', {}).get('extensions', [])):
        raise AgentError('The agent requires an unsupported A2A extension.')
    candidates = _interfaces(card, urlsplit(profile['rpc_url']).netloc)
    chosen = dict(rpc_url=profile['rpc_url'], protocol=profile['protocol'])
    if chosen not in candidates:
        return dict(ok=False, message='Select a JSON-RPC endpoint and version listed by this agent.',
                    model='', models=[], auth_methods=[], interfaces=candidates)
    _auth(card, bool(profile['api_key']))
    # Do not copy provider descriptions, links or examples into the client catalogue.
    names = [item['name'] for item in card.get('skills', []) if valid_id(item.get('name'))][:12]
    message = 'Public agent card matches this endpoint. No task was started or token tested.'
    if names:
        message += ' Advertised skills · ' + ', '.join(names)
    return dict(ok=True, message=message, model='', models=[], auth_methods=[])


async def _rpc(client, profile, method, params):
    version = profile['protocol']
    request_id = str(uuid4())
    headers = {'A2A-Version': version}
    if profile['api_key']:
        headers['Authorization'] = 'Bearer ' + profile['api_key']
    result = await read_json(client, 'POST', profile['rpc_url'], {
        'jsonrpc': '2.0', 'method': _METHODS[version][method], 'id': request_id, 'params': params
    }, headers=headers)
    if (result.get('jsonrpc') != '2.0' or result.get('id') != request_id or 'error' in result
            or not isinstance(result.get('result'), dict)):
        raise AgentError('Invalid or failed A2A response. Check the remote agent before retrying.')
    return result['result']


def _send_request(prompt, version):
    parts = [{'text': prompt}]
    message = dict(messageId=str(uuid4()), role='ROLE_USER', parts=parts)
    config = dict(acceptedOutputModes=['text/plain', 'text/markdown'], historyLength=0)
    if version == '0.3':
        parts[0]['kind'] = 'text'
        message.update(role='user', kind='message')
        config['blocking'] = False
    else:
        config['returnImmediately'] = True
    return dict(message=message, configuration=config)


def _parts(source, version):
    for part in source.get('parts', []):
        if version == '0.3' and part.get('kind') != 'text':
            continue
        if (part.get('mediaType', 'text/plain') in _TEXT and isinstance(part.get('text'), str)
                and not any(field in part for field in ('url', 'file', 'data', 'raw'))):
            yield part['text']


def _message(message, version):
    if message.get('role') != ('agent' if version == '0.3' else 'ROLE_AGENT'):
        raise AgentError('No verified agent response in the remote task.')
    return list(_parts(message, version))


def _answer(texts, version):
    text = '\n'.join(texts)
    if not text.strip() or len(text) > 256_000:
        raise AgentError('The remote agent did not return a usable text answer.')
    return dict(text=text, model='', metadata=dict(protocol='A2A', version=version))


def _task(task, version, expected):
    identity = task.get('id'), task.get('contextId')
    if (not all(valid_id(v) for v in identity) or expected and identity != expected
            or version == '0.3' and task.get('kind') != 'task'):
        raise AgentError('Remote A2A task or context did not match. Polling stopped.')
    state = task['status']['state']
    if version == '1.0':
        if not state.startswith('TASK_STATE_'):
            raise AgentError('Unknown remote agent status. Check the remote service.')
        state = state.removeprefix('TASK_STATE_').lower().replace('_', '-')
    return identity, state


async def _wait(client, profile, result, emit, cancel):
    version = profile['protocol']
    if version == '1.0':
        if ('message' in result) == ('task' in result):
            raise AgentError('The agent returned an ambiguous message or task.')
        if 'message' in result:
            return _answer(_message(result['message'], version), version)
        result = result['task']
    elif result.get('kind') == 'message':
        return _answer(_message(result, version), version)
    expected = previous = state = None
    interval = 0.5
    active = False
    try:
        while True:
            expected, state = _task(result, version, expected)
            active = state in _ACTIVE or state in ('auth-required', 'input-required')
            if state == 'completed':
                texts = [text for artifact in result.get('artifacts', []) for text in _parts(artifact, version)]
                if not texts and result['status'].get('message'):
                    texts = _message(result['status']['message'], version)
                return _answer(texts, version)
            if state == 'canceled' or cancel.is_set():
                raise AgentCancelled('Remote task cancelled')
            if state not in _ACTIVE:
                raise AgentError(_FAILED.get(state, 'Unknown remote agent status. Check the remote service.'))
            if state != previous:
                emit('progress', _ACTIVE[state])
                previous = state
            await asyncio.sleep(interval)
            interval = min(interval * 1.5, 3)
            if cancel.is_set():
                raise AgentCancelled('Remote task cancelled')
            result = await _rpc(client, profile, 1, dict(id=expected[0], historyLength=0))
    finally:
        # Cancel only the task accepted for this turn. A lost POST response has
        # no trustworthy task id and never causes a resend or a guessed cancel.
        if active and (cancel.is_set() or asyncio.current_task().cancelling()
                       or state in ('auth-required', 'input-required')):
            with suppress(Exception):
                async with asyncio.timeout(2):
                    await _rpc(client, profile, 2, dict(id=expected[0]))


async def delegate(profile, prompt, emit, cancel):
    endpoint = profile['rpc_url']
    # Separate public discovery from RPC authentication. Never forward a
    # credential to the card path, an advertised alternate endpoint or a URL
    # returned in a message. Use one pinned TLS origin for the entire turn.
    async with client_for(dict(profile, api_key=''), endpoint) as client:
        emit('progress', 'Checking the public A2A agent card')
        if cancel.is_set():
            raise AgentCancelled('Cancelled before agent discovery')
        card = await read_json(client, 'GET', 'https://' + urlsplit(endpoint).netloc +
                               '/.well-known/agent-card.json', limit=512_000)
        check = _check_card(card, profile)
        if prompt is None:
            return check
        if not check['ok']:
            raise AgentError('The A2A endpoint or version changed. Review the agent card before sharing again.')
        emit('progress', 'Sending one task to the remote agent')
        if cancel.is_set():
            raise AgentCancelled('Cancelled before sending')
        result = await _rpc(client, profile, 0, _send_request(prompt, profile['protocol']))
        return await _wait(client, profile, result, emit, cancel)
