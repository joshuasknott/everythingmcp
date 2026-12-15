# Hitch on the desktop

Install the Windows MSI for your user or open the macOS disk image and move Hitch to Applications. Development builds in [Desktop packaging checks](https://github.com/joshuasknott/everythingmcp/actions/workflows/desktop.yml) are unsigned. Check the source commit and SHA-256. Follow your OS trust policy. You can also [run from source](../README.md#try-it-safely).

## Keep Hitch in the background

1. Launch **Hitch**. Use **Copy owner token (45 seconds)** in the Windows tray or macOS menu bar. Paste it into [Hitch settings](http://127.0.0.1:8765/). Each launch creates a different owner token. Clipboard history and sync can retain copies.
2. Choose [**Add connection**](../docs/connection-library.md) to add accounts, agent profiles and tools. [Named sign-in applications](../docs/office-accounts.md) keep each selected client binding in the encrypted database. **Configure OAuth apps** in the tray sets the installation default in the OS credential store. Restart after changing that default. Environment variables take precedence over the tray default.
3. Choose **Connect app**. Check the app and select only the connections it needs. **App access** shows what each grant can do. A second app can use the same connections with its own grant.
4. Close the settings window. Hitch keeps listening on `127.0.0.1:8765`. **Start at login** is optional. It starts the installed app quietly with account writes disabled. Use **Review approvals** for requests that need you. The original app can poll for a receipt. **Quit Hitch** stops the service.

For a temporary checkout demonstration, quit the normal instance first and run the following in PowerShell. The demo opens a separate database in a temporary directory. Its connections disappear when you quit.

```powershell
& "$env:LOCALAPPDATA\Programs\EverythingMCP\Hitch.exe" --demo
```

On macOS, use `/Applications/Hitch.app/Contents/MacOS/Hitch --demo`. Follow [One conversation in Codex](../README.md#one-conversation-in-codex). If you have installed to a different location, adjust the path accordingly.

**Live account writes are opt-in for one launch.** To review live replies or issue comments, quit the normal instance, launch the installed executable with `--enable-live-writes` and verify the status in the header. Only proposals with the required provider and app permissions are eligible. An owner must approve each exact draft. Agent and tool permissions are independent and can allow actions outside these account controls.

## Connect Codex

1. Open **Connect app → Codex CLI**. **App found** or **Settings found** means Hitch located a launcher or a settings file. Choose **Check setup** to inspect the selected app’s MCP entry without editing it. This checks the endpoint only. It does not test credentials.
2. If the endpoint is missing, choose **Configure Codex CLI** and review the destination. **Add endpoint** writes the local URL. Hitch preserves existing entries, including disabled ones. Resolve any conflict in Codex before retrying.
3. If Codex needs access, choose **Sign in with Codex**. Check the full program path and command. **Open sign-in** runs the installed CLI and opens browser consent. Review the requested permissions. If you already have access, choose **Done** instead.
4. Refresh the MCP connection or start a new conversation. Ask “Which accounts, agents and tools can I use through Hitch?” Compare the result with **App access**.

The sign-in button requires a local live service, a Codex executable and a compatible entry named `hitch` or `everythingmcp`. On Windows, Hitch uses the native executable. For other setups, use the existing server name in Codex and follow its [MCP sign-in instructions](https://developers.openai.com/codex/mcp/). Never enter the Hitch owner token in Codex. If the browser does not open, wait up to three minutes for the attempt to expire before retrying from a terminal.

## Ask an installed agent for help

Open **Agents → Add agent**. Under **On this computer**, select an installed adapter to prefill its launch settings. **Check again** refreshes suggestions after an installation. Detection runs no agents and checks no credentials. Codex and Claude Code each require a separate ACP adapter for delegation. A Codex connection to Hitch does not sign in the delegated Codex profile.

Review the executable, arguments, dedicated login and working folder. **Check agent** can start the program and contact its provider after confirmation. It sends no prompt. Choose an advertised model, review the profile, then use **App access** to grant it to a specific app. See [agent profiles and sign-in options](../docs/agents.md).

## Existing installations

Back up the original database and retain its matching key. Quit EverythingMCP or Hitch before installing. Follow the [Hitch 3 upgrade steps](../docs/upgrade.md). Hitch retains the MSI upgrade identity, Windows installation folder, macOS bundle ID, credential names and data locations. Keep the existing client URL. Old account grants gain no delegate or tool permissions.

The old Windows executable name remains as a login shortcut target. On macOS, place Hitch in the same Applications folder as the previous app. On first normal launch, Hitch updates the exact startup file created by the previous version if you had already enabled it. Custom, managed and relocated entries may need manual review. Check startup and your connections after the upgrade. Disable **Start at login** before uninstalling.

| Platform | Data directory | Store |
| --- | --- | --- |
| Windows | `%LOCALAPPDATA%\EverythingMCP` | Windows Credential Manager |
| macOS | `~/Library/Application Support/EverythingMCP` | Keychain |

`HitchCLI` in the bundle is the [command-line broker](../docs/operations.md) and uses its own database and key. `HitchBridge` runs as a child for agent tool calls. Neither needs a second login to the desktop broker. Do not run two brokers against the same database or port.

## Recovery

The desktop checks hourly for a new UTC day and keeps seven encrypted daily snapshots. Before a schema upgrade it writes and verifies a separate, fresh encrypted snapshot. These upgrade copies stay outside daily rotation. Review them before removing any old backups. The working SQLite file still contains private metadata. Protect the data directory, backups and credential store. A lost key makes the backup unusable.

**Show data and backups** opens the data directory. **Recover a backup copy** writes a separate database with grants, approvals, OAuth sessions, outstanding codes, pending consent and event signing keys invalidated. Issue new keys for trusted event senders. To use it, quit Hitch, move the current `desktop.sqlite` and any matching sidecar files to safe storage, rename the recovered copy to `desktop.sqlite` and reopen. Review the connections before issuing new grants. The [CLI backup procedure](../docs/operations.md#cli-backup-and-restoration) has different handling for grants.

## Build and verify

Use a clean checkout and a Python 3.13 virtual environment. From `desktop/`, run `python -m pip install -r requirements.txt` and `python launch.py --self-test`. The self-test uses disposable sample data. A source checkout also supports `python launch.py --demo`.

The offline self-test checks the PostgreSQL binary driver, MySQL, MongoDB and Redis codecs, SQLite snapshot support, DAV XML, OpenAPI YAML and the Amazon S3 request signer. It does not connect to a real service. The S3 connector signs specific requests directly, so the frozen bundle omits the AWS service catalogue. Run `python -m unittest desktop.test_licenses` at the repository root with the desktop environment to check that Python package extras such as `psycopg[binary]` appear in the dependency inventory.

For a check without installing anything, build a standalone directory with `python setup.py build_exe` from `desktop/`. Run its Hitch executable with `--self-test`. From the repository root, run `python scripts/check_package.py PATH_TO_HITCHCLI` with that build’s console executable. The check uses a temporary profile and two MCP clients to verify folder and SQLite grants, denied reads, revocation and restart recovery. It then verifies an interrupted ACP request through the packaged bridge. The narrower `--accounts-only` option skips agent and bridge execution. A successful account check alone leaves packaged delegation unverified. If local policies block an unsigned executable, use a trusted build or the hosted packaging checks.

On Windows, run the following from this directory.

```powershell
python setup.py bdist_msi
$app = Get-Item 'build/exe.*/Hitch.exe'
$installer = Get-Item 'dist/*.msi'
python ../scripts/verify_msi.py $installer.FullName $app.DirectoryName --native
Get-FileHash $installer.FullName -Algorithm SHA256
```

The check uses Windows Installer administrative extraction, compares the payload with the frozen files, starts the packaged service, tests an agent calling a tool through the shipped bridge, interrupts a run and checks recovery. The optional native check creates and removes a uniquely named test credential, verifies a temporary shortcut and exercises a hidden tray loop. It leaves the real login folder and installed app alone.

The [Windows upgrade check](../scripts/check_windows_upgrade.py) is restricted to a fresh GitHub-hosted Windows runner in the manually triggered workflow on the original main branch. It installs an MSI built from the checkpoint, tests the existing client with two synthetic identities, installs Hitch and then uninstalls it. The old grant, vault key and encrypted identity are checked across the migration. There is no need to run the installer on your own desktop to repeat that test.

On a Mac, run the following from this directory.

```sh
python setup.py bdist_dmg
python ../scripts/verify_dmg.py build/*.dmg --native
shasum -a 256 build/*.dmg
```

The [disk image check](../scripts/verify_dmg.py) mounts the image read-only, copies Hitch to a temporary directory and detaches the image. It then checks the application bundle, runs the self-test and exercises the CLI and agent bridge. The optional native check uses a temporary Keychain item, a test login file and a hidden menu bar item. Omit `--native` for a basic check.

The [desktop workflow](../.github/workflows/desktop.yml) builds and tests both variants, plus the Python wheel built from the source distribution. Manually dispatched runs retain development artifacts for 30 days. Each download includes a [first-run guide](START-HERE.md), the source revision and SHA-256 checksums. These runs do not create a public release.

## Signing and updates

For an authorized release use [sign-windows.ps1](sign-windows.ps1) with a certificate thumbprint, HTTPS timestamp URL and SignTool. It signs the four executable entry points and the MSI. On a Mac use [sign-mac.sh](sign-mac.sh) with `EMCP_MAC_SIGN_IDENTITY` and `EMCP_NOTARY_PROFILE`. That script submits the DMG for notarization. No release identity or certificate is included.

Updates are off unless the build has both `EMCP_UPDATE_BASE` (an HTTPS directory ending in `/`) and `EMCP_UPDATE_PUBLIC_KEY` (base64 of the 32-byte Ed25519 public key). Keep the signing key offline. Name the platform-signed release `Hitch-VERSION.msi` or `Hitch-VERSION.dmg`. Run `python ../scripts/release_manifest.py PACKAGE VERSION --encrypted-pem PATH` on the signing machine. Review the package and matching `win32.json` or `darwin.json` separately. Refresh manifests before their 30-day expiry.

Configured builds check daily. Before staging an update, Hitch verifies the signature, expiry, platform, version, size and SHA-256. Install it manually after checking the OS publisher. Public feeds and signed upgrades require a separate end-to-end test.
