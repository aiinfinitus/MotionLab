/**
 * Kokoro ONNX adapter (Phase 8D1) — real local provider implementation
 * of NarrationTtsAdapter.
 *
 * OFFLINE provider: synthesis runs locally through the audited
 * kokoro-onnx runtime using explicit model/voices asset paths. No
 * model download, no network. Kokoro exposes no native word or phoneme
 * timing, so this adapter reports SEGMENT precision only — words are
 * never fabricated (no estimation, no even splitting).
 *
 * Voice registry mirrors the audited upstream engine/kokoro_tts.py
 * registry; languages are derived from it, not duplicated elsewhere.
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
import type { NarrationAdapterAvailability } from "./edge.js";
import { runTtsBridge } from "./python-bridge.js";

interface KokoroVoiceDef {
  readonly voice_id: string;
  readonly lang: string;
}

/** Audited from AnimatedSlidesMaker engine/kokoro_tts.py (Phase 8D1). */
export const KOKORO_VOICES: readonly KokoroVoiceDef[] = [
  { voice_id: "pf_dora", lang: "pt-br" },
  { voice_id: "pm_alex", lang: "pt-br" },
  { voice_id: "pm_santa", lang: "pt-br" },
  { voice_id: "af_heart", lang: "en-us" },
  { voice_id: "af_bella", lang: "en-us" },
  { voice_id: "af_nicole", lang: "en-us" },
  { voice_id: "am_michael", lang: "en-us" },
  { voice_id: "bf_emma", lang: "en-gb" },
  { voice_id: "ef_dora", lang: "es" },
  { voice_id: "em_alex", lang: "es" },
  { voice_id: "em_santa", lang: "es" },
  { voice_id: "if_sara", lang: "it" },
  { voice_id: "im_nicola", lang: "it" },
] as const;

const KOKORO_LANGUAGES: readonly string[] = [
  ...new Set(KOKORO_VOICES.map((v) => v.lang)),
];

export interface KokoroTtsAdapterConfig {
  /** Explicit path to a Python executable with kokoro_onnx + soundfile. */
  pythonPath: string;
  /** Explicit path to FFmpeg (decodes provider WAV → PCM). */
  ffmpegPath: string;
  /** Kokoro ONNX model file (e.g. kokoro-v1.0.fp16.onnx). */
  modelPath: string;
  /** Kokoro voices binary (e.g. voices-v1.0.bin). */
  voicesPath: string;
  /** Override for providers/tts-bridge.py (default: package copy). */
  bridgePath?: string;
  /** Packaged runtime: complete bridge argv (replaces python+script). */
  bridgeArgv?: string[];
}

export interface KokoroTtsCallOptions {
  workDir?: string;
  timeoutMs?: number;
  /** Explicit deterministic silence between segments. Default 0. */
  interSegmentPauseMs?: number;
  /** Kokoro synthesis speed (default 1.0). */
  speed?: number;
}

export class KokoroOnnxTtsAdapter
  implements NarrationTtsAdapter<KokoroTtsCallOptions>
{
  readonly adapter_id = "kokoro-onnx";
  readonly adapter_version = "1.0.0";
  readonly capabilities = {
    supports_tts: true,
    supports_alignment: false,
    supports_segment_timestamps: true,
    supports_word_timestamps: false,
    supports_voice_selection: true,
    returns_pcm_audio: true,
    requires_network: false,
    supported_languages: KOKORO_LANGUAGES,
  } as const;

  constructor(private readonly config: KokoroTtsAdapterConfig) {}

  /** Runtime diagnostic — never throws, never leaks paths. */
  describeAvailability(): NarrationAdapterAvailability {
    if (!existsSync(this.config.pythonPath)) {
      return { available: false, reason: "missing_python_dependency" };
    }
    if (!existsSync(this.config.modelPath) || !existsSync(this.config.voicesPath)) {
      return { available: false, reason: "missing_model" };
    }
    return { available: true };
  }

  private resolveVoice(voiceId: string | undefined): KokoroVoiceDef {
    const raw = (voiceId ?? "").trim();
    const id = raw.toLowerCase().startsWith("kokoro:")
      ? raw.slice("kokoro:".length)
      : raw;
    const v = KOKORO_VOICES.find((k) => k.voice_id === id);
    if (!v) {
      throw new NarrationAdapterError([{
        code: "NARRATION_ADAPTER_INVALID_RESULT",
        path: "voice_id",
        message: "Unknown Kokoro voice id.",
      }]);
    }
    return v;
  }

  async synthesize(
    request: NarrationTtsRequest,
    opts?: NarrationAdapterCallOptions<KokoroTtsCallOptions>,
  ): Promise<TtsProviderResult> {
    const callOpts = opts?.adapterOptions ?? {};
    const voice = this.resolveVoice(request.voice_id);
    const workDir =
      callOpts.workDir ??
      mkdtempSync(join(tmpdir(), "asm-kokoro-tts-"));
    const timeoutMs = callOpts.timeoutMs ?? 300_000;

    const bridge = await runTtsBridge(
      {
        provider: "kokoro",
        voice: voice.voice_id,
        work_dir: workDir,
        segments: request.script.segments.map((s) => ({
          id: s.id,
          text: s.text,
        })),
        kokoro: {
          model_path: this.config.modelPath,
          voices_path: this.config.voicesPath,
          lang: voice.lang,
          ...(callOpts.speed !== undefined ? { speed: callOpts.speed } : {}),
        },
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
        requireWords: false,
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
          provider: "kokoro",
          network: "not_required",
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
