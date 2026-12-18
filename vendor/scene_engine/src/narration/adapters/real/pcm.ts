/**
 * PCM/WAV helpers for narration assembly (Phase 8D1).
 *
 * Provider segment audio is decoded to one canonical raw format
 * (s16le mono @ PCM_RATE_HZ) through the audited explicit-path FFmpeg
 * bridge, then concatenated at the sample level — no compressed-frame
 * boundary drift, no metadata chunks. The final narration track is a
 * plain PCM WAV written by this module.
 */

import { spawn } from "node:child_process";

import { NarrationAdapterError } from "../errors.js";

export const PCM_RATE_HZ = 24000;

const OUT_CAP = 256 * 1024 * 1024;

/**
 * Decode any provider audio file to raw little-endian s16 PCM,
 * mono @ PCM_RATE_HZ. Binary stdout; argv-only spawn; bounded output.
 */
export function decodeToPcm(
  ffmpegPath: string,
  inputPath: string,
  opts: { timeoutMs: number; signal?: AbortSignal },
): Promise<Buffer> {
  return new Promise((resolve, reject) => {
    const argv = [
      "-hide_banner", "-v", "error", "-y",
      "-i", inputPath,
      "-f", "s16le", "-acodec", "pcm_s16le",
      "-ac", "1", "-ar", String(PCM_RATE_HZ),
      "-",
    ];
    let child;
    try {
      child = spawn(ffmpegPath, argv, { shell: false, windowsHide: true });
    } catch (e) {
      reject(e);
      return;
    }
    const chunks: Buffer[] = [];
    let total = 0;
    let timedOut = false;
    const timer = setTimeout(() => {
      timedOut = true;
      child.kill("SIGKILL");
    }, opts.timeoutMs);
    const onAbort = () => {
      timedOut = true;
      child.kill("SIGKILL");
    };
    opts.signal?.addEventListener("abort", onAbort, { once: true });
    child.stdout?.on("data", (d: Buffer) => {
      total += d.length;
      if (total > OUT_CAP) {
        timedOut = true;
        child.kill("SIGKILL");
        return;
      }
      chunks.push(d);
    });
    child.stderr?.resume();
    child.on("error", (e) => {
      clearTimeout(timer);
      opts.signal?.removeEventListener("abort", onAbort);
      reject(e);
    });
    child.on("close", (code) => {
      clearTimeout(timer);
      opts.signal?.removeEventListener("abort", onAbort);
      if (timedOut || code !== 0 || total === 0) {
        reject(new NarrationAdapterError([{
          code: "NARRATION_ADAPTER_PROVIDER_ERROR",
          path: "audio",
          message: "Provider audio could not be decoded to PCM.",
        }]));
        return;
      }
      resolve(Buffer.concat(chunks));
    });
  });
}

/** Exact duration in ms for a decoded s16le mono buffer. */
export function pcmDurationMs(pcm: Buffer): number {
  return (pcm.length / 2) * (1000 / PCM_RATE_HZ);
}

/** Silence (zero samples) of exactly `ms` at the canonical rate. */
export function silencePcm(ms: number): Buffer {
  const frames = Math.max(0, Math.round((ms * PCM_RATE_HZ) / 1000));
  return Buffer.alloc(frames * 2);
}

/** Wrap raw s16le mono PCM in a minimal canonical 44-byte WAV header. */
export function wavS16(pcm: Buffer): Buffer {
  const dataLen = pcm.length;
  const header = Buffer.alloc(44);
  header.write("RIFF", 0, "ascii");
  header.writeUInt32LE(36 + dataLen, 4);
  header.write("WAVE", 8, "ascii");
  header.write("fmt ", 12, "ascii");
  header.writeUInt32LE(16, 16); // fmt chunk size
  header.writeUInt16LE(1, 20); // PCM
  header.writeUInt16LE(1, 22); // mono
  header.writeUInt32LE(PCM_RATE_HZ, 24);
  header.writeUInt32LE(PCM_RATE_HZ * 2, 28); // byte rate
  header.writeUInt16LE(2, 32); // block align
  header.writeUInt16LE(16, 34); // bits
  header.write("data", 36, "ascii");
  header.writeUInt32LE(dataLen, 40);
  return Buffer.concat([header, pcm]);
}
