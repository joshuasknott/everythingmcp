# EverythingMCP 1.2 release checklist

The current release is a local-only Windows preview. Use the loopback address with live writes disabled. No managed broker is planned for this release. The [compatibility guide](https://everythingmcp.vercel.app/docs/#connection-support) is published. The application changes and broader website changes remain local. See [test results](TEST-RESULTS.md).

The original software uses the [MIT licence](LICENSE). macOS, installer signing and independent review are outside the current scope. The Windows MSI is unsigned and has not been independently audited. Outlook was excluded from the current live checks.

| Area | Implemented here | Limitations or future work |
| --- | --- | --- |
| Permissions | Separate search and read, metadata-only search without read, restrictions by account, temporary grants, profiles, access matrix, revoke-all, expiring and cancelled approvals, audit events and idle locking | Independent assessment of authorization boundaries, token handling and concurrency |
| Workspace | Overview, guided setup, account and grant finder, dark mode, cross-device notices, diagnostics, duplicate manual-name checks, single demo grant slots, mobile layouts | Device and screen-reader acceptance |
| Desktop | Tray, opt-in startup, credential-store OAuth setup, detection and confirmed client configuration, encrypted daily recovery copies and signed update staging | Clean install, reboot, startup, upgrade and uninstall on Windows and Mac. Build a DMG on macOS. Verify macOS Keychain with disposable credentials |
| Integrations | Twelve adapters, a curated connector marketplace and declarative MCP mappings. Live GitHub adapter checks using CLI authentication. Separate Gmail, Drive and Calendar checks via connected apps | Direct provider OAuth and Google Workspace MCP calls still need live verification. No remote executable plugin distribution |
| Clients | Codex HTTP and TLS tool calls, Claude Code manual-grant search and read, Antigravity and Cursor CLI tool listing, revocation across all four, SDK and protocol checks | Claude Code OAuth, Cursor desktop, OAuth and tool calls in Cursor and Antigravity, hosted clients with approved test accounts |
| Reliability | Connection pooling, bounded concurrent search, batched Google MCP requests, protected cursors, recovery, tests and CI workflows | Run hosted CI, load and failure tests against test tenants |
| Launch | MIT-licensed software, website copy, simulator, silent demo, compatibility detail, privacy and architecture notes | Review third-party redistribution terms and publisher identities before any public binary release |
| Hosting | Local broker, optional operator-run HTTPS configuration, per-member storage, provider allowlists, grant caps and synchronized views of one broker | Local-only. No hosted subscription service or offline device replication |

## Future release checks

- Use [the provider checklist](CONNECTORS.md) for read-only validation. For each original provider, also verify browser authorization, exact callback and scopes, account identity, refresh where supported, local disconnection and upstream revocation. Record the provider, client, version, date and pass/fail only.
- Verify two different client grants with overlapping native item IDs and a denied third account. Test expiration, reconnect and revocation while content or an approval dialog is visible. Use test data for every external client.
- Build and sign from a clean checkout with the [desktop instructions](desktop/README.md). Record package hashes, signature verification, notarization and backup recovery. Keep the update feed disabled until a signed staging upgrade succeeds.
- Verify TLS, redacted logs, rate limits, backup restore, member isolation and central policy changes in a private staging environment before any hosted rollout. The [operator guide](deploy/README.md) describes the trust boundaries.

## Independent security review brief for any future audit

Supply a named reviewer with the exact source revision, dependency inventory, synthetic fixtures, test outputs and disposable credentials. Keep production data out of the review. Ask for findings with severity, affected data, suggested remediation, verification method and a separate retest after fixes.

Review cross-account and cross-member isolation, search projections, label/folder enforcement, revocation during reads and approval, concurrent refresh and replay handling, consent and OAuth client identity, desktop credential handling and startup, automatic update trust, backup recovery and retention, URL and redirect restrictions, browser storage, local client configuration and logs. Include the operator-approved upstream server trust model and the new hosting service. The release owner should record the independent decision and any outstanding risks. Automated checks alone cannot establish independent review.

## Rights and publication

Run `python scripts/license_inventory.py desktop/dist/notices-1.2.0` in a fresh build environment to gather installed Python metadata, licence files and SHA-256 checksums. The Windows environment reported 49 packages and 73 verified notice files. The installed LIEF package declared Apache 2.0 but lacked a notice in its distribution metadata. A filename and archive-entry check of the frozen Windows build found pystray and no LIEF or cabarchive entries. Confirm the native binaries and review the pystray licence before distribution. The inventory includes build tools and cannot establish the final distribution contents.

The project [licence](LICENSE) is included in the Python source archive, wheel and desktop build. Verify each bundled dependency and its required licence text for the actual build before redistribution. Review [marketing icon notices](marketing/assets/NOTICES.txt), [dashboard notices](static/ui/assets/NOTICES.txt), [Inter](marketing/assets/inter-license.txt) and third-party names and marks separately. The site uses a silent recording of synthetic data. The separate launch-film project and soundtrack are outside the software licence and require their own provenance review.
