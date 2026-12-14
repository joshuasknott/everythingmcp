"""Read-only provider adapters. Provider-native IDs must round-trip exactly."""
from datetime import datetime, timezone
import html
import re

from .provider import api, item, query, segment, ProviderError


def require(value, pattern=r"[a-zA-Z0-9_-]+"):
    if not isinstance(value, str) or len(value) > 512 or not re.fullmatch(pattern, value):
        raise ProviderError("Invalid provider item ID")
    return value


def iso(seconds):
    return datetime.fromtimestamp(float(seconds), timezone.utc).isoformat()


class ReadOnly:
    def action(self, *_):
        raise ProviderError("This connector only supports search and read")


class Microsoft(ReadOnly):
    base = "https://graph.microsoft.com/v1.0"

    def identity(self, token):
        user = api(self.base, "/me", token)
        return user["id"] + " / " + user.get("userPrincipalName", "")

    def page(self, token, path, cursor, prefix):
        if cursor:
            if not cursor.startswith(self.base + prefix):
                raise ProviderError("Unexpected Microsoft page link")
            path = cursor[len(self.base):]
        data = api(self.base, path, token)
        return data["value"], data.get("@odata.nextLink")


class OneDrive(Microsoft):
    def convert(self, file):
        folder = "folder" in file
        detail = file.get("description") or (file.get("file") or {}).get("mimeType", "")
        return item(file["id"], file["name"], detail, file.get("lastModifiedDateTime"),
                    "folder" if folder else "file", url=file.get("webUrl"),
                    _containers=[(file.get("parentReference") or {}).get("id")])

    def search(self, token, q, cursor):
        suffix = "search(q='" + segment(q.replace("'", "''")) + "')" if q else "children"
        files, nxt = self.page(token, "/me/drive/root/" + suffix + "?$top=15", cursor, "/me/drive/")
        return [self.convert(f) for f in files if not f.get("remoteItem")], nxt

    def read(self, token, native):
        ident = require(native, r"[A-Za-z0-9_!-]+")
        # Download URLs are pre-authenticated. Never relay them or follow redirects.
        file = api(self.base, "/me/drive/items/" + segment(ident), token)
        if file.get("remoteItem"):
            raise ProviderError("Shared remote items are outside this drive")
        result = self.convert(file)
        result["summary"] = (result["summary"] + "\nSize in bytes: " + str(file.get("size", "unknown"))
                             + "\nOpen in OneDrive to view the file.").strip()
        return result


class Teams(Microsoft):
    """Page through chat conversations and filter the last 20 messages in each."""
    @staticmethod
    def convert(chat_id, message):
        text = message.get("body") or {}
        body = text.get("content", "")
        if text.get("contentType") == "html":
            body = html.unescape(re.sub("<[^>]+>", " ", body)).strip()
        sender = ((message.get("from") or {}).get("user") or {}).get("displayName", "Teams")
        return item(chat_id + "/" + message["id"], "Chat with " + sender, body,
                    message.get("createdDateTime"), "chat", sender=sender, url=message.get('webUrl',''),
                    _containers=[chat_id])

    def search(self, token, q, cursor):
        chats, nxt = self.page(token, "/me/chats?$top=4", cursor, "/me/chats?")
        batch = []
        for chat in chats[:4]:
            cid = require(chat["id"], r"[a-zA-Z0-9_:@.-]+")
            messages = api(self.base, "/me/chats/" + segment(cid) + "/messages?$top=20", token)
            for message in messages["value"]:
                if message.get("messageType") == "message":
                    row = self.convert(cid, message)
                    if q.casefold() in (row["title"] + " " + row["summary"]).casefold():
                        batch.append(row)
        return batch, nxt

    def read(self, token, native):
        cid, _, mid = native.partition("/")
        require(cid, r"[a-zA-Z0-9_:@.-]+")
        require(mid)
        if cid in (".", ".."):
            raise ProviderError("Invalid chat ID")
        return self.convert(cid, api(self.base, "/chats/" + segment(cid) + "/messages/" + mid, token))


class Slack(ReadOnly):
    base = "https://slack.com/api"

    def call(self, token, method, args):
        data = api(self.base, "/" + method + query(args), token)
        if not data.get("ok"):
            raise ProviderError("Slack request failed. Verify user token and channel permissions.")
        return data

    def identity(self, token):
        user = api(self.base, "/auth.test", token, "POST", {})
        if not user.get("ok") or user.get("bot_id"):
            raise ProviderError("Slack requires a user token with search access")
        return user["team_id"] + " / " + user["user_id"]

    @staticmethod
    def convert(channel, msg):
        ts = msg["ts"]
        return item(channel + "/" + ts, "Message in " + channel, msg.get("text"), iso(ts),
                    "chat", sender=msg.get("user", ""), url=msg.get('permalink',''), _containers=[channel])

    def search(self, token, q, cursor):
        page = int(cursor or 1)
        args = {"query":q or "from:me", "count":15, "page":page, "sort":"timestamp"}
        messages = self.call(token, "search.messages", args)["messages"]
        batch = [self.convert(m["channel"]["id"], m) for m in messages["matches"]]
        return batch, str(page+1) if page < messages.get("paging", {}).get("pages", 1) else None

    def read(self, token, native):
        channel, _, ts = native.partition("/")
        require(channel)
        require(ts, r"\d+\.\d+")
        rows = self.call(token, "conversations.history",
                         {"channel":channel, "latest":ts, "limit":1, "inclusive":"true"})["messages"]
        if not rows or rows[0]["ts"] != ts:
            raise ProviderError("Message not in channel history. Thread-only replies are unavailable.")
        return self.convert(channel, rows[0])


