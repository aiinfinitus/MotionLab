# Phase 4 — Deterministic Frame Capture

`captureSceneFrames(spec, outputDir, options)` consumes the Phase-3
authoritative timeline and emits a lossless PNG sequence that Phase 5
will encode. This module does **not** touch FFmpeg/MP4/audio.

## Output contract (`ASMFrameSequence` v1)

```
<outputDir>/
  manifest.json        # deterministic identity + per-frame SHA-256
  frames.sha256        # "<sha256>  frames/frame-NNNNNN.png" per line
  frames/
    frame-000000.png   # opaque PNG, exactly <canvas> px
    ...
    frame-(N-1).png    # N = timeline.totalFrames, never N+1
```

- Fixed 6-digit numbering; forward sequential order 0..N-1.
- Manifest contains: scene id, engine version (+ optional caller-supplied
  `engine_revision`), `scene_spec_sha256`, fps, canvas, total_frames,
  browser fingerprint, and every frame `{index, file, sha256, bytes}`.
- No timestamps, absolute paths, user/machine names → identical content
  across identical authoritative runs.
- Timing/perf metrics live in the returned `timings` (diagnostics),
  never in the manifest.

## Authoritative environment

- Bundled Playwright Chromium only, pinned `153.0.8010.12`
  (`AUTHORITATIVE_CHROMIUM_VERSION`); version mismatch →
  `CAPTURE_BROWSER_VERSION_MISMATCH`.
- System Chrome/Edge launch fallback is **preview-only**; authoritative
  mode rejects non-bundled labels (`CAPTURE_BROWSER_UNAVAILABLE`).
- `deviceScaleFactor = 1`, viewport = exact canvas, opaque PNG, network
  route-blocked (any external request → `CAPTURE_NETWORK_ATTEMPT`).
- `missingAssetMode = "error"` — placeholder boxes are preview-only.

## Fresh-session policy (Phase 3A F2 mitigation)

Every scene capture creates a **fresh browser context + page** inside
the shared bundled-Chromium process, then closes it. Phase 3A showed a
≤3/255 raster epsilon on ≤4 pixels only after heavily reused sessions;
fresh contexts make captures byte-deterministic (verified by test:
two fresh-context sequences produce identical frame hashes and
identical manifests). A browser process may be shared across scenes —
context-per-scene is the authoritative boundary.

## Seek protocol (per frame)

1. `__ASM_TIMELINE__.seekFrame(f)` (absolute state recompute, no history)
2. await `__ASM_FRAME_READY__ === f` — else `CAPTURE_FRAME_OUT_OF_SYNC`
3. `requestAnimationFrame` ×2 — **paint-flush barrier only**; rAF never
   feeds timeline time (seek-controlled frame clock)
4. `#asm-scene-root` element screenshot → exact-canvas opaque PNG
5. verify PNG IHDR dims = canvas → write → SHA-256 → next frame

Screenshot failure aborts the scene (`CAPTURE_FRAME_FAILED`) — a
sequence is authoritative only when complete.

## Atomic output

Frames are written under `<out>.capture.__tmp__<rand>` (recognizable,
never authoritative). After all N frames pass completeness checks
(count, contiguity, dims, hash recompute) the directory is promoted to
`<out>` via rename. Existing `<out>` → `CAPTURE_OUTPUT_EXISTS` unless
`overwrite: true` (staging verified before the old dir is removed).
Crashes may orphan `*.capture.__tmp__*` dirs — safe to delete, never
valid output. No resume: a failed scene recaptures from frame 0.

## Errors (sanitized)

`CAPTURE_BROWSER_UNAVAILABLE`, `CAPTURE_BROWSER_VERSION_MISMATCH`,
`CAPTURE_FRAME_OUT_OF_SYNC`, `CAPTURE_FRAME_FAILED`,
`CAPTURE_OUTPUT_EXISTS`, `CAPTURE_OUTPUT_INVALID`,
`CAPTURE_ASSET_MISSING`, `CAPTURE_NETWORK_ATTEMPT`,
`CAPTURE_DIMENSION_MISMATCH` — context is frame number/logical id only.

## CLI

```
npm run capture:frames -- <spec.json> --out <dir> [--overwrite] [--asset-root <dir>]
```

Prints scene id, fps, canvas, frame count, per-frame timing
(avg/p50/p95), total bytes, output + manifest paths.

## Phase 5 boundary

Phase 4 ends at the lossless PNG sequence + manifest. Phase 5 consumes
`frames/` (+ fps from `manifest.json`) and owns H.264/pixel-format/MP4
container encoding. Nothing here encodes video.
