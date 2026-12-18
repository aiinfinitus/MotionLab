# Narration Synchronization — ASMNarrationSyncPlan v1 (Phase 8B)

Phase 8B adds the deterministic bridge between narration timing and the
existing animation timeline:

```
SceneSpec  +  NarrationTiming  +  NarrationSyncPlan
       ↓ compileNarrationSync()
merged SceneSpec  (new object — inputs never mutated)
       ↓ compileTimeline()       (existing authority — unchanged)
CompiledTimeline  (frames)
       ↓ render / capture / encode   (unchanged pipeline)
```

Responsibility split:

| Document | Answers | Authority |
|---|---|---|
| `NarrationTiming` v1 | WHEN speech happens | integer ms |
| `NarrationSyncPlan` v1 | WHICH visual action belongs to which beat | segment ids only — no ms |
| `SceneSpec` v1 | WHICH elements exist | unchanged |
| `CompiledTimeline` | WHICH FRAMES execute actions | existing compiler |

## Contract

`schemas/narration-sync-plan-v1.schema.json` — strict, `additionalProperties: false`,
Ajv 2020, same validation layering as SceneSpec/NarrationTiming
(structural schema → semantic validation).

```jsonc
{
  "format": "ASMNarrationSyncPlan",
  "version": 1,
  "scene_id": "scene_007_process",     // must equal spec AND timing scene_id
  "narration_sha256": "…",             // optional integrity pin
  "lead_in_ms": 0,                     // silence before narration domain
  "tail_hold_ms": 400,                 // hold after narration domain
  "bindings": [
    {
      "segment_id": "beat-002",
      "sequence": "sequential",        // or "parallel" (default)
      "actions": [
        { "target": "k12", "effect": "draw" },
        { "target": "s2", "effect": "fade_up", "params": { "distance_px": 20 } },
        { "target": "s2t", "effect": "fade_in" }
      ]
    }
  ]
}
```

A plan contains **no millisecond data of its own** — actions reference
segment ids and resolve windows at compile time. Any `*_ms`/`start_sec`
field inside a binding is schema-rejected.

## Timing modes

Each action resolves a window inside its segment (or slice, see below):

| mode | window |
|---|---|
| `full_segment` | entire segment `[start_ms, end_ms)` |
| `intro` | first 30%, clamped to `MIN_EFFECT_DURATION_MS` |
| `outro` | last 30%, clamped to minimum |
| `center` | middle 30%, clamped to minimum |
| `fraction` | explicit `[start_fraction, end_fraction)` of the segment |
| `word_span` | `[words[i].start_ms, words[j].end_ms)` — requires word timings |

`SYNC_POSITIONAL_FRACTION = 0.3` and `MIN_EFFECT_DURATION_MS` are fixed,
documented tables — no content-derived heuristics.

Default mode per effect (`DEFAULT_MODE_BY_EFFECT`): entrance effects
(`fade_in`, `fade_up`, `scale_in`, `reveal`, slides) → `intro`;
exit effects (`fade_out`, `scale_out`) → `outro`; progress effects
(`draw`, `typewriter`, `count_up`, `path_motion`) → `full_segment`.
Explicit `mode` in the plan always wins.

## Sequencing

- `parallel` (default): every action resolves its mode inside the whole
  segment window.
- `sequential`: the segment interval is split into weighted slices
  (`weight`, default 1); each action occupies its full slice — per-action
  `mode` does not apply inside sequential bindings.

## Merge policy

- A sync action for `(target, effect)` **overrides the timing** of the
  target's existing same-effect animation, inheriting `params`/`easing`
  when the action doesn't supply them.
- Unbound spec animations stay unchanged.
- Static targets (elements with no spec animation) get a generated
  animation — bindings may introduce animation for elements the original
  scene left static.
- Generated ids are deterministic: `sync__<segment_id>__<target>__<index>`
  (restricted to the SceneSpec id alphabet `^[A-Za-z0-9_.-]+$`).
- Same-channel frame overlap between generated/remaining animations is
  caught by the **existing** timeline conflict detection — this layer
  never bypasses it.

## Duration authority

Compiled scene duration = `lead_in_ms + narration.duration_ms + tail_hold_ms`.

The source SceneSpec file is never mutated; when it disagrees the
compiler emits the diagnostic `SCENE_DURATION_OVERRIDDEN_BY_NARRATION`.
Narration timing is authoritative.

## Single conversion boundary

Narration ms → animation seconds happens **exactly once** in
`compileNarrationSync`. Frame conversion stays exclusively inside the
existing timeline compiler (`secondsToFrame`, `Math.round`). No ms↔frame
round trips, no accumulated drift. `SyncedAction` reports both the ms
window and diagnostic `start_frame`/`end_frame` through that single
authority.

## Errors and diagnostics

Stable codes (`SyncError.issues`, logical paths, sanitized messages):

```
SYNC_SCHEMA_INVALID · SYNC_INVALID_FORMAT · SYNC_UNSUPPORTED_VERSION
SYNC_SCENE_MISMATCH · SYNC_NARRATION_HASH_MISMATCH
SYNC_SEGMENT_NOT_FOUND · SYNC_TARGET_NOT_FOUND · SYNC_EFFECT_UNSUPPORTED
SYNC_MODE_PARAMS_INVALID · SYNC_FRACTION_INVALID
SYNC_WORD_TIMING_REQUIRED · SYNC_WORD_INDEX_INVALID
SYNC_WINDOW_TOO_SHORT · SYNC_ACTION_CONFLICT · SYNC_DUPLICATE_BINDING
SYNC_NARRATION_INVALID · SYNC_NOT_OBJECT · SYNC_TOO_LARGE · SYNC_PARSE_ERROR
```

Non-fatal diagnostic: `SCENE_DURATION_OVERRIDDEN_BY_NARRATION`.

## Queries

- `actionsForSegment(result, segmentId)` — actions bound to a beat.
- `actionsAtNarrationTime(result, ms)` — actions whose half-open window
  covers narration time t.

## Fixtures

| plan | scene | segments | actions | duration | frames |
|---|---|---|---|---|---|
| `examples/sync/sync-process.json` | `07-process` | 3 | 8 | 7.5s | 225 |
| `examples/sync/sync-diagram.json` | `c08-annotated` | 6 | 14 | 14.4s | 432 |
| `examples/sync/sync-cycle.json` | `c01-cycle-4` | 5 | 6 | 12.4s | 372 |
| `examples/sync/sync-word-level.json` | `word-sync-demo` | 1 | 3 (`word_span`) | 3.5s | 105 |

Browser gate (`tests/narration-sync-browser.test.ts`) verifies real
Chromium progression: cards/connectors advance per beat, callouts never
appear early, cycle nodes reveal in narration order.

## Out of scope (unchanged)

- No audio, TTS, speech recognition, or LLM anywhere in the path.
- NarrationTiming v1 unchanged; SceneSpec v1 unchanged.
- `compileTimeline`, frame capture, video encoding, and package exporter
  untouched — sync output is a plain valid SceneSpec.
- AnimatedSlidesMaker untouched.
