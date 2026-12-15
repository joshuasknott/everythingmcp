# Separate sign-ins and office accounts

In local Hitch, choose **Accounts → Add account** and search for the service. Each tile is an independent account with its own scope, token, label and grant. Adding a spreadsheet reader does not let an app use a connected inbox. OAuth and manual tokens remain separate options. Existing accounts continue using their original sign-in after an upgrade.

## Three inboxes, three projects

1. In each Google project, enable the API you will use and add the exact callback that Hitch displays to an OAuth web client. For Microsoft, register the displayed callback in Entra. For GitHub, use an OAuth app with the matching callback.
2. Choose **Add a sign-in application**. Enter the ID and secret or select a Google client JSON. Check the name, save and select it. The file picker extracts only the two values and an optional label. Hitch ignores endpoints in the file. The client credentials are encrypted on this installation.
3. Choose an account label such as Work, University or Personal. Check the requested scopes, continue and choose that identity on the provider's own consent screen. Repeat per account. To use a different Google account with a single-user Personal project, create a separate eligible project for that identity.
4. In App access, give each app only the accounts and operations it needs. You can grant search without message or file contents. A read grant also permits previews in search results. Include the label or account ID when more than one account could be meant.

The original installation default stays available when configured. A named application is pinned to the account during sign-in. Refresh never falls back to a different application. Disconnect its accounts before removing a named application. Removing local credentials leaves the provider's project intact. A manually pasted token needs replacement when it expires.

## Read limits

These local readers use the [Google service scopes](https://developers.google.com/identity/protocols/oauth2/scopes) or [Microsoft Graph delegated permissions](https://learn.microsoft.com/en-us/graph/permissions-reference) listed on the consent screen. Enable each Google API in its project. Your organization can require administrative consent or block a service.

| Reader | Search and read |
| --- | --- |
| [Docs](https://developers.google.com/workspace/docs/api/reference/rest/v1/documents/get), [Sheets](https://developers.google.com/workspace/sheets/api/reference/rest/v4/spreadsheets.values/batchGet) and [Slides](https://developers.google.com/workspace/slides/api/reference/rest/v1/presentations/get) | Enable the matching service and Drive. Search names by file type through Drive metadata. Read document bodies in [tab order](https://developers.google.com/workspace/docs/api/how-tos/tabs), including child tabs. Sheets reads formatted values in up to A1 to Z200 of the first five tabs. Chart-only and [external data tabs](https://developers.google.com/workspace/sheets/api/reference/rest/v4/spreadsheets/sheets) are skipped and the result is marked truncated. Slides reads text in presentation order. |
| [Google Contacts](https://developers.google.com/people/api/rest/v1/people.connections/list) | Saved contacts from the People API, including names, organization, email and phone. The reader requests the saved-contact source only. A missing name appears as **Unnamed contact**. Email and phone fields stay out of search-only results. |
| [Google Tasks](https://developers.google.com/workspace/tasks/reference/rest/v1/tasks/list) and [Chat](https://developers.google.com/workspace/chat/api/reference/rest/v1/spaces.messages/list) | Page through one list or joined space at a time. The next cursor continues within the list or moves to the next one. |
| [Meet](https://developers.google.com/workspace/meet/api/reference/rest/v2/conferenceRecords/list) | Conference record IDs, spaces and times. Recordings and transcripts have separate permissions and are excluded. |
| [YouTube](https://developers.google.com/youtube/v3/docs/playlistItems/list) | Uploads playlist for your channel, descriptions and video links. |
| [Outlook Calendar](https://learn.microsoft.com/en-us/graph/api/user-list-events?view=graph-rest-1.0) and [To Do](https://learn.microsoft.com/en-us/graph/api/todotasklist-list-tasks?view=graph-rest-1.0) | Primary calendar events including recurring series, or tasks from one list at a time. |
| [SharePoint](https://learn.microsoft.com/en-us/graph/api/site-search?view=graph-rest-1.0) and [OneNote](https://learn.microsoft.com/en-us/graph/api/onenote-list-pages?view=graph-rest-1.0) | Work or school site discovery, description and URL, or note title search and plain text reads. |
| [Word, Excel and PowerPoint](https://learn.microsoft.com/en-us/graph/api/driveitem-search?view=graph-rest-1.0) | OneDrive files matching the extension, up to 12 MB. Read stored text and cell values. Macros, formulas and embedded files never run. No workbook recalculation or rendering. |

A search can return no matches and still have a cursor. Continue with the same query and the cursor for that account. Check the returned per-account status before treating a search as complete. When Drive reports an incomplete search, Hitch marks the account unavailable for that search. If the provider returns a different item ID on read, repeat the search. Records may be clipped at 100,000 characters. Use the source link for exact formatting and attachments. Real account sign-ins are required to verify service access, session lifetime and organization-specific rules.

Microsoft provides a temporary [preauthenticated download address](https://learn.microsoft.com/en-us/graph/api/driveitem-get-content?view=graph-rest-1.0) for individual files. Hitch downloads only over HTTPS from supported Microsoft file hosts, omits the Graph token and refuses redirects. If a link expires or a tenant uses an unsupported download host, use the ordinary web link to open the file.
