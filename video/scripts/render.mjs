import { randomUUID } from "node:crypto";
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { mkdir, readdir, rename, rm } from "node:fs/promises";
import { createRequire } from "node:module";
import path from "node:path";
import { cue, FPS, scene } from "../src/timeline.ts";

const dir = path.resolve("out");
await mkdir(dir, { recursive: true });
const job = randomUUID();
const picture = path.join(dir, `.launch-${job}-picture.mp4`);
const temp = path.join(dir, `.launch-${job}-mux.mp4`);
const master = path.join(dir, "everythingmcp-launch.mp4");
const packages = path.resolve("node_modules/@remotion");
const executable = process.platform === "win32" ? "ffmpeg.exe" : "ffmpeg";
const ffmpeg =
  (await readdir(packages))
    .filter((name) =>
      name.startsWith(`compositor-${process.platform}-${process.arch}`),
    )
    .map((name) => path.join(packages, name, executable))
    .find(existsSync) ?? executable;

// AAC spends almost no bits on the 0.150s silent breath. Budget those bits across
// the audible frames to deliver ~320 kb/s average over the 30.000s edit.
const audibleFrames = scene.end - (cue.intake - cue.silence);
const audioBitrate = Math.round((320000 * scene.end) / audibleFrames);

// Encoding the WAV directly into the final MP4 preserves the edit list through
// the last partial AAC packet and leaves the CRF 16 picture bitstream intact.
try {
  const require = createRequire(import.meta.url);
  const cli = path.join(
    path.dirname(require.resolve("@remotion/cli/package.json")),
    "remotion-cli.js",
  );
  const render = spawnSync(
    process.execPath,
    [cli, "render", "src/index.ts", "EverythingMCP-Launch", picture, "--muted"],
    { stdio: "inherit", windowsHide: true },
  );
  if (render.error) throw render.error;
  if (render.status !== 0)
    throw new Error("Could not render the Remotion picture");
  const result = spawnSync(
    ffmpeg,
    [
      "-hide_banner",
      "-loglevel",
      "error",
      "-nostdin",
      "-y",
      "-i",
      picture,
      "-i",
      "public/audio/launch-master.wav",
      "-map",
      "0:v:0",
      "-map",
      "1:a:0",
      "-c:v",
      "copy",
      "-c:a",
      "aac",
      "-aac_coder",
      "fast",
      "-b:a",
      String(audioBitrate),
      "-ar",
      "48000",
      "-t",
      String(scene.end / FPS),
      "-movflags",
      "+faststart",
      "-metadata",
      "title=EverythingMCP · All your accounts. One MCP endpoint.",
      temp,
    ],
    { stdio: "inherit", windowsHide: true },
  );
  if (result.error) throw result.error;
  if (result.status !== 0)
    throw new Error("Could not mux the picture and music");
  await rename(temp, master);
  console.log(`Master: ${master}`);
} finally {
  await rm(picture, { force: true });
  await rm(temp, { force: true });
}
