# Share a tool across apps and agents

A tool source is one connection. Each function it exposes can be shared separately. **Tools** lists names, descriptions, argument schemas and current access. [Account connectors](../CONNECTORS.md) instead give each identity a common search and read interface.

Use the [connection library](connection-library.md) to prepare a draft or the [API builder](api-builder.md) for selected HTTP operations. You can also [map an installed read-only tool](tool-mappings.md) to a separate searchable account.

## Try a real remote MCP server

1. In the live local utility, open **Tools → Add tool → Plugin manifest**. Open [microsoft-learn.json](../examples/microsoft-learn.json) or paste its contents. No credential is required for this [Microsoft Learn service](https://learn.microsoft.com/en-us/mcp-servers/reference/m/microsoftlearndocsmcpserver/).
2. Review the HTTPS address before confirming. Hitch makes a network request to discover the current tools. Select **Check connection** to repeat discovery.
3. In **App access**, create a grant or choose **Edit access** on an existing one. Share just `microsoft_docs_search` with **Ask every time**. Leave all accounts and agents off for a tool-only client.
4. Close the management window. Ask the client to use Hitch to search Microsoft Learn for Azure Storage blob versioning and return the source links. Review the exact query in **Activity**. Have the client check the same task ID. Microsoft receives the query.
5. Give a second app access to that same tool. It gets its own grant and history. Revoking it leaves the first app connected.

For a local server choose **MCP over stdio**. Enter the absolute path to a trusted executable, one argument per line, and any explicit environment variables or working folder. For a Node script choose the Node executable and put the script path in the first argument. Confirming discovery starts the program.

For a remote server choose **MCP over HTTP** and supply the Streamable HTTP endpoint. Leave the token blank for public services. A manually supplied bearer token stays fixed until you replace the source. HTTPS is required except for HTTP on the IP loopback addresses `127.0.0.1` and `::1`. Credentials in URLs, query strings and fragments are refused.

For a modern public server select **MCP 2026-07-28**. To import individual resources or prompts, expand **Resources and prompts** on a new stdio or HTTP connection. Existing connections remain tool-only. See [native MCP resources, prompts and modern HTTP](mcp-content.md) for direct client methods, access rules and the Shop example.

## When a server lists unsupported operations

Hitch checks each [MCP tool definition](https://modelcontextprotocol.io/specification/2026-07-28/server/tools) separately. Expand **Tools excluded** on a saved source to see counts by reason. This owner-only summary omits rejected names, descriptions and arguments. Malformed pages, duplicate names, alias collisions, incomplete pagination and oversized catalogues prevent installation. All listed operations count toward the limit, including exclusions.

Some services use a name such as `Service:Query/Projects`. Hitch shows the original name and a short identifier. Expand **Input schema** to see its client-safe alias. The upstream request always uses the exact verified service name. Control characters, bidirectional formatting and unsupported names are excluded.

For a compatible JSON Schema that omits its root type, Hitch requires an object while preserving the original properties, required fields and other constraints. These adapted operations use JSON Schema 2020-12. Every adapted name or schema requires a direct app request and owner approval. Agents cannot receive these operations, and they cannot serve as mapped accounts. A change to the original name or schema invalidates the installed definition, even if its alias or visible input shape would be unchanged.

## Sign in to a protected MCP service

1. In a local live installation open **Tools → Add tool → MCP over HTTP**. Give each login a distinct name, enter the service’s MCP endpoint and choose **Server access → Sign in with OAuth**. Your app’s grant to use Hitch remains separate.
2. Select **Review connection → Check provider**. Hitch sends an anonymous discovery request and reads sign-in metadata. Review the issuer, token endpoint, registration method and requested scopes. Some providers request write access even to list their tools. Cancel if you do not intend to grant it. You can request specific space-separated scopes under **OAuth settings**. The provider may require additional scopes.
3. Select **Continue** to use the displayed client registration. Choose **Open provider sign-in**, select the intended provider account in the new tab and inspect its consent screen. Leave settings open. A sign-in expires after ten minutes. To stop before authorizing, use **Cancel sign-in**. If the provider has already replied, let the check finish.
4. After sign-in Hitch reads the tool list. Review the definitions in **Tools**. All tools begin private. In **App access**, choose the apps and agents that can use individual tools. Consider **Ask every time** for sensitive inputs or tools that can make changes. Tools can write independently of the read-only setting for accounts.

**Registration.** The default desktop callback is `http://127.0.0.1:8765/tools/oauth/callback`. Compatible providers can read [Hitch’s public client identity](https://withhitch.vercel.app/oauth-client.json). When that option is unavailable, the provider may allow dynamic registration. For a provider requiring pre-registration or a custom port, register the exact callback shown in **OAuth settings** and enter your client ID. Supply its secret only if the registration requires one. Check the issuer and token endpoint before approving. Hitch supports public clients, HTTP Basic and the client secret form field. Each sign-in binds credentials to the selected service and issuer.

**Renewal.** Expand **OAuth** on the saved source to see the issuer, granted scopes and renewal availability. Access and refresh tokens and any registration secret are encrypted with the local connection key. Hitch refreshes access on demand when the provider issued a refresh token. An expired login without one needs a new connection. After a 401 Hitch can try the handshake or metadata listing once more. It never replays a tool call, resource read or prompt request. Check external state before submitting a new task.

**Changing access.** To replace the account or add permissions, sign in under a new name, check its tools and share them explicitly. Existing apps gain no access automatically. **Remove** deletes the local connection and its credentials. Revoke the grant at the provider separately. If sign-in was approved but tool discovery failed, review the provider’s grants as well.

**Compatibility.** Hitch follows [MCP authorization](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization) with an authorization code, S256 proof key, a single-use state and an explicit resource. It checks the issuer on responses where supplied or advertised. Discovery uses the first advertised issuer. Remote OAuth metadata and token requests require public HTTPS addresses. A local test provider must use the same loopback origin throughout. Redirects and endpoint query strings are unsupported. A service with proprietary authentication, a different transport or no supported metadata may need a dedicated token or adapter.

The [isolated integration tests](../tests/test_tool_login.py) cover review, denial, cancellation, scoped credentials, concurrent refresh, call handling and removal. For a live metadata check run `python scripts/check_tool_discovery.py --service notion` or use `--all` for all seven listed services. This contacts the public client document and provider endpoints without registering, signing in or running tools. It verifies discovery only.

## Use a local command

The [word counter](../examples/word_count.py) reads a single JSON object from standard input. It has no network or file dependencies. Use **Local command** or import this manifest after replacing the two example paths. On Windows forward slashes work in JSON.

```json
{
  "label": "Writing helpers",
  "config": {
    "kind": "local",
    "name": "count_words",
    "description": "Count whitespace-separated words in the supplied text.",
    "command": "C:/path/to/python.exe",
    "args": ["-I", "C:/path/to/everythingmcp/examples/word_count.py"],
    "timeout": 10,
    "input_schema": {
      "type": "object",
      "properties": {"text": {"type": "string", "maxLength": 10000}},
      "required": ["text"],
      "additionalProperties": false
    }
  }
}
```

Try `{"text":"A small test"}`. The result is `{"words":3}`. A command receives one newline-terminated JSON object, writes UTF-8 text or JSON to standard output and exits with status zero. Settings fix the executable and arguments. User data goes to stdin. Use the executable directly and keep passwords out of arguments. **Check connection** checks the local path without running the command.

## Share with two agents

Give the calling app access to two ACP profiles and the desired tool. Check the named tool under each profile in **Agent tools**. Save the changes. The client must still pass the tool’s ID when starting each task. For example, ask Codex to let both agents use `count_words`, compare their results and report the actual tool calls.

Hitch provides one temporary MCP server to the agent for this task. When the agent advertises HTTP support, Hitch uses a loopback endpoint with a task-specific credential. Other ACP agents use the stdio bridge. The grant limits each turn to the selected tools. Direct-only operations stay with the original app. If device policy blocks the unsigned bridge, an agent that requires stdio cannot receive those tools. Check the agent’s supported transports and follow the device policy. A tool configured as **Ask every time** requires a separate decision even after the agent request was approved. The agent may have its own approval rules and native tools. Hitch cannot override those rules or remove privileges already granted to an external program. Direct model API profiles accept text only.

## What a plugin can do

A Hitch plugin is a JSON manifest containing `label` and `config`. Supported kinds are `http`, `stdio` and `local`. Use `command`, `args`, `cwd` and `env` for installed programs. HTTP uses `url` and optional `token`. A local command also needs `name` and an object `input_schema`. The timeout defaults to 60 seconds and may be set from 1 to 600. Use a private file ending in `.hitch-private.json` if you must store credentials. The form allows entering them without a file.

Hitch does not install app-store extensions or execute a manifest from a conversation. Importing a trusted manifest can still start code as the current OS user. Check scripts, parameters, working folders and destinations before accepting. Use a separate, least-privileged login. A temporary home directory is not an OS sandbox.

Hitch compares the selected MCP definition at call time with the reviewed name, description, input schema, output schema and annotations. A changed definition needs fresh review and a new connection. A server’s implementation can change without a schema change. Only share trusted services. Input validation does not establish that a tool is harmless.

## Limits and troubleshooting

- Within an ACP task, Hitch opens a session per source after the first tool approval, checks each subsequent tool and preserves call order in that session. A browser can navigate, fill and click on the same page. Other agents, follow-ups and independent direct calls open separate sessions. A remote server may share state internally. Check its own account and session boundaries.
- If a tool session fails, Hitch never silently reconnects to repeat work. Check the upstream state before starting another task. Local JSON commands are one process per call.
- A server can expose up to 256 items across all types, with up to 32 pages per list. The combined catalogue must fit the response limit. Arguments and schemas are limited to 65,536 characters each. Results are limited to 512,000 encoded bytes, including attachments and structured data.
- A server that needs sampling, client-side approvals or a proprietary transport may require its own local adapter. Check the connection before sharing it. If it changes, review a replacement, choose its permissions and remove the old registration.
- Non-text results are returned as JSON to the caller. A handoff forwards the selected text or structured data. The receiving agent does not automatically get the original files, browser or service credentials.
