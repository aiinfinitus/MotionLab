/**
 * Narrated-scene generation pipeline (Phase 9C2) — one stable boundary:
 *
 *   SceneSpec file + optional NarrationSyncPlan file + NarrationScript
 *   segments + provider/voice → AnimatedScenePackage v2 directory.
 *
 * Stages: validate → TTS → sync compile → frame capture → encode →
 * package export. Every stage maps failures to stable error kinds;
 * narration/timing/package contracts stay the authority — nothing is
 * hand-built downstream of the adapters.
 *
 * Cancellation: pass an AbortSignal. Adapter synthesis, bridge spawn,
 * and video encode honor it; frame capture is bounded by its own
 * timeoutMs. Hosts that kill the process get tree cleanup from the CLI
 * layer (see cli/generate-narrated-scene.ts).
 */

import { mkdirSync, readFileSync, rmSync } from "node:fs";
import { join, resolve } from "node:path";

import {
  parseAndValidateSceneSpec,
} from "../schema/validator.js";
import type { SceneSpec } from "../schema/types.js";
import { compileNarrationSync } from "../sync/compiler.js";
import { parseNarrationSyncPlan } from "../sync/validator.js";
import type { NarrationSyncPlan } from "../sync/types.js";
import { requireNarrationScript } from "../narration/adapters/script.js";
import {
  NarrationAdapterError,
} from "../narration/adapters/errors.js";
import type { NarrationAdapterErrorCode } from "../narration/adapters/errors.js";
import { generateNarrationFromTts } from "../narration/adapters/bundle.js";
import type {
  NarrationScript,
  NarrationTtsAdapter,
  NarrationTimingPrecision,
} from "../narration/adapters/types.js";
import { captureSceneFrames } from "../capture/frame-sequence.js";
import type { BrowserRef } from "../capture/frame-sequence.js";
import { encodeFrameSequence } from "../video/encoder.js";
import {
  exportAnimatedScenePackageV2,
} from "../scene-package/exporter-v2.js";
import { SyncError } from "../sync/errors.js";
import type { SyncIssue } from "../sync/errors.js";
import { CaptureError } from "../capture/errors.js";
import { VideoError } from "../video/errors.js";
import { PackageError } from "../scene-package/errors.js";

import {
  OrchestrationError,
  type GenerateNarratedSceneRequest,
  type GenerateResultOk,
  type OrchestrationErrorKind,
  type ProgressEvent,
} from "./protocol.js";
import { createTtsAdapter } from "./providers.js";

export interface GenerateOptions {
  /** Test/extension seam — defaults to the real provider registry. */
  adapterFactory?: (
    provider: string,
    runtime: GenerateNarratedSceneRequest["runtime"],
  ) => NarrationTtsAdapter<Record<string, unknown>>;
  /** Optional caller-owned browser for frame capture (batch reuse). */
  browser?: BrowserRef;
  /** Coarse phase callback — drives the CLI's stderr progress lines. */
  onProgress?: (event: ProgressEvent) => void;
  signal?: AbortSignal;
}

const DEFAULT_TIMEOUT_MS = 600_000;

function abortCheck(signal?: AbortSignal): void {
  if (signal?.aborted) {
    throw new OrchestrationError("cancelled", "Generation was cancelled.");
  }
}

function failSync(issues: SyncIssue[]): never {
  const first = issues[0];
  throw new OrchestrationError(
    "invalid_sync_plan",
    first?.message ?? "NarrationSyncPlan is invalid.",
    issues.map((i) => ({ path: i.path, message: `${i.code}: ${i.message}` })),
  );
}

const ADAPTER_ERROR_KINDS: Partial<
  Record<NarrationAdapterErrorCode, OrchestrationErrorKind>
> = {
  NARRATION_ADAPTER_SCRIPT_INVALID: "invalid_request",
  NARRATION_ADAPTER_UNSUPPORTED_CAPABILITY: "unsupported_capability",
  NARRATION_ADAPTER_UNSUPPORTED_LANGUAGE: "unsupported_capability",
  NARRATION_ADAPTER_ABORTED: "cancelled",
};

function mapAdapterError(e: unknown): never {
  if (e instanceof NarrationAdapterError) {
    const code = e.issues[0]?.code;
    const kind = (code && ADAPTER_ERROR_KINDS[code]) ?? "provider_failure";
    throw new OrchestrationError(
      kind,
      e.issues[0]?.message ?? "Narration provider failed.",
      e.issues.map((i) => ({ path: i.path, message: `${i.code}: ${i.message}` })),
    );
  }
  throw new OrchestrationError(
    "provider_failure",
    "Narration provider failed.",
  );
}

function readJsonFile(path: string, kind: OrchestrationErrorKind, label: string): unknown {
  let raw: string;
  try {
    raw = readFileSync(path, "utf8");
  } catch {
    throw new OrchestrationError(kind, `${label} file is not readable.`);
  }
  try {
    return JSON.parse(raw);
  } catch {
    throw new OrchestrationError(kind, `${label} file is not valid JSON.`);
  }
}

