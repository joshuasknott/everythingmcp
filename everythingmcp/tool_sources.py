"""Reviewed MCP servers and fixed local JSON commands.

Only the owner can install a source. Callers choose IDs and JSON data, never
a command, working directory, endpoint, environment or authentication header.
"""
import asyncio
from contextlib import asynccontextmanager
import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time
from urllib.parse import urlsplit

import httpx
from jsonschema import Draft202012Validator
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import PaginatedRequestParams
from referencing import Registry

from .agents.process import local_env, local_process, validate_command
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
    if kind == 'http':
        permitted.update(['url', 'token'])
        url = config.get('url')
        if not isinstance(url, str) or not re.fullmatch(r'[!-~]{1,2048}', url) or '\\' in url:
            raise ValueError('Invalid server address')
        parsed = urlsplit(url)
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
    values = [config.get('token', ''), *config.get('env', {}).values()]
    if any(len(v) >= 8 and encode(v)[1:-1] in raw for v in values):
        raise ToolError('The tool returned a configured credential or private environment value')
    return result


def _local(config, arguments, cancel):
    with TemporaryDirectory() as home, local_process(
            config['command'], config.get('args', []), cwd=config.get('cwd') or home,
            env=local_env(home, config.get('env'))) as proc:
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


@asynccontextmanager
async def _transport(config):
    if config['kind'] == 'http':
        headers = {'Authorization': 'Bearer ' + config['token']} if config.get('token') else {}
        async with httpx.AsyncClient(headers=headers, trust_env=False, follow_redirects=False,
                                     timeout=config['timeout']) as client:
            async with streamable_http_client(config['url'], http_client=client) as (reader, writer, _):
                yield reader, writer
    else:
        with TemporaryDirectory() as home, open(os.devnull, 'w') as discard:
            params = StdioServerParameters(command=config['command'], args=config.get('args', []),
                env=local_env(home, config.get('env')), cwd=config.get('cwd') or home)
            async with stdio_client(params, errlog=discard) as streams:
                yield streams


async def _describe(client):
    definitions = {}
    cursor = None
    for _ in range(32):
        page = await client.list_tools(params=PaginatedRequestParams(cursor=cursor) if cursor else None)
        for entry in page.tools:
            if entry.name in definitions or len(definitions) >= 256:
                raise ToolError('Use a server with at most 256 uniquely named tools')
            extra = entry.model_dump(mode='json', include={'outputSchema', 'annotations'})
            definitions[entry.name] = descriptor(entry.name, entry.description or '', entry.inputSchema, extra=extra)
        cursor = page.nextCursor
        if not cursor:
            break
    if cursor or not definitions:
        raise ToolError('No complete tool list. Check server access and pagination.')
    return definitions


async def _session(config, tool, arguments, emit, cancel):
    async with _transport(config) as (reader, writer), ClientSession(reader, writer) as client:
        await client.initialize()
        tools = await _describe(client)
        if tool is None:
            return list(tools.values())
        if tools.get(tool['name'], {}).get('signature') != tool['signature']:
            raise ToolError('The tool definition changed. Ask the owner to review and reconnect the source.')
        if cancel.is_set():
            raise ToolError('Cancelled before tool dispatch')

        async def progress(current, total, message):
            emit('progress', f'{current:g}' + (f' of {total:g}' if total is not None else ''))

        result = await client.call_tool(tool['name'], arguments, progress_callback=progress)
        if result.isError:
            raise ToolError('The MCP tool returned an error. Check its inputs, credentials and service health.')
        text = '\n'.join(block.text for block in result.content if block.type == 'text')
        data = dict(text=text)
        if result.structuredContent is not None:
            data['data'] = result.structuredContent
        other = [block.model_dump(mode='json', by_alias=True, exclude_none=True)
                 for block in result.content if block.type != 'text']
        if other:
            data['attachments'] = other
        return data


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
        raise _safe_error(exc) or ToolError(
            'MCP connection failed. Check the command or endpoint, sign-in and transport.') from None


def discover(config):
    if config['kind'] == 'local':
        if not Path(config['command']).is_file() or (config.get('cwd') and not Path(config['cwd']).is_dir()):
            raise ToolError('Check the executable and working directory')
        tools = [descriptor(config['name'], config.get('description', ''), config['input_schema'])]
    else:
        tools = _mcp(config)
    return _check_secrets(config, dict(kind=config['kind'], tools=tools))


def invoke(config, tool, arguments, *, emit, cancel):
    validate_arguments(tool, arguments)
    if cancel.is_set():
        raise ToolError('Tool cancelled before dispatch')
    if config['kind'] == 'local':
        result = _local(config, arguments, cancel)
    else:
        result = _mcp(config, tool, arguments, emit, cancel)
    return _check_secrets(config, result)
