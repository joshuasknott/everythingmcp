import type { CSSProperties } from "react";
import { color, Mark, portion, smooth } from "./design";
import { AmbientStage } from "./motion";

export const move = (frame: number, start: number, end: number) =>
  smooth(portion(frame, start, end));

export const floatText: CSSProperties = {
  fontWeight: 720,
  letterSpacing: "-0.052em",
  lineHeight: 1.03,
  color: color.white,
};

export function NavyStage({
  offset = 0,
  gridOpacity,
}: {
  offset?: number;
  gridOpacity?: number;
}) {
  return (
    <AmbientStage variant="navy" offset={offset} gridOpacity={gridOpacity} />
  );
}

export function LightCanvas({
  offset = 0,
  gridOpacity,
}: {
  offset?: number;
  gridOpacity?: number;
}) {
  return (
    <AmbientStage variant="light" offset={offset} gridOpacity={gridOpacity} />
  );
}

export function Dots({ light = false }: { light?: boolean }) {
  return (
    <span style={{ display: "flex", gap: 9 }}>
      {[0, 1, 2].map((i) => (
        <i
          key={i}
          style={{
            width: 11,
            height: 11,
            borderRadius: 8,
            background: light
              ? ["#c5d0ec", "#d4dcf3", "#e2e8f8"][i]
              : ["#7585b8", "#5a6c9e", "#445484"][i],
            boxShadow: light
              ? "inset 0 1px 0 rgba(255, 255, 255, 0.7)"
              : "inset 0 1px 0 rgba(255, 255, 255, 0.25)",
          }}
        />
      ))}
    </span>
  );
}

export function IconTile({
  id,
  size = 48,
  dark = false,
}: {
  id: string;
  size?: number;
  dark?: boolean;
}) {
  return (
    <span
      style={{
        width: size,
        height: size,
        flexShrink: 0,
        display: "grid",
        placeItems: "center",
        borderRadius: Math.round(size * 0.24),
        background: dark
          ? "linear-gradient(180deg, #1c2c66 0%, #13204e 100%)"
          : "linear-gradient(180deg, #ffffff 0%, #f6f8fe 100%)",
        border: `1.5px solid ${dark ? "rgba(116, 144, 228, 0.42)" : color.lineSoft}`,
        borderTopColor: dark ? "rgba(182, 202, 255, 0.52)" : "#e7ecf8",
        boxShadow: dark
          ? "inset 0 1px 0 rgba(220, 232, 255, 0.22), 0 4px 12px rgba(4, 10, 32, 0.36)"
          : "inset 0 1px 0 rgba(255, 255, 255, 0.95), 0 2px 8px rgba(12, 23, 68, 0.06)",
      }}
    >
      <Mark
        id={id}
        size={Math.round(size * 0.64)}
        style={
          dark && (id === "github" || id === "codex" || id === "cursor")
            ? { filter: "brightness(0) invert(1)" }
            : undefined
        }
      />
    </span>
  );
}

export const trackACard: CSSProperties = {
  background: "linear-gradient(180deg, #ffffff 0%, #fafbff 100%)",
  border: `1.5px solid ${color.line}`,
  borderTopColor: "#d5ddf4",
  borderRadius: 20,
  boxShadow:
    "inset 0 1px 0 rgba(255, 255, 255, 0.95), 0 2px 6px rgba(12, 23, 68, 0.05), 0 14px 34px rgba(12, 23, 68, 0.08), 0 34px 76px rgba(9, 17, 48, 0.13)",
};

export const glassDarkCard: CSSProperties = {
  background:
    "linear-gradient(180deg, rgba(22, 36, 88, 0.94) 0%, rgba(12, 21, 56, 0.97) 100%)",
  border: "1.5px solid rgba(114, 142, 226, 0.30)",
  borderTopColor: "rgba(190, 210, 255, 0.50)",
  borderRadius: 22,
  boxShadow:
    "inset 0 1px 0 rgba(224, 234, 255, 0.24), 0 8px 24px rgba(3, 7, 24, 0.42), 0 32px 84px rgba(3, 7, 24, 0.64)",
};

export const glassCobaltCard: CSSProperties = {
  background:
    "linear-gradient(180deg, rgba(255, 255, 255, 0.17) 0%, rgba(255, 255, 255, 0.08) 100%)",
  border: "1.5px solid rgba(255, 255, 255, 0.28)",
  borderTopColor: "rgba(255, 255, 255, 0.54)",
  borderRadius: 20,
  boxShadow:
    "inset 0 1px 0 rgba(255, 255, 255, 0.34), 0 16px 42px rgba(6, 15, 68, 0.28)",
};
