"""MCP authorization server persistence and owner-controlled consent.

Uses the maintained MCP Python SDK OAuth handlers. OAuth client access and refresh
tokens are opaque, hashed, audience-bound, and never contain provider credentials.
"""
import asyncio, http.client, ipaddress, json, secrets, socket, ssl, threading, time, re
from urllib.parse import urlsplit, parse_qsl
from mcp.server.auth.provider import (
    AccessToken, AuthorizationCode, AuthorizationParams, RefreshToken, RegistrationError,
    AuthorizeError, TokenError, construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from . import __version__
from .store import digest, uid, Denied
from .access import new_grant, decode_grant

SCOPE = "mcp"
ACCESS_TTL = 3600
REFRESH_TTL = 30 * 86400
CODE_TTL = 120
CONSENT_TTL = 600
PERMISSIONS = {"search","read","reply","comment"}

class BrokerRefreshToken(RefreshToken):
    resource: str
    family: str

class BrokerAccessToken(AccessToken):
    family: str

def now(): return int(time.time())

def valid_redirect(uri):
    try:
        p=urlsplit(str(uri))
        return bool(p.hostname and not p.fragment and not p.username and not p.password
                    and re.fullmatch(r'(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\])(?::[0-9]+)?',p.netloc)
                    and not {k for k,v in parse_qsl(p.query,keep_blank_values=True)} & {'code','state','iss','error','error_description','error_uri'}
                    and (p.scheme=="https" or (p.scheme=="http" and p.hostname in ("127.0.0.1","localhost","::1"))))
    except ValueError:
        return False

CIMD_TTL = 300
CIMD_MAX_BYTES = 65536

def is_cimd_client_id(client_id):
    if not isinstance(client_id, str) or len(client_id) > 2048:
        return False
    try:
        p = urlsplit(client_id)
        if p.scheme != "https" or not p.hostname or p.username or p.password or p.fragment:
            return False
        if p.path in ("", "/"):
            return False
        if not re.fullmatch(r'(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\])(?::[0-9]+)?', p.netloc):
            return False
        return True
    except ValueError:
        return False

def _is_public_ip(addr):
    ip = ipaddress.ip_address(addr.split("%", 1)[0])
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    return ip.is_global and not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified)

