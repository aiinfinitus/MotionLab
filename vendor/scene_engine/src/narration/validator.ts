/**
 * ASMNarrationTiming validation entry points.
 *
 * Two-layer contract, same philosophy as SceneSpec:
 *  1. JSON Schema (ajv, draft 2020-12) — structure, strict keys, bounds.
 *  2. Semantic checks — ids, ordering, overlap, bounds, word containment.
 *
 * Format/version/duration are pre-checked so callers get the stable
 * dedicated codes instead of a generic SCHEMA_INVALID.
 */

import { Ajv2020 } from "ajv/dist/2020.js";
import type { ErrorObject, ValidateFunction } from "ajv";

import narrationSchema from "../../schemas/narration-timing-v1.schema.json" with { type: "json" };

import {
  NARRATION_FORMAT,
  NARRATION_VERSION,
  type NarrationTiming,
} from "./types.js";
import type {
  NarrationErrorCode,
  NarrationIssue,
  NarrationValidationResult,
} from "./errors.js";

/** Security limits — generous for educational scenes, bounded for hostile input. */
export const MAX_NARRATION_BYTES = 256 * 1024;
export const MAX_NARRATION_DURATION_MS = 3_600_000;
export const MAX_NARRATION_SEGMENTS = 2000;
export const MAX_NARRATION_WORDS_PER_SEGMENT = 200;
export const MAX_NARRATION_TEXT_CHARS = 1000;
export const MAX_NARRATION_WORD_CHARS = 200;

const ajv = new Ajv2020({ allErrors: true, strict: true });
const validateSchema: ValidateFunction = ajv.compile(narrationSchema);

