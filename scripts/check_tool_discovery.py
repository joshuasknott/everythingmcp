"""Check public MCP OAuth metadata without registration, tool calls or sign-in."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from everythingmcp import tool_oauth
from everythingmcp.mcp_auth import fetch_cimd_document, validate_cimd_document
from everythingmcp.tool_sources import ToolError


ENDPOINTS = {
    'atlassian':'https://mcp.atlassian.com/v1/mcp/authv2',
    'figma':'https://mcp.figma.com/mcp',
    'linear':'https://mcp.linear.app/mcp',
    'notion':'https://mcp.notion.com/mcp',
    'sentry':'https://mcp.sentry.dev/mcp',
    'stripe':'https://mcp.stripe.com',
    'vercel':'https://mcp.vercel.com',
}


def check(name):
    try:
        meta = tool_oauth.discover(ENDPOINTS[name],tool_oauth.DEFAULT_REDIRECT)
    except ToolError as error:
        print(name,'FAILED',error,flush=True)
        return False
    registration = 'Client metadata' if meta['client_id'] else 'Dynamic registration'
    print(name, urlsplit(meta['issuer']).hostname, registration, meta['method'],
          len(meta['scope'].split()),'requested scopes',flush=True)
    return True


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument('--service',choices=sorted(ENDPOINTS),action='append')
    selection.add_argument('--all',action='store_true')
    args = parser.parse_args()
    address = tool_oauth.CLIENT_DOCUMENT
    document = fetch_cimd_document(address)
    validate_cimd_document(address,document)
    if document['redirect_uris'] != [tool_oauth.DEFAULT_REDIRECT]:
        raise SystemExit('Unexpected desktop callback in published client metadata')
    print('Published Hitch client ID and callback verified.')
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(check,sorted(ENDPOINTS) if args.all else args.service))
    if not all(results):
        raise SystemExit(1)
    print('PASS. Anonymous initialize and metadata discovery only. No provider access verified.')
