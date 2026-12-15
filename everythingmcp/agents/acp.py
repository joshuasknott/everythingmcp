"""An ACP v1 client for a single isolated turn over newline-delimited stdio."""
import json
from pathlib import Path
import queue
import threading
import time

from .process import local_env, local_process, private_folders
from .profiles import AgentError, AgentCancelled, valid_id


_BAD_REPLY = 'Invalid ACP response. Check the executable and its protocol version.'
_AUTH_REQUIRED = 'Sign in with the agent in its configured home or supply its supported credentials, then retry.'


class _Channel:
    """Never let a blocked, noisy or failed process pin a broker worker indefinitely."""

    def __init__(self, proc, timeout, emit, cancel):
        self.proc = proc
        self.deadline = time.monotonic() + timeout
        self.emit, self.cancel = emit, cancel
        self.incoming, self.outgoing = queue.Queue(8), queue.Queue(8)
        self.closed = threading.Event()
        self.failed = threading.Event()
        self.sequence = 0
        self.session = None
        self.messages = []
        self.characters = self.permissions = self.tools = 0
        self.last_progress = 0
        self.model = ''
        self.requested = ''
        for worker in (self._read, self._write):
            threading.Thread(target=worker, daemon=True).start()

    def _read(self):
        total = 0
        try:
            while not self.closed.is_set():
                line = self.proc.stdout.readline(1_000_001)
                total += len(line)
                if not line.endswith(b'\n') or len(line) > 1_000_000 or total > 16_000_000:
                    break
                while not self.closed.is_set():
                    try:
                        self.incoming.put(line, timeout=.1)
                        break
                    except queue.Full:
                        continue
        except (OSError, ValueError):
            pass
        finally:
            self.failed.set()

    def _write(self):
        try:
            while not self.closed.is_set():
                try:
                    packet = self.outgoing.get(timeout=.1)
                except queue.Empty:
                    continue
                self.proc.stdin.write(packet)
                self.proc.stdin.flush()
        except (OSError, ValueError):
            self.failed.set()

    def _send(self, **body):
        data = json.dumps(dict(jsonrpc='2.0', **body), ensure_ascii=False, allow_nan=False).encode()
        if len(data) > 1_000_000:
            raise AgentError('The ACP request is too large')
        try:
            self.outgoing.put_nowait(data + b'\n')
        except queue.Full:
            raise AgentError('The agent stopped accepting requests') from None

    def _next(self):
        while True:
            if self.cancel.is_set():
                raise AgentCancelled('Agent turn cancelled')
            if time.monotonic() >= self.deadline:
                raise AgentError('The agent timed out. Check its login, configuration and usage.')
            try:
                line = self.incoming.get(timeout=.05)
                break
            except queue.Empty:
                if self.failed.is_set() and self.incoming.empty():
                    raise AgentError('ACP connection closed. Check the executable and agent login.') from None
        message = json.loads(line.decode('utf-8'))
        if not isinstance(message, dict) or message.get('jsonrpc') != '2.0':
            raise AgentError(_BAD_REPLY)
        return message

    def _agent_request(self, message):
        # ACP operations use a separate permission channel. Never turn a grant
        # for a scoped MCP tool into local shell, file or blanket agent access.
        if message['method'] == 'session/request_permission':
            self._send(id=message['id'], result={'outcome': {'outcome': 'cancelled'}})
            self.permissions += 1
            if self.permissions == 1:
                self.emit('permission', 'Declined an additional agent permission request')
        else:
            self._send(id=message['id'], error={'code': -32601, 'message': 'Unsupported method'})

    def _notice(self, message):
        if message['method'] != 'session/update' or not self.session:
            return
        params = message['params']
        if params['sessionId'] != self.session:
            return
        update = params['update']
        event = update['sessionUpdate']
        if event == 'agent_message_chunk':
            block = update['content']
            if block['type'] != 'text':
                return
            text = block['text']
            if not isinstance(text, str) or self.characters + len(text) > 256_000:
                raise AgentError('Agent response is invalid or too large')
            self.messages.append(text)
            self.characters += len(text)
        elif event == 'tool_call':
            self.tools += 1
        elif event == 'config_option_update':
            _, current, _ = _models(update)
            if current:
                if self.requested and current != self.requested:
                    raise AgentError('The agent changed the selected model. Review the profile before continuing.')
                self.model = current
            return
        else:
            # Do not capture thought chunks, raw tool I/O, file diffs, or extension payloads.
            return
        now = time.monotonic()
        if now - self.last_progress >= .5:
            self.last_progress = now
            self.emit('progress', f'{self.characters} response characters · {self.tools} reported tool calls')

    def request(self, method, **params):
        if self.cancel.is_set():
            raise AgentCancelled('Agent turn cancelled')
        if time.monotonic() >= self.deadline:
            raise AgentError('Agent timeout before dispatch')
        self.sequence += 1
        self._send(id=self.sequence, method=method, params=params)
        while True:
            message = self._next()
            if 'method' in message:
                if 'id' in message:
                    self._agent_request(message)
                else:
                    self._notice(message)
                continue
            if type(message.get('id')) is not int or message['id'] != self.sequence:
                raise AgentError(_BAD_REPLY)
            if 'error' in message:
                if message['error'].get('code') == -32000:
                    raise AgentError(_AUTH_REQUIRED)
                if method == 'authenticate':
                    raise AgentError('Agent authentication failed. ' + _AUTH_REQUIRED)
                raise AgentError(f'Agent rejected {method}. Check its setup and selected model.')
            result = message['result']
            if not isinstance(result, dict):
                raise AgentError(_BAD_REPLY)
            return result

    def interrupt(self):
        # Give the agent a bounded opportunity to stop remote work before
        # terminating the process tree. A disconnected agent may never answer.
        try:
            self._send(method='session/cancel', params={'sessionId': self.session})
            end = time.monotonic() + .5
            while time.monotonic() < end and not self.failed.is_set():
                try:
                    message = json.loads(self.incoming.get(timeout=.05))
                except queue.Empty:
                    continue
                if 'method' in message and 'id' in message:
                    self._agent_request(message)
                elif message.get('id') == self.sequence:
                    return
        except (AgentError, KeyError, TypeError, ValueError, AttributeError, RecursionError):
            pass


