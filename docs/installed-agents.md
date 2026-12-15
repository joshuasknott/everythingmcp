# One Codex checkout conversation with installed agents

[Run the checkout walkthrough](../scripts/check_conversation.py) with `--installed-agents` to use the installed Antigravity CLI and Claude ACP adapter in the same conversation. Codex uses one MCP connection to a fresh Hitch service. The test closes Hitch’s setup page before asking the question.

> Find reports of checkout failures across my work Gmail and both Outlook inboxes. Match them to issues in my work GitHub. Show me the relevant excerpts before sharing them. Ask Devin to investigate the code and Antigravity to reproduce the bug using my browser tool on the test site. Have Claude compare their findings, then draft a reply from the account that received each report. Let me review the drafts before sending.

## Run on Windows

Start in the repository root with the project Python environment active and trusted installations of Node, Codex CLI and [Antigravity CLI](https://antigravity.google/docs/install/). The setup commands install Python dependencies and Chromium. They also install the [Claude ACP adapter](https://github.com/agentclientprotocol/claude-agent-acp) in a separate temporary npm folder. Review the packages before launching them.

```powershell
python -m pip install -r requirements.txt playwright==1.65.3
python -m playwright install chromium
$probe = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString()))
npm install --prefix $probe.FullName --ignore-scripts --no-audit --no-fund '@agentclientprotocol/claude-agent-acp@0.117.1'
$modules = Join-Path $probe.FullName 'node_modules'
python scripts/check_conversation.py --installed-agents $modules --interactive
```

Use `--codex` and `--agy` followed by native executable paths if needed. The interactive check stops at either prompt unless you type `yes`. Drop `--interactive` to script both confirmations. To run the portable version, use `python scripts/check_conversation.py`. That version works with the same installed Codex CLI and three scripted ACP processes. It needs neither Antigravity nor the Claude ACP package.

## What to check

1. **Read the excerpts.** Codex shows three synthetic inbox reports and a linked issue. Both Outlook accounts and Gmail have a message with the same native ID. Hitch keeps the three identities distinct. Personal Gmail and GitHub are excluded. No delegated work has started. Type `yes` to share those four excerpts.
2. **Review the findings and drafts.** Antigravity uses the one preauthorized browser tool. Chromium submits one saved-card order to the local shop and receives HTTP 409, “Payment session expired”. The Devin fixture returns a simulated code finding. Claude receives both completed findings and returns a comparison and draft. Codex shows the three sending accounts, recipients and draft bodies before any delivery.
3. **Check the receipts.** Type `yes` to run the scripted review in Hitch’s mobile layout. It approves Work Gmail and rejects Work Outlook. The original Codex thread withdraws the University reply and receives all three statuses. Exactly one reply reaches the in-memory delivery fixture.

The [adapter checks](../tests/fixtures/checkout_agents.py) compare the four approved excerpts with the actual Gemini request and a hash returned by the Devin fixture. They check the two task IDs, profile labels, models and exact results in the Claude Messages request. Claude receives no original excerpts or browser access. An agent can issue auxiliary model requests containing parts of its prompt. Consider that when deciding what to share.

## What is real

The test uses the Codex app-server, Hitch, separate ACP subprocesses, an MCP browser server, real Chromium and the owner review interface. The [Antigravity profile](antigravity.md) allows only `mcp(hitch/test_checkout)` among the shared tools. The Claude agent uses the CLI bundled with the Claude Agent SDK. Codex’s own per-call confirmations are scripted for the pending fixture arguments.

The Responses, Gemini and Claude Messages endpoints all run on loopback with dummy credentials and scripted responses. The test exercises the advertised `gemini-4-neon` and `sonnet` selectors. It does not demonstrate live model reasoning, billing, real Devin access, provider sign-in, production inboxes, external checkout or email delivery. Keep credentials out of this test. Each process uses a temporary home but retains its operating system permissions.

Tested on Windows x64 with Python 3.13.15, MCP SDK 1.30.0, Playwright 1.65.3, Codex CLI 0.177.4, Antigravity CLI 1.5.30, Node 22.23.4, Claude ACP 0.117.1 and Claude Agent SDK 0.3.341 with Claude Code 2.1.341. Different versions can change the model selectors or event formats.
