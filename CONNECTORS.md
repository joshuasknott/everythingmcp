# Accounts in Hitch

In live mode, open **Accounts → Add account**. Choose the connector, enter a label and sign in or supply a restricted token. Check the displayed identity. Repeat for each additional account. An app can use an account only after you select that connection and the allowed operations in its grant. Connecting a new identity never expands an existing grant.

For example, select Work Gmail and two Outlook accounts in a support grant. Leave Personal unchecked. Ask your app to list accounts and give the exact account IDs to `search` when narrowing a request. Keep the account ID and item ID together for each `read` and `propose_action`. A partial failure has its own status and leaves the other results intact.

## Choose a connection

Use **Add connection** to search by name, or use the [full connection guide](docs/connection-library.md) for URLs, integrations, app imports and API descriptions. Local live mode has 60 built-in account choices, including separate IMAP configurations with and without reply support. The event inbox and tool mappings add two other ways to search from your app. An existing grant never picks up these connections automatically.

| Guide | Scope |
| --- | --- |
| [Original accounts](#what-each-connector-can-do) | Twelve account types with the restrictions below. Hosted and team access depends on the deployment and its provider policy. |
| [Office accounts and named sign-ins](docs/office-accounts.md) | Fifteen additional Google and Microsoft services across documents, contacts, productivity, meetings and collaboration. Each has a dedicated callback and scope. |
| [Additional sources](docs/account-sources.md) | Thirty-three choices across IMAP, reviewed SMTP replies, DAV, local and cloud files, databases, research and university systems, conversations, projects and business services. |
| [Local event inbox](docs/events.md) | Retained messages from a signed local sender, with optional flags for owner review. |
| [Map a tool to an account](docs/tool-mappings.md) | Read and search a supported MCP tool or OpenAPI GET through an explicit mapping. The app needs the mapped account and underlying tool. |

Each connector implements a subset of its provider. Check the linked scope before relying on message history, attachments, file contents, writes or a particular account type. A managed service or course system can require approval from its own administrator.

## What each connector can do

These are implemented capabilities. See [test results](TEST-RESULTS.md) for the scope of live checks and [provider setup](README.md#live-provider-setup) for environment variables and callbacks.

| Source | Account connection | Read scope and limitations |
| --- | --- | --- |
| Gmail | Google OAuth | Threads and individual messages over [Workspace MCP or Gmail REST](#gmail-read-transport). Restrict by exact label ID. |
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

## OAuth and provider tokens

For a local live connection choose **Add a sign-in application** to bind a new account to a named OAuth client. This keeps separate Google, Microsoft and GitHub application credentials on one installation. See [three inboxes, three projects](docs/office-accounts.md#three-inboxes-three-projects). Existing connections keep their original client.

On a local desktop, **GitHub → Connect with GitHub CLI** reads issues and pull requests from a single repository through a signed-in `gh` installation. Enter its full `owner/repository` name. This connection permits only search and read, even in a write-enabled session. Hitch records the repository and checks the active identity before and after reads. If you switch accounts in GitHub CLI, switch back to use that connection. Use separate restricted tokens or OAuth when different GitHub identities need to work concurrently.

- **Google.** Configure your own [web OAuth client](https://developers.google.com/identity/protocols/oauth2/web-server) for Workspace MCP. Hitch requests `openid email` for identity and the service’s read scope (`gmail.readonly`, `drive.readonly` or `calendar.events.readonly`). The three MCP hosts are `gmailmcp.googleapis.com`, `drivemcp.googleapis.com` and `calendarmcp.googleapis.com`. The default path is `/mcp/v1`. Setting `EMCP_GOOGLE_MCP_MODE=self` uses `/mcp/v1self`. Check availability and consent restrictions with your Google project. Gmail reply consent adds `gmail.send`.
- **Microsoft.** Register the exact Web callbacks for Outlook, OneDrive or Teams. Check which [account types](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-auth-code-flow) the app accepts. Hitch uses delegated `offline_access` and `User.Read` plus `Mail.Read`, `Files.Read` or `Chat.Read`. Outlook reply consent adds `Mail.Send`. Outlook and OneDrive use the common endpoint. Teams uses the organizations endpoint.
- **GitHub.** Hitch requests `read:user` for identity and supports public issue reads. Optional comment consent adds the broader `public_repo` scope. Check the [scope definitions](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/scopes-for-oauth-apps) before consenting. For private work issues, use a fine-grained token restricted to those repositories with issue read access. Use repository filters in the Hitch grant as well. Hitch does not request the broad `repo` OAuth scope.

Account replies and comments require a write-enabled session, provider access, the right grant and a fresh owner decision on the exact draft. Review the proposed sender and destination. Manual tokens never refresh automatically. Hitch verifies identity but cannot reduce the permissions intrinsic to a token.

**Search-only clients** receive titles, sender, source, date, kind and item IDs. Snippets require read capability. Search operators and item counts can still reveal whether something matches. Filters act on returned records, so an empty page may have a next cursor. A missing container ID excludes that result from a restricted grant.

## Gmail read transport

If a read-only Gmail sign-in expires, open **Accounts → Reconnect** beside that mailbox on the local desktop. Sign in with the same Google account, then retry the original search or read in your app. The account ID, label, app grants and label restrictions stay in place. **Disconnect** removes those links. Google describes the [seven-day refresh token lifetime](https://developers.google.com/identity/protocols/oauth2#expiration) for external projects in Testing that request Gmail access.

Hitch checks the verified email and the [Google account identifier](https://developers.google.com/identity/openid-connect/openid-connect#obtainuserinfo) when saved. Older connections use the exact verified email on first renewal and then retain the account identifier inside encrypted storage. A different account, changed credential, missing refresh token or broader consent stops reconnection. This option applies only to read-only Gmail connections made through Google sign-in. It never adds sending rights.

By default Hitch tries Google Workspace MCP. When that endpoint returns HTTP 403 on a new Gmail search or message read, Hitch tries the Gmail API with the same account and existing `gmail.readonly` consent. The Gmail API must be enabled for the Google project. This path uses only GET requests. If both services deny access, check project settings, consent and any administrator restrictions. A sign-in failure, timeout, quota error or rejected MCP tool request does not trigger a switch.

Before starting the broker, you can set `HITCH_GMAIL_TRANSPORT` to `rest` for direct Gmail API reads, `mcp` for Workspace MCP only, or `auto` for the default. Restart a search after switching transports. Page tokens stay bound to the original service, account, grant and query. This setting does not change Drive, Calendar, sign-in or sending. The only Gmail send path remains the independently authorized Workspace MCP action. Hitch never retries a send over REST.

The REST reader [lists up to ten matching threads](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.threads/list), checks [the latest message in each](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.threads/get) and applies label restrictions to that message. Search-only grants receive no snippet or source link. A [message read](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/get) prefers plain text, extracts text from HTML when needed and falls back to the provider snippet if no inline body is available. Hitch skips attachments and does not load remote images. Ambiguous reply addresses block proposals.

## Map another MCP server as an account

For a tool already installed in your local Hitch, use [Tools → Map to account](docs/tool-mappings.md). For a separately configured custom connector use the catalogue method below.

For browser automation, general-purpose MCP servers or local programs, follow [Share a tool](docs/tools.md). The mapping below is for services that implement the same identity, search and read contract as an account.

1. Review its endpoint, tools, data handling and authorization. Use a separate read-only token. Treat all remote content as untrusted. A tool name by itself cannot guarantee a server avoids side effects.
2. Copy [the sample](deploy/connectors.example.json) to a private location. Configure the three reviewed tool names. The JSON must contain no secrets. HTTPS is required except for IP loopback HTTP. Query strings and fragments are refused.
3. Start the broker with `--connectors PATH` or place `connectors.json` in the desktop app's data folder and restart.
4. Choose the configured MCP source in **Add account**. Review the endpoint and connect that server with its own token. Changing the server or mapping requires a fresh connection. Disconnect obsolete entries to delete their credentials.

The transport is Streamable HTTP. Responses may use structured JSON or a JSON text block. The account adapter calls only the following mapped operations.

| Operation | Arguments | Expected JSON |
| --- | --- | --- |
| identity | `{}` | `{"identity":"user@example.test"}` |
| search | `{"query":"launch","cursor":"optional"}` | `{"items":[{"id":"a","title":"Launch","date":"2026-12-01"}],"nextCursor":"optional"}` |
| read | `{"id":"a"}` | `{"id":"a","title":"Launch","text":"Content"}` |

Omit unused cursors. Each page may contain up to 100 results. Sources with different contracts need an adapter. No public submissions or remote code installation are enabled.

## Run live acceptance checks

Run `python scripts/check_public.py --codex` to test a public GitHub issue read and Microsoft Learn tool call from an isolated Codex profile. The public repository fixture uses a synthetic account identity. This check makes network requests and needs no provider credentials.

With a signed-in GitHub CLI, run `python scripts/check_live.py --github-cli`. The broker checks identity and uses a temporary grant limited to the public python/cpython repository to search and read an issue. The script uses `gh api` for GET requests and checks that the revoked grant is rejected before disconnecting the temporary account. Credentials stay with the CLI. This mode does not test the broker's native bearer-token transport or OAuth sign-in.

Use deliberately provisioned test accounts with synthetic records. Provide read-only credentials to the test process through EMCP_TEST_GMAIL_TOKEN, EMCP_TEST_GDRIVE_TOKEN, EMCP_TEST_GCALENDAR_TOKEN, EMCP_TEST_OUTLOOK_TOKEN and EMCP_TEST_GITHUB_TOKEN. Keep them out of source control, command lines and chat.

Run `python scripts/check_live.py` for all five, or select only the providers to test. For Google only, run `python scripts/check_live.py --provider gmail --provider gdrive --provider gcalendar`. The script uses temporary storage, checks identity, searches, reads one result, revokes the grant and disconnects locally. It prints provider status only. Missing credentials, empty searches and failures give a nonzero exit. Browser sign-in, refresh and provider-side revocation still require separate live checks.
