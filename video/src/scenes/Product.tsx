import { AbsoluteFill, useCurrentFrame } from "remotion";
import { proofSources, switchboardAccounts } from "../catalog";
import {
  clamp,
  color,
  display,
  followPointer,
  Pill,
  Pointer,
  pop,
  portion,
  pos,
  row,
  Tick,
} from "../design";
import {
  AmbientStage,
  CameraRig,
  camLerp,
  easeInOutExpo,
  easeInOutQuart,
  easeOutQuart,
  LightSweep,
  MaskReveal,
  PulseRing,
  StrokeIcon,
  TransitionFlash,
  type CameraKeyframe,
} from "../motion";
import {
  glassCobaltCard,
  glassDarkCard,
  IconTile,
  trackACard,
} from "../Studio";
import { cue, scene } from "../timeline";

// Faithful 4-row Codex Switchboard linking directly from Beat 4's 3 queried sources + Personal Gmail.
const codexAccounts = [
  { ...proofSources[0], tone: "navy" as const },
  { ...proofSources[1], tone: "warn" as const },
  { ...switchboardAccounts[1], tone: "ok" as const },
  { ...switchboardAccounts[2], tone: "cobalt" as const },
] as const;

const grantOps = ["search", "read", "pull_requests"] as const;

// Continuous virtual-canvas camera track spanning Beat 5a (Codex @ x=960) and Beat 5b (Devin @ x=2960).
// Every macro zoom level is calculated so left label + right toggle/Revoke stay 100% inside 1920x1080.
const TRUST_CAMERA: readonly CameraKeyframe[] = [
  // Beat 5a: Arrive at Codex card -> 2.18x optical macro onto Gmail · Personal row (y=668)
  { frame: scene.trust, x: 960, y: 540, zoom: 1.0, rotate: 0 },
  { frame: cue.macroToggle, x: 960, y: 540, zoom: 1.01, rotate: 0 },
  {
    frame: 1093,
    x: 960,
    y: 663,
    zoom: 2.18,
    rotate: -0.35,
    ease: easeInOutQuart,
  },
  // Hold crisp macro across click (1103) and QA frame (1118)
  { frame: 1122, x: 960, y: 663, zoom: 2.18, rotate: -0.35, ease: "linear" },
  // Smooth pull-out revealing "Keep personal, personal." before QA frame 1162
  { frame: 1160, x: 960, y: 540, zoom: 1.04, rotate: 0, ease: easeInOutQuart },
  { frame: cue.devinView, x: 960, y: 540, zoom: 1.04, rotate: 0, ease: "linear" },
  // Beat 5b: Silky horizontal whip-pan from Codex (x=960) -> Devin (x=2960), landing crisp by QA 1236
  {
    frame: 1240,
    x: 2960,
    y: 540,
    zoom: 1.06,
    rotate: 0,
    ease: easeInOutExpo,
  },
  // Optical 2.04x macro dolly centered on Devin grant card (Revoke button + Disconnected toggle 100% unclipped)
  {
    frame: 1270,
    x: 2960,
    y: 566,
    zoom: 2.04,
    rotate: 0.35,
    ease: easeInOutQuart,
  },
  // Hold crisp macro through Revoke impact (1277) and QA frame (1292)
  { frame: 1296, x: 2960, y: 566, zoom: 2.04, rotate: 0.35, ease: "linear" },
  // Smooth pull-out revealing "Cut off any AI in one click." before QA frame 1340
  { frame: 1336, x: 2960, y: 540, zoom: 1.0, rotate: 0, ease: easeInOutQuart },
  { frame: cue.slams[0], x: 2960, y: 540, zoom: 1.02, rotate: 0, ease: "linear" },
];

