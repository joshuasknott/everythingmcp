"""Validate MCP tools independently, while rejecting ambiguous catalogues as a whole."""
from collections import Counter
import hashlib
import re
from typing import Any
import unicodedata

from jsonschema import Draft202012Validator, validate
from jsonschema.exceptions import SchemaError
from mcp import ClientSession, types
from pydantic import Field, StrictStr, ValidationError
from referencing import Registry

from . import modern_mcp
from .registry import encode
from .tool_sources import ToolError, descriptor


class ToolPage(types.PaginatedResult):
    # Keep top-level validation. Each raw item passes the SDK's Tool model
    # separately, so malformed siblings cannot suppress a valid definition.
    tools: list[Any] = Field(max_length=256)
    nextCursor: StrictStr | None = Field(default=None, min_length=1, max_length=8192)


def _alias(name):
    if (not isinstance(name, str) or not 1 <= len(name) <= 256 or name != name.strip()
            or not name.isprintable() or any(unicodedata.bidirectional(c) in
                ('R', 'AL', 'AN', 'RLE', 'RLO', 'LRE', 'LRO', 'PDF', 'BN', 'RLI', 'LRI', 'FSI', 'PDI')
                for c in name)):
        return None
    if re.fullmatch(r'[a-zA-Z0-9_.-]{1,128}', name):
        return name
    prefix = re.sub(r'[^a-zA-Z0-9_.-]+', '_', name).strip('._-')[:48] or 'item'
    return 'op_' + prefix + '_' + hashlib.sha256(name.encode()).hexdigest()[:24]


def _definition(tool, name, bindings, modern):
    original = tool.inputSchema
    implicit = 'type' not in original
    adapted = name != tool.name or implicit
    dialect = 'https://json-schema.org/draft/2020-12/schema'
    if adapted and original.get('$schema', dialect) not in (dialect, dialect+'#'):
        raise ToolError('Use a 2020-12 schema for an adapted MCP tool.')
    # Adding an object constraint only narrows what can validate. Retain all
    # other constraints, even for an empty schema or one using local $refs.
    schema = {**original, 'type':'object'} if implicit else original
    extra = tool.model_dump(mode='json', include={'outputSchema', 'annotations'})
    if adapted:
        extra.update(upstream_name=tool.name, upstream_schema=original)
    if tool.outputSchema is not None:
        if len(encode(tool.outputSchema)) > 65536:
            raise ToolError('Output schema too large.')
        Draft202012Validator.check_schema(tool.outputSchema)
    spec = descriptor(name, tool.description or '', schema, extra=extra)
    if name != tool.name:
        spec['upstream_name'] = tool.name
    if implicit:
        spec['adapted_schema'] = True
    if adapted or bindings or modern and tool.annotations and tool.annotations.destructiveHint is True:
        spec.update(requires_review=True, direct_only=True)
        spec['description'] = ('Direct requests need owner review. Agents cannot use this tool. ' +
            ('Some arguments also appear in HTTP headers. ' if bindings else '') + spec['description'])
    elif tool.annotations and tool.annotations.readOnlyHint is True and tool.annotations.destructiveHint is not True:
        spec['read_only'] = True
    return spec


class Catalog:
    """One complete discovery. Never look up a tool using an app-supplied upstream name."""
    def __init__(self):
        self.definitions = {}
        self.entries = {}
        self.omitted = Counter()
        self._names, self._aliases = set(), set()
        self.count = 0

    def _consider(self, raw, modern, shop):
        self.count += 1
        if self.count > 256:
            raise ToolError('Use at most 256 MCP items, including unsupported definitions.')
        if not isinstance(raw, dict):
            return 'definition'
        original = raw.get('name')
        name = _alias(original)
        if not name:
            return 'name'
        if original in self._names or name in self._aliases:
            raise ToolError('Duplicate MCP tool names or aliases. Resolve the conflict before connecting.')
        self._names.add(original)
        self._aliases.add(name)
        try:
            tool = types.Tool.model_validate(raw, strict=True)
        except ValidationError:
            return 'definition'
        if shop and (original not in modern_mcp.SHOP_READS or not tool.annotations
                     or tool.annotations.readOnlyHint is not True or tool.annotations.destructiveHint is not False):
            return 'policy'
        try:
            bindings = modern_mcp._bindings(tool.inputSchema) if modern else ()
        except (ValueError, RecursionError):
            return 'header'
        try:
            if len(encode(raw)) > 160_000:
                return 'definition'
            spec = _definition(tool, name, bindings, modern)
        except (SchemaError, ValueError, RecursionError, TypeError):
            return 'schema'
        self.definitions[name] = spec
        self.entries[name] = (tool, bindings)

    async def read(self, client):
        modern = isinstance(client, modern_mcp.ModernSession)
        cursor = None
        for _ in range(32):
            params = types.PaginatedRequestParams(cursor=cursor) if cursor else None
            if modern:
                page = await client.list_tools(params=params)
            elif isinstance(client, ClientSession):
                page = await client.send_request(types.ClientRequest(types.ListToolsRequest(params=params)), ToolPage)
            else:
                raise ToolError('Unrecognized MCP client.')
            for raw in page.tools:
                if reason := self._consider(raw, modern, modern and client.shop):
                    self.omitted[reason] += 1
            cursor = page.nextCursor
            if not cursor:
                return
        raise ToolError('Incomplete MCP tool list. Check pagination on the server.')

    async def call(self, client, name, arguments, progress):
        tool, bindings = self.entries[name]
        if isinstance(client, modern_mcp.ModernSession):
            return await client.call_tool(tool, bindings, arguments, progress_callback=progress)
        # Avoid the SDK's page-wide cache refresh for unknown names. Match
        # its typed result and offline output validation on the selected tool.
        request = types.CallToolRequest(params=types.CallToolRequestParams(name=tool.name, arguments=arguments))
        result = await client.send_request(types.ClientRequest(request), types.CallToolResult, progress_callback=progress)
        if not result.isError and tool.outputSchema is not None:
            try:
                if result.structuredContent is None:
                    raise ValueError
                validate(result.structuredContent, tool.outputSchema, registry=Registry())
            except Exception:
                raise ToolError('MCP output does not match the reviewed output schema.') from None
        return result

    def public(self, kind):
        if not self.definitions:
            raise ToolError('No supported MCP tools or selected items. Check server access, names and schemas.')
        data = dict(kind=kind, tools=list(self.definitions.values()))
        if self.omitted:
            data['skipped'] = dict(count=self.omitted.total(), reasons=dict(self.omitted))
        return data
