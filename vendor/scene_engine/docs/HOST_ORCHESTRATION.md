# Host Orchestration — `asm-scene-generation` v1 (Phase 9C2)

Single stable process boundary between a host application (e.g.
AnimatedSlidesMaker) and the ASM Scene Engine. The host supplies a
validated SceneSpec file, narration beats, provider + voice, and runtime
tool paths; the engine returns an **AnimatedScenePackage v2** directory
plus a machine-readable result. The engine never sees or mutates host
project state.

```
host                          engine (child process)
  │  spawn(argv, shell=false)     │
  │  --request <file.json>        │
  │                               │  validate → TTS → sync → capture
  │  stderr: asm-progress {...}   │  → encode → package v2
  │                               │
  │  stdout: single JSON result   │
  │  exit code                    │
```

## Entry points

| CLI | npm script | purpose |
|---|---|---|
| `dist/src/cli/generate-narrated-scene.js` | `generate:narrated-scene` | full pipeline → package |
| `dist/src/cli/describe-providers.js` | `describe:providers` | availability + voices |

Both accept `--request <path>` (JSON file, ≤1 MiB). stdout carries
exactly one JSON result; all diagnostics and `asm-progress` lines go to
stderr. No shell is ever involved; the host passes argv arrays.

## Envelope

```json
{
  "protocol": "asm-scene-generation",
  "version": 1,
  "...": "operation-specific fields"
}
```

Unknown fields are rejected at every level (`request`, `narration`,
`tts`, `runtime`).

## `generate-narrated-scene` request

```json
{
  "protocol": "asm-scene-generation",
  "version": 1,
  "scene_spec_path": "abs/path/scene.json",
  "sync_plan_path": "abs/path/plan.json",        // optional
  "scene_title": "optional display title",
  "narration": {
    "language": "pt-BR",                          // optional BCP-47
    "segments": [{"id": "beat-001", "text": "…"}], // ids [A-Za-z0-9_.-]
    "lead_in_ms": 0, "tail_hold_ms": 400           // optional, ≤60000
  },
  "tts": {
    "provider": "ms-edge-tts" | "kokoro-onnx",
    "voice": "pt-BR-FranciscaNeural",
    "precision": "word" | "segment",              // optional
    "inter_segment_pause_ms": 0,                   // optional
    "speed": 1.0                                   // optional 0.5–2.0
  },
  "runtime": {
    "python_path": "…", "ffmpeg_path": "…", "ffprobe_path": "…",
    "kokoro_model_path": "…", "kokoro_voices_path": "…",   // kokoro only
    "tts_bridge_path": "…",                                // optional
    "tts_bridge_argv": ["exe", "arg", "…"]                 // optional (see below)
  },
  "output_dir": "abs/path/package-out",
  "timeout_ms": 600000,          // optional, [5000, 3600000]
  "keep_workspace": false        // optional, default deletes workspace
}
```

Pipeline: `validate_scene → synthesize_narration → compile_sync →
capture_frames → encode_video → export_package → complete`.

**Sync plan**: if `sync_plan_path` is omitted, the default policy is
*no bindings* — narration owns duration (`lead_in + duration + tail_hold`)
and SceneSpec animations pass through untouched. No visual behavior is
invented. A supplied plan is validated by `parseNarrationSyncPlan`;
`narration_sha256` pins are rejected (timing does not exist yet), and
every bound `segment_id` must exist in `narration.segments`.

## `describe-providers` request

```json
{
  "protocol": "asm-scene-generation", "version": 1,
  "runtime": { "…same…": "…" },
  "provider": "ms-edge-tts",        // optional filter
  "language": "pt-BR",              // optional voice filter
  "include_voices": true,
  "timeout_ms": 30000
}
```

Result `providers[]`: `adapter_id`, `adapter_version`, `available`,
`reason`, `capabilities` (`supports_word_timestamps`,
`supports_segment_timestamps`, `requires_network`,
`supported_languages`), `voices[]` (`voice_id`, `language`, `label`),
`voices_status`.

Kokoro voices come from the adapter registry (`KOKORO_VOICES`); Edge
voices are discovered live through the Python bridge (`list_voices`),
never hardcoded.

## Results

Success (exit 0):

```json
{
  "protocol": "asm-scene-generation", "version": 1, "status": "ok",
  "package_path": "…/package-out",
  "scene_id": "…", "title": "…",
  "duration_ms": 7960, "narration_duration_ms": 7560,
  "lead_in_ms": 0, "tail_hold_ms": 400,
  "precision": "word", "segment_count": 3, "has_word_timing": true,
  "adapter_id": "ms-edge-tts", "adapter_version": "1.0.0"
}
```

Failure (non-zero exit):

```json
{"protocol": "asm-scene-generation", "version": 1, "status": "error",
 "error": {"kind": "provider_failure", "message": "…",
           "issues": [{"path": "…", "message": "…"}]}}
```

`error.message`/`issues` never contain absolute paths, tracebacks, or
provider internals.

## Exit codes

| code | meaning |
|---|---|
| 0 | success |
| 10 | `invalid_request` (envelope/fields) |
| 11 | `invalid_scene_spec` |
| 12 | `invalid_sync_plan` |
| 13 | `unsupported_capability` (provider/voice/precision) |
| 20 | `provider_unavailable` |
| 21 | `provider_failure` |
| 22 | `cancelled` |
| 30 | `render_failure` (capture/encode) |
| 31 | `package_failure` |
| 99 | `internal` |

## Progress events (stderr)

```
asm-progress {"type":"progress","phase":"capture_frames","index":12,"total":239}
```

Plain stderr lines are diagnostics — hosts MUST ignore non-`asm-progress`
lines and MUST bound stderr.

## Runtime/tool paths

The engine never resolves tools implicitly: `python_path`,
`ffmpeg_path`, `ffprobe_path` come from the host configuration. The TTS
bridge defaults to `<repo>/providers/tts-bridge.py`; override via
`runtime.tts_bridge_path` (needed when running from `dist/` payload
without the repo tree).

`runtime.tts_bridge_argv` (optional, ≤16 non-empty strings) replaces
`<python_path> <bridge_path>` entirely: the bridge process is spawned
as `argv[0]` (validated with `existsSync`) + `argv[1:]`, still under
`shell:false` with the same stdin/stdout JSON protocol. This is for
hosts that embed the bridge inside their own trusted executable —
e.g. a packaged runtime invoking `["AnimatedSlidesMaker.exe",
"--internal-asm-tts-bridge"]`. `python_path` remains required in the
envelope for adapter availability checks even when the argv form is
used.

## Security contract for hosts

- `shell: false`, argv arrays, explicit executable paths;
- request via file, never stringified into argv;
- bound stdout/stderr; parse only the last stdout JSON line;
- kill the child process tree on cancel/timeout;
- the result `package_path` must equal the requested `output_dir`;
- import the package only through the host's own package validator —
  the engine's output is untrusted input at the boundary.
