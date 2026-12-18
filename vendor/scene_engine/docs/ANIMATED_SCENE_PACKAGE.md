# AnimatedScenePackage v1 — Exporter

Phase 6. The exporter takes **already-encoded scene MP4s** (e.g. Phase 5
`encodeFrameSequence` output) and emits the *existing* `AnimatedScenePackage`
v1 contract owned by AnimatedSlidesMaker
(`slide_import/scene_package.py`). ASM Scene Engine does not own or extend
this format — it produces it.

## Contract (verified against the importer, read-only)

**Container: a plain directory.** ZIP is explicitly rejected by the v1
importer ("ZIP não suportado no AnimatedScenePackage v1. Use um
diretório."). There is no archive and no package-file extension:

```
<package-dir>/
  manifest.json
  scenes/
    scene-001.mp4
    scene-002.mp4
    ...
```

`manifest.json` (UTF-8, strict keys — unknown keys are rejected):

```json
{
  "format": "AnimatedScenePackage",
  "version": 1,
  "producer": "ASM Scene Engine",
  "scenes": [
    {"id": "01-title-only", "video": "scenes/scene-001.mp4", "title": "Abertura"}
  ]
}
```

| Field | Constraint (importer-enforced, mirrored by the exporter) |
|---|---|
| top-level keys | exactly `format`, `version`, `producer`, `scenes` |
| `format` | literal `"AnimatedScenePackage"` |
| `version` | int, 1 (importer accepts ≤1; we always emit 1) |
| `producer` | optional string, 1–128 chars after trim |
| `scenes` | non-empty list, ≤ 50 (`MAX_SCENES`) |
| scene keys | exactly `id`, `video`, `title` |
| `id` | 1–64 chars, `[A-Za-z0-9_.-]+`, not all dots, unique |
| `video` | POSIX relative path, `scenes/*.mp4`, no `\`/`:`/abs/`..`, unique file |
| `title` | optional string, ≤200 chars after trim (empty → omitted) |
| media | importer probes every video: usable video stream, duration>0, w>0, h>0 |

Importer extras: unreferenced files in the package are tolerated by
`inspect`/`import` (the exporter still never emits them); import is
all-or-nothing via staging + atomic rename; every video is re-probed
after copy (TOCTOU defense).

## Exporter

```ts
exportAnimatedScenePackage(
  {
    producer?: string,                       // default "ASM Scene Engine"
    scenes: [{ id, videoPath, title? }, ...] // MP4s already encoded
  },
  outputDir,
  { overwrite?: boolean, ffprobePath?: string }
): Promise<PackageExportResult>
```

Behavior:

- Validates ids, titles, producer, count and duplicates **before** writing.
- Validates each source: exists, is a file, non-empty, ISO-BMFF `ftyp`
  box present; with `ffprobePath` additionally runs the Phase 5
  `probeVideo` and requires a usable video stream (w/h/duration > 0).
- **Never re-encodes.** Source MP4 bytes are copied verbatim; the
  packaged file is SHA-256-identical to the source (self-checked after
  staging and proven again post-import).
- Canonical internal names `scenes/scene-NNN.mp4` — independent of
  source path, directory, filename and mtime.
- Manifest is deterministic: fixed key order, 2-space JSON, LF, UTF-8,
  no BOM, no timestamps, no absolute paths.
- Stages to `<out>.package.__tmp__<rand>`, self-validates, promotes via
  rename. Existing output fails closed (`PACKAGE_OUTPUT_EXISTS`) unless
  `overwrite: true`. Staging is removed on any failure. Sources are
  never modified.

`PackageExportResult` reports `packageSha256` — a deterministic digest
over manifest bytes + ordered `path → video-sha256` pairs (a directory
has no single file hash; the digest plays that role and was identical
across 3 independent exports).

## Inspector

```ts
inspectAnimatedScenePackage(packageDir): PackageInspection
```

Read-only validator/enumerator: strict manifest keys, id/path rules,
per-scene sha256 + byte size, and `unexpectedEntries` — for tests and
diagnostics. It does not import anything.

## CLI

```
npm run export:package -- <request.json> --out <package-dir> [--overwrite] [--ffprobe <path>]
```

`request.json`: `{ "producer": "...", "scenes": [{ "id", "videoPath", "title"? }] }`

## Boundaries

- No SceneSpec, frame sequences, capture manifests, encoded-video
  sidecars, FFmpeg metadata or diagnostics enter the package — only
  `manifest.json` + `scenes/*.mp4`.
- No FFmpeg/ffprobe is spawned for writing (optional source probe
  only). No browser. No network. No audio tracks are created.
- Extras like `sha256`/`fps` fields are deliberately omitted — the
  importer rejects unknown keys.

## Cross-project validation evidence

Verified against AnimatedSlidesMaker @ `bf4520006919fc86191d3362e56b3cf2c7798fa3`:

- `inspect_scene_package` + `import_scene_package` accepted both the
  1-scene and 4-scene packages; imported order `01, 04, 07, 08`
  preserved exactly; titles (incl. `Coração e circulação 🫀`) and
  producer round-tripped; `has_audio: false` for every scene;
  imported video bytes SHA-256-identical to the Phase 5 sources.
- Real-importer negative cases all rejected: version 2, empty scenes,
  duplicate id, traversal (`../`), missing video, wrong format,
  unknown top/scene key, corrupt MP4, ZIP container.
