/**
 * Canonical serialization + identity hash for ASMNarrationTiming.
 *
 * Same algorithm as SceneSpec canonicalization: object keys sorted
 * recursively, array order preserved, no timestamps, no environment data.
 * Equal timing documents produce identical bytes and identical SHA-256,
 * independent of input property order and across fresh processes.
 */

import { createHash } from "node:crypto";

import type { NarrationTiming } from "./types.js";

export function stableStringify(value: unknown): string {
  if (value === null || typeof value !== "object") return JSON.stringify(value);
  if (Array.isArray(value)) return `[${value.map(stableStringify).join(",")}]`;
  const obj = value as Record<string, unknown>;
  const keys = Object.keys(obj).sort();
  const parts = keys.map((k) => `${JSON.stringify(k)}:${stableStringify(obj[k])}`);
  return `{${parts.join(",")}}`;
}

/** Deterministic canonical bytes for a valid NarrationTiming. */
export function canonicalizeNarrationTiming(timing: NarrationTiming): string {
  return stableStringify(timing);
}

/** SHA-256 of the canonical serialization — timing document identity. */
export function sha256NarrationTiming(timing: NarrationTiming): string {
  return createHash("sha256")
    .update(canonicalizeNarrationTiming(timing), "utf8")
    .digest("hex");
}
