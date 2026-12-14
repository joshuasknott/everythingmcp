import { AbsoluteFill, useCurrentFrame } from "remotion";
import { proofAnswers, proofPrompt, proofSources } from "../catalog";
import {
  clamp,
  color,
  display,
  Mark,
  Pill,
  pop,
  portion,
  row,
  whiteMark,
} from "../design";
import {
  AmbientStage,
  CameraRig,
  camLerp,
  easeInOutCubic,
  easeInOutQuart,
  easeOutExpo,
  easeOutQuart,
  LightSweep,
  MaskReveal,
  PulseRing,
  StrokeIcon,
  TransitionFlash,
} from "../motion";
import { Dots, glassDarkCard, IconTile } from "../Studio";
import { cue, scene } from "../timeline";

function TypedPrompt({ frame }: { frame: number }) {
  const units = Array.from(proofPrompt, (c) =>
    c === "," ? 2.4 : c === " " ? 1.1 : 0.95,
  );
  const total = units.reduce((a, b) => a + b, 0);
  const progress = portion(frame, cue.prompt, cue.promptEnd);
  const elapsed = progress * total;

  let cost = 0;
  let count = 0;
  for (const unit of units) {
    if (cost + unit > elapsed + 0.00001) break;
    cost += unit;
    count++;
  }

  const showCaret = frame >= cue.prompt - 8 && frame < cue.promptSend + 2;
  const caretBlink =
    frame < cue.prompt || frame > cue.promptEnd
      ? 0.45 + 0.55 * Math.sin(frame * 0.28)
      : 1;

  return (
    <span style={{ position: "relative", whiteSpace: "pre-wrap" }}>
      <span>{proofPrompt.slice(0, count)}</span>
      {showCaret && (
        <i
          style={{
            display: "inline-block",
            width: 3.5,
            height: "1.02em",
            marginLeft: 3,
            verticalAlign: "-0.14em",
            borderRadius: 2,
            background: "#7aa2ff",
            boxShadow: "0 0 12px rgba(96, 146, 255, 0.95)",
            opacity: caretBlink,
          }}
        />
      )}
      <span style={{ visibility: "hidden" }}>{proofPrompt.slice(count)}</span>
    </span>
  );
}

type AnswerToken = { text: string; bold: boolean };

function tokenizeAnswer(ans: (typeof proofAnswers)[number]): AnswerToken[] {
  const out: AnswerToken[] = [];
  const pushPart = (str: string, bold: boolean) => {
    const words = str.trim().split(/\s+/).filter(Boolean);
    for (const w of words) {
      out.push({ text: w, bold });
    }
  };
  pushPart(ans.before, false);
  pushPart(ans.focus, true);
  pushPart(ans.after, false);
  return out;
}

const tokenizedAnswers = proofAnswers.map(tokenizeAnswer);

