/**
 * Semantic typography scale — per-role preferred/minimum sizes, readable
 * max widths and deterministic intrinsic text estimation (allocation only;
 * the browser does authoritative measurement for fitting).
 */

import type { TextRole } from "../schema/types.js";
import type { ResolvedTheme } from "./theme-resolver.js";

export interface RoleTypography {
  preferred: number;
  /** Hard floor for the shrink fit — never rendered below this. */
  min: number;
  /** Max readable line width in px at the canonical canvas. */
  maxWidth: number;
  lineHeight: number;
  weight: number;
}

/**
 * Readable-width budget per role at canonical 1920-wide canvas.
 * Body text never spans the full width — educational legibility.
 */
const MAX_WIDTH_BY_ROLE: Record<TextRole, number> = {
  title: 1400,
  subtitle: 1100,
  body: 900,
  caption: 700,
  label: 560,
  quote: 1150,
  number: 900,
};

/** Minimum renderable size per role (~55% of preferred, floor 12). */
export function roleTypography(
  theme: ResolvedTheme,
  role: TextRole,
  canvasWidth: number,
): RoleTypography {
  const base = theme.fonts[role];
  const scale = Math.max(0.5, canvasWidth / 1920);
  const preferred = base.size;
  return {
    preferred,
    min: Math.max(12, Math.round(preferred * 0.5)),
    maxWidth: Math.round(MAX_WIDTH_BY_ROLE[role] * scale),
    lineHeight: base.line_height,
    weight: base.weight,
  };
}

/**
 * Deterministic text-width estimate in px. Used ONLY for allocation
 * heuristics (column shares, lane choice). Average glyph advance for a
 * sans at weight 400 ≈ 0.52em; weight adds a small factor.
 */
export function estimateTextWidth(
  content: string,
  fontSize: number,
  weight: number,
): number {
  const longest = content.split("\n").reduce((m, l) => Math.max(m, l.length), 0);
  const weightFactor = 1 + Math.max(0, weight - 400) / 2500;
  return Math.ceil(longest * fontSize * 0.52 * weightFactor);
}

/**
 * Largest deterministic font size (descending 2px steps, ≤ cap) at which
 * `content` wraps to at most `maxLines` lines and stays within
 * `maxW` × `maxH`. Returns `fallback` when nothing fits — the browser's
 * shrink pass handles the remainder. Allocation-only estimate, same
 * model as estimateText*.
 */
export function fitTextSize(
  content: string,
  weight: number,
  lineHeight: number,
  maxW: number,
  maxH: number,
  cap: number,
  fallback: number,
  maxLines = 3,
): number {
  const w = Math.max(1, Math.floor(maxW));
  for (let s = Math.floor(cap / 2) * 2; s >= 14; s -= 2) {
    const { lines } = estimateTextHeight(content, s, weight, lineHeight, w);
    if (lines <= maxLines && Math.ceil(lines * s * lineHeight) <= maxH) {
      return s;
    }
  }
  return fallback;
}

/** Estimated rendered height for content wrapped to `width`. */
export function estimateTextHeight(
  content: string,
  fontSize: number,
  weight: number,
  lineHeight: number,
  width: number,
  maxLines?: number,
): { height: number; lines: number } {
  const estLine = estimateTextWidth(content, fontSize, weight);
  let lines = Math.max(1, Math.ceil(estLine / Math.max(1, width)));
  const hardLines = content.split("\n").length;
  lines = Math.max(lines, hardLines);
  if (maxLines !== undefined) lines = Math.min(lines, maxLines);
  return { height: Math.ceil(lines * fontSize * lineHeight), lines };
}
