/**
 * Phase 7B — structural visual composition.
 * Adaptive process cards (semantic step groups, badges, boosted labels)
 * and diagram focal scaling / callout lanes. All assertions are on
 * deterministic resolved geometry — no browser required.
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import type { SceneSpec, TextElement, ShapeElement, ConnectorElement } from "../src/index.js";
import { parseAndValidateSceneSpec } from "../src/index.js";
import { resolveTheme } from "../src/renderer/theme-resolver.js";
import { resolveLayout } from "../src/renderer/layout-resolver.js";
import { buildRenderPlan } from "../src/renderer/plan-builder.js";
import { mutate } from "./helpers.js";

const examplesDir = fileURLToPath(new URL("../examples", import.meta.url));

function loadExample(name: string): SceneSpec {
  const r = parseAndValidateSceneSpec(readFileSync(`${examplesDir}/${name}`, "utf8"));
  if (!r.ok) throw new Error(`${name} invalid`);
  return r.value;
}

function resolveOf(spec: SceneSpec) {
  return resolveLayout(spec, resolveTheme(spec));
}

/** Process spec with n shape+label steps chained by arrow connectors. */
function processSpec(n: number, label = "Step"): SceneSpec {
  return mutate((m) => {
    const els: SceneSpec["elements"] = [
      { id: "ttl", type: "text", role: "title", content: "Process", align: "center" },
    ];
    const ids: string[] = [];
    for (let i = 0; i < n; i++) {
      const s: ShapeElement = { id: `st${i}`, type: "shape", shape: "rounded_rect" };
      const t: TextElement = { id: `st${i}t`, type: "text", role: "label", content: label, align: "center" };
      els.push(s, t);
      ids.push(`st${i}`, `st${i}t`);
      if (i > 0) {
        const c: ConnectorElement = {
          id: `k${i}`, type: "connector",
          from: { element: `st${i - 1}`, anchor: "right" },
          to: { element: `st${i}`, anchor: "left" },
          kind: "elbow", marker: "arrow",
        };
        els.push(c);
        ids.push(`k${i}`);
      }
    }
    m.elements = els;
    m.layout = { type: "process", slots: { title: ["ttl"], steps: ids } };
  });
}

describe("process composition — 07 regression", () => {
  const l = resolveOf(loadExample("07-process.json"));

  it("sizes cards to content instead of filling the region", () => {
    const region = l.slotRects.get("steps")!;
    for (const id of ["s1", "s2", "s3"]) {
      const p = l.placements.get(id)!;
      expect(p.h!).toBeLessThan(region.h * 0.5);
      expect(p.h!).toBeGreaterThanOrEqual(96);
    }
  });

  it("boosts inside labels well above the preferred size", () => {
    for (const id of ["s1t", "s2t", "s3t"]) {
      const p = l.placements.get(id)!;
      expect(p.inside).toBeDefined();
      expect(p.labelSize!).toBeGreaterThanOrEqual(56);
    }
  });

  it("keeps uniform card geometry across the row", () => {
    const ws = new Set(["s1", "s2", "s3"].map((id) => l.placements.get(id)!.w));
    const hs = new Set(["s1", "s2", "s3"].map((id) => l.placements.get(id)!.h));
    const ys = new Set(["s1", "s2", "s3"].map((id) => l.placements.get(id)!.y));
    expect(ws.size).toBe(1);
    expect(hs.size).toBe(1);
    expect(ys.size).toBe(1);
  });

  it("emits no unresolved collisions", () => {
    expect(
      l.diagnostics.filter((d) => d.code === "LAYOUT_COLLISION_UNRESOLVED"),
    ).toHaveLength(0);
  });

  it("adds step badge + accent bar chrome to the plan", () => {
    const spec = loadExample("07-process.json");
    const plan = buildRenderPlan({
      spec, theme: resolveTheme(spec), layout: l,
      assets: new Map(),
    });
    for (const id of ["s1", "s2", "s3"]) {
      const n = plan.nodes.find((x) => x.id === id);
      expect(n?.kind).toBe("shape");
      if (n?.kind === "shape") {
        expect(n.topBar).toBeTruthy();
        expect(n.badge?.text).toMatch(/^0[1-3]$/);
        expect(n.badge!.size).toBeGreaterThanOrEqual(36);
      }
    }
    const t = plan.nodes.find((x) => x.id === "s1t");
    expect(t?.kind === "text" && t.fontSize).toBeGreaterThanOrEqual(56);
  });
});

