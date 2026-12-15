# Search an installed tool as an account

Use **Tools → Map to account** on an installed MCP server or OpenAPI source. This creates a new, private, read-only account. Existing grants and profile defaults stay unchanged. Use the same Hitch search from your chosen app to combine those records with your other accounts.

Only OpenAPI **GET** operations and MCP tools explicitly marked read-only without a destructive hint qualify. A server’s annotation is a claim by its publisher. Verify the service before sharing. Older MCP connections saved without those annotations need a fresh installation if you want to map them.

## Choose who can access the records

In **App access**, grant the new account’s **Search** or **Read** permission and choose **Allow** on the corresponding tool for that app. Both are required for each operation. **Ask** keeps mapped calls disabled. No shared agent receives access automatically.

**Allow also lets the app invoke the tool directly and obtain its full response.** A field mapping controls what appears in account search. It cannot restrict direct tool access, fix the app to a particular query, or reduce the permissions of the original credential. Use separate source credentials with appropriate service-side restrictions. If you need to approve every call, keep the tool on **Ask** and use it directly.

## Example with support tickets

Suppose a search tool accepts a text query named `q` and returns the following JSON.

```json
{
  "response": {
    "items": [
      {
        "id": 42,
        "title": "Checkout failed",
        "body": "The order timed out after payment.",
        "nested": {"sender": "Sam"},
        "href": "https://support.example/tickets/42"
      }
    ]
  },
  "next": 2
}
```

1. Choose an account name and a distinct identity, such as **Support** and **Work support desk**. These labels appear on every result. Verify the signed-in identity on the original source.
2. Choose the search tool and select **q** as the query argument. Set **Results list** to `response.items`. Use `$` for an array at the root.
3. Set the item ID, title, snippet, source URL and sender fields to `id`, `title`, `body`, `href` and `nested.sender`. Field paths start inside one result. If the tool accepts an optional page number, select the **page** cursor argument and set **Next cursor from root** to `next`. You can supply other scalar inputs as JSON, for example `{"limit":5}`.
4. For search alone, leave **Read tool** on **Search only**. To read a ticket, choose a second tool on the same source that accepts the item ID. Select its ID argument and the response location, such as `entry` for `{"entry":{"id":42,"title":"Checkout failed","body":"..."}}`. Select ID, title and body fields. Hitch checks the returned ID before delivering the record.
5. Review the field selections and save. No tool runs during setup. Share the account and matching tools as described above. Ask your app to search Support for checkout failures, open ticket 42 and quote the relevant text.

## What Hitch returns

- Each item carries its mapped account ID, label, identity, provider and native ID. Search-only access gives item metadata. Snippets and HTTPS links require read access to the account and the read tool. Only simple public HTTPS links without credentials, query strings, fragments or escaped paths are included.
- Tools must return a JSON object or array, either as structured content or JSON text. Select fields with dots, using a numeric index for an array member. Hitch accepts up to 100 records per page. Page cursors are encrypted, expire after an hour and are bound to this app, account and query.
- Search inputs must be text. Read IDs and optional cursor inputs can be text or integers. Fixed inputs can use text, integers and booleans. Put credentials on the installed source. Mappings cannot execute expressions, select arbitrary response blobs, create proposals or send writes.
- Changing access or removing the source stops future use. Hitch checks the live grant again before release and withholds a result if access changed mid-call. Removing a source leaves dependent mappings unavailable. A new source has new tool IDs. Disconnect and remap affected accounts, then grant access explicitly.
- The owner connection check validates installed definitions without contacting a provider. It cannot establish the service’s current identity, availability or result format. Mappings are tied to local source IDs and stay out of portable setup packages.

The automated checks in `tests/test_tool_mappings.py` use a temporary OpenAPI service on loopback and a separate stdio MCP process. `tests/test_mapping_setup.py` covers the setup, error correction and confirmation screens in Chromium at desktop and mobile widths.
