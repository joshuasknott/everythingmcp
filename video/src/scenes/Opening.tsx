import { AbsoluteFill, useCurrentFrame } from "remotion";
import { harnesses, hookAccounts, openerWords } from "../catalog";
import {
  clamp,
  color,
  display,
  followPointer,
  Mark,
  Pill,
  Pointer,
  pop,
  portion,
  pos,
  row,
} from "../design";
import {
  AmbientStage,
  CameraRig,
  camLerp,
  easeInOutQuart,
  easeOutExpo,
  easeOutQuart,
  LightSweep,
  MaskReveal,
  PulseRing,
  StrokeIcon,
  TransitionFlash,
} from "../motion";
import { Dots, glassDarkCard, IconTile, trackACard } from "../Studio";
import { cue, scene } from "../timeline";

const deckAccounts = [
  ...hookAccounts,
  {
    id: "outlook",
    name: "Outlook",
    account: "alex@side.dev",
    label: "Side",
    stripes: ["#12a7ee"],
    tone: "cobalt" as const,
  },
] as const;

const deckLayout = [
  { x: 118, y: 236, rot: -1.35, z: 3 },
  { x: 704, y: 202, rot: 0.48, z: 5 },
  { x: 1290, y: 244, rot: 1.32, z: 3 },
  { x: 164, y: 514, rot: 1.05, z: 4 },
  { x: 722, y: 482, rot: -0.58, z: 6 },
  { x: 1278, y: 522, rot: -1.18, z: 4 },
] as const;

const flashTint: Record<
  (typeof openerWords)[number]["tone"],
  { glow: string; ring: string; dot: string }
> = {
  navy: {
    glow: "radial-gradient(ellipse 68% 58% at 50% 48%, rgba(20, 59, 240, 0.34) 0%, rgba(20, 59, 240, 0) 74%)",
    ring: "#6a91ff",
    dot: "#5c85ff",
  },
  ok: {
    glow: "radial-gradient(ellipse 68% 58% at 50% 48%, rgba(16, 185, 129, 0.25) 0%, rgba(16, 185, 129, 0) 74%)",
    ring: "#34d399",
    dot: "#34d399",
  },
  warn: {
    glow: "radial-gradient(ellipse 68% 58% at 50% 48%, rgba(18, 167, 238, 0.28) 0%, rgba(18, 167, 238, 0) 74%)",
    ring: "#38bdf8",
    dot: "#38bdf8",
  },
  cobalt: {
    glow: "radial-gradient(ellipse 68% 58% at 50% 48%, rgba(99, 102, 241, 0.34) 0%, rgba(20, 59, 240, 0) 74%)",
    ring: "#8fa8ff",
    dot: "#8fa8ff",
  },
};

