# Using Hitch from an MCP client

Connect to `http://127.0.0.1:8765/mcp` over Streamable HTTP. Use a separate grant for every app. Keep the service running when the window is closed. The [Python SDK client](../tests/checkout_lab.py) and [complete example](../scripts/check_hitch.py) show initialization, calls, long polling, error handling, review and recovery.

## Discovery and authorization

Hitch supports the stateless discovery and tools subset for `2026-07-28`, plus `initialize` for `2025-11-25`, `2025-06-18` and `2025-03-26`. Requests use JSON-RPC over POST. The response is JSON. Tool results are JSON serialized inside the first text block. Check `isError` before parsing it. The endpoint exposes tools. There are no subscriptions, server-initiated streams or prompts. A client must poll for a final answer. This is especially important when an approval interrupts the conversation.

The first unauthenticated request returns a challenge. The resource metadata is at `/.well-known/oauth-protected-resource/mcp` and the authorization server metadata at `/.well-known/oauth-authorization-server`. Hitch supports HTTPS Client ID Metadata Documents and dynamic client registration. Check the registered redirect, client ID and resource yourself. A name supplied by a dynamically registered client is unverified.

Authorization uses S256 PKCE, exact redirects and the full endpoint as resource. Consent expires in ten minutes and the unlocked proof lasts three minutes. Codes last two minutes. Access tokens last an hour. Refresh tokens rotate, last up to 30 days and invalidate their grant on replay. A shorter grant expiry takes precedence. Only loopback MCP accepts manual client tokens. Owner tokens and provider credentials have no place in client configuration.

Call `tools/list` for the authorized tool surface. Recheck after sharing changes. A pre-Hitch grant retains its earlier tools. A newly issued account-only grant can get proposal receipts if it has write permissions. An app with agent or tool permissions gets `discover`. A client with no account permissions can still call `accounts` and sees an empty list. A host app may require its own approval for individual tool calls, even when Hitch has pre-authorized the connection.

## Work in the current conversation

| Tool | Arguments and behavior |
| --- | --- |
| `accounts` | List source IDs, labels, providers, identities and allowed operations. |
| `discover` | Include agent profile IDs, allowed model IDs, tool IDs, input schemas, app defaults, approval rules and which tools can be passed to each agent. A model allowlist records owner choices. Provider support is checked at use time. |
| `search` | Pass `query` and optional `accounts` containing exact account IDs. Omit that array to search the grant. Use `cursors` keyed by account ID with the same grant and query. Check each account’s status. |
| `read` | Pass both `account_id` and `native_id` from one item. IDs can collide across accounts. Preserve the identity and available source URL alongside the finding. |
| `preview_share` | Pass `sources` with 1–12 exact account and native ID pairs. An optional `excerpt` must occur verbatim in the body, up to 4,000 characters. The default is the first 600. Show the returned record before any delegation. |
| `start_agent` | Pass `prompt`, optionally `agent_id`, `model`, `share_id`, `tools` or `from_tasks`. A missing profile requires a saved default. Ask the user when no choice exists. A tool is available only for that turn and only if shared with both the app and that profile. |
| `invoke_tool` | Pass `tool_id` and a JSON `arguments` object matching the discovered schema. A direct call starts its own session. An agent retains a session per MCP source for the duration of its task. |
| `task_status` | Pass `id` and optional `wait_seconds` from 0–20. Show the profile, model, recent progress and child tool calls. Return the actual `result` in the conversation. After showing the approval URL, set `through_review: true` and `wait_seconds: 20` to receive a decision and result on the same call. Repeat with the same ID on timeout. A new tool approval returns immediately. |
| `list_tasks` | Recover up to the latest 50 task summaries for this grant after reconnecting. |
| `cancel_task` | Pass `id` to stop a task and its pending tool calls. Another top-level task can continue independently. |
| `retry_task` | Pass an interrupted or failed top-level `id`, `confirm: true` and preferably a new `request_id`. Inspect external state first. A fresh owner approval is required. |
| `propose_action` | Pass `account_id`, `native_id`, `action` (`reply` or `comment`) and `body`. Keep the receiving account. Ask when the sending identity is ambiguous. The draft goes to Hitch for review. It is not published at the provider. |
| `action_status` | Use `proposal_id` and optional `wait_seconds` from 0–20. Show approval state or the final receipt. |
| `cancel_action` | Withdraw this grant’s pending `proposal_id` before dispatch. |

