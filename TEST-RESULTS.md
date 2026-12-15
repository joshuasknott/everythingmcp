# Hitch 2.1 verification

## Live checks from Codex on Windows

A signed-in Codex client used a local Hitch OAuth grant. A fresh Codex conversation then found the saved results through MCP and compared the two reviews without starting new jobs. Settings were closed for the follow-up. These checks used the development broker before packaging.

| Connection | Observed | Scope |
| --- | --- | --- |
| Gmail | Search, exact message read and source link worked through the Gmail REST fallback when Google Workspace MCP refused access. | One read-only test user. [Google testing credentials expire after seven days](https://developers.google.com/identity/protocols/oauth2#expiration). Same-account renewal and rejection of a different identity used simulated responses. |
| GitHub CLI | Issue and pull request searches completed with no matches. An out-of-scope repository query was denied. | One repository, read-only. This check did not exercise a populated private issue. |
| Devin and Antigravity | Separate live ACP sessions used `swe-2-high` and `gemini-4-neon`. Both identified missing session expiry checks in a synthetic checkout example. | One approved task per provider. No mailbox or private repository data was supplied to either agent. |
| Playwright and Microsoft Learn | An isolated browser opened the public Hitch page. The remote documentation tool returned links to Microsoft Learn. | Direct tool calls. Each live tool and agent request returned to the original client after review. |

The full multi-inbox checkout, agent-run browser reproduction, Claude handoff and mail delivery scenarios below use isolated fixtures. No real email, issue comment or production checkout was submitted. The same distinction applies to the live tests above and to the historical results below.

---

# Hitch 2.0 verification

The checkout workflow ran with the setup window closed. A real MCP client searched three isolated inboxes, linked them to a work issue, sent reviewed excerpts to separate ACP processes, obtained a browser result and received the findings and draft receipts in the original conversation. Account data, checkout and delivery were isolated. The full conversation used scripted model gateways. **A separate run used real local model inference.**

[Try the conversation](docs/installed-agents.md) · [Watch the short walkthrough](marketing/assets/demo.mp4) · [Desktop and mobile review](design-qa.md) · [Builds and remaining checks](RELEASE.md)

## What ran against external services

| Service | Observed | Boundary |
| --- | --- | --- |
| GitHub public API | Through Codex, searched Python's public CPython issues, read a returned issue and checked the source URL. A different repository was denied. | Two anonymous GET requests. The disposable account identity was simulated. No private repositories, OAuth or comments. |
| Microsoft Learn MCP | Discovered the remote tools, shared only document search, asked for Azure Storage blob versioning and received relevant Microsoft source links. Revocation returned 401. | Real public HTTPS service. No login or Microsoft 365 tenant. |
| Hosted model APIs, private connectors and delivery | Tested request shapes, access rules, failures, responses and dispatch with isolated fixtures. | No personal accounts, paid model requests, production inboxes, external checkout or real email deliveries. |

Run [the public read check](scripts/check_public.py) with `python scripts/check_public.py --codex`. It connects to GitHub and Microsoft. Omit `--codex` to use the Python MCP SDK. Results depend on network and service availability.

## Local model inference

The [Linux inference run](https://github.com/joshuasknott/everythingmcp/actions/runs/49431993685) launched a checksum-verified llama.cpp CPU server and Qwen2.5 0.5B Instruct on an isolated runner. A real Codex app-server thread called the same registered Chromium tool twice. The check selected both completed findings, inspected the pending request, approved it through the owner API and polled the original task. The model generated **409 – Payment session expired** and **201 – Order placed** from those findings. The model reported 282 input tokens and 21 output tokens.

The test driver chose the calls. The model produced the answer. Only the app could use the browser directly. Attempts to select an unshared model or give the browser to the text profile failed. No cloud inference was involved. Windows Application Control prevented running that particular server binary locally. The [Windows interface checks](tests/test_browser.py) used an isolated HTTP fixture. See [local model setup](docs/agents.md#local-models).

## One Codex conversation

The [installed-agent walkthrough](scripts/check_conversation.py) ran on Windows with the Codex CLI 0.177.4 app-server, Antigravity CLI 1.5.30, Claude ACP 0.117.1 and the Claude Agent SDK 0.3.341. It used one thread, three turns, 24 MCP tool events and eight single-call Codex approvals in the observed run. An interactive run also stopped at both review points. Declining the first stopped delegation. Declining the second stopped delivery.

1. **Find and review.** Three reports shared the same provider item ID. Work Gmail and both selected Outlook identities remained distinct. The matching issue was `shop/web#418`. Codex displayed all four linked excerpts before delegation. Personal Gmail and GitHub stayed outside the grant.
2. **Investigate.** Separate ACP processes received the four selected excerpts. Devin was a fixture. Antigravity selected `gemini-4-neon` and used the permitted MCP browser tool. Chromium submitted the saved-card flow against a local test shop and observed HTTP 409. The Claude adapter selected `sonnet` and received just the two completed findings. The check verified those requests at the local gateways.
3. **Review replies.** Each draft used the receiving account. A mobile-sized owner review approved Work Gmail and rejected Work Outlook. The original thread withdrew the University Outlook draft. It received `sent`, `rejected` and `cancelled`. Exactly one reply reached the in-memory fixture.

The gateways scripted Responses, Gemini and Claude Messages, including the planning and text. The tests exercised actual client transports, tool permissions, profile selection, data sharing, result handling and owner decisions. They do not establish how a live model would plan or answer. The [portable version](README.md#repeat-the-checks) runs with the same installed Codex CLI and three scripted ACP processes.

## Background operation, access and recovery

| Check | Observed |
| --- | --- |
| [Closed-window workflow](scripts/check_hitch.py), with the SDK and with `--codex` | Closed the setup context before starting work. Saw progress, stopped one task, completed others and started a follow-up in a new ACP process without another setup. A separately gated agent request showed the owner review link and returned text to the original client after approval. |
| Second SDK client | Reused the browser registration and completed the new-card control with HTTP 201. It saw no accounts, agents or earlier results. Direct requests for an excluded account, task and tool were denied. Revocation yielded 401. The first client kept all four accounts and its result. |
| [Codex and Claude Code in both directions](docs/cross-apps.md) | Installed client and adapter processes, one shared browser, two separate grants, independently generated case references. Both responses reached the initiating apps. After revocation Claude Code lost access and the original Codex thread could read its earlier result. All four model endpoints were scripted. |
| [Two browser sessions](scripts/check_browser_session.py) | Each ACP process retained its own page across navigation, input and click. Four distinct owner decisions. Cancel closed one browser. Restart during a pending tool review closed the active browser and cancelled its child request without a new order. |
| [Recovery after a hard stop](scripts/check_package.py) | Interrupted work remained visible after restart. No automatic resubmission. Explicit retry required a new decision and produced a linked result. Tested from a packaged CLI with disposable data. |

## Client and agent compatibility

- [Codex](scripts/check_codex.py) completed local TLS discovery, dynamic client registration, PKCE, selective owner consent and scoped calls. [Claude Code](scripts/check_claude.py) exercised manual authorization, scripted search and read, then lost access after revocation.
- [Cursor Agent](scripts/check_cursor.py) and [Antigravity](scripts/check_antigravity.py) discovered scoped tools in dedicated temporary configurations. [Antigravity's ACP checks](docs/antigravity.md) verified model discovery, sign-in choices, a denied native permission and a reviewed browser request.
- A [clean Windows run with Devin CLI 3000.17.16](https://github.com/joshuasknott/everythingmcp/actions/runs/49429825108) verified the archive hash and signature, MCP registration and ACP startup. The signed-out session had no usable model selection. Hitch reported the sign-in requirement without submitting a prompt. **Live Devin investigation remains unverified.**
- [Agent tests](tests/test_agent_models.py) covered separate credentials, model access checks, output caps, reflected secrets, incomplete answers, cancellation and unsupported settings. Hosted API traffic was mocked.

## Regression checks

Local Windows x64, Python 3.13.15, MCP Python SDK 1.30.0, Playwright 1.65.3 with Chromium. **158 tests passed with zero skips** using `python -m tests_ci`. The check fails on a missing browser or any skipped test. This count excludes the separate CLI, browser-session, inference and public-network workflows. [Continuous integration](.github/workflows/ci.yml) runs the suite on Windows and Ubuntu with Python 3.12 and 3.13, plus targeted Firefox and WebKit checks.

- [All 12 built-in connectors](tests/test_many_accounts.py) ran with three simultaneous fixture identities per provider, including colliding IDs. Tests covered account filtering, one outage per provider, recovery, reconnection and six identity-specific replies or comments against fixtures.
- [Draft protection](tests/test_drafts.py), [grant migration](tests/test_registry.py) and [task tests](tests/test_tasks.py) covered encrypted storage, wrong keys, legacy boundaries, exact destinations, cancellation, request reuse and changes to sharing versus changes to defaults.
- [MCP OAuth](tests/test_mcp_oauth.py), [provider reliability](tests/test_reliability.py), [safeguards and operations](tests/test_safeguards_and_ops.py) and [HTTPS](tests/test_https.py) exercised consent, refresh and revocation, partial outages, write restrictions, backup, restore and a local Caddy fixture.
- [Tool tests](tests/test_tool_sources.py) covered stdio and HTTP MCP, local programs, schemas, changes to advertised tools, credentials and failure handling. The [interface checks](design-qa.md) cover registration, approval, review and recovery.

## Desktop packages and public site

On a [disposable Windows runner](https://github.com/joshuasknott/everythingmcp/actions/runs/49434895604), the [upgrade check](scripts/check_windows_upgrade.py) built the original source revision using the current build environment and installed its per-user 1.2.0 MSI. It stored a synthetic work and personal identity with a real Windows vault key. The original client could see only the work identity. Installing the Hitch MSI in place replaced the program registration and Start menu shortcut. Both Hitch and the previous login target served the updated interface with the original credential. The client retained exactly `accounts`, `search` and `read`. Uninstall removed the executables and retained both the migrated database and its key.

The [Mac package check](https://github.com/joshuasknott/everythingmcp/actions/runs/49435664150) mounted a verified disk image, copied the app into a temporary folder and detached the image. The copy passed three separate runs with a temporary Keychain item, a test login file, a hidden menu item and isolated broker data. The packaged CLI and bridge recovered an interrupted ACP request. An earlier tray library error on shutdown prompted a move to the main AppKit thread and stricter checks of native error logs.

The [public setup guide](https://withhitch.vercel.app/docs/) and [homepage](https://withhitch.vercel.app/) replaced the original deployment. All 11 public browser checks passed, including recovery from an outdated link. The [deployed-file comparison](scripts/check_site.py) confirmed the published content matched the committed static files. No broker, account data or inference server was deployed.

## Still needs verification

Use dedicated accounts and test recipients for [live connector acceptance](CONNECTORS.md#run-live-acceptance-checks). Check real cloud model access, billing, native permissions and cancellation before delegating production work. The [desktop workflow](.github/workflows/desktop.yml) checks unsigned builds. Personal machine upgrades, reboot and login behavior, OS trust prompts, signing, notarization, production updates and physical mobile testing remain separate. See the [release checklist](RELEASE.md#before-wider-distribution).
