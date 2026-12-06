"""MCP authorization server persistence and owner-controlled consent.

Uses the maintained MCP Python SDK OAuth handlers. OAuth client access and refresh
tokens are opaque, hashed, audience-bound, and never contain provider credentials.
"""
import json, secrets, time, re
from urllib.parse import urlsplit, parse_qsl
from mcp.server.auth.provider import (
    AccessToken, AuthorizationCode, AuthorizationParams, RefreshToken, RegistrationError,
    AuthorizeError, TokenError, construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from .store import digest, uid, Denied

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

def grant_dict(row):
    return {"id":row["grant_id"],"accounts":json.loads(row["accounts"]),"permissions":json.loads(row["permissions"])}

class BrokerAuth:
    def __init__(self, store, origin):
        self.store=store
        self.issuer=origin.rstrip("/")+"/"
        self.resource=origin.rstrip("/")+"/mcp"

    async def get_client(self, client_id):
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

    def finish_consent(self, handle, client, accounts, permissions, approved):
        if approved:
            known={a["id"] for a in self.store.accounts()}
            if not accounts or not set(accounts)<=known or not permissions or not set(permissions)<=PERMISSIONS:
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
            c.execute("INSERT INTO grants VALUES(?,?,?,?,?,0)",(grant_id,"OAuth: "+(client.client_name or client.client_id)[:100],digest(secrets.token_urlsafe(32)),json.dumps(sorted(set(accounts))),json.dumps(sorted(set(permissions)))))
            code=secrets.token_urlsafe(32)
            c.execute("INSERT INTO mcp_codes VALUES(?,?,?,?,?)",(digest(code),client.client_id,grant_id,params.model_dump_json(),now()+CODE_TTL))
        return construct_redirect_uri(str(params.redirect_uri),code=code,state=params.state,iss=self.issuer)

    async def load_authorization_code(self, client, authorization_code):
        with self.store.db() as c:
            row=c.execute("SELECT mcp_codes.* FROM mcp_codes JOIN grants ON grants.id=mcp_codes.grant_id WHERE mcp_codes.digest=? AND client_id=? AND expires>? AND revoked=0",(digest(authorization_code),client.client_id,now())).fetchone()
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
            row=c.execute("SELECT mcp_codes.* FROM mcp_codes JOIN grants ON grants.id=mcp_codes.grant_id WHERE mcp_codes.digest=? AND client_id=? AND expires>? AND revoked=0",(digest(authorization_code.code),client.client_id,now())).fetchone()
            if not row: raise TokenError("invalid_grant","Expired, revoked, or used code")
            p=AuthorizationParams.model_validate_json(row["params"])
            if p.resource!=self.resource: raise TokenError("invalid_grant","Resource mismatch")
            c.execute("DELETE FROM mcp_codes WHERE digest=?",(digest(authorization_code.code),))
            return self._issue(c,client.client_id,row["grant_id"],uid(),p.scopes or [SCOPE])

    async def load_refresh_token(self, client, refresh_token):
        with self.store.db() as c:
            row=c.execute("SELECT mcp_tokens.* FROM mcp_tokens JOIN grants ON grants.id=mcp_tokens.grant_id WHERE mcp_tokens.digest=? AND kind='refresh' AND client_id=? AND resource=? AND revoked=0 AND expires>?",(digest(refresh_token),client.client_id,self.resource,now())).fetchone()
        if not row: return None
        return BrokerRefreshToken(token=refresh_token,client_id=client.client_id,scopes=json.loads(row["scopes"]),expires_at=row["expires"],subject=row["grant_id"],resource=row["resource"],family=row["family"])

    async def exchange_refresh_token(self, client, refresh_token, scopes):
        reused=False
        with self.store.db() as c:
            c.execute("BEGIN IMMEDIATE")
            row=c.execute("SELECT mcp_tokens.* FROM mcp_tokens JOIN grants ON grants.id=mcp_tokens.grant_id WHERE mcp_tokens.digest=? AND kind='refresh' AND client_id=? AND resource=? AND expires>? AND revoked=0",(digest(refresh_token.token),client.client_id,self.resource,now())).fetchone()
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
            row=c.execute("SELECT mcp_tokens.* FROM mcp_tokens JOIN grants ON grants.id=mcp_tokens.grant_id WHERE mcp_tokens.digest=? AND kind='access' AND resource=? AND expires>? AND consumed=0 AND revoked=0",(digest(token),self.resource,now())).fetchone()
        if not row: return None
        return BrokerAccessToken(token=token,client_id=row["client_id"],scopes=json.loads(row["scopes"]),expires_at=row["expires"],resource=row["resource"],subject=row["grant_id"],family=row["family"])

    def authenticate_mcp(self, token):
        if not token.startswith("emcp_at_"):
            # Explicit local legacy grants remain separate from OAuth.
            return self.store.auth(token)
        with self.store.db() as c:
            row=c.execute("SELECT mcp_tokens.*,grants.accounts,grants.permissions FROM mcp_tokens JOIN grants ON grants.id=mcp_tokens.grant_id WHERE mcp_tokens.digest=? AND kind='access' AND resource=? AND expires>? AND consumed=0 AND revoked=0",(digest(token),self.resource,now())).fetchone()
        if not row or SCOPE not in json.loads(row["scopes"]): raise Denied("Invalid, expired or revoked MCP token")
        return grant_dict(row)

    async def revoke_token(self, token):
        # One consent creates one grant; revoking either token invalidates its entire grant.
        with self.store.db() as c:
            c.execute("UPDATE grants SET revoked=1 WHERE id=?",(token.subject,))
