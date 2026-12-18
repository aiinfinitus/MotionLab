# Third-Party Inventory — Phase 0B

| Package | Version | Purpose | License | Direct/Dev | Source | Decision |
|---|---|---|---|---|---|---|
| ajv | 8.20.0 | JSON Schema validation (2020-12) | MIT | runtime | github.com/ajv-validator/ajv | adopt |
| typescript | 5.9.3 | language toolchain | Apache-2.0 | dev | github.com/microsoft/TypeScript | adopt |
| vitest | 2.1.9 | test runner | MIT | dev | github.com/vitest-dev/vitest | adopt |
| tsx | 4.23.15 | TS dev runner | MIT | dev | github.com/privatenumber/tsx | adopt |
| eslint | 9.39.5 | linter | MIT | dev | github.com/eslint/eslint | adopt |
| @eslint/js | 9.39.5 | eslint base config | MIT | dev | github.com/eslint/eslint | adopt |
| typescript-eslint | 8.70.1 | TS lint rules | MIT | dev | github.com/typescript-eslint/typescript-eslint | adopt |
| @types/node | 22.20.4 | Node types | MIT | dev | github.com/DefinitelyTyped/DefinitelyTyped | adopt |

No runtime dependency beyond `ajv`. No custom/noncommercial licenses.
Transitive dependencies are pinned via `package-lock.json` and inherit
audit at each major phase boundary.

Note: eslint 9.39.5 is deprecated upstream per install warning;
acceptable for 0B tooling — revisit at next dependency audit.
