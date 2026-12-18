/**
 * SceneSpec/ThemeSpec validation entry points.
 *
 * Two-layer contract:
 *  1. JSON Schema (ajv, draft 2020-12) — structure, strict keys, bounds.
 *  2. Semantic validator — cross-refs, slots, cycles, timing, path safety.
 *
 * Determinism: canonical JSON serialization + SHA-256 identity helpers.
 * No randomness, no timestamps, no environment-dependent values.
 */

import { createHash } from "node:crypto";
import { Ajv2020 } from "ajv/dist/2020.js";
import type { ErrorObject, ValidateFunction } from "ajv";

import sceneSchema from "../../schemas/scene-spec-v1.schema.json" with { type: "json" };
import themeSchema from "../../schemas/theme-spec-v1.schema.json" with { type: "json" };

import type { SceneSpec } from "./types.js";
import type { ValidationIssue, ValidationResult } from "./errors.js";
import { validateSemantics } from "./semantic-validator.js";

export const MAX_SPEC_BYTES = 1024 * 1024; // 1 MiB

const ajv = new Ajv2020({ allErrors: true, strict: true });
const validateSceneSchema: ValidateFunction = ajv.compile(sceneSchema);
const validateThemeSchema: ValidateFunction = ajv.compile(themeSchema);

function ajvErrorsToIssues(errors: ErrorObject[] | null | undefined): ValidationIssue[] {
  return (errors ?? []).map((e) => ({
    code: "SCHEMA_INVALID" as const,
    path: e.instancePath === "" ? "$" : e.instancePath.replace(/^\//, "").replace(/\//g, "."),
    message: e.message ?? "schema violation",
  }));
}

/**
 * Validate an already-parsed object as a SceneSpec.
 * Callers holding raw JSON must use parseAndValidateSceneSpec instead so the
 * 1 MiB boundary is enforced on bytes, not on the parsed shape.
 */
export function validateSceneSpec(input: unknown): ValidationResult {
  if (typeof input !== "object" || input === null || Array.isArray(input)) {
    return {
      ok: false,
      errors: [{ code: "SPEC_NOT_OBJECT", path: "$", message: "SceneSpec must be a JSON object." }],
    };
  }
  if (!validateSceneSchema(input)) {
    return { ok: false, errors: ajvErrorsToIssues(validateSceneSchema.errors) };
  }
  const spec = input as SceneSpec;
  const errors = validateSemantics(spec);
  if (errors.length > 0) return { ok: false, errors };
  return { ok: true, value: spec };
}

/** Parse raw JSON (string/Buffer) with byte-boundary guard, then validate. */
export function parseAndValidateSceneSpec(raw: string | Buffer): ValidationResult {
  const bytes = typeof raw === "string" ? Buffer.byteLength(raw, "utf8") : raw.byteLength;
  if (bytes > MAX_SPEC_BYTES) {
    return {
      ok: false,
      errors: [
        {
          code: "SPEC_TOO_LARGE",
          path: "$",
          message: `SceneSpec exceeds ${MAX_SPEC_BYTES} bytes (${bytes}).`,
        },
      ],
    };
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(typeof raw === "string" ? raw : raw.toString("utf8"));
  } catch (e) {
    return {
      ok: false,
      errors: [
        {
          code: "SPEC_PARSE_ERROR",
          path: "$",
          message: `Invalid JSON: ${e instanceof Error ? e.message : String(e)}`,
        },
      ],
    };
  }
  return validateSceneSpec(parsed);
}

/** Validate an already-parsed ThemeSpec. Returns issues (empty = valid). */
export function validateThemeSpec(input: unknown): ValidationIssue[] {
  if (typeof input !== "object" || input === null || Array.isArray(input)) {
    return [{ code: "SPEC_NOT_OBJECT", path: "$", message: "ThemeSpec must be a JSON object." }];
  }
  if (!validateThemeSchema(input)) {
    return ajvErrorsToIssues(validateThemeSchema.errors);
  }
  return [];
}

/**
 * Deterministic JSON serialization: object keys sorted recursively,
 * array order preserved. Produces identical bytes for equal specs.
 */
export function canonicalizeSceneSpec(spec: SceneSpec): string {
  return stableStringify(spec);
}

function stableStringify(value: unknown): string {
  if (value === null || typeof value !== "object") return JSON.stringify(value);
  if (Array.isArray(value)) return `[${value.map(stableStringify).join(",")}]`;
  const obj = value as Record<string, unknown>;
  const keys = Object.keys(obj).sort();
  const parts = keys.map((k) => `${JSON.stringify(k)}:${stableStringify(obj[k])}`);
  return `{${parts.join(",")}}`;
}

/** SHA-256 of the canonical serialization — render/caching identity. */
export function sha256SceneSpec(spec: SceneSpec): string {
  return createHash("sha256").update(canonicalizeSceneSpec(spec), "utf8").digest("hex");
}

/**
 * Canonical time→frame mapping: round(seconds × fps) to the nearest frame.
 * Documented rounding: half-up via Math.round on exact decimal inputs.
 */
export function secondsToFrame(seconds: number, fps: number): number {
  return Math.round(seconds * fps);
}
