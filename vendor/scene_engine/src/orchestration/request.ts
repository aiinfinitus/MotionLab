/**
 * Strict validation of the orchestration request envelope.
 * Accepts unknown JSON → typed request or OrchestrationError
 * (invalid_request). Content semantics (SceneSpec, sync plan, voices)
 * are validated downstream by their authoritative validators.
 */

import { resolve } from "node:path";

import {
  ORCHESTRATION_PROTOCOL,
  ORCHESTRATION_VERSION,
  OrchestrationError,
  type DescribeProvidersRequest,
  type GenerateNarratedSceneRequest,
  type OrchestrationRuntime,
} from "./protocol.js";

const MAX_REQUEST_BYTES = 1024 * 1024;
const MAX_SEGMENTS = 2000;
const MAX_SEGMENT_TEXT_CHARS = 1000;
const MAX_TITLE_CHARS = 200;
const MAX_TIMEOUT_MS = 3_600_000;
const MIN_TIMEOUT_MS = 5_000;
const MAX_PAD_MS = 60_000;

const SEGMENT_ID_RE = /^[A-Za-z0-9_.-]{1,64}$/;
const LANGUAGE_RE = /^[A-Za-z]{2,8}(-[A-Za-z0-9]{1,8}){0,3}$/;
const ID_RE = /^[A-Za-z0-9_.-]{1,64}$/;

const GEN_TOP_KEYS = new Set([
  "protocol", "version", "scene_spec_path", "sync_plan_path", "scene_title",
  "narration", "tts", "runtime", "asset_root", "output_dir", "keep_workspace",
  "timeout_ms",
]);
const NARRATION_KEYS = new Set([
  "language", "segments", "lead_in_ms", "tail_hold_ms",
]);
const TTS_KEYS = new Set([
  "provider", "voice", "precision", "inter_segment_pause_ms", "speed",
]);
const RUNTIME_KEYS = new Set([
  "python_path", "ffmpeg_path", "ffprobe_path",
  "kokoro_model_path", "kokoro_voices_path", "tts_bridge_path",
  "tts_bridge_argv",
]);
const DESCRIBE_TOP_KEYS = new Set([
  "protocol", "version", "runtime", "include_voices", "provider",
  "language", "timeout_ms",
]);

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function bad(path: string, message: string): never {
  throw new OrchestrationError("invalid_request", message, [
    { path, message },
  ]);
}

function checkKeys(obj: Record<string, unknown>, allowed: Set<string>, scope: string): void {
  for (const k of Object.keys(obj)) {
    if (!allowed.has(k)) bad(scope, `Unknown field "${k}" in ${scope}.`);
  }
}

function reqString(v: unknown, path: string): string {
  if (typeof v !== "string" || v.trim().length === 0) {
    bad(path, `${path} must be a non-empty string.`);
  }
  return v;
}

function optString(v: unknown, path: string): string | undefined {
  if (v === undefined) return undefined;
  return reqString(v, path);
}

function optBool(v: unknown, path: string): boolean | undefined {
  if (v === undefined) return undefined;
  if (typeof v !== "boolean") bad(path, `${path} must be a boolean.`);
  return v;
}

function optInt(v: unknown, path: string, lo: number, hi: number): number | undefined {
  if (v === undefined) return undefined;
  if (typeof v !== "number" || !Number.isInteger(v) || v < lo || v > hi) {
    bad(path, `${path} must be an integer in [${lo}, ${hi}].`);
  }
  return v;
}

function optNum(v: unknown, path: string, lo: number, hi: number): number | undefined {
  if (v === undefined) return undefined;
  if (typeof v !== "number" || !Number.isFinite(v) || v < lo || v > hi) {
    bad(path, `${path} must be a number in [${lo}, ${hi}].`);
  }
  return v;
}

function reqPath(v: unknown, path: string): string {
  return resolve(reqString(v, path));
}

const MAX_ARGV_ITEMS = 16;
const MAX_ARGV_ITEM_CHARS = 2048;

function reqArgv(v: unknown, path: string): string[] {
  if (!Array.isArray(v) || v.length === 0 || v.length > MAX_ARGV_ITEMS) {
    bad(path, `${path} must be an array of 1-${MAX_ARGV_ITEMS} strings.`);
  }
  return v.map((item, i) => {
    if (typeof item !== "string" || !item.length || item.length > MAX_ARGV_ITEM_CHARS) {
      bad(`${path}[${i}]`, `${path}[${i}] must be a non-empty string.`);
    }
    return item;
  });
}

