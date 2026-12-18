import { describe, it, expect } from "vitest";
import {
  validateSceneSpec,
  parseAndValidateSceneSpec,
  validateThemeSpec,
  canonicalizeSceneSpec,
  sha256SceneSpec,
  secondsToFrame,
  MAX_SPEC_BYTES,
} from "../src/index.js";
import { baseSpec, mutate } from "./helpers.js";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

describe("schema: positives", () => {
  it("accepts a minimal valid spec", () => {
    const r = validateSceneSpec(baseSpec());
    expect(r.ok).toBe(true);
  });

  it("accepts all fps values", () => {
    for (const fps of [24, 25, 30, 50, 60] as const) {
      const r = validateSceneSpec(mutate((s) => { s.fps = fps; }));
      expect(r.ok).toBe(true);
    }
  });

  it("accepts boundary canvas sizes", () => {
    for (const [w, h] of [[320, 240], [3840, 2160]] as const) {
      const r = validateSceneSpec(mutate((s) => { s.canvas = { width: w, height: h }; }));
      expect(r.ok).toBe(true);
    }
  });

  it("accepts animation ending exactly at scene duration", () => {
    const r = validateSceneSpec(
      mutate((s) => { s.animations[0]!.start_sec = 4; s.animations[0]!.duration_sec = 1; }),
    );
    expect(r.ok).toBe(true);
  });
});

describe("schema: negatives", () => {
  it("rejects non-object input", () => {
    for (const bad of [null, [], "x", 42]) {
      const r = validateSceneSpec(bad);
      expect(r.ok).toBe(false);
      if (!r.ok) expect(r.errors[0]!.code).toBe("SPEC_NOT_OBJECT");
    }
  });

  it("rejects schema_version 2", () => {
    const r = validateSceneSpec(mutate((s) => { (s as { schema_version: number }).schema_version = 2; }));
    expect(r.ok).toBe(false);
    if (!r.ok) expect(r.errors[0]!.code).toBe("SCHEMA_INVALID");
  });

  it("rejects unknown root key", () => {
    const r = validateSceneSpec(mutate((s) => { (s as unknown as Record<string, unknown>).hack = true; }));
    expect(r.ok).toBe(false);
  });

  it("rejects unknown element key", () => {
    const r = validateSceneSpec(mutate((s) => {
      (s.elements[0] as unknown as Record<string, unknown>).onclick = "alert(1)";
    }));
    expect(r.ok).toBe(false);
  });

  it("rejects unknown animation effect and easing", () => {
    const r1 = validateSceneSpec(mutate((s) => {
      s.animations[0]!.effect = "explode" as never;
    }));
    const r2 = validateSceneSpec(mutate((s) => {
      s.animations[0]!.easing = "bounce" as never;
    }));
    expect(r1.ok).toBe(false);
    expect(r2.ok).toBe(false);
  });

  it("rejects bad colors", () => {
    for (const c of ["rgb(0,0,0)", "var(--x)", "red", "#FFF", "url(x)", "calc(1)"]) {
      const r = validateSceneSpec(mutate((s) => { s.background.value = c; }));
      expect(r.ok).toBe(false);
    }
  });

  it("rejects invalid fps and duration > 120 and canvas out of bounds", () => {
    expect(validateSceneSpec(mutate((s) => { s.fps = 29 as never; })).ok).toBe(false);
    expect(validateSceneSpec(mutate((s) => { s.duration_sec = 121; })).ok).toBe(false);
    expect(validateSceneSpec(mutate((s) => { s.canvas.width = 300; })).ok).toBe(false);
    expect(validateSceneSpec(mutate((s) => { s.canvas.width = 4000; })).ok).toBe(false);
  });

  it("rejects bad scene_id and element id patterns", () => {
    expect(validateSceneSpec(mutate((s) => { s.scene_id = "bad id!"; })).ok).toBe(false);
    expect(validateSceneSpec(mutate((s) => { s.scene_id = ""; })).ok).toBe(false);
    expect(validateSceneSpec(mutate((s) => { s.elements[0]!.id = "#css"; })).ok).toBe(false);
  });

  it("rejects more than 100 elements and 200 animations", () => {
    expect(validateSceneSpec(mutate((s) => {
      s.elements = Array.from({ length: 101 }, (_, i) => ({
        id: `e${i}`, type: "shape" as const, shape: "rect" as const,
      }));
      s.layout.slots = { title: ["e0"] };
    })).ok).toBe(false);
    expect(validateSceneSpec(mutate((s) => {
      s.animations = Array.from({ length: 201 }, (_, i) => ({
        id: `a${i}`, target: "t1", effect: "fade_in" as const, start_sec: 0, duration_sec: 0.1,
      }));
    })).ok).toBe(false);
  });

  it("rejects spec > 1 MiB raw", () => {
    const big = " ".repeat(MAX_SPEC_BYTES + 1);
    const r = parseAndValidateSceneSpec(big);
    expect(r.ok).toBe(false);
    if (!r.ok) expect(r.errors[0]!.code).toBe("SPEC_TOO_LARGE");
  });

  it("rejects malformed JSON", () => {
    const r = parseAndValidateSceneSpec("{nope");
    expect(r.ok).toBe(false);
    if (!r.ok) expect(r.errors[0]!.code).toBe("SPEC_PARSE_ERROR");
  });

  it("rejects SVG markup in viewBox-style fields via strict keys", () => {
    const r = validateSceneSpec(mutate((s) => {
      s.elements.push({
        id: "svg1", type: "svg", viewBox: "0 0 1 1",
        paths: [{ d: "M0 0L1 1" }],
      });
      (s.elements[1] as unknown as Record<string, unknown>).markup = "<script>alert(1)</script>";
      s.layout.slots["title"]!.push("svg1");
    }));
    expect(r.ok).toBe(false);
  });
});