function ajvErrorsToIssues(errors: ErrorObject[] | null | undefined): NarrationIssue[] {
  return (errors ?? []).map((e) => ({
    code: "NARRATION_SCHEMA_INVALID" as const,
    path: e.instancePath === "" ? "$" : e.instancePath.replace(/^\//, "").replace(/\//g, "."),
    message: e.message ?? "schema violation",
  }));
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

/** Validate an already-parsed object as ASMNarrationTiming v1. */
export function validateNarrationTiming(input: unknown): NarrationValidationResult {
  if (!isRecord(input)) {
    return {
      ok: false,
      errors: [{
        code: "NARRATION_NOT_OBJECT", path: "$",
        message: "NarrationTiming must be a JSON object.",
      }],
    };
  }
  if (input.format !== NARRATION_FORMAT) {
    return {
      ok: false,
      errors: [{
        code: "NARRATION_INVALID_FORMAT", path: "format",
        message: `format must be "${NARRATION_FORMAT}".`,
      }],
    };
  }
  if (input.version !== NARRATION_VERSION) {
    return {
      ok: false,
      errors: [{
        code: "NARRATION_UNSUPPORTED_VERSION", path: "version",
        message: `version must be ${NARRATION_VERSION}.`,
      }],
    };
  }
  if (!Number.isSafeInteger(input.duration_ms) || (input.duration_ms as number) <= 0) {
    return {
      ok: false,
      errors: [{
        code: "NARRATION_DURATION_INVALID", path: "duration_ms",
        message: "duration_ms must be a positive safe integer.",
      }],
    };
  }
  if (!validateSchema(input)) {
    return { ok: false, errors: ajvErrorsToIssues(validateSchema.errors) };
  }
  const errors = validateNarrationSemantics(input as unknown as NarrationTiming);
  if (errors.length > 0) return { ok: false, errors };
  return { ok: true, value: input as unknown as NarrationTiming };
}

/** Parse raw JSON (string/Buffer) with byte-boundary guard, then validate. */
export function parseNarrationTiming(raw: string | Buffer): NarrationValidationResult {
  const bytes = typeof raw === "string" ? Buffer.byteLength(raw, "utf8") : raw.byteLength;
  if (bytes > MAX_NARRATION_BYTES) {
    return {
      ok: false,
      errors: [{
        code: "NARRATION_TOO_LARGE", path: "$",
        message: `NarrationTiming exceeds ${MAX_NARRATION_BYTES} bytes.`,
      }],
    };
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(typeof raw === "string" ? raw : raw.toString("utf8"));
  } catch (e) {
    return {
      ok: false,
      errors: [{
        code: "NARRATION_PARSE_ERROR", path: "$",
        message: `Invalid JSON: ${e instanceof Error ? e.message : String(e)}`,
      }],
    };
  }
  return validateNarrationTiming(parsed);
}

/**
 * Semantic validation: rules JSON Schema cannot express.
 * Ordering rule is strict: input must already be ascending by start_ms —
 * invalid documents are rejected, never silently reordered.
 */
function validateNarrationSemantics(t: NarrationTiming): NarrationIssue[] {
  const errors: NarrationIssue[] = [];
  const push = (code: NarrationErrorCode, path: string, message: string): void => {
    errors.push({ code, path, message });
  };

  if (t.segments.length === 0) {
    push("NARRATION_SEGMENTS_EMPTY", "segments",
      "NarrationTiming requires at least one segment.");
    return errors;
  }

  const ids = new Set<string>();
  t.segments.forEach((s, i) => {
    const p = `segments[${i}]`;

    if (ids.has(s.id)) {
      push("NARRATION_SEGMENT_DUPLICATE_ID", `${p}.id`,
        `Duplicate segment id "${s.id}".`);
    }
    ids.add(s.id);

    if (s.start_ms === s.end_ms) {
      push("NARRATION_SEGMENT_ZERO_LENGTH", p,
        `Segment "${s.id}" has zero duration (${s.start_ms}).`);
    } else if (s.start_ms > s.end_ms) {
      push("NARRATION_SEGMENT_OUT_OF_BOUNDS", p,
        `Segment "${s.id}" start ${s.start_ms} after end ${s.end_ms}.`);
    }
    if (s.end_ms > t.duration_ms || s.start_ms < 0) {
      push("NARRATION_SEGMENT_OUT_OF_BOUNDS", p,
        `Segment "${s.id}" [${s.start_ms},${s.end_ms}] outside [0,${t.duration_ms}].`);
    }
    if (i > 0) {
      const prev = t.segments[i - 1]!;
      if (s.start_ms < prev.start_ms) {
        push("NARRATION_SEGMENT_UNSORTED", p,
          `Segment "${s.id}" starts before "${prev.id}".`);
      }
      if (s.start_ms < prev.end_ms && s.start_ms >= prev.start_ms) {
        push("NARRATION_SEGMENT_OVERLAP", p,
          `Segment "${s.id}" [${s.start_ms},${s.end_ms}] overlaps "${prev.id}" [${prev.start_ms},${prev.end_ms}].`);
      }
    }

    if (s.text !== undefined && s.text.trim().length === 0) {
      push("NARRATION_TEXT_EMPTY", `${p}.text`, `Segment "${s.id}" text is blank.`);
    }

    s.words?.forEach((w, wi) => {
      const wp = `${p}.words[${wi}]`;
      if (w.start_ms === w.end_ms) {
        push("NARRATION_WORD_ZERO_LENGTH", wp,
          `Word ${wi} of "${s.id}" has zero duration.`);
      } else if (w.start_ms > w.end_ms) {
        push("NARRATION_WORD_OUT_OF_BOUNDS", wp,
          `Word ${wi} of "${s.id}" start ${w.start_ms} after end ${w.end_ms}.`);
      }
      if (w.start_ms < s.start_ms || w.end_ms > s.end_ms) {
        push("NARRATION_WORD_OUT_OF_BOUNDS", wp,
          `Word ${wi} [${w.start_ms},${w.end_ms}] outside segment "${s.id}" [${s.start_ms},${s.end_ms}].`);
      }
      if (wi > 0) {
        const pw = s.words![wi - 1]!;
        if (w.start_ms < pw.start_ms) {
          push("NARRATION_WORD_UNSORTED", wp, `Word ${wi} starts before word ${wi - 1}.`);
        }
        if (w.start_ms < pw.end_ms && w.start_ms >= pw.start_ms) {
          push("NARRATION_WORD_OVERLAP", wp,
            `Word ${wi} [${w.start_ms},${w.end_ms}] overlaps word ${wi - 1} [${pw.start_ms},${pw.end_ms}].`);
        }
      }
      if (w.text.trim().length === 0) {
        push("NARRATION_TEXT_EMPTY", `${wp}.text`, `Word ${wi} of "${s.id}" is blank.`);
      }
    });
  });

  return errors;
}
