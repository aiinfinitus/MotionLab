/**
 * Minimal Python provider bridge (Phase 8D1).
 *
 * NOT a general RPC framework: one JSON request on stdin, one JSON result
 * on stdout, audio files inside a caller-supplied work dir. Provider JSON
 * is internal/transient — the adapter layer converts it into ASM-owned
 * types before anything leaves this module.
 *
 * Security: spawn with shell:false, argv array, bounded buffers,
 * caller-configured timeout, abort kills only the owned child process,
 * and public errors never carry stderr/tracebacks/paths.
 */

import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { NarrationAdapterError } from "../errors.js";

const STDOUT_CAP = 4 * 1024 * 1024;

/** Strictly-typed bridge request (mirrors providers/tts-bridge.py). */
export interface TtsBridgeRequest {
  provider: "edge" | "kokoro";
  /** Default "synthesize" — "probe" and "list_voices" are
   *  host-orchestration ops (Phase 9C2); they ignore segments/work_dir. */
  op?: "synthesize" | "probe" | "list_voices";
  /** list_voices (edge): optional BCP-47 prefix filter, e.g. "pt-BR". */
  language?: string;
  voice?: string;
  work_dir?: string;
  segments?: { id: string; text: string }[];
  kokoro?: {
    model_path: string;
    voices_path: string;
    lang: string;
    speed?: number;
  };
}

/** One synthesized segment reported by the bridge (internal only). */
export interface BridgeSegmentResult {
  id: string;
  audio: string;
  ext: string;
  sample_rate_hz?: number;
  /** Edge only: word timing relative to THIS segment's audio. */
  words?: { text: string; start_ms: number; end_ms: number }[];
}

export interface TtsBridgeResult {
  provider: "edge" | "kokoro";
  segments: BridgeSegmentResult[];
  diagnostics: Record<string, unknown>;
}

/** list_voices op result row (edge only — live inventory). */
export interface BridgeVoiceInfo {
  id: string;
  language: string;
  name?: string;
  gender?: string;
}

function fail(
  code:
    | "NARRATION_ADAPTER_INVALID_RESULT"
    | "NARRATION_ADAPTER_PROVIDER_ERROR"
    | "NARRATION_ADAPTER_ABORTED",
  path: string,
  message: string,
): never {
  throw new NarrationAdapterError([{ code, path, message }]);
}

/**
 * Default bridge script location: <packageRoot>/providers/tts-bridge.py.
 * Walks ancestor directories so both the source tree and a dist/ layout
 * resolve to the package root copy.
 */
export function defaultBridgePath(): string {
  let dir = dirname(fileURLToPath(import.meta.url));
  for (let i = 0; i < 8; i++) {
    const candidate = join(dir, "providers", "tts-bridge.py");
    if (existsSync(candidate)) return candidate;
    const parent = dirname(dir);
    if (parent === dir) break;
    dir = parent;
  }
  return join(dirname(fileURLToPath(import.meta.url)), "providers", "tts-bridge.py");
}

export interface BridgeRunOptions {
  pythonPath: string;
  bridgePath?: string;
  /**
   * Packaged runtime (Phase 9D): complete bridge argv replacing
   * <pythonPath> <bridgePath>. argv[0] is the trusted executable
   * (validated with existsSync); the rest are fixed arguments.
   */
  bridgeArgv?: string[];
  timeoutMs: number;
  signal?: AbortSignal;
}

function bridgeSpawnTarget(
  opts: BridgeRunOptions,
): { exe: string; args: string[] } {
  const exe = opts.bridgeArgv?.[0];
  if (exe) {
    if (!existsSync(exe)) {
      fail("NARRATION_ADAPTER_PROVIDER_ERROR", "bridge",
        "Provider bridge executable not found.");
    }
    return { exe, args: opts.bridgeArgv!.slice(1) };
  }
  const bridgePath = opts.bridgePath ?? defaultBridgePath();
  if (!existsSync(opts.pythonPath)) {
    fail("NARRATION_ADAPTER_PROVIDER_ERROR", "python",
      "Python executable not found for provider bridge.");
  }
  if (!existsSync(bridgePath)) {
    fail("NARRATION_ADAPTER_PROVIDER_ERROR", "bridge",
      "Provider bridge script not found.");
  }
  return { exe: opts.pythonPath, args: [bridgePath] };
}

interface RawSpawnResult {
  code: number | null;
  stdout: string;
  timedOut: boolean;
}

/**
 * Spawn the bridge with a JSON body on stdin. stdout is capped text;
 * stderr is captured but NEVER surfaced in public errors.
 */
function spawnBridge(
  exe: string,
  argv: string[],
  stdinBody: string,
  opts: { timeoutMs: number; signal?: AbortSignal },
): Promise<RawSpawnResult> {
  return new Promise((resolve, reject) => {
    let child;
    try {
      child = spawn(exe, argv, { shell: false, windowsHide: true });
    } catch (e) {
      reject(e);
      return;
    }
    let stdout = "";
    let stderrBytes = 0;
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
      if (stdout.length > STDOUT_CAP) stdout = stdout.slice(0, STDOUT_CAP);
    });
    child.stderr?.on("data", (d: Buffer) => {
      stderrBytes += d.length;
      void stderrBytes; // captured for bounding only; never surfaced
    });
    child.on("error", (e) => {
      clearTimeout(timer);
      opts.signal?.removeEventListener("abort", onAbort);
      reject(e);
    });
    child.on("close", (code) => {
      clearTimeout(timer);
      opts.signal?.removeEventListener("abort", onAbort);
      resolve({ code, stdout, timedOut });
    });
    child.stdin?.on("error", () => { /* EPIPE on early exit */ });
    child.stdin?.end(stdinBody);
  });
}

