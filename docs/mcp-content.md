# Use MCP resources and prompts from your app

A **resource** is content a server can return, such as a test report. A **prompt** is a message template that accepts named string arguments. Hitch retrieves them only when requested. Opening your app or listing available items reads saved metadata locally, without launching a server or reading its content.

## Connect once

1. In the local Hitch window, choose **Tools → Add tool** and select **MCP over stdio** or **MCP over HTTP**. Enter a trusted command or server address. The [connection library](connection-library.md) and [public registries](directories.md) can prepare a draft.
2. For HTTP, select the protocol the server supports. Existing connections use the standard 2025 session. Public HTTPS servers can use **MCP 2026-07-28**. Supply separate credentials only if the service requires them. See [tool sign-in](tools.md#sign-in-to-a-protected-mcp-service).
3. Expand **Resources and prompts** and select **List resources**, **List prompts**, or both. Both start off. A pasted plugin manifest cannot enable these options. To add them to an existing setup, connect the server under a new name and review the new permissions.
4. Review the destination or command and selected lists. Connecting can start a local process or send credentials to the server. It saves metadata such as names, descriptions and argument definitions. It does not call a tool, read a resource or request a filled prompt. **Check connection** repeats the selected discovery.
5. Open **App access**. Each tool, resource and prompt starts private. Choose just the app and items you want. Sharing with a compatible agent also requires a separate tool selection for that app and agent. Existing grants gain nothing automatically.

## Choose what can run directly

| Setting | What the app receives |
| --- | --- |
| No access | The item is hidden and cannot be requested, even using another client's name or URI. |
| Ask every time | Hitch’s `discover` tool lists the item and input schema. Use `invoke_tool` for the owner to review the exact request in **Activity**, then `task_status` with the same task ID. |
| Allow | Compatible apps can also use native MCP list and read or get methods. The same item remains available through `invoke_tool`. |

For example, allow the **Checkout log** resource and require review for the **Review** prompt. Close Hitch's management window and ask your app to read the log. Then ask it to retrieve the prompt for issue 42 and show the messages before using them. Confirm the request when Hitch asks. Receiving a template does not run it. Review any instructions and links before following them or handing the result to an agent.

Apps using [resources](https://modelcontextprotocol.io/specification/2026-07-28/server/resources) call `resources/list` and pass the exact returned `hitch://resource/…` URI to `resources/read`. Hitch keeps upstream file paths out of client-facing resource URIs. When available, the original HTTPS link appears in `contents[]._meta["io.hitch/sourceUri"]`. For [prompts](https://modelcontextprotocol.io/specification/2026-07-28/server/prompts), call `prompts/list` then `prompts/get` with the returned name and listed arguments. Results preserve user and assistant roles. Follow `nextCursor` on long lists. Cursors are bound to the app and its current selection.

Native requests use the same audited tasks and revocation checks as `invoke_tool`. A request still running after 20 seconds returns its task ID for `task_status` or `cancel_task`. Check the original task before retrying. After an access change, refresh the list or reconnect an app that caches capabilities. Removing and re-adding a server creates new IDs.

## Modern HTTP and Shop

The opt-in [2026-07-28 Streamable HTTP binding](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http) uses `server/discover`, per-request metadata and matching headers. Hitch requires a public HTTPS destination, checks its DNS addresses, pins the connection while preserving TLS hostname checks and rejects redirects. It accepts bounded uncompressed JSON and server-sent events. It does not fall back to another protocol or replay work on failure. Servers requiring follow-up input, sampling, sessions, subscriptions or additional protocol extensions may need another adapter.

Modern tools marked destructive or using `x-mcp-header` require owner review. Those headers mirror selected arguments into the HTTP request and can be visible to intermediaries. Avoid sensitive values. Hitch excludes invalid header definitions, checks declared output schemas locally and never fetches external schema references.

For [Shop](https://shopify.dev/docs/agents/shop-mcp), choose the preset or enter `https://mcp.shop.com/`, select **MCP 2026-07-28** and leave the token blank. Hitch accepts only `search_catalog`, `lookup_catalog`, `get_product`, `search_locations` and `lookup_locations` when advertised as read-only and non-destructive. Checkout, cart, order, payment and spend permissions are excluded. The anonymous check lists tools without running a search or transaction.

## Limits and verification

- Discovery supports up to 256 items per connection across all types, 32 pages per list and 512,000 encoded bytes for the catalogue. Names and descriptions are visible to the owner and shared apps. Avoid services that put secrets in metadata.
- Resource templates and arbitrary URIs are unsupported. A read must return only the selected resource. Changed definitions require review on a new connection. Apps can use `discover` to inspect `entry_type`, `metadata`, `permission` and `input_schema` for each shared item.
- Responses allow up to 64 contents or messages and 512,000 encoded bytes, including base64 media. Prompt attachments support text, images, audio and embedded resources or links with HTTPS addresses without user credentials, queries or fragments. Hitch never fetches linked content automatically.
- Run `python -m unittest discover -s tests -p "test_*content*.py" -v` for local subprocess, loopback client, revocation and browser fixtures. Run `python -m unittest discover -s tests -p "test_modern_mcp.py" -v` for simulated HTTP cases. Run `python -m scripts.check_public_catalogues --shop` separately for anonymous live Shop discovery and listing. No provider credentials are used by these checks.
