# Ask another agent from your app

Connect Codex or Claude Code **as an app** to the local Hitch MCP endpoint. Then add the agent you want to ask **as a profile** in Hitch. The two directions have separate permissions. You can keep using Codex for your conversation while a Claude profile reviews one finding, or connect Claude Code and give it a Codex profile instead.

## Set up a profile

For a self-contained local image with no network, host folders, account credentials or shared tools, see [Run an offline ACP agent in Docker](docker-acp.md).

1. In the local, single-owner service open **Agents → Add agent**. Use a label that identifies the login or billing project, such as **Claude · Work**. Labels are supplied by the owner. Hitch cannot verify the user behind every agent login.
2. Choose an installed ACP agent, [model provider or remote A2A agent](providers.md). Set credentials only in the local form or the agent's dedicated login environment. Keep keys out of arguments, labels, model names and conversations.
3. For ACP, optionally choose **Check agent**. Review the command and confirm **Run check** to start a session with no prompt or shared tools. If sign-in is required, choose a supported method, supply any credentials and check again. Choose an advertised model and **Set default**, then **Also allow** for each additional model. Leave both model fields empty to use the agent’s own default. Changing the launch settings clears the suggestions and keeps your choices for review.
4. Choose **Review connection → Add profile** to save. Use **Check connection** on the saved profile. For ACP this starts the program and opens a session. For a model API it checks the provider catalogue. For A2A it reads the public agent card. No generation is requested. A successful check cannot establish billing readiness, deployment access or permission to use a particular tool.
5. In **App access**, share the profile with one app and select whether each request needs review. Give it only the tools it needs. To share a tool with an agent, enable that app–agent pairing too. Save a default profile and model if useful. Existing grants gain nothing automatically.
6. Close the settings window and leave the service running. Ask your app to list its Hitch connections, choose the profile and return the answer in your current conversation.

Use a separate profile for each identity. Apps can choose any model allowed by a shared profile. For tighter limits create another profile with fewer choices. When rotating credentials, create and check a replacement, share it with the intended apps, then remove the old connection. A new connection has its own ID.

## Local ACP agents

