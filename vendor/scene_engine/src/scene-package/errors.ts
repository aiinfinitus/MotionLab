/**
 * AnimatedScenePackage export error taxonomy — sanitized: scene ids and
 * basenames only, never absolute machine paths.
 */

export const PACKAGE_ERROR_CODES = [
  "PACKAGE_MANIFEST_INVALID",
  "PACKAGE_SCENE_ID_INVALID",
  "PACKAGE_TITLE_INVALID",
  "PACKAGE_PRODUCER_INVALID",
  "PACKAGE_SCENE_LIMIT",
  "PACKAGE_DUPLICATE_SCENE_ID",
  "PACKAGE_DUPLICATE_VIDEO",
  "PACKAGE_VIDEO_MISSING",
  "PACKAGE_VIDEO_INVALID",
  "PACKAGE_OUTPUT_EXISTS",
  "PACKAGE_PATH_UNSAFE",
  "PACKAGE_SELF_CHECK_FAILED",
  "PACKAGE_NARRATION_INVALID",
  "PACKAGE_NARRATION_MISSING",
  "PACKAGE_NARRATION_HASH_MISMATCH",
  "PACKAGE_NARRATION_DURATION_MISMATCH",
] as const;

export type PackageErrorCode = (typeof PACKAGE_ERROR_CODES)[number];

export class PackageError extends Error {
  readonly code: PackageErrorCode;
  readonly context: string;

  constructor(code: PackageErrorCode, context: string, message: string) {
    super(message);
    this.name = "PackageError";
    this.code = code;
    this.context = context;
  }
}
