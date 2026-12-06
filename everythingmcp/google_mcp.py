"""Client bridge for Google's official Workspace MCP servers over Streamable HTTP."""
import asyncio
import json
import threading
import urllib.error
import urllib.request
from contextlib import asynccontextmanager

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from .adapters import ProviderError

USERINFO_URL = 'https://openidconnect.googleapis.com/v1/userinfo'


def google_identity(token):
    """Resolve the Google account email via OIDC userinfo."""
    req = urllib.request.Request(
        USERINFO_URL,
        headers={
            'Authorization': 'Bearer ' + token,
            'Accept': 'application/json',
            'User-Agent': 'EverythingMCP/1.1',
        },
    )
    try:
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None

        with urllib.request.build_opener(NoRedirect).open(req, timeout=12) as r:
            raw = r.read(100_000)
            data = json.loads(raw.decode('utf-8'))
        email = (data.get('email') or '').strip()
        if not email:
            raise ProviderError('Google account email unavailable; ensure email scope is granted')
        return email
    except ProviderError:
        raise
    except urllib.error.HTTPError as e:
        raise ProviderError({401: 'Reconnect required', 403: 'Consent or provider access denied', 429: 'Provider rate limited'}.get(e.code, f'Provider HTTP {e.code}')) from None
    except (TimeoutError, OSError, ValueError):
        raise ProviderError('Provider unavailable') from None


def _extract_tool_payload(result):
    if getattr(result, 'isError', False):
        texts = [getattr(c, 'text', '') for c in (getattr(result, 'content', None) or []) if getattr(c, 'text', None)]
        msg = ' '.join(texts).strip() or 'Google MCP tool call failed'
        raise ProviderError(msg[:240])
    structured = getattr(result, 'structuredContent', None)
    if structured is not None:
        return structured
    texts = [getattr(c, 'text', '') for c in (getattr(result, 'content', None) or []) if getattr(c, 'text', None)]
    if not texts:
        return {}
    joined = '\n'.join(texts).strip()
    try:
        return json.loads(joined)
    except ValueError:
        return {'text': joined}


async def _call_mcp_async(endpoint, token, tool_name, arguments):
    headers = {'Authorization': 'Bearer ' + token}
    async with httpx.AsyncClient(headers=headers, follow_redirects=False, trust_env=False, timeout=15.0) as http_client:
        async with streamable_http_client(endpoint, http_client=http_client) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(tool_name, arguments=arguments)
                return _extract_tool_payload(result)


def _run_coro(coro):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    # Execute on a fresh thread if already inside an event loop.
    box = {}

    def runner():
        try:
            box['value'] = asyncio.run(coro)
        except BaseException as exc:
            box['error'] = exc

    t = threading.Thread(target=runner, daemon=True)
    t.start()
    t.join(20)
    if t.is_alive():
        raise ProviderError('Provider request timed out')
    if 'error' in box:
        raise box['error']
    return box.get('value')


def _unwrap_error(exc):
    if isinstance(exc, (ProviderError, httpx.HTTPStatusError)):
        return exc
    for sub in getattr(exc, 'exceptions', None) or ():
        found = _unwrap_error(sub)
        if found is not None:
            return found
    return None


def call_google_mcp(endpoint, token, tool_name, arguments):
    """Call an official Google Workspace MCP tool synchronously and return parsed payload."""
    try:
        return _run_coro(_call_mcp_async(endpoint, token, tool_name, arguments))
    except ProviderError:
        raise
    except httpx.HTTPStatusError as e:
        code = e.response.status_code
        raise ProviderError({401: 'Reconnect required', 403: 'Consent or provider access denied', 429: 'Provider rate limited'}.get(code, f'Provider HTTP {code}')) from None
    except Exception as exc:
        found = _unwrap_error(exc)
        if isinstance(found, ProviderError):
            raise found from None
        if isinstance(found, httpx.HTTPStatusError):
            code = found.response.status_code
            raise ProviderError({401: 'Reconnect required', 403: 'Consent or provider access denied', 429: 'Provider rate limited'}.get(code, f'Provider HTTP {code}')) from None
        raise ProviderError('Google Workspace MCP unavailable') from None
