# Codex asks Claude Code, then Claude Code asks Codex

[Run the reciprocal check](../scripts/check_cross_apps.py) to watch two installed clients delegate through a single disposable Hitch service. The check uses real CLI and ACP processes, MCP requests and a headless Chromium browser. Four local model fixtures choose the calls and write the replies. The inboxes, GitHub issues, purchases and approvals are synthetic.

## What you should see

1. The installed Codex app-server opens one conversation, discovers two work accounts and a Claude Code profile, and asks Claude Code to try a saved card. Claude's ACP process calls the shared `test_checkout` browser tool. Codex receives HTTP 409 and “Payment session expired”.
2. The installed Claude Code client gets a different grant. Its account list and prior task list are empty. It asks the Codex ACP process to try a new card on the same test site. The original browser registration returns HTTP 201 and “Order placed”.
3. The test owner revokes the Claude Code grant. A direct probe with its old token returns HTTP 401. Another launch of Claude Code with the same temporary client settings reports no Hitch tools.
4. The first Codex thread rediscovers both work accounts and reads its original result. Exactly two test orders have reached the shop.

The two clients generate separate random case references. Each reference has to reach the other agent and return with the correct browser result. Each client's tool events must also match the arguments and results at its own model endpoint.

## Run on Windows

Use a trusted installation of Node, the Codex CLI and the Claude Code CLI. Start in the repository root with the project Python environment active. These setup commands download Chromium and the adapters. The adapters are installed in a new temporary directory. Review the packages before running them.

```powershell
python -m pip install -r requirements.txt playwright==1.65.3
python -m playwright install chromium
$probe = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString()))
npm install --prefix $probe.FullName --ignore-scripts --no-audit --no-fund '@agentclientprotocol/codex-acp@2.15.0' '@agentclientprotocol/claude-agent-acp@0.117.1'
$modules = Join-Path $probe.FullName 'node_modules'
python scripts/check_cross_apps.py --node-modules $modules
```

To rerun, use the final command with the same `$modules` value. Use `--codex` or `--claude` for explicit installed executable paths. On Windows, point these at the native `.exe` files. `--claude-agent` takes the separate executable bundled with the Claude Agent SDK. The script prints versions at startup. Verify those if a package update changes the event format.

| Tested component | Version |
| --- | --- |
| Python on Windows x64 | 3.13.15 |
| Python MCP SDK / Playwright | 1.30.0 / 1.65.3 |
| Node | 22.23.4 |
| Codex CLI as app and delegated agent | 0.177.4 |
| Claude Code CLI as app | 2.1.346 |
| [Codex ACP](https://github.com/agentclientprotocol/codex-acp) | 2.15.0 |
| [Claude ACP](https://github.com/agentclientprotocol/claude-agent-acp) | 0.117.1 |
| Claude Agent SDK / bundled CLI | 0.3.341 / 2.1.341 |

## Boundaries

The test creates fresh homes, credentials and a temporary database. Hitch encrypts the stored credentials and task content. Both model protocols point to loopback.

The simulated operator answers [Codex app-server](https://developers.openai.com/codex/app-server/) approval requests only for the exact scheduled MCP calls, once each. The [Claude Code client](https://code.claude.com/docs/en/cli-reference) runs with an explicit MCP configuration, five preapproved Hitch tools and [`dontAsk`](https://code.claude.com/docs/en/permissions) for anything requiring additional permission. The Claude ACP profile allows the exact checkout tool. The [scripted local reviewer](../tests/fixtures/cross_apps_models.py) for the Codex ACP profile accepts only the one pending new-card checkout on the disposable fixture.

The selectors `sonnet` and `gpt-6-luna` identify the tested protocol paths. No commercial model generates the answers. This check does not verify live model planning, paid accounts, real provider approvals or remote purchases. A temporary home also leaves each program running with the operating system permissions of its user. See the [agent setup guide](agents.md) before connecting live profiles.
