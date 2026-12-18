# Animation Timeline — Phase 3

Deterministic, frame-addressable animation engine. Input: a validated
SceneSpec v1. Output: a compiled timeline able to compute and render the
exact visual state of any frame — no video, no real-time clock, no
animation library.

```
SceneSpec.animations
  → compileTimeline(spec)            (Node, once)
  → CompiledTimeline                 (integer frames only)
  → computeFrameState(spec, tl, f)   (pure, canonical, hashable)
  → page-runtime applyFrame(f)       (browser, seek-based)
```

## 1. Time model

The **frame is canonical**. All seconds→frame conversion happens once,
at compile time, through `secondsToFrame()` — the single rounding
authority (`Math.round(seconds * fps)`).

```
totalFrames = round(scene.duration_sec * fps)
valid frame range: 0 <= f < totalFrames
canonical time of frame f: t = f / fps
```

The scene's final state is reachable on the last displayable frame:
an animation whose `endFrame >= totalFrames` reports AFTER at
`totalFrames - 1`. `timeToFrame()` clamps `seekTime(duration_sec)` to
that last frame, so a future encoder emits exactly `totalFrames`
pictures — never `totalFrames + 1`.

A spec `duration_sec > 0` that quantizes to 0 frames is clamped to a
1-frame duration (`durationFrames >= 1`), making the animation an
instant transition between adjacent frames.

## 2. Compilation

`compileTimeline(spec)` → `CompiledTimeline`:

```ts
{ fps, durationSec, totalFrames, animations, tracks, hiddenTargets }
```

Each `CompiledAnimation` carries `id`, `targetId`, `effect`,
`startFrame`, `durationFrames`, `endFrame`, `easing`, `params`,
`channels`, and `order` (SceneSpec declaration order). Per-target
tracks sort by `startFrame`, then declaration order — no randomness.

Compile-time checks (fail-closed, stable error codes):

- `ANIMATION_TARGET_NOT_FOUND` — target element does not exist
- `ANIMATION_COMPILE_FAILED` — effect/element-type incompatibility
  (e.g. `typewriter` on a shape, `draw` on a group)
- `ANIMATION_PATH_INVALID` — `path_motion` without declarative `params.d`
- `ANIMATION_CHANNEL_CONFLICT` — two animations overlapping in time
  on the same channel of the same target (e.g. `slide_left` +
  `slide_right`, `scale_in` + `scale_out`)

Cross-channel overlaps always compose: `fade + slide`, `fade + scale`,
`draw + fade`, `typewriter + fade`, `count_up + fade` are all legal.

## 3. Channels

Animations write explicit numeric channels — never arbitrary CSS:

`opacity`, `translateX`, `translateY`, `scale`, `reveal`, `draw`,
`text`, `numeric`, `path`.

| Effect | Channels | Range (progress 0 → 1) |
|---|---|---|
| `fade_in` | opacity | 0 → 1 |
| `fade_out` | opacity | 1 → 0 |
| `fade_up` | opacity, translateY | 0→1, +d→0 |
| `fade_down` | opacity, translateY | 0→1, −d→0 |
| `slide_left` | translateX | +d→0 (enters from the right, moves left) |
| `slide_right` | translateX | −d→0 (enters from the left, moves right) |
| `scale_in` | scale | `scale_from`→1 (default 0.8, origin center) |
| `scale_out` | scale | 1→`scale_from` (no invented opacity change) |
| `draw` | draw | 0→1 stroke progress |
| `reveal` | reveal | 0→1 clip progress |
| `typewriter` | text | 0→1 grapheme progress |
| `count_up` | numeric | 0→1 value progress |
| `path_motion` | path | 0→1 path progress |

`d` = `params.distance_px` (default 60). Ranges are engine constants —
SceneSpec may not inject CSS values.

## 4. Lifecycle & composition

Each animation has three phases at frame `f`:

- **BEFORE** `f < startFrame` → channel holds the effect's initial value
- **ACTIVE** `startFrame <= f < endFrame` → `from + (to−from)·ease(p)`,
  `p = (f − startFrame) / durationFrames`
- **AFTER** `f >= endFrame` → channel holds the final value

Per channel, the *governing* animation is the last one whose
`startFrame <= f` (tracks are sorted, so a linear scan suffices). This
gives correct **sequential hold**: a `fade_in` ending at 1 s keeps
`opacity = 1` at 3 s, and a later `fade_out` picks the channel up from
1. Same-channel temporal overlap is rejected at compile time, so the
governing rule is never ambiguous.

