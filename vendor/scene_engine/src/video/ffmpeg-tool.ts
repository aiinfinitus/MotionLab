/**
 * FFmpeg/ffprobe subprocess bridge.
 *
 * - argv-array spawn only; never a shell, never a command string.
 * - Explicit tool paths required — no PATH lookup in the encoder.
 * - Bounded stderr capture for diagnostics; public errors stay sanitized.
 */

import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";

import { VideoError } from "./errors.js";

const STDERR_CAP = 64 * 1024;

export interface SpawnResult {
  code: number | null;
  signal: NodeJS.Signals | null;
  /** Tail-bounded stderr for internal diagnostics only. */
  stderr: string;
  stdout: string;
  timedOut: boolean;
}

export function runProcess(
  exe: string,
  argv: string[],
  opts: { timeoutMs: number; signal?: AbortSignal },
): Promise<SpawnResult> {
  return new Promise((resolve, reject) => {
    let child;
    try {
      child = spawn(exe, argv, { shell: false, windowsHide: true });
    } catch (e) {
      reject(e);
      return;
    }
    let stderr = "";
    let stdout = "";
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
      stdout += d.toString("utf8");
      if (stdout.length > STDERR_CAP) stdout = stdout.slice(-STDERR_CAP);
    });
    child.stderr?.on("data", (d: Buffer) => {
      stderr += d.toString("utf8");
      if (stderr.length > STDERR_CAP) stderr = stderr.slice(-STDERR_CAP);
    });
    child.on("error", (e) => {
      clearTimeout(timer);
      opts.signal?.removeEventListener("abort", onAbort);
      reject(e);
    });
    child.on("close", (code, signal) => {
      clearTimeout(timer);
      opts.signal?.removeEventListener("abort", onAbort);
      resolve({ code, signal, stderr, stdout, timedOut });
    });
  });
}

export function sha256FileHex(path: string): string {
  return createHash("sha256").update(readFileSync(path)).digest("hex");
}

export interface ToolValidation {
  path: string;
  /** e.g. "7.1.1-essentials_build-www.gyan.dev" */
  versionLine: string;
  sha256: string;
}

/**
 * Validate an FFmpeg/ffprobe executable: exists, runnable, reports a
 * version. Optional strict SHA-256 pin for the authoritative gate.
 */
export async function validateTool(
  exePath: string,
  kind: "ffmpeg" | "ffprobe",
  opts: { expectedSha256?: string; timeoutMs?: number } = {},
): Promise<ToolValidation> {
  if (!exePath || !existsSync(exePath)) {
    throw new VideoError(
      kind === "ffmpeg" ? "VIDEO_FFMPEG_UNAVAILABLE" : "VIDEO_FFPROBE_UNAVAILABLE",
      kind,
      `${kind} executable not found (explicit path required; no PATH fallback).`);
  }
  const sha256 = sha256FileHex(exePath);
  if (opts.expectedSha256 && sha256 !== opts.expectedSha256) {
    throw new VideoError(
      "VIDEO_TOOL_VERSION_MISMATCH", kind,
      `${kind} binary SHA-256 does not match the pinned authoritative fingerprint.`);
  }
  let res: SpawnResult;
  try {
    res = await runProcess(exePath, ["-hide_banner", "-version"], {
      timeoutMs: opts.timeoutMs ?? 15000,
    });
  } catch {
    throw new VideoError(
      kind === "ffmpeg" ? "VIDEO_FFMPEG_UNAVAILABLE" : "VIDEO_FFPROBE_UNAVAILABLE",
      kind, `${kind} failed to launch.`);
  }
  const first = (res.stdout + res.stderr).split("\n")[0] ?? "";
  const m = first.match(new RegExp(`^${kind} version (\\S+)`));
  if (res.code !== 0 || !m) {
    throw new VideoError(
      "VIDEO_TOOL_VERSION_MISMATCH", kind,
      `${kind} did not report a recognizable version line.`);
  }
  return { path: exePath, versionLine: m[1]!, sha256 };
}

/** Confirm libx264 encoder is compiled into this FFmpeg build. */
export async function requireLibx264(ffmpegPath: string): Promise<void> {
  const res = await runProcess(ffmpegPath, ["-hide_banner", "-encoders"], {
    timeoutMs: 30000,
  });
  if (res.code !== 0 || !res.stdout.includes("libx264 ")) {
    throw new VideoError(
      "VIDEO_ENCODER_MISSING", "libx264",
      "FFmpeg build lacks the libx264 H.264 encoder.");
  }
}
