# Choose a connection

Open **Add connection** in the unlocked local Hitch window. Start with a service name, a public URL, a file or a configuration you already use. Search runs locally. Picking a result prepares a form. Review the destination and any command before you confirm. Checking a remote provider, fetching a document and searching a registry can contact external services. Discovering tools from a local program can run it.

**Connecting a second app?** Use [Connect app](clients-and-import.md). Keep the same account and tool connections and authorize the new client separately. Each app can have a different default model, permitted tools, agent pairings and review requirements.

## Choose by the work you want to do

| You want to… | Start here |
| --- | --- |
| Search several inboxes, documents or calendars | Pick an [account](../CONNECTORS.md). Add each identity separately and choose its label. [Named sign-in applications](office-accounts.md) let different Google, Microsoft and GitHub projects coexist. |
| Read a folder, database collection, project or research library | Pick a [source](account-sources.md). Use a restricted credential and select the exact scope. The local files and Obsidian options read supported text. Database clients receive no general SQL tool. |
| Work with a server an app already uses | Choose **Import from an app**. Review the supported [local settings](clients-and-import.md#import-an-existing-tool-or-local-extension) and re-enter private credentials where requested. Existing apps keep their settings. |
| Use one browser or another MCP server from several apps | Choose a [tool](tools.md) or recipe. Review the offered operations and any optional [resources and prompts](mcp-content.md). Share each operation separately. |
| Search a read-only MCP or API tool alongside other accounts | Use [Map to account](tool-mappings.md). The app must also have **Allow** on the underlying tool. This gives it the full tool response, including fields the mapping omits. |
| Ask another agent, compare models or choose a different profile | Choose an [ACP agent](agents.md), [model provider or A2A endpoint](providers.md). Set [usage limits](budgets.md) before sharing. Each profile has its own credentials and review policy. |
| Find a published agent or server | Choose [MCP Registry or ACP Registry](directories.md). Check the publisher and exact distribution. A registry search cannot verify a package or authorize it to run. |
| Bring a local skill or a desktop extension | Choose [Agent skill or Desktop extension](extensions.md). Inspect the file, digest and launch details. A skill returns the saved instruction text. Only supported extensions with reviewable launch settings can run. |
| Work with an HTTP service that has no MCP server | [Build a connector or import OpenAPI](api-builder.md). Select named operations. Changes and outgoing webhooks always need review. |
| Receive a notification while settings are closed | Create an [Event inbox](events.md). Configure a local sender with the displayed key and choose which arrivals should be flagged. A delivery cannot trigger an agent or send a message. |
| Move selected settings to another computer | Use [Transfer setup](transfer-setup.md). The encrypted file leaves grants, authorizations and task history behind. For recovery of the same installation keep a [separate backup](operations.md). |

## Paste or select

- Paste a clean HTTPS address for a hosted MCP server, A2A agent or OpenAPI description. Choose the matching protocol and verify the hostname. Use the separate authentication fields for credentials.
- Paste a supported client configuration or an OpenAPI 3 document. Use a copy without secrets. Do not paste a sign-in token in search.
- Paste an absolute path to a file or folder on the computer running Hitch. Review the suggested action. Choose the file again if prompted. Selecting a local executable for an agent, MCP server or fixed JSON command requires trust in the program and all arguments.

## What a setup recipe covers

The [searchable catalogue](https://withhitch.vercel.app/docs/#library) includes 18 client choices, 62 account choices, 27 agent and provider choices, 11 other connection methods and 35 recipes. The 153 entries include overlapping roles, generic protocols and different ways of using the same service. The local **Add connection** picker keeps the 18 clients in **Connect app**. Some options require a local live installation. A recipe pre-fills supported settings. Service availability, sign-in rights, tools and billing depend on the provider.

- **Hosted MCP.** Figma, Canva, Framer, Vercel, Netlify, Cloudflare, Railway, Supabase, Postman, Sentry, monday.com, ClickUp, Zoom, Intercom, HubSpot, Salesforce, Shopify · Shop, Make, Pipedream, Zapier and n8n. Zoom and HubSpot need separate registered clients. Supply your instance URL for n8n. Confirm [Pipedream's hosted address](https://mcp.pipedream.com/configuration) and retry later if its authorization server is unavailable. Shop exposes public catalogue tools, without Shopify store administration. Start with the [server sign-in and troubleshooting steps](tools.md).
- **Local programs.** Playwright, Filesystem, Azure DevOps, Supabase · local, Firebase, Convex, Adobe Express Developer, Docker MCP Gateway and AWS. Verify the exact launch command, prerequisites, publisher, environment and account. Package runners can download software. A browser can reach network services. Filesystem and infrastructure servers can change data even with account writes turned off.
- **Account shortcuts.** Obsidian uses a selected folder. iCloud Mail, Calendar and Contacts use [IMAP, CalDAV or CardDAV](account-sources.md) where supported. Supply the full collection address for DAV. Hitch cannot discover an entire iCloud account from an Apple ID.
- **Telegram Bot.** The [API recipe](api-builder.md) offers three bot lookups. It does not import personal messaging history. For other messaging services, check the [scope of each connector](account-sources.md#projects-and-conversations).

## Share and verify

1. Save the new connection privately. A new identity never inherits the access of an old one.
2. Open **App access** and select one app. Grant only the needed operations. Choose **Ask every time** where you need to review task content. For an ACP agent, allow its specific tools separately. These choices do not restrict privileges an external program already has.
3. Close settings and leave the tray service running. Ask your app “List the accounts, agents, models and tools I can use through Hitch. Tell me which ones need approval.” Reconnect the client if it caches discovery.
4. Try one read and ask for its source link. For a task needing review, approve the exact request in **Activity**, then ask the original app to check that task ID. If something fails, inspect the status before retrying. An external action may already have started.
5. Verify a second app with a smaller grant. Revoking that grant leaves the first app's setup intact. If the provider itself was compromised, revoke its credential at the provider as well.

See the [verification report](../TEST-RESULTS.md) for the difference between tested workflows, public metadata checks, local fixtures and unverified account access.
