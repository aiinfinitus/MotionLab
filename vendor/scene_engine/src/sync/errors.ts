/**
 * Stable error codes for ASMNarrationSyncPlan + sync compilation.
 * Sanitized: logical ids/values only — never filesystem paths, stacks,
 * machine data, or provider secrets.
 */

export const SYNC_ERROR_CODES = [
  "SYNC_NOT_OBJECT",
  "SYNC_TOO_LARGE",
  "SYNC_PARSE_ERROR",
  "SYNC_SCHEMA_INVALID",
  "SYNC_INVALID_FORMAT",
  "SYNC_UNSUPPORTED_VERSION",
  "SYNC_SCENE_MISMATCH",
  "SYNC_NARRATION_HASH_MISMATCH",
  "SYNC_SEGMENT_NOT_FOUND",
  "SYNC_TARGET_NOT_FOUND",
  "SYNC_EFFECT_UNSUPPORTED",
  "SYNC_MODE_PARAMS_INVALID",
  "SYNC_FRACTION_INVALID",
  "SYNC_WORD_TIMING_REQUIRED",
  "SYNC_WORD_INDEX_INVALID",
  "SYNC_WINDOW_TOO_SHORT",
  "SYNC_ACTION_CONFLICT",
  "SYNC_DUPLICATE_BINDING",
  "SYNC_NARRATION_INVALID",
] as const;

export type SyncErrorCode = (typeof SYNC_ERROR_CODES)[number];

export interface SyncIssue {
  code: SyncErrorCode;
  /** Logical path, e.g. "bindings[0].actions[1].start_fraction". */
  path: string;
  message: string;
}

export type SyncValidationResult =
  | { ok: true; value: import("./types.js").NarrationSyncPlan }
  | { ok: false; errors: SyncIssue[] };

/** Thrown by compileNarrationSync on any validation failure. */
export class SyncError extends Error {
  readonly issues: SyncIssue[];

  constructor(issues: SyncIssue[]) {
    super(issues.map((i) => `${i.code} ${i.path}: ${i.message}`).join("; "));
    this.name = "SyncError";
    this.issues = issues;
  }
}

/** Non-fatal compile diagnostics (informational, deterministic). */
export const SYNC_DIAGNOSTIC_CODES = [
  "SCENE_DURATION_OVERRIDDEN_BY_NARRATION",
] as const;

export type SyncDiagnosticCode = (typeof SYNC_DIAGNOSTIC_CODES)[number];

export interface SyncDiagnostic {
  code: SyncDiagnosticCode;
  message: string;
}
