/**
 * Pure timing helpers for ASMNarrationTiming.
 *
 * All queries are deterministic and clock-free. Segment intervals are
 * half-open [start_ms, end_ms): at t === end_ms a segment is no longer
 * active; the next segment begins exactly at its start_ms. The valid
 * query domain is 0 <= t <= duration_ms (the endpoint itself is silence).
 */

import type {
  NarrationSegment,
  NarrationTiming,
} from "./types.js";

/**
 * Seconds → canonical integer milliseconds.
 * Documented quantization: nearest integer, halves rounded up
 * (Math.round). Sub-ms input (e.g. provider float seconds) is quantized
 * deterministically; callers must handle collisions — v1 core accepts
 * only valid integer timings.
 */
export function secondsToMs(seconds: number): number {
  if (!Number.isFinite(seconds)) {
    throw new RangeError("secondsToMs requires a finite number.");
  }
  return Math.round(seconds * 1000);
}

/** Integer ms → seconds (display/diagnostic only; ms remains canonical). */
export function msToSeconds(ms: number): number {
  return ms / 1000;
}

export function segmentDurationMs(segment: NarrationSegment): number {
  return segment.end_ms - segment.start_ms;
}

/**
 * Deterministic segment id helper: beat-001, beat-002, ...
 * Caller-supplied or index-derived — never random.
 */
export function makeSegmentId(index: number, prefix = "beat"): string {
  return `${prefix}-${String(index + 1).padStart(3, "0")}`;
}

export function getSegmentById(
  timing: NarrationTiming,
  id: string,
): NarrationSegment | undefined {
  return timing.segments.find((s) => s.id === id);
}

/**
 * Active segment at time t under half-open semantics [start, end).
 * Returns undefined for gaps and for t outside [0, duration_ms].
 * Segments are validated sorted + non-overlapping, so binary search is
 * deterministic.
 */
export function segmentAtTime(
  timing: NarrationTiming,
  t: number,
): NarrationSegment | undefined {
  if (!Number.isSafeInteger(t) || t < 0 || t > timing.duration_ms) return undefined;
  let lo = 0;
  let hi = timing.segments.length - 1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    const s = timing.segments[mid]!;
    if (t < s.start_ms) hi = mid - 1;
    else if (t >= s.end_ms) lo = mid + 1;
    else return s;
  }
  return undefined;
}

/** Segments overlapping the half-open range [startMs, endMs). */
export function segmentsInRange(
  timing: NarrationTiming,
  startMs: number,
  endMs: number,
): NarrationSegment[] {
  return timing.segments.filter(
    (s) => s.start_ms < endMs && s.end_ms > startMs,
  );
}

/** Silence before a segment: [previous end (or 0), segment start). */
export function gapBeforeMs(timing: NarrationTiming, index: number): number {
  const s = timing.segments[index];
  if (!s) return 0;
  const prevEnd = index === 0 ? 0 : timing.segments[index - 1]!.end_ms;
  return Math.max(0, s.start_ms - prevEnd);
}

/** Silence after a segment: [segment end, next start (or duration)). */
export function gapAfterMs(timing: NarrationTiming, index: number): number {
  const s = timing.segments[index];
  if (!s) return 0;
  const nextStart =
    index === timing.segments.length - 1
      ? timing.duration_ms
      : timing.segments[index + 1]!.start_ms;
  return Math.max(0, nextStart - s.end_ms);
}

export interface NarrationPause {
  start_ms: number;
  end_ms: number;
  duration_ms: number;
}

/**
 * All silence regions inside [0, duration_ms]: leading silence, inter-
 * segment pauses, trailing silence. Purely diagnostic — Phase 8B decides
 * how pauses become holds/transitions.
 */
export function narrationPauses(timing: NarrationTiming): NarrationPause[] {
  const pauses: NarrationPause[] = [];
  let cursor = 0;
  for (const s of timing.segments) {
    if (s.start_ms > cursor) {
      pauses.push({
        start_ms: cursor,
        end_ms: s.start_ms,
        duration_ms: s.start_ms - cursor,
      });
    }
    cursor = s.end_ms;
  }
  if (cursor < timing.duration_ms) {
    pauses.push({
      start_ms: cursor,
      end_ms: timing.duration_ms,
      duration_ms: timing.duration_ms - cursor,
    });
  }
  return pauses;
}

export interface NarrationCoverage {
  segment_count: number;
  word_count: number;
  speech_ms: number;
  silence_ms: number;
  /** speech_ms / duration_ms — deterministic IEEE ratio, diagnostic only. */
  coverage_ratio: number;
}

export function narrationCoverage(timing: NarrationTiming): NarrationCoverage {
  const speech = timing.segments.reduce(
    (acc, s) => acc + segmentDurationMs(s),
    0,
  );
  const words = timing.segments.reduce(
    (acc, s) => acc + (s.words?.length ?? 0),
    0,
  );
  return {
    segment_count: timing.segments.length,
    word_count: words,
    speech_ms: speech,
    silence_ms: timing.duration_ms - speech,
    coverage_ratio: speech / timing.duration_ms,
  };
}

export type NarrationSceneDurationRelation =
  | "equal"
  | "narration_shorter"
  | "narration_longer";

/**
 * Diagnostic only: compare narration domain to a SceneSpec duration_sec.
 * Pure — never mutates the scene. tolerance_ms defaults to exact match.
 * No frame math here; frame conversion is Phase 8B's timeline authority.
 */
export function compareNarrationToSceneDuration(
  narrationMs: number,
  sceneDurationSec: number,
  toleranceMs = 0,
): NarrationSceneDurationRelation {
  const sceneMs = Math.round(sceneDurationSec * 1000);
  const delta = narrationMs - sceneMs;
  if (Math.abs(delta) <= toleranceMs) return "equal";
  return delta < 0 ? "narration_shorter" : "narration_longer";
}
