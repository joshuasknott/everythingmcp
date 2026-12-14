import { useId, type CSSProperties, type ReactNode } from "react";
import { AbsoluteFill, Img, useCurrentFrame } from "remotion";
import { asset, clamp, color, portion } from "./design";

// ---------------------------------------------------------------------------
// Cinema Easing Curves (After Effects Graph Editor feel — never robotic linear)
// ---------------------------------------------------------------------------

export type EaseFn = (t: number) => number;
export type EaseName =
  | "expoOut"
  | "quartOut"
  | "quintOut"
  | "cubicInOut"
  | "quartInOut"
  | "expoInOut"
  | "linear";

const EXPO_NORM = 1 - Math.pow(2, -10);

/** Aggressive punch-out into a silky feather settle (Apple / Linear kinetic move). */
export const easeOutExpo: EaseFn = (t: number) => {
  const u = clamp(t);
  if (u <= 0) return 0;
  if (u >= 1) return 1;
  return (1 - Math.pow(2, -10 * u)) / EXPO_NORM;
};

/** Snappy UI ease-out with slightly fuller deceleration tail than expo. */
export const easeOutQuart: EaseFn = (t: number) => {
  const u = 1 - clamp(t);
  return 1 - u * u * u * u;
};

/** Extra-tight punch-out ideal for fast typography masks and card arrivals. */
export const easeOutQuint: EaseFn = (t: number) => {
  const u = 1 - clamp(t);
  return 1 - u * u * u * u * u;
};

/** Classic cinema S-curve for smooth optical camera pans and glides. */
export const easeInOutCubic: EaseFn = (t: number) => {
  const u = clamp(t);
  return u < 0.5 ? 4 * u * u * u : 1 - Math.pow(-2 * u + 2, 3) / 2;
};

/** Deeper cinema S-curve with deliberate acceleration and velvety hold-in settle. */
export const easeInOutQuart: EaseFn = (t: number) => {
  const u = clamp(t);
  return u < 0.5 ? 8 * u * u * u * u : 1 - Math.pow(-2 * u + 2, 4) / 2;
};

/** Whip-pan / dramatic camera punch S-curve. */
export const easeInOutExpo: EaseFn = (t: number) => {
  const u = clamp(t);
  if (u <= 0) return 0;
  if (u >= 1) return 1;
  return u < 0.5
    ? Math.pow(2, 20 * u - 10) / 2
    : (2 - Math.pow(2, -20 * u + 10)) / 2;
};

const EASE_MAP: Record<EaseName, EaseFn> = {
  expoOut: easeOutExpo,
  quartOut: easeOutQuart,
  quintOut: easeOutQuint,
  cubicInOut: easeInOutCubic,
  quartInOut: easeInOutQuart,
  expoInOut: easeInOutExpo,
  linear: clamp,
};

function resolveEase(ease?: EaseFn | EaseName, fallback: EaseFn = easeInOutCubic): EaseFn {
  if (!ease) return fallback;
  return typeof ease === "function" ? ease : (EASE_MAP[ease] ?? fallback);
}

// ---------------------------------------------------------------------------
// Optical Camera Keyframe Interpolation
// ---------------------------------------------------------------------------

export interface CameraKeyframe {
  /** Frame number (scene-local or global, matching the `frame` argument passed to camLerp). */
  frame: number;
  /** World X coordinate (0..1920) to place at viewport center (960). */
  x: number;
  /** World Y coordinate (0..1080) to place at viewport center (540). */
  y: number;
  /** Optical zoom multiplier (1 = 100%, 2.2 = 220% macro). */
  zoom: number;
  /** Subtle camera roll in degrees (default 0). */
  rotate?: number;
  /** Easing curve applied to the segment arriving AT this keyframe. Defaults to `defaultEase`. */
  ease?: EaseFn | EaseName;
}

export interface CameraPose {
  x: number;
  y: number;
  /** Alias for `x` so `{...cam}` spreads directly onto `<CameraRig>`. */
  focusX: number;
  /** Alias for `y` so `{...cam}` spreads directly onto `<CameraRig>`. */
  focusY: number;
  zoom: number;
  rotate: number;
}

const IDENTITY_POSE: CameraPose = {
  x: 960,
  y: 540,
  focusX: 960,
  focusY: 540,
  zoom: 1,
  rotate: 0,
};

/**
 * Smooth cinema keyframe interpolation for optical camera coordinates `(x, y, zoom, rotate)`.
 * Each keyframe's `ease` governs the transition arriving into that keyframe (default `easeInOutCubic`).
 */
