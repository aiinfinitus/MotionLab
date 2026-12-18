# AnimatedScenePackage v2 — Narrated Scene Packages

Phase 9A. `exportAnimatedScenePackageV2` packages **already-produced**
scene MP4s plus optional narration resources into the v2 directory
contract shared with AnimatedSlidesMaker
(`slide_import/scene_package.py`).

v1 remains frozen: `exportAnimatedScenePackage` keeps producing
`version: 1` manifests with byte-identical semantics — the v2 exporter
is a separate module (`src/scene-package/exporter-v2.ts`).

## Layout

```
<package-dir>/
  manifest.json
  scenes/
    scene-001.mp4          # canonical names, as in v1
    scene-002.mp4
    scene-003.mp4
  narration/               # only files referenced by manifest entries
    scene-001.audio.wav    # narration bytes, copied verbatim
    scene-001.timing.json  # canonical ASMNarrationTiming v1 + "\n"
    scene-001.attachment.json  # canonical ASMNarrationAudioAttachment v1
    scene-003.audio.wav
    scene-003.timing.json
    scene-003.attachment.json
```

## Manifest (strict keys — unknown keys rejected by the importer)

```json
{
  "format": "AnimatedScenePackage",
  "version": 2,
  "producer": "ASM Scene Engine",
  "scenes": [
    {
      "id": "scene-001",
      "video": "scenes/scene-001.mp4",
      "title": "optional",
      "narration": {
        "audio": "narration/scene-001.audio.wav",
        "timing": "narration/scene-001.timing.json",
        "attachment": "narration/scene-001.attachment.json",
        "lead_in_ms": 0,
        "tail_hold_ms": 499
      }
    },
    { "id": "scene-002", "video": "scenes/scene-002.mp4" }
  ]
}
```

- `narration` is **optional per scene** — mixed narrated/visual-only
  packages are valid. A v2 scene without narration is identical to a
  v1 scene entry.
- `audio`/`timing`/`attachment` are required when `narration` is present.
- `lead_in_ms`/`tail_hold_ms` are optional non-negative integer ms —
  visual padding outside the narration domain (omitted when 0). The
  importer expects `video_duration ≈ lead_in + timing.duration_ms +
  tail_hold` within one frame of the probed FPS.

## Resource naming (scene↔narration binding)

The file stem of every narration resource **must equal the video stem**
(`scenes/scene-001.mp4` → `narration/scene-001.*`). The association is
unambiguous by convention; the importer enforces it.

Allowed audio extensions: `.wav .mp3 .m4a .aac .ogg .flac` — the media
already accepted by `NarrationAudioAttachment`; WAV is not required.

## Export API

```ts
await exportAnimatedScenePackageV2(
  {
    producer: "optional",               // default engine identity
    scenes: [
      {
        id: "scene-001",
        videoPath: "/abs/already-encoded.mp4",
        title: "optional",
        narration: {                    // omit for visual-only
          audioPath: "/abs/already-produced.wav",
          timing,                       // NarrationTiming (object)
          attachment,                   // NarrationAudioAttachment
          leadInMs: 0,                  // optional
          tailHoldMs: 499,              // optional
        },
      },
    ],
  },
  outputDir,
  { overwrite: true, ffprobePath },     // ffprobePath enables media checks
);
```

## Export-time verification (no bypass)

Before writing anything the exporter checks, per narrated scene:

1. `validateNarrationTiming` — contract shape and bounds.
2. `validateNarrationAudioAttachment` — contract shape.
3. `timing.scene_id === attachment.scene_id === scene.id`.
4. `attachment.narration_sha256 === sha256NarrationTiming(timing)`.
5. `sha256(audio bytes) === attachment.audio_sha256`.
6. With `ffprobePath`: `verifyNarrationAudioAttachment` against the real
   file (media metadata, duration compatibility), plus
   `|video_ms − (leadIn + timing.duration_ms + tailHold)| ≤ one frame + 1 ms`.

## Integrity and determinism

- Video and audio bytes are copied **verbatim** (SHA-256 compared after
  staging — `PACKAGE_SELF_CHECK_FAILED` on divergence). No re-encode,
  no resample, no normalization.
- Timing/attachment are written as **canonical JSON** — equal inputs
  produce identical package bytes.
- `packageSha256` covers manifest bytes + ordered path/hash pairs —
  stable across source paths and file mtimes (verified by tests:
  repeat export, cross-directory, mtime change, fresh Node process).
- No absolute paths, timestamps, or machine identity anywhere in the
  package.
- Export goes through a `*.pkg-tmp-*` staging dir + `renameSync` —
  a failed export never leaves a package-looking directory.

## What the exporter never does

- No TTS, no provider calls, no network.
- No rendering, encoding, or muxing — it packages already-produced
  artifacts.
- No `NarrationSyncPlan` — the synchronized MP4 already encodes the
  visual timing; SyncPlan is a compile-time artifact, not a package
  resource.

## Consumer contract (AnimatedSlidesMaker)

The importer re-validates everything — schema, paths, hashes, media
metadata, durations — before copying into project-owned storage.
`narration/` files travel with the package so later phases can do
captions/editing/diagnostics; Phase 9A imports but does not yet mix or
render subtitles from them.
