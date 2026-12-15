"""Run with python -m scripts.check_preset_metadata. No client registration or token exchange."""
import argparse
from concurrent.futures import ThreadPoolExecutor

from everythingmcp import presets, tool_oauth
from everythingmcp.tool_sources import ToolError


def check(row):
    try:
        # Only anonymous protocol discovery and public sign-in metadata.
        # A pretend ID selects registered-client validation. It never goes on the wire.
        registered = row.get('registeredClient', False)
        result = tool_oauth.discover(row['url'], tool_oauth.DEFAULT_REDIRECT,
                                     client_id='placeholder' if registered else '',
                                     scopes=row.get('scopes',''), confidential=registered,
                                     modern=row.get('modern',False))
        if registered:
            return 'registered client required'
        return 'dynamic registration' if result['registration'] else 'client metadata document'
    except ToolError as exc:
        return 'unverified · ' + str(exc)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--strict', action='store_true', help='Fail if any provider is unavailable.')
    args = parser.parse_args()
    rows = [row for row in presets.HTTP if row['url'] and row['oauth']]
    failures = 0
    with ThreadPoolExecutor(max_workers=5) as pool:
        for row, status in zip(rows, pool.map(check, rows)):
            print(row['name'], '|', status)
            failures += status.startswith('unverified')
    print(f'Validated {len(rows)-failures}/{len(rows)} public OAuth metadata chains. No sign-ins or tool calls.')
    return int(bool(failures and args.strict))


if __name__ == '__main__':
    raise SystemExit(main())
