"""Bounded, redirect-free JSON transport and normalized item helpers."""
import atexit
import json
import urllib.parse as url
import httpx
from . import __version__

class ProviderError(Exception): pass

# Share TCP/TLS connections, never a client's cookies or default credentials.
# Retries apply only while connecting, before any operation is dispatched.
_transport = httpx.HTTPTransport(trust_env=False,retries=1,
    limits=httpx.Limits(max_connections=32,max_keepalive_connections=12,keepalive_expiry=30))
atexit.register(_transport.close)

def api(base, path, token, method='GET', data=None, headers=None):
    try:
        req=httpx.Request(method,base+path,json=data,headers={'Authorization':'Bearer '+token,
            'Accept':'application/json','Accept-Encoding':'identity','Content-Type':'application/json',
            'User-Agent':f'Hitch/{__version__}',**(headers or {})},extensions={'timeout':httpx.Timeout(12).as_dict()})
        r=_transport.handle_request(req)
        try:
            if not 200<=r.status_code<300:
                raise ProviderError({401:'Reconnect required',403:'Consent or provider access denied',
                    429:'Provider rate limited'}.get(r.status_code,'Provider HTTP '+str(r.status_code)))
            raw=bytearray()
            for chunk in r.iter_raw():
                raw.extend(chunk)
                if len(raw)>5_000_000: raise ProviderError('Provider response too large')
            return json.loads(raw) if raw else {}
        finally:
            r.close()
    except (httpx.HTTPError,TimeoutError,OSError,ValueError): raise ProviderError('Provider unavailable') from None

def query(d): return '?'+url.urlencode(d)
def segment(s): return url.quote(str(s),safe='')
def item(id,title,summary,date,kind,**extra): return dict(native_id=str(id),title=title or '(No subject)',summary=summary or '',date=date or '',kind=kind,**extra)

