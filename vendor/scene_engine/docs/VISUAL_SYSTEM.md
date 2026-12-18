# Visual System — Phase 7A

Deterministic visual foundation: themes, design tokens, original SVG icons,
decorative primitives, and visual composition diagnostics. Same SceneSpec v1,
same semantics — this layer only changes how resolved elements look.

## Theme architecture

```
SceneSpec.theme (id) → themeRegistry → ThemeSpec (engine-owned JSON)
                     → resolveTheme(spec) applies whitelisted theme_overrides
                     → resolveVisualTokens(theme) → ThemeTokens (immutable)
```

Registry: `src/renderer/theme-resolver.ts` (`BUILTIN_THEMES`,
`themeRegistry`, `listBuiltinThemes`, `resolveTheme`,
`resolveVisualTokens`). Theme JSON files live in `themes/` and are
schema-validated (`schemas/theme-spec-v1.schema.json`). No theme-specific
CSS exists in layout presets — presets consume tokens only.

### Built-in themes

| theme | character |
|---|---|
| `educational_cartoon_white` | white bg, near-black bold outlines, flat warm accents, thick strokes |
| `professional_light` | neutral light bg, thinner strokes, restrained blue/slate palette |
| `dark_tech` | dark bg, high-contrast fg, cyan/blue/violet accents |

All three pass the contrast audit for text roles (foreground,
mutedForeground ≥ 4.5:1 vs every surface role) — see
`CONTRAST_AUDIT.csv` in the phase-7a artifact root.

## Token categories

`ThemeTokens` (`tokens` block in each theme JSON, or derived from legacy
palette/stroke/radius when absent):

- `colors`: surfaceAlt, mutedForeground, primary, secondary, accent,
  success, warning, danger, outline, connector, shadow
- `strokes`: thin / normal / strong / hero (px)
- `radii`: none / small / medium / large / pill
- `spacingScale`: xs / sm / md / lg / xl / xxl
- `icons.strokeWidth`
- `decorationDensity`: `none` | `low` | `medium`
- `connector.arrowScale`

Legacy fields (palette roles, font roles, spacing triple, radius, stroke,
shadow, background) remain authoritative for the pre-7A surface area and
are kept consistent with the token block.

## Precedence

1. explicit valid SceneSpec property (fill, color, stroke, radius…)
2. semantic component variant (card top-bar accent index, `inside` label
   contrast pick, node roles)
3. theme token / palette role
4. safe engine default

`theme_overrides` remains the whitelisted subset only (palette roles,
font roles); tokens cannot be overridden per-scene.

## Typography & color

Font roles: title, subtitle, body, caption, label, quote, number —
family is the symbolic `system-sans` stack (no bundled fonts; provenance
deferred). `src/visual/contrast.ts` provides `relativeLuminance`,
`contrastRatio`, `passesNormalText` (4.5:1), `passesLargeText` (3:1),
`chooseReadableTextColor` — used by `inside` labels to pick a readable
ink against the parent fill, and by audits. WCAG targets are an
engineering signal, not a certification claim.

## Decorative primitives

`DecorationKind`: `hrule` (timeline axis), `accent_underline`,
`corner_dots`, `accent_band`. Emitted by `placeThemeDecorations` in the
layout resolver from slot regions + canvas margins only — never random,
never covering P0/P1 content, density-gated per theme. Rendered as plain
SVG rect/circle nodes in `page-runtime.ts`; they carry no animation
targets and do not alter semantic geometry.

## Icons

`src/visual/icons.ts`: 28 original stroke icons on `viewBox 0 0 24 24`
plus 2 legacy aliases (`arrow`→`arrow-right`, `circle`→`info`).
Geometry is authored in-repo (paths/lines/arcs only), rendered
stroke-only, round caps/joins, `currentColor`→element color, stroke
width from `icons.strokeWidth`. See `docs/ASSET_PROVENANCE.md`.

## Component polish (renderer internals)

- Card chrome: card-classified groups get a deterministic top accent bar
  cycling primary/secondary/accent via a global counter (distinct
  accents across sibling cards).
- `inside` labels: text color auto-selected for contrast vs parent fill
  unless explicitly specified.
- Diagram `main` slot: a text directly after a container inlines INSIDE
  it (same rule as flow slots) — except when the text is a connector
  endpoint, which keeps its own lane callout box (e.g. 08 example).
