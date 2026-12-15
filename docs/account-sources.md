# Connect an account, collection or library

Open **Accounts → Add account** in the local live service. Find a connector by name or category, enter a label and select **Review account**. Verify the exact destination before sharing a credential. Choose **Verify and connect**. The new account stays private until you choose it for an app under **App access**. Closing the window leaves the connection available to authorized clients.

Each account gets a new ID, its own encrypted settings and its own permissions. Use distinct labels such as **Work invoices** and **University library**. To replace an expired manual credential, disconnect the account, add it again and grant access explicitly. Existing grants cannot follow a replacement. These connectors are local-only. They do not expand existing team or remotely hosted installations.

In your app, ask “Find reports about shipping delays in Work invoices and University library. Read the first matching record in each, quote the relevant lines and show the source.” Check the account label, identity, native item ID and source link where available. File paths, database addresses and credentials stay out of account lists. Search-only access excludes snippets and source links. A search can return an empty page with a continuation cursor when a connector filters locally. Continue that account with its cursor and the original query. Cursors expire after an hour and stay bound to the app grant, account and query.

Grant search access carefully. Search terms go to the selected providers. An unscoped search includes every account shared for search with the app, including public indexes. Use a separate app grant for sensitive work or select explicit account IDs. Limit the provider credential at the source as well. A key labeled read-only in Hitch can still have broader permissions elsewhere.

## Mail

