# EverythingMCP

**Local-only preview · [MIT licence](LICENSE)**. Start on this computer using the loopback address. Connected providers still receive requests for the accounts and items you access. No hosted broker is required.

One account-aware broker, one authenticated MCP URL, one inbox. Run locally as a single owner or test [operator-managed team workspaces](deploy/README.md). The owner creates distinct client grants, each restricted to named accounts and operations. Twelve built-in connectors support read-only use by default. See [connector coverage](CONNECTORS.md), the [desktop build guide](desktop/README.md) and [verification results](TEST-RESULTS.md) before using real data.

## Start locally (Windows PowerShell)

Install from the repository (or run directly from the checkout):

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install --no-deps .
.\.venv\Scripts\everythingmcp --demo
```

For active development from a checkout, install in editable mode (`.\.venv\Scripts\python.exe -m pip install --no-deps -e .`) or run directly without installing:

```powershell
.\.venv\Scripts\python.exe -m everythingmcp.server --demo
```

Enter a new, strong owner token privately at the terminal prompt (24+ characters). The startup banner prints the active mode (`Demo mode`, `Live read-only beta`, or `Live writes enabled`), local dashboard URLs (`http://127.0.0.1:8765` and `/accounts`), MCP endpoint (`http://127.0.0.1:8765/mcp`), database and key paths, and configured provider OAuth readiness count (never secrets or tokens).

Open `http://127.0.0.1:8765` (route aliases: `/` and `/accounts` land on **Accounts**; `/console` opens the same unified workspace on **Unified inbox**; `/preview` opens a no-database sample directory preview). Unlock once with your owner token—your in-memory session persists across the five navigation tabs without writing tokens to `localStorage`, `sessionStorage`, or URLs:
- **Overview** shows the access matrix, expiring grants, provider health and pending approvals. The workspace locks after 15 minutes without interaction. Use Ctrl+K or Command+K to search. Theme selection lasts for this page.
- **Accounts**: View provider-grouped accounts, inspect live OAuth readiness and callback URLs via **+ Connect**, or disconnect an account.
- **AI Access**: Create, copy, inspect, and revoke per-client grants (both OAuth clients and local manual grants).
- **Unified inbox**: Search and read across permitted accounts with per-account status banners, switch active client grants, and draft write proposals when enabled. In `--demo`, unlocked demo quick-start actions let you jump straight into **Unified inbox** with a scoped Work or Personal AI grant.
- **Activity**: Review pending write proposals (including destination and `Reply-To` mismatch checks), approve or reject them, purge expired data, and inspect recent audit events.

Do not share the owner token with an MCP client. Demo items are synthetic (`Work Gmail`, `Personal Gmail`, `Work Drive`, `Work Calendar`, `Work Outlook`, `Work GitHub`, `Offline test account`), clearly labeled, stored in an isolated demo database (`everythingmcp-demo.sqlite` / `broker-demo.key`), and live connections are disabled in `--demo` mode.

For real accounts (read-only beta by default), start without `--demo` using a live database/key pair:

```powershell
.\.venv\Scripts\everythingmcp --db live.sqlite --key live.key
```

Live write proposals and approvals are disabled by default in the read-only beta; pass `--enable-live-writes` only after reviewing destination verification and provider scopes. The server refuses to mix demo and live databases.

## Upgrade, disconnect, and backup/restore

Before upgrading (`pip install --upgrade .`), create and verify a backup of your database and key:

```powershell
.\.venv\Scripts\everythingmcp --db live.sqlite --key live.key --backup .\backups\pre-upgrade
.\.venv\Scripts\everythingmcp --verify-backup .\backups\pre-upgrade
```

To restore into a clean location (or add `--force` to overwrite existing files):

```powershell
.\.venv\Scripts\everythingmcp --db live-restored.sqlite --key live-restored.key --restore .\backups\pre-upgrade
```

