/**
 * ASMNarrationTiming v1 — deterministic narration timing contract.
 *
 * Scene-local: all timestamps are relative to scene narration start (0 ms).
 * Canonical unit: integer milliseconds. No seconds, no floats, no frames.
 *
 * Boundary: this contract says WHEN speech occurs. It contains no element
 * ids, animation effects, layout choices, or audio file references.
 * Phase 8B binds segments to animation; Phase 8C attaches audio.
 */

export const NARRATION_FORMAT = "ASMNarrationTiming";
export const NARRATION_VERSION = 1;

export const NARRATION_SOURCES = [
  "manual",
  "tts",
  "forced_alignment",
  "imported",
] as const;

/** Provenance hint only — never affects timing semantics. */
export type NarrationSource = (typeof NARRATION_SOURCES)[number];

/** Optional word-level timing inside a segment. No id: array order is stable. */
export interface NarrationWord {
  /** Provider token — may include punctuation, contractions, Unicode. */
  text: string;
  start_ms: number;
  end_ms: number;
}

/**
 * A semantic narration beat. NOT required to equal a sentence, TTS request,
 * subtitle, or audio chunk — it is the unit Phase 8B binds to animation.
 */
export interface NarrationSegment {
  id: string;
  start_ms: number;
  end_ms: number;
  /** Optional spoken text. Not interpreted; Unicode allowed. */
  text?: string;
  /** Optional word-level timing, contained within [start_ms, end_ms). */
  words?: NarrationWord[];
}

export interface NarrationTiming {
  format: typeof NARRATION_FORMAT;
  version: typeof NARRATION_VERSION;
  /** Safe stable id compatible with SceneSpec scene_id conventions. */
  scene_id: string;
  /** Full narration domain: leading silence + speech + pauses + trailing. */
  duration_ms: number;
  /** BCP-47-like tag, e.g. "en-US", "pt-BR". */
  language?: string;
  source?: NarrationSource;
  segments: NarrationSegment[];
}
