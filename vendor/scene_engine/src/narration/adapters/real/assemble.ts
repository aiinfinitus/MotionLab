/**
 * Shared narration assembly (Phase 8D1).
 *
 * Per-segment provider audio → one authoritative PCM WAV narration
 * track + a ProviderTimingResult whose segment windows are derived
 * from *decoded* audio frames (not provider metadata). Provider-local
 * word times are offset by each segment's decoded start.
 */

import { mkdirSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";

import { NarrationAdapterError } from "../errors.js";
import type { ProviderTimingResult } from "../types.js";
import { decodeToPcm, pcmDurationMs, silencePcm, wavS16 } from "./pcm.js";
import type { BridgeSegmentResult } from "./python-bridge.js";

const WORD_OVERRUN_TOLERANCE_MS = 50;

function fail(
  code:
    | "NARRATION_ADAPTER_INVALID_RESULT"
    | "NARRATION_ADAPTER_PROVIDER_ERROR"
    | "NARRATION_ADAPTER_WORD_TIMING_INVALID",
  path: string,
  message: string,
): never {
  throw new NarrationAdapterError([{ code, path, message }]);
}

export interface AssembledNarration {
  /** Final narration WAV — adapter-owned temporary. */
  audioPath: string;
  timing: ProviderTimingResult;
  /** Per-segment decoded durations in ms (diagnostics only). */
  segmentDurationsMs: number[];
}

/**
 * Decode + concatenate ordered segment audio; build ms timing.
 * `wordTiming` selects whether bridge word events are expected.
 */
export async function assembleNarration(opts: {
  ffmpegPath: string;
  workDir: string;
  timeoutMs: number;
  interSegmentPauseMs: number;
  segments: BridgeSegmentResult[];
  requireWords: boolean;
  signal?: AbortSignal;
}): Promise<AssembledNarration> {
  mkdirSync(opts.workDir, { recursive: true });
  const pcmParts: Buffer[] = [];
  const timingSegments: ProviderTimingResult["segments"] = [];
  const durations: number[] = [];
  let cursorMs = 0;
  let segIndex = 0;

  for (const seg of opts.segments) {
    if (typeof seg.audio !== "string" || !seg.audio) {
      fail("NARRATION_ADAPTER_INVALID_RESULT", "segments.audio",
        "Provider bridge did not produce audio for a segment.");
    }
    const pcm = await decodeToPcm(opts.ffmpegPath, seg.audio, {
      timeoutMs: opts.timeoutMs,
      ...(opts.signal ? { signal: opts.signal } : {}),
    });
    const segDurMs = pcmDurationMs(pcm);
    const startMs = cursorMs;
    const endMs = cursorMs + segDurMs;

    const t: ProviderTimingResult["segments"][number] = {
      segment_id: seg.id,
      start: startMs,
      end: endMs,
    };
    if (seg.words !== undefined) {
      if (opts.requireWords && seg.words.length === 0) {
        fail("NARRATION_ADAPTER_INVALID_RESULT", "segments.words",
          "Provider returned an empty word-timing list.");
      }
      t.words = seg.words.map((w, wi) => {
        if (
          !Number.isFinite(w.start_ms) || !Number.isFinite(w.end_ms) ||
          w.start_ms < 0 || w.end_ms < w.start_ms
        ) {
          fail("NARRATION_ADAPTER_WORD_TIMING_INVALID",
            `segments[${segIndex}].words[${wi}]`,
            "Provider word timing is invalid.");
        }
        const wStart = startMs + w.start_ms;
        let wEnd = startMs + w.end_ms;
        if (wEnd > endMs) {
          if (wEnd - endMs > WORD_OVERRUN_TOLERANCE_MS) {
            fail("NARRATION_ADAPTER_WORD_TIMING_INVALID",
              `segments[${segIndex}].words[${wi}]`,
              "Provider word extends beyond its segment audio.");
          }
          wEnd = endMs;
        }
        return { text: w.text, start: wStart, end: wEnd };
      });
    } else if (opts.requireWords) {
      fail("NARRATION_ADAPTER_INVALID_RESULT", "segments.words",
        "Provider did not report required word timestamps.");
    }
    timingSegments.push(t);
    pcmParts.push(pcm);
    durations.push(segDurMs);
    cursorMs = endMs;
    segIndex++;

    if (segIndex < opts.segments.length && opts.interSegmentPauseMs > 0) {
      pcmParts.push(silencePcm(opts.interSegmentPauseMs));
      cursorMs += opts.interSegmentPauseMs;
    }
  }

  const wavPath = join(opts.workDir, "narration.wav");
  writeFileSync(wavPath, wavS16(Buffer.concat(pcmParts)));

  // Adapter-owned per-segment intermediates are removed once the final
  // track exists; the WAV itself stays adapter_temporary for the pipeline.
  for (const seg of opts.segments) {
    try {
      rmSync(seg.audio, { force: true });
    } catch {
      /* best-effort */
    }
  }

  return {
    audioPath: wavPath,
    timing: {
      unit: "milliseconds",
      duration: cursorMs,
      segments: timingSegments,
    },
    segmentDurationsMs: durations,
  };
}
