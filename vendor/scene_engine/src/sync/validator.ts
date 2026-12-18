/**
 * ASMNarrationSyncPlan validation — schema layer + plan-internal
 * semantics. Cross-document checks (segment/target existence, hash
 * binding, window sizes) live in compiler.ts since they need the
 * SceneSpec and NarrationTiming.
 */

import { Ajv2020 } from "ajv/dist/2020.js";
import type { ErrorObject, ValidateFunction } from "ajv";

import syncPlanSchema from "../../schemas/narration-sync-plan-v1.schema.json" with { type: "json" };

import { SYNC_FORMAT, SYNC_VERSION, type NarrationSyncPlan } from "./types.js";
import type { SyncIssue, SyncValidationResult } from "./errors.js";

export const MAX_SYNC_PLAN_BYTES = 256 * 1024;

const ajv = new Ajv2020({ allErrors: true, strict: true });
const validateSchema: ValidateFunction = ajv.compile(syncPlanSchema);

function ajvErrorsToIssues(errors: ErrorObject[] | null | undefined): SyncIssue[] {
  return (errors ?? []).map((e) => ({
    code: "SYNC_SCHEMA_INVALID" as const,
    path: e.instancePath === "" ? "$" : e.instancePath.replace(/^\//, "").replace(/\//g, "."),
    message: e.message ?? "schema violation",
  }));
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

/** Validate an already-parsed object as ASMNarrationSyncPlan v1. */
export function validateNarrationSyncPlan(input: unknown): SyncValidationResult {
  if (!isRecord(input)) {
    return {
      ok: false,
      errors: [{
        code: "SYNC_NOT_OBJECT", path: "$",
        message: "NarrationSyncPlan must be a JSON object.",
      }],
    };
  }
  if (input.format !== SYNC_FORMAT) {
    return {
      ok: false,
      errors: [{
        code: "SYNC_INVALID_FORMAT", path: "format",
        message: `format must be "${SYNC_FORMAT}".`,
      }],
    };
  }
  if (input.version !== SYNC_VERSION) {
    return {
      ok: false,
      errors: [{
        code: "SYNC_UNSUPPORTED_VERSION", path: "version",
        message: `version must be ${SYNC_VERSION}.`,
      }],
    };
  }
  if (!validateSchema(input)) {
    return { ok: false, errors: ajvErrorsToIssues(validateSchema.errors) };
  }
  const errors = validatePlanInternals(input as unknown as NarrationSyncPlan);
  if (errors.length > 0) return { ok: false, errors };
  return { ok: true, value: input as unknown as NarrationSyncPlan };
}

/** Parse raw JSON (string/Buffer) with byte-boundary guard, then validate. */
export function parseNarrationSyncPlan(raw: string | Buffer): SyncValidationResult {
  const bytes = typeof raw === "string" ? Buffer.byteLength(raw, "utf8") : raw.byteLength;
  if (bytes > MAX_SYNC_PLAN_BYTES) {
    return {
      ok: false,
      errors: [{
        code: "SYNC_TOO_LARGE", path: "$",
        message: `NarrationSyncPlan exceeds ${MAX_SYNC_PLAN_BYTES} bytes.`,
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
        code: "SYNC_PARSE_ERROR", path: "$",
        message: `Invalid JSON: ${e instanceof Error ? e.message : String(e)}`,
      }],
    };
  }
  return validateNarrationSyncPlan(parsed);
}

/**
 * Plan-internal semantics — no external documents needed:
 * mode↔params coherence, fraction validity, duplicate bindings/actions.
 */
function validatePlanInternals(plan: NarrationSyncPlan): SyncIssue[] {
  const errors: SyncIssue[] = [];
  const push = (code: SyncIssue["code"], path: string, message: string): void => {
    errors.push({ code, path, message });
  };

  const seenSegment = new Set<string>();
  plan.bindings.forEach((b, bi) => {
    const bp = `bindings[${bi}]`;
    if (seenSegment.has(b.segment_id)) {
      push("SYNC_DUPLICATE_BINDING", `${bp}.segment_id`,
        `Segment "${b.segment_id}" is bound more than once.`);
    }
    seenSegment.add(b.segment_id);

    const seenAction = new Set<string>();
    b.actions.forEach((a, ai) => {
      const ap = `${bp}.actions[${ai}]`;
      const key = `${a.target}${a.effect}`;
      if (seenAction.has(key)) {
        push("SYNC_ACTION_CONFLICT", ap,
          `Duplicate action for target "${a.target}" effect "${a.effect}" in segment "${b.segment_id}".`);
      }
      seenAction.add(key);

      const mode = a.mode;
      const hasFraction = a.start_fraction !== undefined || a.end_fraction !== undefined;
      const hasWord = a.word_start_index !== undefined || a.word_end_index !== undefined;

      if (mode === "fraction") {
        if (a.start_fraction === undefined || a.end_fraction === undefined) {
          push("SYNC_MODE_PARAMS_INVALID", ap,
            `mode "fraction" requires start_fraction and end_fraction.`);
        } else if (!(a.start_fraction < a.end_fraction)) {
          push("SYNC_FRACTION_INVALID", ap,
            `start_fraction ${a.start_fraction} must be < end_fraction ${a.end_fraction}.`);
        }
        if (hasWord) {
          push("SYNC_MODE_PARAMS_INVALID", ap,
            `mode "fraction" must not set word indexes.`);
        }
      } else if (hasFraction) {
        push("SYNC_MODE_PARAMS_INVALID", ap,
          `fractions require mode "fraction".`);
      }

      if (mode === "word_span") {
        if (a.word_start_index === undefined || a.word_end_index === undefined) {
          push("SYNC_MODE_PARAMS_INVALID", ap,
            `mode "word_span" requires word_start_index and word_end_index.`);
        } else if (a.word_start_index > a.word_end_index) {
          push("SYNC_WORD_INDEX_INVALID", ap,
            `word_start_index ${a.word_start_index} > word_end_index ${a.word_end_index}.`);
        }
        if (hasFraction) {
          push("SYNC_MODE_PARAMS_INVALID", ap,
            `mode "word_span" must not set fractions.`);
        }
      } else if (hasWord) {
        push("SYNC_MODE_PARAMS_INVALID", ap,
          `word indexes require mode "word_span".`);
      }
    });
  });

  return errors;
}
