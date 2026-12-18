/**
 * Optional file IO for ASMNarrationTiming.
 *
 * Paths are process-local and never stored in the document or hash.
 * Writer is deterministic: canonical bytes + trailing newline, and it
 * validates before writing — invalid documents are never persisted.
 */

import { readFileSync, writeFileSync } from "node:fs";

import type { NarrationTiming } from "./types.js";
import {
  NarrationValidationError,
  type NarrationValidationResult,
} from "./errors.js";
import { parseNarrationTiming, validateNarrationTiming } from "./validator.js";
import { canonicalizeNarrationTiming } from "./canonical.js";

/** Load + validate a NarrationTiming JSON file (strict UTF-8). */
export function loadNarrationTiming(path: string): NarrationValidationResult {
  return parseNarrationTiming(readFileSync(path));
}

/**
 * Deterministic writer: validates, then writes canonical bytes.
 * Throws NarrationValidationError for invalid documents.
 */
export function writeNarrationTiming(
  timing: NarrationTiming,
  path: string,
): void {
  const result = validateNarrationTiming(timing);
  if (!result.ok) throw new NarrationValidationError(result.errors);
  writeFileSync(path, canonicalizeNarrationTiming(timing) + "\n", "utf8");
}