Backups use SQLite's online backup API, verify key decryption against encrypted database rows, and write SHA-256 checksums in `manifest.json`. Store backups securely; `broker.key` decrypts stored provider tokens. To disconnect a single account and delete its stored credentials and pending proposals, open **Accounts** → **Disconnect** (which also strips the account from grants, revokes empty grants, and vacuums the database). To purge expired pending proposals, OAuth codes, consent rows, and expired or revoked tokens and spent access tokens at any time, open **Activity** → **Purge expired data** or run `everythingmcp --db live.sqlite --key live.key --purge-expired` (expired records are also purged on server startup). Spent refresh-token hashes remain until expiry or revocation for replay detection. A CLI restore recovers historical grants. Review and revoke them before sharing the restored service.

The database and encryption key are generated locally. Restrict their filesystem permissions and back them up separately; losing the key loses credentials. Do not commit either. Use a separate OS account/device where appropriate. The owner token is not stored in the database. Tokens in the UI are held only in page memory—never `localStorage`, `sessionStorage`, or URLs. The grant hash is stored, not the grant itself. Revocation prevents new authenticated calls and approval of outstanding proposals; it cannot recall an already dispatched in-flight request.

## Connect an MCP app (one endpoint)

Endpoint for the local deployment: `http://127.0.0.1:8765/mcp`. It is displayed in the dashboard topbar with a 1-click **Copy** button and the **Connect an AI** modal (covering Claude Code, Codex CLI, Cursor, Antigravity, and generic OAuth/Streamable HTTP; see also [the setup guide](marketing/docs/index.html)). A remote deployment uses `https://your-approved-host/mcp` (see below).

On a local deployment, unlock the owner dashboard and select **Connect an AI**. For detected clients, review the proposed configuration and confirm to add the local endpoint. Existing conflicting settings are left in place. Restart the client if needed. The verified Codex CLI check used dynamic client registration with an isolated test profile. For manual login, use `codex mcp login everythingmcp --oauth-client-registration dcr`.

For an app that supports remote MCP with OAuth:
1. In the app, add a custom MCP server using that single endpoint URL. No Gmail, Outlook, or GitHub credential is supplied to the app.
2. Let the app discover the broker authorization server from the HTTP 401 challenge and protected resource metadata. The app completes its own registration and PKCE authorization flow.
3. The browser opens `/consent` (**Choose what to share**). Verify the client badge (`HTTPS METADATA CLIENT (CIMD)` vs `UNVERIFIED CLIENT NAME (DCR)`), client ID, resource (`.../mcp`), and exact return address. Unlock with the deployment owner's token, then select only the intended accounts (grouped by provider, unchecked by default) and operations (`search` and `read` preselected; write proposals disabled unless `--enable-live-writes` is active). Approve or deny explicitly.
4. The client receives its own short-lived MCP access token and rotating refresh token. The broker checks the exact resource/audience, token expiry, grant status and account/operation permission on each request. It never passes upstream credentials through.
5. In **AI Access**, find the OAuth app's client grant, inspect the shared accounts and operations, and revoke if needed. This also blocks unprocessed action proposals from that grant.

Each OAuth consent creates a new independent grant. Authorize personal and work apps separately. Renewing access is automatic for clients implementing refresh; a reused refresh token revokes its grant and requires fresh consent.

