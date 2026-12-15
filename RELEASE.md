# Hitch 3.0.0

**Development build for local use.** Hitch keeps one MCP endpoint running for the app you choose. Connections, model choices, approvals and results belong to the local service. Your existing app remains the place where you ask questions and get answers.

[Start here](desktop/START-HERE.md) · [Download builds](https://github.com/joshuasknott/everythingmcp/actions/workflows/desktop.yml) · [Verification record](TEST-RESULTS.md) · [Original checkpoint](https://github.com/joshuasknott/everythingmcp/tree/pre-hitch)

## New in 3.0

Start with [**Add connection**](docs/connection-library.md) to find an integration, paste a URL or configuration, or inspect a local file. A fresh connection stays private. Set up another [client](docs/clients-and-import.md) without repeating the provider sign-ins.

- [Accounts](CONNECTORS.md) include separate OAuth applications, additional Google and Microsoft readers, scoped files and databases, research and university services, project tools, IMAP, reviewed SMTP replies, CalDAV and CardDAV. Combine them with [read-only tools](docs/tool-mappings.md) or a [signed local event inbox](docs/events.md).
- [Agents](docs/agents.md) can use additional [model providers and remote A2A agents](docs/providers.md). ACP processes advertising HTTP support receive a task-specific loopback MCP connection for selected tools. Other ACP processes still require the stdio bridge. Review [usage limits](docs/budgets.md) per profile.
- [Tools](docs/tools.md) include opt-in MCP resources and prompts, [local skills and desktop extensions](docs/extensions.md), [public registry discovery](docs/directories.md), imported OpenAPI operations, a [visual API builder](docs/api-builder.md) and individually reviewed outgoing webhooks.
- [Transfer setup](docs/transfer-setup.md) moves selected settings in an encrypted file. Desktop migration takes a separate verified snapshot. Desktop recovery disables old event senders as well as app grants.

Read the [upgrade guide](docs/upgrade.md) before opening an existing database. Signing, live provider acceptance and service-specific prerequisites are separate from package verification.

## Windows fix in 2.1.1

A browser closing a connection during shutdown could delay Quit and keep the database locked. The Windows HTTP listener now uses a selector. A regression test checks that the same profile and port can reopen after a reset. Agent and tool subprocesses retain their own event loops.

## New in 2.1

- Connect an installed Codex client, review the account scope and check detected ACP adapters. Reuse GitHub CLI for read-only access to one repository. Renew a read-only Gmail login under **Accounts → Reconnect**.
- Keep an MCP request open during a short approval wait or resume by task ID. Set optional monthly limits and named routes for agent work. Review the selected model and proposed handoff before dispatch.
- Authorize compatible upstream MCP tools with OAuth. Use separate local work folders for native agents. Live native programs retain the permissions of the operating system user.
- Check signed releases with the [publisher guide](docs/signed-releases.md). These development builds remain unsigned and have no automatic feed.

## What changed

| Area | What you can do |
| --- | --- |
| Accounts | Keep multiple identities on each connector. Narrow a search, inspect per-account failures, follow source links and submit a reply or comment against the exact original item. |
| Agents | Share independent ACP profiles, local models or hosted APIs. Choose defaults and allowed models, compare answers and pass selected findings to another task. |
| Tools | Register Streamable HTTP and stdio MCP servers, explicit local commands or JSON manifests. Allow individual tools by app and agent. Preserve a browser session within a delegated task. |
| Background service | Close settings, follow progress in the original client, cancel a task, check a receipt and recover from an interrupted run. The tray can start at login and notify you of a waiting review. |
| Permissions | Inspect the proposed prompt, handoff, tool arguments or exact draft. A change to a default agent or model applies only to future requests. A change of sharing permissions retires affected grant history. |
| Setup | Configure a supported local client after confirming the destination. Reuse the existing name and endpoint, including disabled and custom-named entries. Test ACP model and sign-in options before saving. |

## Upgrade from EverythingMCP

The [pre-Hitch commit](https://github.com/joshuasknott/everythingmcp/commit/d3951d3b0857d23a85da60852bcf80900e2241dc) is tagged `pre-hitch`. It preserves the previous project files. Your private database, keys and account credentials are separate.

1. Make a verified private backup with your previous version, including the original key. Quit the old service. Follow the [desktop guide](desktop/README.md) or [CLI guide](docs/operations.md).
2. Reuse your original paths. The repository, Python distribution, `everythingmcp` command, existing `EMCP_*` configuration, desktop data paths and credential names remain supported. Windows keeps the MSI upgrade identity and login shortcut target. macOS keeps its bundle identifier.
3. Opening a legacy database migrates it to schema 11. Hitch verifies the key before encrypting existing pending drafts and destinations. Earlier account grants keep their scope. They gain no automatic agent, tool, receipt or withdrawal capabilities. Explicitly share profiles or issue a new scoped grant when needed.
4. Check the app, identities and grant restrictions before allowing an action. Read-only account mode leaves existing write choices intact. It blocks dispatch until an explicitly write-enabled session. Shared tools and agents have independent privileges.
5. To roll back, quit Hitch and restore the pre-upgrade database **and its matching key** with the original version. Do not open a migrated database with the previous program. Review historical credentials, grants and pending actions before reconnecting.

## Build evidence and limits

Manually dispatched [packaging checks](.github/workflows/desktop.yml) produce a per-user Windows MSI, a macOS disk image and the Python source archive and wheel. The artifacts include a startup guide, the full source revision and hashes. The desktop apps include a copy of the project licence and third-party notices. They expire after 30 days. Rebuild instructions are in [desktop/README.md](desktop/README.md). Test the source distribution and wheel with `python -m build` and the installed executable with `python scripts/check_package.py PATH_TO_HITCH`.

Packages are unsigned development artifacts. A checksum verifies integrity against the recorded bytes. Confirm the source and trust policy before running an installer. There is no production signing key or update feed in the default build. The broker runs locally. Optional HTTPS and team deployments have [separate account-only limits](deploy/README.md).

[Windows upgrade checks](scripts/check_windows_upgrade.py) exercise fresh per-user installations of the original 1.2.0 source build and Hitch 2.1.1 on separate Windows runners. The checks cover in-place upgrade, both startup executables, the original scoped MCP client, the pre-upgrade snapshot and uninstall. The [Mac disk image check](scripts/verify_dmg.py) opens a read-only image and tests an application copied from it. These checks run on disposable runners. They use synthetic credentials, temporary settings and no personal accounts.

## Before wider distribution

- Exercise existing user profiles, reboot, actual login startup, restore and macOS replacement on representative hardware. Check tray notifications, platform permission prompts and accessibility with physical devices. Verify signing, notarization and signed update delivery separately.
- Use dedicated test accounts for [connector acceptance](CONNECTORS.md#run-live-acceptance-checks). Confirm consent, refresh, account isolation, provider-specific read results and revoked access. Give live writes separate authorization and verify destination handling with controlled recipients.
- Verify live models and account selection only with approved provider credentials, spending limits and suitable test data. Review every agent’s native tools, filesystem access and login environment. Verify each target client with its own grant. Exercise the provider’s response to retries and cancellation before relying on either for remote work.
- Arrange independent review of permissions, concurrent revocation, OAuth and credential handling, local process isolation, retention, backup and recovery. Review remote hosting separately. The [automated checks](TEST-RESULTS.md) establish the behavior of the tested scenarios only.

## Notices

The [MIT licence](LICENSE) covers original software and documentation. The desktop build collects available package and runtime notices in `THIRD-PARTY-NOTICES.txt`. Use `python scripts/license_inventory.py desktop/dist/notices-3.0.0` in a fresh desktop build environment to collect installed Python metadata, licence files and hashes. Review the actual frozen payload and native runtimes separately. Check [website assets](marketing/assets/NOTICES.txt), [interface assets](static/ui/assets/NOTICES.txt), [Inter](marketing/assets/inter-license.txt) and third-party marks before redistribution. The [earlier film and soundtrack](video/README.md) remain separate from the Hitch software and the new captioned walkthrough.
