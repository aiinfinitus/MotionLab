/**
 * Stable error codes for ASMNarrationTiming validation.
 * Codes are part of the public contract — rename only across versions.
 * Messages are sanitized: logical paths and values only, never
 * filesystem paths, stack traces, machine data, or provider secrets.
 */

export const NARRATION_ERROR_CODES = [
  "NARRATION_NOT_OBJECT",
  "NARRATION_TOO_LARGE",
  "NARRATION_PARSE_ERROR",
  "NARRATION_SCHEMA_INVALID",
  "NARRATION_INVALID_FORMAT",
  "NARRATION_UNSUPPORTED_VERSION",
  "NARRATION_DURATION_INVALID",
  "NARRATION_SEGMENTS_EMPTY",
  "NARRATION_SEGMENT_DUPLICATE_ID",
  "NARRATION_SEGMENT_OUT_OF_BOUNDS",
  "NARRATION_SEGMENT_ZERO_LENGTH",
  "NARRATION_SEGMENT_UNSORTED",
  "NARRATION_SEGMENT_OVERLAP",
  "NARRATION_WORD_OUT_OF_BOUNDS",
  "NARRATION_WORD_ZERO_LENGTH",
  "NARRATION_WORD_UNSORTED",
  "NARRATION_WORD_OVERLAP",
  "NARRATION_TEXT_EMPTY",
] as const;

export type NarrationErrorCode = (typeof NARRATION_ERROR_CODES)[number];

export interface NarrationIssue {
  code: NarrationErrorCode;
  /** Logical path, e.g. "segments[2].words[0].start_ms". Never a fs path. */
  path: string;
  message: string;
}

export type NarrationValidationResult =
  | { ok: true; value: import("./types.js").NarrationTiming }
  | { ok: false; errors: NarrationIssue[] };

/** Thrown by helpers that cannot return a result object (e.g. file writer). */
export class NarrationValidationError extends Error {
  readonly issues: NarrationIssue[];

  constructor(issues: NarrationIssue[]) {
    super(issues.map((i) => `${i.code} ${i.path}: ${i.message}`).join("; "));
    this.name = "NarrationValidationError";
    this.issues = issues;
  }
}
