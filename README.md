# EverythingMCP

One account-aware broker, one authenticated MCP URL, one inbox. Run locally as a single-owner deployment. The owner creates distinct client grants, each restricted to named accounts and operations. This is a functional build, not an assertion of production certification.

## Start locally (Windows PowerShell)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m everythingmcp.server --demo
```

Enter a new, strong owner token privately at the terminal prompt (24+ characters). Open http://127.0.0.1:8765. Do not share the owner token with an MCP client. Use **Owner console** → enter owner token → **Unlock console** → create a grant for selected accounts and operations. Copy the generated grant once to the intended client. Switch to **Unified inbox**, paste the grant into Client grant, and connect. For a work-only grant select Work Gmail, Work Outlook, Work GitHub and optionally Offline test account. For a personal grant select only Personal Gmail. Demo items are synthetic, clearly labeled, and demo approvals never contact providers.

For real accounts, start without `--demo` using a different database/key pair:

```powershell
.\.venv\Scripts\python.exe -m everythingmcp.server --db live.sqlite --key live.key
```

The database and encryption key are generated locally. Restrict their filesystem permissions and back them up separately; losing the key loses credentials. Do not commit either. Use a separate OS account/device where appropriate. The owner token is not stored in the database. Tokens in the UI are held only in page memory, not localStorage. The grant hash is stored, not the grant itself. Revocation prevents new authenticated calls and approval of outstanding proposals; it cannot recall an already dispatched in-flight request.

## Connect an MCP app (one endpoint)

Endpoint for the local deployment: `http://127.0.0.1:8765/mcp`. It is displayed in the inbox sidebar. A remote deployment uses `https://your-approved-host/mcp` (see below).

For an app that supports remote MCP with OAuth:
1. In the app, add a custom MCP server using that single endpoint URL. No Gmail, Outlook, or GitHub credential is supplied to the app.
2. Let the app discover the broker authorization server from the HTTP 401 challenge and protected resource metadata. The app completes its own registration and PKCE authorization flow.
3. The browser opens **Choose what to share**. Verify the app name (self-reported), client ID and exact return address. Unlock with the deployment owner's token, then select only the intended accounts and operations. Accounts are unchecked by default, with search/read preselected as operations. Approve or deny explicitly.
4. The client receives its own short-lived MCP access token and rotating refresh token. The broker checks the exact resource/audience, token expiry, grant status and account/operation permission on each request. It never passes upstream credentials through.
5. In the owner console, find the OAuth app's client grant, inspect the account and operation list, and revoke if needed. This also blocks unprocessed action proposals from that grant.

Each OAuth consent creates a new independent grant. Authorize personal and work apps separately. Renewing access is automatic for clients implementing refresh; a reused refresh token revokes its grant and requires fresh consent.

**Protocol support:** 2026-07-28 stateless discovery and tool calls (modern core subset), plus Streamable HTTP initialization for 2025-11-25, 2025-06-18 and 2025-03-26. The service returns JSON responses, not server-initiated streams, and supports only tools (no resources, prompts, subscriptions, or extensions). Current modern header/body metadata is validated. The installed official MCP Python SDK 1.29.0 was exercised end-to-end using the legacy 2025-11-25 initialize flow; raw HTTP tests exercise the current 2026-07-28 discovery and tool methods. Individual commercial host compatibility needs testing.

**OAuth support:** RFC 9728 protected resource metadata at `/.well-known/oauth-protected-resource/mcp`, RFC 8414 authorization server metadata at `/.well-known/oauth-authorization-server`, RFC 7591 dynamic client registration, authorization code with S256 PKCE, exact registered redirects, RFC 8707 resource indicator at authorization and token exchange, issuer on authorization responses, confidential and public clients, refresh rotation and RFC 7009 revocation. The maintained MCP Python SDK supplies registration, authorization, token exchange and revocation handlers; broker-specific consent and persistence are account-scoped. Client ID Metadata Documents (CIMD), preferred by the modern specification, are not advertised or implemented: DCR is retained for interoperability and avoids fetching untrusted metadata URLs. Clients that support only CIMD are not supported. Public registration never grants access without owner consent.

