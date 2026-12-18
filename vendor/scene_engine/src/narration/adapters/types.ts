/**
 * Narration provider adapter layer (Phase 8D) — provider-neutral contracts.
 *
 * Two workflows share this boundary but keep separate adapter families:
 *   A. TTS:      NarrationScript → provider → audio + timing → ASM contracts
 *   B. Alignment: imported audio + NarrationScript → provider → timing
 *                 → ASM contracts
 *
 * Provider-specific schemas never leak into ASM contracts. Adapter results
 * are internal/transient; authoritative outputs are ASMNarrationTiming v1
 * and ASMNarrationAudioAttachment v1.
 */

import type { NarrationAudioAttachment } from "../audio/types.js";
import type { AudioDurationComparison } from "../audio/types.js";
import type { NarrationTiming } from "../types.js";

/**
 * ASM-owned narration input model. Speech content only — no SceneSpec
 * elements, no animation targets, no visual instructions.
 */
export interface NarrationScript {
  /** Safe stable id — must match the target scene/timing scene_id. */
  scene_id: string;
  /** BCP-47-like tag, e.g. "en-US", "pt-BR". Optional. */
  language?: string;
  segments: NarrationScriptSegment[];
}

export interface NarrationScriptSegment {
  /** Stable id (e.g. "beat-001") — survives provider round-trips. */
  id: string;
  /** Non-blank narration text. */
  text: string;
}

/** Declared adapter capabilities — never inferred from the provider name. */
export interface NarrationAdapterCapabilities {
  /** True if this adapter can synthesize audio (TTS family). */
  supports_tts?: boolean;
  /** True if this adapter can align existing audio (alignment family). */
  supports_alignment?: boolean;
  supports_segment_timestamps: boolean;
  supports_word_timestamps: boolean;
  supports_character_timestamps?: boolean;
  /** Absent/undefined = adapter accepts arbitrary languages. */
  supported_languages?: readonly string[];
  supports_voice_selection?: boolean;
  returns_encoded_audio?: boolean;
  returns_pcm_audio?: boolean;
  /**
   * Runtime diagnostic: true when the provider requires network access
   * (e.g. an online TTS service). Absent = unknown; false = local.
   */
  requires_network?: boolean;
}

/** Timing precision the caller requires from the workflow. */
export type NarrationTimingPrecision = "segment" | "word";

/**
 * Neutral, transient provider timing unit. Provider may express timing in
 * seconds, milliseconds, or audio samples (declared per result); adapters
 * normalize to integer ms before contract validation.
 */
export type ProviderTimeUnit = "seconds" | "milliseconds" | "samples";

/** One provider-reported timing span, pre-normalization. */
export interface ProviderTimingWord {
  text: string;
  start: number;
  end: number;
}

export interface ProviderTimingSegment {
  /** Explicit ASM segment id — preferred deterministic mapping. */
  segment_id?: string;
  /** Explicit index into script.segments — deterministic alternative. */
  segment_index?: number;
  start: number;
  end: number;
  text?: string;
  words?: ProviderTimingWord[];
}

/**
 * Raw provider timing result. `duration` (if present) is the full narration
 * domain including leading/trailing silence; otherwise duration is derived
 * from the last segment end.
 */
export interface ProviderTimingResult {
  unit: ProviderTimeUnit;
  /** Required when unit === "samples". */
  sample_rate_hz?: number;
  /** Full narration domain in `unit`; defaults to last segment end. */
  duration?: number;
  segments: ProviderTimingSegment[];
}

/** Who owns the audio bytes produced/located by an adapter call. */
export type NarrationAudioOwnership =
  /** Adapter created a temporary file; pipeline may move/delete it. */
  | "adapter_temporary"
  /** File belongs to the caller; pipeline must never delete it. */
  | "caller_provided"
  /** Adapter already persisted to its final location. */
  | "persisted";

/** Audio produced by a provider — as a file or as in-memory bytes. */
export interface NarrationAdapterAudio {
  kind: "file" | "bytes";
  /** Runtime-only path (kind === "file"). Never serialized into contracts. */
  path?: string;
  /** Raw encoded media bytes (kind === "bytes"). */
  data?: Uint8Array;
  ownership: NarrationAudioOwnership;
}

/** Transient result of a TTS provider call (internal, not a contract). */
export interface TtsProviderResult {
  audio: NarrationAdapterAudio;
  timing?: ProviderTimingResult;
  /** Opaque provider diagnostics — runtime only, sanitized by callers. */
  diagnostics?: Record<string, unknown>;
}

/** Transient result of an alignment provider call. */
export interface AlignmentProviderResult {
  timing?: ProviderTimingResult;
  diagnostics?: Record<string, unknown>;
}

/** Shared per-call options; adapter-specific options flow via TOptions. */
export interface NarrationAdapterCallOptions<TOptions = unknown> {
  signal?: AbortSignal;
  /** Adapter-specific options — opaque to the core pipeline. */
  adapterOptions?: TOptions;
}

/** TTS synthesis request: script authority + precision + neutral voice. */
export interface NarrationTtsRequest {
  script: NarrationScript;
  /** Required timing precision; "word" fails fast if unsupported. */
  timing: NarrationTimingPrecision;
  /** Neutral voice selector (opaque id; capability-gated). */
  voice_id?: string;
}

/** Alignment request: caller-owned audio + script authority. */
export interface NarrationAlignmentRequest {
  script: NarrationScript;
  /** Runtime-only path to the imported audio file (never in contracts). */
  audioFilePath: string;
  timing: NarrationTimingPrecision;
}

/**
 * Runtime availability diagnostic — implemented by adapters that can
 * self-check their runtime (e.g. real providers). Never throws, never
 * leaks paths.
 */
export interface NarrationAdapterAvailabilityResult {
  available: boolean;
  reason?: string;
}

/** Provider-neutral TTS adapter interface (family A). */
export interface NarrationTtsAdapter<TOptions = unknown> {
  readonly adapter_id: string;
  readonly adapter_version: string;
  readonly capabilities: NarrationAdapterCapabilities;
  synthesize(
    request: NarrationTtsRequest,
    opts?: NarrationAdapterCallOptions<TOptions>,
  ): Promise<TtsProviderResult>;
  /** Optional shallow self-check (file existence, config presence). */
  describeAvailability?(): NarrationAdapterAvailabilityResult;
}

/** Provider-neutral alignment adapter interface (family B). */
export interface NarrationAlignmentAdapter<TOptions = unknown> {
  readonly adapter_id: string;
  readonly adapter_version: string;
  readonly capabilities: NarrationAdapterCapabilities;
  align(
    request: NarrationAlignmentRequest,
    opts?: NarrationAdapterCallOptions<TOptions>,
  ): Promise<AlignmentProviderResult>;
}

/** Successful pipeline output: ASM-owned contracts + runtime diagnostics. */
export interface NarrationGenerationResult {
  /** Authoritative ASM contract output. */
  timing: NarrationTiming;
  attachment: NarrationAudioAttachment;
  /** Duration compatibility result between audio and timing. */
  duration: AudioDurationComparison;
  /** Runtime-only location of the (possibly persisted) audio file. */
  audio: { path: string; ownership: NarrationAudioOwnership };
  /** Runtime diagnostics — never part of a canonical contract. */
  adapter: { adapter_id: string; adapter_version: string };
  diagnostics?: Record<string, unknown>;
}
