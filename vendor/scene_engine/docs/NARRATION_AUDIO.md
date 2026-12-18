# Narration Audio Attachment — ASMNarrationAudioAttachment v1 (Phase 8C)

Phase 8C binds a **real narration audio file** to an existing
`ASMNarrationTiming` v1 document — identity and technical properties only.

It answers seven questions, deterministically:

1. Is this a valid narration audio file? (real media probe)
2. What is its actual media duration? (integer ms from ffprobe)
3. What container/codec/sample-rate/channels does it use?
4. What is its exact SHA-256 byte identity?
5. Does this audio belong to this scene? (`scene_id`)
6. Was the timing document built for this exact identity?
   (`narration_sha256` pin)
7. Does the audio duration agree with `NarrationTiming.duration_ms`
   closely enough? (configurable tolerance, default **100 ms**)

Phase 8C does **not**: generate speech (TTS), transcribe (ASR), align words,
retime anything, stretch audio/video, or mux audio into MP4. AnimatedSlidesMaker
remains the final audio-mixing authority.

## Contract layering (unchanged boundaries)

```
SceneSpec v1              → WHAT exists visually
ASMNarrationTiming v1     → WHEN speech occurs (integer ms)
ASMNarrationSyncPlan v1   → WHICH action binds to WHICH beat
ASMNarrationAudioAttach.  → WHICH audio file + WHAT it technically is
```

## The three hashes

| hash | hashes | identity |
|---|---|---|
| `narration_sha256` | canonical `NarrationTiming` | timing document identity |
| `audio_sha256` | raw audio file bytes | exact media bytes |
| attachment SHA | canonical attachment | this binding document |

Tolerance applies to **duration compatibility only** — never to byte identity.

## Format

`schemas/narration-audio-attachment-v1.schema.json` — strict
(`additionalProperties: false`), Ajv 2020:

```jsonc
{
  "format": "ASMNarrationAudioAttachment",
  "version": 1,
  "scene_id": "scene-8c",               // must equal NarrationTiming.scene_id
  "narration_sha256": "<64 hex>",       // sha256NarrationTiming(timing)
  "audio_sha256": "<64 hex>",           // streaming SHA-256 of file bytes
  "duration_ms": 500,                   // probed media duration (round(sec*1000))
  "media": {
    "container": "wav",                 // ffprobe format_name
    "codec": "pcm_s16le",               // ffprobe codec_name
    "sample_rate_hz": 48000,
    "channels": 1
  }
}
```

No filesystem path, no timestamp, no machine data — the file path is a
**runtime-only** argument and never enters the contract, errors, or output.

## API

```ts
inspectNarrationAudio(audioPath, ffprobePath, opts?)        // probe + stream sha256
createNarrationAudioAttachment(timing, audioPath, ffprobe)  // → validated attachment
verifyNarrationAudioAttachment(att, timing, audioPath, ffprobe, {toleranceMs?})
validateNarrationAudioAttachment(obj)                       // offline shape check
compareAudioToNarrationDuration(audioMs, narrationMs, tol?) // pure status helper
verifyDurationCompatibility(audioMs, timing, tol?)          // strict duration check
canonicalizeNarrationAudioAttachment(att) / sha256NarrationAudioAttachment(att)
loadNarrationAudioAttachment / writeNarrationAudioAttachment
```

`verifyNarrationAudioAttachment` checks, in order:
contract shape → timing validity → `scene_id` → `narration_sha256` →
probed media metadata equality → `audio_sha256` → duration compatibility.

## Media probe

Reuses the audited `src/video/ffmpeg-tool.ts` bridge (`runProcess`:
`shell:false`, argv array, bounded output, timeout; `validateTool`:
explicit path, version check, optional SHA-256 pin). The video probe
(`probeVideo`, asm-h264-v1 contract) is untouched.

v1 stream policy: **exactly one audio stream, zero video streams.**
Extension is never trusted — a `.dat` file containing valid PCM passes,
a text file named `.wav` is rejected.

Supported today (tested): WAV/PCM (`pcm_s16le`, `wav`). The contract is
codec-neutral — any decodable narration media ffprobe describes works;
do not promise untested formats.

## Duration policy

- Source: ffprobe stream duration (fallback `format.duration`) — never
  derived from file size or any timing document.
- Canonical unit: integer milliseconds, `Math.round(sec * 1000)`.
- Statuses: `MATCH` (diff = 0) · `WITHIN_TOLERANCE` (|diff| ≤ tolerance) ·
  `MISMATCH` (strict verification rejects with
  `NARRATION_AUDIO_DURATION_MISMATCH`).
- `difference_ms` is signed: positive = audio longer.
- Default tolerance 100 ms covers codec/container padding drift
  (MP3 encoder delay, AAC priming) while remaining far below narratable
  sync error. Configurable up to 60 s.
- Mismatches are **reported, never fixed**: no trim, stretch, or retiming.

## Error family

`NARRATION_AUDIO_*` codes (see `errors.ts`) — stable, sanitized: no fs paths,
no command lines, no stacks. Public errors carry logical paths only.

## Portability guarantees (test-covered)

| change | attachment identity |
|---|---|
| rename file | unchanged |
| copy to another dir | unchanged |
| mtime touch | unchanged |
| mutate 1 audio byte | `NARRATION_AUDIO_FILE_HASH_MISMATCH` |
| change NarrationTiming by 1 ms | `NARRATION_AUDIO_TIMING_HASH_MISMATCH` |
| different scene_id | `NARRATION_AUDIO_SCENE_MISMATCH` |

## Future boundaries

- **Phase 8D (TTS/alignment adapters):** a provider may produce
  `audio file + NarrationTiming` — 8C verifies the pair provider-neutrally.
- **Imported narration:** recorded voice + forced-alignment-generated
  `NarrationTiming` uses the same attachment contract.
- **Real voice + animation proof:** 8B visual sync + 8C attachment share
  `NarrationTiming.duration_ms` as the single temporal authority.
- **Packaging:** `AnimatedScenePackage` v1 unchanged; audio packaging is a
  later phase. Muxing stays with AnimatedSlidesMaker.