For local manual grant clients only, configure the MCP server's URL with **its own** `Authorization: Bearer <emcp grant>` header. This remains useful for the human-facing inbox and compatible local clients. A configured public HTTPS origin rejects manual grants on the MCP endpoint.

Example legacy JSON-RPC (after initialize and initialized notification):
```json
{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"search","arguments":{"query":"roadmap"}}}
```
Tools: accounts, search, read, propose_action. The list is filtered by the grant's operation permissions. Search returns both a merged list and per-account status/cursor. Each read requires exact account ID and provider-native ID. Pass the account cursor only to the same grant/account/query. A reply/comment must identify an existing native item and account. A proposal expires after 15 minutes and requires dashboard owner approval; the target is rechecked before a live write. Confirmation is single-use; an uncertain send is not automatically retried. Arbitrary new recipient sends are intentionally disabled rather than guessed.

### HTTPS-origin configuration (not deployed)

Remote applications cannot access the loopback URL on your PC. After a security review and approved hosting/TLS setup, run the broker behind a reverse proxy that terminates HTTPS and forwards the exact Host:

```powershell
.\.venv\Scripts\python.exe -m everythingmcp.server --db live.sqlite --key live.key --public-origin https://mcp.example.invalid
```

Replace the example with the actual approved domain. The app remains bound to 127.0.0.1 and trusts neither forwarded host nor forwarded scheme headers. Configure the proxy to preserve the public Host and not log authorization headers, bodies or query strings (authorization codes and states can occur in queries). Do not enable external debug/access logs. Restrict network ingress to the HTTPS proxy, use firewall rules and strong owner authentication, configure rate limiting and monitoring, and review provider app callback registration for the same origin. Browser-based MCP apps with an Origin header require explicit `--allow-mcp-origin https://known-client.example` allowlisting; server-to-server callers are not required to send Origin. Demo mode cannot be started with a public HTTPS origin. There is no public deployment in the delivered archive.

## Live provider setup

Register your own OAuth application with each provider. Set client IDs/secrets as process environment variables before running the server. Never paste them into chat or commit them. Configure exact callbacks for the registered application:
- Google: EMCP_GOOGLE_CLIENT_ID, EMCP_GOOGLE_CLIENT_SECRET; http://127.0.0.1:8765/oauth/callback/gmail (or the exact approved HTTPS callback). Enable Gmail API; use test users or organizational internal app where permitted. Requests gmail.readonly; optionally gmail.send. Restricted/sensitive scopes can require verification and security assessment.
- Microsoft Entra: EMCP_MICROSOFT_CLIENT_ID, EMCP_MICROSOFT_CLIENT_SECRET; http://127.0.0.1:8765/oauth/callback/outlook (or the exact approved HTTPS callback). Register Web redirect URI (if portal does not accept loopback HTTP, use an approved localhost/TLS registration and adapt origin). Set supported account types to match the intended tenant/personal accounts. Delegated User.Read, Mail.Read and offline_access; optionally Mail.Send. Tenant admin policies may require approval.
- GitHub: EMCP_GITHUB_CLIENT_ID, EMCP_GITHUB_CLIENT_SECRET; http://127.0.0.1:8765/oauth/callback/github (or the exact approved HTTPS callback). OAuth App with read:user and public_repo; public_repo includes public-repository write permission, so leave broker write disabled for routine read-only use. For stricter/private repository access, use a fine-grained, repository-restricted token in a test tenant or implement a GitHub App. Never bypass organization restrictions.

Owner console → provider, label, optional write proposals → **Connect via OAuth**. The provider handles login and consent. State expires in ten minutes and is single use; PKCE S256 is used. Return to dashboard and unlock owner console again. Duplicate provider identity is rejected. For approved restricted test access, the optional manual token field validates identity and encrypts that credential; no refresh is available for manually entered tokens. Provider scopes still govern every operation; absence of consent is surfaced safely. OAuth refresh is attempted only near expiry, with identity verification. Provider credentials remain local.

