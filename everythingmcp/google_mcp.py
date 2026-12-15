"""Client bridge for Google's official Workspace MCP servers over Streamable HTTP."""
import asyncio
import json
import threading
import urllib.error
import urllib.request

import httpx
from . import __version__
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from .provider import ProviderError

USERINFO_URL = 'https://openidconnect.googleapis.com/v1/userinfo'


def google_identity(token, *, verified_subject=False):
    """Resolve the Google email and, for Gmail reauthorization, its stable OIDC identity."""
    req = urllib.request.Request(
        USERINFO_URL,
        headers={
            'Authorization': 'Bearer ' + token,
            'Accept': 'application/json',
            'User-Agent': f'Hitch/{__version__}',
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
        if verified_subject:
            subject = data.get('sub')
            if (data.get('email_verified') is not True or not isinstance(subject,str)
                    or not 1 <= len(subject) <= 255 or not subject.isascii() or not subject.isprintable()):
                raise ProviderError('Google did not verify this account. Check the original sign-in and try again.')
            return email, subject
        return email
    except ProviderError:
        raise
    except urllib.error.HTTPError as e:
        raise ProviderError({401: 'Reconnect required', 403: 'Consent or provider access denied', 429: 'Provider rate limited'}.get(e.code, f'Provider HTTP {e.code}')) from None
    except (TimeoutError, OSError, ValueError):
        raise ProviderError('Provider unavailable') from None


def _extract_tool_payload(result):
    if getattr(result, 'isError', False):
        raise ProviderError('Google could not complete the request. Check account permissions and retry.')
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


async def _call_mcp_async(endpoint, token, tool_name, arguments, followups):
    headers = {'Authorization': 'Bearer ' + token}
    # Keep the transport and session strictly within one account operation.
    # Only connection setup can be retried. Never repeat a dispatched write.
    transport = httpx.AsyncHTTPTransport(retries=1, trust_env=False)
    async with asyncio.timeout(18), httpx.AsyncClient(transport=transport, headers=headers, follow_redirects=False, trust_env=False, timeout=15.0) as http_client:
        async with streamable_http_client(endpoint, http_client=http_client) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                payload = _extract_tool_payload(await session.call_tool(tool_name, arguments=arguments))
                if followups is None:
                    return payload
                limit = asyncio.Semaphore(3)

                async def load(tool, params):
                    async with limit:
                        return _extract_tool_payload(await session.call_tool(tool, arguments=params))

                async with asyncio.TaskGroup() as group:
                    tasks = [group.create_task(load(tool, params)) for tool, params in followups(payload)]
                return payload, [task.result() for task in tasks]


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


def call_mcp(endpoint, token, tool_name, arguments, *, followups=None):
    """Call an operator-configured Streamable HTTP endpoint."""
    try:
        return _run_coro(_call_mcp_async(endpoint, token, tool_name, arguments, followups))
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
        raise ProviderError('MCP provider unavailable') from None


call_google_mcp = call_mcp