describe("process composition — step-count matrix", () => {
  for (const n of [2, 3, 4, 5, 6, 8]) {
    it(`lays out ${n} steps with uniform cards and no collisions`, () => {
      const l = resolveOf(processSpec(n));
      const wantRows = n > 4 ? 2 : 1;
      const rows = new Set<number>();
      const ws = new Set<number>();
      const hs = new Set<number>();
      for (let i = 0; i < n; i++) {
        const p = l.placements.get(`st${i}`)!;
        rows.add(p.y);
        ws.add(p.w!);
        hs.add(p.h!);
        const lp = l.placements.get(`st${i}t`)!;
        expect(lp.inside).toBe(`st${i}`);
        expect(lp.labelSize).toBeGreaterThanOrEqual(28);
      }
      expect(rows.size).toBe(wantRows);
      expect(ws.size).toBe(1);
      expect(hs.size).toBe(1);
      expect(
        l.diagnostics.filter((d) => d.code === "LAYOUT_COLLISION_UNRESOLVED"),
      ).toHaveLength(0);
    });
  }

  it("splits 5 steps into balanced rows (3+2)", () => {
    const l = resolveOf(processSpec(5));
    const rowYs = [...new Set([0, 1, 2, 3, 4].map((i) => l.placements.get(`st${i}`)!.y))];
    expect(rowYs.length).toBe(2);
    const top = [0, 1, 2].map((i) => l.placements.get(`st${i}`)!.y);
    expect(new Set(top).size).toBe(1);
  });
});

describe("process composition — long labels", () => {
  it("keeps long labels bounded: card grows, font stays under the cap", () => {
    const short = resolveOf(processSpec(3, "Vote"));
    const long = resolveOf(processSpec(
      3, "A long deliberation stage inside the committee review process",
    ));
    const sh = short.placements.get("st0")!.h!;
    const lh = long.placements.get("st0")!.h!;
    expect(lh).toBeGreaterThanOrEqual(sh);
    const ls = long.placements.get("st0t")!.labelSize!;
    expect(ls).toBeLessThanOrEqual(66);
    expect(ls).toBeGreaterThanOrEqual(20);
    const region = long.slotRects.get("steps")!;
    expect(long.placements.get("st0")!.h!).toBeLessThanOrEqual(region.h);
    expect(
      long.diagnostics.filter((d) => d.code === "LAYOUT_COLLISION_UNRESOLVED"),
    ).toHaveLength(0);
  });
});

describe("diagram composition — 08 regression", () => {
  const l = resolveOf(loadExample("08-educational-diagram.json"));

  it("scales the focal figure well beyond the old half-region bound", () => {
    const cell = l.placements.get("cell")!;
    const region = l.slotRects.get("main")!;
    expect(cell.w!).toBeGreaterThan(Math.round(region.h * 0.62));
    expect(l.metrics.focal?.id).toBe("cell");
    expect(l.metrics.focal!.fraction).toBeGreaterThan(0.15);
  });

  it("keeps callouts in connector-anchor lanes with boosted labels", () => {
    const nl = l.placements.get("nucleus_lbl")!;
    const ml = l.placements.get("membrane_lbl")!;
    const cell = l.placements.get("cell")!;
    expect(nl.y!).toBeGreaterThan(cell.y! + cell.h!); // below the figure
    expect(ml.y! + ml.h!).toBeLessThan(cell.y!); // above the figure
    expect(nl.labelSize!).toBeGreaterThanOrEqual(36);
    expect(ml.labelSize!).toBeGreaterThanOrEqual(36);
  });

  it("sizes callout chips to their label content", () => {
    const nl = l.placements.get("nucleus_lbl")!;
    const ml = l.placements.get("membrane_lbl")!;
    expect(ml.w!).toBeGreaterThan(nl.w!); // "Cell membrane" > "Nucleus"
    expect(nl.h!).toBeLessThanOrEqual(96);
  });

  it("marks lane labels with chip chrome in the plan", () => {
    const spec = loadExample("08-educational-diagram.json");
    const plan = buildRenderPlan({
      spec, theme: resolveTheme(spec), layout: l, assets: new Map(),
    });
    for (const id of ["nucleus_lbl", "membrane_lbl"]) {
      const n = plan.nodes.find((x) => x.id === id);
      expect(n?.kind === "text" && n.chip).toBeTruthy();
      expect(n?.kind === "text" && n.fontSize).toBeGreaterThanOrEqual(36);
    }
  });
});

