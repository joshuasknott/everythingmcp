"""Single-turn, text-only inference. Never infer tool permissions or replay a call."""
from urllib.parse import quote

from .catalogue import check
from .endpoints import endpoint
from .network import client_for, read_json
from .profiles import AgentCancelled, AgentError, valid_id


def _request(profile, prompt):
    kind, model, cap = profile['kind'], profile['model'], profile['max_output_tokens']
    messages = [dict(role='user', content=prompt)]
    if kind in ('gemini', 'vertex'):
        path = 'models/' + quote(model, safe='') + ':generateContent'
        return path, dict(contents=[dict(role='user', parts=[dict(text=prompt)])],
                          generationConfig=dict(maxOutputTokens=cap))
    if kind == 'bedrock':
        return 'model/' + quote(model, safe=':') + '/converse', dict(
            messages=[dict(role='user', content=[dict(text=prompt)])], inferenceConfig=dict(maxTokens=cap))
    if kind == 'ollama':
        return 'chat', dict(model=model, messages=messages, options=dict(num_predict=cap), stream=False)
    if kind == 'cohere':
        return 'chat', dict(model=model, messages=messages, max_tokens=cap, stream=False)
    payload = dict(model=model, messages=messages, stream=False)
    field = 'max_completion_tokens' if kind in ('xai', 'groq', 'azure_openai') else 'max_tokens'
    payload[profile.get('token_field', field)] = cap
    if kind == 'openrouter':
        payload['provider'] = {'allow_fallbacks': False, 'require_parameters': True}
    return 'chat/completions', payload


def _usage(info, inputs='input_tokens', outputs='output_tokens'):
    if not isinstance(info, dict):
        return {}
    return {name: info[source] for name, source in (('input_tokens', inputs), ('output_tokens', outputs))
            if type(info.get(source)) is int and info[source] >= 0}


def _answer(kind, model, reply):
    finished = not reply.get('error')
    reported = reply.get('model', model)
    usage = reply.get('usage') or {}
    if kind in ('vertex', 'gemini'):
        reported = reply.get('modelVersion', model)
        candidate, = reply['candidates']
        message = candidate['content']
        finished &= (candidate.get('finishReason') == 'STOP' and message.get('role') == 'model'
                     and all(p.get('thought') or 'text' in p for p in message['parts']))
        text = '\n'.join(p['text'] for p in message['parts'] if not p.get('thought') and 'text' in p)
        usage = reply.get('usageMetadata', {})
        counts = _usage(usage, 'promptTokenCount', 'candidatesTokenCount')
        thoughts = usage.get('thoughtsTokenCount', 0)
        if type(thoughts) is int and thoughts >= 0 and 'output_tokens' in counts:
            counts['output_tokens'] += thoughts
        else:
            counts = {}
    elif kind == 'bedrock':
        message = reply['output']['message']
        finished &= (reply.get('stopReason') == 'end_turn' and message.get('role') == 'assistant'
                     and all('text' in p or 'reasoningContent' in p for p in message['content']))
        text = '\n'.join(p['text'] for p in message['content'] if 'text' in p)
        counts = _usage(usage, 'inputTokens', 'outputTokens')
    elif kind == 'cohere':
        message = reply['message']
        finished &= (reply.get('finish_reason') == 'COMPLETE' and message.get('role') == 'assistant'
                     and not message.get('tool_calls'))
        text = '\n'.join(p['text'] for p in message['content'] if p.get('type') == 'text')
        counts = _usage(usage.get('tokens') or usage.get('billed_units'))
    else:
        if kind == 'ollama':
            finished &= reply.get('done') is True and reply.get('done_reason') == 'stop'
            message = reply['message']
            counts = _usage(reply, 'prompt_eval_count', 'eval_count')
        else:
            choice, = reply['choices']
            finished &= choice.get('finish_reason') == 'stop'
            message = choice['message']
            counts = _usage(usage, 'prompt_tokens', 'completion_tokens')
        finished &= (message.get('role') == 'assistant' and not message.get('tool_calls')
                     and not message.get('function_call') and not message.get('refusal'))
        text = message.get('content')
        if isinstance(text, list):
            text = '\n'.join(p['text'] for p in text if p.get('type') == 'text')
        if not valid_id(reply.get('model')):
            raise AgentError('Provider did not identify the responding model')
        if kind in ('compatible', 'lm_studio', 'vllm', 'ollama') and reported != model:
            raise AgentError('The server did not confirm the selected model in its reply.')
    if (not finished or not valid_id(reported) or not isinstance(text, str)
            or not text.strip() or len(text) > 256_000):
        raise AgentError('Provider did not finish a usable text answer. Check the model and output limit.')
    return dict(text=text, model=reported, metadata={'usage': counts})


async def inference(profile, prompt, emit, cancel):
    async with client_for(profile, endpoint(profile)) as client:
        emit('progress', 'Checking model access')
        if cancel.is_set():
            raise AgentCancelled('Cancelled before provider lookup')
        result = await check(profile, client, discovery=prompt is None)
        if prompt is None:
            return result
        path, body = _request(profile, prompt)
        emit('progress', 'Requesting a model response')
        if cancel.is_set():
            raise AgentCancelled('Cancelled before model request')
        reply = await read_json(client, 'POST', path, body)
        return _answer(profile['kind'], profile['model'], reply)
