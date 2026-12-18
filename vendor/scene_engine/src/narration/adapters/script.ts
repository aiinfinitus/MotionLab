/**
 * NarrationScript — ASM-owned speech input model.
 *
 * Validation + canonical identity. This is NOT a SceneSpec (no elements,
 * targets, or visual instructions) and NOT a NarrationSyncPlan (no timing
 * bindings). A future planner produces all three independently.
 */

import { createHash } from "node:crypto";

import { stableStringify } from "../canonical.js";
import type { NarrationScript } from "./types.js";
import type { NarrationAdapterIssue } from "./errors.js";
import { NarrationAdapterError } from "./errors.js";

export const MAX_SCRIPT_SEGMENTS = 2000;
export const MAX_SCRIPT_SEGMENT_TEXT_CHARS = 1000;

const SCENE_ID_RE = /^[A-Za-z0-9_.-]+$/;
const SEGMENT_ID_RE = /^[A-Za-z0-9_.-]+$/;
const LANGUAGE_RE = /^[A-Za-z]{2,8}(-[A-Za-z0-9]{1,8}){0,3}$/;

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

/**
 * Validate a NarrationScript structurally + semantically.
 * Throws NarrationAdapterError (SCRIPT_INVALID) on failure.
 */
export function requireNarrationScript(input: unknown): NarrationScript {
  const errors: NarrationAdapterIssue[] = [];
  const fail = (path: string, message: string) =>
    errors.push({ code: "NARRATION_ADAPTER_SCRIPT_INVALID", path, message });

  if (!isRecord(input)) {
    fail("$", "NarrationScript must be an object.");
    throw new NarrationAdapterError(errors);
  }
  const s = input as Record<string, unknown>;
  if (
    typeof s.scene_id !== "string" ||
    s.scene_id.length === 0 ||
    s.scene_id.length > 64 ||
    !SCENE_ID_RE.test(s.scene_id)
  ) {
    fail("scene_id", "scene_id must be 1..64 chars of [A-Za-z0-9_.-].");
  }
  if (
    s.language !== undefined &&
    (typeof s.language !== "string" || !LANGUAGE_RE.test(s.language))
  ) {
    fail("language", "language must be a BCP-47-like tag.");
  }
  if (!Array.isArray(s.segments) || s.segments.length === 0) {
    fail("segments", "segments must be a non-empty array.");
  } else if (s.segments.length > MAX_SCRIPT_SEGMENTS) {
    fail("segments", `segments exceeds ${MAX_SCRIPT_SEGMENTS} items.`);
  } else {
    const seen = new Set<string>();
    s.segments.forEach((seg, i) => {
      const p = `segments[${i}]`;
      if (!isRecord(seg)) {
        fail(p, "segment must be an object.");
        return;
      }
      if (
        typeof seg.id !== "string" ||
        seg.id.length === 0 ||
        seg.id.length > 64 ||
        !SEGMENT_ID_RE.test(seg.id)
      ) {
        fail(`${p}.id`, "segment id must be 1..64 chars of [A-Za-z0-9_.-].");
      } else if (seen.has(seg.id)) {
        fail(`${p}.id`, `duplicate segment id "${seg.id}".`);
      } else {
        seen.add(seg.id);
      }
      if (
        typeof seg.text !== "string" ||
        seg.text.trim().length === 0 ||
        seg.text.length > MAX_SCRIPT_SEGMENT_TEXT_CHARS
      ) {
        fail(`${p}.text`, "segment text must be non-blank and bounded.");
      }
    });
  }
  if (errors.length > 0) throw new NarrationAdapterError(errors);
  return input as unknown as NarrationScript;
}

/** Deterministic canonical bytes for a validated NarrationScript. */
export function canonicalizeNarrationScript(script: NarrationScript): string {
  return stableStringify(script);
}

/** SHA-256 of the canonical script — speech-input identity. */
export function sha256NarrationScript(script: NarrationScript): string {
  return createHash("sha256")
    .update(canonicalizeNarrationScript(script), "utf8")
    .digest("hex");
}
