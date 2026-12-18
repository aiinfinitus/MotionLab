/**
 * Narration sync compiler — the deterministic bridge:
 *
 *   SceneSpec  +  NarrationTiming  +  NarrationSyncPlan
 *        ↓ compileNarrationSync
 *   merged SceneSpec (new object; original untouched)
 *        ↓ compileTimeline (existing authority — unchanged)
 *   CompiledTimeline (frames)
 *
 * Single conversion boundary: narration ms → animation seconds happens
 * exactly once here; frame conversion stays exclusively inside the
 * existing timeline compiler (Math.round sec→frame). No ms↔frame loops,
 * no accumulated drift.
 *
 * Duration authority: the compiled scene duration is
 *   lead_in_ms + narration.duration_ms + tail_hold_ms
 * The source SceneSpec is never mutated; a mismatch is reported as the
 * diagnostic SCENE_DURATION_OVERRIDDEN_BY_NARRATION.
 *
 * Merge policy: a sync action for (target, effect) overrides the timing
 * of the target's existing same-effect animation (inheriting its params/
 * easing when the action doesn't supply them). Unbound spec animations
 * stay unchanged. Same-channel frame overlap between remaining/generated
 * animations is caught by the existing timeline conflict detection —
 * this layer never bypasses it.
 */

import type { Animation, SceneSpec } from "../schema/types.js";
import { secondsToFrame } from "../schema/validator.js";
import { EFFECT_TARGET_TYPES } from "../anim/compiler.js";

import type { NarrationTiming, NarrationSegment } from "../narration/types.js";
import { validateNarrationTiming } from "../narration/validator.js";
import { sha256NarrationTiming } from "../narration/canonical.js";

import type {
  NarrationSyncPlan,
  SyncAction,
  SyncTimingMode,
} from "./types.js";
import {
  SyncError,
  type SyncDiagnostic,
  type SyncIssue,
} from "./errors.js";
import { validateNarrationSyncPlan } from "./validator.js";

/**
 * Minimum useful action duration in ms, before frame conversion.
 * Documented, fixed table — no content-derived heuristics.
 */
export const MIN_EFFECT_DURATION_MS: Record<Animation["effect"], number> = {
  fade_in: 200,
  fade_out: 200,
  fade_up: 200,
  fade_down: 200,
  slide_left: 250,
  slide_right: 250,
  scale_in: 200,
  scale_out: 200,
  draw: 400,
  reveal: 250,
  typewriter: 400,
  count_up: 400,
  path_motion: 400,
};

/**
 * Default timing mode per effect — the documented table. Entrance-style
 * effects snap on near the segment start; progress-style effects occupy
 * the whole beat. Explicit mode in the plan always wins.
 */
export const DEFAULT_MODE_BY_EFFECT: Record<Animation["effect"], SyncTimingMode> = {
  fade_in: "intro",
  fade_out: "outro",
  fade_up: "intro",
  fade_down: "intro",
  slide_left: "intro",
  slide_right: "intro",
  scale_in: "intro",
  scale_out: "outro",
  draw: "full_segment",
  reveal: "intro",
  typewriter: "full_segment",
  count_up: "full_segment",
  path_motion: "full_segment",
};

/** intro/outro/center default span: first/last/middle 30% of a segment. */
export const SYNC_POSITIONAL_FRACTION = 0.3;

export interface SyncedAction {
  /** Deterministic id: sync:<segment_id>:<target>:<action index>. */
  id: string;
  segment_id: string;
  target: string;
  effect: Animation["effect"];
  mode: SyncTimingMode;
  /** Compiled window in narration domain (includes lead_in offset). */
  start_ms: number;
  end_ms: number;
  /** Single conversion boundary → Animation fields. */
  start_sec: number;
  duration_sec: number;
  /** Frame diagnostics via the single rounding authority (spec.fps). */
  start_frame: number;
  end_frame: number;
}

export interface NarrationSyncResult {
  /** New SceneSpec: merged animations + narration-derived duration_sec.
   *  The input spec object is never mutated. */
  scene: SceneSpec;
  actions: SyncedAction[];
  diagnostics: SyncDiagnostic[];
}

function segKey(target: string, effect: string): string {
  return `${target}${effect}`;
}

