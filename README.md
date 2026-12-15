# Hitch

**A universal adapter for your work. You choose where you work.**

Connect an app to one local MCP endpoint. Ask Codex to find reports across three inboxes, send approved excerpts to a second agent, run a shared browser tool and bring the findings back to the same conversation. Give Claude Code or an editor a different view of the same setup.

Hitch runs in the background. Open its small management window to connect accounts, register agents and tools, review permissions or diagnose a failure. Close it afterwards. The existing Unified inbox is still available for inspecting a grant.

[Try Hitch](https://withhitch.vercel.app/) · [Setup guide](https://withhitch.vercel.app/docs/) · [Find a connection](docs/connection-library.md) · [Watch the 45-second walkthrough](marketing/assets/demo.mp4) · [Get a desktop build](https://github.com/joshuasknott/everythingmcp/actions/workflows/desktop.yml) · [Verification report](TEST-RESULTS.md)

## Try it safely

Use an unsigned build from a successful **Desktop packaging checks** run, or install from source below. The [desktop guide](desktop/README.md) covers Windows, macOS, starting at login and upgrades. **Upgrading from Hitch or EverythingMCP?** Back up the database and key before opening it with [Hitch 3](docs/upgrade.md). The [pre-Hitch tag](https://github.com/joshuasknott/everythingmcp/tree/pre-hitch) preserves the original code.

From the repository root on Windows, use Python 3.12 or 3.13.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\hitch.exe --demo
```

On macOS or Linux, use the CLI.

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/hitch --demo
```

Choose a strong owner token of at least 24 characters at the private prompt. Keep this terminal running. Open [Hitch settings](http://127.0.0.1:8765/) and unlock with that token. The desktop version generates its own token each launch. Use **Copy owner token** in the tray. **Never give the owner token to a client or agent.**

The CLI demo uses `everythingmcp-demo.sqlite` and `broker-demo.key`. The desktop demo is temporary. Both use fictional data and disable external connections. A separate AI app may still transmit your conversation to its own provider.

## One conversation in Codex

1. In **Agents**, choose **Set up checkout demo** and **Add demo connections**. The new connections start private.
2. Select **Connect app** and review the local endpoint before adding it. Alternatively, run the two commands below. Skip the first if the endpoint is already configured. Use the existing server name, including `everythingmcp` on older setups.
3. In the browser, check the requesting app, resource and return address. Unlock and select **Work · Support** (Gmail), **Work · Operations** and **University · Store** (Outlook), and **Work · Engineering** (GitHub). Grant search, read and reply proposals. Leave the personal identities unchecked.
4. Share the three sample agents and the `test_checkout` tool. In **App access**, edit the app’s sharing. Give Antigravity access to that tool. Choose **Allow** for these sample connections to run without separate Hitch reviews. Pick Claude and `sample` as the defaults. The app may still ask for its own approvals.
5. Refresh the app’s MCP connection if necessary. Close the Hitch window, leave the service running and ask the following in Codex.

```sh
codex mcp add hitch --url http://127.0.0.1:8765/mcp
codex mcp login hitch --oauth-client-registration dcr
```

> Find reports of checkout failures across my work Gmail and both Outlook inboxes. Match them to issues in my work GitHub. Show me the relevant excerpts before sharing them. Ask Devin to investigate the code and Antigravity to reproduce the bug using my browser tool on the test site. Have Claude compare their findings, then draft a reply from the account that received each report. Let me review the drafts before sending.

Expect three reports linked to `shop/web#418`. Inspect the excerpts, then confirm which may be shared. Ask for progress, cancel one task or pass completed findings to another profile. Each draft must identify the receiving account. Review it in **Activity** and ask the original client for its receipt. Demo delivery is simulated.

For a repeatable version with a **real Codex client, a scripted local model, separate ACP processes and a real Chromium checkout** on a disposable site, run the [conversation check](#repeat-the-checks). It uses temporary app settings and asks at both review points.

## Connect another app

Use `http://127.0.0.1:8765/mcp` in an app that supports Streamable HTTP. [Connect app](docs/clients-and-import.md) covers Codex CLI and desktop, Claude Code, Cursor, Antigravity, Devin CLI, VS Code and more. It shows the setup method and any changes for the chosen client. It preserves existing entries, including disabled connections, and leaves conflicts for manual review. Authorize each client separately. OAuth starts selected agent and tool connections on **Ask every time**. Choose the permitted agent–tool combinations explicitly in **App access**.

For a local client that accepts a bearer credential, create a **New local grant** and store its one-time token in that client’s private credential settings. Never put it in shared project files. A second client with only the browser tool sees no accounts, agents or first-client task history. Revoke it without changing the first client.

On a live local installation, [**Add connection**](docs/connection-library.md) accepts a name, a server address, a supported app configuration, an OpenAPI description or a path. The [public directory](https://withhitch.vercel.app/docs/#library) separates clients, accounts, agents, tools and setup recipes. A listing tells you how to try a connection. See [what was tested](TEST-RESULTS.md) before depending on a provider.

| Connect once | Decide what each app can do |
| --- | --- |
| [Accounts](CONNECTORS.md) | Choose among 60 account options, including [office services](docs/office-accounts.md), [mail, files, databases and university sources](docs/account-sources.md). Add multiple identities. Results carry the account and native item ID. [Event inboxes](docs/events.md) and [tool mappings](docs/tool-mappings.md) are separate account options. |
| [Agents and models](docs/agents.md) | Register Codex, Claude Code, Antigravity, Devin CLI or another ACP v1 program. Send text to [local and hosted models or remote A2A agents](docs/providers.md). Set [spending and usage limits](docs/budgets.md). Choose an allowed model, a per-app default or several independent tasks. |
| [Tools and plugins](docs/tools.md) | Review an MCP server and optional [resources and prompts](docs/mcp-content.md), a fixed command, [API or webhook](docs/api-builder.md), plugin, [skill or desktop extension](docs/extensions.md). Check [public registries](docs/directories.md) and grant individual tools to apps and compatible agents. |

Hitch delegates through tools. The host app still controls its own model selector, conversation and approval prompts. A handoff starts a fresh task with the selected prior results. Agent logins, supported models and native tools depend on the installed provider. A program running on your computer can have permissions beyond Hitch. Use only trusted software and separate profiles. See [Codex asking Antigravity to reproduce a checkout failure](docs/antigravity.md) for a browser example with independent approvals.

## Live provider setup

Stop the demo. Start `hitch` from a private directory, or choose explicit paths with `hitch --db live.sqlite --key live.key`. The CLI accepts `HITCH_OWNER_TOKEN` or the previous `EMCP_OWNER_TOKEN` through the process environment. Avoid putting secrets in command history.

In **Add connection**, choose a service and label each identity. For OAuth accounts, choose [**Add a sign-in application**](docs/office-accounts.md) to bind that connection to its own Google, Microsoft or GitHub client. An installation-wide default can still come from the tray or environment variables below. The added office services are available in local live mode. Register each exact callback that you need. For example, Gmail uses `http://127.0.0.1:8765/oauth/callback/gmail`. The connection form shows the full URI for your installation.

| Provider | Application settings | Callback suffixes |
| --- | --- | --- |
| Google | `EMCP_GOOGLE_CLIENT_ID` and `EMCP_GOOGLE_CLIENT_SECRET` | `gmail`, `gdrive`, `gcalendar`, `gdocs`, `gsheets`, `gslides`, `gcontacts`, `gtasks`, `gmeet`, `gchat`, `youtube` |
| Microsoft | `EMCP_MICROSOFT_CLIENT_ID` and `EMCP_MICROSOFT_CLIENT_SECRET` | `outlook`, `onedrive`, `teams`, `mscalendar`, `sharepoint`, `word`, `excel`, `powerpoint`, `onenote`, `mstodo` |
| GitHub | `EMCP_GITHUB_CLIENT_ID` and `EMCP_GITHUB_CLIENT_SECRET` | `github` |

Review the [connector-specific limits and setup](CONNECTORS.md). Use a separate login for each identity. An app receives the authorized data, never the upstream credential from Hitch. Provider sign-in, administrative consent and billing remain separate.

**Account writes start disabled.** Use `--enable-live-writes` only for a session where you intend to review replies or comments. The account must have write consent, the app must have the right permission and the owner must approve each exact draft. Hitch rechecks the destination. It does not offer arbitrary new-recipient mail. The read-only setting applies to account connectors. An allowed agent or tool can still cost money, transmit information or make changes under its own credentials.

## Privacy and recovery

Hitch listens on loopback by default. App grants are independent. New connections are private, pre-Hitch grants keep their original permissions and a replacement connection gets a new ID. Require **Ask every time** for trusted review of the exact prompt or tool arguments. An excerpt preview by itself cannot verify what another app showed its user. Revocation blocks new calls. Work already sent to an external service may still finish.

Hitch encrypts credentials, draft contents, reviewed destinations, agent and tool settings, task inputs, progress and results. The working SQLite file still contains private metadata including account identifiers, labels and grant rules. Keep it and the key private. See [backup, recovery and troubleshooting](docs/operations.md), [the MCP interface](docs/protocol.md) and [the optional team service](deploy/README.md). Agent and tool execution is limited to single-owner loopback installations.

Use [Transfer setup](docs/transfer-setup.md) to move selected settings to another installation. It excludes app grants and task history. Keep a separate verified backup for disaster recovery.

## Repeat the checks

From this checkout, use the same Python environment as the install. On Windows you can replace `python` with `.\.venv\Scripts\python.exe`.

```sh
python -m pip install playwright
python -m playwright install chromium
python -m tests_ci
python scripts/check_hitch.py
python scripts/check_hitch.py --codex
python scripts/check_conversation.py --interactive
```

The first workflow uses the official Python MCP client. The last two require a compatible installed Codex CLI. The interactive run uses a scripted Responses gateway. It exercises the transport and review sequence without testing autonomous model planning.

- [Run the same conversation with Antigravity and Claude ACP](docs/installed-agents.md). The local model gateways and Devin are scripted.
- [Ask Claude Code from Codex and Codex from Claude Code](docs/cross-apps.md) through one Hitch installation.
- [Run a local language model](docs/agents.md#local-models) on two actual browser results.
- Run `python scripts/check_public.py --codex` to query the public GitHub API and Microsoft Learn MCP server with fixed read-only requests.
- Run `python scripts/check_public_api.py --codex` to import the [OpenAPI example](examples/hitch-repository.yaml), review one anonymous GitHub read and get its result through Codex.
- For separate opt-in public checks, run `python -m scripts.check_public_catalogues --all`, `python -m scripts.check_research_accounts` and `python -m scripts.check_preset_metadata`. These contact public services. The last check reads OAuth discovery data only.

See the [evidence and remaining checks](TEST-RESULTS.md).

## Project and licence

The repository, Python package, compatible `everythingmcp` command and existing installation paths keep their original names. [Release notes](RELEASE.md) cover packaging, compatibility and distribution limits.

The [MIT licence](LICENSE) covers the project’s original software and documentation. Preserve third-party terms for [interface assets](static/ui/assets/NOTICES.txt), [website assets](marketing/assets/NOTICES.txt) and [Inter](marketing/assets/inter-license.txt). The earlier [launch film](video/README.md) and its soundtrack are separate.