export function camLerp(
  frame: number,
  keyframes: readonly CameraKeyframe[],
  defaultEase: EaseFn | EaseName = easeInOutCubic,
): CameraPose {
  if (keyframes.length === 0) return IDENTITY_POSE;

  const first = keyframes[0];
  if (keyframes.length === 1 || frame <= first.frame) {
    const r = first.rotate ?? 0;
    return {
      x: first.x,
      y: first.y,
      focusX: first.x,
      focusY: first.y,
      zoom: first.zoom,
      rotate: r,
    };
  }

  const last = keyframes[keyframes.length - 1];
  if (frame >= last.frame) {
    const r = last.rotate ?? 0;
    return {
      x: last.x,
      y: last.y,
      focusX: last.x,
      focusY: last.y,
      zoom: last.zoom,
      rotate: r,
    };
  }

  const nextIdx = keyframes.findIndex((k) => k.frame > frame);
  const a = keyframes[nextIdx - 1];
  const b = keyframes[nextIdx];
  const fallback = resolveEase(defaultEase, easeInOutCubic);
  const ease = resolveEase(b.ease, fallback);
  const u = portion(frame, a.frame, b.frame);
  const e = ease(u);

  const x = a.x + (b.x - a.x) * e;
  const y = a.y + (b.y - a.y) * e;
  const zoom = a.zoom + (b.zoom - a.zoom) * e;
  const r0 = a.rotate ?? 0;
  const r1 = b.rotate ?? 0;
  const rotate = r0 + (r1 - r0) * e;

  return { x, y, focusX: x, focusY: y, zoom, rotate };
}

// ---------------------------------------------------------------------------
// <CameraRig> — Virtual 1920x1080 Optical Camera
// ---------------------------------------------------------------------------

export interface CameraRigProps {
  /** World X coordinate centered at screen X = 960 (default 960). */
  focusX?: number;
  /** World Y coordinate centered at screen Y = 540 (default 540). */
  focusY?: number;
  /** Optical zoom scale (default 1). */
  zoom?: number;
  /** Optional subtle camera roll in degrees (default 0). */
  rotate?: number;
  /**
   * Subtle organic push + gimbal micro-float so no frame feels frozen.
   * Pass `true` for default studio drift (+1.5% slow push), or a numeric multiplier (e.g. `0.6`).
   * Defaults to `false` so static coordinates remain exact identity.
   */
  drift?: boolean | number;
  /** Frame clock for organic drift (defaults to Remotion `useCurrentFrame()`). */
  frame?: number;
  /** Optional extra styles applied to the outer clipped 1920x1080 viewport. */
  style?: CSSProperties;
  children: ReactNode;
}

const VIEW_CENTER_X = 960;
const VIEW_CENTER_Y = 540;

/**
 * Virtual optical camera over a 1920x1080 world.
 *
 * Exact pixel math:
 * With `transformOrigin: "${fx}px ${fy}px"` and
 * `transform: translate3d(960 - fx, 540 - fy, 0) scale(Z) rotate(Rdeg)`:
 *   M_total = T(fx, fy) * T(960 - fx, 540 - fy) * S(Z) * R(R) * T(-fx, -fy)
 *           = T(960, 540) * S(Z) * R(R) * T(-fx, -fy)
 * - `(focusX=960, focusY=540, zoom=1, rotate=0)` => exact identity.
 * - `(focusX=1520, focusY=560, zoom=2.2)` => world point `(1520, 560)` lands dead-center at `(960, 540)`.
 */
export function CameraRig({
  focusX = VIEW_CENTER_X,
  focusY = VIEW_CENTER_Y,
  zoom = 1,
  rotate = 0,
  drift = false,
  frame,
  style,
  children,
}: CameraRigProps) {
  const currentFrame = useCurrentFrame();
  const f = frame ?? currentFrame;
  const d = typeof drift === "number" ? drift : drift ? 1 : 0;

  const driftZoom =
    d !== 0
      ? d *
        (0.008 * (1 - Math.cos(f * 0.014)) +
          0.007 * clamp(currentFrame / 180) +
          0.0022 * Math.sin(f * 0.026))
      : 0;
  const driftX = d !== 0 ? d * 4.2 * Math.sin(f * 0.019 + 0.4) : 0;
  const driftY = d !== 0 ? d * 2.8 * Math.cos(f * 0.015 + 1.1) : 0;
  const driftRot = d !== 0 ? d * 0.12 * Math.sin(f * 0.017) : 0;

  const fx = focusX + driftX;
  const fy = focusY + driftY;
  const z = Math.max(0.01, zoom + driftZoom);
  const rot = rotate + driftRot;
  const tx = VIEW_CENTER_X - fx;
  const ty = VIEW_CENTER_Y - fy;

  return (
    <AbsoluteFill style={{ overflow: "hidden", ...style }}>
      <div
        style={{
          position: "absolute",
          left: 0,
          top: 0,
          width: 1920,
          height: 1080,
          transformOrigin: `${fx.toFixed(3)}px ${fy.toFixed(3)}px`,
          transform: `translate3d(${tx.toFixed(3)}px, ${ty.toFixed(3)}px, 0) scale(${z.toFixed(5)}) rotate(${rot.toFixed(4)}deg)`,
        }}
      >
        {children}
      </div>
    </AbsoluteFill>
  );
}