/** Window of one action inside a slice [s, e) per its timing mode. */
function actionWindow(
  action: SyncAction,
  seg: NarrationSegment,
  sliceStart: number,
  sliceEnd: number,
): { start_ms: number; end_ms: number } | SyncIssue {
  const D = sliceEnd - sliceStart;
  const mode = action.mode ?? DEFAULT_MODE_BY_EFFECT[action.effect];

  switch (mode) {
    case "full_segment":
      return { start_ms: sliceStart, end_ms: sliceEnd };
    case "intro":
    case "outro":
    case "center": {
      const d = Math.min(D, Math.max(
        MIN_EFFECT_DURATION_MS[action.effect],
        Math.round(D * SYNC_POSITIONAL_FRACTION),
      ));
      if (mode === "intro") return { start_ms: sliceStart, end_ms: sliceStart + d };
      if (mode === "outro") return { start_ms: sliceEnd - d, end_ms: sliceEnd };
      const mid = sliceStart + Math.round(D / 2);
      const s = mid - Math.floor(d / 2);
      return { start_ms: s, end_ms: s + d };
    }
    case "fraction": {
      const s = sliceStart + Math.round(D * action.start_fraction!);
      const e = sliceStart + Math.round(D * action.end_fraction!);
      return { start_ms: s, end_ms: e };
    }
    case "word_span": {
      const words = seg.words;
      if (!words || words.length === 0) {
        return {
          code: "SYNC_WORD_TIMING_REQUIRED",
          path: `segments.${seg.id}`,
          message: `Segment "${seg.id}" has no word timings for word_span.`,
        };
      }
      const ws = action.word_start_index!;
      const we = action.word_end_index!;
      if (ws >= words.length || we >= words.length) {
        return {
          code: "SYNC_WORD_INDEX_INVALID",
          path: `segments.${seg.id}.words`,
          message: `Word span [${ws},${we}] outside ${words.length} words of "${seg.id}".`,
        };
      }
      return { start_ms: words[ws]!.start_ms, end_ms: words[we]!.end_ms };
    }
  }
}

