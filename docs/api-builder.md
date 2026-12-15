# Add an API to Hitch

Use **Add connection → Build a connector** for one request, **OpenAPI** for a group of operations, or **Send a webhook** for outbound JSON. These tools are available on a live local installation. Review the destination, data, credentials and operations before sharing them with an app. The account read-only switch does not disable separate tools.

## Try one public read

This example needs no login. GitHub receives a request for the public Hitch repository when you approve the tool call.

1. Open **Build a connector → One operation**. Set **API base URL** to `https://api.github.com`. Choose `GET` and enter `/repos/joshuasknott/everythingmcp` as the path. Name the tool `hitch_repository`. Leave inputs empty.
2. Choose **Review operation**. Give the connection a name, check that the URL and operation are correct and leave authentication off. Choose **Review connection → Save privately**. Saving runs no test request.
3. In **App access**, edit one client. Give it only this tool with **Ask every time**. Close settings and refresh the client's MCP connection if necessary.
4. Ask “Use Hitch's hitch_repository tool to tell me the default branch and give me the source link.” Check the endpoint, method and arguments in **Activity**. Approve the request. The same client can check the task ID and use the returned `data.default_branch` and `data.html_url`.
5. Remove the tool from the grant once finished. A client that never had the grant cannot discover or invoke it.

The [equivalent OpenAPI file](../examples/hitch-repository.yaml) works in **Add connection → OpenAPI**. To exercise it in a separate temporary installation, run `python scripts/check_public_api.py --codex` from the source checkout with dependencies installed. The script checks that the client cannot supply a different repository, verifies the exact request before approving it and checks that repeating the request ID reuses the task. Omit `--codex` for the Python MCP client. Neither route uses a model.

## Describe the inputs

Use **Add field** for each input. For `/issues/{issue_id}`, add a required **Path** field named `issue_id`. Choose **Query** for filters and **JSON body** for fields such as `message` on a POST. Callers supply path and query fields at the top level and body fields inside `body`. For example, a PATCH tool might take `{"issue_id":42,"body":{"message":"Ready for review"}}`. Each path field represents one value. Hitch rejects path traversal and path separators.

Keep hostnames, sensitive routes, actions and credentials out of caller-controlled fields. GET can still have side effects on a poorly designed API. Grant **Allow** only after checking what that specific operation does.

## Import a description

Choose a JSON or YAML file, paste a document, or review **Read from a public URL**. The last option sends one unauthenticated GET to the chosen public HTTPS address. Local file selection and pasting work without a network request. Pick one base URL, check **Operations** and the reasons for skipped entries, and select between 1 and 64 operations. Use separate connections for different accounts, keys or destinations. A changed document requires a fresh review.

Hitch accepts a subset of OpenAPI 3.0, 3.1 and 3.2, up to 700,000 UTF-8 bytes and 1,000 paths or operations. It supports GET, POST, PATCH, PUT and DELETE, scalar path and query parameters, supported JSON bodies and local component references. External references, recursive schemas, multipart data, binary files, security flows requiring OAuth exchanges and complex parameter encodings may need a dedicated adapter. No generated program runs. Verify the reviewed fields before relying on them. Pagination and multi-step workflows are up to the caller.

## Destination and authentication

- Choose a public HTTPS base address or an explicit local `http://127.0.0.1:PORT` endpoint above port 1023 on a different port from Hitch. Use a service you control and trust. Redirects are refused.
- Use the separate credential field for bearer tokens, Basic credentials (`username:api-key`), a dedicated header or a query key. Query keys can appear in service logs. Keep credentials out of specifications, labels, URLs, conversations and examples. Use a narrowly scoped key that you can revoke. For a hosted MCP service using OAuth, follow the [MCP sign-in guide](tools.md#sign-in-to-a-protected-mcp-service).
- The Telegram preset limits bot access to `getMe`, `getChat` and `getChatMemberCount`. A bot can only reach data its own access allows. This connection cannot send messages or search personal history.
- Non-GET operations and outgoing webhooks require a decision on every call. A webhook sends a JSON object as `body` with POST. Enter the private path in the webhook field. Optional credentials use bearer or a dedicated header. For incoming notifications use a separate [signed event inbox](events.md).

Requests have a 30-second timeout and a 240,000-byte response limit. Ask for smaller pages if needed. Results include HTTP status, text and parsed data where available. A failure, timeout, cancellation or oversized response can follow an action that already reached the provider. Check the target before retrying. Hitch does not automatically resend it.