function checkEnvelope(raw: unknown, scope: string): void {
  if (!isRecord(raw)) bad("$", `${scope} request must be a JSON object.`);
  if (raw.protocol !== ORCHESTRATION_PROTOCOL) {
    bad("protocol", `protocol must be "${ORCHESTRATION_PROTOCOL}".`);
  }
  if (raw.version !== ORCHESTRATION_VERSION) {
    bad("version", `version must be ${ORCHESTRATION_VERSION}.`);
  }
}

function runtime(raw: unknown): OrchestrationRuntime {
  if (!isRecord(raw)) bad("runtime", "runtime must be an object.");
  checkKeys(raw, RUNTIME_KEYS, "runtime");
  return {
    python_path: reqPath(raw.python_path, "runtime.python_path"),
    ffmpeg_path: reqPath(raw.ffmpeg_path, "runtime.ffmpeg_path"),
    ffprobe_path: reqPath(raw.ffprobe_path, "runtime.ffprobe_path"),
    ...(raw.kokoro_model_path !== undefined
      ? { kokoro_model_path: reqPath(raw.kokoro_model_path, "runtime.kokoro_model_path") }
      : {}),
    ...(raw.kokoro_voices_path !== undefined
      ? { kokoro_voices_path: reqPath(raw.kokoro_voices_path, "runtime.kokoro_voices_path") }
      : {}),
    ...(raw.tts_bridge_path !== undefined
      ? { tts_bridge_path: reqPath(raw.tts_bridge_path, "runtime.tts_bridge_path") }
      : {}),
    ...(raw.tts_bridge_argv !== undefined
      ? { tts_bridge_argv: reqArgv(raw.tts_bridge_argv, "runtime.tts_bridge_argv") }
      : {}),
  };
}

