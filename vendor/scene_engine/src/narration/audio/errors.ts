/**
 * Stable error codes for ASMNarrationAudioAttachment.
 * Codes are part of the public contract — rename only across versions.
 * Messages are sanitized: logical paths and values only, never
 * filesystem paths, ffprobe command lines, stack traces, or machine data.
 */

export const NARRATION_AUDIO_ERROR_CODES = [
  "NARRATION_AUDIO_NOT_OBJECT",
  "NARRATION_AUDIO_TOO_LARGE",
  "NARRATION_AUDIO_PARSE_ERROR",
  "NARRATION_AUDIO_SCHEMA_INVALID",
  "NARRATION_AUDIO_INVALID_FORMAT",
  "NARRATION_AUDIO_UNSUPPORTED_VERSION",
  "NARRATION_AUDIO_SCENE_MISMATCH",
  "NARRATION_AUDIO_TIMING_INVALID",
  "NARRATION_AUDIO_TIMING_HASH_MISMATCH",
  "NARRATION_AUDIO_FILE_HASH_MISMATCH",
  "NARRATION_AUDIO_MEDIA_MISMATCH",
  "NARRATION_AUDIO_STREAM_MISSING",
  "NARRATION_AUDIO_STREAM_COUNT_INVALID",
  "NARRATION_AUDIO_VIDEO_STREAM_PRESENT",
  "NARRATION_AUDIO_DURATION_INVALID",
  "NARRATION_AUDIO_DURATION_MISMATCH",
  "NARRATION_AUDIO_SAMPLE_RATE_INVALID",
  "NARRATION_AUDIO_CHANNELS_INVALID",
  "NARRATION_AUDIO_CODEC_MISSING",
  "NARRATION_AUDIO_CONTAINER_MISSING",
  "NARRATION_AUDIO_FILE_UNREADABLE",
  "NARRATION_AUDIO_PROBE_FAILED",
] as const;

export type NarrationAudioErrorCode = (typeof NARRATION_AUDIO_ERROR_CODES)[number];

export interface NarrationAudioIssue {
  code: NarrationAudioErrorCode;
  /** Logical path, e.g. "media.sample_rate_hz". Never a filesystem path. */
  path: string;
  message: string;
}

export type NarrationAudioValidationResult =
  | {
      ok: true;
      value: import("./types.js").NarrationAudioAttachment;
    }
  | { ok: false; errors: NarrationAudioIssue[] };

/** Thrown by media/verification helpers that cannot return a result object. */
export class NarrationAudioValidationError extends Error {
  readonly issues: NarrationAudioIssue[];

  constructor(issues: NarrationAudioIssue[]) {
    super(issues.map((i) => `${i.code} ${i.path}: ${i.message}`).join("; "));
    this.name = "NarrationAudioValidationError";
    this.issues = issues;
  }
}