function ToggleSwitch({ offAmount }: { offAmount: number }) {
  const t = clamp(offAmount);
  const thumbLeft = 34 - 30 * t;
  const r = Math.round(20 + (174 - 20) * t);
  const g = Math.round(59 + (184 - 59) * t);
  const b = Math.round(240 + (204 - 240) * t);
  return (
    <div
      style={{
        width: 68,
        height: 38,
        borderRadius: 999,
        position: "relative",
        background: `rgb(${r}, ${g}, ${b})`,
        boxShadow:
          t < 0.5
            ? "inset 0 2px 4px rgba(12, 23, 68, 0.22), 0 0 0 1px rgba(20, 59, 240, 0.14)"
            : "inset 0 2px 4px rgba(12, 23, 68, 0.16)",
        flexShrink: 0,
      }}
    >
      <span
        style={{
          ...pos(thumbLeft, 4),
          width: 30,
          height: 30,
          borderRadius: "50%",
          background: "linear-gradient(180deg, #ffffff 0%, #f4f6fc 100%)",
          boxShadow: "0 2px 6px rgba(9, 17, 48, 0.30)",
        }}
      />
    </div>
  );
}

function SwitchboardAndRevoke({ f }: { f: number }) {
  const cam = camLerp(f, TRUST_CAMERA);

  // Beat 5a states
  const toggleAge = f - cue.toggleOff;
  const isOff = toggleAge >= 0;
  const toggleSlide = easeOutQuart(portion(f, cue.toggleOff, cue.toggleOff + 13));
  const offBadgePop = isOff ? pop(toggleAge) : 0;
  const codexDof =
    f < cue.devinView ? clamp((cam.zoom - 1.25) / (2.15 - 1.25)) : 0;
  const codexPointer = followPointer(f, [
    [cue.macroToggle + 8, 1180, 770],
    [cue.toggleOff - 3, 1325, 663],
    [cue.toggleOff + 18, 1325, 663],
  ]);
  const codexPointerOpacity =
    portion(f, cue.macroToggle + 6, cue.macroToggle + 14) *
    (1 - portion(f, 1120, 1130));
  const pointerScale = 1 / Math.pow(Math.max(1, cam.zoom), 0.52);

  // Directional whip-pan energy (peaks right at midpoint f=1229, completely clean by QA 1236)
  const whipP = portion(f, 1223, 1235);
  const whipEnergy =
    whipP > 0 && whipP < 1 ? Math.pow(Math.sin(Math.PI * whipP), 1.8) : 0;

  // Beat 5b states
  const revokeAge = f - cue.revoke;
  const revoked = revokeAge >= 0;
  const revPop = revoked ? pop(revokeAge) : 0;
  const revToggle = easeOutQuart(portion(f, cue.revoke, cue.revoke + 13));
  const revCheckDraw = portion(f, cue.revoke, cue.revoke + 10);
  const revRecoilY =
    revokeAge >= 0 && revokeAge < 18
      ? 4.5 * Math.exp(-revokeAge * 0.24) * Math.sin(revokeAge * 1.1)
      : 0;
  const revRecoilScale =
    revokeAge >= 0 && revokeAge < 18
      ? 1 - 0.011 * Math.exp(-revokeAge * 0.26) * Math.sin(revokeAge * 0.95)
      : 1;
  const devinPointer = followPointer(f, [
    [1246, 3120, 690],
    [cue.revoke - 2, 3216, 470],
    [cue.revoke + 18, 3216, 470],
  ]);
  // Fade pointer cleanly out over 12 frames (1290..1302f) so it never lingers statically
  const devinPointerOpacity =
    portion(f, 1246, 1254) * (1 - portion(f, 1290, 1302));

  return (
    <AbsoluteFill>
      {/* Bright Track A studio backdrop outside CameraRig: zero edge seams across 2000px whip-pan + subtle parallax */}
      <AmbientStage variant="light" frame={f} offset={scene.trust} />

      {/* Subtle architectural speed streaks right at horizontal whip-pan peak (1223..1235) */}
      {whipEnergy > 0.01 && (
        <AbsoluteFill style={{ pointerEvents: "none", overflow: "hidden" }}>
          {[220, 440, 660, 840].map((y, idx) => (
            <div
              key={y}
              style={{
                position: "absolute",
                left: `${(-15 + idx * 9 + (1 - whipP) * 18).toFixed(1)}%`,
                top: y,
                width: `${46 + (idx % 2) * 22}%`,
                height: idx === 1 ? 3 : 2,
                borderRadius: 999,
                background:
                  "linear-gradient(90deg, transparent 0%, rgba(20, 59, 240, 0.24) 45%, rgba(255, 255, 255, 0.85) 60%, transparent 100%)",
                opacity: whipEnergy * 0.72,
              }}
            />
          ))}
        </AbsoluteFill>
      )}

      <CameraRig {...cam} drift={0.35} frame={f}>
        {/* ================================================================ */}
        {/* BEAT 5a WORLD (centered around x = 960): CODEX SWITCHBOARD       */}
        {/* ================================================================ */}

        {/* Eyebrow / Hero Headline above Codex card */}
        <div
          style={{
            ...pos(0, 114),
            width: 1920,
            textAlign: "center",
            ...display,
          }}
        >
          {f < cue.keepPersonal ? (
            <div
              style={{
                fontSize: 54,
                fontWeight: 700,
                letterSpacing: "-0.044em",
                color: color.muted,
                opacity: 1 - portion(f, cue.keepPersonal - 10, cue.keepPersonal),
              }}
            >
              Per-account permissions.
            </div>
          ) : (
            <MaskReveal
              frame={f}
              start={cue.keepPersonal}
              duration={20}
              style={{ fontSize: 78, fontWeight: 760, letterSpacing: "-0.052em" }}
            >
              <span style={{ color: color.deepNavy }}>
                Keep personal,{" "}
                <span style={{ color: color.cobalt }}>personal.</span>
              </span>
            </MaskReveal>
          )}
        </div>

        {/* Codex Switchboard Card (width=940 @ x=490..1430; rows 852px wide fit 100% inside 2.18x macro!) */}
        <div
          style={{
            ...pos(490, 306),
            width: 940,
            ...trackACard,
            padding: "28px 44px 34px",
          }}
        >
          {/* Card Header */}
          <div
            style={{
              ...row,
              height: 76,
              justifyContent: "space-between",
              paddingBottom: 20,
              borderBottom: `1.5px solid ${color.lineSoft}`,
              opacity: 1 - 0.52 * codexDof,
              filter:
                codexDof > 0.01
                  ? `blur(${(1.6 * codexDof).toFixed(2)}px)`
                  : undefined,
            }}
          >
            <div style={{ ...row, gap: 14 }}>
              <IconTile id="codex" size={44} />
              <span
                style={{
                  fontSize: 34,
                  fontWeight: 740,
                  letterSpacing: "-0.042em",
                  color: color.ink,
                }}
              >
                Codex
              </span>
              <Pill tone="ok" size={18}>
                Active
              </Pill>
              <Pill tone="navy" size={18}>
                Read-only
              </Pill>
            </div>
            <span
              style={{
                fontSize: 20,
                fontWeight: 600,
                letterSpacing: "-0.02em",
                color: color.muted,
              }}
            >
              {isOff ? "Switchboard · 3 of 4 shared" : "Switchboard · 4 accounts"}
            </span>
          </div>

          {/* 4 Account Rows */}
          <div
            style={{
              marginTop: 20,
              display: "flex",
              flexDirection: "column",
              gap: 14,
            }}
          >
            {codexAccounts.map((acc) => {
              const isPersonal = acc.label === "Personal";
              const turnedOff = isPersonal && isOff;
              const tProg = isPersonal ? toggleSlide : 0;

              // Genuine shallow DOF: non-Personal rows soften smoothly as zoom crosses 1.25 -> 2.15
              const rowOpacity = isPersonal
                ? 1
                : 1 - 0.66 * codexDof;
              const rowBlur =
                !isPersonal && codexDof > 0.01
                  ? `blur(${(2.4 * codexDof).toFixed(2)}px)`
                  : undefined;

              const personalRing =
                isPersonal && codexDof > 0.01
                  ? turnedOff
                    ? `0 0 0 2.5px rgba(185, 28, 28, ${(0.22 * codexDof).toFixed(3)}), 0 12px 28px rgba(12, 23, 68, ${(0.12 * codexDof).toFixed(3)})`
                    : `0 0 0 3px rgba(20, 59, 240, ${(0.28 * codexDof).toFixed(3)}), 0 14px 34px rgba(20, 59, 240, ${(0.18 * codexDof).toFixed(3)})`
                  : undefined;

              return (
                <div
                  key={acc.id + acc.account}
                  style={{
                    position: "relative",
                    overflow: "hidden",
                    height: 82,
                    padding: "0 24px",
                    borderRadius: 15,
                    display: "grid",
                    gridTemplateColumns: "232px 1fr 244px",
                    alignItems: "center",
                    gap: 14,
                    background: turnedOff
                      ? "#f6f7fb"
                      : isPersonal
                        ? "#edf1ff"
                        : color.peri,
                    border: `1.5px solid ${
                      turnedOff
                        ? "#e2c8cc"
                        : isPersonal && codexDof > 0.2
                          ? "#6c8bff"
                          : "#a4b6f3"
                    }`,
                    boxShadow: personalRing,
                    opacity: rowOpacity,
                    filter: rowBlur,
                  }}
                >
                  {/* Specular sheen flashing across Personal row on toggle */}
                  {isPersonal && (
                    <LightSweep
                      frame={f}
                      start={cue.toggleOff + 2}
                      duration={24}
                      angle={22}
                      color="#b8c9ff"
                      opacity={0.52}
                    />
                  )}

                  <div style={{ ...row, gap: 12, minWidth: 0 }}>
                    <IconTile id={acc.id} size={42} />
                    <span
                      style={{
                        fontSize: 25,
                        fontWeight: 710,
                        letterSpacing: "-0.036em",
                        color: turnedOff ? color.muted : color.ink,
                        whiteSpace: "nowrap",
                      }}
                    >
                      {acc.name}
                    </span>
                    <Pill
                      tone={turnedOff ? "muted" : acc.tone}
                      size={16}
                    >
                      {acc.label}
                    </Pill>
                  </div>

                  <span
                    style={{
                      fontSize: 22,
                      fontWeight: 590,
                      letterSpacing: "-0.026em",
                      color: turnedOff ? color.muted : color.navy,
                      whiteSpace: "nowrap",
                    }}
                  >
                    {acc.account}
                  </span>

                  <div
                    style={{
                      ...row,
                      justifyContent: "flex-end",
                      gap: 12,
                    }}
                  >
                    {turnedOff ? (
                      <Pill
                        tone="danger"
                        size={15}
                        style={{
                          transform: `scale(${(0.92 + 0.08 * offBadgePop).toFixed(4)})`,
                        }}
                      >
                        Off · Not shared
                      </Pill>
                    ) : (
                      <Pill tone="cobalt" size={15}>
                        Read
                      </Pill>
                    )}
                    <ToggleSwitch offAmount={tProg} />
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        {/* Codex Click PulseRing & Pointer */}
        <PulseRing
          frame={f}
          start={cue.toggleOff}
          x={1325}
          y={663}
          size={185}
          color={color.cobalt}
          duration={24}
          strokeWidth={3.2}
        />
        {codexPointerOpacity > 0.01 && (
          <div style={{ opacity: codexPointerOpacity }}>
            <Pointer
              {...codexPointer}
              age={toggleAge}
              scale={pointerScale}
              ringColor={color.cobalt}
            />
          </div>
        )}

        {/* ================================================================ */}
        {/* BEAT 5b WORLD (centered around x = 2960): DEVIN GRANT & REVOKE   */}
        {/* ================================================================ */}

        {/* Eyebrow / Hero Headline above Devin card */}
        <div
          style={{
            ...pos(2000, 122),
            width: 1920,
            textAlign: "center",
            ...display,
          }}
        >
          {f < cue.cutOffAi ? (
            <div
              style={{
                fontSize: 54,
                fontWeight: 700,
                letterSpacing: "-0.044em",
                color: color.muted,
                opacity: 1 - portion(f, cue.cutOffAi - 10, cue.cutOffAi),
              }}
            >
              AI Access · Active grant
            </div>
          ) : (
            <MaskReveal
              frame={f}
              start={cue.cutOffAi}
              duration={20}
              style={{ fontSize: 80, fontWeight: 760, letterSpacing: "-0.052em" }}
            >
              <span style={{ color: color.deepNavy }}>
                Cut off any AI in{" "}
                <span style={{ color: color.cobalt }}>one click.</span>
              </span>
            </MaskReveal>
          )}
        </div>

        {/* Devin Grant Card (width=900 @ x=2510..3410, height~327 @ y=400..727 -> centered & 100% inside 2.04x macro!) */}
        <div
          style={{
            ...pos(2510, 400),
            width: 900,
            borderRadius: 22,
            padding: "34px 40px 38px",
            overflow: "hidden",
            background: revoked
              ? "linear-gradient(180deg, #fffafa 0%, #f8f6f9 100%)"
              : "linear-gradient(180deg, #ffffff 0%, #fafbff 100%)",
            border: `2px solid ${revoked ? color.dangerLine : color.line}`,
            boxShadow: revoked
              ? "inset 0 1px 0 rgba(255,255,255,0.9), 0 10px 32px rgba(185, 28, 28, 0.11), 0 28px 66px rgba(9, 17, 48, 0.10)"
              : "inset 0 1px 0 rgba(255,255,255,0.95), 0 14px 36px rgba(12, 23, 68, 0.09), 0 34px 76px rgba(9, 17, 48, 0.13)",
            transform: `translate3d(0, ${revRecoilY.toFixed(2)}px, 0) scale(${revRecoilScale.toFixed(5)})`,
            transformOrigin: "50% 50%",
          }}
        >
          {/* Crimson top wash sweeping across card on revoke */}
          {revoked && (
            <div
              style={{
                position: "absolute",
                inset: 0,
                background:
                  "radial-gradient(ellipse 80% 55% at 88% 12%, rgba(220, 38, 38, 0.11) 0%, rgba(220, 38, 38, 0.03) 55%, transparent 100%)",
                opacity: clamp(revPop),
                pointerEvents: "none",
              }}
            />
          )}

          <LightSweep
            frame={f}
            start={cue.revoke}
            duration={22}
            angle={-22}
            color="#ef4444"
            opacity={0.32}
          />

          {/* Row 1: Devin Identity + Status + Revoke Action Button */}
          <div
            style={{
              ...row,
              height: 64,
              justifyContent: "space-between",
              position: "relative",
            }}
          >
            <div style={{ ...row, gap: 14 }}>
              <IconTile id="devin" size={56} />
              <span
                style={{
                  fontSize: 38,
                  fontWeight: 750,
                  letterSpacing: "-0.044em",
                  color: color.ink,
                }}
              >
                Devin
              </span>
              {!revoked ? (
                <Pill tone="ok" size={18}>
                  <span
                    style={{
                      width: 9,
                      height: 9,
                      borderRadius: "50%",
                      background: color.ok,
                    }}
                  />
                  Connected
                </Pill>
              ) : (
                <Pill
                  tone="danger"
                  size={18}
                  style={{
                    transform: `scale(${(0.9 + 0.1 * revPop).toFixed(4)})`,
                  }}
                >
                  <Tick size={15} color={color.danger} />
                  Access revoked
                </Pill>
              )}
              <Pill
                tone="navy"
                size={18}
                style={{ opacity: revoked ? 0.55 : 1 }}
              >
                Read-only
              </Pill>
            </div>

            {!revoked ? (
              <div
                style={{
                  ...row,
                  justifyContent: "center",
                  gap: 9,
                  width: 176,
                  height: 52,
                  padding: "0 22px",
                  borderRadius: 13,
                  background: color.dangerBg,
                  border: `2px solid ${color.dangerLine}`,
                  boxShadow: "0 4px 14px rgba(185, 28, 28, 0.12)",
                  color: color.danger,
                  fontSize: 24,
                  fontWeight: 720,
                  letterSpacing: "-0.03em",
                  whiteSpace: "nowrap",
                  flexShrink: 0,
                }}
              >
                <StrokeIcon
                  name="revoke"
                  size={20}
                  ink={color.danger}
                  progress={1}
                  strokeWidth={2.2}
                />
                Revoke
              </div>
            ) : (
              <div
                style={{
                  ...row,
                  justifyContent: "center",
                  gap: 8,
                  width: 176,
                  height: 52,
                  padding: "0 22px",
                  borderRadius: 13,
                  background:
                    "linear-gradient(180deg, #dc2626 0%, #b91c1c 100%)",
                  border: "2px solid #991b1b",
                  boxShadow:
                    "inset 0 1px 0 rgba(255,255,255,0.28), 0 8px 22px rgba(185, 28, 28, 0.34)",
                  color: color.white,
                  fontSize: 24,
                  fontWeight: 730,
                  letterSpacing: "-0.03em",
                  whiteSpace: "nowrap",
                  flexShrink: 0,
                  transform: `scale(${(0.92 + 0.08 * revPop).toFixed(4)})`,
                }}
              >
                <StrokeIcon
                  name="check"
                  size={21}
                  ink={color.white}
                  progress={revCheckDraw}
                  strokeWidth={2.7}
                />
                Revoked
              </div>
            )}
          </div>

          {/* Row 2: Explicit Scope Chips + Immediate Token Invalidation */}
          <div
            style={{
              marginTop: 26,
              padding: "16px 20px",
              borderRadius: 14,
              background: revoked ? "#f6f5f8" : "#f4f6fd",
              border: `1.5px solid ${revoked ? "#ebd7da" : color.lineSoft}`,
              ...row,
              justifyContent: "space-between",
              position: "relative",
            }}
          >
            <div style={{ ...row, gap: 8 }}>
              <span
                style={{
                  fontSize: 18,
                  fontWeight: 640,
                  color: color.muted,
                  marginRight: 4,
                }}
              >
                Scope:
              </span>
              {grantOps.map((op) => (
                <span
                  key={op}
                  style={{
                    padding: "6px 12px",
                    borderRadius: 8,
                    background: revoked ? "#ffffff" : color.peri,
                    border: `1.5px solid ${revoked ? color.lineSoft : "#c6d2fb"}`,
                    color: revoked ? color.muted : color.navy,
                    fontSize: 17,
                    fontWeight: 650,
                    letterSpacing: "-0.02em",
                    whiteSpace: "nowrap",
                  }}
                >
                  {op}
                </span>
              ))}
            </div>
            <span
              style={{
                fontSize: 19,
                fontWeight: 680,
                letterSpacing: "-0.022em",
                color: revoked ? color.danger : color.ok,
                whiteSpace: "nowrap",
              }}
            >
              {revoked ? "Token invalidated immediately" : "MCP grant active"}
            </span>
          </div>

          {/* Row 3: Bound Account + Unclipped Active/Disconnected Status Toggle */}
          <div
            style={{
              marginTop: 26,
              paddingTop: 24,
              borderTop: `1.5px solid ${color.lineSoft}`,
              ...row,
              justifyContent: "space-between",
              position: "relative",
            }}
          >
            <div style={{ ...row, gap: 13, opacity: revoked ? 0.68 : 1 }}>
              <IconTile id="github" size={44} />
              <span
                style={{
                  fontSize: 26,
                  fontWeight: 700,
                  letterSpacing: "-0.036em",
                  color: color.ink,
                  whiteSpace: "nowrap",
                }}
              >
                GitHub · @acme-alex
              </span>
              <Pill tone="cobalt" size={17}>
                Studio
              </Pill>
            </div>
            <div style={{ ...row, gap: 14, flexShrink: 0 }}>
              {revoked ? (
                <Pill
                  tone="danger"
                  size={18}
                  style={{
                    transform: `scale(${(0.92 + 0.08 * revPop).toFixed(4)})`,
                  }}
                >
                  Disconnected
                </Pill>
              ) : (
                <Pill tone="ok" size={18}>
                  Active
                </Pill>
              )}
              <ToggleSwitch offAmount={revToggle} />
            </div>
          </div>
        </div>

        {/* Devin Revoke Crimson Shockwave + Pointer */}
        <PulseRing
          frame={f}
          start={cue.revoke}
          x={3216}
          y={466}
          size={240}
          color={color.danger}
          duration={24}
          strokeWidth={3.6}
        />
        {devinPointerOpacity > 0.01 && (
          <div style={{ opacity: devinPointerOpacity }}>
            <Pointer
              {...devinPointer}
              age={revokeAge}
              scale={pointerScale}
              ringColor={color.danger}
            />
          </div>
        )}
      </CameraRig>

      {/* Arrival flare into Beat 5a + Whip-pan optical streak peak at midpoint */}
      <TransitionFlash
        frame={f}
        at={scene.trust}
        duration={7}
        mode="flare"
        color="#dbe4ff"
        maxOpacity={0.42}
      />
      <TransitionFlash
        frame={f}
        at={1229}
        duration={6}
        mode="flare"
        color="#dbe4ff"
        maxOpacity={0.44}
      />
    </AbsoluteFill>
  );
}

const slamSpecs = [
  {
    variant: "navy" as const,
    icon: "lock" as const,
    iconInk: "#9ab3ff",
    ringColor: "#6d8eff",
    sheenColor: "#b8c9ff",
    flashColor: "#ffffff",
    ink: color.white,
    lines: ["Runs locally."],
    fontSize: 138,
    badgeStyle: glassDarkCard,
  },
  {
    variant: "light" as const,
    icon: "shield" as const,
    iconInk: color.cobalt,
    ringColor: color.cobalt,
    sheenColor: "#98b3ff",
    flashColor: "#ffffff",
    ink: color.deepNavy,
    lines: ["Encrypted", "on your machine."],
    fontSize: 118,
    badgeStyle: trackACard,
  },
  {
    variant: "cobalt" as const,
    icon: "eye" as const,
    iconInk: color.white,
    ringColor: color.white,
    sheenColor: "#ffffff",
    flashColor: "#dbe4ff",
    ink: color.white,
    lines: ["Read-only by default."],
    fontSize: 120,
    badgeStyle: glassCobaltCard,
  },
] as const;

function Beat5c({ f }: { f: number }) {
  const index = f >= cue.slams[2] ? 2 : f >= cue.slams[1] ? 1 : 0;
  const start = cue.slams[index];
  const nextStart = index < 2 ? cue.slams[index + 1] : scene.finale;
  const spec = slamSpecs[index];

  const localP = portion(f, start, nextStart);
  const pushZoom = 1.0 + 0.08 * easeOutQuart(localP);
  const iconDraw = portion(f, start, start + 16);
  const badgePop = pop(f - start);

  // Subtle 4-frame luminous cobalt pre-bloom leading into Beat 6 switchyard at f=1626
  const exitBloom = index === 2 ? portion(f, scene.finale - 4, scene.finale) : 0;

  return (
    <AbsoluteFill>
      <AmbientStage variant={spec.variant} frame={f} offset={start} />

      <CameraRig zoom={pushZoom} frame={f}>
        <AbsoluteFill
          style={{
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
            padding: "0 110px",
            gap: 36,
          }}
        >
          <div
            style={{
              position: "relative",
              overflow: "hidden",
              width: 132,
              height: 132,
              borderRadius: 30,
              ...spec.badgeStyle,
              display: "grid",
              placeItems: "center",
              transform: `scale(${(0.84 + 0.16 * badgePop).toFixed(4)})`,
            }}
          >
            <LightSweep
              frame={f}
              start={start + 6}
              duration={22}
              color={spec.sheenColor}
              opacity={0.44}
            />
            <StrokeIcon
              name={spec.icon}
              size={76}
              ink={spec.iconInk}
              progress={iconDraw}
              strokeWidth={2.05}
            />
          </div>

          <div
            style={{
              ...display,
              fontSize: spec.fontSize,
              fontWeight: 760,
              letterSpacing: "-0.054em",
              lineHeight: 1.04,
              color: spec.ink,
              textAlign: "center",
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
            }}
          >
            {spec.lines.map((line, i) => (
              <MaskReveal
                key={line}
                frame={f}
                start={start + i * 4}
                duration={15}
              >
                {line}
              </MaskReveal>
            ))}
          </div>
        </AbsoluteFill>

        <PulseRing
          frame={f}
          start={start}
          x={960}
          y={spec.lines.length > 1 ? 399 : 450}
          size={340}
          color={spec.ringColor}
          duration={24}
          strokeWidth={3.2}
        />
      </CameraRig>

      <TransitionFlash
        frame={f}
        at={start}
        duration={7}
        mode="shutter"
        color={spec.flashColor}
        maxOpacity={0.42}
      />

      {exitBloom > 0.01 && (
        <AbsoluteFill
          style={{
            background:
              "radial-gradient(ellipse 75% 65% at 50% 50%, rgba(74, 114, 255, 0.55) 0%, rgba(20, 59, 240, 0.25) 70%, transparent 100%)",
            opacity: exitBloom * 0.75,
            pointerEvents: "none",
          }}
        />
      )}
    </AbsoluteFill>
  );
}

export function Switchboard() {
  const f = useCurrentFrame() + scene.trust;
  if (f >= cue.slams[0]) return <Beat5c f={f} />;
  return <SwitchboardAndRevoke f={f} />;
}