DOM composition order at apply time: `translate3d(tx, ty)` → `scale(s)`
→ `rotate(deg)` (rotate only from `path_motion` with `params.rotate`).
Opacity multiplies the element's static opacity; `visibility: hidden`
elements multiply by 0 and can never be resurrected by an animation.
Group animations apply at the group wrapper — descendants inherit via
normal DOM compositing; nested group transforms stack predictably.
DOM parentage always reflects the resolved hierarchy (group children and
`inside` labels live inside their container); z-ordering is sibling-local —
it reorders children within each parent and never reparents a node.

## 5. Easing

Pure functions in `src/anim/easing.ts`; identical cubic-bezier solver
inlined in the browser runtime. CSS-equivalent control points:

| Easing | bezier |
|---|---|
| `linear` | identity |
| `ease` | (0.25, 0.1, 0.25, 1) |
| `ease_in` | (0.42, 0, 1, 1) |
| `ease_out` | (0, 0, 0.58, 1) |
| `ease_in_out` | (0.42, 0, 0.58, 1) |

`easeProgress` clamps `p ≤ 0 → 0`, `p ≥ 1 → 1` before solving — every
easing is monotonic, bounded, exact at endpoints. No browser timing
API is consulted.

## 6. Effect specifics

- **draw**: sets `stroke-dasharray/offset` on the element's SVG stroke
  children; path `d` never mutates; per-path length cached after first
  use (`getTotalLength` is trusted inside the pinned Chromium).
- **reveal**: `clip-path: inset(...)` computed from `params.direction`
  (`up` default, `down`, `left`, `right`); no spec-provided CSS.
- **typewriter**: `textUnits` = grapheme-cluster count computed at
  compile time with `Intl.Segmenter('en', { granularity: 'grapheme' })`;
  at progress `p` the first `round(p·units)` clusters are painted.
  Surrogate pairs and combining marks never split; the original string
  lives in the plan (`node.content`) outside presentation state, and
  layout was already resolved for the full text — no reflow jitter.
- **count_up**: `from + (to−from)·p`, formatted with `toFixed(decimals)`
  — `decimals` explicit or derived from `to`; `prefix`/`suffix` applied;
  no locale inference, no abbreviation, no float dust.
- **path_motion**: `params.d` is parsed into a hidden SVG path
  (appendix element, `visibility:hidden`); `getPointAtLength(p·len)`
  positions the target's center; `params.rotate` derives the tangent
  from nearby points. Path data is declarative spec input, not code.
- **connectors**: connector geometry is resolved statically and anchors
  to final element positions; a `draw` animation only varies stroke
  visibility — endpoints never move.

## 7. Seeking

Browser runtime (seek-only; **no** `Date.now`, `performance.now`,
`setTimeout`, `setInterval`, or `requestAnimationFrame` in the engine
path):

```js
window.__ASM_TIMELINE__.seekFrame(f)   // → f; throws ANIMATION_FRAME_OUT_OF_RANGE
window.__ASM_TIMELINE__.seekTime(sec)  // clamps to last frame
window.__ASM_TIMELINE__.getState(f)    // pure state dump
window.__ASM_TIMELINE__.getAudit()     // frame, active/completed anims
window.__ASM_FRAME_READY__ === f       // set after synchronous flush
```

`seekFrame` recomputes absolute state from the compiled timeline —
nothing is incremental — so forward, backward, and random-order seeks
are idempotent. `void root.offsetHeight` forces a synchronous
style/layout flush before the ready flag flips; Playwright awaits the
flag instead of sleeping.

Node-side capture API (`src/preview/static-preview.ts`):
`renderSceneAtFrame(spec, frame)`, `renderSceneAtTime(spec, seconds)` —
the static `renderStaticScene()` keeps its Phase 2 semantics
(final-resting preview at the last frame is *not* implied; it renders
the resting composition as before).

## 8. FrameState determinism

`computeFrameState` returns a plain serializable object;
`canonicalizeFrameState` produces byte-identical strings
(`f{frame}|t{time}|id{ch=v,...}|...`, values `toFixed(6)`), hashed with
SHA-256 for tests and artifacts. Identical spec + frame → identical
hash across processes and seek orders.

## 9. Boundaries & audit

- `startFrame = 15` → frame 14 BEFORE, frame 15 progress 0,
  `endFrame = 45` → frame 44 last ACTIVE, frame 45 AFTER.
- Render audit gains `currentFrame`, `currentTimeSec`,
  `activeAnimations`, `completedAnimations`, `animationWarnings`,
  plus `pathLengths` measurements.
- Phase 3 stops at seekable state. Phase 4 adds the deterministic
  capture loop — no encoder here.
