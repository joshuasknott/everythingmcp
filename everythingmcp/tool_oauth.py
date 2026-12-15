"""OAuth for owner-selected MCP tools. Never accepts an app's Hitch credential."""
import asyncio
import base64
import hashlib
import http.client
import json
import re
import secrets
import socket
import time
from urllib.parse import quote_plus, urlencode, urlsplit
from urllib.request import parse_http_list

import httpx

from . import registry
from .mcp_auth import _PinnedHTTPSConnection, _is_public_ip
from .tool_sources import ToolError

# Zoom publishes resource metadata on the parent host. Trust only this
# documented, fixed pair and check both the resource and the issuer below.
ZOOM_MCP = 'https://mcp.zoom.us/mcp/zoom/streamable'
ZOOM_METADATA = 'https://zoom.us/.well-known/oauth-protected-resource/mcp/zoom/streamable'
CALLBACK = '/tools/oauth/callback'
CLIENT_DOCUMENT = 'https://withhitch.vercel.app/oauth-client.json'
DEFAULT_REDIRECT = 'http://127.0.0.1:8765' + CALLBACK
INVALID = 'Invalid tool sign-in response. Check the provider and try again.'
RENEW = 'Tool sign-in expired. Ask the owner to check this source in Tools and connect a new profile.'


def _endpoint(url, resource):
    """Remote metadata can never direct Hitch to a local service."""
    if not isinstance(url, str) or not re.fullmatch(r'[!-~]{1,2048}', url) or any(c in url for c in '\\?#'):
        raise ToolError('Expected an endpoint without credentials, query strings or fragments.')
    try:
        p = urlsplit(url)
        port = p.port
    except ValueError:
        raise ToolError('Invalid sign-in address.') from None
    if not re.fullmatch(r'(?:[a-zA-Z0-9.-]+|\[[a-fA-F0-9:]+\])(?::[0-9]+)?', p.netloc) or not p.hostname or port == 0:
        raise ToolError('Invalid sign-in address.')
    if p.scheme != 'https' and not (p.scheme == 'http' and p.hostname in ('127.0.0.1','::1')
                                    and (p.scheme, p.netloc) == urlsplit(resource)[:2]):
        raise ToolError('Sign-in requires HTTPS or the same loopback server.')
    return p


def _request(url, resource, *, form=None, body=None, probe=False, basic=None):
    """One bounded request. No redirects, proxy environment, shared cookies or DNS re-resolution."""
    p = _endpoint(url, resource)
    headers = {'Accept':'application/json', 'User-Agent':'Hitch'}
    data = None
    if form is not None:
        data = urlencode(form).encode()
        headers['Content-Type'] = 'application/x-www-form-urlencoded'
        if basic:
            pair = ':'.join(quote_plus(value) for value in basic)
            headers['Authorization'] = 'Basic ' + base64.b64encode(pair.encode()).decode()
    elif body is not None:
        data = registry.encode(body).encode()
        headers['Content-Type'] = 'application/json'
    if probe:
        headers['Accept'] += ', text/event-stream'
        if body and body.get('method') == 'server/discover':
            from .modern_mcp import VERSION
            headers['MCP-Protocol-Version'] = VERSION
            headers['Mcp-Method'] = 'server/discover'
    try:
        if p.scheme == 'http':
            client = http.client.HTTPConnection(p.hostname, p.port, timeout=8)
        else:
            ips = [entry[4][0] for entry in socket.getaddrinfo(p.hostname, p.port or 443, type=socket.SOCK_STREAM)]
            if not ips or not all(_is_public_ip(ip) for ip in ips):
                raise ToolError('OAuth requires a public HTTPS service or a local loopback server.')
            client = _PinnedHTTPSConnection(p.hostname, p.port or 443, ips[0], timeout=8)
        try:
            client.request('POST' if data else 'GET', p.path or '/', data, headers)
            response = client.getresponse()
            if probe:
                return response.status, response.getheader('WWW-Authenticate', '')
            if response.status not in (200,201):
                return response.status, {}
            raw = response.read(65537)
            if len(raw) > 65536 or response.headers.get_content_type() != 'application/json':
                raise ToolError(INVALID)
            result = json.loads(raw.decode())
            if not isinstance(result, dict):
                raise ToolError(INVALID)
            return response.status, result
        finally:
            client.close()
    except ToolError:
        raise
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        raise ToolError('Could not read tool sign-in information. Check the endpoint and provider.') from None