def _models(response):
    """Prefer standard ACP model options, including grouped option lists."""
    for option in response.get('configOptions') or []:
        if option.get('category', option.get('id')) != 'model' or option.get('type') != 'select':
            continue
        # Devin CLI opens an unauthenticated session with an empty model
        # selector. This differs from an agent offering no selector at all.
        if option.get('currentValue') == '' and option.get('options') == []:
            raise AgentError('The agent has no available models. ' + _AUTH_REQUIRED)
        available = [item['value'] for group in option['options']
                     for item in group.get('options', [group])]
        if (not valid_id(option['id']) or not valid_id(option['currentValue'])
                or not all(valid_id(value) for value in available)):
            raise AgentError(_BAD_REPLY)
        return option['id'], option['currentValue'], available
    # Some older ACP agents implement the optional session/set_model extension.
    legacy = response.get('models')
    if legacy:
        available = [item['modelId'] for item in legacy['availableModels']]
        if not valid_id(legacy['currentModelId']) or not all(valid_id(value) for value in available):
            raise AgentError(_BAD_REPLY)
        return None, legacy['currentModelId'], available
    return None, '', []


def _session_servers(info, servers, emit):
    """Expose only the current turn. Keep stdio for agents without HTTP support."""
    capabilities = info.get('agentCapabilities')
    mcp = capabilities.get('mcpCapabilities') if isinstance(capabilities, dict) else None
    if not servers or not isinstance(mcp, dict) or mcp.get('http') is not True:
        return list(servers)
    selected = []
    for server in servers:
        # Only translate a Hitch-created task bridge. Never send a profile's
        # environment, launch command or owner/client credentials over HTTP.
        env = {item['name']:item['value'] for item in server.get('env', [])}
        port, ticket = env.get('HITCH_BRIDGE_PORT', ''), env.get('HITCH_BRIDGE_TICKET', '')
        if (server.get('name') != 'hitch' or not port.isdigit() or not 1 <= int(port) <= 65535
                or not ticket.startswith('hbridge_') or not ticket.isascii() or not ticket.isprintable()):
            raise AgentError('Could not prepare the delegated tool connection.')
        selected.append(dict(type='http', name='hitch', url='http://127.0.0.1:'+port+'/bridge/mcp',
                             headers=[dict(name='Authorization', value='Bearer '+ticket)]))
    emit('progress', 'Connecting shared tools over local MCP HTTP')
    return selected


