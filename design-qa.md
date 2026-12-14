# Accounts screen verification

Compared the rendered /preview page with the supplied 1774 × 887 reference. The initial comparison showed excess space above the provider grid. Tightened the title spacing and account padding and captured the revised page at the same viewport.

The revised page displays ten provider groups in two rows, twenty account tiles, the selected cobalt mark, the endpoint and the Connect control. System typography differs slightly from the raster reference. The preview footer identifies the example data and links to the console.

Verified the clipboard value, adding an example account, owner authentication error feedback, and absence of horizontal overflow at 390 pixels. The existing test suite passed all 30 tests.

final result: passed

## Marketing homepage

Compared the approved 1536 × 1024 mockup with a Chromium capture at the same viewport and 1× device scale. Adjusted the headline tracking, intro line break and the navy preview band's blue and yellow corners after the first comparison. The final capture places the band at y=851 against y=850 in the reference. The live text uses the site's system font stack.

Inspected the four-by-five provider grid, all nine harness marks and the three captions. All three captions share a baseline. The black Devin symbol occupies the middle cell and Hermes Agent occupies the bottom-left cell. Each icon has an accessible name.

Browser checks passed at 320, 390, 740, 768, 1024 and 1536 CSS pixels. All images loaded with no horizontal overflow or browser errors. Verified the docs, Get started and Connect destinations and read back the copied endpoint on desktop and mobile.

final result: passed

## Railway marketing homepage

The source is `everythingmcp-with-accounts.jpg` in this design session’s visualization folder. It is a 1280 × 3717 desktop composition. Captures in `%TEMP%/everythingmcp-rail-release-3byhJS/` include `desktop-initial.jpg`, `desktop-final.jpg`, `mobile-final.jpg` and `comparison-final.png`. The desktop viewport was 1280 × 900 with a 1265-pixel content area after the scrollbar. The final page capture is 1265 × 3630. Both full-page images were normalized to equal width for comparison with Codex selected and the work Gmail and studio GitHub accounts checked.

The first comparison caught a blank Accounts capture below the fold and slightly different title widths. Eagerly loading the product image, tightening the hero spacing and adjusting the heading scale resolved these issues. In the final comparison both directory rows appear. The original pixel-art trains, their unboxed liveries, the E tower, the icon-only connection map, the periwinkle access surface and the navy footer follow the approved design. The provider and harness marks use the project's existing assets. The system font stack and native form controls have minor differences from the raster target.

On a 390-pixel phone the map flows vertically, all ten provider groups reflow into two columns and the sharing summary sits below the checkboxes. Checked the native harness selector, independent selections across harnesses, the empty sharing state, icon label dismissal, copy feedback and setup-guide anchors. The public walkthrough runs in page memory and makes no account changes. The application test suite passed all 30 tests.

final result: passed

## Unified broker UI and launch overhaul QA

Audited the unified broker web app (`/`, `/accounts`, `/preview`, `/console`, `/consent`, `/oauth/callback/gmail?error=access_denied`) and marketing site (`/`, `/docs/`) in headless Chromium across Desktop (`1440 × 900`) and Mobile (`390 × 844`), inspecting all Round 1 and Round 2 full-page and modal screenshots directly.

Round 1 caught five concrete UX and layout blemishes that were addressed in a follow-up polish pass and verified in Round 2:
- **Stale token banner after revocation:** Fixed in `static/ui/app.js` so `renderTokenReveal()` and `refreshOwnerData()` immediately clear the one-time `"Shown once"` / `"Load in Unified inbox"` banner when the newly created grant is revoked.
- **Consistent provider order in Grant Builder:** Updated `renderGrantBuilder()` in `static/ui/app.js` to group `"Accounts to share"` in canonical `PROVIDERS` order (`Gmail`, `Outlook`, `GitHub`, `Google Calendar`, `Google Drive`), matching `Accounts` and `/consent`.
- **Connect an AI modal sizing:** Widened `#connect-ai-dialog` in `static/ui/app.css` so all five client tabs (`Claude Code`, `Codex CLI`, `Cursor`, `Antigravity`, `Generic OAuth / HTTP`) sit on a single row and the full `claude mcp add --transport http everythingmcp ...` command fits unclipped on desktop.
- **Live provider readiness density:** Adjusted `.readiness-grid` and dialog spacing in `static/ui/app.css` so all five providers fit in one row on desktop (keeping `Continue with <Provider>` and `Advanced` visible without awkward mid-control clipping) and two columns on `390px` mobile.
- **Mobile (`390 × 844`) wrapping and truncation:** Tightened topbar link label (`Preview`) to eliminate an orphan header row (reducing mobile topbar height from `225px` to `158px`), pinned `Dismiss` top-right inside `.token-reveal-top`, stacked `.audit-row` and normalized `.consent-choice-main` wrapping under `640px`, and shortened the `#q` placeholder to `"Search emails, files, events, issues…"` across `static/accounts.html` and `static/index.html`.

Round 2 verification across all 40 captures (`20` Desktop + `20` Mobile) recorded `0px` horizontal overflow (`scrollWidth <= innerWidth`), `0` broken images (`brokenImgCount === 0`), `0` entries in `localStorage` and `sessionStorage`, and `0` unexpected console/page errors. The full suite (`.\.venv\Scripts\python.exe -m unittest discover -s tests -v`), `node --check` across all 6 JS files, and outside-repository wheel asset resolution from `$env:TEMP` all passed (`35/35` tests, `0` skipped).

final result: passed
