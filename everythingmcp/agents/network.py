"""One provider origin per client. Pin HTTPS connections after public DNS checks."""
import asyncio
import copy
import ipaddress
import json
import socket

import httpx

from .profiles import AgentError


def _public(address):
    if '%' in address:
        return False
    ip = ipaddress.ip_address(address)
    if ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo or ip.is_site_local):
        return False
    return (ip.is_global and not (ip.is_private or ip.is_multicast or ip.is_unspecified
                                 or ip.is_reserved or ip.is_loopback or ip.is_link_local))


class PublicTransport(httpx.AsyncHTTPTransport):
    """Resolve once per session. Preserve TLS certificate checks and HTTP Host."""
    def __init__(self, url):
        super().__init__(trust_env=False, retries=0)
        self.origin = httpx.URL(url)
        self.pinned = None

    async def handle_async_request(self, request):
        if (request.url.scheme != 'https' or request.url.netloc != self.origin.netloc
                or request.url.userinfo or request.headers.get('host') != self.origin.netloc.decode()):
            raise AgentError('Blocked a request outside the configured provider')
        if self.pinned is None:
            host = self.origin.host
            addresses = await asyncio.get_running_loop().getaddrinfo(
                host, self.origin.port or 443, type=socket.SOCK_STREAM)
            ips = [entry[4][0] for entry in addresses]
            if not ips or not all(_public(ip) for ip in ips):
                raise AgentError('The provider must resolve only to public IP addresses')
            # Prefer IPv4 on dual-stack systems without reliable IPv6 routing.
            self.pinned = next((ip for ip in ips if ':' not in ip), ips[0])
        # Keep the logical origin for HTTPX response metadata and auth flows.
        # Only the transport sees the pinned IP, never an auth retry.
        outgoing = copy.copy(request)
        # HTTPX excludes the live byte stream from its copy/pickle state.
        outgoing.stream = request.stream
        outgoing.url = request.url.copy_with(host=self.pinned)
        outgoing.extensions = dict(request.extensions, sni_hostname=self.origin.host)
        return await super().handle_async_request(outgoing)


def client_for(profile, base, *, headers=None):
    common = {'Accept-Encoding': 'identity', 'Accept': 'application/json'}
    if headers:
        common.update(headers)
    key = profile.get('api_key', '')
    if key:
        if profile['kind'] == 'gemini':
            common['x-goog-api-key'] = key
        elif profile['kind'] == 'azure_openai':
            common['api-key'] = key
        else:
            common['Authorization'] = 'Bearer ' + key
    local = profile['kind'] in ('ollama', 'lm_studio', 'vllm')
    if local and not base.startswith(f"http://127.0.0.1:{profile['port']}/"):
        raise AgentError('Local server address changed')
    return httpx.AsyncClient(base_url=base, headers=common, trust_env=False, follow_redirects=False,
                             timeout=profile['timeout'], transport=None if local else PublicTransport(base))


async def read_json(client, method, path, body=None, *, params=None, allow_list=False, limit=2_000_000, **kwargs):
    # Never inherit cookies from discovery, polling or a previous request.
    client.cookies.clear()
    async with client.stream(method, path, json=body, params=params, **kwargs) as response:
        if response.status_code != 200:
            raise AgentError({
                400: 'Provider rejected the model or request. Check the model and output limit.',
                401: 'Provider sign-in failed. Check your API key or access token and try again.',
                403: 'This credential lacks access. Check model and project permissions.',
                404: 'The selected model or endpoint is unavailable for this profile.',
                429: 'Provider quota or rate limit reached. Check spending limits before retrying.',
            }.get(response.status_code, 'Provider request failed. Check service health.'))
        if response.headers.get('content-encoding', 'identity').lower() != 'identity':
            raise AgentError('Unexpected provider response encoding')
        data = bytearray()
        async for part in response.aiter_bytes():
            data.extend(part)
            if len(data) > limit:
                raise AgentError('Provider response was too large')
        obj = json.loads(data)
        if not (isinstance(obj, dict) or allow_list and isinstance(obj, list)):
            raise AgentError('Unexpected provider response')
        return obj
