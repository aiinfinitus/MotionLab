/**
 * Canonical serialization + identity hash for ASMNarrationAudioAttachment.
 *
 * Same algorithm as SceneSpec/NarrationTiming canonicalization: object keys
 * sorted recursively, array order preserved, no timestamps, no environment
 * data. Equal attachments produce identical bytes and identical SHA-256,
 * independent of input property order and across fresh processes.
 *
 * Three distinct hashes exist in this contract family — do not confuse them:
 *  - narration_sha256  : identity of the canonical NarrationTiming document
 *  - audio_sha256      : identity of the exact audio file bytes
 *  - attachment SHA    : identity of this metadata-binding document (this fn)
 */

import { createHash } from "node:crypto";

import { stableStringify } from "../canonical.js";
import type { NarrationAudioAttachment } from "./types.js";

export function canonicalizeNarrationAudioAttachment(
  attachment: NarrationAudioAttachment,
): string {
  return stableStringify(attachment);
}

/** SHA-256 of the canonical attachment — metadata-binding identity. */
export function sha256NarrationAudioAttachment(
  attachment: NarrationAudioAttachment,
): string {
  return createHash("sha256")
    .update(canonicalizeNarrationAudioAttachment(attachment), "utf8")
    .digest("hex");
}
