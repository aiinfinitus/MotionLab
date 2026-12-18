/**
 * Phase 7C — semantic diagram vocabulary tests.
 *
 * Covers: deterministic path geometry, emit helpers, all composition
 * builders (schema-valid SceneSpec v1 output), output ordering/determinism,
 * theme × canvas matrix, collision/overflow cleanliness, SVG path safety,
 * and a browser smoke check for the composed showcase specs.
 */

import { describe, it, expect, afterAll } from "vitest";
import { createHash } from "node:crypto";
import { readFileSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";

import {
  parseAndValidateSceneSpec,
  resolveTheme,
  resolveLayout,
} from "../src/index.js";
import type { SceneSpec } from "../src/index.js";
import {
  n, roundedRectD, capsuleD, hexD, diamondD, ellipseD, ringD, arcD,
  arrowheadD, chamberD, bracketD, layerSlabD, axisD, checkpointD,
  terminalD, waveD, forkD,
} from "../src/visual/diagram/paths.js";
import {
  makeCtx, emitNode, emitSvg, emitText, emitConnector, emitIcon,
  emitGroup, emitChamber, emitRing, absPos, composeScene, variantPaint,
} from "../src/visual/diagram/compose.js";
import type { ComposeCtx } from "../src/visual/diagram/compose.js";
import {
  buildCycle, buildHierarchy, buildRadial, buildLayered, buildSystemMap,
  buildAnnotatedObject, buildCauseEffect, buildComparisonMap,
  buildContinuum, buildPathway, emitBracket, emitZone,
} from "../src/visual/diagram/compositions.js";
import type { NodeInput } from "../src/visual/diagram/compositions.js";
import { rect } from "../src/renderer/geometry.js";
import { renderSceneToPng } from "../src/preview/static-preview.js";
import { closeBrowserSession } from "../src/browser/render-page.js";

const diagramDir = fileURLToPath(new URL("../examples/visual/diagram", import.meta.url));
const sha = (s: string): string => createHash("sha256").update(s).digest("hex");

afterAll(async () => {
  await closeBrowserSession();
}, 30000);

// ── path primitives ────────────────────────────────────────────

describe("path primitives", () => {
  const PATH_CHARS = /^[MmLlHhVvCcSsQqTtAaZz0-9eE .,+-]+$/;
  const gens: Array<[string, string]> = [
    ["roundedRectD", roundedRectD(200, 120, 16)],
    ["capsuleD", capsuleD(200, 80)],
    ["hexD", hexD(200, 100)],
    ["diamondD", diamondD(160, 120)],
    ["ellipseD", ellipseD(100, 80, 60, 40)],
    ["ringD", ringD(100, 100, 90, 60)],
    ["arcD", arcD(100, 100, 200, 120, 0, 1.5).d],
    ["arrowheadD", arrowheadD(50, 50, 0.7, 14)],
    ["chamberD", chamberD(300, 200, 0.4)],
    ["bracketD", bracketD(60, 300, "right")],
    ["layerSlabD", layerSlabD(400, 90, 30)],
    ["axisD", axisD(400, 10)],
    ["checkpointD", checkpointD(12)],
    ["terminalD", terminalD(20, 10)],
    ["waveD", waveD(300, 20, 2)],
    ["forkD", forkD(120, 100, 3, "split").d],
  ];

  it("produce only path-data characters (no markup, no scripts)", () => {
    for (const [name, d] of gens) {
      expect(d, name).toMatch(PATH_CHARS);
      expect(d.length, name).toBeGreaterThan(5);
    }
  });

  it("are deterministic — identical inputs give identical output", () => {
    expect(roundedRectD(200, 120, 16)).toBe(roundedRectD(200, 120, 16));
    expect(chamberD(300, 200, 0.4)).toBe(chamberD(300, 200, 0.4));
    expect(arcD(100, 100, 200, 120, 0, 1.5).d)
      .toBe(arcD(100, 100, 200, 120, 0, 1.5).d);
    expect(waveD(300, 20, 2)).toBe(waveD(300, 20, 2));
    expect(forkD(120, 100, 3, "split").d).toBe(forkD(120, 100, 3, "split").d);
  });

  it("emit finite numbers only", () => {
    for (const [name, d] of gens) {
      const nums = d.match(/-?[\d.]+(?:e-?\d+)?/gi) ?? [];
      for (const x of nums) expect(Number.isFinite(Number(x)), `${name}:${x}`).toBe(true);
    }
  });

  it("closed shapes terminate with Z", () => {
    for (const d of [
      roundedRectD(100, 60, 8), capsuleD(100, 60), hexD(100, 60),
      diamondD(100, 60), ellipseD(50, 50, 40, 30), ringD(50, 50, 40, 25),
      chamberD(100, 80), layerSlabD(100, 40, 8), arrowheadD(0, 0, 0, 10),
      checkpointD(10), terminalD(20, 8),
    ]) {
      expect(d.trimEnd().endsWith("Z"), d).toBe(true);
    }
  });

  it("arcD reports end point + tangent for arrowheads", () => {
    const a = arcD(100, 100, 50, 50, 0, Math.PI / 2);
    expect(a.endX).toBeCloseTo(100, 1);
    expect(a.endY).toBeCloseTo(150, 1);
    expect(Number.isFinite(a.tangent)).toBe(true);
  });

  it("n() rounds to cents for stable serialization", () => {
    expect(n(1.234567)).toBe(1.23);
    expect(n(-2.999)).toBe(-3);
  });
});

// ── emit helpers ───────────────────────────────────────────────

describe("emit helpers", () => {
  const ctx = (): ComposeCtx =>
    makeCtx({ canvas: { width: 1920, height: 1080 }, theme: "educational_cartoon_white" });

  it("emitNode produces group + body + content children with stable ids", () => {
    const c = ctx();
    const ref = emitNode(c, {
      id: "n1", kind: "circle", variant: "primary",
      cx: 400, cy: 300, w: 160, h: 160, label: "Step", icon: "check",
    });
    const ids = c.elements.map((e) => e.id);
    expect(ids).toContain("n1__body");
    expect(ids).toContain("n1__icon");
    expect(ids).toContain("n1__label");
    expect(ids).toContain("n1");
    const g = c.elements.find((e) => e.id === "n1");
    expect(g?.type).toBe("group");
    if (g?.type === "group") {
      expect(g.layout).toBe("free");
      expect(g.children).toContain("n1__body");
    }
    expect(ref.box.w).toBe(160);
  });

  it("emitIcon registers a builtin_icon asset once", () => {
    const c = ctx();
    emitIcon(c, "i1", "check", 10, 10, 48);
    emitIcon(c, "i2", "check", 60, 10, 48);
    emitIcon(c, "i3", "star", 110, 10, 48);
    expect([...c.assets.keys()].sort()).toEqual(["check", "star"]);
    expect(c.assets.get("check")?.type).toBe("builtin_icon");
  });

  it("emitConnector defaults to arrow with theme connector color", () => {
    const c = ctx();
    const el = emitConnector(c, "e1", "a", "right", "b", "left");
    expect(el.type).toBe("arrow");
    expect(el.stroke).toBe(c.tokens.colors.connector);
    const plain = emitConnector(c, "e2", "a", "right", "b", "left", { arrow: false });
    expect(plain.type).toBe("connector");
  });

  it("absPos clamps to the schema floor", () => {
    expect(absPos(-5, -3)).toEqual({ mode: "absolute", x: 0, y: 0 });
    expect(absPos(10.6, 20.4)).toEqual({ mode: "absolute", x: 11, y: 20 });
  });

  it("variantPaint resolves every variant on every theme", () => {
    for (const theme of ["educational_cartoon_white", "professional_light", "dark_tech"]) {
      const c = makeCtx({ canvas: { width: 1920, height: 1080 }, theme });
      for (const v of ["primary", "secondary", "accent", "neutral", "success", "warning", "danger"] as const) {
        const p = variantPaint(c, v);
        expect(p.fill).toMatch(/^#|^transparent$/);
        expect(p.text).toMatch(/^#/);
      }
    }
  });
});

// ── composition builders — schema validity + determinism ───────

const REGION = rect(150, 250, 1620, 700);

const scene = (
  id: string,
  build: (ctx: ComposeCtx, region: typeof REGION) => void,
  opts: { theme?: string; canvas?: { width: number; height: number } } = {},
): SceneSpec =>
  composeScene({
    sceneId: id,
    title: id,
    canvas: opts.canvas ?? { width: 1920, height: 1080 },
    durationSec: 6,
    theme: opts.theme ?? "educational_cartoon_white",
    build,
  });

const validate = (spec: SceneSpec): void => {
  const r = parseAndValidateSceneSpec(JSON.stringify(spec));
  expect(r.ok ? [] : r.errors.map((e) => `${e.path}: ${e.message}`)).toEqual([]);
};

const cleanLayout = (spec: SceneSpec): void => {
  const layout = resolveLayout(spec, resolveTheme(spec));
  const bad = layout.diagnostics.filter(
    (d) => d.code === "LAYOUT_COLLISION_UNRESOLVED" || d.code === "LAYOUT_UNRESOLVABLE",
  );
  expect(bad.map((d) => `${d.code}:${d.elementId}`)).toEqual([]);
  for (const [id, p] of layout.placements) {
    expect(Number.isFinite(p.x) && Number.isFinite(p.y), id).toBe(true);
    if (p.w !== undefined) {
      expect(p.x, id).toBeGreaterThanOrEqual(-1);
      expect(p.y, id).toBeGreaterThanOrEqual(-1);
      expect(p.x + p.w, id).toBeLessThanOrEqual(spec.canvas.width + 1);
      expect(p.y + (p.h ?? 0), id).toBeLessThanOrEqual(spec.canvas.height + 1);
    }
  }
};

describe("composition builders", () => {
  const nodes = (labels: string[]): NodeInput[] => labels.map((l) => ({ label: l }));

  it("cycle supports sizes 3, 4, 5, 6 and 8", () => {
    for (const k of [3, 4, 5, 6, 8]) {
      const spec = scene(`cyc${k}`, (ctx, r) => {
        buildCycle({ nodes: nodes(Array.from({ length: k }, (_, i) => `S${i + 1}`)) }, r, ctx);
      });
      validate(spec);
      cleanLayout(spec);
      const ring = spec.elements.filter((e) => e.id.startsWith("cyc_n") && e.type === "group");
      expect(ring).toHaveLength(k);
    }
  });

  it("cycle supports counterclockwise direction and a center hub", () => {
    const spec = scene("cyc_ccw", (ctx, r) => {
      buildCycle({
        nodes: nodes(["A", "B", "C", "D"]),
        direction: "counterclockwise",
        center: { label: "Hub" },
      }, r, ctx);
    });
    validate(spec);
    cleanLayout(spec);
    expect(spec.elements.some((e) => e.id === "cyc_center")).toBe(true);
    expect(spec.elements.some((e) => e.id === "cyc_wrap")).toBe(true);
  });

  it("hierarchy lays out a depth-3 tree top-down and left-right", () => {
    const root = {
      label: "Root",
      children: [
        { label: "A", children: [{ label: "A1" }, { label: "A2" }] },
        { label: "B", children: [{ label: "B1" }] },
      ],
    };
    for (const orientation of ["top_down", "left_right"] as const) {
      const spec = scene(`hier_${orientation}`, (ctx, r) => {
        buildHierarchy({ root, orientation }, r, ctx);
      });
      validate(spec);
      cleanLayout(spec);
      // 6 nodes → 5 elbow connectors
      const links = spec.elements.filter((e) => e.id.startsWith("e_h_"));
      expect(links).toHaveLength(5);
    }
  });

  it("radial places hub + satellites with spokes", () => {
    const spec = scene("radial", (ctx, r) => {
      buildRadial({
        hub: { label: "Core" },
        satellites: nodes(["S1", "S2", "S3", "S4", "S5"]),
      }, r, ctx);
    });
    validate(spec);
    cleanLayout(spec);
    expect(spec.elements.filter((e) => e.id.startsWith("rad_e"))).toHaveLength(5);
  });

  it("layered supports flat vertical, horizontal and strata styles", () => {
    for (const [orientation, style] of [
      ["vertical", "flat"], ["horizontal", "flat"], ["vertical", "strata"],
    ] as const) {
      const spec = scene(`lay_${orientation}_${style}`, (ctx, r) => {
        buildLayered({
          layers: nodes(["L1", "L2", "L3"]), orientation, style,
        }, r, ctx);
      });
      validate(spec);
      cleanLayout(spec);
    }
  });

  it("system map chains stages and draws the feedback arc", () => {
    const spec = scene("sys", (ctx, r) => {
      buildSystemMap({
        stages: nodes(["In", "Work", "Out"]),
        feedback: "loop",
      }, r, ctx);
    });
    validate(spec);
    cleanLayout(spec);
    expect(spec.elements.some((e) => e.id === "sys_feedback")).toBe(true);
    expect(spec.elements.some((e) => e.id === "sys_fb_lbl")).toBe(true);
  });

  it("annotated object places lane callouts with leaders", () => {
    const spec = scene("obj", (ctx, r) => {
      buildAnnotatedObject({
        focal: "cell",
        internal: [{ text: "core", ax: 0.5, ay: 0.5 }],
        callouts: [
          { text: "left top", ax: 0.1, ay: 0.2 },
          { text: "left bottom", ax: 0.1, ay: 0.8 },
          { text: "right mid", ax: 0.9, ay: 0.5 },
          { text: "top", ax: 0.5, ay: 0.05 },
        ],
      }, r, ctx);
    });
    validate(spec);
    cleanLayout(spec);
    const leaders = spec.elements.filter((e) => e.id.startsWith("obj_l"));
    expect(leaders).toHaveLength(4);
    const markers = spec.elements.filter((e) => e.id.startsWith("obj_mk"));
    expect(markers).toHaveLength(4);
  });

  it("annotated object supports vessel and chamber focal kinds", () => {
    for (const focal of ["vessel", "chamber"] as const) {
      const spec = scene(`obj_${focal}`, (ctx, r) => {
        buildAnnotatedObject({
          focal, callouts: [{ text: "note", ax: 0.9, ay: 0.5 }],
        }, r, ctx);
      });
      validate(spec);
      cleanLayout(spec);
    }
  });

  it("cause-effect fans causes in and effects out", () => {
    const spec = scene("ce", (ctx, r) => {
      buildCauseEffect({
        causes: nodes(["C1", "C2", "C3"]),
        event: { label: "Event" },
        effects: nodes(["E1", "E2"]),
      }, r, ctx);
    });
    validate(spec);
    cleanLayout(spec);
    expect(spec.elements.filter((e) => /^ce_i\d+$/.test(e.id))).toHaveLength(3);
    expect(spec.elements.filter((e) => /^ce_o\d+$/.test(e.id))).toHaveLength(2);
  });

  it("comparison map nests a Venn pair plus shared items in one group", () => {
    const spec = scene("cmp", (ctx, r) => {
      buildComparisonMap({
        left: { label: "A", items: ["a1", "a2"] },
        right: { label: "B", items: ["b1", "b2"] },
        shared: { label: "Both", items: ["s1"] },
      }, r, ctx);
    });
    validate(spec);
    cleanLayout(spec);
    const g = spec.elements.find((e) => e.id === "cmp");
    expect(g?.type).toBe("group");
    if (g?.type === "group") {
      expect(g.children).toContain("cmp_left");
      expect(g.children).toContain("cmp_ci0");
    }
  });

  it("continuum lays out stops with min/max captions", () => {
    const spec = scene("cont", (ctx, r) => {
      buildContinuum({
        stops: [
          { label: "Low", sub: "s0" }, { label: "Mid" }, { label: "High", sub: "s2" },
        ],
        minLabel: "min", maxLabel: "max",
      }, r, ctx);
    });
    validate(spec);
    cleanLayout(spec);
    expect(spec.elements.some((e) => e.id === "cont_axis")).toBe(true);
  });

  it("pathway supports branch, checkpoints and terminal marker", () => {
    const spec = scene("pw", (ctx, r) => {
      buildPathway({
        steps: nodes(["S1", "S2", "S3", "S4"]),
        checkpoints: [1],
        branch: { at: 1, node: { label: "Alt" } },
        terminal: "marker",
      }, r, ctx);
    });
    validate(spec);
    cleanLayout(spec);
    expect(spec.elements.some((e) => e.id === "pw_branch")).toBe(true);
    expect(spec.elements.some((e) => e.id === "pw_b2")).toBe(true);
  });

  it("emitBracket and emitZone produce valid paint layers", () => {
    const spec = scene("zone", (ctx, r) => {
      emitZone(ctx, "z1", rect(r.x, r.y, 300, 200));
      emitBracket(ctx, "b1", rect(r.x, r.y, 300, 200), "left");
      emitChamber(ctx, "ch", r.x + 400, r.y, 300, 200);
      emitRing(ctx, "rg", r.x + 900, r.y + 100, 90, 18);
      emitSvg(ctx, "s", r.x, r.y + 300, 100, 60, [{ d: "M0 0 L100 60" }]);
      emitText(ctx, "t", "hello", r.x, r.y + 400);
      emitGroup(ctx, "g", r.x, r.y, ["s"]);
    });
    validate(spec);
    cleanLayout(spec);
  });
});

// ── determinism / corpus hygiene ───────────────────────────────

describe("composition determinism", () => {
  it("identical model produces byte-identical specs", () => {
    const build = (ctx: ComposeCtx, r: typeof REGION): void => {
      buildCycle({ nodes: [{ label: "A" }, { label: "B" }, { label: "C" }, { label: "D" }] }, r, ctx);
      buildPathway({ steps: [{ label: "P1" }, { label: "P2" }] }, rect(r.x, r.y + 500, r.w, 160), ctx);
    };
    const a = JSON.stringify(scene("d1", build));
    const b = JSON.stringify(scene("d1", build));
    expect(a).toBe(b);
    expect(sha(a)).toBe(sha(b));
  });

  it("element emission order is stable (insertion order preserved)", () => {
    const spec = scene("ord", (ctx, r) => {
      buildSystemMap({ stages: [{ label: "A" }, { label: "B" }, { label: "C" }] }, r, ctx);
    });
    const ids = spec.elements.map((e) => e.id);
    expect(ids).toEqual([...ids]); // snapshot
    const spec2 = scene("ord", (ctx, r) => {
      buildSystemMap({ stages: [{ label: "A" }, { label: "B" }, { label: "C" }] }, r, ctx);
    });
    expect(spec2.elements.map((e) => e.id)).toEqual(ids);
  });

  it("compositions use only SceneSpec v1 element types", () => {
    const allowed = new Set([
      "text", "image", "shape", "svg", "icon", "arrow", "connector", "chart", "group",
    ]);
    const spec = scene("types", (ctx, r) => {
      buildCycle({ nodes: [{ label: "A" }, { label: "B" }, { label: "C" }], center: { label: "H" } }, r, ctx);
      buildRadial({ hub: { label: "H" }, satellites: [{ label: "S" }] }, rect(r.x, r.y, 400, 300), ctx);
    });
    for (const e of spec.elements) expect(allowed.has(e.type), e.id).toBe(true);
    expect(spec.schema_version).toBe(1);
  });

  it("svg elements carry only whitelisted path fields", () => {
    const spec = scene("svgok", (ctx, r) => {
      buildAnnotatedObject({
        focal: "cell",
        callouts: [{ text: "n", ax: 0.9, ay: 0.9 }],
        internal: [{ text: "i", ax: 0.5, ay: 0.5 }],
      }, r, ctx);
    });
    for (const e of spec.elements) {
      if (e.type !== "svg") continue;
      for (const p of e.paths) {
        expect(Object.keys(p).sort()).toEqual(
          ["d", "fill", "stroke", "stroke_width"].filter((k) => p[k as keyof typeof p] !== undefined).sort(),
        );
        expect(p.d).not.toMatch(/[<>="'%;()]/);
      }
    }
  });
});

// ── theme × canvas matrix ──────────────────────────────────────

describe("theme and canvas matrix", () => {
  const themes = ["educational_cartoon_white", "professional_light", "dark_tech"];
  const canvases = [
    { width: 1920, height: 1080 },
    { width: 1280, height: 720 },
    { width: 1080, height: 1080 },
  ];

  it("every composition validates and lays out cleanly on every theme", () => {
    for (const theme of themes) {
      const spec = scene(`mx_${theme}`, (ctx, r) => {
        buildCycle({ nodes: [{ label: "A" }, { label: "B" }, { label: "C" }, { label: "D" }] }, r, ctx);
      }, { theme });
      validate(spec);
      cleanLayout(spec);
      expect(resolveTheme(spec).palette).toBeTruthy();
    }
  });

  it("builders adapt to 720p and square canvases", () => {
    for (const canvas of canvases) {
      const spec = scene(`sq_${canvas.width}`, (ctx, r) => {
        const upper = rect(r.x, r.y, r.w, Math.round(r.h * 0.7));
        const lower = rect(r.x, upper.y + upper.h + 8, r.w, r.y + r.h - upper.y - upper.h - 8);
        buildRadial({ hub: { label: "H" }, satellites: [{ label: "A" }, { label: "B" }, { label: "C" }] }, upper, ctx);
        buildContinuum({ stops: [{ label: "1" }, { label: "2" }, { label: "3" }] }, lower, ctx);
      }, { canvas });
      validate(spec);
      cleanLayout(spec);
    }
  });
});

// ── browser smoke ──────────────────────────────────────────────

describe("composed specs render in the browser", () => {
  const files = readdirSync(diagramDir).filter((f) => f.endsWith(".json")).sort();

  it("all showcase specs have clean audits", async () => {
    expect(files.length).toBeGreaterThanOrEqual(12);
    for (const f of files) {
      const res = parseAndValidateSceneSpec(readFileSync(`${diagramDir}/${f}`));
      expect(res.ok, f).toBe(true);
      if (!res.ok) continue;
      const r = await renderSceneToPng(res.value);
      expect(r.audit.errors, f).toEqual([]);
      expect(r.audit.outside, f).toEqual([]);
      expect(r.audit.textOverflow, f).toEqual([]);
      expect(r.audit.collisions, f).toEqual([]);
    }
  }, 240000);

  it("composed PNG bytes are deterministic across captures", async () => {
    const res = parseAndValidateSceneSpec(
      readFileSync(`${diagramDir}/c01-cycle-4.json`),
    );
    if (!res.ok) throw new Error("invalid");
    const a = await renderSceneToPng(res.value);
    const b = await renderSceneToPng(res.value);
    expect(sha(a.png.toString("binary"))).toBeDefined();
    expect(a.png.equals(b.png)).toBe(true);
  }, 120000);
});
