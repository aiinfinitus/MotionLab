/**
 * Real media probe for narration audio via the audited ffprobe toolchain.
 *
 * - argv-array spawn only (shell:false) — inherited from video/ffmpeg-tool.
 * - Explicit ffprobe path required — no PATH authority.
 * - The audio file path is runtime-only: it never enters the canonical
 *   contract, public error messages, or serialized output.
 * - Audio bytes are hashed by streaming SHA-256 — the file is never
 *   buffered whole into memory.
 */

import { createHash } from "node:crypto";
import { createReadStream } from "node:fs";

import { runProcess, validateTool } from "../../video/ffmpeg-tool.js";
import { VideoError } from "../../video/errors.js";
import {
  NarrationAudioValidationError,
  type NarrationAudioIssue,
} from "./errors.js";
import {
  MAX_AUDIO_CHANNELS,
  MAX_AUDIO_SAMPLE_RATE_HZ,
} from "./validator.js";
import { MAX_NARRATION_DURATION_MS } from "../validator.js";
import type {
  NarrationAudioInspection,
  NarrationAudioMedia,
} from "./types.js";

function throwAudio(
  code: NarrationAudioIssue["code"],
  path: string,
  message: string,
): never {
  throw new NarrationAudioValidationError([{ code, path, message }]);
}

/** Streaming SHA-256 of exact file bytes — no full-file buffering. */
export function hashFileSha256(filePath: string): Promise<string> {
  return new Promise((resolve, reject) => {
    const h = createHash("sha256");
    const s = createReadStream(filePath);
    s.on("error", () =>
      reject(
        new NarrationAudioValidationError([{
          code: "NARRATION_AUDIO_FILE_UNREADABLE",
          path: "audio",
          message: "Audio file could not be read.",
        }]),
      ),
    );
    s.on("data", (c) => h.update(c));
    s.on("end", () => resolve(h.digest("hex")));
  });
}

interface AudioProbeJson {
  streams?: Array<{
    codec_type?: string;
    codec_name?: string;
    sample_rate?: string;
    channels?: number;
    duration?: string;
  }>;
  format?: { format_name?: string; duration?: string };
}

/**
 * Strictly interpret ffprobe JSON for narration-audio policy.
 * Pure function — exported for unit tests; the subprocess call stays private
 * to inspectNarrationAudio.
 *
 * v1 stream policy: exactly one audio stream; zero video streams.
 */
export function interpretAudioProbeOutput(
  parsed: unknown,
): Omit<NarrationAudioInspection, "audio_sha256"> {
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    throwAudio(
      "NARRATION_AUDIO_PROBE_FAILED",
      "probe",
      "ffprobe returned unparseable JSON.",
    );
  }
  const j = parsed as AudioProbeJson;
  const streams = Array.isArray(j.streams) ? j.streams : [];
  const audio = streams.filter((s) => s.codec_type === "audio");
  const video = streams.filter((s) => s.codec_type === "video");

  if (video.length > 0) {
    throwAudio(
      "NARRATION_AUDIO_VIDEO_STREAM_PRESENT",
      "streams",
      "Narration media must not contain a video stream.",
    );
  }
  if (audio.length === 0) {
    throwAudio(
      "NARRATION_AUDIO_STREAM_MISSING",
      "streams",
      "No audio stream found in narration media.",
    );
  }
  if (audio.length !== 1) {
    throwAudio(
      "NARRATION_AUDIO_STREAM_COUNT_INVALID",
      "streams",
      `Expected exactly one audio stream, found ${audio.length}.`,
    );
  }
  const s = audio[0]!;

  const codec = typeof s.codec_name === "string" ? s.codec_name : "";
  if (!/^[a-z0-9_]+$/.test(codec)) {
    throwAudio(
      "NARRATION_AUDIO_CODEC_MISSING",
      "streams[0].codec_name",
      "Audio stream did not report a usable codec name.",
    );
  }
  const container =
    typeof j.format?.format_name === "string" ? j.format.format_name : "";
  if (!/^[a-z0-9_,]+$/.test(container)) {
    throwAudio(
      "NARRATION_AUDIO_CONTAINER_MISSING",
      "format.format_name",
      "ffprobe did not report a usable container name.",
    );
  }
  const rate = Number(s.sample_rate);
  if (!Number.isSafeInteger(rate) || rate <= 0 || rate > MAX_AUDIO_SAMPLE_RATE_HZ) {
    throwAudio(
      "NARRATION_AUDIO_SAMPLE_RATE_INVALID",
      "streams[0].sample_rate",
      "Audio stream did not report a sane positive sample rate.",
    );
  }
  const channels = Number(s.channels);
  if (
    !Number.isSafeInteger(channels) ||
    channels <= 0 ||
    channels > MAX_AUDIO_CHANNELS
  ) {
    throwAudio(
      "NARRATION_AUDIO_CHANNELS_INVALID",
      "streams[0].channels",
      "Audio stream did not report a sane positive channel count.",
    );
  }
  const durSec = Number(s.duration ?? j.format?.duration);
  if (!Number.isFinite(durSec) || durSec <= 0) {
    throwAudio(
      "NARRATION_AUDIO_DURATION_INVALID",
      "duration",
      "Media did not report a finite positive duration.",
    );
  }
  // Deterministic conversion policy: probed seconds -> nearest integer ms.
  const durationMs = Math.round(durSec * 1000);
  if (durationMs <= 0 || durationMs > MAX_NARRATION_DURATION_MS) {
    throwAudio(
      "NARRATION_AUDIO_DURATION_INVALID",
      "duration",
      `Probed duration ${durationMs} ms is outside the narration bound.`,
    );
  }

  const media: NarrationAudioMedia = {
    container,
    codec,
    sample_rate_hz: rate,
    channels,
  };
  return { duration_ms: durationMs, media };
}

/**
 * Inspect real narration media: ffprobe stream/format metadata + streaming
 * SHA-256 of the file bytes. Throws NarrationAudioValidationError on any
 * contract violation. The file path never appears in errors or output.
 */
export async function inspectNarrationAudio(
  audioFilePath: string,
  ffprobePath: string,
  opts: { timeoutMs?: number; expectedFfprobeSha256?: string } = {},
): Promise<NarrationAudioInspection> {
  try {
    await validateTool(ffprobePath, "ffprobe", {
      ...(opts.expectedFfprobeSha256
        ? { expectedSha256: opts.expectedFfprobeSha256 }
        : {}),
      timeoutMs: opts.timeoutMs ?? 15000,
    });
  } catch (e) {
    if (e instanceof VideoError) {
      throwAudio(
        "NARRATION_AUDIO_PROBE_FAILED",
        "ffprobe",
        "ffprobe executable unavailable or version check failed.",
      );
    }
    throw e;
  }
  const res = await runProcess(
    ffprobePath,
    [
      "-hide_banner", "-v", "error",
      "-show_entries",
      "stream=codec_type,codec_name,sample_rate,channels,duration:format=duration,format_name",
      "-of", "json",
      audioFilePath,
    ],
    { timeoutMs: opts.timeoutMs ?? 60000 },
  );
  if (res.code !== 0) {
    throwAudio(
      "NARRATION_AUDIO_PROBE_FAILED",
      "probe",
      "ffprobe could not read the narration media.",
    );
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(res.stdout);
  } catch {
    throwAudio(
      "NARRATION_AUDIO_PROBE_FAILED",
      "probe",
      "ffprobe returned unparseable JSON.",
    );
  }
  const info = interpretAudioProbeOutput(parsed);
  const audio_sha256 = await hashFileSha256(audioFilePath);
  return { ...info, audio_sha256 };
}
