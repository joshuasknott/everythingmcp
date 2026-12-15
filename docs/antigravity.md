# Ask Antigravity to reproduce a checkout failure

[Run this check](../scripts/check_agy_agent.py) to see an installed Antigravity CLI use a browser through Hitch. With `--codex`, one real Codex app-server thread requests the work, receives the owner review link, then returns the result after approval.

> Ask Antigravity to reproduce a saved-card checkout failure on the test store.

Hitch gives this client a single Antigravity profile and one browser tool, `test_checkout`. It has no accounts. The first answer includes a link to the pending browser action in Hitch. A simulated owner checks the grant, parent task, tool, exact `saved_card` argument and absence of checkout requests before approving once.

> I approved the browser check. What did Antigravity find?

The browser opens the disposable shop, selects a saved card and places one test order. The same client receives “Antigravity (gemini-4-neon) used test_checkout. Chromium received HTTP 409. Payment session expired.” The test checks the browser result as it reaches the agent’s model endpoint, the agent’s completed task and the client. Both model endpoints use [scripted local responses](../tests/fixtures/agy_gemini.py).

## Run on Windows

Use a trusted [Antigravity CLI installation](https://antigravity.google/docs/install/) and an active Python environment in the repository root. The setup commands download the dependencies and Chromium. Only the final check requires an installed Codex CLI.

```powershell
python -m pip install -r requirements.txt playwright==1.65.3
python -m playwright install chromium
python scripts/check_agy_agent.py --probe-only
python scripts/check_agy_agent.py --native-denial
python scripts/check_agy_agent.py
python scripts/check_agy_agent.py --codex
```

Pass `--agy` or `--codex` followed by a native executable path if needed. The script also checks `%LOCALAPPDATA%\agy\bin\agy.exe`. It uses temporary homes, a fresh database, a loopback test store and generated dummy credentials. Leave personal settings and credentials out of this check.

| Check | Expected evidence |
| --- | --- |
| `--probe-only` | A new ACP session lists authentication methods and model selectors before any generation. |
| `--native-denial` | Antigravity asks for extra permission. Hitch declines, records the refusal and starts no browser task. |
| No flags | The Python MCP client gets the approval link and verified result through its original connection. |
| `--codex` | Two turns in the same Codex thread. The CLI's MCP tool events and results match its local model requests. |

Tested on Windows x64 with Antigravity CLI 1.5.30, Codex CLI 0.177.4, Python 3.13.15, MCP SDK 1.30.0 and Playwright 1.65.3. The CLI advertised three authentication methods and eight model selectors. It reported `gemini-3.1-pro` as its default. Hitch selected `gemini-4-neon` and the local endpoint verified that selector on each main tool-capable request. The CLI also made auxiliary requests using another model. An installed version with a different selector or event format may require a fixture update.

## How the permissions work

The script invokes [Antigravity ACP](https://antigravity.google/docs/ide/extensions/acp/) with `agy acp --process-per-session --disable-telemetry`. It selects `gemini-api-key` and writes `"modelProvider": "gemini"` to the temporary profile's `.gemini/antigravity-cli/settings.json`. It supplies an intentionally invalid `GEMINI_API_KEY` and sets `GOOGLE_GEMINI_BASE_URL` to the [local Gemini gateway](https://antigravity.google/docs/install/). The check needs no Google account session.

For the positive checks, that same temporary file contains a single [native permission rule](https://antigravity.google/docs/permissions/?tab=cli) for `mcp(hitch/test_checkout)`. This permits the CLI to request that named tool. Hitch still requires a separate owner decision on the actual arguments. The negative check omits this rule. The Codex fixture accepts only the exact pending synthetic MCP calls, once each.

The CLIs, ACP and MCP transports, browser and local HTTP responses are real. Model planning, account authentication, approvals and purchases are simulated. This check cannot establish live model availability, costs, account isolation across OS logins or remote site behavior. Temporary homes leave programs running with the permissions of the current operating system user. Review the [agent setup guide](agents.md) before connecting a live profile.
