# Move a Hitch setup to another installation

Use **Overview → Transfer setup** on an unlocked local installation. The original setup stays usable. Each destination gets its own connection IDs, credentials store and app permissions. To use the same background service from another client on this computer, [connect the client directly](clients-and-import.md).

## Export a selection

1. Choose **Export** and select the accounts, agents, tool sources and named sign-in applications you want. **All settings** selects the entries and leaves sensitive options unchecked.
2. Select **Include credentials** or **Include launch settings** individually only when the destination and transfer method are trusted. Check file paths and arguments for personal information and embedded secrets first.
3. Choose a new passphrase of 16–256 characters with at least eight different characters. Use a password manager to generate a strong random passphrase or choose several unrelated random words. A forgotten passphrase cannot be recovered.
4. Confirm and save the encrypted `.hitch` file. Keep the passphrase separate. Anyone with both can read the package. Transfer smaller selections if the package exceeds 900 KB.

| Item | Default contents | Separate choices and remaining setup |
| --- | --- | --- |
| Account | Provider, label, named sign-in application label and supported non-password connector fields | Sign in again. A recognized GitHub personal access token or a supported read-only source password can be included explicitly. Account verification with an imported credential only enables search and read. |
| Named OAuth application | Application family and label | Optionally include its client ID and secret. Check the destination callback URL with the provider. Sign in separately for each account. |
| Agent or provider | Selected models, model and timeout limits, destination settings, routing preference and spending policy | Optionally include an eligible provider API key. Otherwise enter a fresh key when restoring. Review local launch details separately. |
| MCP server or local tool | Transport, eligible URL, timeout or tool schema | Review the destination and supply sign-in details before connecting. Optional local command, arguments and working folder require confirmation. |
| Skill or desktop extension | Label, type and file digest | Select the original file on this computer and verify the digest. No executable, skill body or archive is included. |

The file excludes owner tokens, database keys, system vault contents, app grants, browser sessions, OAuth access and refresh tokens, tool OAuth credentials, environment variables, task details, approvals, conversations, drafts and histories. It excludes arbitrary bearer tokens, OpenAPI definitions, outgoing webhooks, local event inboxes and tool-backed account mappings. Import those services through the ordinary setup flow. Labels, endpoint addresses, model names, connector settings and optional launch arguments can contain private information. Keep credentials in dedicated password fields. Hitch cannot identify every secret embedded in free text.

## Review and restore

1. On the destination, choose **Import**, open the file and enter the passphrase. Opening the file displays a summary. Nothing connects.
2. Select the items to keep. Credentials and launch settings remain optional even if they were exported. Review and confirm **Import settings** within ten minutes. If the preview expires, open the file again.
3. Open **Saved**. Each waiting item is encrypted using the destination installation key. It remains separate from the active catalogue. **Remove** discards just that waiting copy.
4. Restore named applications first. Review every account, provider, command, URL, model and spending limit separately. Use a different name for a conflicting profile. Only confirm requests to trusted services or programs. A provider check may contact the service. Installing a local MCP tool can start code under your OS account.
5. Directly restored entries leave the waiting list. For setup completed through an ordinary account, tool or extension form, remove the waiting copy after verifying the new connection.
6. Use **App access** to choose what each client can use. No existing client receives an imported item automatically. To undo an active connection, revoke access and remove the new connection through its normal settings.

## Spending and scope

Agent transfer preserves model selections, monthly task limits, prices, profile limits, routing choices and provider caps. Only current UTC month totals travel with the settings. They include outstanding cost reservations. The destination counts this usage until the next monthly reset. Importing multiple profiles from one installation does not add the same provider total repeatedly.

A stricter destination provider cap stays in force. If another active profile uses a higher cap or has no cap, lower it explicitly in **Usage and limits** before restoring a profile with a stricter shared cap. An incompatible restore leaves the waiting item and existing profiles intact.

Usage after export is tracked independently. Two installations cannot enforce a single shared budget across future requests. Stop using the old installation before moving a spending-sensitive profile, verify allowances after import and enforce hard spending controls with the provider.

## Format and recovery

Version 1 uses a fresh 16-byte salt and 12-byte nonce for each export. [Argon2id](https://www.rfc-editor.org/rfc/rfc9106.html#section-7.4) derives a 256-bit key with 64 MiB, three passes and four lanes. [AES-GCM](https://cryptography.io/en/latest/hazmat/primitives/aead/#cryptography.hazmat.primitives.ciphers.aead.AESGCM) authenticates the payload and format prefix. The package never chooses its own memory or CPU cost. Authentication detects file changes. It does not establish who created the file.

The managed page sends the package and passphrase to the local Hitch service over loopback. It does not put them in browser local or session storage. The browser saves the requested download. Keep the file and device secure. This transfer is selective. Keep a separate installation backup for disaster recovery.
