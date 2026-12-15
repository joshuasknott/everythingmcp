"""MCP 2026-07-28 client for a single reviewed public HTTPS endpoint.

The legacy SDK still handles session-based installations. This binding reuses
its typed content models without sending initialize, session IDs or callbacks.
"""
import base64
import json
import math
import re
import secrets
from types import SimpleNamespace
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator
from mcp import types
from referencing import Registry

from . import __version__
from .registry import encode
from .tool_sources import ToolError


VERSION = '2026-07-28'
PREFIX = 'io.modelcontextprotocol/'
SHOP_READS = frozenset({'search_catalog', 'lookup_catalog', 'get_product', 'search_locations', 'lookup_locations'})
_WIRE_LIMIT = 1_048_576
_INVALID = 'Invalid MCP response. Check the selected protocol and server.'
_TOKEN = re.compile(r"[!#$%&'*+\-.^_|\x60~a-zA-Z0-9]{1,128}")


def client_metadata():
    return {PREFIX+'protocolVersion':VERSION, PREFIX+'clientInfo':dict(name='Hitch', version=__version__),
            PREFIX+'clientCapabilities':{}}


def _header(value):
    if (not re.fullmatch(r'[ -~]*', value) or value.strip() != value or
            value.startswith('=?base64?') and value.endswith('?=')):
        value = '=?base64?' + base64.b64encode(value.encode()).decode() + '?='
    if len(value) > 8192:
        raise ToolError('A mirrored MCP header is too long.')
    return value


def _bindings(schema):
    """Accept only primitive x-mcp-header annotations on direct property paths."""
    result = {}

    def walk(node, path):
        if isinstance(node, list):
            for child in node:
                walk(child, None)
        if not isinstance(node, dict):
            return
        if 'x-mcp-header' in node:
            token = node['x-mcp-header']
            kind = node.get('type')
            if (not path or not isinstance(token, str) or not _TOKEN.fullmatch(token)
                    or token.lower() in result or len(result) >= 32
                    or kind not in ('string', 'boolean', 'integer')):
                raise ValueError('Invalid header annotation')
            result[token.lower()] = (path, token, kind)
        for key, value in node.items():
            if key == 'properties' and path is not None and isinstance(value, dict):
                for name, child in value.items():
                    walk(child, (*path, name))
            else:
                walk(value, None)

    walk(schema, ())
    return tuple(result.values())


def _mirrored(bindings, arguments):
    headers = {}
    for path, token, kind in bindings:
        value = arguments
        for field in path:
            value = value.get(field) if isinstance(value, dict) else None
        if value is None:
            continue
        if kind == 'integer' and type(value) in (int, float) and abs(value) < 2**53 and value == int(value):
            text = str(int(value))
        elif kind == 'boolean' and type(value) is bool:
            text = 'true' if value else 'false'
        elif kind == 'string' and isinstance(value, str):
            text = value
        else:
            raise ToolError('Use the declared MCP header type and a safe integer range.')
        headers['Mcp-Param-' + token] = _header(text)
    if sum(len(k) + len(v) for k, v in headers.items()) > 16_384:
        raise ToolError('The MCP request has too many mirrored header values.')
    return headers


