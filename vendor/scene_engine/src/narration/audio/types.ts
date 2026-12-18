/**
 * ASMNarrationAudioAttachment v1 — portable identity + technical metadata
 * of the actual narration media bound to an ASMNarrationTiming document.
 *
 * Boundary: this contract says WHICH audio file is the narration authority
 * and WHAT it technically is. It never contains filesystem paths,
 * timestamps, machine identity, or speech content. Phase 8C verifies
 * identity + duration compatibility only — no TTS, ASR, or alignment.
 */

export const NARRATION_AUDIO_FORMAT = "ASMNarrationAudioAttachment";
export const NARRATION_AUDIO_VERSION = 1;

/**
 * Default duration compatibility tolerance (milliseconds).
 * Compressed formats expose small container/codec padding/encoder-delay
 * differences (typically tens of ms); 100 ms is comfortably above that
 * yet far below narratable sync drift. Configurable per verification call.
 */
export const DEFAULT_AUDIO_TOLERANCE_MS = 100;

/** Hard upper bound for a caller-configured tolerance (1 minute). */
export const MAX_AUDIO_TOLERANCE_MS = 60_000;

export interface NarrationAudioMedia {
  /** ffprobe format_name, e.g. "wav", "mp3", "mov,mp4,m4a,...". */
  container: string;
  /** ffprobe codec_name, e.g. "pcm_s16le", "mp3", "aac", "opus". */
  codec: string;
  sample_rate_hz: number;
  channels: number;
}

export interface NarrationAudioAttachment {
  format: typeof NARRATION_AUDIO_FORMAT;
  version: typeof NARRATION_AUDIO_VERSION;
  /** Must equal NarrationTiming.scene_id. */
  scene_id: string;
  /** sha256NarrationTiming(timing) — pins the timing document identity. */
  narration_sha256: string;
  /** SHA-256 of the exact audio file bytes. */
  audio_sha256: string;
  /** Actual probed media duration, integer milliseconds. */
  duration_ms: number;
  media: NarrationAudioMedia;
}

/** Result of inspecting real media via the audited ffprobe toolchain. */
export interface NarrationAudioInspection {
  duration_ms: number;
  media: NarrationAudioMedia;
  /** Streaming SHA-256 of the file bytes. */
  audio_sha256: string;
}

export type AudioDurationStatus = "MATCH" | "WITHIN_TOLERANCE" | "MISMATCH";

/** Deterministic audio-duration vs narration-duration comparison. */
export interface AudioDurationComparison {
  status: AudioDurationStatus;
  audio_duration_ms: number;
  narration_duration_ms: number;
  /** Signed: positive = audio longer than narration timing. */
  difference_ms: number;
  absolute_difference_ms: number;
  tolerance_ms: number;
}
