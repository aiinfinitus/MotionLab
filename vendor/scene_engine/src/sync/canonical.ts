/**
 * Canonical serialization + identity hash for ASMNarrationSyncPlan.
 * Same algorithm as SceneSpec/NarrationTiming: sorted object keys,
 * preserved array order. Deterministic across processes.
 */

import { createHash } from "node:crypto";

import type { NarrationSyncPlan } from "./types.js";
import type { NarrationSyncResult } from "./compiler.js";

export function stableStringifySync(value: unknown): string {
  if (value === null || typeof value !== "object") return JSON.stringify(value);
  if (Array.isArray(value)) return `[${value.map(stableStringifySync).join(",")}]`;
  const obj = value as Record<string, unknown>;
  const keys = Object.keys(obj).sort();
  const parts = keys.map(
    (k) => `${JSON.stringify(k)}:${stableStringifySync(obj[k])}`,
  );
  return `{${parts.join(",")}}`;
}

export function canonicalizeNarrationSyncPlan(plan: NarrationSyncPlan): string {
  return stableStringifySync(plan);
}

/** SHA-256 identity of a sync plan document. */
export function sha256NarrationSyncPlan(plan: NarrationSyncPlan): string {
  return createHash("sha256")
    .update(canonicalizeNarrationSyncPlan(plan), "utf8")
    .digest("hex");
}

/**
 * Deterministic diagnostic serialization of a compiled sync result:
 * the generated action windows (ms + frames) — artifact-grade output,
 * not a new public format.
 */
export function canonicalizeSyncActions(result: NarrationSyncResult): string {
  return stableStringifySync(result.actions);
}