def _unique(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError
    return result


def _decode(payload):
    try:
        message = json.loads(payload.decode('utf-8'), object_pairs_hook=_unique)
        if not isinstance(message, dict) or message.get('jsonrpc') != '2.0':
            raise ValueError
        encode(message).encode()  # reject non-finite numbers and unpaired surrogates
        return message
    except (ValueError, RecursionError):
        raise ToolError(_INVALID) from None


async def _messages(response):
    media = response.headers.get('content-type', '').split(';', 1)[0].strip().lower()
    if (media not in ('application/json', 'text/event-stream') or
            response.headers.get('content-encoding', 'identity').lower() != 'identity'):
        raise ToolError('Expected uncompressed MCP JSON or an event stream.')
    size, previous_cr = 0, False
    line, data = bytearray(), []
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > _WIRE_LIMIT:
            raise ToolError('MCP response exceeded the transport limit.')
        if media == 'application/json':
            line.extend(chunk)
            continue
        # SSE is UTF-8 with CR, LF or CRLF boundaries. Split bytes rather
        # than Unicode lines so embedded U+2028 characters survive unchanged.
        for char in chunk:
            if previous_cr and char == 10:
                previous_cr = False
                continue
            previous_cr = char == 13
            if char not in (10, 13):
                line.append(char)
                continue
            if not line and data:
                yield _decode(b'\n'.join(data))
                data.clear()
            elif line.startswith(b'data:'):
                data.append(bytes(line[5:]).removeprefix(b' '))
            # Event IDs, retry intervals, comments and heartbeats are inert.
            line.clear()
    if media == 'application/json':
        yield _decode(line)


async def _result(response, identity, callback):
    if response.status_code in (401, 403):
        raise ToolError('MCP access denied. Check server credentials and granted permissions.')
    if response.status_code != 200:
        raise ToolError(f'MCP endpoint returned HTTP {response.status_code}. Check protocol and access. No retry.')
    last, events = None, 0
    async for message in _messages(response):
        if 'method' in message:
            events += 1
            if (events > 256 or {'id', 'result', 'error'} & message.keys()
                    or message['method'] not in ('notifications/progress', 'notifications/message')):
                raise ToolError(_INVALID)
            if message['method'] == 'notifications/progress' and callback:
                params = message.get('params')
                if not isinstance(params, dict) or params.get('progressToken') != identity:
                    raise ToolError(_INVALID)
                value, total = params.get('progress'), params.get('total')
                numbers = [value] + ([total] if total is not None else [])
                if not all(type(n) in (int, float) and math.isfinite(n) for n in numbers):
                    raise ToolError(_INVALID)
                if last is None or value > last:
                    last = value
                    await callback(value, total, None)
            continue
        if message.get('id') != identity or ('result' in message) == ('error' in message):
            raise ToolError(_INVALID)
        if 'error' in message:
            raise ToolError('MCP server rejected the request. Check access, schema and selected protocol.')
        result = message['result']
        if not isinstance(result, dict):
            raise ToolError(_INVALID)
        if result.get('resultType', 'complete') != 'complete':
            raise ToolError('Unsupported MCP result or additional input requested. No input sent or request replayed.')
        return result
    raise ToolError('MCP response ended early. Check the original request before retrying.')


class ModernSession:
    def __init__(self, http, url):
        self.http = http
        self.url = url
        self.shop = urlsplit(url).hostname == 'mcp.shop.com'
        self.tools = {}
        self.mirrored = set()
        self.review_required = set()
        self.capabilities = None

    async def _rpc(self, method, params, *, callback=None, headers=None):
        group = method.partition('/')[0]
        if group != 'server' and getattr(self.capabilities, group, None) is None:
            raise ToolError('The selected MCP capability is unavailable on this server.')
        identity = secrets.token_hex(12)
        meta = client_metadata()
        if callback:
            meta['progressToken'] = identity
        body = dict(jsonrpc='2.0', method=method, id=identity, params=dict(params, _meta=meta))
        headers = {'Accept':'application/json, text/event-stream', 'Accept-Encoding':'identity',
                   'MCP-Protocol-Version':VERSION, 'Mcp-Method':method, **(headers or {})}
        if method in ('tools/call', 'prompts/get', 'resources/read'):
            headers['Mcp-Name'] = _header(params['uri'] if method == 'resources/read' else params['name'])
        self.http.cookies.clear()
        async with self.http.stream('POST', self.url, json=body, headers=headers) as response:
            return await _result(response, identity, callback)

    async def initialize(self):
        data = await self._rpc('server/discover', {})
        versions = data.get('supportedVersions')
        if (not isinstance(versions, list) or not all(isinstance(v, str) for v in versions)
                or VERSION not in versions or not isinstance(data.get('capabilities'), dict)):
            raise ToolError('This MCP server did not confirm 2026-07-28 support. Check the protocol setting.')
        self.capabilities = types.ServerCapabilities.model_validate(data['capabilities'], strict=True)
        return self

    async def _list(self, group, params, model):
        data = await self._rpc(group + '/list', dict(cursor=params.cursor) if params else {})
        if (not isinstance(data.get(group), list) or len(data[group]) > 256 or
                'nextCursor' in data and (not isinstance(data['nextCursor'], str)
                                          or not 1 <= len(data['nextCursor']) <= 8192)):
            raise ToolError(_INVALID)
        return model.model_validate(data, strict=True)

    async def list_tools(self, *, params=None):
        if params is None:
            self.tools.clear()
            self.mirrored.clear()
            self.review_required.clear()
        page = await self._list('tools', params, types.ListToolsResult)
        accepted = []
        for item in page.tools:
            if self.shop and (item.name not in SHOP_READS or not item.annotations
                              or item.annotations.readOnlyHint is not True
                              or item.annotations.destructiveHint is not False):
                continue
            try:
                bindings = _bindings(item.inputSchema)
            except ValueError:
                continue  # The transport spec excludes invalid header annotations.
            if item.outputSchema is not None:
                Draft202012Validator.check_schema(item.outputSchema)
            if bindings:
                self.mirrored.add(item.name)
            if bindings or item.annotations and item.annotations.destructiveHint is True:
                self.review_required.add(item.name)
            accepted.append(item)
            self.tools[item.name] = (item, bindings)
        return page.model_copy(update={'tools':accepted})

    async def list_prompts(self, *, params=None):
        return await self._list('prompts', params, types.ListPromptsResult)

    async def list_resources(self, *, params=None):
        return await self._list('resources', params, types.ListResourcesResult)

    async def get_prompt(self, name, arguments):
        data = await self._rpc('prompts/get', dict(name=name, arguments=arguments))
        return types.GetPromptResult.model_validate(data, strict=True)

    async def read_resource(self, uri):
        data = await self._rpc('resources/read', dict(uri=str(uri)))
        return types.ReadResourceResult.model_validate(data, strict=True)

    async def call_tool(self, name, arguments, *, progress_callback):
        item, bindings = self.tools[name]
        data = await self._rpc('tools/call', dict(name=name, arguments=arguments),
                               headers=_mirrored(bindings, arguments), callback=progress_callback)
        # The older SDK requires structuredContent to be an object. Modern
        # MCP permits every JSON value, including arrays and explicit nulls.
        present = 'structuredContent' in data
        structured = data.pop('structuredContent', None)
        result = types.CallToolResult.model_validate(data, strict=True)
        if not result.isError and item.outputSchema is not None:
            try:
                if not present:
                    raise ValueError
                Draft202012Validator(item.outputSchema, registry=Registry()).validate(structured)
            except Exception:
                raise ToolError('MCP output does not match the reviewed output schema.') from None
        return SimpleNamespace(content=result.content, isError=result.isError,
                               structuredContent=structured, explicit_null=present and structured is None)
