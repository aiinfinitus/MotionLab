/**
 * Pure normalization: transient provider timing → NarrationTiming v1 shape.
 *
 * Deterministic and side-effect free. Output is validated by the existing
 * validateNarrationTiming authority — this module only converts units and
 * re-associates provider timing with ASM script segments.
 *
 * Segment association is deterministic, in priority order:
 *   1. explicit segment_id
 *   2. explicit segment_index
 *   3. positional order — only when provider segment count equals script
 *      segment count (unambiguous)
 * No text-guessing, no fuzzy matching.
 */

import { NarrationAdapterError } from "./errors.js";
import type {
  NarrationScript,
  ProviderTimeUnit,
  ProviderTimingResult,
} from "./types.js";
import type { NarrationSegment, NarrationWord } from "../types.js";

function fail(
  code:
    | "NARRATION_ADAPTER_INVALID_RESULT"
    | "NARRATION_ADAPTER_TIMING_MISSING"
    | "NARRATION_ADAPTER_TIME_INVALID"
    | "NARRATION_ADAPTER_UNIT_INVALID"
    | "NARRATION_ADAPTER_SEGMENT_MAPPING_FAILED"
    | "NARRATION_ADAPTER_WORD_TIMING_INVALID",
  path: string,
  message: string,
): never {
  throw new NarrationAdapterError([{ code, path, message }]);
}

function unitScale(unit: ProviderTimeUnit, sampleRateHz?: number): number {
  switch (unit) {
    case "milliseconds":
      return 1;
    case "seconds":
      return 1000;
    case "samples": {
      if (
        !Number.isSafeInteger(sampleRateHz) ||
        sampleRateHz === undefined ||
        sampleRateHz <= 0
      ) {
        fail(
          "NARRATION_ADAPTER_UNIT_INVALID",
          "timing.sample_rate_hz",
          "sample-unit timing requires a positive integer sample_rate_hz.",
        );
      }
      return 1000 / (sampleRateHz as number);
    }
    default:
      fail(
        "NARRATION_ADAPTER_UNIT_INVALID",
        "timing.unit",
        "Unsupported provider time unit.",
      );
  }
}

/** Provider value → integer ms (nearest). Negative/NaN/Infinity rejected. */
function toMs(v: number, scale: number, path: string): number {
  if (typeof v !== "number" || !Number.isFinite(v) || v < 0) {
    fail(
      "NARRATION_ADAPTER_TIME_INVALID",
      path,
      "Provider time must be a finite, non-negative number.",
    );
  }
  return Math.round(v * scale);
}

function normalizeWords(
  words: ProviderTimingResult["segments"][number]["words"],
  scale: number,
  segStart: number,
  segEnd: number,
  path: string,
): NarrationWord[] | undefined {
  if (words === undefined) return undefined;
  if (!Array.isArray(words)) {
    fail("NARRATION_ADAPTER_WORD_TIMING_INVALID", `${path}.words`,
      "words must be an array.");
  }
  return words.map((w, i) => {
    const p = `${path}.words[${i}]`;
    if (typeof w !== "object" || w === null || typeof w.text !== "string") {
      fail("NARRATION_ADAPTER_WORD_TIMING_INVALID", p,
        "word must be an object with a text string.");
    }
    const start_ms = toMs(w.start, scale, `${p}.start`);
    const end_ms = toMs(w.end, scale, `${p}.end`);
    if (end_ms < start_ms) {
      fail("NARRATION_ADAPTER_WORD_TIMING_INVALID", p,
        "word end precedes its start.");
    }
    if (start_ms < segStart || end_ms > segEnd) {
      fail("NARRATION_ADAPTER_WORD_TIMING_INVALID", p,
        "word timing falls outside its parent segment bounds.");
    }
    // Provider token text preserved verbatim — punctuation, Unicode, emoji.
    return { text: w.text, start_ms, end_ms };
  });
}

/**
 * Normalize a provider timing result against the ASM script.
 * Returns a plain object shaped like NarrationTiming (pre-validation).
 */
