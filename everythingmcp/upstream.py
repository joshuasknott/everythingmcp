"""Reviewed, declarative read-only MCP sources. No runtime plugin imports."""
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from .google_mcp import call_mcp
from .provider import item, ProviderError


def field(record, key, maximum, *, optional=False):
    value = record.get(key, '') if isinstance(record,dict) else None
    if not isinstance(value,str) or len(value)>maximum or (not optional and not value.strip()):
        raise ProviderError('Invalid upstream MCP response')
    return value


class Upstream:
    def __init__(self, spec):
        if not isinstance(spec,dict) or set(spec)!={'name','endpoint','tools'}:
            raise ValueError('Specify a name, endpoint and tools for each MCP source')
        tools = spec['tools']
        if (not isinstance(tools,dict) or set(tools)!={'identity','search','read'}
                or any(not isinstance(v,str) or not re.fullmatch(r'[a-zA-Z0-9_.-]{1,100}',v) for v in tools.values())
                or len(set(tools.values()))!=3):
            raise ValueError('Map three distinct read-only tools for identity, search and read')
        self.name = spec['name']
        if not isinstance(self.name,str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9 _.-]{0,49}',self.name):
            raise ValueError('Invalid MCP source name')
        endpoint = spec['endpoint']
        if not isinstance(endpoint,str) or not re.fullmatch(r'[!-~]{1,1024}',endpoint) or '\\' in endpoint:
            raise ValueError('Invalid MCP endpoint')
        u = urlsplit(endpoint)
        if (not u.hostname or u.username is not None or u.password is not None or u.query or u.fragment
                or u.port == 0 or (u.scheme!='https' and not (u.scheme=='http' and u.hostname in ('127.0.0.1','::1')))):
            raise ValueError('Use HTTPS or a loopback HTTP endpoint without secrets, query or fragment')
        self.endpoint = endpoint
        self.tools = dict(tools)
        # An operator retargeting a tool or hostname must reconnect the account.
        self.id = 'mcp-'+hashlib.sha256(json.dumps(spec,sort_keys=True).encode()).hexdigest()[:24]
        self.meta = dict(id=self.id,name='MCP · '+self.name,manual_only=True,configured=False,
                         guide='Reviewed source at '+endpoint+'. Supply a separate, read-only token for this server.',
                         supports_write=False,upstream=True)

    def call(self, token, operation, arguments):
        try:
            return call_mcp(self.endpoint,token,self.tools[operation],arguments)
        except ProviderError:
            raise ProviderError('Upstream MCP call failed. Check the source, tool mapping and token.') from None

    def identity(self, token):
        return field(self.call(token,'identity',{}),'identity',200)

    def convert(self, row, *, read=False):
        return item(field(row,'id',512),field(row,'title',250),
                    field(row,'text',100000,optional=True) if read else '',
                    field(row,'date',100,optional=True),'document')

    def search(self, token, q, cursor):
        args = {'query':q}
        if cursor:
            args['cursor'] = cursor
        response = self.call(token,'search',args)
        rows = response.get('items') if isinstance(response,dict) else None
        if not isinstance(rows,list) or len(rows)>100:
            raise ProviderError('Invalid upstream MCP result page')
        next_cursor = field(response,'nextCursor',4096,optional=True) if response.get('nextCursor') is not None else None
        return [self.convert(row) for row in rows],next_cursor or None

    def read(self, token, native):
        return self.convert(self.call(token,'read',{'id':field({'id':native},'id',512)}),read=True)


def load_catalog(path):
    if not path:
        return {}
    specs = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if not isinstance(specs,list) or len(specs)>32:
        raise ValueError('Use a JSON array with up to 32 MCP sources')
    result = {}
    names = set()
    for spec in specs:
        source = Upstream(spec)
        if source.name.casefold() in names:
            raise ValueError('Use unique MCP source names')
        names.add(source.name.casefold())
        result[source.id] = source
    return result