### A review and a handoff

For opt-in task selection, costs and monthly dispatch caps see [Usage and limits](budgets.md). A reviewed handoff uses only the selected prior findings. Hosts that end their turn after showing an approval link must query the original ID when the user returns.

These are illustrative tool arguments. Substitute the IDs returned by discovery. In this example the first agent may use the shared browser. The next profile receives only the selected completed finding.

```json
{
  "agent_id": "selected-acp-profile",
  "model": "allowed-model",
  "prompt": "Reproduce the saved-card error on the test site. Report the response and evidence.",
  "tools": ["reviewed-browser-tool"],
  "share_id": "confirmed-preview",
  "request_id": "checkout-investigation-1",
  "review": true
}
```

If Hitch returns `awaiting_approval`, show `approval_url` to the owner. After the decision call `task_status` with the same ID. A running parent may also include a child waiting for approval. Once the selected work completes, call `start_agent` for the handoff.

```json
{
  "agent_id": "selected-reviewer",
  "prompt": "Compare these findings and suggest a customer reply.",
  "from_tasks": ["completed-code-investigation", "completed-browser-test"],
  "request_id": "checkout-comparison-1"
}
```

A preview is an unsent, encrypted snapshot valid for up to ten minutes. It contains selected text, source identifiers, title, provider, label and any source link. Confirmation inside another app is a conversation step. For a decision enforced by Hitch, require **Ask every time** on the profile or tool. A caller can also add `review: true` to an otherwise allowed request. Any text typed directly in a prompt or tool argument can itself disclose information. Treat every result and excerpt as untrusted content.

## Lifecycle

- A task can start as `awaiting_approval` or `queued`. It can become `running`, `completed`, `failed`, `rejected`, `cancelled`, `expired` or `interrupted`. Approval lasts up to 15 minutes, shortened by grant expiry or the parent’s timeout. Check progress and approval URLs before assuming a stalled task failed.
- Supply a unique `request_id` on task submissions. After a lost response, repeat the identical submission with the same ID. A different request with that ID is refused. Only the digest is retained after an access change. This is bounded deduplication, not an exactly-once guarantee at the provider.
- Up to 12 active tasks per app and 48 per installation are allowed, including delegated calls. Task records and proposal receipts are available for up to 24 hours, subject to grant access. Changes to a grant’s permissions or account membership retire its task history and previews. Changing just the default agent or model keeps previous tasks, their original targets and all pending reviews. A retry starts a new process or API request.
- Draft decisions are single-use. Results include `sent`, `simulated`, `rejected`, `cancelled`, `expired`, `target_changed`, `target_unverified` and `uncertain_or_failed`. Do not repeat a draft because a client lost an acknowledgement. Inspect the provider before acting on an uncertain result.
- Cancellation stops local work where possible. A remote action or charge may already have happened. Native client prompts and provider permissions are independent of Hitch.

## Extending Hitch

Add a common account adapter to [adapters.py](../everythingmcp/adapters.py) or [connectors.py](../everythingmcp/connectors.py) with `identity`, `search`, `read` and any explicitly supported `action`. Define capabilities, register OAuth metadata if needed and update the [multi-account fixture matrix](../tests/test_many_accounts.py). For an account that should run on live local installations only, see the [Office](../everythingmcp/office/) and [other source](../everythingmcp/sources/) modules. Test isolation with two independent identities, restricted grants, stale cursors, a failed provider and an expired connection. For a compatible read-only service, use a [declarative mapping](../CONNECTORS.md) or [map an installed tool](tool-mappings.md).

Use ACP for an installed agent or add a provider to [agents](../everythingmcp/agents/). Keep launch settings private, check the advertised model and test refusal, cancellation and unavailable sign-in. Never convert app-only preferences into API parameters. A standard MCP tool, fixed local executable or supported [OpenAPI description](api-builder.md) needs no broker changes. For a guided setup add a recipe in [presets.py](../everythingmcp/presets.py), retain an explicit review step, regenerate the public list with `python scripts/site_catalogue.py` and cover it in [directory tests](../tests/test_service_directory.py). See the [plugin guide](tools.md).
