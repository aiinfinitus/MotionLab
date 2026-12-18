/**
 * Property channels + effect→channel mapping + composition rules.
 *
 * Composition model:
 * - Channels are independent axes; cross-channel overlaps always compose.
 * - Within one channel, the value at frame f comes from the segment
 *   covering f; before the first animation the channel holds that
 *   animation's initial value; between/after animations it holds the
 *   last animation's final value (sequential hold semantics).
 * - Two animations overlapping on the SAME channel for the SAME target
 *   are rejected at compile time (ANIMATION_CHANNEL_CONFLICT).
 * - DOM nesting composes ancestor channels (group opacity multiplies,
 *   transforms stack) — documented, deterministic.
 */

import type { AnimationEffect } from "../schema/types.js";

export type Channel =
  | "opacity"
  | "translateX"
  | "translateY"
  | "scale"
  | "reveal"
  | "draw"
  | "text"
  | "numeric"
  | "path";

export const EFFECT_CHANNELS: Record<AnimationEffect, readonly Channel[]> = {
  fade_in: ["opacity"],
  fade_out: ["opacity"],
  fade_up: ["opacity", "translateY"],
  fade_down: ["opacity", "translateY"],
  slide_left: ["translateX"],
  slide_right: ["translateX"],
  scale_in: ["scale"],
  scale_out: ["scale"],
  draw: ["draw"],
  reveal: ["reveal"],
  typewriter: ["text"],
  count_up: ["numeric"],
  path_motion: ["path"],
};

export interface ChannelRange {
  /** Value at progress 0 (before start). */
  from: number;
  /** Value at progress 1 (after end). */
  to: number;
}

/** Engine default travel distance for fade_up/down + slides. */
export const DEFAULT_DISTANCE_PX = 60;
/** scale_in/out default counter-scale. */
export const DEFAULT_SCALE_FROM = 0.8;