export function compileNarrationSync(
  spec: SceneSpec,
  timing: NarrationTiming,
  plan: NarrationSyncPlan,
): NarrationSyncResult {
  const errors: SyncIssue[] = [];
  const push = (code: SyncIssue["code"], path: string, message: string): void => {
    errors.push({ code, path, message });
  };

  // ── 1. plan + timing validity ──────────────────────────────────
  const planCheck = validateNarrationSyncPlan(plan);
  if (!planCheck.ok) throw new SyncError(planCheck.errors);
  const timingCheck = validateNarrationTiming(timing);
  if (!timingCheck.ok) {
    throw new SyncError([{
      code: "SYNC_NARRATION_INVALID", path: "narration",
      message: `NarrationTiming invalid: ${timingCheck.errors[0]?.code ?? "unknown"}.`,
    }]);
  }

  // ── 2. cross-document identity ─────────────────────────────────
  if (plan.scene_id !== spec.scene_id || timing.scene_id !== spec.scene_id) {
    throw new SyncError([{
      code: "SYNC_SCENE_MISMATCH", path: "scene_id",
      message: `scene_id mismatch: spec "${spec.scene_id}", timing "${timing.scene_id}", plan "${plan.scene_id}".`,
    }]);
  }
  if (plan.narration_sha256 !== undefined &&
      plan.narration_sha256 !== sha256NarrationTiming(timing)) {
    throw new SyncError([{
      code: "SYNC_NARRATION_HASH_MISMATCH", path: "narration_sha256",
      message: "narration_sha256 does not match the supplied NarrationTiming.",
    }]);
  }

  const segById = new Map(timing.segments.map((s) => [s.id, s]));
  const elById = new Map(spec.elements.map((e) => [e.id, e]));
  const leadIn = plan.lead_in_ms ?? 0;

  // ── 3. window computation per binding ──────────────────────────
  const generated: { anim: Animation; action: SyncedAction }[] = [];
  const boundKeys = new Set<string>();

  plan.bindings.forEach((b, bi) => {
    const bp = `bindings[${bi}]`;
    const seg = segById.get(b.segment_id);
    if (!seg) {
      push("SYNC_SEGMENT_NOT_FOUND", `${bp}.segment_id`,
        `Segment "${b.segment_id}" not found in NarrationTiming.`);
      return;
    }

    const sequence = b.sequence ?? "parallel";
    const segStart = seg.start_ms + leadIn;
    const segEnd = seg.end_ms + leadIn;

    // sequential: split [segStart, segEnd) by weights, integer-ms exact
    const totalW = b.actions.reduce((acc, a) => acc + (a.weight ?? 1), 0);
    const slices: { start: number; end: number }[] = [];
    let cumW = 0;
    let cursor = segStart;
    b.actions.forEach((a, ai) => {
      cumW += a.weight ?? 1;
      const end = ai === b.actions.length - 1
        ? segEnd
        : segStart + Math.round((segEnd - segStart) * (cumW / totalW));
      slices.push({ start: cursor, end });
      cursor = end;
    });

    b.actions.forEach((a, ai) => {
      const ap = `${bp}.actions[${ai}]`;
      const el = elById.get(a.target);
      if (!el) {
        push("SYNC_TARGET_NOT_FOUND", `${ap}.target`,
          `Target "${a.target}" does not exist in SceneSpec elements.`);
        return;
      }
      if (!EFFECT_TARGET_TYPES[a.effect].has(el.type)) {
        push("SYNC_EFFECT_UNSUPPORTED", `${ap}.effect`,
          `Effect "${a.effect}" cannot target element type "${el.type}".`);
        return;
      }
      const key = segKey(a.target, a.effect);
      if (boundKeys.has(key)) {
        push("SYNC_ACTION_CONFLICT", ap,
          `Target "${a.target}" effect "${a.effect}" is already bound in this plan.`);
        return;
      }
      boundKeys.add(key);

      // sequential: each action occupies its full weighted slice —
      // per-action `mode` does not apply inside sequential bindings.
      // parallel: each action resolves its mode inside the whole segment.
      const w = sequence === "sequential"
        ? { start_ms: slices[ai]!.start, end_ms: slices[ai]!.end }
        : actionWindow(a, seg, segStart, segEnd);
      if ("code" in w) {
        errors.push({ ...w, path: ap });
        return;
      }
      if (w.end_ms - w.start_ms < MIN_EFFECT_DURATION_MS[a.effect]) {
        push("SYNC_WINDOW_TOO_SHORT", ap,
          `Window [${w.start_ms},${w.end_ms}] below minimum ${MIN_EFFECT_DURATION_MS[a.effect]}ms for "${a.effect}".`);
        return;
      }

      const start_sec = w.start_ms / 1000;
      const duration_sec = (w.end_ms - w.start_ms) / 1000;
      // Deterministic id — restricted to the SceneSpec id alphabet.
      const id = `sync__${b.segment_id}__${a.target}__${ai}`;
      const anim: Animation = {
        id,
        target: a.target,
        effect: a.effect,
        start_sec,
        duration_sec,
        ...(a.easing !== undefined ? { easing: a.easing } : {}),
        ...(a.params !== undefined ? { params: a.params } : {}),
      };
      generated.push({
        anim,
        action: {
          id,
          segment_id: b.segment_id,
          target: a.target,
          effect: a.effect,
          mode: a.mode ?? DEFAULT_MODE_BY_EFFECT[a.effect],
          start_ms: w.start_ms,
          end_ms: w.end_ms,
          start_sec,
          duration_sec,
          start_frame: secondsToFrame(start_sec, spec.fps),
          end_frame: secondsToFrame(start_sec + duration_sec, spec.fps),
        },
      });
    });
  });

  if (errors.length > 0) throw new SyncError(errors);

  // ── 4. merge into a NEW spec (override same target+effect) ─────
  const genByKey = new Map(generated.map((g) => [segKey(g.anim.target, g.anim.effect), g]));
  const mergedAnimations: Animation[] = [];
  const consumed = new Set<string>();

  for (const orig of spec.animations) {
    const gen = genByKey.get(segKey(orig.target, orig.effect));
    if (gen && !consumed.has(gen.action.id)) {
      consumed.add(gen.action.id);
      const easing = gen.anim.easing ?? orig.easing;
      const params = gen.anim.params ?? orig.params;
      mergedAnimations.push({
        ...gen.anim,
        ...(easing !== undefined ? { easing } : {}),
        ...(params !== undefined ? { params } : {}),
      });
    } else {
      mergedAnimations.push(orig);
    }
  }
  for (const g of generated) {
    if (!consumed.has(g.action.id)) mergedAnimations.push(g.anim);
  }

  const totalMs = leadIn + timing.duration_ms + (plan.tail_hold_ms ?? 0);
  const durationSec = totalMs / 1000;
  const diagnostics: SyncDiagnostic[] = [];
  if (Math.abs(spec.duration_sec - durationSec) > 1e-9) {
    diagnostics.push({
      code: "SCENE_DURATION_OVERRIDDEN_BY_NARRATION",
      message: `SceneSpec duration ${spec.duration_sec}s overridden by narration authority ${durationSec}s (spec file unchanged).`,
    });
  }

  return {
    scene: { ...spec, duration_sec: durationSec, animations: mergedAnimations },
    actions: generated.map((g) => g.action),
    diagnostics,
  };
}

/** Actions bound to a narration segment (diagnostic helper). */
export function actionsForSegment(
  result: NarrationSyncResult,
  segmentId: string,
): SyncedAction[] {
  return result.actions.filter((a) => a.segment_id === segmentId);
}

/** Actions whose window covers narration time t (half-open [start,end)). */
export function actionsAtNarrationTime(
  result: NarrationSyncResult,
  ms: number,
): SyncedAction[] {
  return result.actions.filter((a) => ms >= a.start_ms && ms < a.end_ms);
}
