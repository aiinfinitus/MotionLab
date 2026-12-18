/**
 * Frame-capture error taxonomy — separate from render/spec codes.
 * Messages are sanitized: logical ids/frame numbers only, never
 * machine paths or browser executable paths.
 */

export const CAPTURE_ERROR_CODES = [
  "CAPTURE_BROWSER_UNAVAILABLE",
  "CAPTURE_BROWSER_VERSION_MISMATCH",
  "CAPTURE_FRAME_OUT_OF_SYNC",
  "CAPTURE_FRAME_FAILED",
  "CAPTURE_OUTPUT_EXISTS",
  "CAPTURE_OUTPUT_INVALID",
  "CAPTURE_ASSET_MISSING",
  "CAPTURE_NETWORK_ATTEMPT",
  "CAPTURE_DIMENSION_MISMATCH",
] as const;

export type CaptureErrorCode = (typeof CAPTURE_ERROR_CODES)[number];

export class CaptureError extends Error {
  readonly code: CaptureErrorCode;
  /** Logical context (frame number, element id, output dir name) — never a fs path. */
  readonly context: string;

  constructor(code: CaptureErrorCode, context: string, message: string) {
    super(message);
    this.name = "CaptureError";
    this.code = code;
    this.context = context;
  }
}
