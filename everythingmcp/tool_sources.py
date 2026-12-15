"""Reviewed MCP servers and fixed local JSON commands.

Only the owner can install a source. Callers choose IDs and JSON data, never
a command, working directory, endpoint, environment or authentication header.
"""
import asyncio
from concurrent.futures import Future
from contextlib import asynccontextmanager
import hashlib
import json
import os
from pathlib import Path
from queue import Empty, SimpleQueue
import re
from threading import Event, Lock, Thread
import time
from urllib.parse import urlsplit

import httpx
from jsonschema import Draft202012Validator
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import PaginatedRequestParams
from referencing import Registry

from .agents.process import local_env, local_process, private_folders, validate_command
from .registry import encode


class ToolError(ValueError):
    """A short, safe error that can be returned to the client."""


def descriptor(name, description, schema, *, extra=None):
    if not isinstance(name, str) or not re.fullmatch(r'[a-zA-Z0-9_.-]{1,128}', name):
        raise ToolError('Unsupported tool name')
    if not isinstance(description, str) or len(description) > 8192:
        raise ToolError('Tool description must be text of at most 8192 characters')
    if not isinstance(schema, dict) or schema.get('type') != 'object' or len(encode(schema)) > 65536:
        raise ToolError('Use an object input schema of up to 64 KiB')
    try:
        Draft202012Validator.check_schema(schema)
    except Exception:
        raise ToolError('Tool input schema is invalid') from None
    spec = dict(name=name, description=description, input_schema=schema)
    return dict(spec, signature=hashlib.sha256(encode([spec, extra]).encode()).hexdigest())


def validate_arguments(tool, arguments):
    if not isinstance(arguments, dict) or len(encode(arguments)) > 65536:
        raise ToolError('Use a JSON object of up to 64 KiB for tool arguments')
    try:
        # An empty registry keeps external schema references offline.
        Draft202012Validator(tool['input_schema'], registry=Registry()).validate(arguments)
    except Exception:
        raise ToolError('Arguments must match the installed tool input schema') from None


def validate_config(config):
    if not isinstance(config, dict) or config.get('kind') not in ('http', 'stdio', 'local'):
        raise ValueError('Choose a local command, stdio or HTTP MCP server')
    if len(encode(config)) > 131072:
        raise ValueError('Source settings are too large')
    kind, timeout = config['kind'], config.get('timeout', 60)
    if type(timeout) is not int or not 1 <= timeout <= 600:
        raise ValueError('Choose a timeout between 1 and 600 seconds')
    permitted = {'kind', 'timeout'}
    if kind in ('stdio', 'http'):
        for flag in ('import_resources', 'import_prompts'):
            permitted.add(flag)
            if flag in config and type(config[flag]) is not bool:
                raise ValueError('Choose whether to list resources and prompts explicitly.')
    if kind == 'http':
        permitted.update(['url', 'token', 'public_only', 'modern'])
        if 'modern' in config and (type(config['modern']) is not bool or
                                  config['modern'] and config.get('public_only') is not True):
            raise ValueError('Modern MCP requires a reviewed public HTTPS destination.')
        if 'public_only' in config:
            from .agents.endpoints import public_url
            if config['public_only'] is not True:
                raise ValueError('Choose a public directory endpoint.')
            public_url(config.get('url'))
        url = config.get('url')
        if not isinstance(url, str) or not re.fullmatch(r'[!-~]{1,2048}', url) or '\\' in url:
            raise ValueError('Invalid server address')
        parsed = urlsplit(url)
        if parsed.hostname == 'mcp.shop.com' and not config.get('modern'):
            raise ValueError('Choose MCP 2026-07-28 for Shop.')
        if (not parsed.hostname or parsed.username is not None or parsed.password is not None
                or parsed.port == 0 or parsed.query or parsed.fragment or
                (parsed.scheme != 'https' and not (parsed.scheme == 'http' and
                                                   parsed.hostname in ('127.0.0.1', '::1')))):
            raise ValueError('Use HTTPS or loopback HTTP without credentials, query or fragment')
        token = config.get('token', '')
        if (not isinstance(token, str) or not re.fullmatch(r'[!-~]{0,16384}', token)
                or token.startswith(('emcp_', 'hbridge_'))):
            raise ValueError('Use a separate server token')
    else:
        permitted.update(['command', 'args', 'env', 'cwd'])
        validate_command(config.get('command'), config.get('args', []), config.get('env', {}), config.get('cwd'))
        if kind == 'local':
            permitted.update(['name', 'description', 'input_schema'])
            descriptor(config.get('name'), config.get('description', ''), config.get('input_schema'))
    if not config.keys() <= permitted:
        raise ValueError('Remove unrecognized tool source settings')
    return dict(config, timeout=timeout)