def _metadata(urls, resource):
    for url in dict.fromkeys(urls):
        status, result = _request(url, resource)
        if status == 200:
            return result
        if status in (408,429) or 500 <= status < 600:
            raise ToolError(f'The provider could not serve its sign-in details (HTTP {status}). Try again later. No credentials were sent.')
        if status not in (404,405):
            break
    raise ToolError('No supported sign-in metadata. Check the MCP URL or use a dedicated bearer token.')


def _challenge(value):
    result = {}
    bearer = False
    for part in parse_http_list(value):
        scheme = re.match(r'^([\w-]+)\s+(?!=)', part)
        if scheme:
            bearer = scheme[1].lower() == 'bearer'
            part = part[scheme.end():]
        if bearer:
            name, _, value = part.partition('=')
            name = name.strip().lower()
            if name in ('resource_metadata','scope'):
                if name in result:
                    raise ToolError('Ambiguous sign-in challenge.')
                result[name] = value.strip().strip('"')
    return result


def _scope(text):
    if (not isinstance(text,str) or len(text) > 2048 or
            any(not re.fullmatch(r'[\x21\x23-\x5b\x5d-\x7e]+', s) for s in text.split(' ') if s)):
        raise ToolError('Invalid scopes. Use space-separated scope names.')
    return ' '.join(dict.fromkeys(text.split()))


def _strings(doc,key):
    values = doc.get(key, [])
    if not isinstance(values,list) or not all(isinstance(v,str) for v in values):
        raise ToolError(INVALID)
    return values


