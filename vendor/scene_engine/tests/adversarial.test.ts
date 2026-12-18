import { describe, it, expect } from "vitest";
import { validateSceneSpec, parseAndValidateSceneSpec } from "../src/index.js";
import { baseSpec, mutate } from "./helpers.js";

describe("adversarial", () => {
  it("rejects deeply nested prototype-pollution-ish keys", () => {
    const raw = JSON.stringify(baseSpec());
    const poisoned = raw.replace('"metadata":{}', '"metadata":{},"__proto__":{"polluted":true}');
    const r = parseAndValidateSceneSpec(poisoned);
    expect(r.ok).toBe(false);
  });

  it("rejects constructor/prototype keys in slots", () => {
    const r = validateSceneSpec(mutate((s) => {
      (s.layout.slots as Record<string, unknown>)["__proto__"] = ["t1"];
    }));
    // may be rejected as unknown slot name or schema-invalid
    expect(r.ok).toBe(false);
  });

  it("treats HTML-looking text as plain text (accepted by schema, documented contract)", () => {
    const r = validateSceneSpec(mutate((s) => {
      const el = s.elements[0]!;
      if (el.type === "text") {
        el.content = "<b>bold</b> & \"quotes\" — plain text only";
      }
    }));
    // Contract: allowed at schema level; renderer must use textContent.
    expect(r.ok).toBe(true);
  });

  it("rejects selector-like animation targets", () => {
    for (const target of ["#t1", ".cls", "div>span", "//xpath"]) {
      const r = validateSceneSpec(mutate((s) => { s.animations[0]!.target = target; }));
      expect(r.ok).toBe(false);
    }
  });

  it("rejects text over 2000 chars at schema level", () => {
    const r = validateSceneSpec(mutate((s) => {
      const el = s.elements[0]!;
      if (el.type === "text") {
        el.content = "x".repeat(2001);
      }
    }));
    expect(r.ok).toBe(false);
  });

  it("rejects unknown MIME", () => {
    const r = validateSceneSpec(mutate((s) => {
      s.assets.push({
        asset_id: "a1", type: "local_file", ref: "x.bin",
        mime: "application/octet-stream" as never,
      });
      s.elements.push({ id: "i", type: "image", asset_id: "a1", fit: "cover" });
      s.layout.slots["title"]!.push("i");
    }));
    expect(r.ok).toBe(false);
  });

  it("rejects negative/huge z_index and opacity out of range", () => {
    expect(validateSceneSpec(mutate((s) => { s.elements[0]!.z_index = 5000; })).ok).toBe(false);
    expect(validateSceneSpec(mutate((s) => {
      s.elements[0]!.style = { opacity: 1.5 };
    })).ok).toBe(false);
  });

  it("rejects duration_sec=0 and negative start_sec", () => {
    expect(validateSceneSpec(mutate((s) => { s.duration_sec = 0; })).ok).toBe(false);
    expect(validateSceneSpec(mutate((s) => { s.animations[0]!.start_sec = -1; })).ok).toBe(false);
  });
});