export function Opening() {
  const f = useCurrentFrame();
  const inWords = f < cue.hookLine;
  const inSplit = f >= cue.lifeSplit;

  // --- Sub-phase 1: Staccato "Don't Blink" Word Flashes (0..58f) ---
  if (inWords) {
    let wordIdx = 0;
    for (let i = 0; i < cue.wordFlashes.length; i++) {
      if (f >= cue.wordFlashes[i]) wordIdx = i;
    }
    const item = openerWords[wordIdx];
    const flashStart = cue.wordFlashes[wordIdx];
    const age = f - flashStart;
    const punchEase = easeOutExpo(portion(age, 0, 11));
    const lockScale = 1 + 0.08 * (1 - punchEase);
    const tilePop = easeOutExpo(portion(age, wordIdx === 0 ? -4 : -1, 10));
    const tint = flashTint[item.tone];
    const tintPulse = 0.65 + 0.35 * (1 - easeOutQuart(portion(age, 0, 13)));
    const wordSize = item.word.length > 10 ? 128 : 148;
    const revealStart = wordIdx === 0 ? -4 : flashStart - 1;
    const revealDuration = wordIdx === 0 ? 11 : 10;

    return (
      <AbsoluteFill>
        <AmbientStage variant="navy" frame={f} />
        {/* Per-word polarity aura tint pulse */}
        <AbsoluteFill
          style={{
            background: tint.glow,
            opacity: tintPulse,
            pointerEvents: "none",
          }}
        />
        <CameraRig
          focusX={960}
          focusY={540}
          zoom={1 + 0.015 * easeOutQuart(portion(age, 0, 14))}
          drift={0.35}
          frame={f}
        >
          <PulseRing
            frame={f}
            start={wordIdx === 0 ? -2 : flashStart}
            x={960}
            y={540}
            size={460}
            color={tint.ring}
            duration={16}
            strokeWidth={3}
          />
          <div
            style={{
              position: "absolute",
              inset: 0,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
            }}
          >
            <div
              style={{
                ...row,
                gap: 34,
                transform: `scale(${lockScale.toFixed(4)})`,
              }}
            >
              {/* Crisp glowing brand tile */}
              <div
                style={{
                  position: "relative",
                  overflow: "hidden",
                  width: 118,
                  height: 118,
                  borderRadius: 30,
                  background:
                    "linear-gradient(180deg, #ffffff 0%, #eef3ff 100%)",
                  border: "2px solid rgba(255, 255, 255, 0.92)",
                  boxShadow: `0 0 0 10px rgba(108, 149, 255, 0.14), 0 18px 46px rgba(3, 8, 28, 0.56), 0 0 56px ${tint.ring}55`,
                  display: "grid",
                  placeItems: "center",
                  transform: `scale(${(0.84 + 0.16 * tilePop).toFixed(4)})`,
                  flexShrink: 0,
                }}
              >
                <Mark id={item.icon} size={66} />
                <LightSweep
                  frame={f}
                  start={wordIdx === 0 ? -3 : flashStart}
                  duration={14}
                  color="#c8d8ff"
                  opacity={0.48}
                />
              </div>

              {/* Giant masked typography punch */}
              <MaskReveal
                key={item.word}
                frame={f}
                start={revealStart}
                duration={revealDuration}
                yOffset="108%"
              >
                <span
                  style={{
                    ...display,
                    fontSize: wordSize,
                    fontWeight: 760,
                    letterSpacing: "-0.058em",
                    color: color.white,
                    textShadow: "0 14px 40px rgba(4, 10, 32, 0.45)",
                  }}
                >
                  {item.word.slice(0, -1)}
                  <span style={{ color: tint.dot }}>.</span>
                </span>
              </MaskReveal>
            </div>
          </div>
        </CameraRig>

        {wordIdx > 0 && (
          <TransitionFlash
            frame={f}
            at={flashStart}
            duration={5}
            color="#d8e4ff"
            maxOpacity={0.14}
            mode="shutter"
          />
        )}
      </AbsoluteFill>
    );
  }

  // --- Sub-phase 2 & 3: Hook Line (58..87f) -> Spatial Cascade Pull-Back (87..174f) ---
  const cam = !inSplit
    ? camLerp(
        f,
        [
          { frame: cue.hookLine, x: 960, y: 540, zoom: 1.0 },
          {
            frame: cue.lifeSplit - 1,
            x: 960,
            y: 540,
            zoom: 1.045,
            ease: easeOutQuart,
          },
        ],
        easeOutQuart,
      )
    : camLerp(
        f,
        [
          { frame: cue.lifeSplit, x: 960, y: 536, zoom: 1.12, rotate: -0.35 },
          {
            frame: cue.lifeSplit + 38,
            x: 960,
            y: 540,
            zoom: 1.0,
            rotate: 0,
            ease: easeOutQuart,
          },
          { frame: scene.frustration, x: 960, y: 540, zoom: 1.0, rotate: 0 },
        ],
        easeOutQuart,
      );

  const splitGlide = easeOutExpo(
    portion(f, cue.lifeSplit - 8, cue.lifeSplit + 4),
  );
  const headlineY = 486 + (74 - 486) * splitGlide;
  const headlineSize = 86 + (76 - 86) * splitGlide;
  const dockP = inSplit
    ? easeOutExpo(portion(f, cue.hookChips[4], cue.hookChips[5] + 16))
    : 0;

  return (
    <AbsoluteFill>
      <AmbientStage variant="navy" frame={f} />

      <CameraRig {...cam} drift={inSplit ? 0.72 : 0.45} frame={f}>
        {/* Subtle volumetric spotlight behind the spatial deck */}
        {inSplit && (
          <div
            style={{
              ...pos(960 - 680, 460 - 300),
              width: 1360,
              height: 600,
              borderRadius: "50%",
              background:
                "radial-gradient(ellipse at center, rgba(35, 84, 255, 0.24) 0%, rgba(20, 59, 240, 0.07) 48%, rgba(9, 17, 48, 0) 74%)",
              opacity: splitGlide,
              pointerEvents: "none",
            }}
          />
        )}

        {/* Headline: centered hook line -> glides smoothly to upper safe area */}
        <div
          style={{
            position: "absolute",
            left: 0,
            top: headlineY,
            width: 1920,
            textAlign: "center",
            zIndex: 10,
          }}
        >
          <MaskReveal frame={f} start={cue.hookLine} duration={16} yOffset="112%">
            <span
              style={{
                ...display,
                fontSize: headlineSize,
                fontWeight: 750,
                letterSpacing: "-0.054em",
                color: color.white,
                textShadow: "0 12px 34px rgba(4, 10, 32, 0.42)",
              }}
            >
              You don&apos;t have{" "}
              <span style={{ color: "#8baaff" }}>one life.</span>
            </span>
          </MaskReveal>
        </div>

        {/* 6 Layered Spatial Track A Account Cards */}
        {inSplit &&
          deckAccounts.map((acc, i) => {
            const start = cue.hookChips[i];
            if (f < start) return null;
            const age = f - start;
            const p = pop(age);
            const settle = easeOutExpo(portion(age, 0, 18));
            const layout = deckLayout[i];
            const floatY = Math.sin((f + i * 29) * 0.052) * 3.4;
            const entryY = 44 * (1 - settle);
            const entryScale = 0.88 + 0.12 * p;
            const cardOpacity = clamp(age / 5);

            return (
              <div
                key={`${acc.id}-${acc.account}`}
                style={{
                  ...trackACard,
                  position: "absolute",
                  left: layout.x,
                  top: layout.y,
                  width: 512,
                  height: 224,
                  overflow: "hidden",
                  display: "flex",
                  flexDirection: "column",
                  zIndex: layout.z,
                  opacity: cardOpacity,
                  transform: `translate3d(0, ${(entryY + floatY).toFixed(2)}px, 0) scale(${entryScale.toFixed(4)}) rotate(${layout.rot}deg)`,
                  boxShadow:
                    layout.z >= 5
                      ? "inset 0 1px 0 rgba(255,255,255,0.96), 0 18px 44px rgba(4, 10, 32, 0.44), 0 38px 84px rgba(3, 8, 28, 0.56)"
                      : "inset 0 1px 0 rgba(255,255,255,0.95), 0 12px 30px rgba(4, 10, 32, 0.36), 0 28px 64px rgba(3, 8, 28, 0.44)",
                }}
              >
                {/* Provider top color stripe */}
                <div style={{ height: 6, display: "flex", width: "100%" }}>
                  {acc.stripes.map((s) => (
                    <i key={s} style={{ flex: 1, background: s }} />
                  ))}
                </div>

                <div
                  style={{
                    ...row,
                    gap: 15,
                    padding: "22px 26px 14px",
                  }}
                >
                  <IconTile id={acc.id} size={54} />
                  <span
                    style={{
                      fontSize: 34,
                      fontWeight: 720,
                      letterSpacing: "-0.044em",
                      color: color.ink,
                    }}
                  >
                    {acc.name}
                  </span>
                  <Pill tone={acc.tone} size={21} style={{ marginLeft: "auto" }}>
                    {acc.label}
                  </Pill>
                </div>

                <div
                  style={{
                    margin: "4px 24px 22px",
                    padding: "16px 20px",
                    borderRadius: 13,
                    background: color.subtle,
                    border: `1.5px solid ${color.lineSoft}`,
                    flex: 1,
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                  }}
                >
                  <span
                    style={{
                      fontSize: 30,
                      fontWeight: 650,
                      letterSpacing: "-0.032em",
                      color: color.navy,
                      whiteSpace: "nowrap",
                    }}
                  >
                    {acc.account}
                  </span>
                  <span
                    style={{
                      width: 10,
                      height: 10,
                      borderRadius: "50%",
                      background: color.ok,
                      boxShadow: "0 0 8px rgba(10, 124, 77, 0.45)",
                      flexShrink: 0,
                    }}
                  />
                </div>

                <LightSweep
                  frame={f}
                  start={start + 9}
                  duration={24}
                  color="#b8c9ff"
                  opacity={0.34}
                />
              </div>
            );
          })}

        {/* Sleek Frosted AI Harness Dock along the bottom */}
        {inSplit && dockP > 0.005 && (
          <div
            style={{
              position: "absolute",
              left: 0,
              top: 842,
              width: 1920,
              display: "flex",
              justifyContent: "center",
              zIndex: 12,
              opacity: clamp(dockP * 1.4),
              transform: `translate3d(0, ${(30 * (1 - dockP)).toFixed(2)}px, 0) scale(${(0.95 + 0.05 * dockP).toFixed(4)})`,
            }}
          >
            <div
              style={{
                ...glassDarkCard,
                position: "relative",
                overflow: "hidden",
                height: 104,
                borderRadius: 26,
                padding: "0 28px",
                ...row,
                gap: 18,
                borderColor: "rgba(136, 166, 255, 0.36)",
              }}
            >
              <div
                style={{
                  ...row,
                  gap: 10,
                  paddingRight: 10,
                  borderRight: "1.5px solid rgba(186, 204, 255, 0.22)",
                }}
              >
                <span
                  style={{
                    width: 9,
                    height: 9,
                    borderRadius: "50%",
                    background: "#6a93ff",
                    boxShadow: "0 0 10px rgba(106, 147, 255, 0.85)",
                  }}
                />
                <span
                  style={{
                    fontSize: 20,
                    fontWeight: 720,
                    letterSpacing: "0.06em",
                    textTransform: "uppercase",
                    color: "#a7beff",
                    whiteSpace: "nowrap",
                  }}
                >
                  Your AIs
                </span>
              </div>

              <div style={{ ...row, gap: 12 }}>
                {harnesses.map(([id, name], idx) => {
                  const chipP = easeOutExpo(
                    portion(f, cue.hookChips[4] + 6 + idx * 3, cue.hookChips[5] + 18 + idx * 3),
                  );
                  return (
                    <div
                      key={id}
                      style={{
                        ...row,
                        gap: 10,
                        padding: "9px 16px 9px 10px",
                        borderRadius: 15,
                        background: "rgba(255, 255, 255, 0.08)",
                        border: "1.5px solid rgba(202, 218, 255, 0.22)",
                        boxShadow: "inset 0 1px 0 rgba(255, 255, 255, 0.18)",
                        transform: `translate3d(0, ${(10 * (1 - chipP)).toFixed(2)}px, 0)`,
                        opacity: clamp(chipP * 1.4),
                      }}
                    >
                      <span
                        style={{
                          width: 38,
                          height: 38,
                          borderRadius: 10,
                          background: color.white,
                          display: "grid",
                          placeItems: "center",
                          flexShrink: 0,
                          boxShadow: "0 3px 10px rgba(4, 10, 32, 0.32)",
                        }}
                      >
                        <Mark id={id} size={25} />
                      </span>
                      <span
                        style={{
                          fontSize: 23,
                          fontWeight: 660,
                          letterSpacing: "-0.03em",
                          color: color.white,
                          whiteSpace: "nowrap",
                        }}
                      >
                        {name}
                      </span>
                    </div>
                  );
                })}
              </div>

              <LightSweep
                frame={f}
                start={142}
                duration={24}
                color="#c9daff"
                opacity={0.38}
              />
            </div>
          </div>
        )}
      </CameraRig>

      <TransitionFlash
        frame={f}
        at={cue.hookLine}
        duration={7}
        color="#c8d9ff"
        maxOpacity={0.22}
        mode="bloom"
      />
      <TransitionFlash
        frame={f}
        at={cue.lifeSplit}
        duration={6}
        color="#9db8ff"
        maxOpacity={0.18}
        mode="bloom"
      />
    </AbsoluteFill>
  );
}