// ---------------------------------------------------------------------------
// <MaskReveal> — Apple / Linear Masked Baseline Typography Reveal
// ---------------------------------------------------------------------------

export interface MaskRevealProps {
  /** Frame clock (defaults to `useCurrentFrame()`). */
  frame?: number;
  /** Start frame for the reveal. */
  start: number;
  /** Duration in frames (default 18f = 300ms at 60fps). */
  duration?: number;
  /** Starting Y translation offset (default `"115%"`; numbers are treated as `%`). */
  yOffset?: number | string;
  /** Optional custom easing curve (default `easeOutExpo`). */
  ease?: EaseFn | EaseName;
  /** Render outer clip wrapper as block instead of inline-block (default false). */
  block?: boolean;
  /** Optional style on the outer masked wrapper. */
  style?: CSSProperties;
  /** Optional style on the inner animated content span. */
  innerStyle?: CSSProperties;
  children: ReactNode;
}

function parseOffset(yOffset: number | string): { amount: number; unit: string } {
  if (typeof yOffset === "number") return { amount: yOffset, unit: "%" };
  const match = /^(-?\d*\.?\d+)\s*(%|px|em|rem)?$/i.exec(yOffset.trim());
  if (!match) return { amount: 115, unit: "%" };
  return { amount: parseFloat(match[1]), unit: match[2] || "%" };
}

/**
 * True masked baseline reveal (`overflow: hidden` clip box sliding inner content
 * from `yOffset` (`115%`) to `0%` on `easeOutExpo`), with descender-safe vertical bleed.
 */
export function MaskReveal({
  frame,
  start,
  duration = 18,
  yOffset = "115%",
  ease = easeOutExpo,
  block = false,
  style,
  innerStyle,
  children,
}: MaskRevealProps) {
  const currentFrame = useCurrentFrame();
  const f = frame ?? currentFrame;
  const p = portion(f, start, start + Math.max(1, duration));
  const e = resolveEase(ease, easeOutExpo)(p);
  const { amount, unit } = parseOffset(yOffset);
  const y = amount * (1 - e);
  const opacity = p <= 0 ? 0 : clamp(p * 4.5);

  return (
    <span
      style={{
        display: block ? "block" : "inline-block",
        overflow: "hidden",
        verticalAlign: "bottom",
        paddingTop: "0.06em",
        marginTop: "-0.06em",
        paddingBottom: "0.14em",
        marginBottom: "-0.14em",
        ...style,
      }}
    >
      <span
        style={{
          display: block ? "block" : "inline-block",
          transform: `translate3d(0, ${y.toFixed(3)}${unit}, 0)`,
          opacity,
          ...innerStyle,
        }}
      >
        {children}
      </span>
    </span>
  );
}

// ---------------------------------------------------------------------------
// <LightSweep> — Diagonal Specular Glass Sheen
// ---------------------------------------------------------------------------

export interface LightSweepProps {
  /** Frame clock (defaults to `useCurrentFrame()`). */
  frame?: number;
  /** Start frame of the sweep. */
  start: number;
  /** Sweep duration in frames (default 26f). */
  duration?: number;
  /** Specular angle in degrees (default 22). */
  angle?: number;
  /** Specular tint color (default `"#ffffff"`). */
  color?: string;
  /** Peak opacity of the sheen (default 0.34). */
  opacity?: number;
  /** Optional blend mode (default undefined / standard alpha compositing so sheen works on dark, cobalt, and light surfaces). */
  blendMode?: CSSProperties["mixBlendMode"];
}