function loadSceneSpec(path: string): SceneSpec {
  let raw: string;
  try {
    raw = readFileSync(path, "utf8");
  } catch {
    throw new OrchestrationError(
      "invalid_scene_spec", "Scene file is not readable.");
  }
  const r = parseAndValidateSceneSpec(raw);
  if (!r.ok) {
    const first = r.errors[0];
    throw new OrchestrationError(
      "invalid_scene_spec",
      first?.message ?? "SceneSpec is invalid.",
      r.errors.slice(0, 10).map((i) => ({
        path: i.path, message: `${i.code}: ${i.message}`,
      })),
    );
  }
  return r.value;
}

function loadSyncPlan(
  path: string | undefined,
  spec: SceneSpec,
  req: GenerateNarratedSceneRequest,
): NarrationSyncPlan {
  if (path === undefined) {
    return {
      format: "ASMNarrationSyncPlan",
      version: 1,
      scene_id: spec.scene_id,
      lead_in_ms: req.narration.lead_in_ms ?? 0,
      tail_hold_ms: req.narration.tail_hold_ms ?? 0,
      bindings: [],
    };
  }
  const raw = readJsonFile(path, "invalid_sync_plan", "Sync plan");
  const r = parseNarrationSyncPlan(typeof raw === "string" ? raw : JSON.stringify(raw));
  if (!r.ok) failSync(r.errors);
  const plan = r.value;
  // The narration SHA pin can never be satisfied here: the timing document
  // is produced by TTS below. Reject rather than silently ignoring it.
  if (plan.narration_sha256 !== undefined) {
    throw new OrchestrationError(
      "invalid_sync_plan",
      "Sync plan narration pin is not allowed for generation — the timing " +
      "document is produced during this run.",
      [{ path: "narration_sha256", message: "Remove the timing pin." }],
    );
  }
  if (plan.scene_id !== spec.scene_id) {
    throw new OrchestrationError(
      "invalid_sync_plan",
      "Sync plan scene_id does not match the scene file.",
      [{ path: "scene_id", message: `plan "${plan.scene_id}" ≠ spec "${spec.scene_id}"` }],
    );
  }
  return plan;
}

