# Connector marketplace

Open **Accounts → Connect** in live mode. Filter by task, connected account or name. The catalog contains built-in adapters and operator-approved MCP servers. Adding a connection verifies an identity and stores a credential. To use the connection, an AI client still needs its own grant.

## What each connector can do

The table describes implemented capabilities. See the [test results](TEST-RESULTS.md) for the scope of live checks. The original five use the setup in [the main guide](README.md#live-provider-setup).

| Source | Account connection | Read scope and limitations |
| --- | --- | --- |
| Gmail | Google OAuth | Threads and individual messages. Restrict by exact label ID. |
| Google Drive | Google OAuth | Files with provider-supported text. Folder IDs cover direct children. |
| Google Calendar | Google OAuth | Events from the connected calendar. |
| Outlook | Microsoft OAuth | Mail and optional exact folder IDs. |
| GitHub | GitHub OAuth or restricted token | Issues. Restrict by owner/repository. |
| [OneDrive](https://learn.microsoft.com/en-us/graph/api/driveitem-search?view=graph-rest-1.0) | Microsoft OAuth with Files.Read | Names, metadata and links. Direct folders only. No file downloads. |
| [Teams](https://learn.microsoft.com/en-us/graph/api/chat-list-messages?view=graph-rest-1.0) | Microsoft work or school OAuth with Chat.Read | Four chats per page and up to 20 recent messages per chat. No channel messages. |
| [Slack](https://docs.slack.dev/reference/methods/search.messages/) | User token with search:read and matching history permissions | Search and top-level channel messages. Thread-only replies may be unavailable. |
| [Notion](https://developers.notion.com/reference/post-search) | Read-only integration token | Titles of shared pages and first 100 top-level text blocks. |
| [Linear](https://linear.app/developers/graphql?noRedirect=1) | Read-only API key or OAuth token | Issue titles and descriptions. |
| [GitLab.com](https://docs.gitlab.com/api/issues/) | Token with read_api | Project issues. Optional project IDs. |
| [Stripe](https://docs.stripe.com/api/invoices/list) | Restricted key with account and invoice read permissions | Invoice number, status and amount filtering per page. Start in test mode. |

For Microsoft, register the additional callback paths /oauth/callback/onedrive and /oauth/callback/teams under the same origin. Manual tokens never refresh automatically. The broker checks a token's identity but cannot reduce provider permissions intrinsic to a token. Use the narrowest available provider permissions.

**Search-only clients** receive titles, sender, source, date, kind and item IDs. Snippets require read capability. Search operators and item counts can still reveal whether something matches. Filters act on returned records, so an empty page may have a next cursor. A missing container ID excludes that result from a restricted grant.

## Add a third-party MCP server

1. Review its endpoint, tools, data handling and authorization. Use a separate read-only token. Treat all remote content as untrusted. A tool name by itself cannot guarantee a server avoids side effects.
2. Copy [the sample](deploy/connectors.example.json) to a private location. Configure the three reviewed tool names. The JSON must contain no secrets. HTTPS is required except for IP loopback HTTP. Query strings and fragments are refused.
3. Start the broker with `--connectors PATH` or place `connectors.json` in the desktop app's data folder and restart.
4. Choose **Custom MCP** in the marketplace. Review the endpoint and connect that server with its own token. Changing the server or mapping requires a fresh connection. Disconnect obsolete entries to delete their credentials.

The transport is Streamable HTTP. Responses may use structured JSON or a JSON text block. Only the mapped operations are called. The broker never forwards arbitrary client tool names, loads executable plugins, or supports third-party write tools through this mapping.

| Operation | Arguments | Expected JSON |
| --- | --- | --- |
| identity | `{}` | `{"identity":"user@example.test"}` |
| search | `{"query":"launch","cursor":"optional"}` | `{"items":[{"id":"a","title":"Launch","date":"2026-12-01"}],"nextCursor":"optional"}` |
| read | `{"id":"a"}` | `{"id":"a","title":"Launch","text":"Content"}` |

Omit unused cursors. Each page may contain up to 100 results. Sources with different contracts need an adapter. No public submissions or remote code installation are enabled.

## Run live acceptance checks

With a signed-in GitHub CLI, run `python scripts/check_live.py --github-cli`. The broker checks identity and uses a temporary grant limited to the public python/cpython repository to search and read an issue. The script uses `gh api` for GET requests and checks that the revoked grant is rejected before disconnecting the temporary account. Credentials stay with the CLI. This mode does not test the broker's native bearer-token transport or OAuth sign-in.

Use deliberately provisioned test accounts with synthetic records. Provide read-only credentials to the test process through EMCP_TEST_GMAIL_TOKEN, EMCP_TEST_GDRIVE_TOKEN, EMCP_TEST_GCALENDAR_TOKEN, EMCP_TEST_OUTLOOK_TOKEN and EMCP_TEST_GITHUB_TOKEN. Keep them out of source control, command lines and chat.

Run `python scripts/check_live.py` for all five, or select only the providers to test. For Google only, run `python scripts/check_live.py --provider gmail --provider gdrive --provider gcalendar`. The script uses temporary storage, checks identity, searches, reads one result, revokes the grant and disconnects locally. It prints provider status only. Missing credentials, empty searches and failures give a nonzero exit. Browser sign-in, refresh and provider-side revocation still require separate live checks.