def discover(url, redirect, client_id='', scopes='', confidential=False, *, modern=False):
    """Discover a reviewed resource and validate one issuer before registering or sending credentials."""
    p = _endpoint(url,url)
    base = p.scheme + '://' + p.netloc
    if modern:
        from .modern_mcp import client_metadata
        probe = dict(jsonrpc='2.0', id=1, method='server/discover', params=dict(_meta=client_metadata()))
    else:
        probe = dict(jsonrpc='2.0', id=1, method='initialize',
                     params=dict(protocolVersion='2025-11-25', capabilities={}, clientInfo=dict(name='Hitch',version='1')))
    status, header = _request(url, url, probe=True, body=probe)
    challenge = _challenge(header) if status in (401,403) else {}
    root = base + '/.well-known/oauth-protected-resource'
    metadata = challenge.get('resource_metadata')
    zoom = url == ZOOM_MCP and metadata == ZOOM_METADATA
    if metadata and _endpoint(metadata, url)[:2] != p[:2] and not zoom:
        raise ToolError('The sign-in challenge names a different server.')
    info = _metadata([metadata] if metadata else [root + p.path.rstrip('/'), root], url)
    resource = info.get('resource')
    if resource not in (url,base,base+'/'):
        raise ToolError('This sign-in is for a different MCP resource.')
    issuers = _strings(info,'authorization_servers')
    if zoom and (resource != ZOOM_MCP or issuers != ['https://zoom.us']):
        raise ToolError('The Zoom metadata does not match the selected service.')
    if not issuers:
        raise ToolError('No authorization server advertised.')
    issuer = issuers[0]
    auth = _endpoint(issuer, url)
    home = auth.scheme + '://' + auth.netloc
    path = auth.path.rstrip('/')
    doc = _metadata([home+'/.well-known/oauth-authorization-server'+path,
                     home+'/.well-known/openid-configuration'+path,
                     home+path+'/.well-known/openid-configuration'], url)
    if doc.get('issuer') != issuer:
        raise ToolError('The authorization server did not confirm its issuer.')
    if 'S256' not in _strings(doc,'code_challenge_methods_supported'):
        raise ToolError('This server does not advertise S256 proof keys (PKCE).')
    if ('grant_types_supported' in doc and 'authorization_code' not in _strings(doc,'grant_types_supported')
            or 'response_types_supported' in doc and 'code' not in _strings(doc,'response_types_supported')):
        raise ToolError('This provider does not support an authorization code.')
    requires_iss = doc.get('authorization_response_iss_parameter_supported') is True
    for name in ('authorization_endpoint', 'token_endpoint'):
        if _endpoint(doc.get(name), url)[:2] != auth[:2] and not requires_iss:
            raise ToolError('This issuer must confirm its identity when using separate sign-in domains.')
    methods = _strings(doc,'token_endpoint_auth_methods_supported')
    secret_method = next((m for m in ('client_secret_basic','client_secret_post') if not methods or m in methods),None)
    method = 'none' if not confidential and (not methods or 'none' in methods) else secret_method
    if not method:
        raise ToolError('This provider requires a different client authentication method.')
    registration = ''
    if confidential and not client_id:
        raise ToolError('Enter the registered client ID for this secret.')
    if client_id:
        if not isinstance(client_id,str) or not re.fullmatch(r'[!-~]{1,2048}', client_id):
            raise ToolError('Enter the registered client ID.')
        if method != 'none' and not confidential:
            raise ToolError('This provider also requires the registration secret. Check OAuth settings.')
    elif method == 'none' and doc.get('client_id_metadata_document_supported') is True and redirect == DEFAULT_REDIRECT:
        client_id = CLIENT_DOCUMENT
    elif doc.get('registration_endpoint'):
        registration = doc['registration_endpoint']
        _endpoint(registration, url)
    else:
        raise ToolError('Register this callback with the provider, then enter the client ID in OAuth settings.')
    required = _scope(challenge.get('scope',''))
    scope = _scope(scopes or required or ' '.join(_strings(info,'scopes_supported')))
    if not set(required.split()) <= set(scope.split()):
        raise ToolError('Include the scopes required by this tool or leave scopes blank.')
    return dict(resource=resource, issuer=issuer, authorize=doc['authorization_endpoint'],
                token_url=doc['token_endpoint'], registration=registration, client_id=client_id,
                scope=scope, redirect=redirect, requires_iss=requires_iss, method=method)


def begin(meta, url, secret=''):
    client = meta['client_id']
    if meta['registration']:
        if secret:
            raise ToolError('Only supply a secret with a registered client ID.')
        registration = dict(client_name='Hitch', application_type='native',
                            token_endpoint_auth_method=meta['method'], redirect_uris=[meta['redirect']],
                            grant_types=['authorization_code','refresh_token'], response_types=['code'])
        if meta['scope']:
            registration['scope'] = meta['scope']
        status, result = _request(meta['registration'], url, body=registration)
        client = result.get('client_id')
        secret = result.get('client_secret','')
        if (status not in (200,201) or not isinstance(client,str) or not re.fullmatch('[!-~]{1,2048}',client)
                or result.get('token_endpoint_auth_method',meta['method']) != meta['method']
                or result.get('redirect_uris',registration['redirect_uris']) != registration['redirect_uris']):
            raise ToolError('Could not register a desktop client. Try a pre-registered client ID.')
    if (not isinstance(secret,str) or not re.fullmatch(r'[!-~]{0,4096}', secret)
            or bool(secret) != (meta['method'] != 'none')):
        raise ToolError('This client registration does not match the provider’s sign-in method.')
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
    params = dict(response_type='code',client_id=client,redirect_uri=meta['redirect'],state=state,
                  code_challenge=challenge,code_challenge_method='S256',resource=meta['resource'])
    if meta['scope']:
        params['scope'] = meta['scope']
    return state, verifier, dict(meta,client_id=client,client_secret=secret), meta['authorize'] + '?' + urlencode(params)


