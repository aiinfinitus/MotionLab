# Dependency Policy — ASM Scene Engine

Engineering policy (not legal advice). Every dependency requires a
license record before adoption and periodic re-audit.

## Classification

| Tier | Licenses | Rule |
|---|---|---|
| Preferred | MIT, BSD-2/3-Clause, Apache-2.0, ISC, OFL-1.1 (fonts) | Default allowed |
| Review-required | MPL-2.0, LGPL, custom OSI | Needs documented decision |
| Avoid | GPL, AGPL, SSPL, BUSL, Commons Clause, PolyForm Noncommercial, source-available, custom non-OSI (e.g. GSAP Standard License) | Not in proprietary runtime unless explicitly approved |

## Rules

1. No dependency without a `docs/THIRD_PARTY_*.md` entry.
2. Prefer fewer dependencies; stdlib/native APIs first (e.g. Web
   Animations API instead of an animation library).
3. Pin exact versions in `package-lock.json`; no floating `latest`.
4. New versions: prefer releases ≥7 days old.
5. Browser/runtime redistribution (Chromium) requires its own license
   audit before any commercial distribution — separate phase.
6. No network-fetching runtime dependencies; offline-first.

## Known evaluations (Phase 0A)

- Playwright (Apache-2.0) — planned browser orchestration.
- Ajv (MIT) — adopted for schema validation.
- GSAP — **rejected**: proprietary Webflow custom license, non-OSI.
- Motion core (MIT) — optional future animation helper.
- Charts: prefer engine-native SVG; Chart.js (MIT) / ECharts (Apache-2.0)
  candidates if needed.
- Icons: Lucide (ISC) / Heroicons (MIT) / Tabler (MIT) candidates.
