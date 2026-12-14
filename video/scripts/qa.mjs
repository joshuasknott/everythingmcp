import { bundle } from "@remotion/bundler";
import {
  openBrowser,
  renderStill,
  selectComposition,
} from "@remotion/renderer";
import { mkdir, mkdtemp, readdir, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import sharp from "sharp";
import { qaFrames, FPS, scene } from "../src/timeline.ts";

const output = path.resolve("out/qa-v2");
await mkdir(output, { recursive: true });
const file = (frame) =>
  path.join(output, `frame-${String(frame).padStart(4, "0")}.png`);
const args = process.argv.slice(2);
const frames = args.length ? args.map(Number) : qaFrames;
if (!frames.every((f) => Number.isInteger(f) && f >= 0 && f < scene.end))
  throw new Error("Pass whole frame numbers within the film");

if (!args.length) {
  for (const entry of await readdir(output)) {
    if (
      (entry.startsWith("frame-") && entry.endsWith(".png")) ||
      (entry.startsWith("inspection-") && entry.endsWith(".jpg"))
    ) {
      await rm(path.join(output, entry), { force: true });
    }
  }
}

const bundleDir = await mkdtemp(path.join(tmpdir(), "everythingmcp-qa-"));
const browserExecutable = process.env.REMOTION_BROWSER_EXECUTABLE;
try {
  const serveUrl = await bundle({
    entryPoint: path.resolve("src/index.ts"),
    outDir: bundleDir,
    rspack: true,
  });
  const browser = await openBrowser("chrome", { browserExecutable });
  try {
    const context = {
      serveUrl,
      puppeteerInstance: browser,
      browserExecutable,
      logLevel: "error",
    };
    const composition = await selectComposition({
      ...context,
      id: "EverythingMCP-Launch",
    });
    for (let i = 0; i < frames.length; i += 3) {
      await Promise.all(
        frames.slice(i, i + 3).map((frame) =>
          renderStill({
            ...context,
            composition,
            frame,
            output: file(frame),
            imageFormat: "png",
          }),
        ),
      );
      console.log(
        `Checked ${Math.min(i + 3, frames.length)}/${frames.length} frames`,
      );
    }
  } finally {
    await browser.close({ silent: true });
  }
} finally {
  if (
    path.dirname(path.resolve(bundleDir)) !== path.resolve(tmpdir()) ||
    !path.basename(bundleDir).startsWith("everythingmcp-qa-")
  ) {
    throw new Error("Unexpected QA bundle path");
  }
  await rm(bundleDir, { recursive: true, force: true });
}

function timecode(f) {
  const seconds = Math.floor(f / FPS);
  return `00:${String(seconds).padStart(2, "0")}:${String(f % FPS).padStart(2, "0")}`;
}
async function sheet(numbers, cols, w, destination) {
  const h = (w * 9) / 16,
    caption = 36,
    margin = 12;
  const width = cols * (w + margin) + margin,
    height = Math.ceil(numbers.length / cols) * (h + caption + margin) + margin;
  const layers = [];
  for (const [i, f] of numbers.entries()) {
    const left = margin + (i % cols) * (w + margin),
      top = margin + Math.floor(i / cols) * (h + caption + margin);
    layers.push({
      input: await sharp(file(f)).resize(w, h).png().toBuffer(),
      left,
      top,
    });
    const label = Buffer.from(
      `<svg width="${w}" height="${caption}"><text x="4" y="25" font-family="Consolas,monospace" font-size="19" fill="#dce5ff">${timecode(f)}   /   f${f}</text></svg>`,
    );
    layers.push({ input: label, left, top: top + h });
  }
  await sharp({ create: { width, height, channels: 3, background: "#101837" } })
    .composite(layers)
    .jpeg({ quality: 93, mozjpeg: true })
    .toFile(destination);
}
if (!args.length) {
  await sheet(frames, 4, 512, "out/contact-sheet-v2.jpg");
  for (let i = 0; i < frames.length; i += 6) {
    await sheet(
      frames.slice(i, i + 6),
      2,
      672,
      path.join(output, `inspection-${1 + i / 6}.jpg`),
    );
  }
}
