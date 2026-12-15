# Hitch interface checks

Hitch’s management pages cover accounts, agent and tool setup, app access, approvals, connection health and troubleshooting. The existing inbox remains available. The [public site](marketing/index.html) starts with a checkout investigation in the chosen app. The [setup guide](marketing/docs/index.html) includes a [captioned recording](marketing/assets/demo.mp4) and text alternative.

## Settings and review

The running local service was inspected in Chromium on Windows at desktop and mobile viewport sizes. [21 browser tests](tests/test_browser.py) exercise separate owner and client sessions, including a 390 × 844 owner view and a 1440 × 900 desktop. The responsive preview covers widths of 320, 390, 768, 1024 and 1440 pixels.

| Flow | What was checked |
| --- | --- |
| Account directory | Unlock, copy endpoint, provider setup, read-only consent, search and read isolation, account switching and simulated outage. Existing inbox, lock and emergency stop still work. |
| Connect an app | Current permissions stay visible while preparing a grant. Disabled or previously configured entries remain in place. A conflicting Devin configuration reports the conflict, retains the existing file and allows a retry. |
| Set up an agent | Choose an executable explicitly. Check advertised ACP models and sign-in methods without saving or sending a prompt. Changing launch settings invalidates a slow response. A missing selector or sign-in error keeps the form available for correction. |
| Local model | Review the exact loopback destinations. Cancel a check without a request. Recover from authentication failure, select the default and one additional model, exclude a third and save privately. The key remains masked. Checked at 320, 390 and 1440 pixels with a test server. |
| Tools and permissions | Review a plugin and its command. Check a stdio server. Assign individual tools to approved agents, change an app’s default model and inspect the resulting grant. New connections start private. |
| Review and recovery | Inspect the exact sender, recipient, source and draft. Approve, reject or cancel requests. Revoke access in a separate owner context and check that the client loses access and stale data disappears. Verify that cancelling a confirmation leaves work pending. |

The [closed-window acceptance test](scripts/check_hitch.py) closes the setup browser context before starting tasks. It opens the owner interface only for the protected actions. Task results and draft receipts return over MCP. The [browser session check](scripts/check_browser_session.py) tests cancellation and restart during delegated tool use.

## Website and guide

The [ten website tests](tests/test_marketing.py) run against an HTTP server serving the actual marketing directory. Coverage includes 320, 375, 390, 705, 961 and 1366 pixel layouts and enlarged text up to 200% at selected widths.

- Switch the demo’s host app. Inspect the search results, review excerpts, stop a task, restart and compare the narrower second grant.
- Complete a simulated approval and return to the original app. Confirm that sample data and setup remain readable without scripting.
- Follow the standalone guide, copy a command and exercise the manual fallback after clipboard access fails. Check the recording, captions and text alternative.
- Inspect the packaged setup, Devin, local model and compatibility sections on desktop and phone layouts. Check long model names, app labels, status text and links for horizontal overflow.
- Recover from a missing page at both 320 and 1400 pixels. Follow the links back to the correct homepage and guide. Check the new canonical and sharing URLs.

### Production verification

[Hitch](https://withhitch.vercel.app/) and its [guide](https://withhitch.vercel.app/docs/) were checked from a fresh browser context. The original EverythingMCP address returned permanent redirects for the homepage, guide, query string, missing page and icon. The checkout deep link retained its section. The eight-cue caption track loaded and the video played on desktop and phone layouts. All 61 deployed public files matched the Git source.

To repeat the live checks, run `python scripts/check_site.py --compare` from the deployed checkout. The [script](scripts/check_site.py) runs the ten website tests plus a legacy deep-link and recovery check. It uses GET and HEAD requests with no sign-in. Omit `--compare` if you are testing local changes that have not yet been deployed.

## Repeat on a clean checkout

With Python 3.12 or 3.13 and project dependencies installed, run the following from the repository root. Browser downloads are separate from the product.

```sh
python -m pip install playwright
python -m playwright install chromium
python -m tests_ci
```

[CI](.github/workflows/ci.yml) also runs a focused [six-test selection](scripts/check_layout.py) on Linux Firefox and WebKit. Install those engines and run `python scripts/check_layout.py firefox` or `python scripts/check_layout.py webkit`. The full Chromium suite covers additional flows.

Desktop and mobile checks used browser viewports, including touch emulation. Linux WebKit coverage does not establish Safari or iPhone compatibility. Real devices, operating system permission dialogs, assistive technologies and end-to-end OS upgrade behavior need separate checks. See the [verification record](TEST-RESULTS.md) and [release checklist](RELEASE.md).