**Protocol support:** 2026-07-28 stateless discovery and tool calls (modern core subset), plus Streamable HTTP initialization for 2025-11-25, 2025-06-18 and 2025-03-26. The service returns JSON responses, not server-initiated streams, and supports only tools (no resources, prompts, subscriptions, or extensions). Current modern header/body metadata is validated. The installed official MCP Python SDK 1.29.0 was exercised end-to-end using the legacy 2025-11-25 initialize flow; raw HTTP tests exercise the current 2026-07-28 discovery and tool methods. The installed Codex CLI also passed a local synthetic-account check. Claude Code searched and read synthetic messages with a manual grant and a scripted local model. Antigravity CLI discovered the broker and listed tools. Both clients were denied after revocation. See [tested compatibility](https://everythingmcp.vercel.app/docs/#connection-support) for limits.

**OAuth support:** RFC 9728 protected resource metadata at `/.well-known/oauth-protected-resource/mcp`, RFC 8414 authorization server metadata at `/.well-known/oauth-authorization-server`, OAuth Client ID Metadata Documents (CIMD, `client_id_metadata_document_supported: true` with SSRF-protected HTTPS metadata fetching and `token_endpoint_auth_method=none` validation), RFC 7591 dynamic client registration as fallback, authorization code with S256 PKCE, exact registered redirects, RFC 8707 resource indicator at authorization and token exchange, issuer on authorization responses, confidential and public clients, refresh rotation and RFC 7009 revocation. The maintained MCP Python SDK supplies registration, authorization, token exchange and revocation handlers; broker-specific consent and persistence are account-scoped. Neither CIMD nor DCR grants access without owner consent.

For local manual grant clients only, configure the MCP server's URL with **its own** `Authorization: Bearer <emcp grant>` header. This remains useful for the human-facing inbox and compatible local clients. A configured public HTTPS origin rejects manual grants on the MCP endpoint.

Example legacy JSON-RPC (after initialize and initialized notification):
```json
{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"search","arguments":{"query":"roadmap"}}}
```
Tools: accounts, search, read, propose_action. The list is filtered by the grant's operation permissions. Search returns a timestamp-sorted page and per-account status and cursors. Search alone exposes titles and metadata. Provider snippets require read access. Folder limits cover direct children and Gmail labels use exact IDs. In AI Access, save a profile to reuse settings or set a duration of up to one year via API. Revoke all also cancels pending approvals and consent sessions. A write already dispatched cannot be recalled. Each read requires exact account ID and provider-native ID. Pass the account cursor only to the same grant/account/query. A reply/comment must identify an existing native item and account. A proposal expires after 15 minutes and requires dashboard owner approval; the target is rechecked before a live write. Confirmation is single-use; an uncertain send is not automatically retried. Arbitrary new recipient sends are intentionally disabled rather than guessed.

### HTTPS-origin configuration (not deployed)

Remote applications cannot access the loopback URL on your PC. After a security review and approved hosting/TLS setup, run the broker behind a reverse proxy that terminates HTTPS and forwards the exact Host:

```powershell
.\.venv\Scripts\python.exe -m everythingmcp.server --db live.sqlite --key live.key --public-origin https://mcp.example.invalid
```

Replace the example with the actual approved domain. Starter reverse-proxy configs with TLS, non-logging of auth headers/query strings, `/healthz` health checks, and edge rate limits are included in `deploy/Caddyfile.example` and `deploy/nginx.conf.example`. The app remains bound to 127.0.0.1 and trusts neither forwarded host nor forwarded scheme headers. Configure the proxy to preserve the public Host and not log authorization headers, bodies or query strings (authorization codes and states can occur in queries). Do not enable external debug/access logs. Restrict network ingress to the HTTPS proxy, use firewall rules and strong owner authentication, configure rate limiting and monitoring, and review provider app callback registration for the same origin. Browser-based MCP apps with an Origin header require explicit `--allow-mcp-origin https://known-client.example` allowlisting; server-to-server callers are not required to send Origin. Demo mode cannot be started with a public HTTPS origin. There is no public deployment in the delivered archive.

## Live provider setup

Register your own OAuth application with each provider. Set client IDs/secrets as process environment variables before running the server. Never paste them into chat or commit them. Configure exact callbacks for the registered application:
- Google (`gmail`, `gdrive`, `gcalendar` via official Workspace MCP servers): `EMCP_GOOGLE_CLIENT_ID`, `EMCP_GOOGLE_CLIENT_SECRET`; register exact callbacks `http://127.0.0.1:8765/oauth/callback/gmail`, `/oauth/callback/gdrive`, `/oauth/callback/gcalendar` (or your approved HTTPS origin). In Google Cloud Auth Platform, mark the OAuth client as **"Use this client for an AI-powered agent"**. Adapters call Google's official Streamable HTTP MCP endpoints (`https://gmailmcp.googleapis.com/mcp/v1`, `https://drivemcp.googleapis.com/mcp/v1`, `https://calendarmcp.googleapis.com/mcp/v1`; set `EMCP_GOOGLE_MCP_MODE=self` to target the `/mcp/v1self` fallback endpoints) and resolve account identity via OIDC (`openid email`). Requested read scopes: `gmail.readonly`, `drive.readonly`, `calendar.events.readonly` (and optionally `gmail.send` only when `--enable-live-writes` is active). Keep this bring-your-own-OAuth-app for self-hosting: distributing a shared public Google OAuth app with restricted scopes (`gmail.readonly`, `drive.readonly`) requires Google OAuth verification and an annual CASA security assessment. Note that self-hosted Google Cloud apps in Testing mode expire refresh tokens after 7 days; Workspace Internal apps do not. Live `*.googleapis.com/mcp/v1` endpoints still require end-to-end validation with your Google Cloud project.
- Microsoft Entra: EMCP_MICROSOFT_CLIENT_ID, EMCP_MICROSOFT_CLIENT_SECRET; http://127.0.0.1:8765/oauth/callback/outlook (or the exact approved HTTPS callback). Register Web redirect URI (if portal does not accept loopback HTTP, use an approved localhost/TLS registration and adapt origin). Set supported account types to match the intended tenant/personal accounts. Delegated User.Read, Mail.Read and offline_access; optionally Mail.Send (only when `--enable-live-writes` is active). Reply previews extract `replyTo` so the approval screen matches Graph's actual reply destination. Tenant admin policies may require approval.
- GitHub: EMCP_GITHUB_CLIENT_ID, EMCP_GITHUB_CLIENT_SECRET; http://127.0.0.1:8765/oauth/callback/github (or the exact approved HTTPS callback). Routine read-only OAuth requests only `read:user` (sufficient for public repository issues without requesting write access); `public_repo` is requested only when `--enable-live-writes` and write proposals are enabled. For private repository read-only access, use a fine-grained, repository-restricted token in a test tenant or implement a GitHub App. Never bypass organization restrictions.

Open **Accounts** → **+ Connect** to check per-provider OAuth readiness via owner-authenticated `POST /api/owner/readiness` (showing whether `EMCP_<PREFIX>_CLIENT_ID` and `EMCP_<PREFIX>_CLIENT_SECRET` are configured, without exposing values) and copy the exact `{origin}/oauth/callback/<provider>` redirect URI. Choose the provider, enter an account label, optionally enable write proposals (when `--enable-live-writes` is active), and continue through the provider's sign-in and consent flow. The callback returns to a styled `/oauth/callback/<provider>` status page with a link back to `/accounts`. State expires in ten minutes and is single use; PKCE S256 is used. Duplicate provider identity is rejected. For approved restricted test access, the optional manual token accordion validates identity and encrypts that credential; no refresh is available for manually entered tokens. Provider scopes still govern every operation; absence of consent is surfaced safely. OAuth refresh is attempted only near expiry, with identity verification. Provider credentials remain local.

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

The adapter interface in everythingmcp/adapters.py is deliberately typed by behavior: identity(token), search(token, query, cursor) returning (items, next cursor), read(token, native_id), and action(token, native_id, action, body). Normalized items preserve native IDs, provider identity, account identity, mode and provenance. Register a reviewed adapter in ADAPTERS and its allowed capabilities in CAPABILITIES, add OAuth metadata if appropriate, and add offline, duplicate-ID, authorization and action tests. Never download or execute a connector supplied by an agent. Operators may also install [declarative MCP mappings](CONNECTORS.md) with the CLI. The service checks account and operation access before provider calls. Item restrictions are checked on provider responses before returning data and again before live dispatch. A provider may process a broader search internally. Provider base URLs are fixed, redirects are blocked, timeouts bounded and cursors authenticated.

SQLite schema version 3 uses schema.sql plus migrations/002_mcp_oauth.sql and migrations/003_access.sql. Back up before upgrading. A v3 database requires the updated server. Migrating from version 1 preserves existing accounts and manual grants. Contains account records, encrypted upstream credentials, hashed grants, pending approvals, metadata-only audit events, encrypted MCP client metadata, hashed OAuth codes and resource-bound token hashes. The owner token, raw access tokens and refresh tokens are never persisted in plaintext. Access tokens expire after one hour, refresh tokens rotate and expire after 30 days; pending consent expires after ten minutes, approval proof after three minutes, and codes after two minutes. Database also contains pending reply text and previews; it is private user data and needs protected storage. Message contents are fetched on demand. No broker analytics are sent. Desktop builds with a configured update feed check it daily. Do not treat provider content as instructions; it is data.

## Automated tests

Run `python -m tests_ci` after installing Playwright and Chromium to fail on skipped tests. `python scripts/check_codex.py` additionally requires an installed Codex CLI. It uses an isolated home directory and synthetic accounts.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_broker.py -v
.\.venv\Scripts\python.exe -m pip install playwright
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

HTTP tests call the actual MCP entry point and UI-facing API (`test_broker.py`, `test_google_mcp.py`, `test_mcp_oauth.py`, `test_safeguards_and_ops.py`), exercising work/personal isolation with colliding message IDs, partial results, capability checks, denied approvals, single-use approval, and revocation. OAuth tests cover discovery, registration, owner consent, callback issuer, PKCE, redirect/client/resource binding, single-use codes, refresh rotation/replay, cross-client revocation denial, owner revocation, real Python MCP SDK initialization/search, modern discovery/tool calls, simulated HTTPS configuration, and migration preservation. Browser tests cover the unified dashboard (`test_browser.py`) and standalone marketing site (`test_marketing.py`) when Playwright Chromium is available (set `EMCP_TEST_CHROMIUM` to an installed Chromium path if needed). No real email, issue, or credential is used.

## Local release and future deployment

The current preview targets local Windows use. The Windows installer is unsigned. Hosting, macOS packaging, signing and independent review are outside this preview. See the [release checklist](RELEASE.md) for evidence and remaining checks.

Built-in sliding-window rate limits protect owner authentication attempts, OAuth registration/token/authorize/consent endpoints, and MCP/API routes; a reverse proxy in front of `--public-origin` should still enforce edge rate limits, TLS termination, and request logging hygiene. Before exposing remotely or shipping a public beta, still complete:
- Confirm redistribution rights for the actual bundled dependencies, provider marks and media.
- Google Cloud "AI-powered agent" OAuth test and live validation against `gmailmcp.googleapis.com`, `drivemcp.googleapis.com`, and `calendarmcp.googleapis.com` (and OAuth verification / CASA if distributing a shared public Google OAuth client).
- End-to-end tests over real HTTPS with each supported commercial MCP client (discovery, CIMD/DCR registration, consent, search, token refresh, and revocation).
- Independent security review, accessibility audit, and live provider sandbox testing.

For a single-owner, read-only beta release check: install the package in a clean environment from these docs, connect one verified read-only provider, search through one supported MCP client, revoke that client's access, disconnect the account, and verify backup/restore of the database and key.

The optional [team service](deploy/README.md) has local isolation and policy tests. No hosted service is enabled by default.

## Licence

The original EverythingMCP code and documentation use the [MIT licence](LICENSE). Keep the copyright and licence notice with copies. Dependencies, fonts, provider marks and third-party media retain their respective terms. See the [dashboard notices](static/ui/assets/NOTICES.txt), [website notices](marketing/assets/NOTICES.txt) and [Inter licence](marketing/assets/inter-license.txt). The separate launch film and soundtrack are excluded from the software licence.

## Integrate without losing existing Windows work

Preserve your checkout by inspecting `git status` and backing up uncommitted files before merging. If importing a Git bundle, clone it into a separate folder and reconcile changes before copying files. Keep databases, local keys, OAuth credentials and backups private.
