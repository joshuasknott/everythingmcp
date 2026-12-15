# Running Hitch

## Choose the right service

The desktop tray and the CLI run the same broker. Use one at a time on the default port. Closing settings keeps the broker running. **Quit Hitch** or stopping the CLI stops it. Start at login is optional on installed desktops. The [desktop guide](../desktop/README.md) covers the separate desktop database and credential store.

| Address on this computer | Purpose |
| --- | --- |
| [Settings](http://127.0.0.1:8765/) | Accounts and connection health. The `/accounts` alias is preserved. |
| [Activity](http://127.0.0.1:8765/#activity) | Approvals, tasks and metadata-only audit events. |
| [Inbox](http://127.0.0.1:8765/console) | An existing local grant’s view of search, reads and proposed replies. |
| [Preview](http://127.0.0.1:8765/preview) | Fixed, browser-only sample. Changes here never configure the broker. |
| [Health](http://127.0.0.1:8765/healthz) | A successful HTTP 200 means Hitch is responding. Check the individual connection separately. |
| `http://127.0.0.1:8765/mcp` | Authenticated Streamable HTTP endpoint for clients. |

A phone cannot reach a PC by entering that PC’s loopback address on the phone. The responsive checks exercise mobile layouts. Cross-device service requires a separately configured [HTTPS installation](../deploy/README.md). Local agents, client configuration and tool execution are disabled for hosted and team services.

## Keep an existing installation

1. Locate the original database and key. For the CLI, the defaults remain `everythingmcp.sqlite` and `broker.key` in the working directory. `EVERYTHINGMCP_KEY_FILE` remains supported. A new working directory creates an independent installation.
2. Back up with the original version first. Stop other copies before upgrading. Install Hitch and reuse the same paths or desktop profile. Opening the database migrates it to schema 11. The desktop verifies a separate encrypted pre-upgrade snapshot before migration. Follow the [upgrade and recovery procedure](upgrade.md). Never open that migrated file in an old broker.
3. Review **Overview**. Existing account permissions, limits, grant expiry, OAuth client data and saved profiles are retained. A pre-Hitch client has no agent, tool, receipt or withdrawal access added by migration. To use new proposal receipts with an older grant, explicitly issue a new grant and retire the old one.
4. Keep existing `everythingmcp` client entries when they point to the same URL. Adding the endpoint again will leave those entries and their local restrictions alone. A conflicting entry needs manual review. The optional [pre-Hitch source checkpoint](https://github.com/joshuasknott/everythingmcp/tree/pre-hitch) contains no private database or credentials.

For another app on this machine, [give the client a new grant](clients-and-import.md). For another installation, [transfer a selection](transfer-setup.md). A transfer excludes active authorizations and task history.

## CLI backup and restoration

Always use private locations. The following example assumes an existing `live.sqlite` and `live.key` plus separate storage for the recovery key. Use the paths that match your installation.

```powershell
.\.venv\Scripts\hitch.exe --db live.sqlite --key live.key --backup .\backups\before-upgrade --backup-key E:\Hitch\recovery.key
.\.venv\Scripts\hitch.exe --verify-backup .\backups\before-upgrade --backup-key E:\Hitch\recovery.key
.\.venv\Scripts\hitch.exe --db restored.sqlite --key restored.key --restore .\backups\before-upgrade --backup-key E:\Hitch\recovery.key
```

A CLI backup taken without `--backup-key` places the decryption key beside the database. Protect the entire folder. Verification checks file sizes, SHA-256 and decryption. Restore to a new path. `--force` can overwrite an existing destination.

**CLI restore preserves historical grants and any event signing keys.** Keep restored data offline until you have reviewed the grants. Revoke old access and reconnect clients deliberately. A desktop recovery creates a separate copy with grants, pending actions, OAuth sessions and event signing keys invalidated. Neither method can recover a lost key. Keep the original backup if rolling back code.

## Decisions and retention

- Settings keep tokens in page memory and lock on inactivity after 15 minutes. Locking leaves existing app grants active. Access tokens and refresh tokens are independently checked. Password managers, clipboard history, other apps and the OS may retain information outside Hitch.
- **Disconnect** removes that account’s credentials and drafts locally. Empty grants are revoked. Remaining account permissions are preserved. Removing an agent or source removes it from grants and saved profiles. Disconnecting in Hitch does not sign you out at the provider.
- A new default agent or model applies to future requests. Changing sharing permissions clears the grant’s cached tasks and previews. Record any needed results first. **Revoke** stops a single app. **Overview → Revoke all access** ends all app grants and pending consents. A remote action already dispatched can still complete.
- **Activity → Purge expired data** or `hitch --db live.sqlite --key live.key --purge-expired` clears expired records. Some metadata and audit entries remain. The database contains account identities, app names, task labels, timings, source IDs and policy rules. Use protected storage and keep database files, keys, manifests with secrets, and backups out of Git.
- On restart, interrupted runs are never repeated automatically. A fresh attempt requires a new owner decision. If a delivery is marked `uncertain_or_failed`, inspect the provider directly before considering another draft.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Port in use | Find the existing tray instance. Quit it or use `--port` with a different database, key, client endpoint and callback URLs. Only one local service may coordinate a database. |
| Wrong key or failed migration | Stop. Recover the original key and verify the pre-upgrade backup. Do not replace a key attached to existing data. |
| Client receives 401 | Check grant expiry, revocation and the exact URL. Sign in again if the client cannot refresh. Owner tokens cannot authenticate MCP. |
| Missing accounts or tools | Use **App access** to inspect this client’s grant. Refresh its tool list or restart the client after changes. Check account scope, profile, model and agent–tool pairing. |
| One provider fails | Read the per-account status. Use the connection check for that identity only. Reconnect a replacement and review affected grants. A failed account is not evidence of zero matches. |
| Browser tool fails mid-task | Check the exact tool arguments, its approval deadline and the MCP source. A fresh task gets a new session. Verify any prior side effects before retrying. |
| Agent requires sign-in | Use the dedicated profile home and the provider’s own login. Check the reported authentication methods and models before requesting work. Hitch does not approve a provider’s independent native permission request. |
| No tray notification | Use the review URL returned to the app. Unlock locally, open **Activity** and poll the same ID from the original app. Notifications depend on the platform. |
