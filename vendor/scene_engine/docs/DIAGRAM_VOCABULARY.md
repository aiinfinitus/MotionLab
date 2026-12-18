# Diagram Vocabulary — Phase 7C

Deterministic, reusable library of educational diagram primitives and
compositions. Every builder is a pure function that emits plain SceneSpec
v1 elements — no schema changes, no LLM, no image generation, no remote
assets, no third-party icon packs.

## Architecture

```
builder(model, region, ctx)  →  SceneElement[] (absolute positions)
                                     │
                                     ▼
                        layout-resolver (intrinsic sizing,
                        group-aware collision classification)
                                     │
                                     ▼
                        browser runtime (authoritative text fit,
                        group-aware visual audit)
```

All geometry is computed deterministically from `(model, region, ctx)` —
the same model on the same canvas/theme always produces byte-identical
output.

## Modules

| module | role |
|---|---|
| `src/visual/diagram/paths.ts` | procedural SVG path generators (`d` strings) |
| `src/visual/diagram/compose.ts` | emitters, node factory, variants, `composeScene` |
| `src/visual/diagram/compositions.ts` | the ten composition builders |

### Path vocabulary (`paths.ts`)

`roundedRectD, capsuleD, hexD, diamondD, ellipseD, ringD, arcD,
arrowheadD, chamberD, bracketD, layerSlabD, axisD, checkpointD,
terminalD, waveD, forkD` (fork returns `{ d, tips }` for per-tip
arrowheads). All paths are original procedural geometry.

### Composition engine (`compose.ts`)

- `makeCtx(theme, W, H)` → `ComposeCtx` (tokens, element sink).
- `variantPaint(ctx, variant)` → fill/stroke/text colors for
  `primary | secondary | accent | neutral | success | warning | danger`.
- Emitters: `emitSvg, emitText, emitIcon, emitConnector, emitGroup`,
  `emitChamber, emitRing`, plus `emitBracket/emitZone` (from
  `compositions.ts`).
- `emitNode(ctx, NodeSpec)` → node with kind
  `circle | rounded | capsule | hex | diamond | ring | double_ring |
  hub | marker`, fitted label, optional icon; returns `EmittedNode`
  `{ id, box }`.
- `composeScene(opts)` → full SceneSpec v1 (canvas, theme, title,
  elements, animations). Metadata restricted to `title / description /
  tags`.
- `absPos` clamps all absolute coordinates to `x ≥ 0, y ≥ 0` (schema).

## Composition builders

| builder | model | output |
|---|---|---|
| `buildCycle` | `CycleModel { nodes, hub? }` | arc flow ring + arrowheads, optional center hub |
| `buildHierarchy` | `HierarchyModel { root, children[] }` | top-down or left-right tree with elbow links |
| `buildRadial` | `RadialModel { center, spokes[] }` | hub + evenly spaced spokes + spokes links |
| `buildLayered` | `LayeredModel { layers[], style? }` | stacked slabs or strata bands with labels |
| `buildSystemMap` | `SystemMapModel { chain[], feedback? }` | pipeline chain + optional feedback arc |
| `buildAnnotatedObject` | `AnnotatedObjectModel { focal, callouts[], internal? }` | focal object + lane callouts + leader lines |
| `buildCauseEffect` | `CauseEffectModel { causes[], event, effects[] }` | cause column → diamond event → effect column |
| `buildComparisonMap` | `ComparisonMapModel { a, b, shared? }` | Venn-style overlapping regions in a free group |
| `buildContinuum` | `ContinuumModel { min, max, stops[] }` | axis + end caps + marker stops |
| `buildPathway` | `PathwayModel { steps[] }` | forked/branched checkpoint path |

Intentional overlaps (Venn regions, hub over cycle flow, chips inside
lanes) are expressed with `free` groups so collision classification
treats them as related.

## Resolver support (layout-resolver.ts)

- `position.mode` `absolute` / `relative` elements now receive intrinsic
  sizes: svg → `viewBox` px, icon → `size`, text → typography estimate,
  free group → union of hard-sized absolute children (text children are
  excluded so overlay labels do not inflate the body box).
- Groups are resolved parent-before-child (nested free groups place
  correctly).
- Collision classification is ancestry-aware: parent/child and sibling
  relationships inside a shared group subtree are "related" and never
  reported. The browser audit in `page-runtime.ts` implements the same
  rule.

## Icons

`src/visual/icons.ts` adds original stroke symbols (24×24 grid, all
hand-authored, no third-party packs): `wave, droplet, sun, cloud, leaf,
bolt, lock, key, database, network, server, folder, eye, flame,
snowflake, molecule`. Legacy aliases `circle → info`,
`arrow → arrow-right` remain.

## Showcase generator

```
npx tsx src/cli/gen-diagram-showcase.ts --out examples/visual/diagram
npx tsx src/cli/gen-diagram-showcase.ts --out examples/visual/diagram --matrix
```

- Default: writes `c01–c12` canonical showcase specs (one per builder
  family, plus cycle-4/cycle-6 and hierarchy top-down/left-right
  variants).
- `--matrix`: additionally writes `matrix/mx-<spec>-<variant>.json`
  covering theme × canvas combinations (educational_cartoon_white,
  professional_light, dark_tech × 1920×1080, 1280×720, 1080×1080) for a
  representative builder subset. Matrix files live in a subdirectory so
  the canonical sweep stays at 12.

Animations use existing SceneSpec v1 effects only: `fade_in`, `fade_up`,
`scale_in`, `draw`, `reveal`, `path_motion`.

## Validation

- `npm run typecheck && npm run lint && npm run build && npm test` —
  297 tests pass, 6 skipped, 0 failures (`tests/diagram-vocabulary.test.ts`
  contributes 32: path determinism/validity, node variants, all
  builders, schema validity, theme/canvas adaptation, browser render,
  clean audits, deterministic PNG bytes, no external requests).
- All 12 canonical specs + all 20 matrix specs render with zero
  diagnostics under Chromium.

## Constraints honored

No schema v2. No LLM. No generated imagery. No remote fetches. No
AnimatedSlidesMaker or video-pipeline changes. AnimatedSlidesMaker-side
files were not touched.
