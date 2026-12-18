/**
 * Microsoft Edge TTS adapter (Phase 8D1) — real provider implementation
 * of NarrationTtsAdapter.
 *
 * ONLINE provider: requires network access, no API key. Synthesis is
 * per-segment (one provider request per NarrationScript segment) so ASM
 * segment ids survive deterministically without fuzzy text matching.
 * Word timing comes from real WordBoundary events; provider ticks are
 * converted to float ms in the Python bridge, then normalized by the
 * Phase 8D pipeline. Segment audio is decoded to PCM and concatenated
 * sample-exact into one narration WAV.
 */

import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { NarrationAdapterError } from "../errors.js";
import type {
  NarrationAdapterCallOptions,
  NarrationTtsAdapter,
  NarrationTtsRequest,
  TtsProviderResult,
} from "../types.js";
import { assembleNarration } from "./assemble.js";
import { runTtsBridge } from "./python-bridge.js";

export interface EdgeTtsAdapterConfig {
  /** Explicit path to a Python executable that can import edge_tts. */
  pythonPath: string;
  /** Explicit path to FFmpeg (decodes provider MP3 → PCM). */
  ffmpegPath: string;
  /** Override for providers/tts-bridge.py (default: package copy). */
  bridgePath?: string;
  /** Packaged runtime: complete bridge argv (replaces python+script). */
  bridgeArgv?: string[];
}

export interface EdgeTtsCallOptions {
  /** Staging dir for provider intermediates + final temporary WAV. */
  workDir?: string;
  /** Default synthesis timeout per call (ms). */
  timeoutMs?: number;
  /** Explicit deterministic silence inserted between segments. Default 0. */
  interSegmentPauseMs?: number;
}

export type NarrationAdapterAvailability =
  | { available: true }
  | {
      available: false;
      reason:
        | "missing_python_dependency"
        | "missing_model"
        | "network_disabled"
        | "provider_error";
    };

export class MicrosoftEdgeTtsAdapter
  implements NarrationTtsAdapter<EdgeTtsCallOptions>
{
  readonly adapter_id = "ms-edge-tts";
  readonly adapter_version = "1.0.0";
  readonly capabilities = {
    supports_tts: true,
    supports_alignment: false,
    supports_segment_timestamps: true,
    supports_word_timestamps: true,
    supports_voice_selection: true,
    returns_encoded_audio: true,
    requires_network: true,
  } as const;

  constructor(private readonly config: EdgeTtsAdapterConfig) {}

  /** Runtime diagnostic — never throws, never leaks paths. */
  describeAvailability(): NarrationAdapterAvailability {
    if (!existsSync(this.config.pythonPath)) {
      return { available: false, reason: "missing_python_dependency" };
    }
    return { available: true };
  }

  async synthesize(
    request: NarrationTtsRequest,
    opts?: NarrationAdapterCallOptions<EdgeTtsCallOptions>,
  ): Promise<TtsProviderResult> {
    const callOpts = opts?.adapterOptions ?? {};
    const voice = request.voice_id?.trim();
    if (!voice) {
      throw new NarrationAdapterError([{
        code: "NARRATION_ADAPTER_INVALID_RESULT",
        path: "voice_id",
        message: "Edge TTS requires an explicit voice_id.",
      }]);
    }
    const workDir =
      callOpts.workDir ??
      mkdtempSync(join(tmpdir(), "asm-edge-tts-"));
    const timeoutMs = callOpts.timeoutMs ?? 120_000;

    const bridge = await runTtsBridge(
      {
        provider: "edge",
        voice,
        work_dir: workDir,
        segments: request.script.segments.map((s) => ({
          id: s.id,
          text: s.text,
        })),
      },
      {
        pythonPath: this.config.pythonPath,
        ...(this.config.bridgePath
          ? { bridgePath: this.config.bridgePath }
          : {}),
        ...(this.config.bridgeArgv
          ? { bridgeArgv: this.config.bridgeArgv }
          : {}),
        timeoutMs,
        ...(opts?.signal ? { signal: opts.signal } : {}),
      },
    );

    // Order must be preserved 1:1 with the script — per-segment requests
    // keep segment_id association deterministic by construction.
    if (bridge.segments.length !== request.script.segments.length) {
      try {
        rmSync(workDir, { recursive: true, force: true });
      } catch {
        /* best-effort */
      }
      throw new NarrationAdapterError([{
        code: "NARRATION_ADAPTER_INVALID_RESULT",
        path: "segments",
        message: "Provider returned a mismatched segment count.",
      }]);
    }

    try {
      const assembled = await assembleNarration({
        ffmpegPath: this.config.ffmpegPath,
        workDir,
        timeoutMs,
        interSegmentPauseMs: callOpts.interSegmentPauseMs ?? 0,
        segments: bridge.segments,
        requireWords: request.timing === "word",
        ...(opts?.signal ? { signal: opts.signal } : {}),
      });
      return {
        audio: {
          kind: "file",
          path: assembled.audioPath,
          ownership: "adapter_temporary",
        },
        timing: assembled.timing,
        diagnostics: {
          provider: "edge",
          network: "required",
          ...bridge.diagnostics,
          segment_durations_ms: assembled.segmentDurationsMs,
        },
      };
    } catch (e) {
      try {
        rmSync(workDir, { recursive: true, force: true });
      } catch {
        /* best-effort */
      }
      throw e;
    }
  }
}
