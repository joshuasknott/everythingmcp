"""Opt in to anonymous public metadata checks. Never install software or call a tool."""
import argparse
from types import SimpleNamespace
from unittest.mock import patch

from everythingmcp import directories, modern_mcp, tool_sources


def registries():
    runtime = SimpleNamespace(enabled=True, store=SimpleNamespace(demo=False))
    for kind, query in (('acp', 'codex'), ('mcp', 'filesystem')):
        result = directories.manage(runtime, 'search_directory', dict(kind=kind, query=query, confirm=True))
        rows = result['items']
        if not rows or not all(row['id'] and row['version'] for row in rows):
            raise ValueError('Missing or incomplete public listings.')
        unit = 'listing' if len(rows) == 1 else 'listings'
        print(f'{kind.upper()} returned {len(rows)} {unit} for {query}.')


def shop():
    config = tool_sources.validate_config(dict(kind='http', url='https://mcp.shop.com/',
                                               modern=True, public_only=True, timeout=20))
    original = modern_mcp.ModernSession._rpc
    calls = []

    async def read_only(session, method, *args, **kwargs):
        if method not in ('server/discover', 'tools/list'):
            raise ValueError('Only anonymous discovery is allowed.')
        calls.append(method)
        return await original(session, method, *args, **kwargs)

    with patch.object(modern_mcp.ModernSession, '_rpc', read_only):
        tools = tool_sources.discover(config)['tools']
    if not calls or calls[0] != 'server/discover' or 'tools/list' not in calls:
        raise ValueError('Expected MCP discovery and tools listing.')
    if (not {'search_catalog'} <= {item['name'] for item in tools} <= modern_mcp.SHOP_READS
            or not all(t['read_only'] for t in tools)):
        raise ValueError('Unexpected Shop catalogue, check public read capabilities.')
    print(f'Shop exposed {len(tools)} approved public read tools. No tool calls.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument('--registries', action='store_true', help='Search public ACP and MCP registries.')
    selection.add_argument('--shop', action='store_true', help='Check anonymous Shop MCP discovery.')
    selection.add_argument('--all', action='store_true', help='Run both checks.')
    args = parser.parse_args()
    if args.registries or args.all:
        registries()
    if args.shop or args.all:
        shop()


if __name__ == '__main__':
    main()
