import { useEffect, useState, type CSSProperties } from "react";
import {
  continueRender,
  delayRender,
  cancelRender,
  Img,
  spring,
  staticFile,
} from "remotion";
import { FPS } from "./timeline";

// 1:1 Track A palette and tokens (static/ui/app.css + marketing/site.css)
export const color = {
  canvas: "#f5f7fc",
  white: "#ffffff",
  subtle: "#f8f9fd",
  peri: "#e9edff",
  ink: "#101017",
  deepNavy: "#091130",
  navy: "#0c1744",
  cobalt: "#143bf0",
  cobaltHover: "#0d2fa7",
  muted: "#444d66",
  line: "#c5cee9",
  lineSoft: "#dce2f2",
  ok: "#0a7c4d",
  okBg: "#e6f7ef",
  okLine: "#b6e6cf",
  warn: "#9a5b00",
  warnBg: "#fff6e0",
  warnLine: "#f2d699",
  danger: "#b91c1c",
  dangerBg: "#fef2f2",
  dangerLine: "#f3c1c1",
} as const;

export const display: CSSProperties = {
  fontFamily: "Inter, sans-serif",
  fontWeight: 720,
  letterSpacing: "-0.05em",
  lineHeight: 0.99,
};

export const row: CSSProperties = { display: "flex", alignItems: "center" };

export const pos = (left: number, top: number): CSSProperties => ({
  position: "absolute",
  left,
  top,
});

export const clamp = (v: number) => Math.max(0, Math.min(1, v));

export const portion = (v: number, a: number, b: number) =>
  clamp((v - a) / Math.max(1e-6, b - a));

export const smooth = (v: number) => {
  const p = clamp(v);
  return p * p * (3 - 2 * p);
};

export const pop = (age: number, soft = false) =>
  age < 0
    ? 0
    : spring({
        frame: age,
        fps: FPS,
        config: {
          damping: soft ? 24 : 18,
          stiffness: soft ? 220 : 360,
          mass: 0.8,
        },
      });

export const whiteMark: CSSProperties = { filter: "brightness(0) invert(1)" };
export const asset = (file: string) => staticFile("brand/" + file);

export function Mark({
  id,
  size,
  style,
}: {
  id: string;
  size: number;
  style?: CSSProperties;
}) {
  return (
    <Img
      src={asset(id + ".svg")}
      style={{
        display: "block",
        width: size,
        height: size,
        objectFit: "contain",
        flexShrink: 0,
        ...style,
      }}
    />
  );
}

export function Brand({
  size = 37,
  white = false,
  style,
}: {
  size?: number;
  white?: boolean;
  style?: CSSProperties;
}) {
  return (
    <div
      style={{
        ...row,
        gap: size * 0.28,
        ...display,
        letterSpacing: "-0.056em",
        fontWeight: 750,
        fontSize: size,
        color: white ? color.white : color.ink,
        ...style,
      }}
    >
      <Mark id="brand" size={size * 0.92} style={white ? whiteMark : undefined} />
      everythingmcp
    </div>
  );
}

export function Tick({
  size = 24,
  color: ink = color.white,
}: {
  size?: number;
  color?: string;
}) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <path
        d="m4.7 12.2 4.5 4.5 10-10.2"
        stroke={ink}
        strokeWidth="3.1"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function LineIcon({
  name,
  size = 32,
  ink = "currentColor",
}: {
  name: "lock" | "shield" | "alert" | "eye" | "revoke";
  size?: number;
  ink?: string;
}) {
  const paths = {
    lock: (
      <>
        <rect x="5" y="10" width="14" height="11" rx="2" />
        <path d="M8 10V7a4 4 0 0 1 8 0v3m-4 4v3" />
      </>
    ),
    shield: (
      <>
        <path d="m12 2.5 8 3v6c0 4.4-3.5 7.7-8 10-4.5-2.3-8-5.6-8-10v-6Z" />
        <path d="m8.3 12 2.7 2.7 4.8-5.2" />
      </>
    ),
    alert: (
      <>
        <path d="m12 3 10 17H2Z" />
        <path d="M12 9v5m0 2v1" />
      </>
    ),
    eye: (
      <>
        <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7Z" />
        <circle cx="12" cy="12" r="2.9" />
      </>
    ),
    revoke: (
      <>
        <path d="M4 10a8 8 0 1 1 .9 7M4 4v6h6" />
        <path d="m10 11 4 4m0-4-4 4" />
      </>
    ),
  };
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke={ink}
      strokeWidth="1.9"
      strokeLinecap="round"
      strokeLinejoin="round"
      style={{ flexShrink: 0 }}
    >
      {paths[name]}
    </svg>
  );
}

