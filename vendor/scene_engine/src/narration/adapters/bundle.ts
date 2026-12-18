/**
 * Adapter pipeline — provider output → ASM-owned contracts.
 *
 * Canonical flow (both families):
 *   adapter executes → audio available → provider timing normalized →
 *   NarrationTiming validated → audio probed → attachment created →
 *   duration compatibility enforced → attachment verified → result.
 *
 * Ownership: adapter_temporary files are cleaned up on failure and moved
 * to `persistTo` on success. caller_provided files are never deleted.
 * Raw provider responses are never persisted as product authority.
 */

import { copyFileSync, mkdirSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";

import {
  createNarrationAudioAttachment,
  verifyNarrationAudioAttachment,
  compareAudioToNarrationDuration,
} from "../audio/attachment.js";
import type { NarrationTiming } from "../types.js";
import { validateNarrationTiming } from "../validator.js";
import { NarrationAdapterError } from "./errors.js";
import type { NarrationAdapterIssue } from "./errors.js";
import {
  assertAlignmentCapabilities,
  assertTtsCapabilities,
} from "./capabilities.js";
import { normalizeProviderTiming } from "./normalize.js";
import { requireNarrationScript } from "./script.js";
import type {
  AlignmentProviderResult,
  NarrationAdapterCallOptions,
  NarrationScript,
  NarrationAlignmentAdapter,
  NarrationAlignmentRequest,
  NarrationAudioOwnership,
  NarrationGenerationResult,
  NarrationTtsAdapter,
  NarrationTtsRequest,
  ProviderTimingResult,
  TtsProviderResult,
} from "./types.js";

export interface NarrationPipelineOptions {
  ffprobePath: string;
  /** Staging dir for adapter "bytes" audio and non-persisted temporaries. */
  workDir?: string;
  /** Optional final location; temporary audio is promoted atomically. */
  persistTo?: string;
  toleranceMs?: number;
  signal?: AbortSignal;
  expectedFfprobeSha256?: string;
}

function fail(
  code: NarrationAdapterIssue["code"],
  path: string,
  message: string,
): never {
  throw new NarrationAdapterError([{ code, path, message }]);
}

function checkAbort(signal?: AbortSignal): void {
  if (signal?.aborted) {
    fail("NARRATION_ADAPTER_ABORTED", "signal", "Adapter call was aborted.");
  }
}

function cleanupOwned(path: string | undefined, ownership?: NarrationAudioOwnership): void {
  if (ownership === "adapter_temporary" && path) {
    try {
      rmSync(path, { force: true });
    } catch {
      /* best-effort cleanup */
    }
  }
}

async function finalize(
  timing: NarrationTiming,
  audioPath: string,
  ownership: NarrationAudioOwnership,
  adapter: { adapter_id: string; adapter_version: string },
  diagnostics: Record<string, unknown> | undefined,
  opts: NarrationPipelineOptions,
): Promise<NarrationGenerationResult> {
  try {
    const att = await createNarrationAudioAttachment(timing, audioPath, opts.ffprobePath, {
      timeoutMs: 60000,
      ...(opts.expectedFfprobeSha256
        ? { expectedFfprobeSha256: opts.expectedFfprobeSha256 }
        : {}),
    });
    const comparison = compareAudioToNarrationDuration(
      att.duration_ms,
      timing.duration_ms,
      opts.toleranceMs,
    );
    if (comparison.status === "MISMATCH") {
      fail(
        "NARRATION_ADAPTER_DURATION_MISMATCH",
        "duration_ms",
        `Audio is ${comparison.absolute_difference_ms} ms ` +
          `${comparison.difference_ms > 0 ? "longer" : "shorter"} than the ` +
          "normalized NarrationTiming duration.",
      );
    }

    // Promote temporary audio atomically (stage then rename).
    let finalPath = audioPath;
    let finalOwnership = ownership;
    if (opts.persistTo && ownership === "adapter_temporary") {
      mkdirSync(join(opts.persistTo, ".."), { recursive: true });
      const tmp = `${opts.persistTo}.__tmp__`;
      copyFileSync(audioPath, tmp);
      renameSync(tmp, opts.persistTo);
      try {
        rmSync(audioPath, { force: true });
      } catch {
        /* best-effort */
      }
      finalPath = opts.persistTo;
      finalOwnership = "persisted";
    }

    await verifyNarrationAudioAttachment(att, timing, finalPath, opts.ffprobePath, {
      ...(opts.toleranceMs !== undefined ? { toleranceMs: opts.toleranceMs } : {}),
    });
    return {
      timing,
      attachment: att,
      duration: comparison,
      audio: { path: finalPath, ownership: finalOwnership },
      adapter,
      ...(diagnostics ? { diagnostics } : {}),
    };
  } catch (e) {
    cleanupOwned(audioPath, ownership);
    throw e;
  }
}

function normalizeToTiming(
  raw: ProviderTimingResult | undefined,
  script: NarrationScript,
): NarrationTiming {
  if (raw === undefined) {
    fail("NARRATION_ADAPTER_TIMING_MISSING", "timing",
      "Provider result contained no timing data.");
  }
  const shaped = normalizeProviderTiming(raw, script);
  const candidate = {
    format: "ASMNarrationTiming" as const,
    version: 1 as const,
    ...shaped,
  };
  const r = validateNarrationTiming(candidate);
  if (!r.ok) {
    throw new NarrationAdapterError(
      r.errors.map((i) => ({
        code: "NARRATION_ADAPTER_INVALID_RESULT" as const,
        path: i.path,
        message: `${i.code}: ${i.message}`,
      })),
    );
  }
  return r.value;
}

/**
 * TTS workflow: script → provider → audio + timing → ASM contracts.
 * Capability checks run before the provider is invoked.
 */
export async function generateNarrationFromTts<TOptions>(
  adapter: NarrationTtsAdapter<TOptions>,
  request: NarrationTtsRequest,
  opts: NarrationPipelineOptions,
  callOpts?: NarrationAdapterCallOptions<TOptions>,
): Promise<NarrationGenerationResult> {
  const script = requireNarrationScript(request.script);
  assertTtsCapabilities(
    adapter.adapter_id, adapter.capabilities, script, request.timing, request.voice_id,
  );
  const signal = opts.signal ?? callOpts?.signal;
  checkAbort(signal);

  let result: TtsProviderResult;
  try {
    result = await adapter.synthesize(request, callOpts);
  } catch {
    checkAbort(signal);
    fail("NARRATION_ADAPTER_PROVIDER_ERROR", "adapter",
      "TTS adapter rejected the request (provider detail withheld).");
  }
  checkAbort(signal);
  if (typeof result !== "object" || result === null) {
    fail("NARRATION_ADAPTER_INVALID_RESULT", "result",
      "Adapter returned no result object.");
  }

  const audio = result.audio;
  if (
    !audio ||
    (audio.kind === "file" && typeof audio.path !== "string") ||
    (audio.kind === "bytes" && !(audio.data instanceof Uint8Array))
  ) {
    fail("NARRATION_ADAPTER_AUDIO_MISSING", "audio",
      "Adapter result is missing usable audio.");
  }

  // Materialize bytes audio to the staging dir.
  let audioPath: string;
  if (audio.kind === "bytes") {
    if (!opts.workDir) {
      fail("NARRATION_ADAPTER_INVALID_RESULT", "audio",
        "Bytes audio requires a workDir staging location.");
    }
    mkdirSync(opts.workDir, { recursive: true });
    audioPath = join(opts.workDir, "narration-audio.bin");
    try {
      writeFileSync(audioPath, audio.data as Uint8Array);
    } catch {
      fail("NARRATION_ADAPTER_INVALID_RESULT", "audio",
        "Could not stage adapter audio bytes.");
    }
  } else {
    audioPath = audio.path as string;
  }

  try {
    const timing = normalizeToTiming(result.timing, script);
    if (timing.scene_id !== script.scene_id) {
      fail("NARRATION_ADAPTER_INVALID_RESULT", "scene_id",
        "Normalized timing scene_id does not match the script.");
    }
    return await finalize(
      timing, audioPath, audio.ownership,
      { adapter_id: adapter.adapter_id, adapter_version: adapter.adapter_version },
      result.diagnostics, opts,
    );
  } catch (e) {
    cleanupOwned(audioPath, audio.ownership);
    throw e;
  }
}

/**
 * Alignment workflow: imported audio + script → provider → timing →
 * ASM contracts. Caller audio is never deleted or moved.
 */
export async function attachNarrationFromAlignment<TOptions>(
  adapter: NarrationAlignmentAdapter<TOptions>,
  request: NarrationAlignmentRequest,
  opts: Omit<NarrationPipelineOptions, "persistTo" | "workDir">,
  callOpts?: NarrationAdapterCallOptions<TOptions>,
): Promise<NarrationGenerationResult> {
  const script = requireNarrationScript(request.script);
  assertAlignmentCapabilities(
    adapter.adapter_id, adapter.capabilities, script, request.timing,
  );
  const signal = opts.signal ?? callOpts?.signal;
  checkAbort(signal);

  let result: AlignmentProviderResult;
  try {
    result = await adapter.align(request, callOpts);
  } catch {
    checkAbort(signal);
    fail("NARRATION_ADAPTER_PROVIDER_ERROR", "adapter",
      "Alignment adapter rejected the request (provider detail withheld).");
  }
  checkAbort(signal);
  if (typeof result !== "object" || result === null) {
    fail("NARRATION_ADAPTER_INVALID_RESULT", "result",
      "Adapter returned no result object.");
  }

  const timing = normalizeToTiming(result.timing, script);
  if (timing.scene_id !== script.scene_id) {
    fail("NARRATION_ADAPTER_INVALID_RESULT", "scene_id",
      "Normalized timing scene_id does not match the script.");
  }
  return finalize(
    timing, request.audioFilePath, "caller_provided",
    { adapter_id: adapter.adapter_id, adapter_version: adapter.adapter_version },
    result.diagnostics, opts,
  );
}
