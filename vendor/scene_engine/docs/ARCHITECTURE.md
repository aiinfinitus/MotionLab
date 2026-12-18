# ASM Scene Engine — Architecture

## Purpose

Deterministic visual scene generation from a declarative JSON contract
(SceneSpec). The engine decides **how to show**; upstream tools (future LLM
planner, content analyzers) decide **what to show**. Output target:
`AnimatedScenePackage` v1 consumed by AnimatedSlidesMaker.

## Pipeline (target)

```
SceneSpec JSON → schema+semantic validation → asset resolution
→ theme resolution → semantic layout → geometry → DOM/SVG tree
→ deterministic frame timeline → Chromium → frame capture
→ FFmpeg encode → scene MP4 → AnimatedScenePackage
```

Phase 0B implements only the contract layer (validation + types + corpus).
No renderer, browser, FFmpeg, LLM, or image generation yet.

## Principles

- **Clean-room**: zero Mira code/templates/CSS/JS/prompts. Mira is an
  external conceptual reference only; no runtime or package dependency.
- **Declarative**: SceneSpec describes intent, never code. No arbitrary
  HTML/CSS/JS, no eval, no remote pages.
- **Deterministic**: same spec + engine version + assets + runtime →
  equivalent visual output. No randomness (future seeds must be explicit).
- **Fail-closed**: unknown keys rejected; limits enforced; unsafe refs
  rejected; validation errors are data, not crashes.
- **Independent**: engine does not require Mira, Canva, After Effects,
  PowerPoint, or any paid proprietary renderer.

## Components (planned)

| Module | Role | Phase |
|---|---|---|
| `schema/` | JSON Schema + semantic validator + TS types | 0B (done) |
| `compiler/` | spec → resolved scene (layout, geometry, timeline) | 1–3 |
| `layout/` | slot presets, text fitting, collision | 2 |
| `animation/` | effects registry, easing, frame clock | 3 |
| `renderer/` | DOM/SVG builder in Chromium | 1–4 |
| `capture/` | deterministic frame loop → encoder pipe | 4–5 |
| `exporter/` | AnimatedScenePackage writer | 6 |
| `theme/`, `assets/` | theme resolution, safe asset loading | 1–2 |
| `visual/` | tokens, icons, decorations, diagram vocabulary | 7A–7C |

## Boundaries

- Audio (narration, music, ducking, mixing) stays in AnimatedSlidesMaker.
  Engine emits video-only scenes.
- SceneSpec is NOT embedded in AnimatedScenePackage v1 (no importer change).
- LLM planner is a future upstream consumer; it never gets code execution.

## Security model

SceneSpec is untrusted input. Enforced: 1 MiB raw cap, strict keys,
id/ref patterns, bounded counts, relative-path asset refs only, color
whitelist, effect/easing whitelists, per-effect param schemas, no remote
URLs. Renderer will build DOM via `createElement`/`textContent` only.
