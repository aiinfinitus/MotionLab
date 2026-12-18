/**
 * Host orchestration protocol (Phase 9C2) — the stable machine boundary
 * between an embedding product (e.g. AnimatedSlidesMaker) and this engine.
 *
 *   host → JSON request (file or stdin) → engine → JSON result on stdout
 *
 * Protocol identity is independent of the SceneSpec/NarrationTiming/Package
 * versions: "asm-scene-generation" version 1 covers ONLY the command
 * envelope. Logs and progress events go to stderr (`asm-progress <json>`
 * lines); stdout carries exactly one JSON result object.
 *
 * Exit codes are stable classes — hosts must branch on them, not stderr text:
 *   0   success
 *   1   unexpected internal error
 *   2   CLI usage error
 *   10  invalid request envelope
 *   11  invalid SceneSpec
 *   12  invalid NarrationSyncPlan / sync compile failure
 *   13  unsupported capability (unknown provider, precision, voice)
 *   20  provider unavailable (missing dependency/model, network down)
 *   21  provider failure (synthesis call rejected)
 *   30  render failure (browser capture / video encode)
 *   31  package failure (AnimatedScenePackage export)
 *   40  cancelled (SIGTERM/SIGINT or abort signal)
 */

export const ORCHESTRATION_PROTOCOL = "asm-scene-generation";
export const ORCHESTRATION_VERSION = 1;

export const ORCH_EXIT = {
  OK: 0,
  INTERNAL: 1,
  USAGE: 2,
  INVALID_REQUEST: 10,
  INVALID_SCENE_SPEC: 11,
  INVALID_SYNC_PLAN: 12,
  UNSUPPORTED_CAPABILITY: 13,
  PROVIDER_UNAVAILABLE: 20,
  PROVIDER_FAILURE: 21,
  RENDER_FAILURE: 30,
  PACKAGE_FAILURE: 31,
  CANCELLED: 40,
} as const;

export type OrchestrationErrorKind =
  | "invalid_request"
  | "invalid_scene_spec"
  | "invalid_sync_plan"
  | "unsupported_capability"
  | "provider_unavailable"
  | "provider_failure"
  | "render_failure"
  | "package_failure"
  | "cancelled"
  | "internal";

export const ERROR_KIND_TO_EXIT: Record<OrchestrationErrorKind, number> = {
  invalid_request: ORCH_EXIT.INVALID_REQUEST,
  invalid_scene_spec: ORCH_EXIT.INVALID_SCENE_SPEC,
  invalid_sync_plan: ORCH_EXIT.INVALID_SYNC_PLAN,
  unsupported_capability: ORCH_EXIT.UNSUPPORTED_CAPABILITY,
  provider_unavailable: ORCH_EXIT.PROVIDER_UNAVAILABLE,
  provider_failure: ORCH_EXIT.PROVIDER_FAILURE,
  render_failure: ORCH_EXIT.RENDER_FAILURE,
  package_failure: ORCH_EXIT.PACKAGE_FAILURE,
  cancelled: ORCH_EXIT.CANCELLED,
  internal: ORCH_EXIT.INTERNAL,
};

/** Sanitized orchestration failure — carries kind, never raw stacks/paths. */
export class OrchestrationError extends Error {
  constructor(
    readonly kind: OrchestrationErrorKind,
    message: string,
    /** Optional machine issue list for diagnostics (sanitized). */
    readonly issues?: { path: string; message: string }[],
  ) {
    super(message);
    this.name = "OrchestrationError";
  }
}

/** Runtime tool/asset paths supplied by the host — never user-controlled. */
export interface OrchestrationRuntime {
  /** Python interpreter that can import edge_tts / kokoro_onnx. */
  python_path: string;
  ffmpeg_path: string;
  ffprobe_path: string;
  /** Kokoro only — required when provider is "kokoro-onnx". */
  kokoro_model_path?: string;
  kokoro_voices_path?: string;
  /** Override for providers/tts-bridge.py (default: package copy). */
  tts_bridge_path?: string;
  /**
   * Packaged runtime (Phase 9D): full argv array for the TTS bridge
   * process, replacing <python_path> <tts_bridge_path>. argv[0] is an
   * explicit trusted executable (e.g. the host's self-bridge mode);
   * remaining entries are fixed arguments — never user input.
   */
  tts_bridge_argv?: string[];
}