- Connectors: theme-owned stroke color/width and arrowhead scale
  (`connector.arrowScale`); geometry unchanged.
- Charts/shapes/badge-style groups consume token strokes/radii; explicit
  SceneSpec values always win.

## Visual diagnostics (informational, never fatal)

- `VISUAL_IMBALANCE` — visual mass (area × type weight) disparity
  between canvas halves exceeds threshold; mass splits by box overlap so
  centered elements count symmetrically.
- `VISUAL_UNDERUTILIZED` — total visual mass below conservative
  threshold; sparse-by-design presets (title/quote) are exempt.
- `LAYOUT_DENSE`, `LAYOUT_TEXT_SHRUNK`, `LAYOUT_COLLISION_UNRESOLVED` —
  pre-existing, unchanged.

Determinism: no `Math.random`, no time, no network — identical spec
produces byte-identical HTML and pixel-identical PNG under pinned
Chromium (9/9 matrix verified in phase-7a artifacts).

# Structural Composition — Phase 7B

Phase 7B upgrades layout heuristics (not themes): semantic process cards,
diagram focal scaling and callout lanes. Everything below is deterministic
Pass-1 geometry — no browser, no measurement loops, bounded fit passes.

## Process preset (`placeProcessSteps`)

- Each top-level step is a card; texts inlined after a container are its
  label content (connector endpoints never inline — unchanged rule).
- Label fit (`fitTextSize`, descending 2px steps): largest size where the
  text wraps ≤3 lines inside the card interior. Cap =
  `min(role.preferred * 2.4, subtitle.size * 1.5)` — short labels scale up
  substantially, long labels wrap/shrink instead of inflating the card.
- Card height = `badge + 2·pad + textHeight (+ gaps)`, clamped to the row
  budget and to `max(96, rowH·0.34)`; card width = content need clamped
  to the cell. Cards are uniform per scene, vertically centered as a
  group, horizontally centered in their cells so connector gaps stay
  rhythmic. >4 steps wraps to two balanced rows (ceil(n/2) first).
- `pad = clamp(18, cardW·6%, 32)`; badge diameter =
  `clamp(44, cardW·14%, 68)` (`stepBadgeSize`, shared with the plan).
- Step chrome (plan + runtime, `process` only): accent top bar +
  numbered badge (`"01"…`), colors cycled primary→secondary→accent by
  step order; a step without a declared stroke gets the theme outline so
  every step reads as a card. Badge text color chosen by contrast.
- Serpentine elbows: a horizontal `elbow` connector that must travel
  back to another row routes around card faces — exit stub → inter-row
  band → entry stub — instead of a midpoint drop through cards.

## Diagram preset (`placeDiagramMain`)

- `svgContentFraction`: content bounding box of whitelisted path
  coordinate pairs / viewBox (clamped 0.3–1) — sparse-viewBox figures are
  normalized by what they paint, not their declared box.
- Lanes keep the anchor rule (bottom→above, top→below, left→right,
  right→left; free lanes in fixed priority) but are now sized to their
  boosted label (`cap = min(preferred·1.6, subtitle.size)`) plus chip
  padding (24/14px). Side lanes cap width at `region.w·22%` so the focal
  keeps ≳50% width on narrow canvases; vertical lanes use 34%.
- Focal budget = region minus reserved lane bands + gap
  (`clamp(28, region.h·4%, 64)`); focal size = `min(budget, max(0.35·b,
  0.8·b/cf))` — painted content ≈80% of the lane-adjusted budget. The
  figure centers in the leftover band (not the raw region).
- Lane callouts render as label chips (`chip`: surfaceAlt fill, outline
  stroke, small radius); internal labels (non-connector text after a
  container) stay inlined and boosted to the focal interior.
- Occupancy metrics (`layout.metrics`): contentArea, contentFraction,
  semanticBox, focal {id,w,h,fraction} — deterministic composition
  telemetry for audits.

## Audit hardening

- Decor plan nodes get unique ids (`decor:slot:kind`); decorations are
  chrome behind all content and are excluded from the browser collision
  audit — intentional overlap is not a defect.
- The readable-width cap skips `labelSize` texts (their box is already
  content-fit).
