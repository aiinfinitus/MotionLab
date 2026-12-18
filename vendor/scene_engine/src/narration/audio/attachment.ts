/**
 * ASMNarrationAudioAttachment v1 — creation, duration comparison, and
 * verification against real media.
 *
 * Two-level semantics (spec 61):
 *  - compareAudioToNarrationDuration is a pure status helper.
 *  - verifyNarrationAudioAttachment is strict: it rejects a MISMATCH.
 */

import type { NarrationTiming } from "../types.js";
import { validateNarrationTiming } from "../validator.js";
import { sha256NarrationTiming } from "../canonical.js";
import {
  NarrationAudioValidationError,
  type NarrationAudioIssue,
} from "./errors.js";
import { inspectNarrationAudio } from "./probe.js";
import {
  DEFAULT_AUDIO_TOLERANCE_MS,
  MAX_AUDIO_TOLERANCE_MS,
  NARRATION_AUDIO_FORMAT,
  NARRATION_AUDIO_VERSION,
  type AudioDurationComparison,
  type NarrationAudioAttachment,
} from "./types.js";
import { validateNarrationAudioAttachment } from "./validator.js";

function throwAudio(
  code: NarrationAudioIssue["code"],
  path: string,
  message: string,
): never {
  throw new NarrationAudioValidationError([{ code, path, message }]);
}

/**
 * Pure, deterministic comparison of probed audio duration against the
 * narration timing authority. Signed difference is preserved:
 * positive = audio longer than the timing document.
 */
export function compareAudioToNarrationDuration(
  audioDurationMs: number,
  narrationDurationMs: number,
  toleranceMs: number = DEFAULT_AUDIO_TOLERANCE_MS,
): AudioDurationComparison {
  const diff = audioDurationMs - narrationDurationMs;
  const abs = Math.abs(diff);
  const status =
    diff === 0 ? "MATCH" : abs <= toleranceMs ? "WITHIN_TOLERANCE" : "MISMATCH";
  return {
    status,
    audio_duration_ms: audioDurationMs,
    narration_duration_ms: narrationDurationMs,
    difference_ms: diff,
    absolute_difference_ms: abs,
    tolerance_ms: toleranceMs,
  };
}

function requireValidTiming(t: NarrationTiming): NarrationTiming {
  const r = validateNarrationTiming(t);
  if (!r.ok) {
    throw new NarrationAudioValidationError(
      r.errors.map((i) => ({
        code: "NARRATION_AUDIO_TIMING_INVALID" as const,
        path: i.path,
        message: `${i.code}: ${i.message}`,
      })),
    );
  }
  return t;
}

function checkedTolerance(toleranceMs: number | undefined): number {
  const t = toleranceMs ?? DEFAULT_AUDIO_TOLERANCE_MS;
  if (!Number.isSafeInteger(t) || t < 0 || t > MAX_AUDIO_TOLERANCE_MS) {
    throwAudio(
      "NARRATION_AUDIO_DURATION_INVALID",
      "options.tolerance_ms",
      `tolerance must be an integer in [0, ${MAX_AUDIO_TOLERANCE_MS}] ms.`,
    );
  }
  return t;
}

export interface NarrationAudioVerifyOptions {
  /** Duration tolerance in ms; default 100. */
  toleranceMs?: number;
  /** ffprobe timeout override. */
  timeoutMs?: number;
  /** Optional authoritative ffprobe binary pin. */
  expectedFfprobeSha256?: string;
}

/**
 * Create a validated attachment from a valid timing document + real media.
 * The timing object is never mutated; the file path never enters the result.
 */
export async function createNarrationAudioAttachment(
  timing: NarrationTiming,
  audioFilePath: string,
  ffprobePath: string,
  opts: { timeoutMs?: number; expectedFfprobeSha256?: string } = {},
): Promise<NarrationAudioAttachment> {
  requireValidTiming(timing);
  const insp = await inspectNarrationAudio(audioFilePath, ffprobePath, opts);
  const attachment: NarrationAudioAttachment = {
    format: NARRATION_AUDIO_FORMAT,
    version: NARRATION_AUDIO_VERSION,
    scene_id: timing.scene_id,
    narration_sha256: sha256NarrationTiming(timing),
    audio_sha256: insp.audio_sha256,
    duration_ms: insp.duration_ms,
    media: insp.media,
  };
  const valid = validateNarrationAudioAttachment(attachment);
  if (!valid.ok) throw new NarrationAudioValidationError(valid.errors);
  return attachment;
}