export type PillTone =
  | "navy"
  | "cobalt"
  | "ok"
  | "warn"
  | "danger"
  | "muted"
  | "glass";

export function Pill({
  children,
  tone = "navy",
  surface = "light",
  size = 24,
  style,
}: {
  children: React.ReactNode;
  tone?: PillTone;
  surface?: "light" | "dark";
  size?: number;
  style?: CSSProperties;
}) {
  const lightPalette: Record<
    PillTone,
    { bg: string; border: string; ink: string; inset: string }
  > = {
    navy: {
      bg: color.peri,
      border: "#c8d3fb",
      ink: color.navy,
      inset: "rgba(255, 255, 255, 0.72)",
    },
    cobalt: {
      bg: "#e6ecff",
      border: "#b8c7ff",
      ink: color.cobaltHover,
      inset: "rgba(255, 255, 255, 0.78)",
    },
    ok: {
      bg: color.okBg,
      border: color.okLine,
      ink: color.ok,
      inset: "rgba(255, 255, 255, 0.72)",
    },
    warn: {
      bg: color.warnBg,
      border: color.warnLine,
      ink: color.warn,
      inset: "rgba(255, 255, 255, 0.72)",
    },
    danger: {
      bg: color.dangerBg,
      border: color.dangerLine,
      ink: color.danger,
      inset: "rgba(255, 255, 255, 0.72)",
    },
    muted: {
      bg: color.subtle,
      border: color.lineSoft,
      ink: color.muted,
      inset: "rgba(255, 255, 255, 0.72)",
    },
    glass: {
      bg: "rgba(255, 255, 255, 0.12)",
      border: "rgba(255, 255, 255, 0.30)",
      ink: color.white,
      inset: "rgba(255, 255, 255, 0.24)",
    },
  };

  const darkPalette: Record<
    PillTone,
    { bg: string; border: string; ink: string; inset: string }
  > = {
    navy: {
      bg: "rgba(96, 134, 255, 0.18)",
      border: "rgba(140, 170, 255, 0.44)",
      ink: "#dce6ff",
      inset: "rgba(220, 232, 255, 0.18)",
    },
    cobalt: {
      bg: "rgba(20, 59, 240, 0.32)",
      border: "rgba(108, 149, 255, 0.56)",
      ink: "#e9efff",
      inset: "rgba(208, 224, 255, 0.22)",
    },
    ok: {
      bg: "rgba(16, 185, 129, 0.18)",
      border: "rgba(52, 211, 153, 0.46)",
      ink: "#a7f3d0",
      inset: "rgba(167, 243, 208, 0.18)",
    },
    warn: {
      bg: "rgba(245, 158, 11, 0.18)",
      border: "rgba(251, 191, 36, 0.46)",
      ink: "#fde68a",
      inset: "rgba(253, 230, 138, 0.18)",
    },
    danger: {
      bg: "rgba(239, 68, 68, 0.20)",
      border: "rgba(248, 113, 113, 0.52)",
      ink: "#fecaca",
      inset: "rgba(254, 202, 202, 0.16)",
    },
    muted: {
      bg: "rgba(148, 163, 184, 0.15)",
      border: "rgba(197, 206, 233, 0.28)",
      ink: "#cbd5f5",
      inset: "rgba(255, 255, 255, 0.12)",
    },
    glass: {
      bg: "rgba(255, 255, 255, 0.11)",
      border: "rgba(255, 255, 255, 0.28)",
      ink: color.white,
      inset: "rgba(255, 255, 255, 0.22)",
    },
  };

  const palette = (surface === "dark" ? darkPalette : lightPalette)[tone];
  return (
    <span
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: size * 0.35,
        padding: `${Math.round(size * 0.22)}px ${Math.round(size * 0.62)}px`,
        borderRadius: 999,
        fontSize: size,
        fontWeight: 650,
        letterSpacing: "-0.025em",
        lineHeight: 1.2,
        background: palette.bg,
        border: `1.5px solid ${palette.border}`,
        boxShadow: `inset 0 1px 0 ${palette.inset}`,
        color: palette.ink,
        whiteSpace: "nowrap",
        flexShrink: 0,
        ...style,
      }}
    >
      {children}
    </span>
  );
}

