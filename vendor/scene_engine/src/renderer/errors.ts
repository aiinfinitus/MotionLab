/**
 * Renderer error taxonomy — separate from SceneSpec validation codes.
 * Messages are sanitized: logical ids/paths only, never machine paths.
 */

export const RENDER_ERROR_CODES = [
  "RENDER_VALIDATION_FAILED",
  "RENDER_THEME_NOT_FOUND",
  "RENDER_THEME_INVALID",
  "RENDER_LAYOUT_NOT_IMPLEMENTED",
  "RENDER_ASSET_NOT_FOUND",
  "RENDER_ASSET_UNSAFE",
  "RENDER_ASSET_UNREADABLE",
  "RENDER_TEXT_OVERFLOW",
  "RENDER_GEOMETRY_INVALID",
  "RENDER_BROWSER_FAILED",
  "RENDER_TIMEOUT",
  "ANIMATION_COMPILE_FAILED",
  "ANIMATION_TARGET_NOT_FOUND",
  "ANIMATION_CHANNEL_CONFLICT",
  "ANIMATION_FRAME_OUT_OF_RANGE",
  "ANIMATION_PATH_INVALID",
] as const;

export type RenderErrorCode = (typeof RENDER_ERROR_CODES)[number];

export class RenderError extends Error {
  readonly code: RenderErrorCode;
  /** Logical context (element id, slot name, asset id) — never a fs path. */
  readonly context: string;

  constructor(code: RenderErrorCode, context: string, message: string) {
    super(message);
    this.name = "RenderError";
    this.code = code;
    this.context = context;
  }
}

export function renderError(
  code: RenderErrorCode,
  context: string,
  message: string,
): RenderError {
  return new RenderError(code, context, message);
}