/** Verification result returned when all checks pass. */
export interface NarrationAudioVerification {
  ok: true;
  attachment: NarrationAudioAttachment;
  duration: AudioDurationComparison;
}

/**
 * Strict verification of an attachment against a timing document and the
 * real audio file on disk. Checks, in order:
 *   contract shape → timing validity → scene binding → timing hash pin →
 *   probed media metadata vs recorded metadata → audio byte hash →
 *   duration compatibility vs NarrationTiming.duration_ms.
 * Throws NarrationAudioValidationError on the first failure.
 */
export async function verifyNarrationAudioAttachment(
  attachment: NarrationAudioAttachment,
  timing: NarrationTiming,
  audioFilePath: string,
  ffprobePath: string,
  opts: NarrationAudioVerifyOptions = {},
): Promise<NarrationAudioVerification> {
  const shape = validateNarrationAudioAttachment(attachment);
  if (!shape.ok) throw new NarrationAudioValidationError(shape.errors);
  const a = shape.value;
  const t = requireValidTiming(timing);
  const toleranceMs = checkedTolerance(opts.toleranceMs);

  if (a.scene_id !== t.scene_id) {
    throwAudio(
      "NARRATION_AUDIO_SCENE_MISMATCH",
      "scene_id",
      "Attachment scene_id does not match the NarrationTiming scene.",
    );
  }
  if (a.narration_sha256 !== sha256NarrationTiming(t)) {
    throwAudio(
      "NARRATION_AUDIO_TIMING_HASH_MISMATCH",
      "narration_sha256",
      "Attachment was not built for this NarrationTiming identity.",
    );
  }

  const insp = await inspectNarrationAudio(audioFilePath, ffprobePath, opts);
  if (insp.audio_sha256 !== a.audio_sha256) {
    throwAudio(
      "NARRATION_AUDIO_FILE_HASH_MISMATCH",
      "audio_sha256",
      "Audio file bytes do not match the attached identity.",
    );
  }
  if (
    insp.media.container !== a.media.container ||
    insp.media.codec !== a.media.codec ||
    insp.media.sample_rate_hz !== a.media.sample_rate_hz ||
    insp.media.channels !== a.media.channels ||
    insp.duration_ms !== a.duration_ms
  ) {
    throwAudio(
      "NARRATION_AUDIO_MEDIA_MISMATCH",
      "media",
      "Probed media metadata differs from the attached recording.",
    );
  }

  const duration = compareAudioToNarrationDuration(
    insp.duration_ms,
    t.duration_ms,
    toleranceMs,
  );
  if (duration.status === "MISMATCH") {
    throwAudio(
      "NARRATION_AUDIO_DURATION_MISMATCH",
      "duration_ms",
      `Audio is ${duration.absolute_difference_ms} ms ` +
        `${duration.difference_ms > 0 ? "longer" : "shorter"} than the ` +
        "NarrationTiming duration (tolerance exceeded).",
    );
  }
  return { ok: true, attachment: a, duration };
}

/**
 * Duration-only re-verification without re-probing the file (e.g. when the
 * caller already has a fresh inspection). Enforces the same strict policy.
 */
export function verifyDurationCompatibility(
  attachmentDurationMs: number,
  timing: NarrationTiming,
  toleranceMs?: number,
): AudioDurationComparison {
  const t = requireValidTiming(timing);
  const comparison = compareAudioToNarrationDuration(
    attachmentDurationMs,
    t.duration_ms,
    checkedTolerance(toleranceMs),
  );
  if (comparison.status === "MISMATCH") {
    throwAudio(
      "NARRATION_AUDIO_DURATION_MISMATCH",
      "duration_ms",
      `Audio is ${comparison.absolute_difference_ms} ms ` +
        `${comparison.difference_ms > 0 ? "longer" : "shorter"} than the ` +
        "NarrationTiming duration (tolerance exceeded).",
    );
  }
  return comparison;
}
