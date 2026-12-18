/**
 * Stable error codes for the narration adapter layer.
 * Messages are sanitized: provider internals, URLs, request ids, API keys,
 * and filesystem paths never appear in public errors.
 */

export const NARRATION_ADAPTER_ERROR_CODES = [
  "NARRATION_ADAPTER_SCRIPT_INVALID",
  "NARRATION_ADAPTER_UNSUPPORTED_CAPABILITY",
  "NARRATION_ADAPTER_UNSUPPORTED_LANGUAGE",
  "NARRATION_ADAPTER_INVALID_RESULT",
  "NARRATION_ADAPTER_AUDIO_MISSING",
  "NARRATION_ADAPTER_TIMING_MISSING",
  "NARRATION_ADAPTER_TIME_INVALID",
  "NARRATION_ADAPTER_UNIT_INVALID",
  "NARRATION_ADAPTER_SEGMENT_MAPPING_FAILED",
  "NARRATION_ADAPTER_WORD_TIMING_INVALID",
  "NARRATION_ADAPTER_DURATION_MISMATCH",
  "NARRATION_ADAPTER_PROVIDER_ERROR",
  "NARRATION_ADAPTER_ABORTED",
] as const;

export type NarrationAdapterErrorCode =
  (typeof NARRATION_ADAPTER_ERROR_CODES)[number];

export interface NarrationAdapterIssue {
  code: NarrationAdapterErrorCode;
  /** Logical path, e.g. "segments[1].start". Never a filesystem path. */
  path: string;
  message: string;
}

export type NarrationAdapterValidationResult<T> =
  | { ok: true; value: T }
  | { ok: false; errors: NarrationAdapterIssue[] };

/** Thrown by adapter pipeline steps that cannot return a result object. */
export class NarrationAdapterError extends Error {
  readonly issues: NarrationAdapterIssue[];

  constructor(issues: NarrationAdapterIssue[]) {
    super(issues.map((i) => `${i.code} ${i.path}: ${i.message}`).join("; "));
    this.name = "NarrationAdapterError";
    this.issues = issues;
  }
}
