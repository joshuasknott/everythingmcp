import { AbsoluteFill, useCurrentFrame } from "remotion";
import { harnesses } from "../catalog";
import {
  clamp,
  color,
  display,
  Mark,
  Pill,
  pop,
  portion,
  pos,
  row,
  whiteMark,
} from "../design";
import {
  AmbientStage,
  CameraRig,
  camLerp,
  easeInOutCubic,
  easeOutExpo,
  easeOutQuart,
  LightSweep,
  MaskReveal,
  PulseRing,
  StrokeIcon,
  TransitionFlash,
} from "../motion";
import { glassCobaltCard, glassDarkCard, IconTile } from "../Studio";
import { cue, scene } from "../timeline";

const providers = [
  {
    id: "gmail",
    name: "Gmail",
    detail: "Work · Client · Personal",
    count: "×3",
    top: 378,
    centerY: 438,
    accent: "#6c95ff",
  },
  {
    id: "outlook",
    name: "Outlook",
    detail: "Client + Side",
    count: "×2",
    top: 528,
    centerY: 588,
    accent: "#38bdf8",
  },
  {
    id: "github",
    name: "GitHub",
    detail: "Studio + Personal",
    count: "×2",
    top: 678,
    centerY: 738,
    accent: "#94a8ff",
  },
] as const;

const harnessLayout = [
  { top: 337, centerY: 380 },
  { top: 441, centerY: 484 },
  { top: 545, centerY: 588 },
  { top: 649, centerY: 692 },
  { top: 753, centerY: 796 },
] as const;

function cubicPoint(
  x0: number,
  y0: number,
  cx0: number,
  cy0: number,
  cx1: number,
  cy1: number,
  x1: number,
  y1: number,
  t: number,
) {
  const u = 1 - t;
  const uu = u * u;
  const tt = t * t;
  return {
    x: uu * u * x0 + 3 * uu * t * cx0 + 3 * u * tt * cx1 + tt * t * x1,
    y: uu * u * y0 + 3 * uu * t * cy0 + 3 * u * tt * cy1 + tt * t * y1,
  };
}