def _turn(channel, profile, cwd, prompt, servers):
    channel.emit('progress', 'Connecting to the ACP agent')
    info = channel.request('initialize', protocolVersion=1, clientCapabilities={},
                           clientInfo={'name': 'Hitch', 'version': '1'})
    if type(info.get('protocolVersion')) is not int or info['protocolVersion'] != 1:
        raise AgentError('Use a compatible ACP v1 agent')
    methods = [m['id'] for m in info.get('authMethods') or []
               if m.get('type', 'agent') == 'agent' and valid_id(m.get('id'))]
    try:
        if profile['auth_method']:
            if profile['auth_method'] not in methods:
                raise AgentError('The agent did not offer this non-terminal authentication method')
            channel.request('authenticate', methodId=profile['auth_method'])
        session = channel.request('session/new', cwd=str(cwd), mcpServers=_session_servers(info, servers, channel.emit))
        if not valid_id(session.get('sessionId')):
            raise AgentError(_BAD_REPLY)
        channel.session = session['sessionId']
        selector, current, available = _models(session)
    except AgentError as error:
        if prompt is not None:
            raise
        return dict(ok=False, message=str(error), model='', models=[], auth_methods=methods[:20])
    selected = profile['model']
    if selected and selected not in available:
        message = 'The agent did not advertise this model. Check the profile or use its default.'
        if prompt is None:
            return dict(ok=False, message=message, model=current, models=available[:100], auth_methods=methods[:20])
        raise AgentError(message)
    channel.model = current
    if selected and selected != current:
        if selector:
            changed = channel.request('session/set_config_option', sessionId=channel.session,
                                      configId=selector, value=selected)
            if _models(changed)[1] != selected:
                raise AgentError('The agent did not confirm the selected model')
        else:
            channel.request('session/set_model', sessionId=channel.session, modelId=selected)
        channel.model = selected
    channel.requested = selected
    if prompt is None:
        return dict(ok=True, message='ACP session opened. No prompt was sent.', model=channel.model,
                    models=available[:100], auth_methods=methods[:20])
    channel.emit('progress', 'ACP session ready')
    # An initial slash is a control command in several ACP adapters. A delegated
    # chat request must not become a request to sign out or install a plugin.
    if prompt.lstrip().startswith('/'):
        prompt = 'Delegated text from Hitch:\n' + prompt
    try:
        result = channel.request('session/prompt', sessionId=channel.session,
                                 prompt=[{'type': 'text', 'text': prompt}])
    except Exception:
        channel.interrupt()
        raise
    if result.get('stopReason') == 'cancelled':
        raise AgentCancelled('The agent cancelled this turn')
    if result.get('stopReason') != 'end_turn':
        raise AgentError('The agent stopped early. Check its permissions and usage limits.')
    text = ''.join(channel.messages)
    if not text.strip():
        raise AgentError('Agent returned no text. Check permissions, tool availability and login.')
    return {'text': text, 'model': channel.model, 'metadata': {
        'reported_tool_calls': channel.tools, 'permissions_declined': channel.permissions}}


def acp_call(profile, prompt, emit, cancel, servers):
    if cancel.is_set():
        raise AgentCancelled('Cancelled before launch')
    try:
        with private_folders() as (work, settings, scratch):
            cwd, home = profile['cwd'] or work, profile['home'] or settings
            if not Path(home).is_dir():
                raise AgentError('Create or reconnect the configured agent home')
            env = local_env(home, profile['env'], temporary=scratch)
            with local_process(profile['command'], profile['args'], cwd=cwd, env=env) as proc:
                channel = _Channel(proc, profile['timeout'], emit, cancel)
                try:
                    return _turn(channel, profile, cwd, prompt, servers)
                finally:
                    channel.closed.set()
    except OSError:
        raise AgentError('Could not start or reach the local agent. Check its executable and folders.') from None
    except (AttributeError, TypeError, KeyError, ValueError, RecursionError):
        raise AgentError(_BAD_REPLY) from None