Provider documentation:
- https://developers.google.com/identity/protocols/oauth2/web-server
- https://developers.google.com/workspace/gmail/api/auth/scopes
- https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-auth-code-flow
- https://learn.microsoft.com/en-us/graph/api/resources/mail-api-overview
- https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps
- https://modelcontextprotocol.io/specification/2025-11-25/basic/transports
- https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization
- https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http

## Extensions and data model

The adapter interface in everythingmcp/adapters.py is deliberately typed by behavior: identity(token), search(token, query, cursor) returning (items, next cursor), read(token, native_id), and action(token, native_id, action, body). Normalized items preserve native IDs, provider identity, account identity, mode and provenance. Register a reviewed adapter in ADAPTERS and its allowed capabilities in CAPABILITIES, add OAuth metadata if appropriate, and add offline, duplicate-ID, authorization and action tests. Never download or execute a connector supplied by an agent. User-defined connectors are operator-installed reviewed source only; no runtime plugin upload or arbitrary URL forwarding. The service enforces grant restrictions before adapter calls. Provider base URLs are fixed, redirects are blocked, timeouts bounded and cursors authenticated.

SQLite schema version 2 is initialized using schema.sql plus the idempotent OAuth migration in migrations/002_mcp_oauth.sql. Migrating from version 1 preserves existing accounts and manual grants. Contains account records, encrypted upstream credentials, hashed grants, pending approvals, metadata-only audit events, encrypted MCP client metadata, hashed OAuth codes and resource-bound token hashes. The owner token, raw access tokens and refresh tokens are never persisted in plaintext. Access tokens expire after one hour, refresh tokens rotate and expire after 30 days; pending consent expires after ten minutes, approval proof after three minutes, and codes after two minutes. Database also contains pending reply text and previews; it is private user data and needs protected storage. Message contents are fetched on demand. No external telemetry. Do not treat provider content as instructions; it is data.

## Automated tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_broker.py -v
.\.venv\Scripts\python.exe -m pip install playwright
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

HTTP tests call the actual MCP entry point and UI-facing API, exercise work/personal isolation with colliding message IDs, partial results, capability checks, denied approvals, single-use approval and revocation. OAuth tests cover discovery, registration, owner consent, callback issuer, PKCE, redirect/client/resource binding, single-use codes, refresh rotation/replay, cross-client revocation denial, owner revocation, real Python MCP SDK initialization/search, modern discovery/tool calls, simulated HTTPS configuration and migration preservation. Browser acceptance test covers the rendered inbox when Chromium is present; set EMCP_TEST_CHROMIUM to an installed Chromium path if needed. The automated browser test was skipped here because no local browser binary was available and the managed browser could not reach loopback; actual UI API tests passed. No real email, issue or credential is used.

## Deployment readiness

Before exposing remotely, configure a reviewed TLS proxy, deployment firewall and rate limits, backup/restore and database/secret rotation, retention controls, multi-owner isolation if needed, provider-specific sandbox tests, accessibility audit, and independent security review. The locally runnable OAuth authorization server and simulated HTTPS-origin behavior are implemented and tested; no real domain, TLS certificate, upstream app credentials, live provider test, or commercial third-party client has been configured. CIMD and advanced MCP extensions remain outside this release. The single-owner deployment is not a substitute for a multi-tenant identity provider. This code intentionally fails closed rather than claiming access where approval is missing.

## Integrate without losing existing Windows work

The cloud project was created independently because the local Windows checkout was inaccessible. No remote push was performed. Preserve your checkout: inspect `git status` and back up uncommitted files before deciding how to merge. For an empty checkout only, unpack the source archive into a separate folder and copy tracked files after confirming no collisions. Prefer importing the supplied Git bundle into a separate clone: `git clone everythingmcp.bundle everythingmcp-import`, inspect the commit, then manually reconcile with any existing checkout. Never force-push or overwrite existing work. Keep the repository private.