/**
 * Brisk diagonal specular glass sheen for hero cards, toggles, and CTA pills.
 * Place inside any `position: relative; overflow: hidden` container.
 */
export function LightSweep({
  frame,
  start,
  duration = 26,
  angle = 22,
  color: sheenColor = "#ffffff",
  opacity = 0.34,
  blendMode,
}: LightSweepProps) {
  const currentFrame = useCurrentFrame();
  const f = frame ?? currentFrame;
  const p = portion(f, start, start + Math.max(1, duration));
  if (p <= 0 || p >= 1) return null;

  const e = easeInOutCubic(p);
  const envelope = Math.sin(Math.PI * p);
  const peak = clamp(opacity * envelope);
  const xPercent = -60 + 220 * e;

  return (
    <div
      style={{
        position: "absolute",
        inset: 0,
        overflow: "hidden",
        pointerEvents: "none",
        borderRadius: "inherit",
        mixBlendMode: blendMode,
      }}
    >
      {/* Broad soft refractive halo */}
      <div
        style={{
          position: "absolute",
          top: "-70%",
          left: `${xPercent.toFixed(2)}%`,
          width: "44%",
          height: "240%",
          transform: `translateX(-50%) rotate(${angle}deg)`,
          background: `linear-gradient(90deg, transparent 0%, ${sheenColor} 50%, transparent 100%)`,
          opacity: peak * 0.45,
        }}
      />
      {/* Tight specular razor highlight */}
      <div
        style={{
          position: "absolute",
          top: "-70%",
          left: `${(xPercent + 3.5).toFixed(2)}%`,
          width: "11%",
          height: "240%",
          transform: `translateX(-50%) rotate(${angle}deg)`,
          background: `linear-gradient(90deg, transparent 0%, ${sheenColor} 46%, ${sheenColor} 54%, transparent 100%)`,
          opacity: peak,
        }}
      />
    </div>
  );
}

// ---------------------------------------------------------------------------
// <StrokeIcon> — Physically Animated SVG Path-Draw Icons
// ---------------------------------------------------------------------------

export type StrokeIconName =
  | "lock"
  | "shield"
  | "eye"
  | "check"
  | "alert"
  | "bolt"
  | "send"
  | "revoke";

export interface StrokeIconProps {
  name: StrokeIconName;
  size?: number;
  ink?: string;
  /** Draw-on progress from `0` (undrawn) to `1` (fully drawn). */
  progress: number;
  strokeWidth?: number;
  style?: CSSProperties;
}

function segDraw(progress: number, a: number, b: number) {
  const s = easeOutQuart(portion(progress, a, b));
  return {
    pathLength: 1,
    strokeDasharray: 1,
    strokeDashoffset: 1 - s,
    opacity: s <= 0.002 ? 0 : 1,
  } as const;
}

/**
 * Crisp 24x24 geometric vector icons whose SVG strokes physically draw on
 * with staggered multi-stroke choreography (`pathLength={1}`).
 */
