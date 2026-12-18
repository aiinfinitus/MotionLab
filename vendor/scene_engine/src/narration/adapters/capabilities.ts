/**
 * Capability gating for narration adapters.
 *
 * Capabilities are declared, never inferred from the provider name. If the
 * requested workflow needs something the adapter does not advertise, the
 * pipeline fails BEFORE the provider is invoked — no silent degradation.
 */

import { NarrationAdapterError } from "./errors.js";
import type {
  NarrationAdapterCapabilities,
  NarrationScript,
  NarrationTimingPrecision,
} from "./types.js";

function fail(
  code:
    | "NARRATION_ADAPTER_UNSUPPORTED_CAPABILITY"
    | "NARRATION_ADAPTER_UNSUPPORTED_LANGUAGE",
  path: string,
  message: string,
): never {
  throw new NarrationAdapterError([{ code, path, message }]);
}

/**
 * Assert a TTS adapter can serve this request. Checks:
 *  - supports_tts flag
 *  - required timing precision (segment | word)
 *  - optional language (only when the adapter declares a language set)
 *  - voice selection (only when the caller supplies voice_id)
 */
export function assertTtsCapabilities(
  adapterId: string,
  capabilities: NarrationAdapterCapabilities,
  script: NarrationScript,
  timing: NarrationTimingPrecision,
  voiceId?: string,
): void {
  if (capabilities.supports_tts === false) {
    fail(
      "NARRATION_ADAPTER_UNSUPPORTED_CAPABILITY",
      "capabilities.supports_tts",
      `Adapter "${adapterId}" does not support TTS synthesis.`,
    );
  }
  assertTimingPrecision(adapterId, capabilities, timing);
  assertLanguage(adapterId, capabilities, script.language);
  if (voiceId !== undefined && !capabilities.supports_voice_selection) {
    fail(
      "NARRATION_ADAPTER_UNSUPPORTED_CAPABILITY",
      "voice_id",
      `Adapter "${adapterId}" does not support voice selection.`,
    );
  }
}

/** Assert an alignment adapter can serve this request. */
export function assertAlignmentCapabilities(
  adapterId: string,
  capabilities: NarrationAdapterCapabilities,
  script: NarrationScript,
  timing: NarrationTimingPrecision,
): void {
  if (capabilities.supports_alignment === false) {
    fail(
      "NARRATION_ADAPTER_UNSUPPORTED_CAPABILITY",
      "capabilities.supports_alignment",
      `Adapter "${adapterId}" does not support alignment.`,
    );
  }
  assertTimingPrecision(adapterId, capabilities, timing);
  assertLanguage(adapterId, capabilities, script.language);
}

function assertTimingPrecision(
  adapterId: string,
  c: NarrationAdapterCapabilities,
  timing: NarrationTimingPrecision,
): void {
  if (timing === "segment" && !c.supports_segment_timestamps) {
    fail(
      "NARRATION_ADAPTER_UNSUPPORTED_CAPABILITY",
      "timing",
      `Adapter "${adapterId}" cannot report segment timestamps.`,
    );
  }
  if (timing === "word" && !c.supports_word_timestamps) {
    fail(
      "NARRATION_ADAPTER_UNSUPPORTED_CAPABILITY",
      "timing",
      `Adapter "${adapterId}" cannot report word timestamps.`,
    );
  }
}

function assertLanguage(
  adapterId: string,
  c: NarrationAdapterCapabilities,
  language: string | undefined,
): void {
  if (language === undefined) return;
  if (c.supported_languages === undefined) return; // adapter accepts arbitrary
  // BCP-47 tags are case-insensitive.
  const want = language.toLowerCase();
  if (!c.supported_languages.some((l) => l.toLowerCase() === want)) {
    fail(
      "NARRATION_ADAPTER_UNSUPPORTED_LANGUAGE",
      "language",
      `Adapter "${adapterId}" does not support language "${language}".`,
    );
  }
}
