"""Single deterministic MCP tool for ACP transport tests."""
import os

from mcp.server.fastmcp import FastMCP


server = FastMCP('Synthetic checkout')


@server.tool()
def check_checkout(site: str) -> str:
    if os.environ.get('TEST_RUN_ID') != 'bridge-test' or site != 'https://checkout.example.test':
        raise ValueError('Unknown fixture')
    return 'HTTP 502 on checkout at ' + site


if __name__ == '__main__':
    server.run(transport='stdio')