export function normalizeProviderTiming(
  timing: ProviderTimingResult,
  script: NarrationScript,
): {
  scene_id: string;
  language?: string;
  duration_ms: number;
  segments: NarrationSegment[];
} {
  if (typeof timing !== "object" || timing === null) {
    fail("NARRATION_ADAPTER_TIMING_MISSING", "timing",
      "Provider result is missing timing data.");
  }
  if (!Array.isArray(timing.segments) || timing.segments.length === 0) {
    fail("NARRATION_ADAPTER_INVALID_RESULT", "timing.segments",
      "Provider returned no timing segments.");
  }
  const scale = unitScale(timing.unit, timing.sample_rate_hz);

  // --- deterministic segment association ---
  const byId = new Map<string, number>();
  script.segments.forEach((s, i) => byId.set(s.id, i));
  const assigned = new Array<number | undefined>(timing.segments.length).fill(
    undefined,
  );
  const usedScript = new Set<number>();
  const positional = timing.segments.length === script.segments.length &&
    timing.segments.every(
      (s) => s.segment_id === undefined && s.segment_index === undefined,
    );

  timing.segments.forEach((s, i) => {
    const p = `timing.segments[${i}]`;
    let idx: number | undefined;
    if (s.segment_id !== undefined) {
      idx = byId.get(s.segment_id);
      if (idx === undefined) {
        fail("NARRATION_ADAPTER_SEGMENT_MAPPING_FAILED", p,
          `Provider segment id "${s.segment_id}" is not in the script.`);
      }
    } else if (s.segment_index !== undefined) {
      if (
        !Number.isSafeInteger(s.segment_index) ||
        s.segment_index < 0 ||
        s.segment_index >= script.segments.length
      ) {
        fail("NARRATION_ADAPTER_SEGMENT_MAPPING_FAILED", p,
          `segment_index ${s.segment_index} is out of range.`);
      }
      idx = s.segment_index;
    } else if (positional) {
      idx = i;
    } else {
      fail("NARRATION_ADAPTER_SEGMENT_MAPPING_FAILED", p,
        "Provider segment has no id/index mapping and positional mapping " +
          "is ambiguous (count mismatch).");
    }
    if (usedScript.has(idx as number)) {
      fail("NARRATION_ADAPTER_SEGMENT_MAPPING_FAILED", p,
        "Duplicate provider mapping to the same script segment.");
    }
    usedScript.add(idx as number);
    assigned[i] = idx;
  });
  if (usedScript.size !== script.segments.length) {
    fail("NARRATION_ADAPTER_SEGMENT_MAPPING_FAILED", "timing.segments",
      "Provider timing does not cover every script segment.");
  }

  // --- normalize times, sort by start (provider order is not authority) ---
  const normalized = timing.segments.map((s, i) => {
    const p = `timing.segments[${i}]`;
    const start_ms = toMs(s.start, scale, `${p}.start`);
    const end_ms = toMs(s.end, scale, `${p}.end`);
    if (end_ms < start_ms) {
      fail("NARRATION_ADAPTER_TIME_INVALID", p,
        "Segment end precedes its start.");
    }
    const scriptSeg = script.segments[assigned[i] as number]!;
    const words = normalizeWords(s.words, scale, start_ms, end_ms, p);
    return {
      id: scriptSeg.id,
      start_ms,
      end_ms,
      text: scriptSeg.text,
      ...(words ? { words } : {}),
    };
  });
  normalized.sort((a, b) => a.start_ms - b.start_ms || a.id.localeCompare(b.id));

  const maxEnd = Math.max(...normalized.map((s) => s.end_ms));
  const duration_ms =
    timing.duration !== undefined
      ? toMs(timing.duration, scale, "timing.duration")
      : maxEnd;
  if (duration_ms < maxEnd) {
    fail("NARRATION_ADAPTER_TIME_INVALID", "timing.duration",
      "Declared duration is shorter than the last segment end.");
  }

  return {
    scene_id: script.scene_id,
    ...(script.language ? { language: script.language } : {}),
    duration_ms,
    segments: normalized,
  };
}
