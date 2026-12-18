# ASM Scene Engine

Deterministic visual scene generation from declarative **SceneSpec** JSON.
Pre-alpha — **Phase 1: static renderer** (SceneSpec → DOM/SVG → PNG via
Playwright Chromium, dev-only). No animation, no video yet.

- No Mira dependency — clean-room original implementation.
- No LLM dependency — a future planner consumes/produces JSON only.
- No FFmpeg, no image generation.

```bash
npm install
npx playwright install chromium   # dev browser (see docs/THIRD_PARTY_PHASE_1.md)
npm run typecheck && npm run lint && npm test && npm run build

# render a spec to PNG
npm run render:static -- examples/01-title-only.json --out artifacts/01.png
```

See `docs/` for architecture, SceneSpec v1 contract, renderer notes,
dependency policy, and roadmap. Not commercially cleared —
dependency/license audits are an ongoing gate before distribution
(Chromium redistribution explicitly deferred).