export async function generateNarratedScene(
  request: GenerateNarratedSceneRequest,
  opts: GenerateOptions = {},
): Promise<GenerateResultOk> {
  const signal = opts.signal;
  const emit = (phase: ProgressEvent["phase"], index?: number, total?: number) =>
    opts.onProgress?.({ type: "progress", phase, ...(index !== undefined ? { index } : {}), ...(total !== undefined ? { total } : {}) });

  const timeoutMs = request.timeout_ms ?? DEFAULT_TIMEOUT_MS;
  const started = performance.now();
  const remaining = () => Math.max(1_000, timeoutMs - (performance.now() - started));

  const outputDir = resolve(request.output_dir);
  const workspace = `${outputDir}.workspace`;

  emit("validate_scene");
  abortCheck(signal);

  // ── 1. SceneSpec ──────────────────────────────────────────────
  const spec = loadSceneSpec(request.scene_spec_path);

  // ── 2. Sync plan (explicit file or empty auto-plan) ───────────
  const plan = loadSyncPlan(request.sync_plan_path, spec, request);

  // ── 3. NarrationScript ────────────────────────────────────────
  let script: NarrationScript;
  try {
    script = requireNarrationScript({
      scene_id: spec.scene_id,
      ...(request.narration.language
        ? { language: request.narration.language } : {}),
      segments: request.narration.segments,
    });
  } catch (e) {
    mapAdapterError(e);
  }

  // Fail fast: every plan binding must reference a script segment —
  // cheaper than discovering it after TTS + capture.
  const segIds = new Set(script!.segments.map((s) => s.id));
  const badBinding = plan.bindings.find((b) => !segIds.has(b.segment_id));
  if (badBinding) {
    throw new OrchestrationError(
      "invalid_sync_plan",
      `Sync plan binds segment "${badBinding.segment_id}" which is not ` +
      "a narration beat.",
      [{ path: "bindings", message: "segment_id not in narration.segments" }],
    );
  }

  // ── 4. Provider ───────────────────────────────────────────────
  const factory = opts.adapterFactory ?? createTtsAdapter;
  const adapter = factory(request.tts.provider, request.runtime);
  const availability = adapter.describeAvailability?.() ?? { available: true as const };
  if (!availability.available) {
    throw new OrchestrationError(
      "provider_unavailable",
      `Narration provider "${adapter.adapter_id}" is unavailable ` +
      `(${availability.reason}).`,
    );
  }
  const precision: NarrationTimingPrecision = request.tts.precision
    ?? (adapter.capabilities.supports_word_timestamps ? "word" : "segment");

  // ── 5. TTS → NarrationTiming + attachment + audio ─────────────
  emit("synthesize_narration");
  abortCheck(signal);
  const ttsWorkDir = join(workspace, "tts");
  mkdirSync(ttsWorkDir, { recursive: true });
  const audioPath = join(workspace, "narration.wav");
  const generation = await (async () => {
    try {
      return await generateNarrationFromTts(adapter, {
        script: script!,
        timing: precision,
        voice_id: request.tts.voice,
      }, {
        ffprobePath: request.runtime.ffprobe_path,
        workDir: workspace,
        persistTo: audioPath,
        ...(signal ? { signal } : {}),
      }, {
        ...(signal ? { signal } : {}),
        adapterOptions: {
          workDir: ttsWorkDir,
          timeoutMs: remaining(),
          ...(request.tts.inter_segment_pause_ms !== undefined
            ? { interSegmentPauseMs: request.tts.inter_segment_pause_ms } : {}),
          ...(request.tts.speed !== undefined
            ? { speed: request.tts.speed } : {}),
        } as Record<string, unknown>,
      });
    } catch (e) {
      if (e instanceof OrchestrationError) throw e;
      mapAdapterError(e);
    }
  })();
  const timing = generation!.timing;
  const attachment = generation!.attachment;
  const hasWordTiming = timing.segments.some(
    (s) => Array.isArray(s.words) && s.words.length > 0);

  // ── 6. Sync compile → merged spec ─────────────────────────────
  emit("compile_sync");
  abortCheck(signal);
  const leadIn = plan.lead_in_ms ?? 0;
  const tailHold = plan.tail_hold_ms ?? 0;
  let merged: SceneSpec;
  if (request.sync_plan_path === undefined) {
    // Default policy (no plan supplied): narration owns duration, scene
    // animations pass through untouched. We never invent visual behavior —
    // the NarrationSyncPlan contract requires ≥1 binding, so the empty
    // auto-plan is resolved here instead of being validated as a plan.
    merged = {
      ...spec,
      duration_sec: (leadIn + timing.duration_ms + tailHold) / 1000,
    };
  } else {
    try {
      merged = compileNarrationSync(spec, timing, plan).scene;
    } catch (e) {
      if (e instanceof SyncError) failSync(e.issues);
      throw e;
    }
  }

  // ── 7. Frames + video ─────────────────────────────────────────
  emit("capture_frames", 0, 0);
  abortCheck(signal);
  const framesDir = join(workspace, "frames");
  try {
    await captureSceneFrames(merged, framesDir, {
      timeoutMs: remaining(),
      ...(request.asset_root ? { assetRoot: request.asset_root } : {}),
      ...(opts.browser ? { browser: opts.browser } : {}),
      onProgress: (index, total) => emit("capture_frames", index, total),
    });
  } catch (e) {
    if (e instanceof OrchestrationError) throw e;
    if (e instanceof CaptureError) {
      throw new OrchestrationError(
        "render_failure", `Scene capture failed (${e.code}).`);
    }
    throw new OrchestrationError("render_failure", "Scene capture failed.");
  }

  emit("encode_video");
  abortCheck(signal);
  const videoPath = join(workspace, "scene.mp4");
  try {
    await encodeFrameSequence(framesDir, videoPath, {
      ffmpegPath: request.runtime.ffmpeg_path,
      ffprobePath: request.runtime.ffprobe_path,
      timeoutMs: remaining(),
      ...(signal ? { signal } : {}),
    });
  } catch (e) {
    if (e instanceof OrchestrationError) throw e;
    if (e instanceof VideoError) {
      throw new OrchestrationError(
        "render_failure", `Video encoding failed (${e.code}).`);
    }
    throw new OrchestrationError("render_failure", "Video encoding failed.");
  }

  // ── 8. AnimatedScenePackage v2 ────────────────────────────────
  emit("export_package");
  abortCheck(signal);
  try {
    const res = await exportAnimatedScenePackageV2({
      producer: "asm-scene-engine",
      scenes: [{
        id: spec.scene_id,
        videoPath,
        ...(request.scene_title ? { title: request.scene_title } : {}),
        narration: {
          audioPath: generation!.audio.path,
          timing,
          attachment,
          leadInMs: leadIn,
          tailHoldMs: tailHold,
        },
      }],
    }, outputDir, {
      overwrite: false,
      ffprobePath: request.runtime.ffprobe_path,
    });
    emit("complete");
    return {
      protocol: "asm-scene-generation",
      version: 1,
      status: "ok",
      package_path: res.outputPath,
      scene_id: spec.scene_id,
      ...(request.scene_title ? { title: request.scene_title } : {}),
      duration_ms: Math.round(merged.duration_sec * 1000),
      narration_duration_ms: timing.duration_ms,
      lead_in_ms: leadIn,
      tail_hold_ms: tailHold,
      precision: hasWordTiming ? "word" : "segment",
      segment_count: timing.segments.length,
      has_word_timing: hasWordTiming,
      adapter_id: generation!.adapter.adapter_id,
      adapter_version: generation!.adapter.adapter_version,
    };
  } catch (e) {
    if (e instanceof OrchestrationError) throw e;
    if (e instanceof PackageError) {
      throw new OrchestrationError(
        "package_failure", `Package export failed (${e.code}).`);
    }
    throw new OrchestrationError("package_failure", "Package export failed.");
  } finally {
    if (!request.keep_workspace) {
      try {
        rmSync(workspace, { recursive: true, force: true });
      } catch {
        /* best-effort workspace cleanup */
      }
    }
  }
}