class Notion(ReadOnly):
    base = "https://api.notion.com/v1"
    headers = {"Notion-Version":"2025-09-03"}

    def identity(self, token):
        user = api(self.base, "/users/me", token, headers=self.headers)
        return user["id"] + " / " + ((user.get("bot") or {}).get("workspace_name") or "Notion")

    @staticmethod
    def text(rich):
        return "".join(t.get("plain_text", "") for t in rich)

    def convert(self, page):
        title = next((v["title"] for v in page.get("properties", {}).values() if v.get("type") == "title"), [])
        return item(page["id"], self.text(title), "", page.get("last_edited_time"), "page", url=page.get("url"))

    def search(self, token, q, cursor):
        args = {"page_size":15, "filter":{"property":"object","value":"page"}}
        if q:
            args["query"] = q
        if cursor:
            args["start_cursor"] = cursor
        data = api(self.base, "/search", token, "POST", args, self.headers)
        return [self.convert(page) for page in data["results"]], data.get("next_cursor")

    def read(self, token, native):
        page = require(native, r"[0-9a-fA-F-]{32,36}")
        result = self.convert(api(self.base, "/pages/" + page, token, headers=self.headers))
        data = api(self.base, "/blocks/" + page + "/children?page_size=100", token, headers=self.headers)
        lines = [self.text(b[b["type"]].get("rich_text", [])) for b in data["results"] if b.get("type") in b]
        result["summary"] = "\n".join(filter(None, lines))
        result["partial"] = data.get("has_more", False) or any(b.get("has_children") for b in data["results"])
        return result


class Linear(ReadOnly):
    fields = "id identifier title updatedAt url"

    def call(self, token, document, **variables):
        headers = {"Authorization":token} if token.startswith("lin_api_") else {}
        response = api("https://api.linear.app", "/graphql", token, "POST",
                       {"query":document,"variables":variables}, headers)
        if response.get("errors") or not response.get("data"):
            raise ProviderError("Linear request failed. Verify workspace access.")
        return response["data"]

    def identity(self, token):
        viewer = self.call(token, "{viewer{id name}}")["viewer"]
        return viewer["id"] + " / " + viewer["name"]

    @staticmethod
    def convert(issue):
        return item(issue["id"], issue["identifier"] + " " + issue["title"], issue.get("description"),
                    issue["updatedAt"], "issue", url=issue["url"])

    def search(self, token, q, cursor):
        doc = ("query($q:String!,$cursor:String){issues(first:15,after:$cursor,"
               "filter:{title:{containsIgnoreCase:$q}}){nodes{" + self.fields +
               "} pageInfo{hasNextPage endCursor}}}")
        rows = self.call(token, doc, q=q, cursor=cursor)["issues"]
        page = rows["pageInfo"]
        return [self.convert(i) for i in rows["nodes"]], page["endCursor"] if page["hasNextPage"] else None

    def read(self, token, native):
        doc = "query($id:String!){issue(id:$id){" + self.fields + " description}}"
        return self.convert(self.call(token, doc, id=require(native))["issue"])


class GitLab(ReadOnly):
    base = "https://gitlab.com/api/v4"

    def identity(self, token):
        user = api(self.base, "/user", token)
        return str(user["id"]) + " / " + user["username"]

    @staticmethod
    def convert(issue):
        return item(str(issue["project_id"]) + "#" + str(issue["iid"]), issue["title"],
                    issue.get("description"), issue.get("updated_at"), "issue", url=issue["web_url"],
                    _containers=[str(issue["project_id"])])

    def search(self, token, q, cursor):
        page = int(cursor or 1)
        args = {"scope":"all", "per_page":15, "page":page, "order_by":"updated_at"}
        if q:
            args["search"] = q
        else:
            args["scope"] = "assigned_to_me"
        issues = api(self.base, "/issues" + query(args), token)
        return [self.convert(i) for i in issues], str(page+1) if len(issues)==15 else None

    def read(self, token, native):
        project, issue = require(native, r"[1-9]\d*#[1-9]\d*").split("#")
        return self.convert(api(self.base, "/projects/" + project + "/issues/" + issue, token))


class Stripe(ReadOnly):
    base = "https://api.stripe.com/v1"

    def identity(self, token):
        if not token.startswith("rk_"):
            raise ProviderError("Use a restricted Stripe key with account and invoice read access")
        account = api(self.base, "/account", token)
        return account["id"] + (" / test" if token.startswith("rk_test_") else " / live")

    @staticmethod
    def convert(invoice):
        title = "Invoice " + (invoice.get("number") or invoice["id"])
        summary = f"{invoice['status']} · {invoice['amount_due']} {invoice['currency'].upper()} (minor units)"
        return item(invoice["id"], title, summary, iso(invoice["created"]), "invoice")

    def search(self, token, q, cursor):
        args = {"limit":30}
        if cursor:
            args["starting_after"] = cursor
        data = api(self.base, "/invoices"+query(args), token)
        rows = [self.convert(i) for i in data["data"]]
        results = [r for r in rows if q.casefold() in (r["title"]+" "+r["summary"]).casefold()]
        return results, rows[-1]["native_id"] if rows and data.get("has_more") else None

    def read(self, token, native):
        return self.convert(api(self.base, "/invoices/" + require(native, r"in_[A-Za-z0-9]+"), token))


READ_ONLY = {"onedrive":OneDrive(), "teams":Teams(), "slack":Slack(), "notion":Notion(),
             "linear":Linear(), "gitlab":GitLab(), "stripe":Stripe()}
