"""Explicit sign-in for the local stdio client. No browser on server launch.

Only Hitch's own loopback OAuth server is supported. No metadata supplied by
a peer can redirect a code, verifier, refresh token or bearer to a third party.
"""
import base64
from contextlib import contextmanager
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import re
import secrets
import sys
import time
from urllib.parse import parse_qsl, urlencode, urlsplit
import webbrowser

import httpx


def check_endpoint(endpoint):
    if not isinstance(endpoint, str) or not re.fullmatch(r'http://127\.0\.0\.1:[1-9][0-9]{0,4}/mcp', endpoint):
        raise ValueError('Use the local Hitch MCP endpoint.')
    if not urlsplit(endpoint).port:
        raise ValueError('Check the Hitch port.')
    return endpoint.removesuffix('/mcp')


def check_profile(profile):
    if not isinstance(profile, str) or not re.fullmatch(r'[a-z][a-z0-9-]{0,47}', profile):
        raise ValueError('Use a short, lowercase profile name with only letters, digits and dashes.')


def valid_token(token):
    return isinstance(token, str) and bool(re.fullmatch(r'emcp_(?:at_)?[A-Za-z0-9_-]{43}', token))


def _native_store():
    if sys.platform not in ('win32', 'darwin'):
        raise ValueError('Use a private HITCH_CLIENT_TOKEN environment variable on this platform.')
    from .desktop import credential_store, data_dir
    directory = data_dir()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    return credential_store(), directory


@contextmanager
def _exclusive(path):
    """A rotated refresh token may only be used once, even across app processes."""
    with path.open('a+b') as lock:
        if os.name == 'nt':
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _callback(handler, state, origin):
    """Ignore spurious requests (including favicons) until state and issuer match."""
    target = urlsplit(handler.path)
    if (target.scheme or target.netloc or target.path != '/hitch' or target.fragment or
            handler.headers.get('Host') != f'127.0.0.1:{handler.server.server_port}'):
        return None
    pairs = parse_qsl(target.query, keep_blank_values=True, max_num_fields=8)
    params = dict(pairs)
    if (len(pairs) != len(params) or params.get('iss') != origin + '/' or
            not hmac.compare_digest(params.get('state', '').encode(), state.encode())):
        return None
    if 'error' in params:
        return ''
    code = params.get('code', '')
    return code if re.fullmatch(r'[A-Za-z0-9_-]{43}', code) else None


def _authorize(client, origin, endpoint, profile, launch):
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    code = None

    class Handler(BaseHTTPRequestHandler):
        timeout = 2

        def log_message(self, *_):
            pass  # callback URLs are private

        def do_GET(self):
            nonlocal code
            try:
                code = _callback(self, state, origin)
            except ValueError:
                code = None
            self.send_response(400 if code is None else 200)
            self.send_header('Content-Type', 'text/plain; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.end_headers()
            self.wfile.write(b'Invalid sign-in request.' if code is None else
                             b'Return to Hitch to check sign-in. You can close this tab.')

    class Listener(HTTPServer):
        allow_reuse_address = False

        def handle_error(self, *_):
            pass

    with Listener(('127.0.0.1', 0), Handler) as listener:
        redirect = f'http://127.0.0.1:{listener.server_port}/hitch'
        label = 'Hitch stdio · ' + profile
        response = client.post(origin + '/register', json=dict(
            client_name=label, redirect_uris=[redirect], token_endpoint_auth_method='none',
            grant_types=['authorization_code', 'refresh_token'], response_types=['code'], scope='mcp'))
        identity = response.raise_for_status().json()['client_id']
        if not isinstance(identity, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', identity):
            raise ValueError('Unexpected registration response.')
        query = urlencode(dict(response_type='code', client_id=identity, redirect_uri=redirect,
                               state=state, code_challenge=challenge, code_challenge_method='S256',
                               resource=endpoint, scope='mcp'))
        if not launch(origin + '/authorize?' + query):
            raise ValueError('Could not open the sign-in page.')
        deadline = time.monotonic() + 180
        listener.timeout = 0.5
        while code is None and time.monotonic() < deadline:
            listener.handle_request()
    if not code:
        raise ValueError('Sign-in cancelled or timed out.')
    return identity, dict(grant_type='authorization_code', code_verifier=verifier,
                          code=code, redirect_uri=redirect)


def _exchange(client, origin, endpoint, identity, data):
    result = client.post(origin + '/token', data=dict(client_id=identity, resource=endpoint,
                                                       **data)).raise_for_status().json()
    access = result['access_token']
    refresh = result['refresh_token']
    lifetime = result['expires_in']
    if (not valid_token(access) or not access.startswith('emcp_at_') or
            not re.fullmatch(r'emcp_rt_[A-Za-z0-9_-]{43}', refresh) or
            result['token_type'].lower() != 'bearer' or not 0 < lifetime <= 86400):
        raise ValueError('Unexpected token response.')
    return dict(client=identity, endpoint=endpoint, access=access, refresh=refresh,
                expires=time.time() + lifetime)


def _credentials(endpoint, profile, *, authorize=False, launch=webbrowser.open):
    origin = check_endpoint(endpoint)
    check_profile(profile)
    store, directory = _native_store()
    key = hashlib.sha256((endpoint + '/' + profile).encode()).hexdigest()
    service = 'Hitch stdio ' + key
    with httpx.Client(timeout=8, follow_redirects=False, trust_env=False) as client:
        if authorize:
            identity, data = _authorize(client, origin, endpoint, profile, launch)
        with _exclusive(directory/'stdio.lock'):
            if not authorize:
                saved = json.loads(store.get_password(service, profile) or '{}')
                if saved.get('endpoint') != endpoint or not valid_token(saved.get('access')):
                    raise ValueError('Missing sign-in')
                if saved['expires'] > time.time() + 90:
                    return saved['access']
                identity = saved['client']
                data = dict(grant_type='refresh_token', refresh_token=saved['refresh'])
            result = _exchange(client, origin, endpoint, identity, data)
            encoded = json.dumps(result)
            store.set_password(service, profile, encoded)
            if store.get_password(service, profile) != encoded:
                raise ValueError('Could not verify system credential storage.')
            return result['access']


def sign_in(endpoint, profile, **options):
    try:
        _credentials(endpoint, profile, authorize=True, **options)
    except Exception:
        raise ValueError('Sign-in did not complete. Check the system credential store and retry in Hitch.') from None
    return {'ok': True}


def token(endpoint, profile):
    """A configured profile must never fall back to a different grant."""
    if profile:
        try:
            return _credentials(endpoint, profile)
        except Exception:
            raise ValueError('Sign in to this app again through Hitch.') from None
    bearer = os.getenv('HITCH_CLIENT_TOKEN')
    if not valid_token(bearer):
        raise ValueError('Set HITCH_CLIENT_TOKEN to a scoped app token or sign in to a named profile.')
    return bearer