def _check_secrets(config, result):
    raw = encode(result)
    if len(raw.encode()) > 512_000:
        raise ToolError('Tool response too large. Narrow the request.')
    values = [config.get('token', ''), *config.get('env', {}).values(),
              config.get('oauth', {}).get('refresh_token',''), config.get('oauth', {}).get('client_secret',''),
              *getattr(config.get('auth'),'used',())]
    if any(len(v) >= 8 and encode(v)[1:-1] in raw for v in values):
        raise ToolError('The tool returned a configured credential or private environment value')
    return result


def _local(config, arguments, cancel):
    with private_folders('hitch-command-') as (work, home, scratch), local_process(
            config['command'], config.get('args', []), cwd=config.get('cwd') or work,
            env=local_env(home, config.get('env'), temporary=scratch)) as proc:
        done, output = Event(), []

        def exchange():
            try:
                # JSON escapes also work with legacy Windows console code pages.
                proc.stdin.write(json.dumps(arguments, allow_nan=False).encode('ascii') + b'\n')
                proc.stdin.close()
                data = proc.stdout.read(512_001)
                if len(data) <= 512_000 and proc.wait() == 0:
                    output.append(data.decode('utf-8'))
            except (OSError, ValueError):
                pass
            finally:
                done.set()

        Thread(target=exchange, daemon=True).start()
        deadline = time.monotonic() + config['timeout']
        while not done.wait(.05):
            if cancel.is_set():
                raise ToolError('Local tool cancelled')
            if time.monotonic() > deadline:
                raise ToolError('Local tool timed out. Verify its state before retrying.')
        if not output:
            raise ToolError('Check the local command, exit code and output size')
        try:
            return dict(text=output[0].strip(), data=json.loads(output[0]))
        except ValueError:
            return dict(text=output[0].strip())


def _http(config):
    headers = {'Authorization': 'Bearer ' + config['token']} if config.get('token') and not config.get('auth') else {}
    # The SDK can follow same-origin redirects even with follow_redirects
    # off. An OAuth bearer belongs only to the reviewed resource.
    async def reviewed_endpoint(response):
        if response.has_redirect_location:
            raise ToolError('Tool endpoint redirected. Review the final URL and sign in there.')
    hooks = {'response':[reviewed_endpoint]} if config.get('oauth') or headers or config.get('public_only') else {}
    transport = None
    if config.get('public_only'):
        from .agents.network import PublicTransport
        transport = PublicTransport(config['url'])
    return httpx.AsyncClient(headers=headers, auth=config.get('auth'), trust_env=False, follow_redirects=False,
                             transport=transport, timeout=config['timeout'], event_hooks=hooks)


@asynccontextmanager
async def _transport(config):
    if config['kind'] == 'http':
        async with _http(config) as client:
            async with streamable_http_client(config['url'], http_client=client) as (reader, writer, _):
                yield reader, writer
    else:
        with private_folders('hitch-tool-') as (work, home, scratch), open(os.devnull, 'w') as discard:
            if config['kind']=='bundle':
                from .extensions import launch
                config = launch(config,work)
            params = StdioServerParameters(command=config['command'], args=config.get('args', []),
                env=local_env(home, config.get('env'), temporary=scratch), cwd=config.get('cwd') or work)
            async with stdio_client(params, errlog=discard) as streams:
                yield streams


@asynccontextmanager
async def _client(config):
    if config.get('modern'):
        from .modern_mcp import ModernSession
        from .agents.endpoints import public_url
        if config['kind'] != 'http' or config.get('public_only') is not True:
            raise ToolError('Modern MCP requires a reviewed public HTTPS destination.')
        public_url(config['url'])
        async with _http(config) as http:
            yield ModernSession(http, config['url'])
    else:
        async with _transport(config) as (reader, writer), ClientSession(reader, writer) as client:
            yield client


async def _describe(client, *, allow_empty=False):
    definitions = {}
    cursor = None
    for _ in range(32):
        page = await client.list_tools(params=PaginatedRequestParams(cursor=cursor) if cursor else None)
        for entry in page.tools:
            if entry.name in definitions or len(definitions) >= 256:
                raise ToolError('Use a server with at most 256 uniquely named tools')
            extra = entry.model_dump(mode='json', include={'outputSchema', 'annotations'})
            definitions[entry.name] = descriptor(entry.name, entry.description or '', entry.inputSchema, extra=extra)
            if entry.name in getattr(client, 'review_required', set()):
                definitions[entry.name]['requires_review'] = True
                definitions[entry.name]['description'] = ('Owner review required. ' +
                    ('Some arguments also appear in HTTP headers. ' if entry.name in client.mirrored else '') +
                    (entry.description or ''))
            elif entry.annotations and entry.annotations.readOnlyHint is True and entry.annotations.destructiveHint is not True:
                definitions[entry.name]['read_only'] = True
        cursor = page.nextCursor
        if not cursor:
            break
    if cursor or not definitions and not allow_empty:
        raise ToolError('No complete tool list. Check server access and pagination.')
    return definitions


