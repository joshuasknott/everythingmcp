# Connect another app to Hitch

Keep the Hitch service running, unlock the local management page, then choose **Connect app**. Search for the client you run on this computer. **Check setup** reads that client's user settings. **Configure** shows the destination before adding the server. Sign in from the client and pick its accounts, tools, profiles and approval rules. Quit and reopen the client if it caches its server list. Closing Hitch's management window leaves the service running.

Each grant is independent. Start with one read-only account, ask the client which accounts it can see, then test the other client with a smaller selection. Use **App access** to revoke either grant. A saved endpoint alone grants no access.

## Which setup to use

Hitch edits user files only. Keep an existing custom server name or disabled entry in place. If the endpoint conflicts, review it in the client first. Linked, oversized, malformed or ambiguous files require manual setup. Existing JSON, JSONC comments, TOML, unrelated options and OAuth server names are preserved.

| Client | Setup and verification |
| --- | --- |
| Codex CLI and Codex desktop | Use the existing Codex user file. The confirmed sign-in action uses the detected local CLI when eligible. Otherwise use the command shown in Hitch. |
| Claude Code, Cursor, Antigravity and Devin CLI | Choose the corresponding user-level setup and follow its sign-in instructions. |
| [VS Code with GitHub Copilot](https://code.visualstudio.com/docs/agents/reference/mcp-configuration) | Choose **VS Code · Copilot** for Copilot Global. This writes `$COPILOT_HOME/mcp-config.json` or `~/.copilot/mcp-config.json`. Compatible Copilot sessions on this host, including the CLI, share that setting. Select **VS Code · Local** only for the older Local harness profile. A remote container has its own home and loopback address. |
| [Windsurf](https://github.com/github/github-mcp-server/blob/main/docs/installation-guides/install-windsurf.md) | The legacy Cascade client uses `~/.codeium/windsurf/mcp_config.json`. On Windows and macOS Hitch adds a local stdio launcher. A client with working HTTP OAuth may use the manual HTTP example. |
| [Zed](https://zed.dev/docs/ai/mcp) | Adds an HTTP endpoint to `context_servers` in Zed's user settings. Verify the status in the Agent panel. |
| [JetBrains Air and Junie](https://junie.jetbrains.com/docs/junie-cli-mcp-configuration.html) | Choose Air's shared `~/.jetbrains/mcp/mcp.json` or Junie's own `~/.junie/mcp/mcp.json`. Reload MCP servers in Air or use `/mcp` in Junie. |
| [JetBrains AI Assistant](https://www.jetbrains.com/help/ai-assistant/mcp.html) | Copy the snippet into **Settings → Tools → AI Assistant → Model Context Protocol** for the intended IDE. This is a manual IDE setting. |
| [Claude Desktop](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop) | Add a local stdio launcher on Windows or macOS, authorize this profile in Hitch, then fully restart Claude Desktop. |
| [OpenCode](https://opencode.ai/docs/mcp-servers/) | Uses `mcp.servers` for v2. Existing v1 server maps stay in the old layout. Use `/mcps` to check and sign in. |
| [Gemini CLI](https://geminicli.com/docs/tools/mcp-server/) | Adds `httpUrl` to the user settings. Use `/mcp list` and `/mcp auth hitch` as needed. |

Host schemas are covered with isolated fixtures. Specific client versions, workspace policy, OAuth support and installer layouts can vary. When a client cannot sign in over HTTP, use its local stdio option if supported.

## Other local stdio clients

The frontend speaks newline-delimited MCP over stdin and stdout. It forwards only to the exact local Hitch endpoint. It never reads your owner credential or the ACP task ticket. Start with the endpoint displayed by Hitch. Use the path to `HitchCLI.exe` on Windows, `HitchCLI` in the macOS app bundle, or the installed `hitch` command.

1. Pick a distinct lowercase profile name for this host. Run `hitch stdio --endpoint http://127.0.0.1:8765/mcp --profile editor --login`, replacing the sample port with your own.
2. Review the app and requested access in your browser. The desktop installation stores renewable credentials in Windows Credential Manager or macOS Keychain. No token goes in the client configuration.
3. Add the following entry, replacing the path and port. Use a path the client can run without a shell.

```json
{
  "mcpServers": {
    "hitch": {
      "command": "/absolute/path/to/hitch",
      "args": ["stdio", "--endpoint", "http://127.0.0.1:8765/mcp", "--profile", "editor"]
    }
  }
}
```

A profile is a local credential reference. Sharing one with another program gives that program the same access. Separate app grants do not isolate hostile processes running as your OS user. Sign in again only when needed and revoke superseded grants in **App access**. An expired or revoked profile never falls back to another token.

The source installation requires the desktop keyring dependencies for a named profile. On other platforms, omit `--profile` and provide a dedicated scoped app grant via the host's private `HITCH_CLIENT_TOKEN` environment. Avoid storing it in project files or shell history. A failed call is never automatically replayed. Check task status before retrying.

## Import an existing tool or local extension

Choose **Import from another app**. **Find local connections** checks known user-level files, installed ACP adapters, supported user skill folders and top-level `.mcpb` files in Downloads. It does not walk project directories or read skill bodies or archives. You can also choose a file or paste JSON, JSONC or TOML up to 250 KB. Remove credentials before pasting.

1. Select one result by app, type and position. A generic name protects private aliases. Existing Hitch endpoints are skipped. Disabled sources stay disabled.
2. Review the editable draft. Only simple server addresses and supported launch settings are prefilled. Incomplete or sensitive commands are omitted together with their arguments. Supply omitted fields yourself. Sign in again for OAuth servers, or enter a separate credential. The original client's headers, environment, account login, approval rules and tool filters are never transferred.
3. Review the exact launch command or URL before connecting. Only this last confirmation can start a program or request a tool list. Inspect the available tools and share them individually through **App access**. A local program runs with your OS permissions.
4. Rescan if the file changed or the ten-minute review expired. The scan returns at most 250 entries. Use a smaller pasted selection for a larger configuration.

## Hosted apps

[ChatGPT custom MCP apps](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt) and [Claude custom connectors](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp) connect from their providers' infrastructure. A loopback address points to a different machine there. Use an authorized, separately hosted HTTPS Hitch endpoint with OAuth and the client's supported MCP setup. Keep your local owner interface private. Never paste an owner token into a remote client. Hosted clients depend on plan, workspace policy and protocol support. This guide does not claim a live deployment or hosted-client sign-in.
