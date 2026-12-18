/**
 * ASMNarrationAudioAttachment validation entry points.
 *
 * Two-layer contract, same philosophy as ASMNarrationTiming:
 *  1. JSON Schema (ajv, draft 2020-12) — structure, strict keys, bounds.
 *  2. Semantic checks — media sanity and cross-field invariants.
 *
 * Format/version/duration are pre-checked so callers get the stable
 * dedicated codes instead of a generic SCHEMA_INVALID.
 *
 * This layer validates the contract only — it never touches media files.
 */

import { Ajv2020 } from "ajv/dist/2020.js";
import type { ErrorObject, ValidateFunction } from "ajv";

import attachmentSchema from "../../../schemas/narration-audio-attachment-v1.schema.json" with { type: "json" };

import {
  NARRATION_AUDIO_FORMAT,
  NARRATION_AUDIO_VERSION,
  type NarrationAudioAttachment,
} from "./types.js";
import type {
  NarrationAudioIssue,
  NarrationAudioValidationResult,
} from "./errors.js";
import { MAX_NARRATION_DURATION_MS } from "../validator.js";

/** Security limits — bounded for hostile input, generous for real media. */
export const MAX_NARRATION_AUDIO_ATTACHMENT_BYTES = 64 * 1024;
export const MAX_AUDIO_SAMPLE_RATE_HZ = 384_000;
export const MAX_AUDIO_CHANNELS = 32;

const ajv = new Ajv2020({ allErrors: true, strict: true });
const validateSchema: ValidateFunction = ajv.compile(attachmentSchema);

function ajvErrorsToIssues(
  errors: ErrorObject[] | null | undefined,
): NarrationAudioIssue[] {
  return (errors ?? []).map((e) => ({
    code: "NARRATION_AUDIO_SCHEMA_INVALID" as const,
    path:
      e.instancePath === ""
        ? "$"
        : e.instancePath.replace(/^\//, "").replace(/\//g, "."),
    message: e.message ?? "schema violation",
  }));
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function fail(
  code: NarrationAudioIssue["code"],
  path: string,
  message: string,
): NarrationAudioValidationResult {
  return { ok: false, errors: [{ code, path, message }] };
}

function validateAttachmentSemantics(
  a: NarrationAudioAttachment,
): NarrationAudioIssue[] {
  const errors: NarrationAudioIssue[] = [];
  if (a.duration_ms > MAX_NARRATION_DURATION_MS) {
    errors.push({
      code: "NARRATION_AUDIO_DURATION_INVALID",
      path: "duration_ms",
      message: `duration_ms exceeds the ${MAX_NARRATION_DURATION_MS} ms narration bound.`,
    });
  }
  if (
    !Number.isSafeInteger(a.media.sample_rate_hz) ||
    a.media.sample_rate_hz <= 0 ||
    a.media.sample_rate_hz > MAX_AUDIO_SAMPLE_RATE_HZ
  ) {
    errors.push({
      code: "NARRATION_AUDIO_SAMPLE_RATE_INVALID",
      path: "media.sample_rate_hz",
      message: "sample_rate_hz must be a positive integer within the safety bound.",
    });
  }
  if (
    !Number.isSafeInteger(a.media.channels) ||
    a.media.channels <= 0 ||
    a.media.channels > MAX_AUDIO_CHANNELS
  ) {
    errors.push({
      code: "NARRATION_AUDIO_CHANNELS_INVALID",
      path: "media.channels",
      message: "channels must be a positive integer within the safety bound.",
    });
  }
  return errors;
}

/** Validate a parsed object against schema + semantics. Never touches files. */
export function validateNarrationAudioAttachment(
  input: unknown,
): NarrationAudioValidationResult {
  if (!isRecord(input)) {
    return fail(
      "NARRATION_AUDIO_NOT_OBJECT",
      "$",
      "NarrationAudioAttachment must be a JSON object.",
    );
  }
  if (input.format !== NARRATION_AUDIO_FORMAT) {
    return fail(
      "NARRATION_AUDIO_INVALID_FORMAT",
      "format",
      `format must be "${NARRATION_AUDIO_FORMAT}".`,
    );
  }
  if (input.version !== NARRATION_AUDIO_VERSION) {
    return fail(
      "NARRATION_AUDIO_UNSUPPORTED_VERSION",
      "version",
      `version must be ${NARRATION_AUDIO_VERSION}.`,
    );
  }
  if (
    !Number.isSafeInteger(input.duration_ms) ||
    (input.duration_ms as number) <= 0
  ) {
    return fail(
      "NARRATION_AUDIO_DURATION_INVALID",
      "duration_ms",
      "duration_ms must be a positive safe integer.",
    );
  }
  if (!validateSchema(input)) {
    return { ok: false, errors: ajvErrorsToIssues(validateSchema.errors) };
  }
  const errors = validateAttachmentSemantics(
    input as unknown as NarrationAudioAttachment,
  );
  if (errors.length > 0) return { ok: false, errors };
  return { ok: true, value: input as unknown as NarrationAudioAttachment };
}

/** Parse raw JSON (string/Buffer) with byte-boundary guard, then validate. */
export function parseNarrationAudioAttachment(
  raw: string | Buffer,
): NarrationAudioValidationResult {
  const bytes =
    typeof raw === "string" ? Buffer.byteLength(raw, "utf8") : raw.byteLength;
  if (bytes > MAX_NARRATION_AUDIO_ATTACHMENT_BYTES) {
    return fail(
      "NARRATION_AUDIO_TOO_LARGE",
      "$",
      `NarrationAudioAttachment exceeds ${MAX_NARRATION_AUDIO_ATTACHMENT_BYTES} bytes.`,
    );
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(
      typeof raw === "string" ? raw : raw.toString("utf8"),
    );
  } catch (e) {
    return fail(
      "NARRATION_AUDIO_PARSE_ERROR",
      "$",
      `Invalid JSON: ${e instanceof Error ? e.message : String(e)}`,
    );
  }
  return validateNarrationAudioAttachment(parsed);
}