/** Parse a generate-narrated-scene request (unknown JSON → typed). */
export function parseGenerateRequest(raw: unknown): GenerateNarratedSceneRequest {
  checkEnvelope(raw, "generate-narrated-scene");
  const r = raw as Record<string, unknown>;
  checkKeys(r, GEN_TOP_KEYS, "request");

  if (!isRecord(r.narration)) bad("narration", "narration must be an object.");
  checkKeys(r.narration, NARRATION_KEYS, "narration");
  const narration = r.narration;

  if (narration.language !== undefined &&
      (typeof narration.language !== "string" || !LANGUAGE_RE.test(narration.language))) {
    bad("narration.language", "language must be a BCP-47-like tag.");
  }
  if (!Array.isArray(narration.segments) || narration.segments.length === 0) {
    bad("narration.segments", "segments must be a non-empty array.");
  }
  if (narration.segments.length > MAX_SEGMENTS) {
    bad("narration.segments", `segments exceeds ${MAX_SEGMENTS}.`);
  }
  const seen = new Set<string>();
  narration.segments.forEach((seg, i) => {
    const p = `narration.segments[${i}]`;
    if (!isRecord(seg)) bad(p, "segment must be an object.");
    for (const k of Object.keys(seg)) {
      if (k !== "id" && k !== "text") bad(p, `Unknown field "${k}" in segment.`);
    }
    if (typeof seg.id !== "string" || !SEGMENT_ID_RE.test(seg.id)) {
      bad(`${p}.id`, "segment id must match [A-Za-z0-9_.-]{1,64}.");
    }
    if (seen.has(seg.id)) bad(`${p}.id`, `duplicate segment id "${seg.id}".`);
    seen.add(seg.id);
    if (typeof seg.text !== "string" ||
        seg.text.trim().length === 0 ||
        seg.text.length > MAX_SEGMENT_TEXT_CHARS) {
      bad(`${p}.text`, "segment text must be non-blank and bounded.");
    }
  });

  if (!isRecord(r.tts)) bad("tts", "tts must be an object.");
  checkKeys(r.tts, TTS_KEYS, "tts");
  const tts = r.tts;
  const provider = reqString(tts.provider, "tts.provider");
  if (!ID_RE.test(provider)) {
    bad("tts.provider", "provider must match [A-Za-z0-9_.-]{1,64}.");
  }
  const voice = reqString(tts.voice, "tts.voice");
  if (voice.length > 128) bad("tts.voice", "voice id too long.");
  if (tts.precision !== undefined &&
      tts.precision !== "word" && tts.precision !== "segment") {
    bad("tts.precision", `precision must be "word" or "segment".`);
  }
  const pause = optInt(tts.inter_segment_pause_ms,
    "tts.inter_segment_pause_ms", 0, 60_000);
  const speed = optNum(tts.speed, "tts.speed", 0.5, 2.0);

  const title = optString(r.scene_title, "scene_title");
  if (title !== undefined && title.length > MAX_TITLE_CHARS) {
    bad("scene_title", `scene_title exceeds ${MAX_TITLE_CHARS} chars.`);
  }

  const leadIn = optInt(narration.lead_in_ms, "narration.lead_in_ms", 0, MAX_PAD_MS);
  const tailHold = optInt(narration.tail_hold_ms, "narration.tail_hold_ms", 0, MAX_PAD_MS);
  const keepWorkspace = optBool(r.keep_workspace, "keep_workspace");
  const genTimeout = optInt(r.timeout_ms, "timeout_ms", MIN_TIMEOUT_MS, MAX_TIMEOUT_MS);

  return {
    protocol: ORCHESTRATION_PROTOCOL,
    version: ORCHESTRATION_VERSION,
    scene_spec_path: reqPath(r.scene_spec_path, "scene_spec_path"),
    ...(r.sync_plan_path !== undefined
      ? { sync_plan_path: reqPath(r.sync_plan_path, "sync_plan_path") }
      : {}),
    ...(title !== undefined ? { scene_title: title } : {}),
    narration: {
      ...(narration.language !== undefined
        ? { language: narration.language as string } : {}),
      segments: narration.segments as { id: string; text: string }[],
      ...(leadIn !== undefined ? { lead_in_ms: leadIn } : {}),
      ...(tailHold !== undefined ? { tail_hold_ms: tailHold } : {}),
    },
    tts: {
      provider,
      voice,
      ...(tts.precision !== undefined
        ? { precision: tts.precision as "word" | "segment" } : {}),
      ...(pause !== undefined ? { inter_segment_pause_ms: pause } : {}),
      ...(speed !== undefined ? { speed } : {}),
    },
    runtime: runtime(r.runtime),
    ...(r.asset_root !== undefined
      ? { asset_root: reqPath(r.asset_root, "asset_root") }
      : {}),
    output_dir: reqPath(r.output_dir, "output_dir"),
    ...(keepWorkspace !== undefined ? { keep_workspace: keepWorkspace } : {}),
    ...(genTimeout !== undefined ? { timeout_ms: genTimeout } : {}),
  };
}

/** Parse a describe-providers request (unknown JSON → typed). */
export function parseDescribeRequest(raw: unknown): DescribeProvidersRequest {
  checkEnvelope(raw, "describe-providers");
  const r = raw as Record<string, unknown>;
  checkKeys(r, DESCRIBE_TOP_KEYS, "request");
  const provider = optString(r.provider, "provider");
  if (provider !== undefined && !ID_RE.test(provider)) {
    bad("provider", "provider must match [A-Za-z0-9_.-]{1,64}.");
  }
  const language = optString(r.language, "language");
  if (language !== undefined && !LANGUAGE_RE.test(language)) {
    bad("language", "language must be a BCP-47-like tag.");
  }
  const includeVoices = optBool(r.include_voices, "include_voices");
  const describeTimeout = optInt(r.timeout_ms, "timeout_ms", 1000, 120_000);
  return {
    protocol: ORCHESTRATION_PROTOCOL,
    version: ORCHESTRATION_VERSION,
    runtime: runtime(r.runtime),
    ...(includeVoices !== undefined ? { include_voices: includeVoices } : {}),
    ...(provider !== undefined ? { provider } : {}),
    ...(language !== undefined ? { language } : {}),
    ...(describeTimeout !== undefined ? { timeout_ms: describeTimeout } : {}),
  };
}

/** Read + JSON.parse a request body (string). Bounded + typed errors. */
export function parseRequestJson(raw: string): unknown {
  if (Buffer.byteLength(raw, "utf8") > MAX_REQUEST_BYTES) {
    bad("$", "Request exceeds 1 MiB.");
  }
  try {
    return JSON.parse(raw);
  } catch {
    bad("$", "Request body is not valid JSON.");
  }
}