**IMAP mail** opens one folder over [implicit TLS](https://www.rfc-editor.org/rfc/rfc8314.html) on port 993. Set its host, email login, provider-issued app password and an ASCII folder name such as INBOX. The server must support password authentication. For providers requiring OAuth, use the dedicated provider connection where available. Hitch uses [read-only mailbox selection and BODY.PEEK](https://www.rfc-editor.org/rfc/rfc9051.html). Searches use the server’s text search. Reads expose the preferred text part from up to 256 KiB of the original message. Attachments are excluded. An item ID binds the mailbox UID validity, message UID and content digest. A replaced mailbox requires a new connection.

**IMAP with SMTP replies** is a separate optional connection available only when live writes are enabled. Enter the SMTP submission host and its app password for the same email login. Verification logs into both services without sending. The SMTP server must support implicit TLS on port 465. Login alone cannot prove that the server permits that sender address. Hitch does not add a separate Sent folder copy.

1. Share that connection with an app and grant read and reply access explicitly.
2. Ask the app to propose a reply to one exact message. Check the account, original sender, proposed recipient and full body in the owner window. The sole recipient is a single valid Reply-To address or the original From address. No reply-all, extra recipients or attachments are supported.
3. Approve or reject the held reply. Hitch reads the original again before sending and checks its content, recipient, grant and expiry. A changed message, multiple reply targets, missing Message-ID, another account’s address, an incomplete message or a revoked grant blocks sending. A server disconnect after submission can leave delivery uncertain. Check the provider before drafting another reply.

## Calendars and address books

Use the direct HTTPS collection URL, username and app password from your provider. Connect each calendar or address book separately. Hitch verifies the [DAV collection](https://www.rfc-editor.org/rfc/rfc4918.html), lists direct members and requests only those exact names. It refuses redirects, external hosts and paths outside the selected collection. Search examines up to 15 entries per page. Subcollections and automatic principal discovery are outside this scope.

- [CalDAV](https://www.rfc-editor.org/rfc/rfc4791.html) reads event titles, times, organizer, status, recurrence rules, location and description. Times keep the supplied time zone. A series appears once. Multiple event components are marked partial and individual recurrences are not expanded.
- [CardDAV](https://www.rfc-editor.org/rfc/rfc6352.html) reads formatted names, organization, job title, email addresses, phone numbers, postal addresses and notes. Photos and attachments are excluded.

## Local files

Choose a dedicated folder of up to 10,000 entries. Every current and future eligible file directly inside the folder becomes available under that account. Move out anything you do not want to share first. Only UTF-8 `.txt`, `.md`, `.rst`, `.csv` and `.tsv` files up to 512 KiB qualify. Search examines file names and the first 100,000 text characters. A truncated read has `partial: true`. Hidden entries, links, nested folders, binary files and network shares on Windows are excluded. Use the exact file name as the native item ID. If you replace the folder itself, connect it again.

## Cloud files

Search by file name in Dropbox and Box or by object key in S3. Reads extract UTF-8 text and common text formats, including Markdown, CSV and JSON, plus Word, Excel and PowerPoint Open XML files up to 4 MB. Other formats and larger items return metadata and a link. Hitch does not issue public sharing links. Treat your source credentials as secrets and reconnect when they expire.

| Connector | Scope and setup |
| --- | --- |
| [Dropbox](https://developers.dropbox.com/dbx-file-access-guide) | Grant account_info.read, files.metadata.read and files.content.read on a dedicated token. Set a folder path such as `/Reports`. Use `/` for direct root files. Only direct files are included. Reads recheck the parent folder and downloaded revision. |
| [Box](https://developer.box.com/reference/get-folders-id-items) | Enter the folder ID from the URL and a read-only access token. Only direct files qualify. Hitch verifies the parent folder and requests the indicated version. A signed Box download URL stays inside Hitch and receives no OAuth header. |
| [Amazon S3](https://docs.aws.amazon.com/AmazonS3/latest/API/API_ListObjectsV2.html) | Enter the AWS region, standard bucket name without dots, expected owner account ID and one nonempty key prefix ending in `/`. Include a session token for temporary credentials. Restrict ListBucket and GetObject permissions to this prefix, including nested keys. Hitch signs requests using only these credentials and checks the object ETag before downloading. Provider fees can apply. |

## Databases

Each connection exposes one owner-selected projection. Apps can supply only search text, a page cursor or an exact item ID. The database login must have the minimum read permissions required for that scope. Search filters bounded pages of projected values inside Hitch. It never runs query text as SQL, a MongoDB expression or a Redis command. Use a dedicated dataset. Future records in the selected scope are included.

| Connector | Setup and scope |
| --- | --- |
| SQLite | Select a trusted, closed snapshot in rollback journal mode, up to 32 MiB. Use an ordinary table with one primary key and two text columns. Hitch works from an in-memory copy with a [restricted SQLite authorizer](https://www.sqlite.org/security.html). Close active writers before use. WAL, views, linked files, generated columns and the Hitch database are excluded. |
| PostgreSQL | Choose a schema, one base table, a single integer, UUID or text primary key and two text columns. Use a dedicated SCRAM-SHA-256 role. Hitch requests a [read-only transaction](https://www.postgresql.org/docs/current/sql-set-transaction.html) and a five-second statement limit. |
| MySQL | Use a MySQL 8 InnoDB table with an integer or text primary key and two text columns. Give the reader SELECT access to these columns. Hitch requests a [read-only transaction](https://dev.mysql.com/doc/refman/8.4/en/commit.html). |
| MongoDB | Choose one direct server, authentication database, collection and two ordinary top-level text fields. Use a read-only SCRAM-SHA-256 login. Results identify the key type with `oid:`, `int:` or `str:`. Use the complete ID when reading. |
| Redis | Use Redis 6 or later on a single server. Select a database and a dedicated prefix such as `articles:`. Keys and values must be UTF-8 strings. Use an ACL with PING, SELECT, SCAN, TYPE and GETRANGE. [SCAN](https://redis.io/docs/latest/commands/scan/) can repeat or miss keys while the dataset changes. Keep sensitive keys on a separate instance. |

Remote database connections use verified TLS by default. The only unencrypted option is a direct local service on `127.0.0.1`. URLs, multiple hosts, driver options and client-supplied queries are unsupported. Limit names to letters, digits and underscores, beginning with a letter or underscore. Reads return the first 100,000 characters of the chosen text or up to 100,001 bytes for Redis. The [isolated database workflow](../.github/workflows/database-accounts.yml) builds an installed package and runs it against four real services using generated, limited users on a disposable Linux runner.

## Projects and conversations

Use a dedicated credential with the narrowest available read permissions. Each connection checks the selected scope again on exact reads. Hitch filters bounded pages of visible text locally. Status changes or moved items can invalidate a search result.

| Connector | Scope and setup |
| --- | --- |
| [Todoist](https://developer.todoist.com/api/v1/) | One project, active task names, descriptions and due dates. Use the current API’s project ID and a personal or OAuth access token. |
| [Asana](https://developers.asana.com/reference/gettasksforproject) | One project by numeric ID. Tasks in multiple projects qualify only while they belong to that project. Names, notes, deadlines and links are available. |
| [Trello](https://developer.atlassian.com/cloud/trello/guides/rest-api/authorization/) | One board by full or short ID, with its open cards, descriptions, deadlines and links. Use an API key and separate read token. |
| [Jira Cloud](https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issue-search/) | One project key, with issue titles, reporters and description text. The connector fixes the project filter to its verified numeric ID. |
| [Confluence Cloud](https://developer.atlassian.com/cloud/confluence/rest/v2/api-group-page/) | Current pages in one space by numeric ID. Text reads omit embedded media, attachments and comments. |
| [Mattermost](https://docs.mattermost.com/api) | One regular team channel by 26-character ID. Public and private channels are supported. Direct messages and system posts are excluded. |
| [Matrix](https://spec.matrix.org/latest/client-server-api/) | One joined, unencrypted room. Enter the homeserver URL, the room ID beginning with `!` and an access token. Text, notice and emote events are supported. Hitch never requests device or encryption keys. |

For Jira and Confluence [Atlassian API tokens](https://support.atlassian.com/atlassian-account/docs/manage-api-tokens-for-your-atlassian-account/), enter the site’s own HTTPS address ending in `.atlassian.net` and your Atlassian account email. Select **Scoped** for a token with scopes. Hitch discovers the site ID without your token and uses the official Atlassian gateway. Select **Classic** for a token authorized directly against the site.

## Business and development

Each account below is read-only. Searches filter the selected fields locally, one provider page at a time. Hitch follows continuation IDs on the same API host and ignores pagination links supplied by the provider.

| Connector | What to authorize |
| --- | --- |
| [Airtable](https://airtable.com/developers/web/api/list-records) | Grant a personal access token `data.records:read` for one base. Enter the base, table and two text field IDs. Hitch requests those two columns on search and exact read. Linked records, attachments and other structured values are unsupported. |
| [Bitbucket Cloud](https://developer.atlassian.com/cloud/bitbucket/rest/api-group-pullrequests/) | Use an [Atlassian email and API token](https://support.atlassian.com/bitbucket-cloud/docs/using-api-tokens/) with account, repository and pull request read access. Enter the workspace and repository slugs. Results include open pull requests, descriptions, authors and links for that destination repository. |
| [Discord](https://docs.discord.com/developers/resources/message) | Use a dedicated bot with View Channel and Read Message History in one server text or announcement channel. Enable the Message Content intent and obtain approval if required. Empty content and system posts are skipped, so missing intent can leave search results empty. No direct messages, attachments or user tokens. |
| [WhatsApp Business](https://developers.facebook.com/docs/graph-api/reference/whats-app-business-account/message_templates/) | Give a Meta access token `whatsapp_business_management` for one business account. Only template IDs, names, languages, categories and review states are available. No chat history, template bodies, phone numbers or sending. |
| [Zendesk](https://developer.zendesk.com/api-reference/ticketing/tickets/tickets/) | Enter only the subdomain, your agent email and an API token. Search and read your own assigned ticket subjects, descriptions, status and update time. Reassignment prevents a later read. Comments and attachments are excluded. |
| [Zoom](https://developers.zoom.us/docs/api/meetings/) | Use a user-level OAuth token with profile, meeting list and meeting read permissions. Results include scheduled meetings you host, with topics, dates and durations. Join and start URL fields, meeting passwords, attendees and recordings are excluded. Reconnect when the token expires. |

## University

Use a token issued by your institution for API access. Browser sessions, passwords and cookies do not work here. If your institution does not offer an approved API credential, leave the service disconnected. Enter the institution’s own HTTPS address and one numeric course ID. Choose a material type for this connection. To share assignments and course material separately, add the course twice. No grades, student submissions, uploads or attachment downloads are supported.

| Connector | Required access and results |
| --- | --- |
| Brightspace (D2L) | Enter the course org unit ID and an OAuth access token. Hitch discovers the advertised LP and LE versions and checks [whoami](https://docs.valence.desire2learn.com/res/user.html) using own-profile access. Choose [assignments](https://docs.valence.desire2learn.com/res/dropbox.html) for folder instructions and due dates with `dropbox:folders:read`, or [course topics](https://docs.valence.desire2learn.com/res/content.html) for visible titles, module paths and availability with `content:toc:read`. Topic results link back to the LMS and are marked partial. |
| Canvas LMS | Allow the current user profile and either [assignments](https://developerdocs.instructure.com/services/canvas/resources/assignments) or [pages](https://developerdocs.instructure.com/services/canvas/resources/pages) for one course. Search page titles, then read the selected page text. Assignment results include instructions and deadlines where visible. |
| Moodle | Use an approved [REST web service token](https://docs.moodle.org/en/Web_services) with `core_webservice_get_site_info` plus `mod_assign_get_assignments` for assignment summaries or `core_course_get_contents` for activity summaries. If Moodle lives under a subdirectory, include that path in the site address. |

## Research

| Connector | What to expect |
| --- | --- |
| [arXiv](https://info.arxiv.org/help/api/user-manual.html) | Search phrases across indexed fields. An empty query lists recent submissions from the last 14 days. Results include the versioned identifier, abstract and abstract-page link. Hitch serializes requests and [waits three seconds between them](https://info.arxiv.org/help/api/tou.html). |
| [Crossref](https://www.crossref.org/documentation/retrieve-metadata/rest-api/) | Search bibliographic metadata. Read citation details by DOI, including the abstract when supplied. |
| [OpenAlex](https://help.openalex.org/api/authentication/) | Search public works and read bibliographic details and available abstracts. Anonymous use has a limited quota. Supplying a key can incur charges on its account. Verification makes a lookup. |
| [Zotero](https://www.zotero.org/support/dev/web_api/v3/basics) | Supply a dedicated read-only key and one numeric user or group library ID. Search titles and creators. Read citation fields and text notes. Attachment files are excluded. |

The public indexes give source metadata and links. Publisher downloads and sign-ins stay with the source. To repeat the three public checks without saved accounts, run `python -m scripts.check_research_accounts` from the project root in an installed environment. The script asks each index for “general relativity” and verifies the first exact result.

## Check account isolation from two apps

With the project dependencies installed, run the [account check](../scripts/check_source_story.py) from the repository root against a trusted CLI. This starts a separate broker on a temporary loopback port. It does not require the management window, your usual configuration or any login.

```sh
python scripts/check_source_story.py PATH_TO_HITCHCLI
python scripts/check_source_story.py PATH_TO_HITCHCLI --public-crossref
```

The default check stays local. Two separate Python MCP SDK processes receive different grants. The first can search Work and University folders and a SQLite snapshot. The second sees only University. Both are denied the Personal folder, even with its exact account ID. The test checks duplicate file names, account identity, selected columns, narrower searches, an unavailable folder and recovery. Revoking the second client returns HTTP 401 while the first continues reading. A hard broker restart preserves the first grant and the second client’s revocation. The script verifies source file hashes and modification times and checks there are no pending proposals.

The optional public check also connects an anonymous Crossref account to the first app. It makes an index availability check, searches for “general relativity” and reads one returned DOI, verifying its title, source link and originating account. No local document text, private search terms, keys or contact details are sent. The second app is denied the DOI read through Hitch. This exercises the public index and leaves publisher access, private cloud services, actual message delivery and agent execution untested.
