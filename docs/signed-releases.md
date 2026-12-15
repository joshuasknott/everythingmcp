# Signed desktop releases and authenticated updates

Hitch development builds stay unsigned and have no update feed by default. The existing GitHub packaging jobs need no release credentials. Publishing installers, submitting an image to Apple and enabling a production feed are separate operator decisions. No step here installs Hitch on the signing host. Preparing a package runs its isolated self-tests and may contact certificate or platform trust services.

Windows Authenticode or Apple Developer ID identifies the publisher. A separate Ed25519 key authorizes each exact update for Hitch. Keep the two signing roles separate. Existing builds without a pinned feed need a manually installed first release.

## Prepare an offline signer

Use a reviewed checkout at the release commit. Use a clean Python 3.13 environment with [project dependencies](../requirements.txt) installed from trusted media. From the repository root, run this once on an offline machine. Replace the example path with a private, access-controlled folder outside the repository and update directory.

```sh
python scripts/check_release.py keygen /secure/offline/hitch-releases.pem
```

Enter a long, unique passphrase when prompted. Preserve the encrypted key and a separate protected backup. The command prints only the public key setting. Transfer that value to the build and verification machines through a trusted channel. Keep the private PEM and passphrase off build hosts and out of source control, uploaded packages, CI logs and environment variables. A lost signing key requires a new trust bootstrap for clients.

Set both of the following on the build host, offline signer and verification host. Replace the reserved example URL with a dedicated HTTPS directory you control.

| Variable | Value |
| --- | --- |
| `EMCP_UPDATE_BASE` | `https://updates.example.test/hitch/` with a trailing slash, no credentials, query or fragment |
| `EMCP_UPDATE_PUBLIC_KEY` | The base64 encoding of the raw 32-byte Ed25519 public key |

## Build on a trusted native host

Use a clean checkout at the intended revision with no previous desktop build or distribution directories. Set a unique, strictly increasing three-part version in both `pyproject.toml` and `everythingmcp/__init__.py`. Follow [the desktop build guide](../desktop/README.md#build-and-verify) for the platform prerequisites. Run `python -m pip install -r desktop/requirements.txt` in the build environment. Obtain the expected publisher identity independently of the downloaded package.

### Windows

Use a current-user code signing certificate and its corresponding private key, an HTTPS RFC 3161 timestamp service and the [Windows SDK SignTool](https://learn.microsoft.com/en-us/windows/win32/seccrypto/signtool). Supply the 40-character signer certificate thumbprint, timestamp URL and absolute tool path in the indicated environment variables. Run from the repository root in PowerShell.

```powershell
$ErrorActionPreference = 'Stop'
& .\desktop\sign-windows.ps1 -Thumbprint $env:HITCH_SIGNER_THUMBPRINT -TimestampUrl $env:HITCH_TIMESTAMP_URL -SignTool $env:HITCH_SIGNTOOL
$msi = Get-Item '.\dist\*.msi'
$frozen = (Get-Item '.\build\exe.*\Hitch.exe').DirectoryName
python ..\scripts\check_release.py prepare $msi.FullName ..\dist\reviewed-win32 --publisher $env:HITCH_SIGNER_THUMBPRINT --build $frozen
if ($LASTEXITCODE) { throw 'Release verification failed' }
```

The signing script changes to `desktop`. The verification command checks the signed MSI before administrative extraction. It checks the extracted payload against the exact frozen build, including the trusted publisher and timestamp on all four entry points, the embedded update settings and the reported application version.

### macOS

Set `EMCP_MAC_SIGN_IDENTITY` to your Developer ID Application identity, `EMCP_NOTARY_PROFILE` to a configured notarytool Keychain profile and `HITCH_TEAM_ID` to your ten-character Team ID. The first command signs the bundle and image and **submits the DMG to Apple**. Use only for an authorized release. Read [Apple’s notarization workflow](https://developer.apple.com/documentation/security/customizing-the-notarization-workflow).

```sh
set -eu
sh desktop/sign-mac.sh
python scripts/check_release.py prepare desktop/build/*.dmg dist/reviewed-darwin --publisher "$HITCH_TEAM_ID"
```

Verification checks the Developer ID and team, the stapled ticket and Gatekeeper’s disk image assessment. It copies the app from the read-only image, checks its signature, bundle identifier, version and embedded feed, then runs the existing native and recovery tests. Test the final image on separate hardware with normal platform protections enabled.

## Authorize the exact bytes

The native command produces `Hitch-VERSION.msi` or `Hitch-VERSION.dmg` and prints the SHA-256 of the checked copy. Record the digest, publisher and source revision in your release log. Transfer only that package to a clean directory on the offline machine. Provide the digest independently of the transfer. Never calculate the expected digest from the received copy alone.

Use the following example from the repository root, substituting the intended platform, version, paths and reviewed digest. For macOS use `darwin` and `.dmg`. The signer requires both public settings above, even while offline.

```sh
python scripts/release_manifest.py /media/reviewed/Hitch-3.0.0.msi 3.0.0 --encrypted-pem /secure/offline/hitch-releases.pem --sha256 "$VERIFIED_SHA256"
python scripts/check_release.py verify --directory /media/reviewed --platform win32 --version 3.0.0 --sha256 "$VERIFIED_SHA256"
```

Signing checks the encrypted key against the expected public key and refuses to overwrite a manifest. Both commands replay the local files through the desktop staging code without network access. The platform manifest expires in 30 days. Use a fresh folder to renew it after verifying the same immutable package and digest again.

## Publish and verify separately

After distribution approval, upload only the checked installer and its matching `win32.json` or `darwin.json`. Keep file names and bytes unchanged. Upload the installer first, then replace the platform manifest atomically. Serve both directly over HTTPS without redirects. Give manifests a short cache lifetime. For an explicit post-publication test, run the following on a networked verification machine with the independently pinned settings and digest.

```sh
python scripts/check_release.py verify --published --platform win32 --version 3.0.0 --sha256 "$VERIFIED_SHA256"
```

The command downloads into a temporary directory, validates the manifest, signature, platform, expiration, byte count, version and digest, and removes the test copy. It never executes the download. A configured desktop checks daily and stages newer versions for manual installation. Check the OS publisher again before installing. Verify the real upgrade, grant preservation, rollback and startup with a disposable account before wider release.

If publication fails, stop advertising the new manifest and preserve the installer for investigation. A client that has already staged a file retains it. Hitch does not automatically downgrade. Ship a corrected, newly signed higher version when necessary.
