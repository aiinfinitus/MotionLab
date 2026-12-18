/**
 * Video-encoder error taxonomy — sanitized: logical ids/frame numbers
 * and basenames only, never absolute machine or tool paths.
 */

export const VIDEO_ERROR_CODES = [
  "VIDEO_MANIFEST_INVALID",
  "VIDEO_FRAME_HASH_MISMATCH",
  "VIDEO_FRAME_MISSING",
  "VIDEO_FRAME_DIMENSION_MISMATCH",
  "VIDEO_PATH_UNSAFE",
  "VIDEO_OUTPUT_EXISTS",
  "VIDEO_FFMPEG_UNAVAILABLE",
  "VIDEO_FFPROBE_UNAVAILABLE",
  "VIDEO_TOOL_VERSION_MISMATCH",
  "VIDEO_ENCODER_MISSING",
  "VIDEO_ENCODE_FAILED",
  "VIDEO_TIMEOUT",
  "VIDEO_PROBE_FAILED",
  "VIDEO_CONTRACT_VIOLATION",
] as const;

export type VideoErrorCode = (typeof VIDEO_ERROR_CODES)[number];

export class VideoError extends Error {
  readonly code: VideoErrorCode;
  /** Logical context (frame index, basename) — never a fs path. */
  readonly context: string;

  constructor(code: VideoErrorCode, context: string, message: string) {
    super(message);
    this.name = "VideoError";
    this.code = code;
    this.context = context;
  }
}
