/**
 * Optional file IO for ASMNarrationAudioAttachment.
 *
 * Paths are process-local and never stored in the document or hash.
 * Writer is deterministic: canonical bytes + trailing newline, and it
 * validates before writing — invalid attachments are never persisted.
 */

import { readFileSync, writeFileSync } from "node:fs";

import type { NarrationAudioAttachment } from "./types.js";
import {
  NarrationAudioValidationError,
  type NarrationAudioValidationResult,
} from "./errors.js";
import {
  parseNarrationAudioAttachment,
  validateNarrationAudioAttachment,
} from "./validator.js";
import { canonicalizeNarrationAudioAttachment } from "./canonical.js";

/** Load + validate an attachment JSON file (strict UTF-8). */
export function loadNarrationAudioAttachment(
  path: string,
): NarrationAudioValidationResult {
  return parseNarrationAudioAttachment(readFileSync(path));
}

/**
 * Deterministic writer: validates, then writes canonical bytes.
 * Throws NarrationAudioValidationError for invalid attachments.
 */
export function writeNarrationAudioAttachment(
  attachment: NarrationAudioAttachment,
  path: string,
): void {
  const result = validateNarrationAudioAttachment(attachment);
  if (!result.ok) throw new NarrationAudioValidationError(result.errors);
  writeFileSync(path, canonicalizeNarrationAudioAttachment(attachment) + "\n", "utf8");
}
