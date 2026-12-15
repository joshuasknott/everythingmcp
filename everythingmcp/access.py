"""Shared policy validation and result projection for dashboard and MCP clients."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import re
from .registry import validate_access, encode


LIMITS = {
    "github": ("Repositories", "owner/repository"),
    "gmail": ("Gmail label IDs", "INBOX, Label_1"),
    "outlook": ("Outlook folder IDs", "Folder ID"),
    "gdrive": ("Drive folder IDs", "Direct parent ID"),
    "onedrive": ("OneDrive folder IDs", "Direct parent ID"),
    "slack": ("Slack channel IDs", "C0123456789"),
    "teams": ("Teams chat IDs", "Exact chat ID"),
    "gitlab": ("GitLab project IDs", "12345"),
}
OPERATIONS = ("search", "read", "reply", "comment")


def validate_policy(db, accounts, permissions, restrictions=None, duration=0, access=None):
    access = validate_access(db, access)
    if (not all(isinstance(v, list) and all(isinstance(x, str) for x in v)
                for v in (accounts, permissions))
            or bool(accounts) != bool(permissions) or not (accounts or access)):
        raise ValueError("Choose accounts and permissions")
    providers = dict(db.execute("SELECT id,provider FROM accounts"))
    if not set(accounts) <= providers.keys() or not set(permissions) <= set(OPERATIONS):
        raise ValueError("Unknown account or operation")
    if "read" not in permissions and {"reply", "comment"}.intersection(permissions):
        raise ValueError("Proposals require read access to verify their target")
    if type(duration) is not int or not 0 <= duration <= 365 * 86400:
        raise ValueError("Choose a duration of up to one year in seconds, or zero for no expiry")
    if restrictions is None:
        restrictions = {}
    if not isinstance(restrictions, dict) or not restrictions.keys() <= set(accounts):
        raise ValueError("Restrictions must belong to selected accounts")
    limits = {}
    for account, entries in restrictions.items():
        provider = providers[account]
        if provider not in LIMITS or not isinstance(entries, list) or not 1 <= len(entries) <= 100:
            raise ValueError("Choose between 1 and 100 supported identifiers per account")
        values = set()
        for entry in entries:
            if not isinstance(entry, str) or not re.fullmatch(r"[!-~]{1,512}", entry) or "," in entry:
                raise ValueError("Use exact IDs separated by commas")
            if provider == "github":
                if not re.fullmatch(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+", entry) or entry.split("/")[1] in (".", ".."):
                    raise ValueError("Use owner/repository for GitHub")
                entry = entry.lower()
            values.add(entry)
        limits[account] = sorted(values)
    return dict(accounts=list(dict.fromkeys(accounts)), permissions=list(dict.fromkeys(permissions)),
                restrictions=limits, duration=duration, access=access)


def new_grant(db, grant_id, name, digest, policy, origin):
    db.execute(
        """INSERT INTO grants(id,name,digest,accounts,permissions,restrictions,ends_at,origin,created_at,access,receipts)
           VALUES(?,?,?,?,?,?,unixepoch()+NULLIF(?,0),?,unixepoch(),?,1)""",
        (grant_id, name, digest, json.dumps(policy["accounts"]), json.dumps(policy["permissions"]),
         json.dumps(policy["restrictions"]), policy["duration"], origin, encode(policy.get("access", {}))),
    )


def decode_grant(row):
    return {"id": row["id"], "ends_at": row["ends_at"], "receipts": bool(row["receipts"]),
            **{key: json.loads(row[key]) for key in ("accounts", "permissions", "restrictions", "access")}}


def allowed_item(grant, account, item):
    limits = grant["restrictions"].get(account["id"])
    if limits is None:
        return True
    if account["provider"] == "github":
        return item["native_id"].partition("#")[0].lower() in limits
    parents = item.get("_containers")
    return isinstance(parents, list) and any(isinstance(x, str) and x in limits for x in parents)


def search_result(item, *, can_read=False):
    # A provider preview can contain an entire short message. Only include
    # snippets when read permission also applies to this specific account.
    result = {k: item[k] for k in ("native_id", "title", "kind", "date", "sender", "untrusted") if k in item}
    snippet = item.get("_snippet")
    result["summary"] = snippet[:220] if can_read and isinstance(snippet, str) else ""
    if can_read and isinstance(item.get('url'), str) and item['url'].startswith('https://'):
        result['url'] = item['url']
    return result


def sort_key(item):
    raw = item.get("date", "")
    try:
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError:
            dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except (ValueError, TypeError, OverflowError, OSError):
        return float("-inf")