async def _session(config, tool, arguments, emit, cancel):
    async with _client(config) as client:
        hello = await client.initialize()
        if tool is None:
            if config.get('import_resources') or config.get('import_prompts'):
                from .content_sources import discover
                tools = await _describe(client, allow_empty=True) if hello.capabilities.tools is not None else {}
                return await discover(client, config, hello.capabilities, tools)
            return list((await _describe(client)).values())
        return await _perform(client,tool,arguments,emit,cancel.is_set,config,hello.capabilities)


async def _perform(client, tool, arguments, emit, cancelled, config, capabilities):
    if tool.get('entry_type') in ('resource', 'prompt'):
        from .content_sources import retrieve
        return await retrieve(client, config, capabilities, tool, arguments, emit, cancelled)
    tools = await _describe(client)
    if tools.get(tool['name'], {}).get('signature') != tool['signature']:
        raise ToolError('The tool definition changed. Ask the owner to review and reconnect the source.')
    # Progress is recorded only for an active, still-authorized task. Recheck
    # after discovery, which may have taken the entire lifetime of a grant.
    emit('progress','Tool definition verified')
    if cancelled():
        raise ToolError('Cancelled before tool dispatch')

    async def progress(current, total, message):
        emit('progress', f'{current:g}' + (f' of {total:g}' if total is not None else ''))

    result = await client.call_tool(tool['name'], arguments, progress_callback=progress)
    if result.isError:
        raise ToolError('The MCP tool returned an error. Check its inputs, credentials and service health.')
    text = '\n'.join(block.text for block in result.content if block.type == 'text')
    data = dict(text=text)
    if result.structuredContent is not None or getattr(result, 'explicit_null', False) is True:
        data['data'] = result.structuredContent
    if config.get('modern'):
        from .content_sources import _block
        other = [_block(config, block) for block in result.content if block.type != 'text']
    else:
        other = [block.model_dump(mode='json', by_alias=True, exclude_none=True)
                 for block in result.content if block.type != 'text']
    if other:
        data['attachments'] = other
    return data


class _TurnSession:
    """One MCP transport per agent task and source. No implicit reconnect."""
    def __init__(self,config,parent_cancel):
        self.config = config
        self.stop, self.ended = Event(), Event()
        self.releasing = False
        self.parent_cancel = parent_cancel
        self.queue = SimpleQueue()
        self.thread = Thread(target=self._run,args=(config,),daemon=True,name='Hitch tool session')
        self.thread.start()

    def _run(self,config):
        try:
            asyncio.run(self._watch(config))
        except (Exception,asyncio.CancelledError):
            # Transport errors may contain private headers or subprocess output.
            pass
        finally:
            self.ended.set()

    async def _watch(self,config):
        task=asyncio.create_task(self._serve(config))
        while not (task.done() or self.stop.is_set() or self.parent_cancel.is_set()):
            await asyncio.wait([task],timeout=.05)
        self.stop.set()
        if not task.done():
            # Give an idle server a chance to shut down cleanly before
            # cancelling blocked discovery, network I/O or an in-flight call.
            await asyncio.wait([task],timeout=.25)
            if not task.done() and not self.releasing:
                task.cancel()
        await task

    async def _serve(self,config):
        # Enter and exit the SDK's cancel scopes on this same asyncio task.
        # Serializing the calls also preserves ordering for stateful browsers.
        async with _client(config) as client:
            try:
                hello = await client.initialize()
                while not self.is_set():
                    try:
                        tool,arguments,emit,cancel,reply=self.queue.get_nowait()
                    except Empty:
                        await asyncio.sleep(.04)
                        continue
                    if cancel.is_set():
                        continue
                    try:
                        result=await _perform(client,tool,arguments,emit,lambda: self.is_set() or cancel.is_set(),
                                              config,hello.capabilities)
                        _check_secrets(config,result)
                    except ToolError as exc:
                        # Hand over the safe message, never a traceback into
                        # this live coroutine. Callers can clear traceback frames.
                        reply.set_exception(ToolError(str(exc)))
                    else:
                        reply.set_result(result)
            finally:
                # Never interrupt SDK cleanup. It closes stdin, waits for
                # descendant browsers and escalates to terminating the tree.
                self.releasing = True

    def is_set(self):
        return self.stop.is_set() or self.parent_cancel.is_set() or self.ended.is_set()

    def call(self,config,tool,arguments,emit,cancel):
        if self.is_set():
            raise ToolError('The agent’s tool session closed. No call was retried.')
        reply=Future()
        deadline=time.monotonic()+config['timeout']
        self.queue.put((tool,arguments,emit,cancel,reply))
        while not reply.done():
            if cancel.is_set() or time.monotonic()>=deadline:
                self.stop.set()
                raise ToolError('MCP call cancelled or timed out. Check the tool before retrying.')
            if self.is_set() and not reply.done():
                if error := getattr(self.config.get('auth'),'error',''):
                    raise ToolError(error)
                raise ToolError('The agent’s tool session closed. No call was retried.')
            self.ended.wait(.05)
        if cancel.is_set():
            self.stop.set()
            raise ToolError('MCP call cancelled')
        return reply.result()