def exchange(meta, url, form):
    fresh = form['grant_type'] == 'authorization_code'
    form = dict(form,resource=meta['resource'])
    basic = None
    if meta['method'] == 'client_secret_basic':
        basic = meta['client_id'],meta['client_secret']
    else:
        form['client_id'] = meta['client_id']
        if meta['method'] == 'client_secret_post':
            form['client_secret'] = meta['client_secret']
    status, data = _request(meta['token_url'], url, form=form, basic=basic)
    if status != 200:
        raise ToolError('The provider rejected this sign-in. Try again.' if fresh else RENEW)
    token = data.get('access_token')
    renewal = data.get('refresh_token', meta.get('refresh_token',''))
    ttl = data.get('expires_in')
    if (str(data.get('token_type','')).lower() != 'bearer'
            or not isinstance(token,str) or not re.fullmatch(r'[A-Za-z0-9._~+/-]+=*',token)
            or len(token) > 16384 or token.startswith(('emcp_', 'hbridge_'))
            or not isinstance(renewal,str) or not re.fullmatch(r'[!-~]{0,16384}',renewal)
            or (ttl is not None and (type(ttl) is not int or not 0 < ttl < 2**31))):
        raise ToolError(INVALID)
    scope = _scope(data.get('scope',meta['scope']))
    if (not fresh or meta['scope']) and not set(scope.split()) <= set(meta['scope'].split()):
        raise ToolError('The provider returned broader permissions. Review the source and sign in again.')
    now = int(time.time())
    return token, dict(issuer=meta['issuer'],token_url=meta['token_url'],resource=meta['resource'],
                       method=meta['method'],client_secret=meta['client_secret'],
                       client_id=meta['client_id'],scope=scope,refresh_token=renewal,
                       expires=now+ttl if ttl else 0,renew_at=now+ttl-min(ttl//4,60) if ttl else 0)


def _credential(store, source, rejected=None):
    """Serialize rotation per source. Never hold a database transaction over the network."""
    with store.refresh_locks[hash(source) % len(store.refresh_locks)]:
        with store.db() as db:
            config = registry.profile(store,db,source)
        meta = config['oauth']
        token = config['token']
        now = time.time()
        if rejected != token and not (meta['renew_at'] and now >= meta['renew_at']):
            return token
        if not meta['refresh_token']:
            if rejected != token and now < meta['expires']:
                return token
            raise ToolError(RENEW)
        token, new = exchange(meta,config['url'],dict(grant_type='refresh_token',refresh_token=meta['refresh_token']))
        replacement = registry.seal(store,source,dict(config,token=token,oauth=new))
        with store.db() as db:
            if not db.execute("UPDATE hitch_connections SET config=? WHERE id=? AND role='source'",
                              (replacement,source)).rowcount:
                raise ToolError('Tool connection removed.')
        return token


class SourceAuth(httpx.Auth):
    """Refresh at request time, including already-open task transports."""
    def __init__(self,store,source,url):
        self.store, self.source, self.url = store, source, httpx.URL(url)
        self.used = set()
        self.error = ''

    async def async_auth_flow(self,request):
        if request.url != self.url:
            raise ToolError('Tool address changed. Review the source.')
        try:
            await request.aread()
            token = await asyncio.to_thread(_credential,self.store,self.source)
            self.used.add(token)
            request.headers['Authorization'] = 'Bearer ' + token
            response = yield request
            if response.status_code == 401:
                token = await asyncio.to_thread(_credential,self.store,self.source,token)
                # An expired session can be rejected without an expiry hint.
                # Replay only the MCP handshake and tool discovery, never a call.
                if request.method == 'POST' and json.loads(request.content).get('method') in (
                        'initialize','server/discover','tools/list','resources/list','prompts/list'):
                    self.used.add(token)
                    request.headers['Authorization'] = 'Bearer ' + token
                    response = yield request
                else:
                    raise ToolError('Tool authorization renewed. Check the result before retrying. No call was replayed.')
            if response.status_code == 401:
                raise ToolError(RENEW)
            if response.status_code == 403:
                raise ToolError('Tool permission denied. Ask the owner to review the scopes and connect a new profile.')
        except ToolError as exc:
            self.error = str(exc)
            raise


def prepare(store, source, config):
    if not config.get('oauth'):
        return config
    return dict(config, auth=SourceAuth(store,source,config['url']))