export interface NarrationSegmentInput {
  id: string;
  text: string;
}

export interface GenerateNarratedSceneRequest {
  protocol: typeof ORCHESTRATION_PROTOCOL;
  version: typeof ORCHESTRATION_VERSION;
  /** Absolute path to a SceneSpec JSON file (read-only input). */
  scene_spec_path: string;
  /** Optional NarrationSyncPlan JSON file. Absent → empty plan
   *  (scene animations keep authored timing; duration follows narration). */
  sync_plan_path?: string;
  scene_title?: string;
  narration: {
    language?: string;
    segments: NarrationSegmentInput[];
    /** Applied only when no sync plan file is supplied. */
    lead_in_ms?: number;
    tail_hold_ms?: number;
  };
  tts: {
    /** Stable adapter id: "ms-edge-tts" | "kokoro-onnx". */
    provider: string;
    voice: string;
    /** Defaults to "word" when the adapter supports it, else "segment". */
    precision?: "word" | "segment";
    inter_segment_pause_ms?: number;
    /** Kokoro synthesis speed. */
    speed?: number;
  };
  runtime: OrchestrationRuntime;
  /** Optional root for local_file/generated assets referenced by the
   *  SceneSpec; resolved with realpath containment at capture time. */
  asset_root?: string;
  /** Package directory to create (AnimatedScenePackage v2 root). */
  output_dir: string;
  /** Keep intermediate workspace for diagnostics (default false). */
  keep_workspace?: boolean;
  /** Overall bound (default 600000, max 3600000). */
  timeout_ms?: number;
}

export interface DescribeProvidersRequest {
  protocol: typeof ORCHESTRATION_PROTOCOL;
  version: typeof ORCHESTRATION_VERSION;
  runtime: OrchestrationRuntime;
  /** When true, query live provider voice inventory (network for Edge). */
  include_voices?: boolean;
  /** Restrict voice inventory to one adapter id. */
  provider?: string;
  /** Optional BCP-47 language filter for the voice inventory. */
  language?: string;
  /** Bound for network voice lookups (default 30000). */
  timeout_ms?: number;
}

export interface ProgressEvent {
  type: "progress";
  phase:
    | "validate_scene"
    | "synthesize_narration"
    | "compile_sync"
    | "capture_frames"
    | "encode_video"
    | "export_package"
    | "complete";
  /** Optional coarse detail (e.g. frame index/total — honest numbers only). */
  index?: number;
  total?: number;
}

export interface GenerateResultOk {
  protocol: typeof ORCHESTRATION_PROTOCOL;
  version: typeof ORCHESTRATION_VERSION;
  status: "ok";
  package_path: string;
  scene_id: string;
  title?: string;
  duration_ms: number;
  narration_duration_ms: number;
  lead_in_ms: number;
  tail_hold_ms: number;
  precision: "word" | "segment";
  segment_count: number;
  has_word_timing: boolean;
  adapter_id: string;
  adapter_version: string;
}

export interface OrchestrationResultError {
  protocol: typeof ORCHESTRATION_PROTOCOL;
  version: typeof ORCHESTRATION_VERSION;
  status: "error";
  error: {
    kind: OrchestrationErrorKind;
    message: string;
    issues?: { path: string; message: string }[];
  };
}

export interface ProviderVoiceInfo {
  voice_id: string;
  language: string;
  label?: string;
}

export interface ProviderDescription {
  adapter_id: string;
  adapter_version: string;
  capabilities: Record<string, unknown>;
  available: boolean;
  /** Stable reason when unavailable (no paths). */
  reason?: string;
  voices?: ProviderVoiceInfo[];
  /** "ok" | "unavailable" — voice inventory may fail independently. */
  voices_status?: string;
}

export interface DescribeResultOk {
  protocol: typeof ORCHESTRATION_PROTOCOL;
  version: typeof ORCHESTRATION_VERSION;
  status: "ok";
  providers: ProviderDescription[];
}
