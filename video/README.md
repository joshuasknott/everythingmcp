# Earlier EverythingMCP launch film

This is the archived film from before Hitch. See the [current Hitch walkthrough](../marketing/assets/demo.mp4) and [setup guide](../README.md) for the current product.

A 36-second Remotion film about one prompt across work and consulting accounts, followed by the grant that keeps Personal Gmail private. The identities, deadlines and pull request are illustrative. The account and permission model follows the local broker.

[Play the master](out/everythingmcp-launch.mp4) · [View the 24-frame contact sheet](out/contact-sheet-v2.jpg) · [Listen to the stereo score](public/audio/switchyard-master.wav)

| Time | Picture |
| --- | --- |
| 0–6 s | A second Gmail connection hits the limit. The camera pulls back to six identities. |
| 6–13.5 s | Three carriages converge on the signal house. Its vector mark opens onto Codex. |
| 13.5–24 s | A prompt draws on Work Gmail, Consulting Outlook, Studio GitHub and Work Calendar. |
| 24–31.5 s | The app dock switches from Codex to Devin. Revoking Devin disconnects its Studio grant. |
| 31.5–36 s | The yard returns behind the wordmark and links. The lockup settles for the final 90 frames. |

## Preview and render

From this directory, use Node.js 22.13 or newer.

```sh
npm ci
npm run dev
```

Open **EverythingMCP-Launch** in Studio. The font, marketing SVGs and finished 24-bit score are included. The export is 1920 × 1080 at 60 fps, H.264 CRF 16 in BT.709 yuv420p, with a 320 kb/s AAC target at 48 kHz stereo. Both rendering scripts accept an installed Chromium path through `REMOTION_BROWSER_EXECUTABLE`.

## Rebuild and verify

The 80 BPM edit, Foley contacts, source activations, rail arrivals and review frames share [timeline.ts](src/timeline.ts). [Railway.tsx](src/scenes/Railway.tsx) animates the carriages and near scenery. [yardArt.ts](src/yardArt.ts) paints the pixel layers directly on Canvas and supplies the same rail heights to the track painter and the wheels. The iris uses the original marketing logo path at output resolution.

[score.py](scripts/score.py) synthesizes felt strings, electric-piano tines, bass, brushes and location Foley. The stereo room uses eight damped feedback-delay lines. The score has a 0.300-second silent breath at 5.500 seconds, followed by an intake before the downbeat at 6.000.

```sh
python -m pip install -r requirements.txt
npm run art
npm run audio
npm run lint
npm run qa
npm run render
npm run verify
```

The QA script writes full-resolution PNGs under `out/qa-v2/` and the labeled contact sheet. Verification decodes every frame, compares all 24 review frames to their source renders, checks the encoded cue timing and measures the final stereo loudness and true peak.
