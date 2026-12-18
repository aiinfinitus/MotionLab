# Asset Provenance — Phase 7A

Every visual asset consumed by the engine is engine-owned. This file is
the provenance ledger; extend it whenever an asset family is added.

## Built-in icon registry (`src/visual/icons.ts`)

| field | value |
|---|---|
| source | ASM original — authored in-repo for this project |
| authoring | project-native vector geometry (SVG path/line/arc literals) |
| viewBox | `0 0 24 24`, stroke-only, round caps/joins |
| license | repository license — project-owned, commercially usable |
| third-party refs | none — no Font Awesome / Material / Lucide / Heroicons / Phosphor / Mira / Canva geometry copied or approximated |

Names (28 + 2 legacy aliases): arrow-right, arrow-left, arrow-up,
arrow-down, book, brain, calendar, chart, check, clock, cross, document,
gear, heart, home, info, lightbulb, location, minus, people, person,
plus, question, search, shield, star, target, warning
(aliases: arrow → arrow-right, circle → info).

## Themes (`themes/*.json`)

Engine-owned token/palette definitions authored for this project. No
external design-system files are imported.

## Decorative primitives

Generated at runtime from slot geometry (rects, circles, rules). No
asset files exist.

## Fonts

Symbolic family names only (`system-sans` stack). No font files are
bundled; font bundling/licensing is a separate deferred decision
(see ROADMAP license gate).

## Showcase corpus (`examples/visual/*.json`)

Original educational content (water cycle, heart, project lifecycle,
security triad, statistic). No copyrighted artwork, no generated
images, no external references.

## Audit rule

Any proposed third-party visual asset requires a STOP-and-report:
source, license, commercial rights, attribution, modification rights —
before it enters the tree. Phase 7A result: 0 third-party assets.
