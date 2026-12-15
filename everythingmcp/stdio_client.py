"""Newline-delimited MCP frontend for hosts without HTTP or browser sign-in.

This is an app client with its own grant. It never consumes owner credentials,
reads Hitch's database, or shares any state with the one-turn ACP bridge.
"""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import sys
from threading import BoundedSemaphore, Lock

import httpx

if not __package__:  # isolated Python (-I) direct script, independent of host cwd
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from everythingmcp import stdio_auth
else:
    from . import stdio_auth

MAX_LINE = 1_000_000
MAX_REPLY = 16_000_000
VERSION = 'io.modelcontextprotocol/protocolVersion'


def command(endpoint, profile):
    """The same executable can be launched by a desktop host with an empty PATH."""
    stdio_auth.check_endpoint(endpoint)
    stdio_auth.check_profile(profile)
    if getattr(sys, 'frozen', False):
        exe = Path(sys.executable).with_name('HitchCLI.exe' if sys.platform == 'win32' else 'HitchCLI')
        args = ['stdio']
    else:
        exe = Path(sys.executable).absolute()
        args = ['-I', str(Path(__file__).absolute())]
    if not exe.is_file() or str(exe).startswith(('\\\\', '//')):
        raise ValueError('Install the local Hitch CLI before setting up a stdio app.')
    return {'command': str(exe), 'args': [*args, '--endpoint', endpoint, '--profile', profile]}


def _error(ident, message, code=-32001):
    return {'jsonrpc': '2.0', 'id': ident, 'error': {'code': code, 'message': message}}


def _headers(request):
    # Legacy sessions negotiate through initialize. Modern single messages bind
    # their own protocol version, method and target in HTTP headers.
    headers = {'Accept': 'application/json, text/event-stream', 'Content-Type': 'application/json'}
    params = request.get('params', {})
    meta = params.get('_meta', {})
    if isinstance(meta, dict) and VERSION in meta:
        version = meta[VERSION]
        method = request['method']
        if (not isinstance(version, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', version)
                or not re.fullmatch(r'[a-zA-Z0-9_./-]{1,150}', method)):
            raise ValueError('Invalid MCP metadata')
        headers.update({'MCP-Protocol-Version': version, 'Mcp-Method': method})
        if method in ('tools/call', 'prompts/get', 'resources/read'):
            target = params.get('uri' if method == 'resources/read' else 'name')
            if not isinstance(target, str) or not 1 <= len(target.encode()) <= 4096:
                raise ValueError('Invalid MCP target')
            if re.fullmatch(r'[\x21-\x7e]+', target) and not target.startswith('=?base64?'):
                headers['Mcp-Name'] = target
            else:
                headers['Mcp-Name'] = '=?base64?' + base64.b64encode(target.encode()).decode() + '?='
    return headers


def forward(client, endpoint, profile, request):
    """Return only matching JSON-RPC responses. Never relay raw HTTP failures."""
    ident = request.get('id')
    try:
        headers = _headers(request)
        data = json.dumps(request, allow_nan=False, ensure_ascii=False, separators=(',', ':')).encode()
    except (ValueError, TypeError, RecursionError):
        return _error(ident, 'Invalid MCP parameters.', -32602)
    try:
        headers['Authorization'] = 'Bearer ' + stdio_auth.token(endpoint, profile)
    except ValueError as error:
        return _error(ident, str(error))
    problem = _error(ident, 'Unexpected response. Check the Hitch endpoint and status before retrying.')
    try:
        with client.stream('POST', endpoint, content=data, headers=headers) as response:
            if response.status_code == 401:
                return _error(ident, 'Hitch access expired or was revoked. Sign in again for this app.')
            if response.status_code == 429:
                return _error(ident, 'Hitch rate limit reached. Wait before trying again.')
            if response.status_code == 202 and ident is None:
                return None
            if (response.status_code not in (200, 400) or
                    response.headers.get('content-type', '').partition(';')[0] != 'application/json'):
                return problem
            raw = bytearray()
            for chunk in response.iter_bytes():
                if len(raw) + len(chunk) > MAX_REPLY:
                    return _error(ident, 'Hitch response too large. Narrow the request.')
                raw.extend(chunk)
        result = json.loads(raw)
        if (not isinstance(result, dict) or result.get('jsonrpc') != '2.0'
                or type(result.get('id')) is not type(ident) or result.get('id') != ident
                or ('result' in result) == ('error' in result)):
            return problem
        return result
    except httpx.HTTPError:
        return _error(ident, 'Hitch unavailable. Check the local service and task status before retrying.')
    except (ValueError, RecursionError):
        return problem


def serve(endpoint, profile, source, sink):
    stdio_auth.check_endpoint(endpoint)
    if profile:
        stdio_auth.check_profile(profile)
    writer = Lock()
    capacity = BoundedSemaphore(8)

    def emit(reply):
        try:
            line = json.dumps(reply, ensure_ascii=True, allow_nan=False, separators=(',', ':')).encode()
        except (ValueError, RecursionError):
            line = json.dumps(_error(reply.get('id'), 'Invalid MCP response.')).encode()
        with writer:
            sink.write(line + b'\n')
            sink.flush()

    def process(request):
        try:
            result = forward(client, endpoint, profile, request)
            if 'id' in request:
                emit(result)
        finally:
            capacity.release()

    # Hitch accepts independent stateless calls. Bound work to permit progress
    # and cancellation calls while another task is pending. Never replay a call.
    with httpx.Client(timeout=httpx.Timeout(180, connect=5), trust_env=False, follow_redirects=False) as client:
        with ThreadPoolExecutor(max_workers=4, thread_name_prefix='hitch-stdio') as pool:
            while line := source.readline(MAX_LINE + 2):
                if len(line.rstrip(b'\r\n')) > MAX_LINE:
                    while line and not line.endswith(b'\n'):
                        line = source.readline(MAX_LINE + 2)
                    emit(_error(None, 'MCP request too large.', -32600))
                    continue
                if not line.strip():
                    continue
                try:
                    request = json.loads(line.decode('utf-8'))
                except (ValueError, RecursionError):
                    emit(_error(None, 'Use one UTF-8 JSON-RPC request per line.', -32700))
                    continue
                if (not isinstance(request, dict) or request.get('jsonrpc') != '2.0'
                        or not isinstance(request.get('method'), str)
                        or not isinstance(request.get('params', {}), dict)
                        or ('id' in request and type(request['id']) not in (int, str))):
                    emit(_error(None, 'Invalid JSON-RPC request.', -32600))
                    continue
                capacity.acquire()
                pool.submit(process, request)


def main(argv=None):
    parser = argparse.ArgumentParser(prog='hitch stdio', description='Connect a local stdio MCP host to Hitch.')
    parser.add_argument('--endpoint', required=True, help='Local Hitch http://127.0.0.1:PORT/mcp endpoint')
    parser.add_argument('--profile', help='Named vault profile. Omit to require a scoped HITCH_CLIENT_TOKEN.')
    parser.add_argument('--login', action='store_true', help='Request access in a browser and exit.')
    args = parser.parse_args(argv)
    try:
        stdio_auth.check_endpoint(args.endpoint)
        if args.login:
            stdio_auth.check_profile(args.profile)
            stdio_auth.sign_in(args.endpoint, args.profile)
            print('Hitch sign-in complete. Restart the MCP client.', file=sys.stderr)
        else:
            serve(args.endpoint, args.profile, sys.stdin.buffer, sys.stdout.buffer)
    except ValueError as error:
        parser.error(str(error))
    except (BrokenPipeError, KeyboardInterrupt):
        return


if __name__ == '__main__':
    main()
