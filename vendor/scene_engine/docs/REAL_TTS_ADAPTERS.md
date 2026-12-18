# Real TTS Provider Adapters (Phase 8D1)

Two real providers implement the provider-neutral `NarrationTtsAdapter`
contract from Phase 8D:

| adapter | id | online | segment timing | word timing | API key |
|---|---|---|---|---|---|
| `MicrosoftEdgeTtsAdapter` | `ms-edge-tts` | **yes** (`requires_network`) | yes | yes (real `WordBoundary`) | no |
| `KokoroOnnxTtsAdapter` | `kokoro-onnx` | **no** (local ONNX) | yes | **no** — never fabricated | no |

## Architecture

```text
MicrosoftEdgeTtsAdapter / KokoroOnnxTtsAdapter   (src/narration/adapters/real/)
        │  spawn: shell:false, argv array, bounded buffers,
        │  timeout, AbortSignal kills only the owned child
        ▼
providers/tts-bridge.py                          (narrow JSON bridge)
        │  edge_tts.Communicate(boundary="WordBoundary")
        │  kokoro_onnx.Kokoro.create(...) → soundfile WAV
        ▼
per-segment audio + provider timing JSON
        │
        ▼ assembleNarration (FFmpeg → s16le PCM, sample-exact concat)
one narration WAV + ProviderTimingResult
        ▼ generateNarrationFromTts (Phase 8D pipeline)
ASMNarrationTiming v1 + ASMNarrationAudioAttachment v1
```

The core stays provider-neutral: no Edge/Kokoro names in
`NarrationTiming`, `NarrationSyncPlan`, `NarrationAudioAttachment`,
timeline or renderer. Provider JSON never becomes product authority.

## Segment-by-segment synthesis

Both adapters issue **one provider request per NarrationScript
segment**. This preserves `segment_id` association deterministically —
no fuzzy text matching, no NLP, no guessing. Per-segment audio is
decoded through the audited explicit-path FFmpeg to raw s16le mono
@ 24 kHz and concatenated at the sample level, producing one
authoritative WAV narration track. Segment windows derive from decoded
frame counts, so `NarrationTiming.duration_ms` and the probed audio
duration agree exactly (observed drift: **0 ms** on all four fixtures).

## Edge timing

- Real `WordBoundary` events; offsets/durations arrive in
  100-nanosecond ticks and are converted to float ms in the bridge
  (`ticks / 10000`), then quantized by the Phase 8D normalizer.
- Word timestamps are provider-local per segment; the adapter offsets
  them by the segment's decoded start so `NarrationTiming` words are in
  the narration domain.
- A word ending more than 50 ms past its segment's decoded audio is
  rejected (`NARRATION_ADAPTER_WORD_TIMING_INVALID`); smaller overhang
  is clamped to the segment end.
- `precision: "word"` is fully supported; if the provider ever returns
  no boundaries, the adapter fails rather than degrading silently.

## Kokoro timing

- `kokoro_onnx` exposes **no** word/phoneme timing. The adapter declares
  `supports_word_timestamps: false`; a `precision: "word"` request fails
  *before* synthesis with `NARRATION_ADAPTER_UNSUPPORTED_CAPABILITY`.
- Segment timing is real: each segment's window is its decoded PCM
  duration accumulated in order. Words are absent — never estimated.
- `precision: "segment"` is sufficient for beat-level animation sync.
- Voice registry mirrors the audited upstream `engine/kokoro_tts.py`
  (13 voices; `kokoro:<voice_id>` or bare id). Languages are declared
  from that registry; BCP-47 comparison is case-insensitive.
- Missing model/voices assets → `describeAvailability()` reports
  `missing_model`; the provider never downloads anything.

## Inter-segment pauses

`interSegmentPauseMs` (default **0**) inserts explicit deterministic
silence that is part of the timing domain — gaps are never invented
implicitly.

## Runtime requirements

- `pythonPath` — explicit executable with `edge_tts` (Edge) or
  `kokoro_onnx` + `onnxruntime` + `soundfile` (Kokoro). No PATH lookup,
  no automatic `pip install`.
- `ffmpegPath` — audited explicit FFmpeg for decode→PCM.
- Kokoro: `modelPath` + `voicesPath` assets must exist locally.
- The bridge script resolves via `defaultBridgePath()` (ancestor search)
  or an explicit `bridgePath`.

## Failure semantics

- Public errors are `NarrationAdapterError` with stable codes; Python
  tracebacks, provider URLs, temp paths and payloads never surface.
- Provider intermediates are adapter-owned and removed after assembly;
  the final WAV is `adapter_temporary` and follows Phase 8D ownership
  (atomic `persistTo` promotion / cleanup on failure).
- No provider fallback: Edge failure never routes to Kokoro or vice
  versa; no silent precision downgrade.

## Test gates

- Default `npm test`: pure + FFmpeg-gated synthetic assembly tests —
  no network, no provider packages required.
- `ASM_TTS_PYTHON` enables bridge-boundary tests.
- `ASM_ENABLE_EDGE_TTS_REAL=1` / `ASM_ENABLE_KOKORO_REAL=1` enable live
  provider tests (plus `ASM_SCENE_FFMPEG`, `ASM_SCENE_FFPROBE`, and for
  Kokoro `KOKORO_MODEL_PATH` / `KOKORO_VOICES_PATH`).

## Licensing / provenance (engineering audit — not legal advice)

| component | version | license evidence | redistribution |
|---|---|---|---|
| edge-tts (client) | 7.2.8 | LGPLv3 (package metadata + LICENSE file) | unresolved for bundling |
| Edge online service | — | Microsoft service terms — separate question | unresolved |
| kokoro-onnx | 0.4.7 | MIT (LICENSE file) | verified license text |
| onnxruntime | 1.24.4 | MIT (metadata) | verified license text |
| soundfile | 0.13.1 | BSD-3-Clause (metadata + LICENSE) | verified license text |
| kokoro-v1.0.fp16.onnx | v1.0 | upstream reports Apache-2.0 | unresolved |
| voices-v1.0.bin | v1.0 | upstream reports Apache-2.0 | unresolved |

## Phase 8E boundary

Next phase: select one verified provider output and produce the first
real voice + animation video proof. Video/audio muxing, ASR, forced
alignment, LLM planning and pointer/hand rendering remain out of scope
here.
