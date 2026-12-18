/**
 * Phase 5 — deterministic video encoding.
 *
 * Consumes a validated ASMFrameSequence v1 directory (manifest.json +
 * frames/ + frames.sha256) and produces a video-only H.264/yuv420p MP4
 * via a pinned FFmpeg subprocess.
 *
 * Strict boundary: the encoder never opens a SceneSpec, never renders
 * HTML, never launches a browser, never touches the timeline. PNG
 * sequence → FFmpeg → MP4. Nothing else.
 *
 * Determinism contract:
 *  - argv-array spawn, shell:false, explicit tool paths only
 *  - every source PNG hash re-validated before encode
 *  - -bitexact + -map_metadata -1 suppress nondeterministic metadata
 *  - atomic-ish staging: encode to <out>.encode.__tmp__*.mp4, probe,
 *    then promote; a failed encode never leaves a final .mp4
 *  - deterministic video-manifest.json (ASMEncodedVideo v1) alongside
 */

import { createHash, randomUUID } from "node:crypto";
import {
  existsSync, readFileSync, renameSync, rmSync, writeFileSync,
} from "node:fs";
import { join, resolve, basename, sep } from "node:path";

import { pngDimensions } from "../capture/frame-sequence.js";
import { VideoError } from "./errors.js";
import { requireLibx264, runProcess, validateTool } from "./ffmpeg-tool.js";
import { assertProbeContract, probeVideo, type VideoProbe } from "./probe.js";

/** Canonical encode contract — versioned profile id. */
export const ENCODE_PROFILE_ID = "asm-h264-v1";
export const VIDEO_MANIFEST_FORMAT = "ASMEncodedVideo";
export const VIDEO_MANIFEST_VERSION = 1;

/** Profile: libx264 medium/CRF18, yuv420p, bt709 tv, CFR, +faststart, GOP=2*fps. */
const PROFILE = {
  codec: "libx264",
  preset: "medium",
  crf: 18,
  pixFmt: "yuv420p",
} as const;

export interface EncodeFrameSequenceOptions {
  ffmpegPath: string;
  ffprobePath: string;
  /** Default FAIL when output exists. */
  overwrite?: boolean;
  /** Authoritative fingerprint pins (optional but recommended). */
  expectedFfmpegSha256?: string;
  expectedFfprobeSha256?: string;
  /** Default: 60s + 300ms/frame — generous ceiling, finite. */
  timeoutMs?: number;
  /** Write <output>.manifest.json (ASMEncodedVideo v1). Default true. */
  writeVideoManifest?: boolean;
  signal?: AbortSignal;
}

export interface EncodedVideoManifest {
  format: typeof VIDEO_MANIFEST_FORMAT;
  version: typeof VIDEO_MANIFEST_VERSION;
  profile: typeof ENCODE_PROFILE_ID;
  source_manifest_sha256: string;
  video_file: string; // basename only — deterministic identity
  video_sha256: string;
  fps: number;
  width: number;
  height: number;
  frame_count: number;
  duration_sec: number;
  codec: string;
  pixel_format: string;
}

export interface EncodeResult {
  outputPath: string;
  profile: string;
  fps: number;
  width: number;
  height: number;
  frameCount: number;
  durationSec: number;
  codec: string;
  pixelFormat: string;
  videoSha256: string;
  sourceManifestSha256: string;
  probe: VideoProbe;
  videoManifestPath?: string;
  timings: { encodeMs: number; probeMs: number; validateMs: number };
}

interface SequenceManifest {
  format?: string;
  version?: number;
  scene_id?: string;
  fps?: number;
  width?: number;
  height?: number;
  total_frames?: number;
  frames?: { index?: number; file?: string; sha256?: string }[];
}

function sha256Buf(b: Buffer) {
  return createHash("sha256").update(b).digest("hex");
}

/** Resolve a manifest-relative frame path; reject traversal/escape. */
function framePath(root: string, rel: string): string {
  const p = resolve(root, rel);
  const framesRoot = resolve(root, "frames") + sep;
  if (!p.startsWith(framesRoot)) {
    throw new VideoError(
      "VIDEO_PATH_UNSAFE", basename(rel),
      `Frame path escapes the sequence frames/ directory: ${basename(rel)}`);
  }
  return p;
}

