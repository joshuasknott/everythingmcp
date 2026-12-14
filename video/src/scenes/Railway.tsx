import { useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  AbsoluteFill,
  cancelRender,
  continueRender,
  delayRender,
  useCurrentFrame,
} from "remotion";
import { brandPath } from "../brand-path";
import { asset, Brand, color, Mark, portion, pos, whiteMark } from "../design";
import {
  CameraRig,
  camLerp,
  easeOutExpo,
  easeOutQuart,
  LightSweep,
  MaskReveal,
  TransitionFlash,
  type CameraKeyframe,
} from "../motion";
import { cue, scene } from "../timeline";
import {
  bloom,
  box,
  H,
  lampPosts,
  line,
  makeYard,
  paintCar,
  signalTile,
  W,
  type YardArt,
} from "../yardArt";

let art: Promise<YardArt> | undefined;
const getYard = () =>
  (art ??= Promise.all(
    ["gmail", "github", "outlook"].map(
      (id) =>
        new Promise<HTMLImageElement>((resolve, reject) => {
          const img = new Image();
          img.onload = () => resolve(img);
          img.onerror = () => reject(Error("Missing train livery: " + id));
          img.src = asset(id + ".svg");
        }),
    ),
  ).then(makeYard));

function carNose(lane: number, frame: number) {
  return [147, 112, 53][lane] + [0.76, 0.56, 0.39][lane] * frame;
}

function paintYard(c: CanvasRenderingContext2D, a: YardArt, frame: number) {
  c.imageSmoothingEnabled = false;
  c.globalAlpha = 1;
  c.drawImage(a.sky, 0, 0);
  for (const [i, [x, y]] of [
    [43, 65],
    [239, 23],
    [351, 106],
    [404, 51],
    [511, 44],
    [577, 91],
    [317, 77],
    [91, 113],
  ].entries()) {
    c.globalAlpha = 0.33 + 0.22 * Math.sin(frame * 0.025 + i * 2.1);
    box(c, x, y, 1, 1, "#e4dfd1");
  }
  c.globalAlpha = 1;
  const clock = frame + 265;
  for (const [i, [x, y, v]] of [
    [-62, 118, 0.061],
    [183, 140, 0.043],
    [444, 103, 0.034],
  ].entries()) {
    c.globalAlpha = [0.53, 0.55, 0.33][i];
    c.drawImage(a.clouds[i], Math.round(x + clock * v), y);
  }
  c.globalAlpha = 1;
  c.save();
  c.translate(0, 8);
  c.drawImage(a.horizon, -Math.round(2 + 1.7 * Math.sin(clock / 130)), 0);
  c.drawImage(a.ground, 0, 0);
  line(c, 425, 268, 428, 263, "#a3a5a9");
  box(c, 427, 262, 3, 2, "#b59877");
  for (let i = 0; i < 3; i++) paintCar(c, a, i, carNose(i, frame), clock);
  c.drawImage(a.station, 0, 0);
  const surge = 0.22;
  c.save();
  c.globalCompositeOperation = "screen";
  bloom(c, 561, 160, 38, "249,168,88", 0.07 + 0.17 * surge);
  for (let x = 531; x < 593; x += 9) {
    box(c, x + 1, 156, 5, 11, "rgba(255,186,98," + (0.12 + 0.62 * surge) + ")");
  }
  bloom(c, 564, 177, 19, "68,104,255", 0.24 + 0.16 * surge);
  c.restore();
  for (const [i, lamp] of lampPosts.entries()) {
    const x = lamp.x,
      y = lamp.foot - lamp.height;
    const flicker =
      0.94 +
      0.055 * Math.sin(clock * 0.057 + i * 3) +
      0.014 * Math.sin(clock * 0.17 + i);
    c.save();
    c.globalCompositeOperation = "screen";
    bloom(c, x, y, 25, "255,178,91", 0.34 * flicker);
    bloom(c, x, y, 9, "255,204,138", 0.58 * flicker);
    c.save();
    c.translate(x, lamp.foot + 1);
    c.scale(1, 0.16);
    bloom(c, 0, 0, 21, "241,180,116", 0.18 * flicker);
    c.restore();
    c.restore();
    box(c, x - 4, lamp.foot, 9, 2, "#0a1628");
    box(c, x - 3, lamp.foot - 2, 7, 2, "#3d4050");
    box(c, x - 2, lamp.foot - 4, 5, 3, "#283447");
    box(c, x - 1, y + 4, 3, lamp.height - 5, "#182132");
    box(c, x, y + 5, 1, lamp.height - 7, "#776959");
    box(c, x - 2, y + 6, 5, 2, "#7d6a58");
    box(c, x - 3, y + 4, 7, 2, "#1a2332");
    box(c, x - 3, y - 4, 7, 8, "#5d514c");
    box(c, x - 2, y - 3, 5, 6, "#ffd593");
    box(c, x - 1, y - 3, 3, 5, "#fff1c4");
    box(c, x - 5, y - 5, 11, 2, "#152339");
    box(c, x - 3, y - 7, 7, 2, "#343748");
    box(c, x - 1, y - 8, 3, 1, "#9f8d78");
  }
  c.drawImage(a.foreground, 0, 0);
  c.restore();
}

