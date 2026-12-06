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

## MCP clients

Endpoint: `http://127.0.0.1:8765/mcp` (one per deployment). Stateless JSON response Streamable HTTP, handshake revisions 2025-03-26, 2025-06-18 and 2025-11-25. Each compatible client configures **its own** `Authorization: Bearer <emcp grant>` header. Clients requiring automatic OAuth discovery or the modern 2026 protocol are not supported yet. No provider token is sent to clients. SSE subscriptions and stdio are not implemented. Loopback is intentional; do not expose this reference server directly to the internet. For a remote deployment use a reviewed TLS gateway, strict origin validation configured to the deployment, and authenticated MCP OAuth resource-server integration; these are not included here.

Example JSON-RPC (after initialize and initialized notification):
```json
{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"search","arguments":{"query":"roadmap"}}}
```
Tools: accounts, search, read, propose_action. Search returns both a merged list and per-account status/cursor. Each read requires exact account ID and provider-native ID. Pass the account cursor only to the same grant/account/query. A reply/comment must identify an existing native item and account. A proposal expires after 15 minutes and requires dashboard owner approval; the target is rechecked before a live write. Confirmation is single-use; an uncertain send is not automatically retried. Arbitrary new recipient sends are intentionally disabled rather than guessed.

## Live provider setup

Register your own OAuth application with each provider. Set client IDs/secrets as process environment variables before running the server. Never paste them into chat or commit them. Configure exact callbacks for the registered application:
- Google: EMCP_GOOGLE_CLIENT_ID, EMCP_GOOGLE_CLIENT_SECRET; http://127.0.0.1:8765/oauth/callback/gmail. Enable Gmail API; use test users or organizational internal app where permitted. Requests gmail.readonly; optionally gmail.send. Restricted/sensitive scopes can require verification and security assessment.
- Microsoft Entra: EMCP_MICROSOFT_CLIENT_ID, EMCP_MICROSOFT_CLIENT_SECRET; http://127.0.0.1:8765/oauth/callback/outlook. Register Web redirect URI (if portal does not accept loopback HTTP, use an approved localhost/TLS registration and adapt origin). Set supported account types to match the intended tenant/personal accounts. Delegated User.Read, Mail.Read and offline_access; optionally Mail.Send. Tenant admin policies may require approval.
- GitHub: EMCP_GITHUB_CLIENT_ID, EMCP_GITHUB_CLIENT_SECRET; http://127.0.0.1:8765/oauth/callback/github. OAuth App with read:user and public_repo; public_repo includes public-repository write permission, so leave broker write disabled for routine read-only use. For stricter/private repository access, use a fine-grained, repository-restricted token in a test tenant or implement a GitHub App. Never bypass organization restrictions.

Owner console → provider, label, optional write proposals → **Connect via OAuth**. The provider handles login and consent. State expires in ten minutes and is single use; PKCE S256 is used. Return to dashboard and unlock owner console again. Duplicate provider identity is rejected. For approved restricted test access, the optional manual token field validates identity and encrypts that credential; no refresh is available for manually entered tokens. Provider scopes still govern every operation; absence of consent is surfaced safely. OAuth refresh is attempted only near expiry, with identity verification. Provider credentials remain local.

Provider documentation:
- https://developers.google.com/identity/protocols/oauth2/web-server
- https://developers.google.com/workspace/gmail/api/auth/scopes
- https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-auth-code-flow
- https://learn.microsoft.com/en-us/graph/api/resources/mail-api-overview
- https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps
- https://modelcontextprotocol.io/specification/2025-11-25/basic/transports

## Extensions and data model

The adapter interface in everythingmcp/adapters.py is deliberately typed by behavior: identity(token), search(token, query, cursor) returning (items, next cursor), read(token, native_id), and action(token, native_id, action, body). Normalized items preserve native IDs, provider identity, account identity, mode and provenance. Register a reviewed adapter in ADAPTERS and its allowed capabilities in CAPABILITIES, add OAuth metadata if appropriate, and add offline, duplicate-ID, authorization and action tests. Never download or execute a connector supplied by an agent. User-defined connectors are operator-installed reviewed source only; no runtime plugin upload or arbitrary URL forwarding. The service enforces grant restrictions before adapter calls. Provider base URLs are fixed, redirects are blocked, timeouts bounded and cursors authenticated.

SQLite schema version 1 is initialized by schema.sql. Contains account records, encrypted credentials, hashed grants, pending approvals and minimal metadata-only audit events. Database also contains pending reply text and previews; it is private user data and needs protected storage. Message contents are fetched on demand. No external telemetry. Do not treat provider content as instructions; it is data.

## Automated tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_broker.py -v
.\.venv\Scripts\python.exe -m pip install playwright
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

HTTP tests call the actual MCP entry point and UI-facing API, exercise work/personal isolation with colliding message IDs, partial results, capability checks, denied approvals, single-use approval and revocation. Browser tests cover the same workflow with a real rendered inbox. No real email, issue or credential is used.

## Deployment readiness

Before exposing remotely, add an OAuth 2.1 MCP authorization server/resource metadata and TLS, hardened process server, rate limits, database/secret rotation, retention controls, multi-owner isolation if needed, provider-specific sandbox tests, accessibility audit, and security review. OAuth app setup, live provider testing, connector refresh behavior with real tenants, and client-specific compatibility have not been verified in this environment. This code intentionally fails closed rather than claiming access where approval is missing.

## Integrate without losing existing Windows work

The cloud project was created independently because the local Windows checkout was inaccessible. No remote push was performed. Preserve your checkout: inspect `git status` and back up uncommitted files before deciding how to merge. For an empty checkout only, unpack the source archive into a separate folder and copy tracked files after confirming no collisions. Prefer importing the supplied Git bundle into a separate clone: `git clone everythingmcp.bundle everythingmcp-import`, inspect the commit, then manually reconcile with any existing checkout. Never force-push or overwrite existing work. Keep the repository private.