export async function encodeFrameSequence(
  sequenceDir: string,
  outputPath: string,
  options: EncodeFrameSequenceOptions,
): Promise<EncodeResult> {
  const t0 = performance.now();
  const root = resolve(sequenceDir);

  // ── 1. tool validation (explicit paths, no PATH fallback) ──
  const ffmpeg = await validateTool(options.ffmpegPath, "ffmpeg", {
    ...(options.expectedFfmpegSha256
      ? { expectedSha256: options.expectedFfmpegSha256 } : {}),
  });
  const ffprobe = await validateTool(options.ffprobePath, "ffprobe", {
    ...(options.expectedFfprobeSha256
      ? { expectedSha256: options.expectedFfprobeSha256 } : {}),
  });
  await requireLibx264(ffmpeg.path);

  // ── 2. manifest validation ──
  const manifestPath = join(root, "manifest.json");
  if (!existsSync(manifestPath)) {
    throw new VideoError(
      "VIDEO_MANIFEST_INVALID", "manifest.json",
      "Sequence directory lacks manifest.json.");
  }
  const manifestRaw = readFileSync(manifestPath, "utf8");
  const sourceManifestSha256 = sha256Buf(Buffer.from(manifestRaw, "utf8"));
  let m: SequenceManifest;
  try {
    m = JSON.parse(manifestRaw) as SequenceManifest;
  } catch {
    throw new VideoError(
      "VIDEO_MANIFEST_INVALID", "manifest.json", "manifest.json is not valid JSON.");
  }
  const bad = (ctx: string, msg: string): never => {
    throw new VideoError("VIDEO_MANIFEST_INVALID", ctx, msg);
  };
  if (m.format !== "ASMFrameSequence") bad("format", `format != ASMFrameSequence`);
  if (m.version !== 1) bad("version", `unsupported version ${String(m.version)}`);
  if (!m.fps || m.fps <= 0 || !Number.isInteger(m.fps)) bad("fps", "invalid fps");
  if (!m.width || !m.height || !Number.isInteger(m.width) || !Number.isInteger(m.height)) {
    bad("geometry", "invalid dimensions");
  }
  if (!m.total_frames || !Number.isInteger(m.total_frames) || m.total_frames <= 0) {
    bad("total_frames", "zero/invalid frame count");
  }
  const fps = m.fps!, W = m.width!, H = m.height!, N = m.total_frames!;
  if (!Array.isArray(m.frames) || m.frames.length !== N) {
    bad("frames", `manifest lists ${m.frames?.length ?? 0} frames, expected ${N}`);
  }

  // ── 3. frame integrity: contiguous, sandboxed, exact dims, hash ok ──
  for (let i = 0; i < N; i++) {
    const rec = m.frames![i]!;
    if (rec.index !== i) bad("frames", `non-contiguous index at position ${i}`);
    if (typeof rec.file !== "string" || typeof rec.sha256 !== "string") {
      bad("frames", `frame ${i}: missing file/sha256 fields`);
    }
    const p = framePath(root, rec.file!);
    if (!existsSync(p)) {
      throw new VideoError(
        "VIDEO_FRAME_MISSING", `frame ${i}`, `Frame ${i} file missing.`);
    }
    const png = readFileSync(p);
    if (sha256Buf(png) !== rec.sha256) {
      throw new VideoError(
        "VIDEO_FRAME_HASH_MISMATCH", `frame ${i}`,
        `Frame ${i}: SHA-256 does not match manifest — refusing to encode a tampered sequence.`);
    }
    const dim = pngDimensions(png);
    if (dim.width !== W || dim.height !== H) {
      throw new VideoError(
        "VIDEO_FRAME_DIMENSION_MISMATCH", `frame ${i}`,
        `Frame ${i}: ${dim.width}x${dim.height} != ${W}x${H}.`);
    }
  }

  // ── 4. output safety ──
  const outResolved = resolve(outputPath);
  if (outResolved.startsWith(root + sep)) {
    throw new VideoError(
      "VIDEO_PATH_UNSAFE", basename(outputPath),
      "Output path inside the source sequence directory is not allowed.");
  }
  if (existsSync(outResolved) && !options.overwrite) {
    throw new VideoError(
      "VIDEO_OUTPUT_EXISTS", basename(outputPath),
      "Output MP4 already exists (pass overwrite to replace).");
  }

  // ── 5. atomic encode to tmp ──
  const tmpOut = `${outResolved}.encode.__tmp__${randomUUID().slice(0, 8)}.mp4`;
  const framesPattern = join(root, "frames", "frame-%06d.png");
  const gop = Math.round(fps * 2);
  const argv = [
    "-hide_banner", "-nostdin", "-v", "warning", "-stats",
    "-framerate", String(fps),
    "-start_number", "0",
    "-i", framesPattern,
    "-map", "0:v",
    "-frames:v", String(N),
    "-fps_mode", "cfr",
    "-c:v", PROFILE.codec,
    "-preset", PROFILE.preset,
    "-crf", String(PROFILE.crf),
    "-pix_fmt", PROFILE.pixFmt,
    "-colorspace", "bt709", "-color_primaries", "bt709",
    "-color_trc", "bt709", "-color_range", "tv",
    "-g", String(gop),
    "-movflags", "+faststart",
    "-map_metadata", "-1", "-bitexact",
    "-an",
    tmpOut,
  ];
  const timeoutMs = options.timeoutMs ?? Math.max(60_000, 30_000 + N * 300);
  const encodeStart = performance.now();
  const res = await runProcess(ffmpeg.path, argv, {
    timeoutMs, ...(options.signal ? { signal: options.signal } : {}),
  });
  const encodeMs = performance.now() - encodeStart;

  if (res.timedOut || res.signal) {
    rmSync(tmpOut, { force: true });
    throw new VideoError(
      "VIDEO_TIMEOUT", `${N} frames`,
      `FFmpeg encode exceeded ${timeoutMs}ms ceiling or was aborted.`);
  }
  if (res.code !== 0) {
    rmSync(tmpOut, { force: true });
    const tail = res.stderr.trim().split("\n").slice(-3).join(" | ")
      .replace(/[A-Za-z]:[\\/][^\s"']*/g, "<path>");
    throw new VideoError(
      "VIDEO_ENCODE_FAILED", "ffmpeg",
      `FFmpeg exited ${res.code}: ${tail || "no diagnostics"}`);
  }
  // ── 6. probe + contract validation ──
  const probeStart = performance.now();
  const probe = await probeVideo(ffprobe.path, tmpOut, {});
  assertProbeContract(probe, { fps, width: W, height: H, totalFrames: N });
  const probeMs = performance.now() - probeStart;

  // ── 7. promote ──
  if (existsSync(outResolved)) rmSync(outResolved, { force: true }); // overwrite verified staging
  renameSync(tmpOut, outResolved);
  const videoSha256 = sha256Buf(readFileSync(outResolved));

  // ── 8. deterministic video manifest ──
  let videoManifestPath: string | undefined;
  if (options.writeVideoManifest !== false) {
    const vm: EncodedVideoManifest = {
      format: VIDEO_MANIFEST_FORMAT,
      version: VIDEO_MANIFEST_VERSION,
      profile: ENCODE_PROFILE_ID,
      source_manifest_sha256: sourceManifestSha256,
      video_file: basename(outResolved),
      video_sha256: videoSha256,
      fps,
      width: W,
      height: H,
      frame_count: N,
      duration_sec: N / fps,
      codec: "h264",
      pixel_format: PROFILE.pixFmt,
    };
    videoManifestPath = `${outResolved}.manifest.json`;
    writeFileSync(videoManifestPath, JSON.stringify(vm, null, 2) + "\n");
  }

  return {
    outputPath: outResolved,
    profile: ENCODE_PROFILE_ID,
    fps, width: W, height: H,
    frameCount: N,
    durationSec: N / fps,
    codec: "h264",
    pixelFormat: PROFILE.pixFmt,
    videoSha256,
    sourceManifestSha256,
    probe,
    ...(videoManifestPath ? { videoManifestPath } : {}),
    timings: { encodeMs, probeMs, validateMs: encodeStart - t0 },
  };
}
