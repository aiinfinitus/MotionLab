/**
 * ASMNarrationSyncPlan v1 — binds NarrationTiming segments to visual
 * actions on SceneSpec elements.
 *
 * Responsibility split:
 *   NarrationTiming  → WHEN speech happens (integer ms authority)
 *   NarrationSyncPlan→ WHICH visual action belongs to which beat
 *   SceneSpec        → WHICH elements exist
 *   Timeline         → WHICH FRAMES execute actions
 *
 * A plan contains no millisecond data of its own: actions reference
 * segment ids and resolve windows at compile time.
 */

import type { AnimationEffect, AnimationParams, Easing } from "../schema/types.js";

export const SYNC_FORMAT = "ASMNarrationSyncPlan";
export const SYNC_VERSION = 1;

export const SYNC_TIMING_MODES = [
  "full_segment",
  "intro",
  "outro",
  "center",
  "fraction",
  "word_span",
] as const;

export type SyncTimingMode = (typeof SYNC_TIMING_MODES)[number];

export const SYNC_SEQUENCES = ["parallel", "sequential"] as const;
export type SyncSequence = (typeof SYNC_SEQUENCES)[number];

export interface SyncAction {
  /** SceneSpec element id — static targets allowed; animation is generated. */
  target: string;
  effect: AnimationEffect;
  /** Window inside the segment; default derives from effect (documented table). */
  mode?: SyncTimingMode;
  /** mode=fraction: 0 <= start < end <= 1 of the segment. */
  start_fraction?: number;
  end_fraction?: number;
  /** mode=word_span: inclusive word index range inside the segment. */
  word_start_index?: number;
  word_end_index?: number;
  /** Sequential bindings: relative time share (default 1). */
  weight?: number;
  easing?: Easing;
  /** Effect params; absent → inherited from the overridden spec animation. */
  params?: AnimationParams;
}

export interface SyncBinding {
  segment_id: string;
  /** parallel (default): each action gets its own window in the segment;
   *  sequential: segment interval is split by weight across actions. */
  sequence?: SyncSequence;
  actions: SyncAction[];
}

export interface NarrationSyncPlan {
  format: typeof SYNC_FORMAT;
  version: typeof SYNC_VERSION;
  /** Must equal SceneSpec.scene_id AND NarrationTiming.scene_id. */
  scene_id: string;
  /** Optional integrity pin: sha256NarrationTiming of the intended timing. */
  narration_sha256?: string;
  /** Silence inserted before narration domain (default 0). */
  lead_in_ms?: number;
  /** Hold after narration domain (default 0). */
  tail_hold_ms?: number;
  bindings: SyncBinding[];
}
