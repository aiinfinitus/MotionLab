# Phase 1 — Third-party additions

| Package | Version | License | Scope | Purpose |
|---|---|---|---|---|
| playwright | 1.63.0 | Apache-2.0 | devDependency | Browser orchestration for static PNG capture |

Chromium is fetched by Playwright (`chromium_headless_shell-1243`,
"Chrome for Testing" 153.0.8010.12) into the user-level cache
(`%LOCALAPPDATA%\ms-playwright`). **Browser binaries are development
infrastructure only** — they are not vendored into the repo, not copied
into `dist`, and are not part of any distributable artifact.

**Commercial redistribution is NOT cleared.** If ASM Scene Engine is ever
shipped, a browser redistribution/licensing review is required before
release packaging (bundled Chromium vs. system-browser detection vs.
dedicated capture service).

Runtime dependencies remain: `ajv` only. No new production dependency
was added in Phase 1.
