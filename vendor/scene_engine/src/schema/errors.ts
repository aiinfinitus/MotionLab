/**
 * Stable semantic error codes for SceneSpec validation.
 * Codes are part of the public contract — rename only across schema versions.
 */

export const ERROR_CODES = [
  "SCHEMA_INVALID",
  "SPEC_NOT_OBJECT",
  "SPEC_TOO_LARGE",
  "SPEC_PARSE_ERROR",
  "DUPLICATE_ELEMENT_ID",
  "DUPLICATE_ANIMATION_ID",
  "DUPLICATE_ASSET_ID",
  "UNKNOWN_ELEMENT_REF",
  "UNKNOWN_ASSET_REF",
  "UNKNOWN_SLOT_NAME",
  "MISSING_REQUIRED_SLOT",
  "SLOT_MEMBERSHIP",
  "GROUP_CYCLE",
  "GROUP_DEPTH_EXCEEDED",
  "GROUP_DUPLICATE_CHILD",
  "CONNECTOR_SELF_REF",
  "TIMING_OUT_OF_BOUNDS",
  "TEXT_TOO_LONG",
  "LIMIT_EXCEEDED",
  "PATH_UNSAFE",
  "ASSET_TYPE_MISMATCH",
  "EFFECT_PARAMS",
  "CHART_DATA_MISMATCH",
  "CHART_VALUE_OUT_OF_RANGE",
] as const;

export type ErrorCode = (typeof ERROR_CODES)[number];

export interface ValidationIssue {
  code: ErrorCode;
  /** Logical spec path, e.g. "elements[3].asset_id". Never a filesystem path. */
  path: string;
  message: string;
}

export type ValidationResult =
  | { ok: true; value: import("./types.js").SceneSpec }
  | { ok: false; errors: ValidationIssue[] };
