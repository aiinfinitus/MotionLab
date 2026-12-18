/**
 * Provider registry for host orchestration (Phase 9C2).
 *
 * The host addresses providers by stable adapter id — never by display
 * label. Capabilities/availability/voices come from the real adapters:
 * nothing is hardcoded per-provider here beyond construction config.
 */

import { NarrationAdapterError } from "../narration/adapters/errors.js";
import type { NarrationTtsAdapter } from "../narration/adapters/types.js";
import {
  MicrosoftEdgeTtsAdapter,
} from "../narration/adapters/real/edge.js";
import {
  KokoroOnnxTtsAdapter,
  KOKORO_VOICES,
} from "../narration/adapters/real/kokoro.js";
import {
  listTtsBridgeVoices,
  probeTtsBridge,
} from "../narration/adapters/real/python-bridge.js";

import {
  OrchestrationError,
  type DescribeProvidersRequest,
  type OrchestrationRuntime,
  type ProviderDescription,
  type ProviderVoiceInfo,
} from "./protocol.js";

export const TTS_PROVIDER_IDS = ["ms-edge-tts", "kokoro-onnx"] as const;
export type TtsProviderId = (typeof TTS_PROVIDER_IDS)[number];

export function isTtsProviderId(id: string): id is TtsProviderId {
  return (TTS_PROVIDER_IDS as readonly string[]).includes(id);
}

/** Construct the real adapter for a provider id. Unknown id → unsupported. */
export function createTtsAdapter(
  provider: string,
  runtime: OrchestrationRuntime,
): NarrationTtsAdapter<Record<string, unknown>> {
  if (provider === "ms-edge-tts") {
    return new MicrosoftEdgeTtsAdapter({
      pythonPath: runtime.python_path,
      ffmpegPath: runtime.ffmpeg_path,
      ...(runtime.tts_bridge_path ? { bridgePath: runtime.tts_bridge_path } : {}),
      ...(runtime.tts_bridge_argv ? { bridgeArgv: runtime.tts_bridge_argv } : {}),
    }) as NarrationTtsAdapter<Record<string, unknown>>;
  }
  if (provider === "kokoro-onnx") {
    if (!runtime.kokoro_model_path || !runtime.kokoro_voices_path) {
      throw new OrchestrationError(
        "provider_unavailable",
        "Kokoro runtime is not configured (model/voices assets absent).",
      );
    }
    return new KokoroOnnxTtsAdapter({
      pythonPath: runtime.python_path,
      ffmpegPath: runtime.ffmpeg_path,
      modelPath: runtime.kokoro_model_path,
      voicesPath: runtime.kokoro_voices_path,
      ...(runtime.tts_bridge_path ? { bridgePath: runtime.tts_bridge_path } : {}),
      ...(runtime.tts_bridge_argv ? { bridgeArgv: runtime.tts_bridge_argv } : {}),
    }) as NarrationTtsAdapter<Record<string, unknown>>;
  }
  throw new OrchestrationError(
    "unsupported_capability",
    `Unknown narration provider "${provider}".`,
  );
}

async function voiceInventory(
  provider: TtsProviderId,
  runtime: OrchestrationRuntime,
  timeoutMs: number,
  language?: string,
): Promise<{ voices?: ProviderVoiceInfo[]; voices_status?: string }> {
  if (provider === "kokoro-onnx") {
    const voices = KOKORO_VOICES
      .filter((v) => !language || v.lang === language.toLowerCase())
      .map((v) => ({ voice_id: v.voice_id, language: v.lang }));
    return { voices, voices_status: "ok" };
  }
  // Edge: live inventory through the Python bridge (requires network).
  try {
    const rows = await listTtsBridgeVoices(language, {
      pythonPath: runtime.python_path,
      ...(runtime.tts_bridge_path ? { bridgePath: runtime.tts_bridge_path } : {}),
      ...(runtime.tts_bridge_argv ? { bridgeArgv: runtime.tts_bridge_argv } : {}),
      timeoutMs,
    });
    return {
      voices: rows.map((v) => ({
        voice_id: v.id,
        language: v.language,
        ...(v.name ? { label: v.name } : {}),
      })),
      voices_status: "ok",
    };
  } catch {
    return { voices_status: "unavailable" };
  }
}

async function describeOne(
  provider: TtsProviderId,
  runtime: OrchestrationRuntime,
  opts: { includeVoices: boolean; timeoutMs: number; language?: string },
): Promise<ProviderDescription> {
  let adapter: NarrationTtsAdapter<Record<string, unknown>>;
  try {
    adapter = createTtsAdapter(provider, runtime);
  } catch (e) {
    if (e instanceof OrchestrationError) {
      return {
        adapter_id: provider,
        adapter_version: "-",
        capabilities: {},
        available: false,
        reason: "provider_not_configured",
      };
    }
    throw e;
  }

  const shallow = adapter.describeAvailability?.()
    ?? { available: true as const };
  let available = shallow.available;
  let reason: string | undefined =
    shallow.available ? undefined : shallow.reason;

  // Deep probe: imports the provider modules in the real Python runtime.
  if (available) {
    try {
      await probeTtsBridge(
        provider === "ms-edge-tts" ? "edge" : "kokoro", {
          pythonPath: runtime.python_path,
          ...(runtime.tts_bridge_path
            ? { bridgePath: runtime.tts_bridge_path } : {}),
          ...(runtime.tts_bridge_argv
            ? { bridgeArgv: runtime.tts_bridge_argv } : {}),
          timeoutMs: Math.min(opts.timeoutMs, 60_000),
          ...(provider === "kokoro-onnx" &&
              runtime.kokoro_model_path && runtime.kokoro_voices_path
            ? {
                kokoro: {
                  model_path: runtime.kokoro_model_path,
                  voices_path: runtime.kokoro_voices_path,
                },
              }
            : {}),
        },
      );
    } catch (e) {
      available = false;
      reason = e instanceof NarrationAdapterError
        ? "missing_python_dependency"
        : "provider_error";
    }
  }

  const desc: ProviderDescription = {
    adapter_id: adapter.adapter_id,
    adapter_version: adapter.adapter_version,
    capabilities: { ...adapter.capabilities },
    available,
    ...(reason ? { reason } : {}),
  };
  if (opts.includeVoices) {
    const inv = await voiceInventory(provider, runtime, opts.timeoutMs, opts.language);
    if (inv.voices) desc.voices = inv.voices;
    desc.voices_status = inv.voices_status ?? "ok";
  }
  return desc;
}

/** describe-providers implementation (library entry for CLI/tests). */
export async function describeProviders(
  request: DescribeProvidersRequest,
): Promise<ProviderDescription[]> {
  const ids = request.provider
    ? (isTtsProviderId(request.provider) ? [request.provider] : [])
    : [...TTS_PROVIDER_IDS];
  if (request.provider && ids.length === 0) {
    throw new OrchestrationError(
      "unsupported_capability",
      `Unknown narration provider "${request.provider}".`,
    );
  }
  const timeoutMs = request.timeout_ms ?? 30_000;
  const out: ProviderDescription[] = [];
  for (const id of ids) {
    out.push(await describeOne(id, request.runtime, {
      includeVoices: request.include_voices === true,
      timeoutMs,
      ...(request.language ? { language: request.language } : {}),
    }));
  }
  return out;
}
