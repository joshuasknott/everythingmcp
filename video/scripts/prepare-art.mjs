// Use the original marketing vectors and variable font without rasterizing the UI.
import { copyFile, mkdir, readFile, writeFile } from "node:fs/promises";
import sharp from "sharp";

await mkdir("public/brand", { recursive: true });
const names = [
  "brand",
  "gmail",
  "outlook",
  "github",
  "calendar",
  "drive",
  "codex",
  "claude",
  "antigravity",
  "devin",
  "cursor",
  "grok",
  "arrow-up-right",
];
for (const file of [
  ...names.map((n) => n + ".svg"),
  "inter-latin.woff2",
  "inter-license.txt",
  "NOTICES.txt",
]) {
  await copyFile("../marketing/assets/" + file, "public/brand/" + file);
}
// The iris is the same vector path as the sign on the signal house.
const brand = await readFile("../marketing/assets/brand.svg", "utf8");
const path = brand.match(/<path\b[^>]*\sd="([^"]+)"/)?.[1];
if (!path) throw new Error("Missing path in the brand mark");
await writeFile(
  "src/brand-path.ts",
  "// From marketing/assets/brand.svg, in its 52-unit viewBox.\nexport const brandPath = " +
    JSON.stringify(path) +
    ";\n",
);

let seed = 78431;
const grain = Buffer.alloc(192 * 192);
for (let i = 0; i < grain.length; i++) {
  seed = (Math.imul(1664525, seed) + 1013904223) >>> 0;
  grain[i] = seed >>> 24;
}
await sharp(grain, { raw: { width: 192, height: 192, channels: 1 } })
  .png()
  .toFile("public/brand/grain.png");