export function StrokeIcon({
  name,
  size = 44,
  ink = "currentColor",
  progress,
  strokeWidth = 2.0,
  style,
}: StrokeIconProps) {
  const p = clamp(progress);

  const renderPaths = () => {
    switch (name) {
      case "lock":
        return (
          <>
            <rect
              x="5"
              y="10.5"
              width="14"
              height="10.5"
              rx="2.3"
              {...segDraw(p, 0, 0.65)}
            />
            <path
              d="M8 10.5V7.2a4 4 0 0 1 8 0v3.3"
              {...segDraw(p, 0.36, 0.86)}
            />
            <path d="M12 14.3v3.1" {...segDraw(p, 0.72, 1)} />
          </>
        );
      case "shield":
        return (
          <>
            <path
              d="M12 2.4 20 5.4v5.9c0 4.5-3.4 7.9-8 10.3-4.6-2.4-8-5.8-8-10.3V5.4Z"
              {...segDraw(p, 0, 0.72)}
            />
            <path
              d="M8.5 12.1 11 14.6 15.7 9.6"
              {...segDraw(p, 0.46, 1)}
            />
          </>
        );
      case "eye":
        return (
          <>
            <path
              d="M2.2 12S5.8 5.2 12 5.2 21.8 12 21.8 12 18.2 18.8 12 18.8 2.2 12 2.2 12Z"
              {...segDraw(p, 0, 0.74)}
            />
            <circle cx="12" cy="12" r="3" {...segDraw(p, 0.48, 1)} />
          </>
        );
      case "check":
        return (
          <path
            d="M4.5 12.5 9.4 17.4 19.6 6.8"
            {...segDraw(p, 0, 1)}
          />
        );
      case "alert":
        return (
          <>
            <path
              d="M10.4 3.8 2.4 17.8A1.8 1.8 0 0 0 4 20.5h16a1.8 1.8 0 0 0 1.6-2.7l-8-14a1.8 1.8 0 0 0-3.2 0Z"
              {...segDraw(p, 0, 0.72)}
            />
            <path d="M12 9v4.8" {...segDraw(p, 0.56, 0.88)} />
            <path d="M12 17.1v.3" {...segDraw(p, 0.82, 1)} />
          </>
        );
      case "bolt":
        return (
          <path
            d="M13.2 2.2 4.5 13.4h6.7L10.3 21.8l9.2-11.5h-6.8Z"
            {...segDraw(p, 0, 1)}
          />
        );
      case "send":
        return (
          <>
            <path
              d="M21 3 14.2 21l-4-7.2L3 9.8Z"
              {...segDraw(p, 0, 0.78)}
            />
            <path d="M21 3 10.2 13.8" {...segDraw(p, 0.48, 1)} />
          </>
        );
      case "revoke":
        return (
          <>
            <path
              d="M4 10a8 8 0 1 1 1.2 7.2"
              {...segDraw(p, 0, 0.62)}
            />
            <path d="M4 4.2V10h5.8" {...segDraw(p, 0.35, 0.72)} />
            <path d="m9.8 10.8 4.4 4.4" {...segDraw(p, 0.62, 0.88)} />
            <path d="m14.2 10.8-4.4 4.4" {...segDraw(p, 0.76, 1)} />
          </>
        );
    }
  };

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke={ink}
      strokeWidth={strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      style={{ flexShrink: 0, display: "block", ...style }}
    >
      {renderPaths()}
    </svg>
  );
}

// ---------------------------------------------------------------------------
// <AmbientStage> — Spatial Studio Backdrops (Track A Palette)
// ---------------------------------------------------------------------------

export type AmbientStageVariant = "navy" | "cobalt" | "light";

export interface AmbientStageProps {
  variant: AmbientStageVariant;
  /** Frame clock for volumetric orb drift (defaults to `useCurrentFrame()`). */
  frame?: number;
  /** Frame offset to keep volumetric drift continuous across consecutive scenes (default 0). */
  offset?: number;
  /** Opacity multiplier for the architectural precision grid/dot-matrix (0 disables). */
  gridOpacity?: number;
  /** Pattern style: `"hybrid"` (fine lines + intersection dots), `"dots"`, or `"lines"`. */
  gridStyle?: "hybrid" | "dots" | "lines";
  /** Optional negative inset bleed in px so stage can live inside a zoomed/panned `<CameraRig>` with zero edge seams. */
  bleed?: number;
}

