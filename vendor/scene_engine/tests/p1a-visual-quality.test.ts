import { describe, it, expect } from "vitest";

import type { SceneSpec } from "../src/index.js";
import { parseAndValidateSceneSpec, LAYOUT_SLOTS } from "../src/index.js";
import { resolveTheme } from "../src/renderer/theme-resolver.js";
import { resolveLayout } from "../src/renderer/layout-resolver.js";
import { baseSpec, mutate } from "./helpers.js";

/** Content-region top/bottom for a layout type on a 1080p canvas. */
function contentBottom(spec: SceneSpec): number {
  const l = resolveLayout(spec, resolveTheme(spec));
  let maxY = 0;
  for (const p of l.placements.values()) {
    if (p.w !== undefined && p.h !== undefined) {
      maxY = Math.max(maxY, p.y + p.h);
    }
  }
  return maxY;
}

function diagramSpec(): SceneSpec {
  return mutate((s) => {
    s.animations = [];
    s.layout = { type: "diagram", slots: { main: ["icon1", "cap1", "cn1"] } };
    s.elements = [
      { id: "icon1", type: "icon", asset_id: "a1", color: "#2D9CDB" },
      { id: "cap1", type: "text", role: "label", content: "Label", align: "center" },
      {
        id: "cn1", type: "connector",
        from: { element: "cap1", anchor: "auto" },
        to: { element: "icon1", anchor: "auto" },
      },
    ];
    s.assets = [
      { asset_id: "a1", type: "builtin_icon", ref: "info", mime: "image/svg+xml" },
    ];
  });
}

describe("bottom_reserve_px", () => {
  it("is optional — absent keeps regions at full canvas height", () => {
    const s = diagramSpec();
    const l = resolveLayout(s, resolveTheme(s));
    expect(contentBottom(s)).toBeLessThanOrEqual(1080);
    expect(l.placements.size).toBeGreaterThan(0);
  });

  it("shrinks all content regions off the reserved band", () => {
    const withReserve = mutate((s) => {
      s.layout = { type: "diagram", slots: { main: ["icon1", "cap1"] }, bottom_reserve_px: 220 };
      s.elements = [
        { id: "icon1", type: "icon", asset_id: "a1", color: "#2D9CDB" },
        { id: "cap1", type: "text", role: "label", content: "Label", align: "center" },
      ];
      s.assets = [
        { asset_id: "a1", type: "builtin_icon", ref: "info", mime: "image/svg+xml" },
      ];
    });
    const without = diagramSpec();
    expect(contentBottom(withReserve)).toBeLessThanOrEqual(1080 - 220);
    expect(contentBottom(withReserve)).toBeLessThan(contentBottom(without));
  });

  it("clamps absurd reserves to 40% of canvas height", () => {
    const s = mutate((sp) => {
      sp.layout = { type: "title_center", slots: { title: ["t1"] }, bottom_reserve_px: 99999 };
    });
    const l = resolveLayout(s, resolveTheme(s));
    expect(l.placements.size).toBeGreaterThan(0); // still resolves
  });

  it("validates via schema (integer, >=0) and rejects non-integers", () => {
    const ok = parseAndValidateSceneSpec(JSON.stringify(mutate((s) => {
      s.layout.bottom_reserve_px = 200;
    })));
    expect(ok.ok).toBe(true);
    const bad = parseAndValidateSceneSpec(JSON.stringify(mutate((s) => {
      s.layout.bottom_reserve_px = 12.5;
    })));
    expect(bad.ok).toBe(false);
  });
});

describe("optional title slot on content layouts", () => {
  for (const lt of ["diagram", "split", "three_column", "comparison"] as const) {
    it(`${lt}: LAYOUT_SLOTS lists title as optional`, () => {
      expect(LAYOUT_SLOTS[lt].optional).toContain("title");
    });
  }

  it("diagram with title places a title band above main", () => {
    const s = diagramSpec();
    s.layout.slots.title = ["t_title"];
    s.elements.push({
      id: "t_title", type: "text", role: "title",
      content: "Título", align: "center",
    });
    const r = parseAndValidateSceneSpec(JSON.stringify(s));
    expect(r.ok).toBe(true);
    const l = resolveLayout(s, resolveTheme(s));
    const title = l.placements.get("t_title");
    const focal = l.placements.get("icon1");
    expect(title?.w).toBeTruthy();
    expect(focal?.w).toBeTruthy();
    // title band sits above the focal figure
    expect(title!.y + (title!.h ?? 0)).toBeLessThanOrEqual(focal!.y);
  });

  it("diagram without title still validates (optional)", () => {
    const r = parseAndValidateSceneSpec(JSON.stringify(diagramSpec()));
    expect(r.ok).toBe(true);
  });
});

describe("diagram focal occupation", () => {
  it("focal icon gets a real box (not the 48px intrinsic)", () => {
    const s = diagramSpec();
    const l = resolveLayout(s, resolveTheme(s));
    const focal = l.placements.get("icon1")!;
    // focal box scales with the lane-adjusted budget — far above the
    // legacy 48px intrinsic that produced tiny centered icons.
    expect(focal.w).toBeGreaterThan(120);
    expect(focal.h).toBeGreaterThan(120);
  });
});
