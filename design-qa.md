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