const STAGE_THEME = {
  navy: {
    base: `radial-gradient(ellipse 92% 84% at 50% 42%, ${color.navy} 0%, #0a143a 52%, ${color.deepNavy} 100%)`,
    orbA: "radial-gradient(circle, rgba(20, 59, 240, 0.38) 0%, rgba(20, 59, 240, 0.14) 44%, rgba(20, 59, 240, 0) 74%)",
    orbB: "radial-gradient(circle, rgba(58, 96, 255, 0.24) 0%, rgba(20, 59, 240, 0.08) 46%, rgba(12, 23, 68, 0) 74%)",
    orbC: "radial-gradient(circle, rgba(164, 184, 255, 0.15) 0%, rgba(120, 148, 255, 0.04) 48%, rgba(9, 17, 48, 0) 74%)",
    gridLine: "rgba(182, 199, 255, 0.16)",
    gridDot: "rgba(210, 222, 255, 0.42)",
    defaultGridOpacity: 0.52,
    vignette:
      "radial-gradient(ellipse 84% 80% at 50% 48%, rgba(9, 17, 48, 0) 44%, rgba(4, 9, 28, 0.56) 100%)",
    grainOpacity: 0.03,
    grainBlend: "overlay" as const,
  },
  cobalt: {
    base: `radial-gradient(ellipse 95% 88% at 50% 42%, #244eff 0%, ${color.cobalt} 56%, #0c26b8 100%)`,
    orbA: "radial-gradient(circle, rgba(145, 178, 255, 0.42) 0%, rgba(92, 134, 255, 0.14) 45%, rgba(20, 59, 240, 0) 72%)",
    orbB: "radial-gradient(circle, rgba(9, 17, 48, 0.44) 0%, rgba(12, 23, 68, 0.16) 46%, rgba(20, 59, 240, 0) 74%)",
    orbC: "radial-gradient(circle, rgba(233, 237, 255, 0.24) 0%, rgba(176, 198, 255, 0.06) 48%, rgba(20, 59, 240, 0) 72%)",
    gridLine: "rgba(233, 237, 255, 0.18)",
    gridDot: "rgba(255, 255, 255, 0.48)",
    defaultGridOpacity: 0.46,
    vignette:
      "radial-gradient(ellipse 86% 80% at 50% 46%, rgba(9, 17, 48, 0) 48%, rgba(7, 17, 74, 0.44) 100%)",
    grainOpacity: 0.026,
    grainBlend: "overlay" as const,
  },
  light: {
    base: `radial-gradient(ellipse 90% 80% at 50% 34%, ${color.white} 0%, ${color.canvas} 66%, ${color.peri} 100%)`,
    orbA: "radial-gradient(circle, rgba(20, 59, 240, 0.095) 0%, rgba(20, 59, 240, 0.03) 48%, rgba(233, 237, 255, 0) 74%)",
    orbB: "radial-gradient(circle, rgba(148, 170, 252, 0.26) 0%, rgba(233, 237, 255, 0.10) 48%, rgba(245, 247, 252, 0) 74%)",
    orbC: "radial-gradient(circle, rgba(255, 255, 255, 0.92) 0%, rgba(255, 255, 255, 0.35) 52%, rgba(255, 255, 255, 0) 76%)",
    gridLine: "rgba(12, 23, 68, 0.07)",
    gridDot: "rgba(20, 59, 240, 0.20)",
    defaultGridOpacity: 0.72,
    vignette:
      "radial-gradient(ellipse 88% 82% at 50% 45%, rgba(233, 237, 255, 0) 56%, rgba(197, 206, 233, 0.28) 100%)",
    grainOpacity: 0.015,
    grainBlend: "multiply" as const,
  },
} as const;

/**
 * Elevated Track A spatial backdrop layering:
 * 1. Rich calibrated base field (`navy` | `cobalt` | `light`),
 * 2. Multi-point drifting volumetric light orbs,
 * 3. Precision architectural grid / dot-matrix with radial edge vignette mask,
 * 4. Subtle optical edge vignette & film grain.
 */