class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Connects directly to a pre-validated IP while verifying TLS against the original hostname."""
    def __init__(self, host, port, pinned_ip, timeout=5):
        self._pinned_ip = pinned_ip
        self._sni_host = host
        super().__init__(host, port=port, timeout=timeout, context=ssl.create_default_context())

    def connect(self):
        raw_sock = socket.create_connection((self._pinned_ip, self.port), self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw_sock, server_hostname=self._sni_host)
        except Exception:
            raw_sock.close()
            raise

def fetch_cimd_document(client_id):
    if not is_cimd_client_id(client_id):
        raise ValueError("Invalid CIMD client_id URL")
    p = urlsplit(client_id)
    try:
        ipaddress.ip_address(p.hostname.strip("[]"))
        raise ValueError("IP literal hostnames are not permitted for CIMD")
    except ValueError as e:
        if "IP literal" in str(e):
            raise
    port = p.port or 443
    infos = socket.getaddrinfo(p.hostname, port, type=socket.SOCK_STREAM)
    if not infos or not all(_is_public_ip(info[4][0]) for info in infos):
        raise ValueError("CIMD host resolved to a non-public address")
    pinned_ip = infos[0][4][0]
    target_path = p.path + ("?" + p.query if p.query else "")
    conn = _PinnedHTTPSConnection(p.hostname, port, pinned_ip, timeout=5)
    try:
        conn.request("GET", target_path, headers={"Host": p.netloc, "Accept": "application/json", "User-Agent": f"Hitch/{__version__}"})
        r = conn.getresponse()
        if r.status != 200:
            raise ValueError(f"CIMD fetch returned HTTP {r.status}")
        ctype = (r.getheader("Content-Type") or "").split(";", 1)[0].strip().lower()
        if ctype not in ("application/json", "application/oauth-client-metadata+json"):
            raise ValueError("Invalid CIMD content type")
        raw = r.read(CIMD_MAX_BYTES + 1)
        if len(raw) > CIMD_MAX_BYTES:
            raise ValueError("CIMD document too large")
        doc = json.loads(raw.decode("utf-8"))
    finally:
        conn.close()
    if not isinstance(doc, dict):
        raise ValueError("CIMD document must be a JSON object")
    return doc

def validate_cimd_document(client_id, doc):
    if not isinstance(doc, dict) or doc.get("client_id") != client_id:
        raise ValueError("CIMD client_id mismatch")
    if "client_secret" in doc and doc["client_secret"] is not None:
        raise ValueError("CIMD clients must not declare client_secret")
    auth_method = doc.get("token_endpoint_auth_method", "none")
    if auth_method != "none":
        raise ValueError("CIMD clients must use token_endpoint_auth_method=none")
    redirect_uris = doc.get("redirect_uris")
    if not isinstance(redirect_uris, list) or not redirect_uris or len(redirect_uris) > 10 or not all(isinstance(u, str) and valid_redirect(u) for u in redirect_uris):
        raise ValueError("Invalid CIMD redirect_uris")
    grant_types = doc.get("grant_types", ["authorization_code", "refresh_token"])
    if not isinstance(grant_types, list) or "authorization_code" not in grant_types or not set(grant_types) <= {"authorization_code", "refresh_token"}:
        raise ValueError("Unsupported CIMD grant_types")
    response_types = doc.get("response_types", ["code"])
    if response_types != ["code"]:
        raise ValueError("Unsupported CIMD response_types")
    client_name = doc.get("client_name")
    if client_name is not None and (not isinstance(client_name, str) or len(client_name) > 100):
        raise ValueError("Invalid CIMD client_name")
    scope = doc.get("scope")
    if scope is not None:
        if not isinstance(scope, str) or (scope.strip() and SCOPE not in scope.split()):
            raise ValueError("Invalid CIMD scope")
    return OAuthClientInformationFull(
        client_id=client_id,
        client_name=client_name,
        redirect_uris=redirect_uris,
        token_endpoint_auth_method="none",
        grant_types=list(grant_types),
        response_types=list(response_types),
        scope=scope or SCOPE,
    )

class BrokerAuth:
    def __init__(self, store, origin, cimd_fetcher=None):
        self.store=store
        self.issuer=origin.rstrip("/")+"/"
        self.resource=origin.rstrip("/")+"/mcp"
        self.cimd_fetcher=cimd_fetcher or fetch_cimd_document
        self._cimd_cache={}
        self._cimd_lock=threading.Lock()

    async def get_client(self, client_id):
        if is_cimd_client_id(client_id):
            with self._cimd_lock:
                cached=self._cimd_cache.get(client_id)
                if cached and cached[0]>now():
                    return cached[1]
            try:
                doc=await asyncio.to_thread(self.cimd_fetcher,client_id)
                client_info=validate_cimd_document(client_id,doc)
            except Exception:
                return None
            with self.store.db() as c:
                c.execute("BEGIN IMMEDIATE")
                existing=c.execute("SELECT 1 FROM mcp_clients WHERE id=?",(client_id,)).fetchone()
                if not existing and c.execute("SELECT count(*) FROM mcp_clients").fetchone()[0]>=1000:
                    return None
                enc=self.store.crypto.encrypt(client_info.model_dump_json().encode())
                if existing:
                    c.execute("UPDATE mcp_clients SET encrypted_metadata=?, created=? WHERE id=?",(enc,now(),client_id))
                else:
                    c.execute("INSERT INTO mcp_clients VALUES(?,?,?)",(client_id,enc,now()))
            with self._cimd_lock:
                if len(self._cimd_cache)>=200:
                    self._cimd_cache.clear()
                self._cimd_cache[client_id]=(now()+CIMD_TTL,client_info)
            return client_info
        with self.store.db() as c:
            row=c.execute("SELECT encrypted_metadata FROM mcp_clients WHERE id=?",(client_id,)).fetchone()
        return OAuthClientInformationFull.model_validate_json(self.store.crypto.decrypt(row[0])) if row else None

    async def register_client(self, client_info):
        if not client_info.redirect_uris or len(client_info.redirect_uris)>10 or not all(valid_redirect(u) for u in client_info.redirect_uris):
            raise RegistrationError("invalid_redirect_uri","Use HTTPS or an HTTP loopback redirect, without fragments or user information")
        if client_info.token_endpoint_auth_method not in ("none","client_secret_post","client_secret_basic"):
            raise RegistrationError("invalid_client_metadata","Unsupported client authentication method")
        if set(client_info.grant_types)!={"authorization_code","refresh_token"} or set(client_info.response_types)!={"code"}:
            raise RegistrationError("invalid_client_metadata","Only authorization code and refresh grants are supported")
        if client_info.client_name and len(client_info.client_name)>100:
            raise RegistrationError("invalid_client_metadata","Client name is too long")
        with self.store.db() as c:
            c.execute("BEGIN IMMEDIATE")
            if c.execute("SELECT count(*) FROM mcp_clients").fetchone()[0]>=1000:
                raise RegistrationError("invalid_client_metadata","Registration capacity reached; contact the deployment owner")
            c.execute("INSERT INTO mcp_clients VALUES(?,?,?)",(client_info.client_id,self.store.crypto.encrypt(client_info.model_dump_json().encode()),now()))

    async def authorize(self, client, params):
        if params.resource!=self.resource:
            raise AuthorizeError("invalid_request","The resource must be the configured MCP endpoint")
        if not params.redirect_uri_provided_explicitly:
            raise AuthorizeError("invalid_request","An exact registered redirect_uri is required")
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", params.code_challenge):
            raise AuthorizeError("invalid_request","S256 PKCE challenge is required")
        if params.scopes and set(params.scopes)!={SCOPE}:
            raise AuthorizeError("invalid_scope","Only the mcp access scope is supported")
        params.scopes=[SCOPE]
        handle=secrets.token_urlsafe(32)
        with self.store.db() as c:
            c.execute("BEGIN IMMEDIATE")
            c.execute("DELETE FROM mcp_consent WHERE expires<=?",(now(),))
            if c.execute("SELECT count(*) FROM mcp_consent").fetchone()[0]>=200:
                raise AuthorizeError("temporarily_unavailable","Too many pending authorizations")
            c.execute("INSERT INTO mcp_consent VALUES(?,?,?,?)",(digest(handle),client.client_id,params.model_dump_json(),now()+CONSENT_TTL))
        return self.issuer+"consent?request="+handle

    def consent_info(self, handle):
        with self.store.db() as c:
            row=c.execute("SELECT * FROM mcp_consent WHERE digest=? AND expires>?",(digest(handle),now())).fetchone()
        if not row: raise Denied("Authorization request expired")
        return row["client_id"], AuthorizationParams.model_validate_json(row["params"])

    def finish_consent(self, handle, client, accounts, permissions, approved, restrictions=None, duration=0, access=None):
        if approved:
            known={a["id"] for a in self.store.accounts()}
            if ((not accounts and not access) or not set(accounts)<=known or
                    (accounts and not permissions) or not set(permissions)<=PERMISSIONS):
                raise ValueError("Select at least one account and permission")
        with self.store.db() as c:
            c.execute("BEGIN IMMEDIATE")
            row=c.execute("SELECT * FROM mcp_consent WHERE digest=? AND expires>?",(digest(handle),now())).fetchone()
            if not row or row["client_id"]!=client.client_id: raise Denied("Authorization request expired")
            params=AuthorizationParams.model_validate_json(row["params"])
            c.execute("DELETE FROM mcp_consent WHERE digest=?",(digest(handle),))
            if not approved:
                return construct_redirect_uri(str(params.redirect_uri),error="access_denied",state=params.state,iss=self.issuer)
            grant_id=uid()
            # No manual bearer credential is created for this grant.
            policy=self.store.policy(c, sorted(set(accounts)), sorted(set(permissions)) if accounts else [],
                                     restrictions,duration,access)
            new_grant(c, grant_id, "OAuth: "+(client.client_name or client.client_id)[:100],
                      digest(secrets.token_urlsafe(32)), policy, "oauth")
            code=secrets.token_urlsafe(32)
            c.execute("INSERT INTO mcp_codes VALUES(?,?,?,?,?)",(digest(code),client.client_id,grant_id,params.model_dump_json(),now()+CODE_TTL))
        return construct_redirect_uri(str(params.redirect_uri),code=code,state=params.state,iss=self.issuer)

    async def load_authorization_code(self, client, authorization_code):
        with self.store.db() as c:
            row=c.execute("SELECT mcp_codes.* FROM mcp_codes JOIN active_grants AS grants ON grants.id=mcp_codes.grant_id WHERE mcp_codes.digest=? AND client_id=? AND expires>? AND revoked=0",(digest(authorization_code),client.client_id,now())).fetchone()
        if not row: return None
        p=AuthorizationParams.model_validate_json(row["params"])
        return AuthorizationCode(code=authorization_code,scopes=p.scopes or [SCOPE],expires_at=row["expires"],client_id=client.client_id,code_challenge=p.code_challenge,redirect_uri=p.redirect_uri,redirect_uri_provided_explicitly=True,resource=p.resource,subject=row["grant_id"])

    def _issue(self,c,client_id,grant_id,family,scopes):
        access="emcp_at_"+secrets.token_urlsafe(32)
        refresh="emcp_rt_"+secrets.token_urlsafe(32)
        for token,kind,ttl in ((access,"access",ACCESS_TTL),(refresh,"refresh",REFRESH_TTL)):
            c.execute("INSERT INTO mcp_tokens VALUES(?,?,?,?,?,?,?,?,0)",(digest(token),kind,client_id,grant_id,self.resource,family,json.dumps(scopes),now()+ttl))
        return OAuthToken(access_token=access,token_type="Bearer",expires_in=ACCESS_TTL,refresh_token=refresh,scope=" ".join(scopes))

    async def exchange_authorization_code(self, client, authorization_code):
        with self.store.db() as c:
            c.execute("BEGIN IMMEDIATE")
            row=c.execute("SELECT mcp_codes.* FROM mcp_codes JOIN active_grants AS grants ON grants.id=mcp_codes.grant_id WHERE mcp_codes.digest=? AND client_id=? AND expires>? AND revoked=0",(digest(authorization_code.code),client.client_id,now())).fetchone()
            if not row: raise TokenError("invalid_grant","Expired, revoked, or used code")
            p=AuthorizationParams.model_validate_json(row["params"])
            if p.resource!=self.resource: raise TokenError("invalid_grant","Resource mismatch")
            c.execute("DELETE FROM mcp_codes WHERE digest=?",(digest(authorization_code.code),))
            return self._issue(c,client.client_id,row["grant_id"],uid(),p.scopes or [SCOPE])

    async def load_refresh_token(self, client, refresh_token):
        with self.store.db() as c:
            row=c.execute("SELECT mcp_tokens.* FROM mcp_tokens JOIN active_grants AS grants ON grants.id=mcp_tokens.grant_id WHERE mcp_tokens.digest=? AND kind='refresh' AND client_id=? AND resource=? AND revoked=0 AND expires>?",(digest(refresh_token),client.client_id,self.resource,now())).fetchone()
        if not row: return None
        return BrokerRefreshToken(token=refresh_token,client_id=client.client_id,scopes=json.loads(row["scopes"]),expires_at=row["expires"],subject=row["grant_id"],resource=row["resource"],family=row["family"])

    async def exchange_refresh_token(self, client, refresh_token, scopes):
        reused=False
        with self.store.db() as c:
            c.execute("BEGIN IMMEDIATE")
            row=c.execute("SELECT mcp_tokens.* FROM mcp_tokens JOIN active_grants AS grants ON grants.id=mcp_tokens.grant_id WHERE mcp_tokens.digest=? AND kind='refresh' AND client_id=? AND resource=? AND expires>? AND revoked=0",(digest(refresh_token.token),client.client_id,self.resource,now())).fetchone()
            if not row: raise TokenError("invalid_grant","Invalid refresh token")
            if row["consumed"]:
                # Replay detection invalidates the whole authorization grant, including any pending writes.
                c.execute("UPDATE grants SET revoked=1 WHERE id=?",(row["grant_id"],))
                reused=True
            else:
                if not scopes or not set(scopes)<=set(json.loads(row["scopes"])):
                    raise TokenError("invalid_scope","Invalid refresh scope")
                c.execute("UPDATE mcp_tokens SET consumed=1 WHERE family=?",(row["family"],))
                result=self._issue(c,client.client_id,row["grant_id"],row["family"],scopes)
        if reused: raise TokenError("invalid_grant","Refresh replay; authorization revoked")
        return result

    async def load_access_token(self, token):
        if not token.startswith("emcp_at_"): return None
        with self.store.db() as c:
            row=c.execute("SELECT mcp_tokens.* FROM mcp_tokens JOIN active_grants AS grants ON grants.id=mcp_tokens.grant_id WHERE mcp_tokens.digest=? AND kind='access' AND resource=? AND expires>? AND consumed=0 AND revoked=0",(digest(token),self.resource,now())).fetchone()
        if not row: return None
        return BrokerAccessToken(token=token,client_id=row["client_id"],scopes=json.loads(row["scopes"]),expires_at=row["expires"],resource=row["resource"],subject=row["grant_id"],family=row["family"])

    def authenticate_mcp(self, token):
        if not token.startswith("emcp_at_"):
            # Explicit local legacy grants remain separate from OAuth.
            return self.store.auth(token)
        with self.store.db() as c:
            row=c.execute("SELECT grants.*,mcp_tokens.scopes FROM mcp_tokens JOIN active_grants AS grants ON grants.id=mcp_tokens.grant_id WHERE mcp_tokens.digest=? AND kind='access' AND resource=? AND expires>? AND consumed=0 AND revoked=0",(digest(token),self.resource,now())).fetchone()
        if not row or SCOPE not in json.loads(row["scopes"]): raise Denied("Invalid, expired or revoked MCP token")
        return decode_grant(row)

    async def revoke_token(self, token):
        # One consent creates one grant; revoking either token invalidates its entire grant.
        with self.store.db() as c:
            c.execute("UPDATE grants SET revoked=1 WHERE id=?",(token.subject,))
