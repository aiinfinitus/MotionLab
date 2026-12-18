import { describe, it, expect } from "vitest";
import { readFileSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import {
  parseAndValidateSceneSpec,
  sha256SceneSpec,
} from "../src/index.js";

const examplesDir = fileURLToPath(new URL("../examples", import.meta.url));
const files = readdirSync(examplesDir).filter((f) => f.endsWith(".json")).sort();

describe("acceptance corpus", () => {
  it("has exactly 8 examples", () => {
    expect(files).toHaveLength(8);
  });

  for (const f of files) {
    it(`${f} validates`, () => {
      const raw = readFileSync(`${examplesDir}/${f}`, "utf8");
      const r = parseAndValidateSceneSpec(raw);
      expect(r.ok ? [] : r.errors).toEqual([]);
      expect(r.ok).toBe(true);
    });

    it(`${f} canonical hash is deterministic across runs`, () => {
      const raw = readFileSync(`${examplesDir}/${f}`, "utf8");
      const r1 = parseAndValidateSceneSpec(raw);
      const r2 = parseAndValidateSceneSpec(raw);
      expect(r1.ok && r2.ok).toBe(true);
      if (r1.ok && r2.ok) {
        expect(sha256SceneSpec(r1.value)).toBe(sha256SceneSpec(r2.value));
      }
    });
  }
});
