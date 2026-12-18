# Phase 1 — Static Renderer

SceneSpec v1 → deterministic HTML/SVG DOM → PNG.

## Pipeline

```
validated SceneSpec
  → resolveTheme        (builtin registry + whitelisted overrides)
  → resolveLayout       (slot rects + element placements, 11 presets)
  → resolveAsset        (assetRoot sandbox → data: URIs, builtin icons)
  → buildRenderPlan     (serializable node model)
  → HTML document       (plan JSON + engine-owned page runtime)
  → Playwright Chromium (offline, request-blocked, ready-signal)
  → PNG (exact canvas size)
```

`renderStaticScene(input, opts)` → `{ html, width, height, sceneId, plan }`.
`renderSceneToPng(input, opts)` → `{ png, width, height, sceneId, audit, browser }`.
`renderSpecFileToPng(path, out, opts)` — file-level convenience.
CLI: `npm run render:static -- <spec> --out <png> [--asset-root dir] [--placeholder]`.

## Static semantics

Animations are **not executed**. The render is the final resting
composition: every `visible` element drawn in its normal end state; no
fade/slide start states, no timers, no rAF. `hidden` elements keep their
boxes (connectors can still anchor to them) but paint at opacity 0.

## DOM safety

The page runtime builds DOM exclusively with `createElement`,
`createElementNS` and `textContent`. No `innerHTML`, `eval`,
`insertAdjacentHTML`, arbitrary markup, or network access — every
non-`data:`/`blob:`/`about:` request is aborted and recorded.
Each element carries `data-asm-element-id` / `data-asm-element-type`.

## Layout

All 11 presets resolve slot rects from theme spacing. Inside a slot:

- generic slots stack their items vertically;
- `steps`/`events` distribute items in a row with a gutter (connectors
  get visible room); a text following a container becomes an inside-label
  unless it is itself a connector endpoint;
- `diagram/main` centers the first item and distributes callouts around
  it (below → above → right → left);
- connectors are overlays whose geometry derives from the measured
  endpoint boxes (anchors top/bottom/left/right/center/auto);
- `position: absolute` is pixels, `relative` is normalized canvas
  coordinates; both produce content-sized boxes.

z-index: `z_index` ascending, ties broken by declaration order.

## Text fitting

`shrink` (default): deterministic fixed-ratio decrement (~6%/step, floor
`MIN_FONT_PX` = 12), measured against the element box. `ellipsis` uses CSS
line-clamp with `max_lines`. `error` reports `RENDER_TEXT_OVERFLOW`
through the render audit when overflow is proven.

## Charts

Native SVG only — `big_number`, `progress` (horizontal bar), `bar`,
`line`, `donut`. Palette colors come from the theme accent order.

## Fonts

Symbolic theme families map to the canonical stack
`'Segoe UI', Arial, sans-serif` (PRIMARY_FONT_STACK). Font bundling is
deferred; renders are deterministic per-machine.

## Assets

`local_file`/`generated_*` resolve under an explicit `assetRoot` with
realpath containment (defense in depth on top of SceneSpec path rules).
Missing assets fail closed (`RENDER_ASSET_NOT_FOUND`) unless
`missingAssetMode: "placeholder"`, which draws a labeled dashed box —
development previews only. `builtin_icon` ids: circle, check, arrow,
info, star. `generated_svg` icons expose only `viewBox` + `d` data.

## Audit

The page reports `outside` (element escaping canvas), `textOverflow`,
`collisions` (box overlaps; connectors, groups and inside-labels
excluded) and `errors` on `window.__ASM_AUDIT__`; `renderSceneToPng`
rejects on audit errors.

## Phase boundaries

No LLM, no image generation, no FFmpeg/MP4, no animation timeline,
no Mira. Pixel-perfect cross-machine golden diffs and the real
auto-layout engine are Phase 2+.