describe("diagram composition — lane and label variants", () => {
  const cell = {
    id: "cell", type: "svg" as const, viewBox: "0 0 400 400",
    paths: [
      { d: "M 200 40 C 300 40 360 120 360 200 C 360 280 300 360 200 360 C 100 360 40 280 40 200 C 40 120 100 40 200 40 Z", fill: "#F2F2F2" },
    ],
  };

  function diagramSpec(
    labels: Array<{ id: string; content: string; anchor: "top" | "bottom" | "left" | "right"; connector?: boolean }>,
  ): SceneSpec {
    return mutate((m) => {
      const els: SceneSpec["elements"] = [cell];
      const ids: string[] = ["cell"];
      labels.forEach((lb, i) => {
        els.push({ id: lb.id, type: "text", role: "label", content: lb.content, align: "center" });
        ids.push(lb.id);
        if (lb.connector) {
          const c: ConnectorElement = {
            id: `c${i}`, type: "connector",
            from: { element: lb.id, anchor: lb.anchor },
            to: { element: "cell", anchor: "center" },
            kind: "elbow", marker: "dot",
          };
          els.push(c);
          ids.push(`c${i}`);
        }
      });
      m.elements = els;
      m.layout = { type: "diagram", slots: { main: ids } };
    });
  }

  it("uses all four lanes for four connector callouts", () => {
    const l = resolveOf(diagramSpec([
      { id: "a", content: "Alpha", anchor: "bottom", connector: true },
      { id: "b", content: "Beta", anchor: "top", connector: true },
      { id: "c", content: "Gamma", anchor: "left", connector: true },
      { id: "d", content: "Delta", anchor: "right", connector: true },
    ]));
    const cell = l.placements.get("cell")!;
    expect(l.placements.get("a")!.y! + l.placements.get("a")!.h!).toBeLessThanOrEqual(cell.y!);
    expect(l.placements.get("b")!.y!).toBeGreaterThanOrEqual(cell.y! + cell.h!);
    expect(l.placements.get("c")!.x!).toBeGreaterThanOrEqual(cell.x! + cell.w!);
    expect(l.placements.get("d")!.x! + l.placements.get("d")!.w!).toBeLessThanOrEqual(cell.x!);
    expect(
      l.diagnostics.filter((x) => x.code === "LAYOUT_COLLISION_UNRESOLVED"),
    ).toHaveLength(0);
  });

  it("stacks two callouts on the same lane without overlap", () => {
    const l = resolveOf(diagramSpec([
      { id: "a", content: "Alpha", anchor: "bottom", connector: true },
      { id: "b", content: "Beta", anchor: "bottom", connector: true },
    ]));
    const a = l.placements.get("a")!;
    const b = l.placements.get("b")!;
    expect(a.y!).not.toBe(b.y!);
  });

  it("inlines non-connector labels inside the focal figure", () => {
    const l = resolveOf(diagramSpec([
      { id: "inner", content: "inside", anchor: "top" },
    ]));
    const p = l.placements.get("inner")!;
    expect(p.inside).toBe("cell");
    expect(p.labelSize).toBeGreaterThanOrEqual(28);
  });

  it("keeps a lone focal figure large when no callouts exist", () => {
    const l = resolveOf(diagramSpec([]));
    const cell = l.placements.get("cell")!;
    const region = l.slotRects.get("main")!;
    expect(cell.h!).toBeGreaterThanOrEqual(Math.round(region.h * 0.7));
  });

  it("normalizes sparse content: padded viewBox still fills the budget", () => {
    const sparse = mutate((m) => {
      m.elements = [{
        id: "cell", type: "svg", viewBox: "0 0 400 400",
        paths: [{ d: "M 160 160 L 240 160 L 240 240 L 160 240 Z", fill: "#F2F2F2" }],
      }];
      m.layout = { type: "diagram", slots: { main: ["cell"] } };
    });
    const l = resolveOf(sparse);
    const region = l.slotRects.get("main")!;
    const c = l.placements.get("cell")!;
    // content fraction 0.2 → box capped at budget, content ≈ 26% of it —
    // but never smaller than 35% of the lane budget box.
    expect(c.h!).toBeGreaterThanOrEqual(Math.round(region.h * 0.35));
    expect(c.h!).toBeLessThanOrEqual(region.h);
  });
});

describe("composition determinism", () => {
  it("resolves identical placements and metrics across runs", () => {
    for (const f of ["07-process.json", "08-educational-diagram.json"]) {
      const spec = loadExample(f);
      const a = resolveOf(spec);
      const b = resolveOf(spec);
      expect(JSON.stringify([...a.placements])).toBe(
        JSON.stringify([...b.placements]),
      );
      expect(a.metrics).toEqual(b.metrics);
    }
  });

  it("exposes occupancy metrics for composition audits", () => {
    const l = resolveOf(loadExample("08-educational-diagram.json"));
    expect(l.metrics.contentFraction).toBeGreaterThan(0.15);
    expect(l.metrics.semanticBox).toBeTruthy();
  });
});