/**
 * Invoke providers/tts-bridge.py. All failures are sanitized
 * NarrationAdapterError issues — provider detail never crosses out.
 */
export async function runTtsBridge(
  request: TtsBridgeRequest,
  opts: BridgeRunOptions,
): Promise<TtsBridgeResult> {
  if (opts.signal?.aborted) {
    fail("NARRATION_ADAPTER_ABORTED", "signal", "Adapter call was aborted.");
  }
  const target = bridgeSpawnTarget(opts);

  let res: RawSpawnResult;
  try {
    res = await spawnBridge(target.exe, target.args, JSON.stringify(request), {
      timeoutMs: opts.timeoutMs,
      ...(opts.signal ? { signal: opts.signal } : {}),
    });
  } catch {
    fail("NARRATION_ADAPTER_PROVIDER_ERROR", "bridge",
      "Provider bridge process failed to launch.");
  }
  if (opts.signal?.aborted) {
    fail("NARRATION_ADAPTER_ABORTED", "signal", "Adapter call was aborted.");
  }
  if (res.timedOut) {
    fail("NARRATION_ADAPTER_PROVIDER_ERROR", "bridge",
      "Provider bridge exceeded the configured timeout.");
  }

  let parsed: unknown;
  try {
    parsed = JSON.parse(res.stdout);
  } catch {
    fail("NARRATION_ADAPTER_INVALID_RESULT", "bridge",
      "Provider bridge returned malformed output.");
  }
  const r = parsed as {
    ok?: boolean;
    error?: { kind?: string; message?: string };
    provider?: string;
    segments?: BridgeSegmentResult[];
    diagnostics?: Record<string, unknown>;
  };
  if (!r || typeof r !== "object" || r.ok !== true) {
    const kind = r?.error?.kind === "bad_request"
      ? "NARRATION_ADAPTER_INVALID_RESULT"
      : "NARRATION_ADAPTER_PROVIDER_ERROR";
    fail(kind, "provider", "Provider bridge reported a failure.");
  }
  if (r.provider !== request.provider || !Array.isArray(r.segments)) {
    fail("NARRATION_ADAPTER_INVALID_RESULT", "segments",
      "Provider bridge result does not match the request.");
  }
  return {
    provider: r.provider,
    segments: r.segments,
    diagnostics: r.diagnostics ?? {},
  };
}

/** Shared spawn+parse for non-synthesis ops (probe / list_voices). */
async function runBridgeOp(
  request: TtsBridgeRequest,
  opts: BridgeRunOptions,
): Promise<Record<string, unknown>> {
  const target = bridgeSpawnTarget(opts);
  let res: RawSpawnResult;
  try {
    res = await spawnBridge(target.exe, target.args, JSON.stringify(request), {
      timeoutMs: opts.timeoutMs,
      ...(opts.signal ? { signal: opts.signal } : {}),
    });
  } catch {
    fail("NARRATION_ADAPTER_PROVIDER_ERROR", "bridge",
      "Provider bridge process failed to launch.");
  }
  if (res.timedOut) {
    fail("NARRATION_ADAPTER_PROVIDER_ERROR", "bridge",
      "Provider bridge exceeded the configured timeout.");
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(res.stdout);
  } catch {
    fail("NARRATION_ADAPTER_INVALID_RESULT", "bridge",
      "Provider bridge returned malformed output.");
  }
  const r = parsed as {
    ok?: boolean;
    error?: { kind?: string };
  };
  if (!r || typeof r !== "object" || r.ok !== true) {
    const kind = r?.error?.kind === "bad_request"
      ? "NARRATION_ADAPTER_INVALID_RESULT"
      : "NARRATION_ADAPTER_PROVIDER_ERROR";
    fail(kind, "provider", "Provider bridge reported a failure.");
  }
  return r as Record<string, unknown>;
}

/**
 * probe op — import-level dependency check, no synthesis. Throws
 * NarrationAdapterError on failure; returns provider diagnostics on success.
 */
export async function probeTtsBridge(
  provider: "edge" | "kokoro",
  opts: BridgeRunOptions & {
    kokoro?: { model_path: string; voices_path: string };
  },
): Promise<Record<string, unknown>> {
  const r = await runBridgeOp({ provider, op: "probe", ...(opts.kokoro ? { kokoro: { ...opts.kokoro, lang: "pt-br" } } : {}) }, opts);
  return (r.diagnostics as Record<string, unknown>) ?? {};
}

/**
 * list_voices op (Edge only) — live voice inventory. Throws
 * NarrationAdapterError on failure (incl. network unavailable).
 */
export async function listTtsBridgeVoices(
  language: string | undefined,
  opts: BridgeRunOptions,
): Promise<BridgeVoiceInfo[]> {
  const r = await runBridgeOp(
    { provider: "edge", op: "list_voices", ...(language ? { language } : {}) },
    opts,
  );
  const voices = r.voices;
  if (!Array.isArray(voices)) {
    fail("NARRATION_ADAPTER_INVALID_RESULT", "voices",
      "Provider bridge voice inventory is malformed.");
  }
  return (voices as BridgeVoiceInfo[]).filter(
    (v) => typeof v?.id === "string" && typeof v?.language === "string",
  );
}
