"""Minimal, dependency-free legacy MCP stdio transport for a single ACP turn.

The only authority is a short-lived, randomly generated ticket in the process
environment. The broker checks it and the parent grant for each request.
"""
import http.client
import json
import os
import sys


def main():
    port = int(os.environ.pop('HITCH_BRIDGE_PORT'))
    ticket = os.environ.pop('HITCH_BRIDGE_TICKET')

    def dispatch(method, params):
        if method == 'initialize':
            version = params.get('protocolVersion')
            versions = ('2025-11-25', '2025-06-18', '2025-03-26', '2024-11-05')
            return dict(protocolVersion=version if version in versions else versions[0],
                        serverInfo=dict(name='Hitch', version='2.1.1'), capabilities={'tools':{}})
        if method == 'ping':
            return {}
        if method not in ('tools/list', 'tools/call'):
            raise ValueError()
        client = http.client.HTTPConnection('127.0.0.1', port, timeout=1530)
        try:
            client.request('POST', '/bridge', json.dumps(dict(method=method, params=params)),
                           {'Authorization':'Bearer ' + ticket, 'Content-Type':'application/json'})
            response = client.getresponse()
            if response.status != 200:
                raise ValueError()
            return json.loads(response.read(1_000_001))
        finally:
            client.close()

    while True:
        line = sys.stdin.buffer.readline(1_000_001)
        if not line or len(line) > 1_000_000:
            return
        reply = {'jsonrpc':'2.0','id':None}
        try:
            body = json.loads(line)
            if 'id' not in body:
                continue
            reply['id'] = body['id']
            reply['result'] = dispatch(body['method'], body.get('params', {}))
        except Exception:
            reply['error'] = {'code':-32603, 'message':'Tool unavailable for this task'}
        sys.stdout.buffer.write(json.dumps(reply, allow_nan=False).encode('ascii') + b'\n')
        sys.stdout.buffer.flush()


if __name__ == '__main__':
    main()