export function Assistant() {
  const f = useCurrentFrame() + scene.proof;

  // Optical camera: tight 1.30x prompt framing -> smooth pull-back to 1.00x workspace
  const cam = camLerp(
    f,
    [
      { frame: scene.proof, x: 960, y: 312, zoom: 1.36, rotate: 0 },
      {
        frame: scene.proof + 18,
        x: 960,
        y: 322,
        zoom: 1.3,
        rotate: 0,
        ease: easeOutQuart,
      },
      {
        frame: cue.promptSend,
        x: 960,
        y: 326,
        zoom: 1.31,
        rotate: 0,
        ease: easeInOutCubic,
      },
      {
        frame: 720,
        x: 960,
        y: 540,
        zoom: 1.0,
        rotate: 0,
        ease: easeInOutQuart,
      },
      { frame: scene.trust, x: 960, y: 540, zoom: 1.0, rotate: 0 },
    ],
    easeInOutCubic,
  );

  const sent = f >= cue.promptSend;
  const sendAge = f - cue.promptSend;
  const sendFlash =
    sent && sendAge < 16 ? Math.pow(1 - portion(sendAge, 0, 16), 1.6) : 0;
  const sendPress =
    sent && sendAge < 10 ? 0.08 * Math.sin((Math.PI * sendAge) / 10) : 0;

  const activeSourceCount = cue.sources.filter((t) => f >= t).length;
  const citedCount = cue.replyEnd.filter((end) => f >= end - 11).length;
  const locked = f >= cue.privateBadge;
  const lockAge = f - cue.privateBadge;
  const lockRecoil =
    locked && lockAge < 12
      ? 0.032 * Math.sin((Math.PI * lockAge) / 12) * Math.exp(-lockAge / 6)
      : 0;

  const waiting = f >= cue.promptSend && f < cue.reply[0];
  const waitFade =
    easeOutQuart(portion(f, cue.promptSend + 6, cue.sources[0] + 6)) *
    (1 - portion(f, cue.reply[0] - 6, cue.reply[0]));

  const verifiedP = easeOutQuart(portion(f, 920, 936));
  const captionP = easeOutExpo(portion(f, cue.caption, cue.caption + 16));

  return (
    <AbsoluteFill>
      <AmbientStage variant="navy" frame={f} offset={scene.proof} />

      <CameraRig {...cam} drift={0.45} frame={f}>
        {/* Main Codex × everythingmcp Workspace Window */}
        <div
          style={{
            ...glassDarkCard,
            position: "absolute",
            left: 210,
            top: 52,
            width: 1500,
            height: 794,
            borderRadius: 24,
            overflow: "hidden",
            display: "flex",
            flexDirection: "column",
          }}
        >
          {/* Sleek Dark Window Bar */}
          <div
            className="window-bar-dark"
            style={{ height: 64, padding: "0 34px", flexShrink: 0 }}
          >
            <div style={{ ...row, gap: 22 }}>
              <Dots />
              <span
                style={{
                  width: 1.5,
                  height: 22,
                  background: "rgba(197, 206, 233, 0.22)",
                }}
              />
              <span
                style={{
                  ...row,
                  gap: 12,
                  fontSize: 28,
                  fontWeight: 710,
                  color: color.white,
                  letterSpacing: "-0.036em",
                }}
              >
                <Mark id="codex" size={30} style={whiteMark} />
                Codex
              </span>
            </div>

            {/* Glowing everythingmcp connected badge */}
            <div
              style={{
                ...row,
                gap: 12,
                padding: "7px 16px 7px 14px",
                borderRadius: 999,
                background: "rgba(20, 59, 240, 0.26)",
                border: "1.5px solid rgba(118, 158, 255, 0.52)",
                boxShadow:
                  "inset 0 1px 0 rgba(218, 232, 255, 0.24), 0 0 22px rgba(20, 59, 240, 0.34)",
              }}
            >
              <Mark id="brand" size={21} style={whiteMark} />
              <span
                style={{
                  fontSize: 21,
                  fontWeight: 690,
                  letterSpacing: "-0.03em",
                  color: color.white,
                }}
              >
                everythingmcp
              </span>
              <span
                style={{
                  width: 1.5,
                  height: 16,
                  background: "rgba(186, 206, 255, 0.28)",
                }}
              />
              <span
                style={{
                  ...row,
                  gap: 7,
                  fontSize: 18,
                  fontWeight: 670,
                  color: "#86efac",
                }}
              >
                <span
                  style={{
                    width: 8,
                    height: 8,
                    borderRadius: "50%",
                    background: "#34d399",
                    boxShadow: "0 0 8px rgba(52, 211, 153, 0.9)",
                  }}
                />
                Connected
              </span>
            </div>
          </div>

          {/* Workspace Interior */}
          <div
            style={{
              padding: "22px 36px 26px",
              flex: 1,
              display: "flex",
              flexDirection: "column",
              gap: 20,
            }}
          >
            {/* Prompt Input Bar */}
            <div
              style={{
                position: "relative",
                overflow: "hidden",
                height: 108,
                borderRadius: 18,
                padding: "0 20px 0 28px",
                ...row,
                gap: 22,
                background:
                  "linear-gradient(180deg, rgba(28, 46, 112, 0.92) 0%, rgba(18, 31, 78, 0.96) 100%)",
                border: `1.5px solid ${
                  sendFlash > 0.1
                    ? "rgba(148, 184, 255, 0.95)"
                    : "rgba(116, 148, 242, 0.45)"
                }`,
                boxShadow:
                  sendFlash > 0.1
                    ? `inset 0 1px 0 rgba(255,255,255,0.34), 0 0 ${32 * sendFlash}px rgba(68, 118, 255, 0.65)`
                    : "inset 0 1px 0 rgba(220, 232, 255, 0.24), 0 10px 26px rgba(3, 8, 28, 0.36)",
                flexShrink: 0,
              }}
            >
              <div style={{ flex: 1, minWidth: 0 }}>
                <div
                  style={{
                    fontSize: 14,
                    fontWeight: 740,
                    letterSpacing: "0.09em",
                    textTransform: "uppercase",
                    color: "#90adff",
                    marginBottom: 5,
                  }}
                >
                  Prompt
                </div>
                <div
                  style={{
                    fontSize: 33,
                    fontWeight: 560,
                    letterSpacing: "-0.036em",
                    lineHeight: 1.18,
                    color: color.white,
                    whiteSpace: "nowrap",
                  }}
                >
                  <TypedPrompt frame={f} />
                </div>
              </div>

              {/* Send Button */}
              <div
                style={{
                  width: 62,
                  height: 62,
                  borderRadius: 15,
                  background: sent
                    ? "linear-gradient(180deg, #3b6dff 0%, #143bf0 100%)"
                    : "linear-gradient(180deg, rgba(64, 104, 244, 0.52) 0%, rgba(20, 59, 240, 0.44) 100%)",
                  border: `1.5px solid ${sent ? "#a9c5ff" : "rgba(140, 170, 255, 0.44)"}`,
                  boxShadow: sent
                    ? `inset 0 1px 0 rgba(255,255,255,0.45), 0 0 ${28 + 18 * sendFlash}px rgba(59, 109, 255, 0.85)`
                    : "inset 0 1px 0 rgba(255,255,255,0.22)",
                  display: "grid",
                  placeItems: "center",
                  flexShrink: 0,
                  transform: `scale(${(1 - sendPress).toFixed(4)})`,
                }}
              >
                <StrokeIcon
                  name="send"
                  size={27}
                  ink="#ffffff"
                  progress={1}
                  strokeWidth={2.2}
                />
              </div>

              <LightSweep
                frame={f}
                start={cue.promptSend}
                duration={22}
                color="#cfe0ff"
                opacity={0.48}
              />
            </div>

            {/* Two-Column Workspace: Left Rail (Sources + Firewall) & Right Pane (Answer Stream) */}
            <div
              style={{
                flex: 1,
                display: "grid",
                gridTemplateColumns: "516px 1fr",
                gap: 26,
                minHeight: 0,
              }}
            >
              {/* Left Rail */}
              <div
                style={{
                  display: "flex",
                  flexDirection: "column",
                }}
              >
                <div
                  style={{
                    ...row,
                    justifyContent: "space-between",
                    height: 28,
                    marginBottom: 12,
                  }}
                >
                  <span
                    style={{
                      fontSize: 16,
                      fontWeight: 740,
                      letterSpacing: "0.08em",
                      textTransform: "uppercase",
                      color: "#90adff",
                    }}
                  >
                    Shared Sources
                  </span>
                  <Pill
                    surface="dark"
                    tone={activeSourceCount > 0 ? "ok" : "muted"}
                    size={16}
                  >
                    {activeSourceCount} / 3 active
                  </Pill>
                </div>

                {/* 3 Permitted Sources (2 Gmails + Studio GitHub) */}
                <div
                  style={{
                    display: "flex",
                    flexDirection: "column",
                    gap: 11,
                  }}
                >
                  {proofSources.map((s, i) => {
                    const start = cue.sources[i];
                    const active = f >= start;
                    const litP = easeOutQuart(portion(f, start, start + 12));
                    const checkP = portion(f, start, start + 13);

                    return (
                      <div
                        key={`${s.id}-${s.account}`}
                        style={{
                          position: "relative",
                          overflow: "hidden",
                          height: 98,
                          padding: "0 18px",
                          borderRadius: 16,
                          ...row,
                          gap: 14,
                          background: active
                            ? "linear-gradient(180deg, rgba(31, 51, 122, 0.92) 0%, rgba(22, 36, 90, 0.95) 100%)"
                            : "rgba(15, 25, 64, 0.72)",
                          border: `1.5px solid ${
                            active
                              ? "rgba(116, 156, 255, 0.64)"
                              : "rgba(104, 130, 206, 0.22)"
                          }`,
                          boxShadow: active
                            ? "inset 0 1px 0 rgba(214, 228, 255, 0.26), 0 8px 22px rgba(4, 10, 32, 0.34)"
                            : "none",
                          opacity: 0.45 + 0.55 * litP,
                          transform: `translate3d(${(8 * (1 - litP)).toFixed(2)}px, 0, 0)`,
                        }}
                      >
                        <IconTile id={s.id} size={46} />
                        <div style={{ flex: 1, minWidth: 0 }}>
                          <div style={{ ...row, gap: 9 }}>
                            <span
                              style={{
                                fontSize: 23,
                                fontWeight: 710,
                                letterSpacing: "-0.032em",
                                color: color.white,
                              }}
                            >
                              {s.name}
                            </span>
                            <Pill surface="dark" tone={s.tone} size={16}>
                              {s.label}
                            </Pill>
                          </div>
                          <div
                            style={{
                              marginTop: 4,
                              fontSize: 20,
                              fontWeight: 550,
                              letterSpacing: "-0.02em",
                              color: "#cddbff",
                              whiteSpace: "nowrap",
                              overflow: "hidden",
                              textOverflow: "ellipsis",
                            }}
                          >
                            {s.account}
                          </div>
                        </div>

                        {/* Animated Emerald Check Badge */}
                        <div
                          style={{
                            width: 34,
                            height: 34,
                            borderRadius: "50%",
                            background: active
                              ? "rgba(16, 185, 129, 0.22)"
                              : "rgba(148, 163, 184, 0.12)",
                            border: `1.5px solid ${
                              active
                                ? "rgba(52, 211, 153, 0.65)"
                                : "rgba(148, 163, 184, 0.22)"
                            }`,
                            boxShadow: active
                              ? "0 0 14px rgba(52, 211, 153, 0.38)"
                              : undefined,
                            display: "grid",
                            placeItems: "center",
                            flexShrink: 0,
                          }}
                        >
                          <StrokeIcon
                            name="check"
                            size={19}
                            ink="#34d399"
                            progress={checkP}
                            strokeWidth={2.8}
                          />
                        </div>

                        <LightSweep
                          frame={f}
                          start={start}
                          duration={20}
                          color="#bfd4ff"
                          opacity={0.44}
                        />
                      </div>
                    );
                  })}
                </div>

                {/* Crisp Dashed Firewall Divider */}
                <div
                  style={{
                    ...row,
                    gap: 10,
                    margin: "14px 0 12px",
                  }}
                >
                  <span
                    style={{
                      flex: 1,
                      borderTop: `1.5px dashed ${
                        locked
                          ? "rgba(248, 113, 113, 0.62)"
                          : "rgba(148, 163, 184, 0.28)"
                      }`,
                    }}
                  />
                  <span
                    style={{
                      fontSize: 13,
                      fontWeight: 760,
                      letterSpacing: "0.09em",
                      textTransform: "uppercase",
                      color: locked ? "#fca5a5" : "#7e90be",
                    }}
                  >
                    Firewall
                  </span>
                  <span
                    style={{
                      flex: 1,
                      borderTop: `1.5px dashed ${
                        locked
                          ? "rgba(248, 113, 113, 0.62)"
                          : "rgba(148, 163, 184, 0.28)"
                      }`,
                    }}
                  />
                </div>

                {/* Locked Personal Card with Crimson Firewall Lock Bar */}
                <div
                  style={{
                    position: "relative",
                    overflow: "hidden",
                    flex: 1,
                    minHeight: 118,
                    padding: "0 18px 0 22px",
                    borderRadius: 16,
                    ...row,
                    gap: 14,
                    background: locked
                      ? "repeating-linear-gradient(-45deg, rgba(239, 68, 68, 0.085) 0 10px, rgba(32, 16, 40, 0.92) 10px 20px)"
                      : "rgba(15, 24, 58, 0.64)",
                    border: `1.5px solid ${
                      locked
                        ? "rgba(248, 113, 113, 0.72)"
                        : "rgba(104, 130, 206, 0.22)"
                    }`,
                    boxShadow: locked
                      ? "inset 0 1px 0 rgba(254, 202, 202, 0.22), 0 0 28px rgba(239, 68, 68, 0.24)"
                      : "none",
                    opacity: locked ? 1 : 0.56,
                    transform: `scale(${(1 + lockRecoil).toFixed(4)})`,
                  }}
                >
                  {/* Solid Crimson Firewall Lock Bar along left edge */}
                  <div
                    style={{
                      position: "absolute",
                      left: 0,
                      top: 0,
                      bottom: 0,
                      width: 7,
                      background: locked
                        ? "linear-gradient(180deg, #f87171 0%, #dc2626 100%)"
                        : "rgba(148, 163, 184, 0.24)",
                      boxShadow: locked
                        ? "0 0 16px rgba(239, 68, 68, 0.85)"
                        : undefined,
                    }}
                  />

                  {/* Animated Lock Clasp Emblem */}
                  <div
                    style={{
                      width: 46,
                      height: 46,
                      borderRadius: 13,
                      background: locked
                        ? "rgba(239, 68, 68, 0.22)"
                        : "rgba(148, 163, 184, 0.14)",
                      border: `1.5px solid ${
                        locked
                          ? "rgba(248, 113, 113, 0.65)"
                          : "rgba(148, 163, 184, 0.25)"
                      }`,
                      display: "grid",
                      placeItems: "center",
                      flexShrink: 0,
                    }}
                  >
                    <StrokeIcon
                      name="lock"
                      size={25}
                      ink={locked ? "#fca5a5" : "#94a3b8"}
                      progress={locked ? portion(lockAge, 0, 14) : 0.45}
                      strokeWidth={2.4}
                    />
                  </div>

                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={{ ...row, gap: 8 }}>
                      <span
                        style={{
                          width: 24,
                          height: 24,
                          borderRadius: 6,
                          background: color.white,
                          display: "grid",
                          placeItems: "center",
                          flexShrink: 0,
                        }}
                      >
                        <Mark id="gmail" size={16} />
                      </span>
                      <span
                        style={{
                          fontSize: 22,
                          fontWeight: 700,
                          letterSpacing: "-0.03em",
                          color: color.white,
                        }}
                      >
                        Gmail
                      </span>
                      <Pill surface="dark" tone="danger" size={15}>
                        Personal
                      </Pill>
                    </div>
                    <div
                      style={{
                        marginTop: 5,
                        fontSize: 20,
                        fontWeight: 560,
                        letterSpacing: "-0.02em",
                        color: locked ? "#fecaca" : "#b8c7f0",
                        whiteSpace: "nowrap",
                      }}
                    >
                      alex@gmail.com
                    </div>
                  </div>

                  <Pill surface="dark" tone="danger" size={17}>
                    Not shared
                  </Pill>

                  <LightSweep
                    frame={f}
                    start={cue.privateBadge}
                    duration={20}
                    color="#fca5a5"
                    opacity={0.46}
                  />
                </div>
              </div>

              {/* Right Pane: Structured Answer Stream */}
              <div
                style={{
                  borderRadius: 18,
                  background:
                    "linear-gradient(180deg, rgba(14, 24, 62, 0.84) 0%, rgba(10, 17, 46, 0.90) 100%)",
                  border: "1.5px solid rgba(114, 142, 226, 0.26)",
                  boxShadow: "inset 0 1px 0 rgba(210, 224, 255, 0.14)",
                  padding: "22px 26px",
                  display: "flex",
                  flexDirection: "column",
                  position: "relative",
                }}
              >
                <div
                  style={{
                    ...row,
                    justifyContent: "space-between",
                    height: 32,
                    marginBottom: 16,
                  }}
                >
                  <div style={{ ...row, gap: 10 }}>
                    <span
                      style={{
                        width: 10,
                        height: 10,
                        borderRadius: "50%",
                        background:
                          f >= cue.reply[0] ? "#34d399" : "#6a93ff",
                        boxShadow:
                          f >= cue.reply[0]
                            ? "0 0 10px rgba(52, 211, 153, 0.85)"
                            : "0 0 10px rgba(106, 147, 255, 0.85)",
                      }}
                    />
                    <span
                      style={{
                        fontSize: 16,
                        fontWeight: 740,
                        letterSpacing: "0.08em",
                        textTransform: "uppercase",
                        color: "#90adff",
                      }}
                    >
                      Codex Response
                    </span>
                  </div>

                  {citedCount > 0 ? (
                    <Pill surface="dark" tone="ok" size={16}>
                      {citedCount} {citedCount === 1 ? "source" : "sources"}{" "}
                      cited
                    </Pill>
                  ) : sent ? (
                    <Pill surface="dark" tone="cobalt" size={16}>
                      Scanning permitted accounts…
                    </Pill>
                  ) : (
                    <Pill surface="dark" tone="muted" size={16}>
                      Ready
                    </Pill>
                  )}
                </div>

                {/* Shimmering standby bars while querying permitted sources */}
                {waiting && waitFade > 0.01 && (
                  <div
                    style={{
                      position: "absolute",
                      left: 26,
                      right: 26,
                      top: 74,
                      display: "flex",
                      flexDirection: "column",
                      gap: 14,
                      opacity: waitFade,
                    }}
                  >
                    {[0.78, 0.66, 0.72].map((w, idx) => (
                      <div
                        key={idx}
                        style={{
                          height: 108,
                          borderRadius: 15,
                          padding: "0 24px",
                          background: "rgba(24, 39, 96, 0.42)",
                          border: "1.5px solid rgba(114, 142, 226, 0.16)",
                          ...row,
                          justifyContent: "space-between",
                        }}
                      >
                        <div
                          style={{
                            width: `${Math.round(w * 64)}%`,
                            height: 20,
                            borderRadius: 10,
                            background:
                              "linear-gradient(90deg, rgba(132,164,255,0.12) 0%, rgba(132,164,255,0.28) 50%, rgba(132,164,255,0.12) 100%)",
                            opacity: 0.6 + 0.4 * Math.sin(f * 0.2 + idx * 1.3),
                          }}
                        />
                        <div
                          style={{
                            width: 148,
                            height: 36,
                            borderRadius: 999,
                            background: "rgba(132, 164, 255, 0.12)",
                          }}
                        />
                      </div>
                    ))}
                  </div>
                )}

                {/* 3 Structured Answer Rows with Word/Chunk Cascade + Glowing Source Pills */}
                <div
                  style={{
                    display: "flex",
                    flexDirection: "column",
                    gap: 14,
                    flex: 1,
                  }}
                >
                  {proofAnswers.map((ans, i) => {
                    const start = cue.reply[i];
                    const end = cue.replyEnd[i];
                    const visible = f >= start;
                    const cardP = easeOutExpo(portion(f, start, start + 12));
                    const tokens = tokenizedAnswers[i];
                    const pillAt = end - 12;
                    const pillPop = pop(f - pillAt);

                    return (
                      <div
                        key={ans.sourceLabel}
                        style={{
                          position: "relative",
                          overflow: "hidden",
                          height: 110,
                          borderRadius: 15,
                          padding: "0 22px",
                          ...row,
                          justifyContent: "space-between",
                          gap: 16,
                          background:
                            "linear-gradient(180deg, rgba(27, 45, 108, 0.68) 0%, rgba(19, 32, 82, 0.78) 100%)",
                          border: "1.5px solid rgba(124, 156, 246, 0.34)",
                          boxShadow:
                            "inset 0 1px 0 rgba(218, 232, 255, 0.18), 0 8px 22px rgba(4, 9, 30, 0.32)",
                          opacity: visible ? clamp(cardP * 1.6) : 0,
                          transform: `translate3d(0, ${(16 * (1 - cardP)).toFixed(2)}px, 0)`,
                        }}
                      >
                        <div
                          style={{
                            ...row,
                            gap: 14,
                            flex: 1,
                            minWidth: 0,
                          }}
                        >
                          <span
                            style={{
                              width: 10,
                              height: 10,
                              borderRadius: "50%",
                              background: "#6b95ff",
                              boxShadow: "0 0 10px rgba(107, 149, 255, 0.85)",
                              flexShrink: 0,
                            }}
                          />
                          <div
                            style={{
                              display: "flex",
                              flexWrap: "wrap",
                              alignItems: "baseline",
                              columnGap: 9,
                              fontSize: 31,
                              letterSpacing: "-0.036em",
                              lineHeight: 1.2,
                              color: "#e2ebff",
                            }}
                          >
                            {tokens.map((tok, tIdx) => {
                              const tokStart =
                                start +
                                Math.round((tIdx / tokens.length) * 20);
                              const tokP = easeOutQuart(
                                portion(f, tokStart, tokStart + 7),
                              );
                              return (
                                <span
                                  key={`${tIdx}-${tok.text}`}
                                  style={{
                                    display: "inline-block",
                                    fontWeight: tok.bold ? 760 : 510,
                                    color: tok.bold ? color.white : "#d6e2ff",
                                    opacity: tokP,
                                    transform: `translate3d(0, ${(8 * (1 - tokP)).toFixed(2)}px, 0)`,
                                  }}
                                >
                                  {tok.text}
                                </span>
                              );
                            })}
                          </div>
                        </div>

                        {/* Glowing Dark-Surface Inline Source Citation Pill */}
                        <div
                          style={{
                            opacity: f >= pillAt ? clamp(pillPop * 1.6) : 0,
                            transform: `scale(${(0.84 + 0.16 * pillPop).toFixed(4)})`,
                            flexShrink: 0,
                          }}
                        >
                          <Pill
                            surface="dark"
                            tone={ans.sourceTone}
                            size={19}
                            style={{
                              padding: "8px 15px 8px 10px",
                              gap: 9,
                              boxShadow:
                                "inset 0 1px 0 rgba(255,255,255,0.22), 0 6px 18px rgba(4, 10, 32, 0.34)",
                            }}
                          >
                            <span
                              style={{
                                width: 24,
                                height: 24,
                                borderRadius: 6,
                                background: color.white,
                                display: "grid",
                                placeItems: "center",
                                flexShrink: 0,
                              }}
                            >
                              <Mark id={ans.sourceIcon} size={16} />
                            </span>
                            {ans.sourceLabel}
                          </Pill>
                        </div>

                        <LightSweep
                          frame={f}
                          start={pillAt}
                          duration={20}
                          color="#c5d9ff"
                          opacity={0.34}
                        />
                      </div>
                    );
                  })}
                </div>

                {/* Scope Verification Footer inside Response Pane */}
                <div
                  style={{
                    marginTop: 14,
                    padding: "11px 16px",
                    borderRadius: 12,
                    background: "rgba(16, 185, 129, 0.10)",
                    border: "1.5px solid rgba(52, 211, 153, 0.30)",
                    ...row,
                    gap: 11,
                    opacity: verifiedP,
                    transform: `translate3d(0, ${(8 * (1 - verifiedP)).toFixed(2)}px, 0)`,
                  }}
                >
                  <StrokeIcon
                    name="shield"
                    size={21}
                    ink="#34d399"
                    progress={portion(f, 920, 936)}
                    strokeWidth={2.3}
                  />
                  <span
                    style={{
                      fontSize: 19,
                      fontWeight: 620,
                      letterSpacing: "-0.02em",
                      color: "#a7f3d0",
                    }}
                  >
                    Scoped to 3 shared accounts · alex@gmail.com untouched
                  </span>
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* PulseRings locked to world coordinates: Send button + Firewall Lock Clasp */}
        <PulseRing
          frame={f}
          start={cue.promptSend}
          x={1623}
          y={192}
          size={240}
          color="#7fa6ff"
          duration={22}
          strokeWidth={3.8}
        />
        <PulseRing
          frame={f}
          start={cue.privateBadge}
          x={292}
          y={752}
          size={260}
          color="#f87171"
          duration={22}
          strokeWidth={3.8}
        />
      </CameraRig>

      {/* High-Contrast Frosted Bottom Payoff Strip (942..1045f — 1.72s clean hold) */}
      {f >= cue.caption && (
        <div
          style={{
            position: "absolute",
            left: 0,
            bottom: 46,
            width: 1920,
            display: "flex",
            justifyContent: "center",
            pointerEvents: "none",
            opacity: clamp(captionP * 1.4),
            transform: `translate3d(0, ${(22 * (1 - captionP)).toFixed(2)}px, 0)`,
          }}
        >
          <div
            style={{
              position: "relative",
              overflow: "hidden",
              padding: "20px 46px",
              borderRadius: 22,
              background: "rgba(9, 17, 48, 0.90)",
              border: "1.5px solid rgba(124, 160, 255, 0.42)",
              borderTop: "2.5px solid #5985ff",
              boxShadow:
                "inset 0 1px 0 rgba(224, 236, 255, 0.25), 0 -4px 28px rgba(20, 59, 240, 0.28), 0 20px 52px rgba(2, 6, 22, 0.72)",
            }}
          >
            <MaskReveal
              frame={f}
              start={cue.caption}
              duration={15}
              yOffset="112%"
            >
              <span
                style={{
                  ...display,
                  fontSize: 48,
                  fontWeight: 750,
                  letterSpacing: "-0.048em",
                  color: color.white,
                  whiteSpace: "nowrap",
                }}
              >
                Two Gmails.{" "}
                <span style={{ color: "#8eaeff" }}>Studio GitHub.</span>{" "}
                <span style={{ color: "#fca5a5" }}>Personal locked out.</span>
              </span>
            </MaskReveal>

            <LightSweep
              frame={f}
              start={cue.caption + 8}
              duration={28}
              color="#c2d6ff"
              opacity={0.38}
            />
          </div>
        </div>
      )}

      {/* Seamless Fade-Out from Beat 3 Zoom-Through Match Cut */}
      <TransitionFlash
        frame={f}
        at={scene.proof}
        duration={7}
        color="#dbe7ff"
        maxOpacity={0.62}
        mode="bloom"
      />
    </AbsoluteFill>
  );
}