function Yard({ frame }: { frame: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const [layers, setLayers] = useState<YardArt | null>(null);
  const [handle] = useState(() =>
    delayRender("Paint the original pixel switching yard"),
  );
  const ready = useRef(false);
  useEffect(() => {
    let live = true;
    getYard()
      .then((a) => {
        if (live) setLayers(a);
      })
      .catch(cancelRender);
    return () => {
      live = false;
    };
  }, []);
  useLayoutEffect(() => {
    if (!ref.current || !layers) return;
    const c = ref.current.getContext("2d")!;
    paintYard(c, layers, frame);
    if (!ready.current) {
      ready.current = true;
      continueRender(handle);
    }
  }, [layers, frame, handle]);
  return (
    <AbsoluteFill style={{ background: color.deepNavy }}>
      <canvas
        ref={ref}
        width={W}
        height={H}
        style={{
          width: "100%",
          height: "100%",
          display: "block",
          imageRendering: "pixelated",
        }}
      />
      <svg
        width={signalTile.size * 3}
        height={signalTile.size * 3}
        viewBox="0 0 52 52"
        style={pos(signalTile.x * 3, (signalTile.y + 8) * 3)}
      >
        <path d={brandPath} fill="#cedaff" />
      </svg>
    </AbsoluteFill>
  );
}

// Gentle crane pull-out finishing cleanly at f=1694 (16f strictly BEFORE cue.hold = 1710).
// From 1694..1800, camera is 100% locked at exact identity (960, 540, 1.0, drift=false).
const FINALE_CAMERA: readonly CameraKeyframe[] = [
  { frame: scene.finale, x: 960, y: 540, zoom: 1.055, rotate: 0 },
  { frame: 1694, x: 960, y: 540, zoom: 1.0, rotate: 0, ease: easeOutQuart },
];

export function Finale() {
  const f = useCurrentFrame() + scene.finale;
  const cam = camLerp(f, FINALE_CAMERA);

  // Links rise cleanly over 1654..1678f (strictly settled 32f before cue.hold=1710)
  const linksE = easeOutExpo(portion(f, cue.links, cue.links + 24));

  return (
    <AbsoluteFill style={{ background: color.deepNavy }}>
      {/* Exclusive twilight pixel-art switchyard with gentle optical crane settle */}
      <CameraRig {...cam} drift={false} frame={f}>
        <Yard frame={f - scene.finale} />
      </CameraRig>

      {/* High-contrast deep-navy radial scrim keeping lockup razor-sharp while trains gleam around perimeter */}
      <AbsoluteFill
        style={{
          background:
            "radial-gradient(ellipse 68% 55% at 50% 50%, rgba(9,17,48,0.95) 0%, rgba(9,17,48,0.86) 39%, rgba(9,17,48,0.46) 71%, rgba(9,17,48,0.14) 100%)",
          pointerEvents: "none",
        }}
      />

      {/* Centered Lockup — 100% static from f=1710..1799 (90f = 1.500s hold verified by verify.py) */}
      <div
        style={{
          ...pos(0, 0),
          width: "100%",
          height: "100%",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          flexDirection: "column",
          paddingBottom: 8,
        }}
      >
        <div style={{ textAlign: "center" }}>
          <MaskReveal
            frame={f}
            start={cue.lockup}
            duration={24}
            yOffset="112%"
            style={{
              fontSize: 106,
              paddingBottom: "0.22em",
              marginBottom: "-0.22em",
            }}
          >
            <Brand
              white
              size={106}
              style={{
                justifyContent: "center",
                fontWeight: 700,
                letterSpacing: "-0.062em",
                gap: 24,
              }}
            />
          </MaskReveal>
          <div style={{ marginTop: 24 }}>
            <MaskReveal
              frame={f}
              start={cue.lockup + 12}
              duration={22}
              yOffset="115%"
              style={{
                color: color.peri,
                fontSize: 49,
                letterSpacing: "-0.048em",
                fontWeight: 540,
              }}
            >
              All your accounts. One MCP endpoint.
            </MaskReveal>
          </div>
        </div>

        <div
          style={{
            marginTop: 34,
            display: "flex",
            alignItems: "center",
            flexDirection: "column",
            gap: 16,
            opacity: linksE,
            transform: `translate3d(0, ${(14 * (1 - linksE)).toFixed(2)}px, 0)`,
          }}
        >
          {/* Primary CTA URL pill with specular LightSweep finishing at f=1696 (14f before cue.hold=1710) */}
          <div
            style={{
              position: "relative",
              overflow: "hidden",
              display: "flex",
              alignItems: "center",
              gap: 16,
              padding: "14px 32px",
              borderRadius: 999,
              border: `1.5px solid ${color.white}`,
              background: color.white,
              boxShadow:
                "0 10px 30px rgba(9, 17, 48, 0.48), 0 0 0 1px rgba(184, 201, 255, 0.24)",
              color: color.navy,
              fontSize: 35,
              fontWeight: 670,
              letterSpacing: "-0.04em",
            }}
          >
            <LightSweep
              frame={f}
              start={cue.glint}
              duration={24}
              angle={22}
              color="#98b3ff"
              opacity={0.44}
            />
            <span style={{ position: "relative" }}>
              everythingmcp.vercel.app
            </span>
            <Mark
              id="arrow-up-right"
              size={28}
              style={{ position: "relative" }}
            />
          </div>

          {/* Subtle secondary repository pill */}
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 12,
              padding: "7px 20px",
              borderRadius: 999,
              border: "1px solid rgba(197, 206, 233, 0.35)",
              background: "rgba(9, 17, 48, 0.86)",
              color: color.white,
              fontWeight: 540,
              fontSize: 30,
              letterSpacing: "-0.032em",
            }}
          >
            <Mark id="github" size={26} style={whiteMark} />
            github.com/joshuasknott/everythingmcp
          </div>
        </div>
      </div>

      {/* 7-frame electric cobalt bloom entry bridging directly out of Slam 3 (clears by f=1633) */}
      <TransitionFlash
        frame={f}
        at={scene.finale}
        duration={7}
        mode="bloom"
        color="#3b63ff"
        maxOpacity={0.58}
      />
    </AbsoluteFill>
  );
}
