/**
 * Optional file IO for ASMNarrationSyncPlan — paths never enter the
 * document or hash. Writer validates and emits canonical bytes.
 */

import { readFileSync, writeFileSync } from "node:fs";

import type { NarrationSyncPlan } from "./types.js";
import { SyncError, type SyncValidationResult } from "./errors.js";
import { parseNarrationSyncPlan, validateNarrationSyncPlan } from "./validator.js";
import { canonicalizeNarrationSyncPlan } from "./canonical.js";

export function loadNarrationSyncPlan(path: string): SyncValidationResult {
  return parseNarrationSyncPlan(readFileSync(path));
}

export function writeNarrationSyncPlan(
  plan: NarrationSyncPlan,
  path: string,
): void {
  const result = validateNarrationSyncPlan(plan);
  if (!result.ok) throw new SyncError(result.errors);
  writeFileSync(path, canonicalizeNarrationSyncPlan(plan) + "\n", "utf8");
}
