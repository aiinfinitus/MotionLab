# Phase 5 — Deterministic Video Encoding

`encodeFrameSequence(sequenceDir, outputPath, options)` encodes a
validated `ASMFrameSequence` v1 directory into a video-only H.264 MP4.

Strict boundary: the encoder never opens a SceneSpec, renders HTML,
launches a browser, or touches the timeline. **PNG sequence → FFmpeg →
MP4. Nothing else.**

## Tool authority

- Explicit `ffmpegPath` / `ffprobePath` required — **no PATH lookup**.
- Dev CLI also accepts `ASM_SCENE_FFMPEG` / `ASM_SCENE_FFPROBE` env vars.
- Tool validation: exists → spawn `-version` → version line parsed →
  `libx264` presence confirmed via `-encoders`.
- Optional strict pin: `expectedFfmpegSha256` / `expectedFfprobeSha256`
  → `VIDEO_TOOL_VERSION_MISMATCH` on mismatch (authoritative gate).
- Development authority: GyanD/codexffmpeg **7.1.1 essentials** —
  ffmpeg `b9022598…22997`, ffprobe `05e8fa63…16a8ed` (SHA-256).
  See `docs/THIRD_PARTY_PHASE_5.md` — **commercial redistribution is
  deferred; do not ship the binary in the package.**

## Input validation (before FFmpeg ever runs)

`manifest.json` must be `ASMFrameSequence` v1 with valid fps/geometry/
total_frames; frame records contiguous from index 0; every frame path
must resolve inside `<seq>/frames/` (`VIDEO_PATH_UNSAFE` on traversal);
every PNG must exist, match the manifest SHA-256
(`VIDEO_FRAME_HASH_MISMATCH`) and IHDR dimensions
(`VIDEO_FRAME_DIMENSION_MISMATCH`). Zero-frame input rejected.

## Encode profile `asm-h264-v1`

| knob | value |
|---|---|
| input | `-framerate <fps> -start_number 0 -i frames/frame-%06d.png` |
| frame sync | `-fps_mode cfr` + `-frames:v <N>` (CFR, exact count) |
| codec | libx264, preset `medium`, CRF `18` |
| pixel format | `yuv420p` |
| color | bt709 primaries/transfer/colorspace, tv range |
| GOP | `-g <fps*2>` |
| container | MP4 `+faststart`, `-an` (no audio stream) |
| metadata | `-map_metadata -1 -bitexact` (no timestamps/encoder junk) |

Measured on the corpus: **byte-identical MP4 across 3 encodes** of the
same sequence (x264 is deterministic under frame threading);
PSNR 61–65 dB, SSIM ≥ 0.99995 vs source PNGs.

## Output safety

- Encode goes to `<out>.encode.__tmp__<rand>.mp4`; only after a
  successful ffprobe contract check is it renamed to the final path.
- Default fails closed on existing output (`VIDEO_OUTPUT_EXISTS`);
  `overwrite: true` replaces after staging is verified.
- Output inside the source sequence directory is rejected.
- Source frames/manifest/sidecar are never modified or deleted.
- Timeout ceiling: `max(60s, 30s + 300ms·frames)`; abort kills the
  child and removes tmp output.
- Errors are sanitized (`VideoError`); bounded stderr tail is kept for
  diagnostics with absolute paths stripped.

## Probe contract (post-encode, fail closed)

`ffprobe -count_frames` must report: exactly 1 video stream, 0 audio,
`codec_name=h264`, `pix_fmt=yuv420p`, exact width×height,
avg_frame_rate == manifest fps, `nb_read_frames == total_frames`,
duration ≈ `total_frames/fps` (±50 ms container tolerance).

## Result + video manifest

`EncodeResult`: path, profile, fps, geometry, frameCount, durationSec,
codec/pixFmt, `videoSha256`, `sourceManifestSha256`, probe summary,
timings. `writeVideoManifest` (default) emits
`<out>.manifest.json` — `ASMEncodedVideo` v1, deterministic (basename
only, no paths/timestamps). Distinct from Phase 6 `AnimatedScenePackage`.

## Phase 6 boundary

Phase 5 output = single-scene MP4 + video manifest. Phase 6 collects
scene MP4s into `AnimatedScenePackage` v1 for AnimatedSlidesMaker;
audio, packaging, and presentation composition are not in Phase 5.