export function AmbientStage({
  variant,
  frame,
  offset = 0,
  gridOpacity,
  gridStyle = "hybrid",
  bleed = 0,
}: AmbientStageProps) {
  const currentFrame = useCurrentFrame();
  const rawId = useId();
  const safeId = rawId.replace(/[^a-zA-Z0-9_-]/g, "");
  const patternId = `stage-grid-${variant}-${safeId}`;
  const grainPatternId = `stage-grain-${variant}-${safeId}`;
  const t = (frame ?? currentFrame) + offset;
  const theme = STAGE_THEME[variant];
  const gOpacity = gridOpacity ?? theme.defaultGridOpacity;

  // Irrational-ratio Lissajous drift so ambient light always breathes organically
  const orbAX = 66 + 11 * Math.sin(t / 155 + 0.3);
  const orbAY = 28 + 9 * Math.cos(t / 210 + 0.9);
  const orbBX = 24 + 10 * Math.cos(t / 185 + 1.4);
  const orbBY = 76 + 8 * Math.sin(t / 245 + 0.2);
  const orbCX = 48 + 12 * Math.sin(t / 290 + 2.1);
  const orbCY = 18 + 7 * Math.sin(t / 170 + 0.6);

  const stageBox: CSSProperties =
    bleed > 0
      ? {
          position: "absolute",
          left: -bleed,
          top: -bleed,
          right: -bleed,
          bottom: -bleed,
          overflow: "hidden",
        }
      : {
          position: "absolute",
          inset: 0,
          overflow: "hidden",
        };

  const maskGradient =
    "radial-gradient(ellipse 76% 68% at 50% 46%, rgba(0, 0, 0, 1) 0%, rgba(0, 0, 0, 0.56) 54%, rgba(0, 0, 0, 0) 100%)";

  return (
    <div style={{ ...stageBox, background: theme.base }}>
      {/* Volumetric light orb A */}
      <div
        style={{
          position: "absolute",
          left: `${orbAX.toFixed(2)}%`,
          top: `${orbAY.toFixed(2)}%`,
          width: 1180,
          height: 1180,
          transform: "translate(-50%, -50%)",
          background: theme.orbA,
          pointerEvents: "none",
        }}
      />
      {/* Volumetric light orb B */}
      <div
        style={{
          position: "absolute",
          left: `${orbBX.toFixed(2)}%`,
          top: `${orbBY.toFixed(2)}%`,
          width: 1120,
          height: 1120,
          transform: "translate(-50%, -50%)",
          background: theme.orbB,
          pointerEvents: "none",
        }}
      />
      {/* Volumetric zenith / center accent orb C */}
      <div
        style={{
          position: "absolute",
          left: `${orbCX.toFixed(2)}%`,
          top: `${orbCY.toFixed(2)}%`,
          width: 960,
          height: 760,
          transform: "translate(-50%, -50%)",
          background: theme.orbC,
          pointerEvents: "none",
        }}
      />

      {/* Precision architectural grid + dot-matrix with radial edge fade mask */}
      {gOpacity > 0 && (
        <div
          style={{
            position: "absolute",
            inset: 0,
            opacity: gOpacity,
            maskImage: maskGradient,
            WebkitMaskImage: maskGradient,
            pointerEvents: "none",
          }}
        >
          <svg width="100%" height="100%" style={{ display: "block" }}>
            <defs>
              <pattern
                id={patternId}
                width="48"
                height="48"
                patternUnits="userSpaceOnUse"
              >
                {(gridStyle === "lines" || gridStyle === "hybrid") && (
                  <path
                    d="M 24 0 L 24 48 M 0 24 L 48 24"
                    fill="none"
                    stroke={theme.gridLine}
                    strokeWidth="1"
                  />
                )}
                {(gridStyle === "dots" || gridStyle === "hybrid") && (
                  <circle cx="24" cy="24" r="1.5" fill={theme.gridDot} />
                )}
              </pattern>
            </defs>
            <rect width="100%" height="100%" fill={`url(#${patternId})`} />
          </svg>
        </div>
      )}

      {/* Soft optical vignette */}
      <div
        style={{
          position: "absolute",
          inset: 0,
          background: theme.vignette,
          pointerEvents: "none",
        }}
      />

      {/* Subtle cinema film grain (preloaded via Remotion <Img> + crisp 192px SVG tile) */}
      <Img
        src={asset("grain.png")}
        style={{
          position: "absolute",
          width: 1,
          height: 1,
          opacity: 0,
          pointerEvents: "none",
        }}
      />
      <div
        style={{
          position: "absolute",
          inset: 0,
          opacity: theme.grainOpacity,
          mixBlendMode: theme.grainBlend,
          pointerEvents: "none",
        }}
      >
        <svg width="100%" height="100%" style={{ display: "block" }}>
          <defs>
            <pattern
              id={grainPatternId}
              width="192"
              height="192"
              patternUnits="userSpaceOnUse"
            >
              <image href={asset("grain.png")} width="192" height="192" />
            </pattern>
          </defs>
          <rect width="100%" height="100%" fill={`url(#${grainPatternId})`} />
        </svg>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// <PulseRing> — Concentric Shockwave / Click / Impact Ring
// ---------------------------------------------------------------------------

export interface PulseRingProps {
  /** Frame clock (defaults to `useCurrentFrame()`). */
  frame?: number;
  /** Impact start frame. */
  start: number;
  /** Center X coordinate in parent space. */
  x: number;
  /** Center Y coordinate in parent space. */
  y: number;
  /** Maximum outer diameter in px (default 240). */
  size?: number;
  /** Ring stroke color (default `"#ffffff"`). */
  color?: string;
  /** Expansion duration in frames (default 24f). */
  duration?: number;
  /** Initial stroke thickness in px (default 3.5). */
  strokeWidth?: number;
  /** Render secondary inner concentric echo ring (default true). */
  double?: boolean;
}

/**
 * Crisp concentric expanding shockwave ring for beat drops, hub snaps, and macro clicks.
 */
export function PulseRing({
  frame,
  start,
  x,
  y,
  size = 240,
  color: ringColor = "#ffffff",
  duration = 24,
  strokeWidth = 3.5,
  double = true,
}: PulseRingProps) {
  const currentFrame = useCurrentFrame();
  const f = frame ?? currentFrame;
  const dur = Math.max(1, duration);
  if (f < start || f > start + dur + 6) return null;

  const p1 = portion(f, start, start + dur);
  const e1 = easeOutExpo(p1);
  const scale1 = 0.16 + 0.84 * e1;
  const opacity1 = p1 >= 1 ? 0 : Math.pow(1 - p1, 1.6) * 0.92;
  const width1 = Math.max(1, strokeWidth * (1 - 0.58 * e1));

  const p2 = double ? portion(f, start + 4, start + dur + 4) : 1;
  const e2 = easeOutQuart(p2);
  const scale2 = 0.14 + 0.64 * e2;
  const opacity2 = !double || p2 <= 0 || p2 >= 1 ? 0 : Math.pow(1 - p2, 1.75) * 0.56;

  return (
    <div
      style={{
        position: "absolute",
        left: x - size / 2,
        top: y - size / 2,
        width: size,
        height: size,
        pointerEvents: "none",
      }}
    >
      {opacity1 > 0.005 && (
        <div
          style={{
            position: "absolute",
            inset: 0,
            borderRadius: "50%",
            border: `${width1.toFixed(2)}px solid ${ringColor}`,
            opacity: opacity1,
            transform: `scale(${scale1.toFixed(4)})`,
          }}
        />
      )}
      {opacity2 > 0.005 && (
        <div
          style={{
            position: "absolute",
            inset: 0,
            borderRadius: "50%",
            border: `${Math.max(1, strokeWidth * 0.6).toFixed(2)}px solid ${ringColor}`,
            opacity: opacity2,
            transform: `scale(${scale2.toFixed(4)})`,
          }}
        />
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// <TransitionFlash> — Fast 4-8f Kinetic Light-Bloom / Shutter Impact Bridge
// ---------------------------------------------------------------------------

export interface TransitionFlashProps {
  /** Frame clock (defaults to `useCurrentFrame()`). */
  frame?: number;
  /** Peak impact frame (hits peak opacity on `at`, decays cleanly over `duration`). */
  at: number;
  /** Decay duration in frames (default 7f). */
  duration?: number;
  /** Light tint (default `"#ffffff"`). */
  color?: string;
  /** Maximum opacity at peak frame (default 0.38). */
  maxOpacity?: number;
  /** Visual profile: `"bloom"` (radial core + wash), `"shutter"` (full crisp flash), or `"flare"` (horizontal anamorphic streak + bloom). */
  mode?: "bloom" | "shutter" | "flare";
}

/**
 * Fast kinetic light-bloom / optical shutter impact bridge between beats or scene cuts.
 */
export function TransitionFlash({
  frame,
  at,
  duration = 7,
  color: flashColor = "#ffffff",
  maxOpacity = 0.38,
  mode = "bloom",
}: TransitionFlashProps) {
  const currentFrame = useCurrentFrame();
  const f = frame ?? currentFrame;
  const dur = Math.max(1, duration);
  if (f < at - 1 || f > at + dur) return null;

  let intensity = 0;
  if (f < at) {
    intensity = 0.42 * (1 - (at - f));
  } else {
    const t = portion(f, at, at + dur);
    intensity = Math.pow(1 - t, 2.15);
  }

  const alpha = clamp(maxOpacity * intensity);
  if (alpha <= 0.003) return null;

  if (mode === "shutter") {
    return (
      <AbsoluteFill
        style={{
          background: flashColor,
          opacity: alpha,
          pointerEvents: "none",
        }}
      />
    );
  }

  return (
    <AbsoluteFill style={{ pointerEvents: "none", overflow: "hidden" }}>
      {/* Full-frame soft exposure lift */}
      <AbsoluteFill
        style={{
          background: flashColor,
          opacity: alpha * 0.48,
        }}
      />
      {/* Concentric optical light bloom */}
      <div
        style={{
          position: "absolute",
          inset: 0,
          background: `radial-gradient(ellipse 72% 60% at 50% 50%, ${flashColor} 0%, transparent 74%)`,
          opacity: clamp(alpha * 1.35),
          transform: `scale(${(0.92 + 0.24 * (1 - intensity)).toFixed(4)})`,
        }}
      />
      {/* Optional horizontal anamorphic optical streak */}
      {mode === "flare" && (
        <div
          style={{
            position: "absolute",
            left: 0,
            right: 0,
            top: "50%",
            height: 6,
            transform: `translateY(-50%) scaleX(${(0.75 + 0.45 * intensity).toFixed(3)})`,
            background: `linear-gradient(90deg, transparent 0%, ${flashColor} 50%, transparent 100%)`,
            boxShadow: `0 0 42px 10px ${flashColor}`,
            opacity: clamp(alpha * 1.5),
          }}
        />
      )}
    </AbsoluteFill>
  );
}