export function Frustration() {
  const f = useCurrentFrame() + scene.frustration;

  // --- Sub-phase 4: Dead-Black Breath (330..339f) & Cobalt Horizon Intake (339..348f) ---
  if (f >= cue.silence) {
    const rawIntake =
      f >= cue.intake ? portion(f, cue.intake, scene.drop) : 0;
    const accel = rawIntake * rawIntake * 0.55 + rawIntake * 0.45;
    return (
      <AbsoluteFill
        style={{
          background: "#040714",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          overflow: "hidden",
        }}
      >
        {rawIntake > 0 && (
          <>
            {/* Expanding electric cobalt atmospheric bloom */}
            <div
              style={{
                position: "absolute",
                width: 960,
                height: 960,
                borderRadius: "50%",
                background:
                  "radial-gradient(circle, rgba(96, 146, 255, 0.85) 0%, rgba(20, 59, 240, 0.52) 34%, rgba(20, 59, 240, 0.14) 58%, rgba(4, 7, 20, 0) 76%)",
                opacity: clamp(0.2 + 0.85 * accel),
                transform: `scale(${(0.16 + 1.85 * accel).toFixed(4)})`,
              }}
            />
            {/* Secondary horizontal anamorphic cobalt horizon wash */}
            <div
              style={{
                position: "absolute",
                width: 1920,
                height: 120 * (0.35 + 0.9 * accel),
                background:
                  "radial-gradient(ellipse 68% 50% at 50% 50%, rgba(128, 168, 255, 0.72) 0%, rgba(20, 59, 240, 0.25) 48%, rgba(20, 59, 240, 0) 80%)",
                opacity: clamp(0.3 + 0.7 * accel),
                transform: `scaleX(${(0.12 + 1.25 * accel).toFixed(4)})`,
              }}
            />
            {/* Razor electric horizon lens flare beam */}
            <div
              style={{
                position: "absolute",
                width: 1840,
                height: 4 + 10 * accel,
                borderRadius: 999,
                background:
                  "linear-gradient(90deg, rgba(20,59,240,0) 0%, rgba(76,125,255,0.85) 26%, #ffffff 50%, rgba(76,125,255,0.85) 74%, rgba(20,59,240,0) 100%)",
                boxShadow: `0 0 ${26 + 44 * accel}px ${6 + 14 * accel}px rgba(59, 108, 255, 0.92)`,
                opacity: clamp(0.45 + 0.55 * rawIntake),
                transform: `scaleX(${(0.08 + 1.18 * accel).toFixed(4)})`,
              }}
            />
            {/* Specular white-cobalt core ignition */}
            <div
              style={{
                position: "absolute",
                width: 340,
                height: 46,
                borderRadius: "50%",
                background:
                  "radial-gradient(ellipse at center, #ffffff 0%, rgba(186, 212, 255, 0.85) 38%, rgba(20, 59, 240, 0) 75%)",
                opacity: clamp(0.35 + 0.65 * accel),
                transform: `scale(${(0.35 + 1.65 * accel).toFixed(4)})`,
              }}
            />
          </>
        )}
      </AbsoluteFill>
    );
  }

  // --- Sub-phase 3: Polarity Slam 2 — "One Outlook." on Crisp Light (290..330f) ---
  if (f >= cue.oneOutlook) {
    const age = f - cue.oneOutlook;
    const cam = camLerp(
      f,
      [
        { frame: cue.oneOutlook, x: 960, y: 540, zoom: 1.0 },
        {
          frame: cue.silence - 1,
          x: 960,
          y: 540,
          zoom: 1.06,
          ease: easeOutQuart,
        },
      ],
      easeOutQuart,
    );
    const tilePop = easeOutExpo(portion(age, -1, 11));

    return (
      <AbsoluteFill>
        <AmbientStage variant="light" frame={f} offset={scene.frustration} />
        <CameraRig {...cam} drift={0.25} frame={f}>
          <PulseRing
            frame={f}
            start={cue.oneOutlook}
            x={960}
            y={540}
            size={540}
            color="rgba(185, 28, 28, 0.34)"
            duration={20}
            strokeWidth={3.2}
          />
          <div
            style={{
              position: "absolute",
              inset: 0,
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              justifyContent: "center",
              gap: 30,
            }}
          >
            <div
              style={{
                ...row,
                gap: 18,
                transform: `scale(${(0.88 + 0.12 * tilePop).toFixed(4)})`,
              }}
            >
              <div
                style={{
                  position: "relative",
                  overflow: "hidden",
                  width: 92,
                  height: 92,
                  borderRadius: 24,
                  background: "linear-gradient(180deg, #ffffff 0%, #f6f8fe 100%)",
                  border: `2px solid ${color.line}`,
                  boxShadow:
                    "inset 0 1px 0 #ffffff, 0 14px 36px rgba(12, 23, 68, 0.14)",
                  display: "grid",
                  placeItems: "center",
                }}
              >
                <Mark id="outlook" size={54} />
                <LightSweep
                  frame={f}
                  start={cue.oneOutlook + 2}
                  duration={18}
                  color="#9eb6ff"
                  opacity={0.42}
                />
              </div>

              <Pill
                tone="danger"
                surface="light"
                size={27}
                style={{
                  padding: "12px 24px",
                  boxShadow: "0 10px 26px rgba(185, 28, 28, 0.14)",
                }}
              >
                <StrokeIcon
                  name="alert"
                  size={24}
                  ink={color.danger}
                  progress={portion(age, 0, 12)}
                  strokeWidth={2.3}
                />
                1 / 1 limit
              </Pill>
            </div>

            <MaskReveal
              frame={f}
              start={cue.oneOutlook - 1}
              duration={13}
              yOffset="112%"
            >
              <span
                style={{
                  ...display,
                  fontSize: 150,
                  fontWeight: 760,
                  letterSpacing: "-0.058em",
                  color: color.deepNavy,
                }}
              >
                One Outlook<span style={{ color: color.danger }}>.</span>
              </span>
            </MaskReveal>
          </div>
        </CameraRig>

        <TransitionFlash
          frame={f}
          at={cue.oneOutlook}
          duration={5}
          color="#091130"
          maxOpacity={0.24}
          mode="shutter"
        />
      </AbsoluteFill>
    );
  }

  // --- Sub-phase 2: Polarity Slam 1 — "One GitHub." on Deep Navy (247..290f) ---
  if (f >= cue.oneGithub) {
    const age = f - cue.oneGithub;
    const cam = camLerp(
      f,
      [
        { frame: cue.oneGithub, x: 960, y: 540, zoom: 1.0 },
        {
          frame: cue.oneOutlook - 1,
          x: 960,
          y: 540,
          zoom: 1.06,
          ease: easeOutQuart,
        },
      ],
      easeOutQuart,
    );
    const tilePop = easeOutExpo(portion(age, -1, 11));

    return (
      <AbsoluteFill>
        <AmbientStage variant="navy" frame={f} offset={scene.frustration} />
        <CameraRig {...cam} drift={0.25} frame={f}>
          <PulseRing
            frame={f}
            start={cue.oneGithub}
            x={960}
            y={540}
            size={540}
            color="rgba(248, 113, 113, 0.45)"
            duration={20}
            strokeWidth={3.2}
          />
          <div
            style={{
              position: "absolute",
              inset: 0,
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              justifyContent: "center",
              gap: 30,
            }}
          >
            <div
              style={{
                ...row,
                gap: 18,
                transform: `scale(${(0.88 + 0.12 * tilePop).toFixed(4)})`,
              }}
            >
              <div
                style={{
                  position: "relative",
                  overflow: "hidden",
                  width: 92,
                  height: 92,
                  borderRadius: 24,
                  background: "linear-gradient(180deg, #ffffff 0%, #eef3ff 100%)",
                  border: "2px solid rgba(255, 255, 255, 0.92)",
                  boxShadow:
                    "0 0 0 8px rgba(108, 149, 255, 0.15), 0 18px 42px rgba(3, 8, 28, 0.56)",
                  display: "grid",
                  placeItems: "center",
                }}
              >
                <Mark id="github" size={54} />
                <LightSweep
                  frame={f}
                  start={cue.oneGithub + 2}
                  duration={18}
                  color="#c4d6ff"
                  opacity={0.44}
                />
              </div>

              <Pill
                tone="danger"
                surface="dark"
                size={27}
                style={{
                  padding: "12px 24px",
                  background: "rgba(239, 68, 68, 0.28)",
                  borderColor: "#ff7b86",
                  color: "#ffb4bc",
                  boxShadow:
                    "inset 0 1px 0 rgba(255, 220, 224, 0.28), 0 0 28px rgba(239, 68, 68, 0.38)",
                }}
              >
                <StrokeIcon
                  name="alert"
                  size={24}
                  ink="#ff9aa2"
                  progress={portion(age, 0, 12)}
                  strokeWidth={2.4}
                />
                1 / 1 limit
              </Pill>
            </div>

            <MaskReveal
              frame={f}
              start={cue.oneGithub - 1}
              duration={13}
              yOffset="112%"
            >
              <span
                style={{
                  ...display,
                  fontSize: 150,
                  fontWeight: 760,
                  letterSpacing: "-0.058em",
                  color: color.white,
                  textShadow: "0 14px 40px rgba(4, 10, 32, 0.45)",
                }}
              >
                One GitHub<span style={{ color: "#f87171" }}>.</span>
              </span>
            </MaskReveal>
          </div>
        </CameraRig>

        <TransitionFlash
          frame={f}
          at={cue.oneGithub}
          duration={5}
          color="#ffffff"
          maxOpacity={0.28}
          mode="shutter"
        />
      </AbsoluteFill>
    );
  }

  // --- Sub-phase 1: Light Track A Settings Card -> 1.95x Optical Macro + Error Recoil (174..247f) ---
  const age = f - cue.addGmail;
  const clicked = age >= 0;

  // Visceral 2-3 frame damped camera recoil shake + subtle rotate jitter on click
  const shakeX =
    clicked && age < 18
      ? 9.2 * Math.sin(age * 1.9) * Math.exp(-age / 3.8)
      : 0;
  const shakeY =
    clicked && age < 18
      ? -5.2 * Math.cos(age * 2.15) * Math.exp(-age / 3.4)
      : 0;
  const shakeRot =
    clicked && age < 16
      ? 1.1 * Math.sin(age * 1.85) * Math.exp(-age / 3.5)
      : 0;
  const zoomRecoil =
    clicked && age < 12
      ? -0.055 * Math.sin(Math.PI * portion(age, 0, 10)) * Math.exp(-age / 5)
      : 0;

  const baseCam = camLerp(
    f,
    [
      { frame: cue.macroSettings, x: 960, y: 500, zoom: 1.06, rotate: 0 },
      {
        frame: cue.addGmail - 1,
        x: 758,
        y: 472,
        zoom: 1.95,
        rotate: -0.35,
        ease: easeInOutQuart,
      },
      {
        frame: cue.oneGithub - 1,
        x: 758,
        y: 476,
        zoom: 1.96,
        rotate: 0.08,
        ease: easeOutQuart,
      },
    ],
    easeInOutQuart,
  );

  const press =
    clicked && age < 11 ? 0.032 * Math.sin((Math.PI * age) / 11) : 0;
  const bannerPop = pop(age, true);
  const crimsonVignette = clicked
    ? 0.14 + 0.24 * Math.exp(-age / 5.5) * clamp(age / 2 + 0.4)
    : 0;
  const pointerOpacity = 1 - portion(f, cue.addGmail + 6, cue.addGmail + 14);

  const pointer = followPointer(f, [
    [cue.macroSettings, 1140, 700],
    [cue.addGmail - 2, 408, 477],
    [cue.addGmail + 24, 408, 477],
  ]);

  return (
    <AbsoluteFill>
      <AmbientStage variant="light" frame={f} offset={scene.frustration} />

      <CameraRig
        focusX={baseCam.focusX + shakeX}
        focusY={baseCam.focusY + shakeY}
        zoom={baseCam.zoom + zoomRecoil}
        rotate={baseCam.rotate + shakeRot}
        drift={clicked ? 0.15 : 0.25}
        frame={f}
      >
        {/* Clean Light Track A AI-Connector Settings Card */}
        <div
          style={{
            ...pos(310, 148),
            width: 1300,
            height: 750,
            ...trackACard,
            borderRadius: 22,
            overflow: "hidden",
            borderColor: clicked ? "#e7b5b5" : color.line,
          }}
        >
          <div className="window-bar">
            <Dots light />
            <span>AI Connector · Integrations</span>
            <span className="window-grip" />
          </div>

          <div style={{ padding: "36px 52px 44px" }}>
            <div
              style={{
                ...row,
                justifyContent: "space-between",
                marginBottom: 22,
              }}
            >
              <div
                style={{
                  ...display,
                  fontSize: 38,
                  fontWeight: 730,
                  letterSpacing: "-0.045em",
                  color: color.ink,
                }}
              >
                Connected accounts
              </div>
              <Pill tone="muted" size={19}>
                1 / 1 connected
              </Pill>
            </div>

            {/* Existing Connected Gmail */}
            <div
              style={{
                ...row,
                gap: 20,
                padding: "20px 26px",
                borderRadius: 16,
                background: color.subtle,
                border: `1.5px solid ${color.lineSoft}`,
              }}
            >
              <IconTile id="gmail" size={58} />
              <div style={{ flex: 1 }}>
                <div
                  style={{
                    fontSize: 30,
                    fontWeight: 710,
                    letterSpacing: "-0.04em",
                    color: color.ink,
                  }}
                >
                  Gmail
                </div>
                <div
                  style={{
                    fontSize: 24,
                    fontWeight: 540,
                    color: color.muted,
                    marginTop: 2,
                  }}
                >
                  alex@acme.co
                </div>
              </div>
              <Pill tone="ok" size={20}>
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
            </div>

            {/* Unmistakable + Add Gmail account Button */}
            <div style={{ marginTop: 24 }}>
              <div
                style={{
                  position: "relative",
                  overflow: "hidden",
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 13,
                  height: 76,
                  padding: "0 30px",
                  borderRadius: 15,
                  border: `2px solid ${clicked ? "#ef4444" : color.cobalt}`,
                  background: clicked
                    ? "#fef2f2"
                    : "linear-gradient(180deg, #ffffff 0%, #f1f5ff 100%)",
                  boxShadow: clicked
                    ? "0 0 0 5px rgba(239, 68, 68, 0.14), 0 8px 20px rgba(185, 28, 28, 0.14)"
                    : "0 6px 18px rgba(20, 59, 240, 0.14)",
                  fontSize: 28,
                  fontWeight: 690,
                  letterSpacing: "-0.032em",
                  color: clicked ? color.danger : color.navy,
                  transform: `scale(${(1 - press).toFixed(4)})`,
                }}
              >
                <span
                  style={{
                    width: 30,
                    height: 30,
                    borderRadius: 9,
                    background: clicked ? "#fee2e2" : color.peri,
                    color: clicked ? color.danger : color.cobalt,
                    display: "grid",
                    placeItems: "center",
                    fontSize: 24,
                    fontWeight: 700,
                    lineHeight: 1,
                  }}
                >
                  +
                </span>
                Add Gmail account
                <LightSweep
                  frame={f}
                  start={cue.macroSettings + 14}
                  duration={18}
                  color="#b8c9ff"
                  opacity={0.42}
                />
              </div>
            </div>

            {/* Razor-sharp Track A Crimson Error Toast + Giant Unmistakable Copy */}
            {clicked && (
              <div
                style={{
                  position: "relative",
                  overflow: "hidden",
                  marginTop: 24,
                  width: 790,
                  padding: "20px 26px 22px",
                  borderRadius: 18,
                  border: "2px solid #f87171",
                  borderLeftWidth: 7,
                  borderLeftColor: color.danger,
                  background:
                    "linear-gradient(180deg, #fff5f5 0%, #fef2f2 100%)",
                  boxShadow:
                    "inset 0 1px 0 rgba(255,255,255,0.9), 0 14px 36px rgba(185, 28, 28, 0.16)",
                  opacity: clamp(bannerPop * 1.5),
                  transform: `translate3d(0, ${(12 * (1 - bannerPop)).toFixed(2)}px, 0) scale(${(0.97 + 0.03 * bannerPop).toFixed(4)})`,
                }}
              >
                <div style={{ ...row, gap: 10, marginBottom: 6 }}>
                  <StrokeIcon
                    name="alert"
                    size={26}
                    ink={color.danger}
                    progress={portion(age, 0, 11)}
                    strokeWidth={2.5}
                  />
                  <span
                    style={{
                      fontSize: 16,
                      fontWeight: 760,
                      letterSpacing: "0.08em",
                      textTransform: "uppercase",
                      color: color.danger,
                    }}
                  >
                    Account limit reached
                  </span>
                </div>

                <MaskReveal
                  frame={f}
                  start={cue.addGmail}
                  duration={11}
                  yOffset="112%"
                >
                  <span
                    style={{
                      ...display,
                      fontSize: 44,
                      fontWeight: 760,
                      letterSpacing: "-0.046em",
                      color: "#991b1b",
                    }}
                  >
                    Only 1 Gmail supported.
                  </span>
                </MaskReveal>

                <LightSweep
                  frame={f}
                  start={cue.addGmail + 3}
                  duration={20}
                  color="#fecaca"
                  opacity={0.48}
                />
              </div>
            )}
          </div>
        </div>

        {/* Crimson Error PulseRing right at the click point */}
        <PulseRing
          frame={f}
          start={cue.addGmail}
          x={408}
          y={477}
          size={230}
          color={color.danger}
          duration={22}
          strokeWidth={4}
        />

        {pointerOpacity > 0.01 && (
          <div style={{ opacity: pointerOpacity }}>
            <Pointer
              {...pointer}
              age={age}
              scale={0.78}
              ringColor={color.danger}
            />
          </div>
        )}
      </CameraRig>

      {/* Subtle crimson vignette edge flash on error recoil */}
      {crimsonVignette > 0.005 && (
        <AbsoluteFill
          style={{
            background:
              "radial-gradient(ellipse 76% 72% at 50% 50%, rgba(185, 28, 28, 0) 56%, rgba(185, 28, 28, 0.55) 100%)",
            opacity: crimsonVignette,
            pointerEvents: "none",
          }}
        />
      )}
    </AbsoluteFill>
  );
}