export function Drop() {
  const f = useCurrentFrame() + scene.drop;
  const showHub = f >= cue.connectOnce;

  // --- Sub-phase 1: Cobalt Drop Shockwave + Endpoint Copy Pill (348..421f) ---
  if (!showHub) {
    const dropAge = f - cue.drop;
    const slamEase = easeOutExpo(portion(dropAge, 0, 12));
    const emblemScale = 2.35 - 1.35 * slamEase;
    const wordUnlock = easeOutExpo(portion(f, cue.drop + 6, cue.drop + 21));
    const pillRise = easeOutExpo(portion(f, cue.drop + 24, cue.endpointCopy - 4));
    const lockupShiftY = -66 * pillRise;

    const copied = f >= cue.endpointCopy;
    const copyAge = f - cue.endpointCopy;
    const copyPress =
      copied && copyAge < 10
        ? 0.055 * Math.sin((Math.PI * copyAge) / 10)
        : 0;

    const cam = camLerp(
      f,
      [
        { frame: cue.drop, x: 960, y: 540, zoom: 1.0 },
        { frame: cue.drop + 20, x: 960, y: 540, zoom: 1.0, ease: easeOutQuart },
        {
          frame: cue.connectOnce - 1,
          x: 960,
          y: 540,
          zoom: 1.045,
          ease: easeInOutCubic,
        },
      ],
      easeOutQuart,
    );

    const pillWidth = 768;
    const pillLeft = 960 - pillWidth / 2;
    const pillTop = 588;
    const copyBtnCenterX = pillLeft + pillWidth - 96;
    const copyBtnCenterY = pillTop + 43;

    return (
      <AbsoluteFill>
        <AmbientStage variant="cobalt" frame={f} offset={scene.drop} />

        <CameraRig {...cam} drift={0.35} frame={f}>
          {/* Twin shockwave pulse rings on Beat 12 downbeat */}
          <PulseRing
            frame={f}
            start={cue.drop}
            x={960}
            y={510 + lockupShiftY}
            size={780}
            color="rgba(255, 255, 255, 0.88)"
            duration={28}
            strokeWidth={4.5}
          />
          <PulseRing
            frame={f}
            start={cue.drop + 3}
            x={960}
            y={510 + lockupShiftY}
            size={1060}
            color="rgba(182, 206, 255, 0.58)"
            duration={30}
            strokeWidth={2.5}
            double={false}
          />

          {/* Centered Brand Lockup: iconic e punches 2.35x -> 1.0x then unlocks horizontally */}
          <div
            style={{
              position: "absolute",
              left: 0,
              top: 452 + lockupShiftY,
              width: 1920,
              display: "flex",
              justifyContent: "center",
              alignItems: "center",
            }}
          >
            <div
              style={{
                ...row,
                gap: Math.round(28 * wordUnlock),
                transform: `scale(${emblemScale.toFixed(4)})`,
              }}
            >
              {/* Iconic glowing e mark tile */}
              <div
                style={{
                  position: "relative",
                  overflow: "hidden",
                  width: 118,
                  height: 118,
                  borderRadius: 30,
                  background: "linear-gradient(180deg, #ffffff 0%, #edf2ff 100%)",
                  boxShadow:
                    "0 0 0 12px rgba(255, 255, 255, 0.16), 0 22px 62px rgba(6, 15, 68, 0.42)",
                  display: "grid",
                  placeItems: "center",
                  flexShrink: 0,
                }}
              >
                <Mark id="brand" size={68} />
                <LightSweep
                  frame={f}
                  start={cue.drop + 8}
                  duration={24}
                  color="#9ebaff"
                  opacity={0.52}
                />
              </div>

              {/* Horizontal masked unlock into everythingmcp wordmark */}
              <div
                style={{
                  overflow: "hidden",
                  width: `${(776 * wordUnlock).toFixed(2)}px`,
                  paddingTop: 8,
                  paddingBottom: 18,
                  marginTop: -8,
                  marginBottom: -18,
                }}
              >
                <div
                  style={{
                    ...display,
                    fontSize: 108,
                    fontWeight: 760,
                    letterSpacing: "-0.058em",
                    color: color.white,
                    whiteSpace: "nowrap",
                    textShadow: "0 12px 34px rgba(6, 15, 68, 0.34)",
                    transform: `translate3d(${(-44 * (1 - wordUnlock)).toFixed(2)}px, 0, 0)`,
                    opacity: clamp(wordUnlock * 2.2),
                  }}
                >
                  everythingmcp
                </div>
              </div>
            </div>
          </div>

          {/* Luminous Local MCP Endpoint Pill -> Emerald Copied ✓ */}
          {pillRise > 0.005 && (
            <>
              <div
                style={{
                  ...glassCobaltCard,
                  position: "absolute",
                  left: pillLeft,
                  top: pillTop,
                  width: pillWidth,
                  height: 86,
                  borderRadius: 999,
                  padding: "0 13px 0 32px",
                  ...row,
                  justifyContent: "space-between",
                  overflow: "hidden",
                  background:
                    "linear-gradient(180deg, rgba(9, 17, 48, 0.56) 0%, rgba(9, 17, 48, 0.72) 100%)",
                  borderColor: copied
                    ? "rgba(52, 211, 153, 0.72)"
                    : "rgba(255, 255, 255, 0.38)",
                  boxShadow: copied
                    ? "inset 0 1px 0 rgba(255,255,255,0.34), 0 0 36px rgba(16, 185, 129, 0.36), 0 22px 54px rgba(6, 15, 68, 0.42)"
                    : "inset 0 1px 0 rgba(255,255,255,0.34), 0 22px 54px rgba(6, 15, 68, 0.42)",
                  opacity: clamp(pillRise * 1.5),
                  transform: `translate3d(0, ${(28 * (1 - pillRise)).toFixed(2)}px, 0) scale(${(0.95 + 0.05 * pillRise).toFixed(4)})`,
                }}
              >
                <div style={{ ...row, gap: 16 }}>
                  <span
                    style={{
                      width: 11,
                      height: 11,
                      borderRadius: "50%",
                      background: "#34d399",
                      boxShadow: "0 0 12px rgba(52, 211, 153, 0.9)",
                      flexShrink: 0,
                    }}
                  />
                  <span
                    style={{
                      fontSize: 31,
                      fontWeight: 620,
                      letterSpacing: "-0.025em",
                      fontVariantNumeric: "tabular-nums",
                      color: color.white,
                      whiteSpace: "nowrap",
                    }}
                  >
                    http://127.0.0.1:8765/mcp
                  </span>
                </div>

                {/* Copy -> Emerald Copied ✓ button */}
                <div
                  style={{
                    height: 60,
                    minWidth: 166,
                    padding: "0 24px",
                    borderRadius: 999,
                    ...row,
                    justifyContent: "center",
                    gap: 10,
                    background: copied
                      ? "linear-gradient(180deg, #10b981 0%, #059669 100%)"
                      : "linear-gradient(180deg, #ffffff 0%, #eef2ff 100%)",
                    color: copied ? color.white : color.deepNavy,
                    fontSize: 24,
                    fontWeight: 730,
                    letterSpacing: "-0.03em",
                    boxShadow: copied
                      ? "inset 0 1px 0 rgba(255,255,255,0.35), 0 6px 22px rgba(16, 185, 129, 0.55)"
                      : "0 4px 16px rgba(6, 15, 68, 0.24)",
                    transform: `scale(${(1 - copyPress).toFixed(4)})`,
                    flexShrink: 0,
                  }}
                >
                  {copied ? (
                    <>
                      <span>Copied</span>
                      <StrokeIcon
                        name="check"
                        size={23}
                        ink="#ffffff"
                        progress={portion(copyAge, 0, 10)}
                        strokeWidth={2.9}
                      />
                    </>
                  ) : (
                    <span>Copy</span>
                  )}
                </div>

                <LightSweep
                  frame={f}
                  start={cue.endpointCopy}
                  duration={24}
                  color="#ffffff"
                  opacity={0.54}
                />
              </div>

              <PulseRing
                frame={f}
                start={cue.endpointCopy}
                x={copyBtnCenterX}
                y={copyBtnCenterY}
                size={250}
                color="#34d399"
                duration={22}
                strokeWidth={3.8}
              />
            </>
          )}
        </CameraRig>

        <TransitionFlash
          frame={f}
          at={cue.drop}
          duration={10}
          color="#ffffff"
          maxOpacity={0.64}
          mode="bloom"
        />
      </AbsoluteFill>
    );
  }

  // --- Sub-phase 2: Luminous Optical-Fiber Signal Core + Zoom-Through Match Cut (421..581f) ---
  const hubX = 960;
  const hubY = 588;
  const leftCardRight = 556;
  const rightCardLeft = 1364;
  const codexCenterX = 1555;
  const codexCenterY = 380;

  const headlineSwapped = f >= cue.oneEndpoint;
  const firstHeadlineFade = 1 - portion(f, cue.oneEndpoint - 2, cue.oneEndpoint + 4);
  const zoomOutHeadlineFade = 1 - portion(f, cue.zoomToCodex, cue.zoomToCodex + 7);

  const snapped = f >= cue.hubSnap;
  const snapDraw = easeOutExpo(portion(f, cue.hubSnap, cue.hubSnap + 16));
  const corePulseSnap =
    snapped && f < cue.hubSnap + 18
      ? 0.065 * Math.sin(Math.PI * portion(f, cue.hubSnap, cue.hubSnap + 18))
      : 0;
  const corePulseFan =
    f >= cue.hubFan && f < cue.hubFan + 18
      ? 0.07 * Math.sin(Math.PI * portion(f, cue.hubFan, cue.hubFan + 18))
      : 0;

  const zoomCutP = portion(f, cue.zoomToCodex, scene.proof);
  const driftScale = 0.62 * (1 - portion(f, cue.zoomToCodex - 6, cue.zoomToCodex));

  const cam = camLerp(
    f,
    [
      { frame: cue.connectOnce, x: 960, y: 540, zoom: 1.07, rotate: 0 },
      {
        frame: cue.connectOnce + 34,
        x: 960,
        y: 540,
        zoom: 1.0,
        rotate: 0,
        ease: easeOutQuart,
      },
      { frame: cue.hubSnap, x: 960, y: 540, zoom: 1.0, rotate: 0 },
      {
        frame: cue.hubSnap + 11,
        x: 960,
        y: 540,
        zoom: 1.022,
        rotate: 0,
        ease: easeOutQuart,
      },
      {
        frame: cue.hubFan - 2,
        x: 960,
        y: 540,
        zoom: 1.005,
        rotate: 0,
        ease: easeInOutCubic,
      },
      {
        frame: cue.zoomToCodex - 1,
        x: 986,
        y: 536,
        zoom: 1.02,
        rotate: 0,
        ease: easeInOutCubic,
      },
      {
        frame: 573,
        x: codexCenterX,
        y: codexCenterY,
        zoom: 2.38,
        rotate: -0.6,
        ease: easeOutExpo,
      },
      {
        frame: scene.proof,
        x: codexCenterX,
        y: codexCenterY,
        zoom: 3.85,
        rotate: -1.1,
        ease: easeInOutCubic,
      },
    ],
    easeInOutCubic,
  );

  return (
    <AbsoluteFill>
      {/* Rich navy + central electric cobalt luminous stage */}
      <AmbientStage variant="navy" frame={f} offset={scene.drop} />
      <AbsoluteFill
        style={{
          background:
            "radial-gradient(ellipse 68% 62% at 50% 54%, rgba(20, 59, 240, 0.42) 0%, rgba(20, 59, 240, 0.14) 48%, rgba(9, 17, 48, 0) 76%)",
          pointerEvents: "none",
        }}
      />

      <CameraRig {...cam} drift={driftScale} frame={f}>
        {/* Upper Kinetic Headline: "Connect once." -> "Plug one link into any AI." */}
        <div
          style={{
            position: "absolute",
            left: 0,
            top: 76,
            width: 1920,
            height: 112,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            opacity: zoomOutHeadlineFade,
          }}
        >
          {firstHeadlineFade > 0.01 && (
            <div
              style={{
                position: "absolute",
                opacity: firstHeadlineFade,
                transform: `translate3d(0, ${(-18 * (1 - firstHeadlineFade)).toFixed(2)}px, 0)`,
              }}
            >
              <MaskReveal
                frame={f}
                start={cue.connectOnce}
                duration={14}
                yOffset="112%"
              >
                <span
                  style={{
                    ...display,
                    fontSize: 80,
                    fontWeight: 750,
                    letterSpacing: "-0.054em",
                    color: color.white,
                  }}
                >
                  Connect <span style={{ color: "#8eb0ff" }}>once.</span>
                </span>
              </MaskReveal>
            </div>
          )}

          {headlineSwapped && (
            <MaskReveal
              frame={f}
              start={cue.oneEndpoint}
              duration={15}
              yOffset="112%"
            >
              <span
                style={{
                  ...display,
                  fontSize: 76,
                  fontWeight: 750,
                  letterSpacing: "-0.054em",
                  color: color.white,
                }}
              >
                Plug one link into{" "}
                <span style={{ color: "#8eb0ff" }}>any AI.</span>
              </span>
            </MaskReveal>
          )}
        </div>

        {/* Luminous Optical-Fiber SVG Conduits + Racing Light Packets */}
        <svg
          width="1920"
          height="1080"
          viewBox="0 0 1920 1080"
          style={{ position: "absolute", inset: 0, pointerEvents: "none" }}
        >
          {/* Orbiting aura dashed ring around the e core */}
          <g transform={`rotate(${(f * 0.45).toFixed(2)} ${hubX} ${hubY})`}>
            <circle
              cx={hubX}
              cy={hubY}
              r={154}
              fill="none"
              stroke="rgba(130, 166, 255, 0.34)"
              strokeWidth="2"
              strokeDasharray="10 14"
            />
          </g>
          <g transform={`rotate(${(-f * 0.32).toFixed(2)} ${hubX} ${hubY})`}>
            <circle
              cx={hubX}
              cy={hubY}
              r={126}
              fill="none"
              stroke="rgba(202, 220, 255, 0.30)"
              strokeWidth="1.5"
              strokeDasharray="4 10"
            />
          </g>

          {/* Left Optical Conduits (Providers -> Hub Core) */}
          {providers.map((p, idx) => {
            const x0 = leftCardRight;
            const y0 = p.centerY;
            const x1 = hubX - 92;
            const y1 = hubY;
            const cx0 = x0 + 138;
            const cy0 = y0;
            const cx1 = x1 - 138;
            const cy1 = y1;
            const d = `M ${x0} ${y0} C ${cx0} ${cy0}, ${cx1} ${cy1}, ${x1} ${y1}`;

            const packetTs = snapped
              ? [0, 0.34, 0.68].map(
                  (phase) =>
                    ((f - cue.hubSnap) * 0.028 + phase + idx * 0.13) % 1,
                )
              : [];

            return (
              <g key={p.id}>
                {/* Dormant optical fiber glass channel */}
                <path
                  d={d}
                  fill="none"
                  stroke="rgba(156, 184, 255, 0.22)"
                  strokeWidth="3.5"
                  strokeLinecap="round"
                />
                {snapped && (
                  <>
                    {/* Outer electric cobalt halo */}
                    <path
                      d={d}
                      fill="none"
                      stroke="rgba(64, 114, 255, 0.32)"
                      strokeWidth="14"
                      strokeLinecap="round"
                      pathLength={1}
                      strokeDasharray="1"
                      strokeDashoffset={1 - snapDraw}
                    />
                    {/* Mid luminous sheath */}
                    <path
                      d={d}
                      fill="none"
                      stroke="#5d8aff"
                      strokeWidth="6.5"
                      strokeLinecap="round"
                      pathLength={1}
                      strokeDasharray="1"
                      strokeDashoffset={1 - snapDraw}
                    />
                    {/* Razor white optical core */}
                    <path
                      d={d}
                      fill="none"
                      stroke="#ffffff"
                      strokeWidth="2.6"
                      strokeLinecap="round"
                      pathLength={1}
                      strokeDasharray="1"
                      strokeDashoffset={1 - snapDraw}
                    />
                    {/* Racing light packets along exact cubic bezier */}
                    {packetTs.map((t, pIdx) => {
                      if (t > snapDraw) return null;
                      const pt = cubicPoint(x0, y0, cx0, cy0, cx1, cy1, x1, y1, t);
                      const envFade = Math.sin(Math.PI * t);
                      return (
                        <g key={pIdx} opacity={clamp(envFade * 1.4)}>
                          <circle
                            cx={pt.x}
                            cy={pt.y}
                            r={12}
                            fill="rgba(93, 138, 255, 0.45)"
                          />
                          <circle cx={pt.x} cy={pt.y} r={5.2} fill="#ffffff" />
                        </g>
                      );
                    })}
                  </>
                )}
              </g>
            );
          })}

          {/* Right Optical Conduits (Hub Core -> 5 AI Harnesses, locked to 5-note Am7 arp) */}
          {harnessLayout.map((h, i) => {
            const x0 = hubX + 92;
            const y0 = hubY;
            const x1 = rightCardLeft;
            const y1 = h.centerY;
            const cx0 = x0 + 132;
            const cy0 = y0;
            const cx1 = x1 - 132;
            const cy1 = y1;
            const d = `M ${x0} ${y0} C ${cx0} ${cy0}, ${cx1} ${cy1}, ${x1} ${y1}`;

            const fireAt = cue.hubFan + i * 3;
            const active = f >= fireAt;
            const beamDraw = easeOutExpo(portion(f, fireAt, fireAt + 11));
            const isCodex = i === 0;
            const packetTs = active
              ? [0, 0.5].map(
                  (phase) => ((f - fireAt) * 0.036 + phase) % 1,
                )
              : [];

            return (
              <g key={harnesses[i][0]}>
                {snapped && (
                  <path
                    d={d}
                    fill="none"
                    stroke="rgba(156, 184, 255, 0.16)"
                    strokeWidth="3"
                    strokeDasharray="8 10"
                  />
                )}
                {active && (
                  <>
                    <path
                      d={d}
                      fill="none"
                      stroke={
                        isCodex && zoomCutP > 0
                          ? "rgba(132, 174, 255, 0.52)"
                          : "rgba(64, 114, 255, 0.30)"
                      }
                      strokeWidth={isCodex && zoomCutP > 0 ? "18" : "13"}
                      strokeLinecap="round"
                      pathLength={1}
                      strokeDasharray="1"
                      strokeDashoffset={1 - beamDraw}
                    />
                    <path
                      d={d}
                      fill="none"
                      stroke="#6390ff"
                      strokeWidth="6"
                      strokeLinecap="round"
                      pathLength={1}
                      strokeDasharray="1"
                      strokeDashoffset={1 - beamDraw}
                    />
                    <path
                      d={d}
                      fill="none"
                      stroke="#ffffff"
                      strokeWidth="2.5"
                      strokeLinecap="round"
                      pathLength={1}
                      strokeDasharray="1"
                      strokeDashoffset={1 - beamDraw}
                    />
                    {packetTs.map((t, pIdx) => {
                      if (t > beamDraw) return null;
                      const pt = cubicPoint(x0, y0, cx0, cy0, cx1, cy1, x1, y1, t);
                      const envFade = Math.sin(Math.PI * t);
                      return (
                        <g key={pIdx} opacity={clamp(envFade * 1.4)}>
                          <circle
                            cx={pt.x}
                            cy={pt.y}
                            r={11}
                            fill="rgba(118, 160, 255, 0.48)"
                          />
                          <circle cx={pt.x} cy={pt.y} r={4.8} fill="#ffffff" />
                        </g>
                      );
                    })}
                  </>
                )}
              </g>
            );
          })}
        </svg>

        {/* Left Column: 3 Multi-Account Provider Cards */}
        {providers.map((p, i) => {
          const cardStart = cue.connectOnce + i * 5;
          const cardP = easeOutExpo(portion(f, cardStart, cardStart + 14));
          const cardOpacity = clamp(cardP * 1.5);
          return (
            <div
              key={p.id}
              style={{
                ...glassDarkCard,
                position: "absolute",
                left: 152,
                top: p.top,
                width: 404,
                height: 120,
                padding: "0 22px",
                ...row,
                gap: 16,
                overflow: "hidden",
                borderColor: snapped
                  ? "rgba(130, 166, 255, 0.56)"
                  : "rgba(114, 142, 226, 0.30)",
                boxShadow: snapped
                  ? "inset 0 1px 0 rgba(224,234,255,0.28), 0 0 26px rgba(20, 59, 240, 0.28), 0 22px 54px rgba(3, 7, 24, 0.58)"
                  : glassDarkCard.boxShadow,
                opacity: cardOpacity,
                transform: `translate3d(${(-32 * (1 - cardP)).toFixed(2)}px, 0, 0)`,
              }}
            >
              <IconTile id={p.id} size={56} />
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ ...row, gap: 10 }}>
                  <span
                    style={{
                      fontSize: 31,
                      fontWeight: 720,
                      letterSpacing: "-0.04em",
                      color: color.white,
                      lineHeight: 1.08,
                    }}
                  >
                    {p.name}
                  </span>
                  <Pill tone="cobalt" surface="dark" size={18}>
                    {p.count}
                  </Pill>
                </div>
                <div
                  style={{
                    fontSize: 19,
                    fontWeight: 560,
                    color: "#a9bfff",
                    marginTop: 5,
                    letterSpacing: "-0.024em",
                    whiteSpace: "nowrap",
                  }}
                >
                  {p.detail}
                </div>
              </div>
              <span
                style={{
                  width: 11,
                  height: 11,
                  borderRadius: "50%",
                  background: snapped ? "#34d399" : "#5a70b5",
                  boxShadow: snapped
                    ? "0 0 12px rgba(52, 211, 153, 0.9)"
                    : undefined,
                  flexShrink: 0,
                }}
              />
              <LightSweep
                frame={f}
                start={cue.hubSnap + i * 3}
                duration={22}
                color="#b8ceff"
                opacity={0.38}
              />
            </div>
          );
        })}

        {/* Center Pulsing Electric Cobalt e Hub Core */}
        <div
          style={{
            ...pos(hubX - 180, hubY - 180),
            width: 360,
            height: 360,
            borderRadius: "50%",
            background:
              "radial-gradient(circle, rgba(56, 108, 255, 0.56) 0%, rgba(20, 59, 240, 0.22) 44%, rgba(20, 59, 240, 0) 74%)",
            transform: `scale(${(0.95 + 0.08 * Math.sin(f * 0.14) + corePulseSnap * 2 + corePulseFan * 2).toFixed(4)})`,
            pointerEvents: "none",
          }}
        />
        <PulseRing
          frame={f}
          start={cue.hubSnap}
          x={hubX}
          y={hubY}
          size={420}
          color="#80a8ff"
          duration={24}
          strokeWidth={3.8}
        />
        <PulseRing
          frame={f}
          start={cue.hubFan}
          x={hubX}
          y={hubY}
          size={480}
          color="#ffffff"
          duration={22}
          strokeWidth={4}
        />

        <div
          style={{
            position: "absolute",
            left: hubX - 92,
            top: hubY - 92,
            width: 184,
            height: 184,
            borderRadius: 42,
            overflow: "hidden",
            background:
              "linear-gradient(180deg, #2b59ff 0%, #143bf0 58%, #0d2bc2 100%)",
            border: "2px solid rgba(196, 218, 255, 0.68)",
            boxShadow:
              "inset 0 2px 0 rgba(255, 255, 255, 0.5), 0 0 0 12px rgba(20, 59, 240, 0.24), 0 24px 64px rgba(4, 10, 38, 0.66)",
            display: "grid",
            placeItems: "center",
            transform: `scale(${(1 + corePulseSnap + corePulseFan).toFixed(4)})`,
          }}
        >
          <Mark id="brand" size={96} style={whiteMark} />
          <LightSweep
            frame={f}
            start={cue.hubSnap}
            duration={22}
            color="#ffffff"
            opacity={0.5}
          />
          <LightSweep
            frame={f}
            start={cue.hubFan}
            duration={20}
            color="#ffffff"
            opacity={0.55}
          />
        </div>

        {/* Center Core Label Pill */}
        <div
          style={{
            ...pos(hubX - 150, hubY + 124),
            width: 300,
            textAlign: "center",
          }}
        >
          <Pill
            tone="glass"
            surface="dark"
            size={22}
            style={{
              background: "rgba(9, 17, 48, 0.84)",
              borderColor: "rgba(138, 170, 255, 0.45)",
              padding: "8px 20px",
            }}
          >
            <span
              style={{
                width: 9,
                height: 9,
                borderRadius: "50%",
                background: "#34d399",
                boxShadow: "0 0 8px rgba(52, 211, 153, 0.9)",
              }}
            />
            everythingmcp
          </Pill>
        </div>

        {/* Right Column: 5 AI Harnesses igniting sequentially on hubFan + i * 3 */}
        {harnesses.map(([id, name], i) => {
          const fireAt = cue.hubFan + i * 3;
          const ignited = f >= fireAt;
          const ignitePop = pop(f - fireAt);
          const previewP = easeOutQuart(portion(f, cue.hubSnap, cue.hubSnap + 14));
          if (previewP <= 0.005 && !ignited) return null;

          const layout = harnessLayout[i];
          const isCodex = i === 0;
          const codexBoost = isCodex ? zoomCutP : 0;
          const scale = ignited
            ? 0.94 + 0.06 * ignitePop + 0.035 * codexBoost
            : 0.96;

          return (
            <div key={id}>
              {ignited && (
                <PulseRing
                  frame={f}
                  start={fireAt}
                  x={rightCardLeft + 191}
                  y={layout.centerY}
                  size={250}
                  color={isCodex ? "#ffffff" : "#7ca4ff"}
                  duration={18}
                  strokeWidth={3}
                  double={false}
                />
              )}
              <div
                style={{
                  position: "absolute",
                  left: rightCardLeft,
                  top: layout.top,
                  width: 382,
                  height: 86,
                  borderRadius: 20,
                  overflow: "hidden",
                  padding: "0 20px",
                  ...row,
                  gap: 16,
                  background: ignited
                    ? "linear-gradient(180deg, #ffffff 0%, #eff4ff 100%)"
                    : "rgba(22, 36, 88, 0.56)",
                  border: ignited
                    ? `2px solid ${isCodex && codexBoost > 0 ? "#ffffff" : "#b8ceff"}`
                    : "1.5px solid rgba(130, 160, 240, 0.28)",
                  boxShadow: ignited
                    ? isCodex && codexBoost > 0
                      ? "0 0 0 10px rgba(96, 146, 255, 0.36), 0 0 56px rgba(96, 146, 255, 0.85), 0 20px 44px rgba(4, 10, 32, 0.45)"
                      : "0 0 32px rgba(64, 114, 255, 0.44), 0 16px 34px rgba(4, 10, 32, 0.42)"
                    : "none",
                  opacity: ignited ? clamp(0.65 + 0.35 * ignitePop) : 0.48 * previewP,
                  transform: `scale(${scale.toFixed(4)})`,
                }}
              >
                {/* White-backed logo tile */}
                <span
                  style={{
                    width: 48,
                    height: 48,
                    borderRadius: 13,
                    background: color.white,
                    border: ignited
                      ? `1.5px solid ${color.lineSoft}`
                      : "1.5px solid rgba(255, 255, 255, 0.35)",
                    display: "grid",
                    placeItems: "center",
                    flexShrink: 0,
                    boxShadow: "0 3px 10px rgba(9, 17, 48, 0.14)",
                  }}
                >
                  <Mark id={id} size={32} />
                </span>

                <span
                  style={{
                    fontSize: 29,
                    fontWeight: 720,
                    letterSpacing: "-0.038em",
                    color: ignited ? color.deepNavy : "#d4e0ff",
                    flex: 1,
                    whiteSpace: "nowrap",
                  }}
                >
                  {name}
                </span>

                <span
                  style={{
                    width: 10,
                    height: 10,
                    borderRadius: "50%",
                    background: ignited ? color.ok : "rgba(160, 180, 235, 0.35)",
                    boxShadow: ignited
                      ? "0 0 10px rgba(10, 124, 77, 0.6)"
                      : undefined,
                    flexShrink: 0,
                  }}
                />

                {ignited && (
                  <LightSweep
                    frame={f}
                    start={fireAt + 1}
                    duration={18}
                    color="#9ab8ff"
                    opacity={0.46}
                  />
                )}
              </div>
            </div>
          );
        })}
      </CameraRig>

      {/* Portal glow + TransitionFlash bridging Zoom-Through straight into Beat 4 Codex */}
      {zoomCutP > 0.35 && (
        <AbsoluteFill
          style={{
            background:
              "radial-gradient(ellipse 68% 64% at 50% 50%, rgba(219, 231, 255, 0.85) 0%, rgba(56, 108, 255, 0.45) 48%, rgba(9, 17, 48, 0) 80%)",
            opacity: clamp(Math.pow(portion(zoomCutP, 0.35, 1), 1.8) * 0.72),
            pointerEvents: "none",
          }}
        />
      )}

      <TransitionFlash
        frame={f}
        at={cue.connectOnce}
        duration={7}
        color="#7da2ff"
        maxOpacity={0.32}
        mode="bloom"
      />
      <TransitionFlash
        frame={f}
        at={scene.proof - 1}
        duration={5}
        color="#dbe7ff"
        maxOpacity={0.76}
        mode="bloom"
      />
    </AbsoluteFill>
  );
}