export function FontGate() {
  const [handle] = useState(() =>
    delayRender("Load the marketing Inter variable font"),
  );
  useEffect(() => {
    let live = true;
    const face = new FontFace("Inter", `url("${asset("inter-latin.woff2")}")`, {
      weight: "100 900",
    });
    face
      .load()
      .then((font) => {
        if (live) {
          document.fonts.add(font);
          continueRender(handle);
        }
      })
      .catch(cancelRender);
    return () => {
      live = false;
    };
  }, [handle]);
  return null;
}

export function Pointer({
  x,
  y,
  age = 100,
  scale = 1,
  ringColor = color.cobalt,
}: {
  x: number;
  y: number;
  age?: number;
  scale?: number;
  ringColor?: string;
}) {
  const press = age >= 0 && age < 12 ? Math.sin((Math.PI * age) / 12) : 0;
  const ringP = age >= 0 && age < 24 ? age / 24 : 1;
  const ringE = 1 - Math.pow(1 - ringP, 3);
  const echoP = age >= 4 && age < 26 ? (age - 4) / 22 : 1;
  const echoE = 1 - Math.pow(1 - echoP, 3);
  const glowOpacity = age >= 0 && age < 12 ? Math.pow(1 - age / 12, 1.8) * 0.45 : 0;

  return (
    <div
      style={{
        ...pos(x, y),
        pointerEvents: "none",
        zIndex: 20,
        transform: scale !== 1 ? `scale(${scale})` : undefined,
        transformOrigin: "0 0",
      }}
    >
      {glowOpacity > 0.01 ? (
        <div
          style={{
            ...pos(-22, -22),
            width: 44,
            height: 44,
            borderRadius: "50%",
            background: `radial-gradient(circle, ${ringColor} 0%, transparent 72%)`,
            opacity: glowOpacity,
            transform: `scale(${0.65 + 0.65 * ringE})`,
          }}
        />
      ) : null}
      {age >= 0 && age < 24 ? (
        <div
          style={{
            ...pos(-36, -36),
            width: 72,
            height: 72,
            border: `${(3.6 - 2.0 * ringE).toFixed(2)}px solid ${ringColor}`,
            borderRadius: "50%",
            opacity: Math.pow(1 - ringP, 1.5) * 0.92,
            transform: `scale(${0.22 + 1.18 * ringE})`,
          }}
        />
      ) : null}
      {age >= 4 && age < 26 ? (
        <div
          style={{
            ...pos(-28, -28),
            width: 56,
            height: 56,
            border: `2px solid ${ringColor}`,
            borderRadius: "50%",
            opacity: Math.pow(1 - echoP, 1.65) * 0.55,
            transform: `scale(${0.2 + 0.95 * echoE})`,
          }}
        />
      ) : null}
      <svg
        width="54"
        height="62"
        viewBox="0 0 48 55"
        style={{
          position: "relative",
          left: -4,
          top: -3,
          filter:
            "drop-shadow(0 4px 9px rgba(9, 17, 48, 0.36)) drop-shadow(0 12px 22px rgba(9, 17, 48, 0.18))",
          transform: `translate3d(0, ${(1.8 * press).toFixed(2)}px, 0) scale(${(1 - 0.15 * press).toFixed(4)}) rotate(${(-4.2 * press).toFixed(2)}deg)`,
          transformOrigin: "4px 4px",
        }}
      >
        <path
          d="M4 3 38 26l-15 3 9 17-8 4-9-17-9 12Z"
          fill={color.deepNavy}
          stroke={color.white}
          strokeWidth="3.6"
          strokeLinejoin="round"
        />
        <path
          d="M7.4 7.6 32.2 24.4l-11.8 2.4"
          fill="none"
          stroke="rgba(196, 212, 255, 0.34)"
          strokeWidth="1.4"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    </div>
  );
}

type Waypoint = readonly [number, number, number];

export function followPointer(frame: number, points: readonly Waypoint[]) {
  const next = points.findIndex((p) => p[0] > frame);
  if (next <= 0) {
    const point = points[next < 0 ? points.length - 1 : 0];
    return { x: point[1], y: point[2] };
  }
  const [a, x0, y0] = points[next - 1],
    [b, x1, y1] = points[next];
  const u = portion(frame, a, b);
  const t = (1 - (1 + 7 * u) * Math.exp(-7 * u)) / (1 - 8 * Math.exp(-7));
  return {
    x: x0 + (x1 - x0) * t,
    y:
      y0 +
      (y1 - y0) * t -
      Math.min(28, Math.abs(x1 - x0) * 0.05) * Math.sin(Math.PI * t),
  };
}
