/**
 * Dev CLI — deterministic video encoding of a captured frame sequence.
 *
 *   npm run encode:video -- <sequenceDir> --out scene.mp4
 *     [--ffmpeg <path>] [--ffprobe <path>] [--overwrite]
 *
 * Tool paths: explicit flags, or env ASM_SCENE_FFMPEG / ASM_SCENE_FFPROBE.
 * No PATH fallback. No shell. Video-only H.264 MP4.
 */

import { resolve } from "node:path";

import { encodeFrameSequence } from "../video/encoder.js";
import { VideoError } from "../video/errors.js";

function arg(flag: string): string | undefined {
  const i = process.argv.indexOf(flag);
  return i >= 0 ? process.argv[i + 1] : undefined;
}

async function main(): Promise<number> {
  const seqDir = process.argv[2];
  const outPath = arg("--out");
  const ffmpegPath = arg("--ffmpeg") ?? process.env.ASM_SCENE_FFMPEG;
  const ffprobePath = arg("--ffprobe") ?? process.env.ASM_SCENE_FFPROBE;
  const overwrite = process.argv.includes("--overwrite");

  if (!seqDir || seqDir.startsWith("--") || !outPath) {
    console.error(
      "usage: npm run encode:video -- <sequenceDir> --out <file.mp4> " +
      "[--ffmpeg <path>] [--ffprobe <path>] [--overwrite]");
    return 2;
  }
  if (!ffmpegPath || !ffprobePath) {
    console.error(
      "tool paths required: --ffmpeg/--ffprobe flags or " +
      "ASM_SCENE_FFMPEG/ASM_SCENE_FFPROBE env vars");
    return 2;
  }

  try {
    const t = performance.now();
    const r = await encodeFrameSequence(resolve(seqDir), resolve(outPath), {
      ffmpegPath, ffprobePath, overwrite,
    });
    console.log(`profile       ${r.profile}`);
    console.log(`output        ${r.outputPath}`);
    console.log(`codec         ${r.codec}/${r.pixelFormat}`);
    console.log(`canvas        ${r.width}x${r.height}`);
    console.log(`fps           ${r.fps}`);
    console.log(`frames        ${r.frameCount}`);
    console.log(`duration      ${r.durationSec}s`);
    console.log(`encode        ${(r.timings.encodeMs / 1000).toFixed(1)}s`);
    console.log(`sha256        ${r.videoSha256}`);
    if (r.videoManifestPath) console.log(`video manifest ${r.videoManifestPath}`);
    console.log(`wall          ${((performance.now() - t) / 1000).toFixed(1)}s`);
    return 0;
  } catch (e) {
    if (e instanceof VideoError) {
      console.error(`${e.name} ${e.code}: ${e.message}`);
      return 1;
    }
    throw e;
  }
}

process.exitCode = await main();
