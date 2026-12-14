// Musical time and picture time share one frame clock. The Python score imports this file.
export const FPS = 60;
export const BPM = 124; // Native tempo of video/public/audio/source-track.mp3 ("Deep Urban")

export const beat = (count: number) => Math.round((count * 60 * FPS) / BPM);

export const scene = {
  opening: 0, // Beat 1: Kinetic staccato opener + spatial deck (0.000s - 2.900s, Beats 0-6)
  frustration: beat(6), // 174f | Beat 2: Optical macro limit + recoil + breath (2.900s - 5.800s, Beats 6-12)
  drop: beat(12), // 348f | Beat 3: Cobalt drop + optical fiber hub + Codex zoom (5.800s - 9.683s, Beats 12-20)
  proof: beat(20), // 581f | Beat 4: Multi-account proof + firewall lock (9.683s - 17.417s, Beats 20-36)
  trust: beat(36), // 1045f | Beat 5: Optical macro toggle + whip-pan revoke + 3 slams (17.417s - 27.100s, Beats 36-56)
  finale: beat(56), // 1626f | Beat 6: Signature switchyard end card + specular glint (27.100s - 30.000s, Beats 56-62)
  end: beat(62), // 1800f | Exact 30.000s runtime
} as const;

export const cue = {
  // Beat 1: Staccato 8th-note kinetic punches -> "You don't have one life." -> spatial deck
  wordFlashes: [beat(0), beat(0.5), beat(1), beat(1.5)] as const, // [0, 15, 29, 44]
  hookLine: beat(2), // 58f (0.967s) - "You don't have one life."
  lifeSplit: beat(3), // 87f (1.450s) - dynamic layered deck pull-back
  hookChips: [87, 96, 105, 114, 123, 132] as const, // 42f (0.700s) full spatial deck alive on screen

  // Beat 2: Optical 1.95x macro onto "+ Add Gmail account" + recoil + silent breath / suction riser
  macroSettings: scene.frustration, // 174f (2.900s) - 1.95x dolly onto + Add Gmail account
  addGmail: beat(7), // 203f (3.383s) - click + recoil shake + "Only 1 Gmail supported."
  oneGithub: beat(8.5), // 247f (4.117s) - white slam: "One GitHub."
  oneOutlook: beat(10), // 290f (4.833s) - navy slam: "One Outlook."
  silence: 330, // 5.500s - exact 0.150s dead silent breath before riser
  intake: 339, // 5.650s - 0.150s stereo suction riser into drop
  drop: scene.drop, // 348f (5.800s) - exact Beat 12 downbeat

  // Beat 3: Cobalt drop shockwave -> endpoint copy -> optical fiber surge -> 5-beam fan -> Codex punch-zoom
  endpointCopy: beat(13.5), // 392f (6.533s) - http://127.0.0.1:8765/mcp -> Copied ✓
  connectOnce: beat(14.5), // 421f (7.017s) - "Connect once."
  oneEndpoint: beat(16), // 465f (7.750s) - "One MCP endpoint."
  hubSnap: beat(16), // 465f (7.750s) - optical fiber light packets surge into e emblem
  hubFan: beat(17.5), // 508f (8.467s) - 5 glowing beams burst into AIs sequentially
  zoomToCodex: beat(19.5), // 566f (9.433s) - 15f punch-zoom straight into Codex badge

  // Beat 4: Multi-account proof (2 Gmails + Studio GitHub in one prompt + firewall bar)
  prompt: 592, // 9.867s
  promptEnd: 672, // 11.200s - brisk 1.333s typing
  promptSend: 678, // 11.300s - Send flash + smooth camera pull-back (1.30x -> 1.00x)
  sources: [696, 720, 744] as const, // 3 source cards light up with scan sweep
  privateBadge: 756, // 12.600s - crimson Firewall Bar locks shut
  reply: [784, 832, 880] as const, // snappy chunk streaming starts
  replyEnd: [824, 872, 920] as const, // snappy chunk streaming ends
  caption: 942, // 15.700s -> 1.717s bright payoff hold until 1045f

  // Beat 5: Optical 2.20x macro toggle -> whip-pan 2.05x Devin revoke -> 3 cinema slams
  macroToggle: 1055, // 17.583s - 2.20x optical macro dolly onto Gmail · Personal
  toggleOff: beat(38), // 1103f (18.383s) - heavy tactile switch Read -> Off
  keepPersonal: beat(39), // 1132f (18.867s) - pull back -> "Keep personal, personal."
  devinView: beat(42), // 1219f (20.317s) - continuous horizontal whip-pan onto Devin + 2.05x macro
  revoke: beat(44), // 1277f (21.283s) - click -> crimson wave + ✓ Revoked + Disconnected
  cutOffAi: beat(45), // 1306f (21.767s) - pull back -> "Cut off any AI in one click."
  slams: [beat(50), beat(52), beat(54)] as const, // [1452, 1510, 1568] (24.200s, 25.167s, 26.133s)

  // Beat 6: Signature switchyard end card + specular glint + 1.500s rock-steady hold
  lockup: scene.finale, // 1626f (27.100s)
  links: 1654, // 27.567s
  glint: 1672, // 27.867s - CTA pill specular light sweep finishing by 1702f
  hold: 1710, // 28.500s -> exact 90 frames (1.500s) rock-steady lockup hold (1710..1800)
  tail: beat(60), // 1742f (29.033s) -> final downbeat natural low-pass decay to scene.end
} as const;