Hitch speaks [Agent Client Protocol v1](https://agentclientprotocol.com/protocol/v1/overview) over stdio. Enter the absolute path to an installed executable. Put each argument on a separate line without shell quotes. On Windows use an `.exe` or `.com`. For an npm adapter, choose `node.exe` and enter the absolute path to the package's `dist/index.js` as its first argument.

| Agent | Program and arguments | Login and selection |
| --- | --- | --- |
| [Codex](https://github.com/agentclientprotocol/codex-acp) | `codex-acp` from `@agentclientprotocol/codex-acp` | Use a dedicated `CODEX_HOME` with its own login. For an API profile, set `CODEX_API_KEY` and use the [`api-key` authentication method](https://github.com/agentclientprotocol/codex-acp/blob/main/docs/authentication.md). |
| [Claude Code](https://github.com/agentclientprotocol/claude-agent-acp) | `claude-agent-acp` from `@agentclientprotocol/claude-agent-acp` | Use a dedicated `CLAUDE_CONFIG_DIR` or an `ANTHROPIC_API_KEY` for this profile. |
| [Antigravity](https://antigravity.google/docs/ide/extensions/acp/) | `agy acp --process-per-session --disable-telemetry` | Complete a separate login. For [Gemini API access](https://antigravity.google/docs/install/), set `{"modelProvider":"gemini"}` in the profile home’s `.gemini/antigravity-cli/settings.json`, supply `GEMINI_API_KEY` and choose `gemini-api-key`. See the [browser and approvals example](antigravity.md). |
| [Devin CLI](https://docs.devin.ai/cli/acp/zed) | `devin acp --process-model in-process` | Use the CLI's [login and configuration](https://docs.devin.ai/cli/reference/commands) in a dedicated profile. The current preset runs the CLI in its own process. It does not set up a Devin Cloud API service. |

**Working folder** gives the agent its starting directory. **Profile home** supplies home and configuration paths. Each defaults to a temporary directory. Only selected system variables and the profile's own variables are passed through. Use explicit absolute paths for app-specific configuration directories. A home directory is **not a security sandbox**. Programs still run as your OS user and may read other files, project settings, plugins and operating system credentials. For example, [Antigravity can sign in from the OS keyring](https://antigravity.google/docs/install/?tab=cli). Use separate OS accounts or isolated environments when those boundaries matter. Never point a delegated agent at an existing unrestricted Hitch client configuration.

Leave both model fields blank to use only the agent's default. To pin a choice, enter its exact advertised ID. Hitch checks the model against the agent's [session options](https://agentclientprotocol.com/protocol/v1/session-config-options) before the prompt. Older agents that return `models.availableModels` may implement `session/set_model`. Unsupported selections fail without a model fallback. If no selector is reported, the model is unknown. Selectors such as `sonnet` may resolve to different model versions. Agents may also issue auxiliary requests using different models.

Hitch passes the chosen tools as one temporary MCP server named `hitch`. ACP stays on stdio. An agent advertising MCP HTTP receives a task-scoped local HTTP endpoint. Other agents use the [stdio bridge](tools.md#share-with-two-agents). Each call is checked against the task's current permissions. The agent can still apply its own restrictions. Hitch declines extra ACP permission requests and provides no ACP filesystem or terminal operations. For example, a trusted isolated Claude Code profile can authorize just `mcp__hitch__check_checkout` under its [permission rules](https://code.claude.com/docs/en/permissions). Review the exact tool and its inputs before doing so. Keep Hitch's own review requirement for sensitive actions. A reported tool call can fail. Check the completed child task and its result before relying on it.

## Local models

For text generation on this computer, run a trusted [llama.cpp server](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md) with your own compatible model. Keep the server running. The following example assumes you have a local GGUF instruction model and a private text file containing a dedicated server key. Replace both paths. A short alias avoids exposing a model file path.

```sh
llama-server --model /path/to/model.gguf --alias reviewer --host 127.0.0.1 --port 8080 --offline --no-webui --api-key-file /path/to/local-key.txt
```

1. Choose **Agents → Add agent → Local model**. Enter a label, the server port and the local key. Do not reuse a Hitch credential or a cloud API key.
2. Select **Check models**. Review the exact address. The check reads `GET /v1/models` without a prompt. Select **reviewer → Set default**. Use **Also allow** to share any other suitable IDs. Choose an output limit and review the private profile before saving.
3. Share it with one app. Ask that app to send the local reviewer a completed tool result using `from_tasks`. To inspect the entire prompt before release, require **Ask every time**. Poll the same task after approval.

Only HTTP on `127.0.0.1` and ports 1024–65535 is accepted for this profile. The server must list the model, accept one non-streaming `POST /v1/chat/completions` with `max_tokens` and return a complete assistant text answer with the selected model ID. IDs start with a letter or digit and use ASCII letters, digits, periods, hyphens, underscores or colons. Hitch checks the ID again on each request. A different model, truncated answer or tool call fails the task. There is no automatic cloud fallback.

Verify the program listening on that port before trusting it with a prompt or bearer key. A local service can log or forward data. Your host app can still use its own cloud model. Hitch neither downloads weights nor starts a model server when you save a profile.

The opt-in [inference check](../scripts/check_local_model.py) starts its own temporary server and Chromium shop. It uses a fresh local key, approves a comparison of the two checkout results and checks the answer returned through MCP. Use `python scripts/check_local_model.py --binary /path/to/llama-server --model /path/to/model.gguf --codex` with the dependencies from the [test guide](../README.md#repeat-the-checks). Omit `--codex` to use the Python MCP SDK. The [isolated Linux workflow](../.github/workflows/local-model.yml) pins the server and [Qwen2.5 0.5B Instruct](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF) by SHA-256. The model and runtime are separate downloads.

## Direct model APIs

See [model providers and remote agents](providers.md) for Gemini, Grok, DeepSeek, regional cloud providers, local servers, other OpenAI-compatible APIs and A2A.

Use [Usage and limits](budgets.md) to set monthly task caps, enter token rates, share an estimated budget across API profiles, review usage and opt into task routing.

| Profile | Selection and request |
| --- | --- |
| OpenAI Responses | Choose an exact [text model](https://developers.openai.com/api/docs/models). Hitch [checks access](https://developers.openai.com/api/reference/resources/models/methods/retrieve) and sends one [Responses request](https://developers.openai.com/api/reference/resources/responses/methods/create/) with `store=false` and an output token limit. [API billing](https://developers.openai.com/api/docs/quickstart) is separate from a ChatGPT subscription. |
| Claude Messages | Use a [Developer API key scoped to one workspace](https://platform.claude.com/docs/en/api/overview#authentication). Organization-wide keys require a separate workspace header that Hitch does not send. Hitch [checks model access](https://platform.claude.com/docs/en/api/models/retrieve) and sends one [Messages request](https://platform.claude.com/docs/en/api/messages/create) with `max_tokens`. |

Each API profile needs a dedicated API key, default model and optional allowlist. These profiles return text and reported token counts. They cannot use delegated MCP tools. Hitch sends no Codex configuration to either API. Timeouts range from 1 to 3,600 seconds, with 180 seconds by default. The default API output limit is 2,048 tokens. **Set spending limits with the provider.** Also configure local [usage and cost limits](budgets.md) before sharing a profile. Timeouts and token limits do not cap total costs. ACP has no general spending cap. Cancelling stops local work where possible. An upstream request may already be running and can still be billed.

## A handoff in one conversation

Ask the connected app to use `discover`. Before sharing account material, call `preview_share` on exact account and item IDs. Show the user the excerpts and pass only the approved `share_id` to `start_agent`. For a trusted owner check, set `review` to `true` or require review in the grant. A preview alone cannot verify what the user saw in another app.

Start one task per agent to compare answers. Use `task_status` with its task ID for progress, the selected profile, model, delegated calls and result text. If a request is waiting, open its approval URL, review the exact request and poll the same task. The originating client can `cancel_task` or reconnect and use `list_tasks`. To follow up, include only the chosen completed IDs in `from_tasks`. This starts a fresh turn and transmits those results. It does not forward an entire session history. Check for external side effects before explicitly requesting a retry.

## Reproduce the checks

From the repository root run `python -m unittest discover -s tests -p "test_agent_*.py" -v`. The tests use isolated ACP processes, a local MCP server and simulated API responses.

The optional [real-adapter check](../tests/fixtures/agent_vendor_check.py) uses the official Python MCP client, temporary profiles, two installed ACP adapters and scripted **loopback** model gateways. It checks Codex's discovery of a shared tool, a handoff to Claude Code and Claude Code's call to a synthetic checkout tool. Only the named checkout tool has a Claude approval rule in the temporary profile. No personal login, real inference or remote checkout is required.

On Windows with Node 22 and the project dependencies installed, run these PowerShell commands in the repository root. They install the two adapters into a new temporary folder. Review the packages before running them.

```powershell
$probe = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString()))
npm install --prefix $probe.FullName --ignore-scripts --no-audit --no-fund '@agentclientprotocol/codex-acp@2.15.0' '@agentclientprotocol/claude-agent-acp@0.117.1'
$modules = Join-Path $probe.FullName 'node_modules'
$codex = Get-ChildItem -Path "$modules/@openai" -Filter codex.exe -Recurse | Select-Object -First 1
$claude = Get-ChildItem -Path "$modules/@anthropic-ai" -Filter claude.exe -Recurse | Select-Object -First 1
.\.venv\Scripts\python.exe tests/fixtures/agent_vendor_check.py --node-modules $modules --codex $codex.FullName --claude $claude.FullName
```

The check was exercised with the adapters above, Codex CLI 0.177.4 and Claude Agent SDK 0.3.341. Changes to the bundled CLIs or their wire formats can affect this fixture. Live billing, cloud logins, real model decisions and vendor-specific tool approvals still need separate verification.
