"""One-shot API calls. No remote tools, retries, ambient cookies or saved conversations."""
import asyncio
import json
from urllib.parse import quote

import httpx

from .profiles import AgentCancelled, AgentError, api_model_id, valid_id


async def _json(client, method, path, body=None):
    async with client.stream(method, path, json=body) as response:
        if response.status_code != 200:
            raise AgentError({
                400: 'Provider rejected the model or request. Check the model and output limit.',
                401: 'Provider sign-in failed. Reconnect this profile with a valid API key.',
                403: 'The API key lacks access. Check model and project permissions.',
                404: 'The selected model or endpoint is unavailable for this profile.',
                429: 'Provider quota or rate limit reached. Check spending limits before retrying.',
            }.get(response.status_code, 'Provider request failed. Check service health.'))
        if response.headers.get('content-encoding', 'identity').lower() != 'identity':
            raise AgentError('Unexpected provider response encoding')
        data = bytearray()
        async for part in response.aiter_bytes():
            data.extend(part)
            if len(data) > 2_000_000:
                raise AgentError('Provider response was too large')
        obj = json.loads(data)
        if not isinstance(obj, dict):
            raise AgentError('Unexpected provider response')
        return obj


def _result(reply, openai):
    if openai:
        if reply.get('status') != 'completed' or reply.get('error'):
            raise AgentError('OpenAI did not finish this request. Check usage and the output limit.')
        blocks = [block for output in reply['output']
                  if output['type'] == 'message' and output['role'] == 'assistant'
                  for block in output['content'] if block['type'] == 'output_text']
    else:
        if reply.get('stop_reason') != 'end_turn' or reply.get('role') != 'assistant':
            raise AgentError('Claude did not finish this request. Check usage and the output limit.')
        blocks = [block for block in reply['content'] if block['type'] == 'text']
    text = '\n'.join(block['text'] for block in blocks)
    if not valid_id(reply.get('model')) or not text.strip() or len(text) > 256_000:
        raise AgentError('The provider did not return a usable text response')
    usage = reply.get('usage') or {}
    counts = {k: usage[k] for k in ('input_tokens', 'output_tokens')
              if type(usage.get(k)) is int and usage[k] >= 0}
    return {'text': text, 'model': reply['model'], 'metadata': {'usage': counts}}


async def _local_chat(profile, prompt, emit, cancel):
    # The only variable part of this origin is the validated integer port.
    # Loopback servers are independent providers, never alternate destinations
    # for a hosted provider's key or a request that failed elsewhere.
    base = f"http://127.0.0.1:{profile['port']}/v1/"
    headers = {'Accept-Encoding': 'identity', 'Accept': 'application/json'}
    if profile['api_key']:
        headers['Authorization'] = 'Bearer ' + profile['api_key']
    model = profile['model']
    async with httpx.AsyncClient(base_url=base, headers=headers, trust_env=False,
                                 follow_redirects=False, timeout=profile['timeout']) as client:
        emit('progress', 'Checking local models')
        if cancel.is_set():
            raise AgentCancelled('Cancelled before local model lookup')
        entries = (await _json(client, 'GET', 'models')).get('data')
        if not isinstance(entries, list):
            raise AgentError('This server did not return a model list at /v1/models.')
        offered = list(dict.fromkeys(item['id'] for item in entries
                                    if isinstance(item, dict) and api_model_id(item.get('id'))))
        if not offered:
            raise AgentError('No usable local model IDs. Load a model with a short alias such as --alias local.')
        if profile['api_key'] in offered:
            raise AgentError('The server reflected a private value. Options withheld.')
        if model and model not in offered:
            raise AgentError('The selected model is unavailable on this local server. Check the model ID.')
        if prompt is None:
            if any(choice not in offered for choice in profile['models']):
                raise AgentError('Some allowed models are unavailable on this local server. Check the model IDs.')
            message = 'Local server listed models. No prompt was sent.'
            if len(offered) > 100:
                message = 'Showing the first 100 local models. No prompt was sent.'
            return dict(ok=True, message=message, models=offered[:100], model='', auth_methods=[])
        client.cookies.clear()
        emit('progress', 'Requesting a local model response')
        if cancel.is_set():
            raise AgentCancelled('Cancelled before local model request')
        payload = dict(model=model, messages=[{'role': 'user', 'content': prompt}],
                       max_tokens=profile['max_output_tokens'], stream=False)
        reply = await _json(client, 'POST', 'chat/completions', payload)
        if reply.get('error') or reply.get('model') != model:
            raise AgentError('The local server did not confirm the selected model in its reply.')
        choice, = reply['choices']
        answer = choice['message']
        if (choice.get('finish_reason') != 'stop' or answer.get('role') != 'assistant'
                or answer.get('tool_calls') or answer.get('function_call')):
            raise AgentError('The local model did not finish a text answer. Check the model and output limit.')
        text = answer.get('content')
        if not isinstance(text, str) or not text.strip() or len(text) > 256_000:
            raise AgentError('The local model did not return a usable text response.')
        usage = reply.get('usage') or {}
        counts = {key: usage[name] for name, key in (('prompt_tokens', 'input_tokens'),
                                                     ('completion_tokens', 'output_tokens'))
                  if type(usage.get(name)) is int and usage[name] >= 0}
        return dict(text=text, model=model, metadata={'usage': counts})