class Turn:
    """Lazily connect only after approval and tear down every source on exit."""
    def __init__(self,parent_cancel):
        self.cancel=parent_cancel
        self.lock=Lock()
        self.sessions={}
        self.closed=False

    def call(self,config,tool,arguments,emit,cancel):
        with self.lock:
            if self.closed or self.cancel.is_set() or cancel.is_set():
                raise ToolError('Agent task stopped')
            source=tool['source_id']
            if source not in self.sessions:
                self.sessions[source]=_TurnSession(config,self.cancel)
            session=self.sessions[source]
        return session.call(config,tool,arguments,emit,cancel)

    def close(self):
        with self.lock:
            self.closed=True
            sessions=list(self.sessions.values())
            for session in sessions:
                session.stop.set()
        deadline=time.monotonic()+4
        for session in sessions:
            session.thread.join(max(0,deadline-time.monotonic()))


async def _bounded(config, tool, arguments, emit, cancel):
    work = asyncio.create_task(_session(config, tool, arguments, emit, cancel))
    deadline = time.monotonic() + config['timeout']
    try:
        while not work.done():
            if cancel.is_set():
                raise ToolError('MCP call cancelled')
            if time.monotonic() >= deadline:
                raise ToolError('MCP request timed out. Verify its state before retrying.')
            await asyncio.wait([work], timeout=.1)
        return work.result()
    finally:
        if not work.done():
            work.cancel()
            await asyncio.gather(work, return_exceptions=True)


def _safe_error(exc):
    if isinstance(exc, ToolError):
        return exc
    for child in getattr(exc, 'exceptions', []):
        if found := _safe_error(child):
            return found


def _mcp(config, tool=None, arguments=None, emit=None, cancel=None):
    try:
        return asyncio.run(_bounded(config, tool, arguments, emit, cancel or Event()))
    except Exception as exc:
        if error := getattr(config.get('auth'),'error',''):
            raise ToolError(error) from None
        raise _safe_error(exc) or ToolError(
            'MCP connection failed. Check the command or endpoint, sign-in and transport.') from None


def discover(config):
    if config['kind'] in ('openapi','webhook'):
        from .api_tools import describe
        tools = describe(config)
    elif config['kind'] == 'skill':
        from .extensions import skill_definition
        tools = [skill_definition(config)]
    elif config['kind'] == 'local':
        if not Path(config['command']).is_file() or (config.get('cwd') and not Path(config['cwd']).is_dir()):
            raise ToolError('Check the executable and working directory')
        tools = [descriptor(config['name'], config.get('description', ''), config['input_schema'])]
    else:
        tools = _mcp(config)
    return _check_secrets(config, dict(kind=config['kind'], tools=tools))


def invoke(config, tool, arguments, *, emit, cancel, turn=None):
    validate_arguments(tool, arguments)
    if tool.get('entry_type') in ('resource', 'prompt') and (
            config['kind'] not in ('http', 'stdio') or config.get('import_' + tool['entry_type'] + 's') is not True):
        raise ToolError('The owner has not enabled this MCP capability on this connection.')
    if cancel.is_set():
        raise ToolError('Tool cancelled before dispatch')
    if config['kind'] in ('openapi','webhook'):
        from .api_tools import invoke as invoke_api
        result = invoke_api(config, tool, arguments, emit, cancel)
    elif config['kind'] == 'skill':
        from .extensions import skill_definition
        if skill_definition(config)['signature'] != tool['signature']:
            raise ToolError('This skill changed. Ask the owner to review it.')
        result = dict(text=config['instructions'],data={'skill':config['name'],'digest':config['digest']})
    elif config['kind'] == 'local':
        result = _local(config, arguments, cancel)
    elif turn is not None:
        result = turn.call(config,tool,arguments,emit,cancel)
    else:
        result = _mcp(config, tool, arguments, emit, cancel)
    return _check_secrets(config, result)
