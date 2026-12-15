# Share a tool across apps and agents

A tool source is one connection. Each function it exposes can be shared separately. **Tools** lists names, descriptions, argument schemas and current access. [Account connectors](../CONNECTORS.md) instead give each identity a common search and read interface.

## Try a real remote MCP server

1. In the live local utility, open **Tools → Add tool → Plugin manifest**. Open [microsoft-learn.json](../examples/microsoft-learn.json) or paste its contents. No credential is required for this [Microsoft Learn service](https://learn.microsoft.com/en-us/mcp-servers/reference/m/microsoftlearndocsmcpserver/).
2. Review the HTTPS address before confirming. Hitch makes a network request to discover the current tools. Select **Check connection** to repeat discovery.
3. In **App access**, create a grant or choose **Edit access** on an existing one. Share just `microsoft_docs_search` with **Ask every time**. Leave all accounts and agents off for a tool-only client.
4. Close the management window. Ask the client to use Hitch to search Microsoft Learn for Azure Storage blob versioning and return the source links. Review the exact query in **Activity**. Have the client check the same task ID. Microsoft receives the query.
5. Give a second app access to that same tool. It gets its own grant and history. Revoking it leaves the first app connected.

For a local server choose **MCP over stdio**. Enter the absolute path to a trusted executable, one argument per line, and any explicit environment variables or working folder. For a Node script choose the Node executable and put the script path in the first argument. Confirming discovery starts the program. For a remote server choose **MCP over HTTP** and supply the Streamable HTTP endpoint. A separate bearer credential is optional. The upstream tool connector does not perform an OAuth login, renew that token or use a browser session. HTTPS is required except for HTTP on the IP loopback addresses `127.0.0.1` and `::1`. Credentials in URLs, query strings and fragments are refused.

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

Hitch provides one temporary stdio MCP server to the agent for this task. It contains only the named subset. A tool configured as **Ask every time** requires a separate decision even after the agent request was approved. The agent may have its own approval rules and native tools. Hitch cannot override those rules or remove privileges already granted to an external program. Direct model API profiles accept text only.

## What a plugin can do

A Hitch plugin is a JSON manifest containing `label` and `config`. Supported kinds are `http`, `stdio` and `local`. Use `command`, `args`, `cwd` and `env` for installed programs. HTTP uses `url` and optional `token`. A local command also needs `name` and an object `input_schema`. The timeout defaults to 60 seconds and may be set from 1 to 600. Use a private file ending in `.hitch-private.json` if you must store credentials. The form allows entering them without a file.

Hitch does not install app-store extensions or execute a manifest from a conversation. Importing a trusted manifest can still start code as the current OS user. Check scripts, parameters, working folders and destinations before accepting. Use a separate, least-privileged login. A temporary home directory is not an OS sandbox.

Hitch compares the selected MCP definition at call time with the reviewed name, description, input schema, output schema and annotations. A changed definition needs fresh review and a new connection. A server’s implementation can change without a schema change. Only share trusted services. Input validation does not establish that a tool is harmless.

## Limits and troubleshooting

- Within an ACP task, Hitch opens a session per source after the first tool approval, checks each subsequent tool and preserves call order in that session. A browser can navigate, fill and click on the same page. Other agents, follow-ups and independent direct calls open separate sessions. A remote server may share state internally. Check its own account and session boundaries.
- If a tool session fails, Hitch never silently reconnects to repeat work. Check the upstream state before starting another task. Local JSON commands are one process per call.
- One server can expose up to 256 uniquely named tools in 32 pages. The combined catalogue must fit the response limit. Arguments and schemas are limited to 65,536 characters each. Results are limited to 512,000 encoded bytes, including attachments and structured data.
- A server that needs additional OAuth, sampling, client-side approvals or a proprietary transport may require its own local adapter. Check the connection before sharing it. If it changes, review a replacement, choose its permissions and remove the old registration.
- Non-text results are returned as JSON to the caller. A handoff forwards the selected text or structured data. The receiving agent does not automatically get the original files, browser or service credentials.