async def _call(profile, prompt, emit, cancel):
    if profile['kind'] == 'local_chat':
        return await _local_chat(profile, prompt, emit, cancel)
    openai = profile['kind'] == 'openai'
    model, limit = profile['model'], profile['max_output_tokens']
    headers = {'Authorization': 'Bearer ' + profile['api_key'], 'Accept-Encoding': 'identity',
               'Accept': 'application/json'}
    if not openai:
        headers['anthropic-version'] = '2026-10-21'
    base = 'https://api.openai.com/v1/' if openai else 'https://api.anthropic.com/v1/'
    async with httpx.AsyncClient(base_url=base, headers=headers, trust_env=False,
                                 follow_redirects=False, timeout=profile['timeout']) as client:
        emit('progress', 'Checking model access')
        if cancel.is_set():
            raise AgentCancelled('Cancelled before provider lookup')
        info = await _json(client, 'GET', 'models/' + quote(model, safe=''))
        if not valid_id(info.get('id')):
            raise AgentError('The provider did not confirm the selected model')
        ceiling = info.get('max_tokens')
        if type(ceiling) is int and 0 < ceiling < limit:
            raise AgentError('The output limit exceeds the advertised model maximum')
        if prompt is None:
            return {'ok': True, 'message': 'Provider confirmed model access. No prompt was sent.',
                    'models': [model], 'model': model, 'auth_methods': []}
        if openai:
            path = 'responses'
            payload = dict(model=model, input=prompt, max_output_tokens=limit, store=False)
        else:
            path = 'messages'
            payload = dict(model=model, messages=[{'role': 'user', 'content': prompt}], max_tokens=limit)
        # Even a successful lookup must not carry Set-Cookie state into the generation.
        client.cookies.clear()
        emit('progress', 'Requesting a model response')
        if cancel.is_set():
            raise AgentCancelled('Cancelled before model request')
        return _result(await _json(client, 'POST', path, payload), openai)


async def _bounded(profile, prompt, emit, cancel):
    async with asyncio.timeout(profile['timeout']):
        async with asyncio.TaskGroup() as group:
            pending = group.create_task(_call(profile, prompt, emit, cancel))
            while not pending.done():
                if cancel.is_set():
                    pending.cancel()
                    break
                await asyncio.wait({pending}, timeout=0.1)
        if pending.cancelled() or cancel.is_set():
            raise AgentCancelled('Stopped waiting. The provider may still finish and charge this request.')
        return pending.result()


def model_call(profile, prompt, emit, cancel):
    try:
        return asyncio.run(_bounded(profile, prompt, emit, cancel))
    except ExceptionGroup as errors:
        error = errors.exceptions[0]
        if isinstance(error, AgentError):
            raise error from None
        if isinstance(error, httpx.HTTPError):
            raise AgentError('Provider connection failed. Check service health and usage before retrying.') from None
        raise AgentError('Unexpected provider response') from None
    except TimeoutError:
        raise AgentError('Model request timed out. Check provider usage before retrying.') from None