describe("theme spec", () => {
  it("accepts educational-cartoon-white", () => {
    const themePath = fileURLToPath(new URL("../themes/educational-cartoon-white.json", import.meta.url));
    const theme = JSON.parse(readFileSync(themePath, "utf8"));
    expect(validateThemeSpec(theme)).toEqual([]);
  });

  it("rejects theme with unknown key and bad color", () => {
    const themePath = fileURLToPath(new URL("../themes/educational-cartoon-white.json", import.meta.url));
    const theme = JSON.parse(readFileSync(themePath, "utf8"));
    theme.extra = 1;
    expect(validateThemeSpec(theme).length).toBeGreaterThan(0);
    delete theme.extra;
    theme.palette.ink = "rgb(0,0,0)";
    expect(validateThemeSpec(theme).length).toBeGreaterThan(0);
  });
});

describe("canonicalization + timing helpers", () => {
  it("produces stable hash independent of key order", () => {
    const s1 = baseSpec();
    const s2 = structuredClone(baseSpec());
    const reordered = Object.fromEntries(Object.entries(s2).reverse()) as SceneSpec;
    expect(canonicalizeSceneSpec(s1)).toBe(canonicalizeSceneSpec(reordered));
    expect(sha256SceneSpec(s1)).toBe(sha256SceneSpec(reordered));
    expect(sha256SceneSpec(s1)).toMatch(/^[0-9a-f]{64}$/);
  });

  it("canonicalize preserves array order", () => {
    const a = mutate((s) => { s.elements = [s.elements[0]!, { id: "z", type: "shape", shape: "rect" }]; s.layout.slots["title"]!.push("z"); });
    const b = structuredClone(a);
    b.elements.reverse();
    expect(canonicalizeSceneSpec(a)).not.toBe(canonicalizeSceneSpec(b));
  });

  it("secondsToFrame maps exact boundaries", () => {
    expect(secondsToFrame(0, 30)).toBe(0);
    expect(secondsToFrame(1, 30)).toBe(30);
    expect(secondsToFrame(0.5, 30)).toBe(15);
    expect(secondsToFrame(8, 30)).toBe(240);
    expect(secondsToFrame(0.016, 25)).toBe(0);
  });
});

type SceneSpec = import("../src/index.js").SceneSpec;