export const qaFrames = [
  0, // Beat 1: Frame 0 staccato opener start
  35, // Beat 1: Staccato kinetic word flash peak ("Client.")
  68, // Beat 1: "You don't have one life." hook line
  156, // Beat 1: Full spatial layered deck settled
  192, // Beat 2: 1.95x optical macro dolly onto "+ Add Gmail account"
  218, // Beat 2: Post-click recoil + "Only 1 Gmail supported."
  264, // Beat 2: "One GitHub." slam
  308, // Beat 2: "One Outlook." slam
  344, // Beat 2: Intake suction flare right before Drop
  362, // Beat 3: Cobalt drop shockwave + everythingmcp
  404, // Beat 3: Endpoint copy pill -> Copied ✓
  440, // Beat 3: "Connect once." arrival
  484, // Beat 3: "One MCP endpoint." + optical fiber surge into e
  536, // Beat 3: 5 glowing beams burst into AIs
  574, // Beat 3: 15f punch-zoom straight into Codex badge
  640, // Beat 4: Brisk prompt typing close-up
  684, // Beat 4: Send flash + camera pull-back
  732, // Beat 4: Source cards lighting up with scan sweep
  768, // Beat 4: Crimson Firewall Bar locked shut
  860, // Beat 4: Snappy chunk-streaming reply
  990, // Beat 4: Full cited proof + bright caption payoff hold
  1086, // Beat 5a: 2.20x optical macro dolly onto Gmail · Personal
  1118, // Beat 5a: Tactile switch flipped Read -> Off
  1162, // Beat 5a: Pull-back -> "Keep personal, personal."
  1236, // Beat 5b: Horizontal whip-pan onto Devin + 2.05x macro
  1292, // Beat 5b: Crimson wave + ✓ Revoked + Disconnected
  1340, // Beat 5b: Pull-back -> "Cut off any AI in one click."
  1468, // Beat 5c: Slam 1 — "Runs locally."
  1526, // Beat 5c: Slam 2 — "Encrypted on your machine."
  1584, // Beat 5c: Slam 3 — "Read-only by default."
  1684, // Beat 6: Switchyard lockup + CTA pill specular glint sweep
  scene.end - 1, // Beat 6: Final frame (1799) of 90f rock-steady hold
] as const;
