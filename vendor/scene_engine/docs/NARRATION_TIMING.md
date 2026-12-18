# Narration Timing Contract (ASMNarrationTiming v1)

Deterministic, versioned contract describing **when speech occurs** inside
a scene. Introduced in Phase 8A. It is the future input to a Phase 8B
synchronization compiler that will bind narration segments to animation.

## Architectural boundary

```text
SceneSpec v1 (visual content)  +  NarrationTiming v1 (speech timing)
            ↓                            ↓
        Phase 8B synchronization compiler (future)
                    ↓
        existing CompiledTimeline (frame authority)
```

NarrationTiming is **not** part of SceneSpec. It is scene-local and
content-neutral: no element ids, no animation effects, no layout, no
audio paths, no subtitles, no TTS/provider coupling.

## Canonical time unit

**Integer milliseconds.** The serialized contract never uses floating
seconds. Helpers convert at the edges:

- `secondsToMs(s)` — `Math.round(s * 1000)`; halves round up.
  Sub-millisecond provider input must be quantized here; v1 core accepts
  only integer timings (quantization collisions are the adapter's job —
  a zero-length result is invalid input, not silently merged).
- `msToSeconds(ms)` — display/diagnostic only.
- No frame conversion here — Phase 8B reuses the timeline's frame
  authority.

## Document shape

```json
{
  "format": "ASMNarrationTiming",
  "version": 1,
  "scene_id": "demo-process",
  "duration_ms": 7100,
  "language": "en-US",
  "source": "manual",
  "segments": [
    { "id": "beat-001", "start_ms": 0,    "end_ms": 2200, "text": "The proposal is drafted." },
    { "id": "beat-002", "start_ms": 2200, "end_ms": 4600, "text": "It is then put to a vote." },
    { "id": "beat-003", "start_ms": 4600, "end_ms": 7100, "text": "Finally, it becomes law." }
  ]
}
```

| field | rule |
|---|---|
| `format` | const `ASMNarrationTiming` — else `NARRATION_INVALID_FORMAT` |
| `version` | const `1` — else `NARRATION_UNSUPPORTED_VERSION` |
| `scene_id` | `^[A-Za-z0-9_.-]{1,64}$` — same safety as SceneSpec ids; never a path |
| `duration_ms` | integer `1..3_600_000`; the full narration domain including leading/trailing silence |
| `language` | optional BCP-47-like tag (`en-US`, `pt-BR`); conservative pattern, no locale DB |
| `source` | optional `manual`/`tts`/`forced_alignment`/`imported`; provenance only — never affects semantics. No secrets/paths |
| `segments` | 1..2000 items, ascending `start_ms`, non-overlapping |

### Segments

A segment is a **semantic narration beat** — the unit Phase 8B binds to
animation. It is not required to equal a sentence, a TTS request, a
subtitle, or an audio chunk.

- `id` — unique, safe pattern; required for future binding.
- `start_ms`/`end_ms` — `0 <= start < end <= duration_ms`, safe integers.
- `text` — optional, non-blank, ≤1000 chars, Unicode allowed, never
  interpreted (no NLP).
- `words` — optional word-level timings.

**Ordering**: serialized segments MUST already be sorted by `start_ms`
(`NARRATION_SEGMENT_UNSORTED` otherwise — no silent reordering).
**Overlap**: rejected (`NARRATION_SEGMENT_OVERLAP`). Touching boundaries
(`A.end == B.start`) and gaps are allowed.
**Gaps** = silence/pauses; explicit pause segments are not required.
**Zero-length** segments are rejected (`NARRATION_SEGMENT_ZERO_LENGTH`).

### Word timings

Optional per-segment arrays, provider-agnostic (TTS, forced alignment,
manual editing). Words must be sorted, non-overlapping, positive-length,
and contained in the parent segment. Tokens are preserved verbatim —
punctuation, contractions, emoji, Unicode all allowed; the contract does
not require reconstructing segment text from words. No word ids in v1 —
array order is stable.

### What is deliberately absent

`audio_path`/wav/mp3 references, element ids, animation effects, emphasis/
prosody, confidence, semantic roles, subtitle styling, project-wide
orchestration, global timestamps. Audio identity (`audio_sha256`) is
deferred to Phase 8C — the timing contract works without audio.

## Query semantics

All intervals are **half-open `[start_ms, end_ms)`**. Valid query domain:
`0 <= t <= duration_ms`; the endpoint itself is silence.

- `segmentAtTime(t)` — active segment or `undefined` (gap/out of range).
  At `t == end_ms`, the *next* segment answers if it starts there.
- `segmentsInRange(a, b)` — segments overlapping `[a, b)`.
- `getSegmentById(id)`, `gapBeforeMs(i)`, `gapAfterMs(i)`.
- `narrationPauses()` — all silence regions: leading, inter-segment,
  trailing. Phase 8B uses these for holds/breathing room.
- `narrationCoverage()` — `speech_ms`, `silence_ms`, `coverage_ratio`,
  `segment_count`, `word_count` (diagnostics only).
- `compareNarrationToSceneDuration(ms, sceneSec, tolMs)` →
  `equal | narration_shorter | narration_longer` — pure diagnostic,
  never mutates the scene.

## Canonicalization and hash

`canonicalizeNarrationTiming` — recursively sorted object keys, preserved
array order, compact JSON. `sha256NarrationTiming` — SHA-256 of canonical
bytes. Same document → same bytes → same hash, independent of input
property order and across fresh processes (verified: 4 fixtures × 2 fresh
node processes, identical).

`makeSegmentId(index, prefix)` → `beat-001`-style deterministic ids.
No randomness, no clock.

## Validation API

```ts
validateNarrationTiming(obj)      // parsed object → result
parseNarrationTiming(rawBytes)    // JSON + byte guard → result
loadNarrationTiming(path)         // file → result (path never enters doc)
writeNarrationTiming(doc, path)   // validates, writes canonical bytes
```

Errors use stable `NARRATION_*` codes with logical paths only — no
filesystem paths, stack traces, machine data, or provider secrets.
Unknown keys are rejected (`additionalProperties: false`, Ajv 2020-12).

## Security limits

| limit | value |
|---|---|
| document bytes | 256 KiB |
| duration_ms | ≤ 3,600,000 (60 min) |
| segments | ≤ 2000 |
| words per segment | ≤ 200 |
| segment text | ≤ 1000 chars |
| word text | ≤ 200 chars |

## Future phases (documented, not implemented)

- **8B — NarrationSyncPlan**: maps `segment_id` → visual actions
  (`reveal target A`, `draw connector B`). Pauses become holds/
  transitions. Whiteboard-style goal: the visual action occurs during
  the narration window that explains it. A pointer/hand following the
  active path endpoint is a possible 8B+ effect — not in this contract.
- **8C — audio attachment**: `audio_sha256`-style identity, TTS output,
  forced alignment adapters. NarrationTiming v1 must already validate
  without audio — adapters quantize provider timings to integer ms.
- **Duration authority**: when narration is present, it becomes the
  primary temporal authority for synchronized content — decided and
  enforced in 8B, not here.
