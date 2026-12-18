# Phase 2 — Advanced Layout Engine

Deterministic semantic layout: SceneSpec describes *what* exists; the
engine decides *where* it goes. No randomness, no retries, no per-scene
branches.

## Pipeline

```text
SceneSpec
  → slot regions (per preset, theme-driven margins)
  → intrinsic sizing (estimated per element type)
  → in-slot arrangement (stack / flow / diagram lanes)
  → readable-width caps (role typography)
  → decorations (engine-owned, e.g. timeline axis)
  → collision classification + bounded resolution
  → ResolvedLayout { slots, placements, elements, diagnostics }
  → render plan → DOM
  → browser fit pass (authoritative text measurement)
  → connector anchors from final boxes
  → overflow/collision audit
```

**Pass 1** runs in Node with a deterministic text estimator (allocation
only). **Pass 2** runs in the pinned browser: font-aware shrink fit,
then connector geometry, then audit. No adaptive loops — Pass 1 resolves
once; Pass 2 shrinks text in a bounded loop (`guard = 200` steps max,
6%/step, hard floor per role).

## Content priorities

`src/renderer/priority.ts` — deterministic sacrifice order:

| Class | Content |
|---|---|
| P0 | title, primary number |
| P1 | image, svg figure, chart, primary shape |
| P2 | subtitle, quote, groups |
| P3 | body text, labels, icons |
| P4 | captions, connectors, decorative |

Collision resolution always compresses the **lower**-priority box.

## Typography scale

`src/renderer/typography.ts` — per role: `preferred` (theme),
`min` (≈50% preferred, floor 12px), `maxWidth` (readable width scaled
with canvas), `lineHeight`, `weight`.

Max readable widths at 1920: title 1400, subtitle 1100, quote 1150,
body 900, caption 700, label 560, number 900. Text boxes wider than the
role cap are narrowed and re-centered — body paragraphs never span the
full canvas.

## Text fitting

Centralized in the page runtime (`fitText`):

- `shrink` — 6% deterministic decrements to the role floor, measured
  against the element box; residual overflow → `audit.textOverflow`.
- `ellipsis` — CSS line-clamp at `max_lines`.
- `error` — audit `RENDER_TEXT_OVERFLOW` when the box cannot hold it.

## Spacing scale + safe area

`src/renderer/spacing.ts`: `xs 8 / sm 16 / md 24 / lg 48 / xl 96 /
xxl 144` (derived from theme gap/slot_gap/margin).

Safe margin = theme margin × canvasWidth/1920, clamped to **[48, 160]** —
small canvases keep breathing room, large ones don't waste space.

## Slot/preset rules

| Preset | Behavior |
|---|---|
| `title_center` | title band at 28–72% height; large margins; hierarchy preserved |
| `title_visual` | title 16% top band; visual gets the rest (P1 dominance) |
| `split` | adaptive share 35–60% driven by intrinsic text need of the left side |
| `comparison` | two equal 36% columns + center label lane; groups get card chrome |
| `timeline` | horizontal row; labels in the upper band; axis decor at 72% only when no connector chain exists; >6 events → deterministic vertical stack with vertical axis |
| `process` | ≤4 steps in a row; >4 wraps into a 2-row grid (first row ⌈n/2⌉) |
| `statistic` | number gets 12–64% height band (P0); label lane below at 25–75% width |
| `quote` | quote centered in 72% width; attribution lane below |
| `diagram` | first element centered as focal figure; callouts pick lanes from connector anchors (bottom→above, top→below, left→right, right→left), else least-occupied lane in fixed order below→above→right→left |
| `image_focus` | image region dominant; caption band only when the slot is used |
| `three_column` | three equal columns; dense content (>90% column height estimated) emits `LAYOUT_DENSE` |

## Groups

`stack` / `hstack` divide the group box into equal cells separated by
`gap` inside `padding`; `free` resolves each child's own position
(absolute/relative within the padded box). Group containers are exempt
from collision checks against their descendants.

## Collision engine

Post-resolution pairwise check on resolved boxes (4px threshold):

- **Expected** (skipped): inside-label vs container, group vs
  descendants, same-group siblings, connectors (no box).
- **Unintended**: resolved deterministically — lower-priority box shrinks
  vertically to clear the higher-priority one (≥24px result required),
  else `LAYOUT_COLLISION_UNRESOLVED` diagnostic. No displacement lottery.

## Diagnostics

`ResolvedLayout.diagnostics: LayoutDiagnostic[]` with codes
`LAYOUT_TEXT_SHRUNK`, `LAYOUT_DENSE`, `LAYOUT_COLLISION_UNRESOLVED`,
`LAYOUT_UNRESOLVABLE` — surfaced in `plan.diagnostics` and merged into
the browser audit as `audit.layout`.

## Connectors

Built **after** the browser fit pass, anchored to final measured boxes —
text shrink cannot stale their geometry. Elbow routes pick horizontal or
vertical lead by declared anchor/auto direction. Advanced routing is
Phase 8.

## Determinism guarantees

- `canonicalLayoutJson`: canonical dump (sorted slots, rounded geometry)
  byte-identical across runs — fps and duration_sec do not affect it.
- No `Math.random`, no time reads, no `scene_id`/filename branches.
- Pixel determinism requires the pinned Playwright Chromium; system
  Chrome/Edge fallback is a dev convenience, not authoritative evidence.
