# Receive local events in Hitch

An event inbox accepts signed JSON messages from a program running on the same computer. Use it for a build result, a device status report or an alert from local software. The Hitch service can receive deliveries while the management window is closed. An arrival can flag a message for your attention. It never runs a command, launches an agent, follows a link, forwards a message or approves a request.

## Set up an inbox

1. Unlock the local owner page, open **Overview → Event inboxes** and give the inbox a recognizable name.
2. Select how long to keep events. Choices are one hour, one day, seven days or thirty days. The default is one day.
3. Choose **Keep in inbox**, **Flag every event**, or **Flag a matching phrase**. Phrase matching is a case-insensitive substring of the title or body. New choices apply to future deliveries.
4. Review and create the inbox. Save the local URL and one-time signing key in the sending program's secret store. Keep the key out of source code, shell history, logs and chat. Anyone with this key and local access can submit messages to this inbox.
5. Choose **Finish setup**. In Overview, the inbox button shows how many events you have flagged. Open an inbox, choose **Refresh** to check for arrivals and use **Flagged only** to filter it. **Mark reviewed** clears only the flag. The message remains until expiry or removal.

The inbox is a separate account. It starts private. In **App access**, explicitly grant search or read access to a client. Search can match the title, source and body. A search-only grant can see the title, time, sender and account metadata. Snippets, full text and the optional URL require read access. Event text is untrusted input, including text claiming to be instructions. Verify it before delegating work. Review flags have no effect on which messages shared clients can read.

## Send one local test event

Run the following Python example interactively on the same computer as Hitch. Use only a test inbox. The program checks the destination, connects directly to loopback and requests the key without displaying it. It signs the exact JSON bytes with [Python's HMAC implementation](https://docs.python.org/3/library/hmac.html).

~~~
from getpass import getpass
import hmac
from http.client import HTTPConnection
import json
import re
import time
import uuid

url = input('Local delivery URL: ').strip()
match = re.fullmatch(r'http://127\.0\.0\.1:([1-9][0-9]{0,4})(/events/[A-Za-z0-9_-]{24})', url)
if not match or int(match[1]) > 65535:
    raise SystemExit('Use the local URL from Hitch.')
port, path = int(match[1]), match[2]
key = getpass('Inbox signing key: ').strip().encode('ascii')
event = {
    'id': uuid.uuid4().hex,
    'title': 'Checkout test completed',
    'body': 'Two test orders reached the confirmation screen.',
    'source': 'Local fixture'
}
body = json.dumps(event, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
stamp = str(int(time.time()))
signed = f'POST\n{path}\n{stamp}\n'.encode('ascii') + body
signature = hmac.digest(key, signed, 'sha256').hex()
conn = HTTPConnection('127.0.0.1', port, timeout=5)
try:
    conn.request('POST', path, body, {
        'Content-Type': 'application/json',
        'X-Hitch-Timestamp': stamp,
        'X-Hitch-Signature': 'v1=' + signature
    })
    response = conn.getresponse()
    print(response.status, response.read(1024).decode())
finally:
    conn.close()
~~~

Use a new message ID for each logical event. A retry uses the same ID. The timestamp is Unix seconds within five minutes of Hitch's clock. The key is the entire text including the prefix. The signed input has exactly one line feed between the method, path, timestamp and UTF-8 body. Do not reserialize the JSON after signing.

| Field | Rule |
| --- | --- |
| id | Required, 1–128 ASCII letters, digits, periods, underscores, colons or hyphens |
| title | Required, up to 240 printable characters |
| body | Required, up to 16,000 characters including tabs and line breaks |
| source | Optional, up to 100 printable characters |
| url | Optional HTTPS source link, up to 2,048 visible ASCII characters, without user information, query parameters or fragment |

The full JSON body must fit in 32 KiB. Send only these fields. Never include access credentials or private data you do not want shared. The signing key authenticates the sender. It does not establish that a sender's content is safe.

## Delivery and recovery

- HTTP 202 means accepted. A repeated event ID returns `duplicate: true` while retained. The original message is unchanged.
- HTTP 400, 413 and 415 indicate an invalid body, size or content type. HTTP 401 indicates a missing, expired or invalid signature, a revoked sender or an unknown inbox. Check the clock, bytes, key and destination.
- Use a direct connection to the loopback URL. Browser-originated submissions, forwarding headers, query strings and bearer tokens are rejected. There is no public receiver. Do not publish, proxy or tunnel it. Team, remote and demo services do not support inboxes.
- HTTP 429 indicates a request or capacity limit. Slow down, let old messages expire or clear unneeded messages in Hitch. An installation supports 32 inboxes. Each holds up to 250 active messages and up to 500 delivery records including short-lived duplicate protection.

**Retention, sender access and removal** lets you shorten retention for existing messages, replace a misplaced key, revoke delivery, clear messages or disconnect the account. Longer retention only applies to new messages. Revoking a sender leaves existing messages readable to authorized clients. Disconnecting removes the account, its messages and its grants. Use **App access** to revoke a reader separately.

Message content, review settings and keys are encrypted with the installation key. Labels, counts, timestamps and review flags are local metadata. After clearing, Hitch can keep a keyed digest for up to 601 seconds from receipt to prevent replay during the timestamp window. A new delivery with a reused ID can be accepted after that protection expires. [Setup transfer](transfer-setup.md) excludes inboxes. Full installation backups can include old messages and keys. Protect those backups and replace old sender keys after restoring one.
