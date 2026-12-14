# Desktop builds

The app runs a single read-only broker on 127.0.0.1 port 8765. It creates a fresh owner token each launch. Select **Copy owner token** in the tray, then paste it into the dashboard. Clipboard clearing runs after 45 seconds if the value is unchanged. Clipboard history and synchronisation can retain it. Disable those features when necessary.

Choose **Configure OAuth apps** to save client credentials to the system credential store, then restart. Explicit environment variables take precedence. **Start at login** is opt-in for packaged builds. Disable it before uninstalling. **Show data and backups** opens the local data directory.

| Platform | Data directory | Store |
| --- | --- | --- |
| Windows | %LOCALAPPDATA%\EverythingMCP | Windows Credential Manager |
| macOS | ~/Library/Application Support/EverythingMCP | Keychain |

The desktop app uses a separate database from CLI installs. The key encrypts provider credentials and the entire daily backup. The working SQLite file still contains private metadata and pending content. The desktop does not import an existing CLI database.

## Backup and recovery

The app checks hourly for a new UTC day and keeps the latest seven daily snapshots. **Recover a backup copy** creates a separate database in the data directory, invalidating grants, approval requests, OAuth access and refresh tokens, outstanding codes and pending consent. To switch over, quit the broker, preserve the current desktop.sqlite and any associated sidecar files elsewhere, then give the recovered file the name desktop.sqlite and reopen the app. Review provider connections before issuing new grants. The original database remains unchanged by recovery.

Recovery needs the original credential store key. An encrypted file alone cannot restore a lost machine. Use protected system backups that include your keychain. A CLI backup is different and includes the key beside its database. Restoring that CLI backup also restores the saved grants. Keep it private and revoke old access before reconnecting clients.

## Build from source

From this directory, use an isolated Python 3.13 environment. Install with `python -m pip install -r requirements.txt`. Run `python launch.py --self-test` to check the local service and backup recovery against sample data. The smoke test constructs the platform keyring backend without reading credentials.

- On Windows run `python setup.py bdist_msi`. The per-user installer goes to dist. Invoke the packaged EverythingMCP.exe with --self-test and check its process exit code.
- On macOS run `python setup.py bdist_dmg`. Test `build/EverythingMCP.app/Contents/MacOS/EverythingMCP --self-test` and verify the DMG with hdiutil. This build needs a Mac.
- [Packaging CI](../.github/workflows/desktop.yml) builds and checks both variants. It publishes no releases. Manual dispatch retains unsigned internal test artifacts for five days.

For a local Windows build, run the following from this directory. This invokes Windows Installer in administrative extraction mode and compares every payload file against the frozen build. It leaves the installed application, login settings and user profile untouched. The optional native check uses a disposable credential, tests a shortcut in a temporary folder and exercises a hidden tray menu. Omit --native for the database and asset checks alone.

~~~powershell
$app = Get-Item 'build/exe.*/EverythingMCP.exe'
$installer = Get-Item 'dist/*.msi'
python ../scripts/verify_msi.py $installer.FullName $app.DirectoryName --native
~~~

## Release operations

Use a clean build directory. On Windows, [sign-windows.ps1](sign-windows.ps1) accepts the current user's code-signing certificate thumbprint, an HTTPS timestamp URL and the path to [SignTool](https://learn.microsoft.com/en-us/windows/win32/seccrypto/signtool). It signs the executable and then the MSI. On macOS, set EMCP_MAC_SIGN_IDENTITY and EMCP_NOTARY_PROFILE for [sign-mac.sh](sign-mac.sh). This script submits the DMG for [Apple notarization](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution). Run it only for an authorized release. No identity or certificate is included.

Update checks are disabled unless both EMCP_UPDATE_BASE (an HTTPS directory ending in /) and EMCP_UPDATE_PUBLIC_KEY (base64 of the 32-byte Ed25519 public key) are provided at build time. Keep the signing key offline. Name the platform-signed release EverythingMCP-VERSION.msi or EverythingMCP-VERSION.dmg and run `python ../scripts/release_manifest.py PACKAGE VERSION --encrypted-pem PATH` on the signing machine. Review and publish the package and matching win32.json or darwin.json separately. Refresh manifests before their 30-day expiry.

Configured builds check daily and automatically stage newer versions. They verify the [Ed25519 signature](https://cryptography.io/en/latest/hazmat/primitives/asymmetric/ed25519/), expiry, platform, version, size and SHA-256. Open the downloaded installer from the tray and verify its OS publisher to install. No package is executed silently. Public feeds and signed upgrades still require an end-to-end test.
