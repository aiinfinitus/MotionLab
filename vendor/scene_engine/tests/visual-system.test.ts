/**
 * Phase 7A visual system — theme registry, tokens, contrast helpers,
 * icon registry, deterministic decorations, visual diagnostics.
 */

import { describe, it, expect } from "vitest";

import {
  listBuiltinThemes,
  resolveTheme,
  resolveVisualTokens,
  type ThemeTokens,
} from "../src/renderer/theme-resolver.js";
import {
  relativeLuminance,
  contrastRatio,
  passesNormalText,
  passesLargeText,
  chooseReadableTextColor,
} from "../src/visual/contrast.js";
import { BUILTIN_ICONS, builtinIcon, listBuiltinIcons } from "../src/visual/icons.js";
import { parseAndValidateSceneSpec, validateThemeSpec } from "../src/schema/validator.js";
import { resolveLayout } from "../src/renderer/layout-resolver.js";
import { buildRenderPlan } from "../src/renderer/plan-builder.js";
import { compileTimeline } from "../src/anim/compiler.js";
import type { SceneSpec } from "../src/schema/types.js";

const spec = (o: Record<string, unknown> = {}): SceneSpec => {
  const r = parseAndValidateSceneSpec(JSON.stringify({
    schema_version: 1, scene_id: "t", canvas: { width: 1920, height: 1080 },
    fps: 30, duration_sec: 5, theme: "educational_cartoon_white",
    background: { type: "solid", value: "#FFFFFF" },
    layout: { type: "title_center", slots: { title: ["t1"] } },
    elements: [{ id: "t1", type: "text", role: "title", content: "X" }],
    animations: [], assets: [], metadata: {}, ...o,
  }));
  if (!r.ok) throw new Error("spec invalid: " + JSON.stringify(r.errors[0]));
  return r.value;
};

describe("theme registry", () => {
  it("exposes the three Phase-7A themes", () => {
    expect(listBuiltinThemes().sort()).toEqual([
      "dark_tech", "educational_cartoon_white", "professional_light"]);
  });

  it("all builtin themes validate against theme-spec-v1 schema", () => {
    for (const name of listBuiltinThemes()) {
      const t = resolveTheme(spec({ theme: name }));
      expect(validateThemeSpec(t)).toEqual([]);
    }
  });

  it("resolves complete immutable tokens for every theme", () => {
    for (const name of listBuiltinThemes()) {
      const t = resolveTheme(spec({ theme: name }));
      const tk: ThemeTokens = resolveVisualTokens(t);
      for (const k of ["surfaceAlt", "mutedForeground", "primary", "secondary",
        "accent", "success", "warning", "danger", "outline", "connector", "shadow"]) {
        expect(tk.colors[k as keyof ThemeTokens["colors"]]).toMatch(/^#[0-9A-Fa-f]{6}|transparent$/);
      }
      expect(tk.strokes.hero).toBeGreaterThan(tk.strokes.normal);
      expect(tk.radii.none).toBe(0);
      expect(tk.radii.pill).toBeGreaterThanOrEqual(256);
      expect(tk.decorationDensity).toMatch(/none|low|medium/);
      tk.colors.primary = "#FF0000"; // mutating clone must not touch registry
      expect(resolveVisualTokens(resolveTheme(spec({ theme: name }))).colors.primary)
        .not.toBe("#FF0000");
    }
  });

  it("derives fallback tokens for a theme without explicit tokens", () => {
    const bare = spec();
    const t = resolveTheme(bare);
    delete (t as { tokens?: unknown }).tokens;
    const tk = resolveVisualTokens(t);
    expect(tk.colors.primary).toBe(t.palette.accent1);
    expect(tk.radii.pill).toBe(999);
  });

  it("themes differ through tokens, not code", () => {
    const edu = resolveVisualTokens(resolveTheme(spec({ theme: "educational_cartoon_white" })));
    const pro = resolveVisualTokens(resolveTheme(spec({ theme: "professional_light" })));
    const dark = resolveVisualTokens(resolveTheme(spec({ theme: "dark_tech" })));
    expect(new Set([edu.colors.primary, pro.colors.primary, dark.colors.primary]).size).toBe(3);
    expect(dark.decorationDensity).toBe("medium");
    expect(pro.decorationDensity).toBe("low");
  });
});

describe("contrast helpers", () => {
  it("luminance: black 0, white 1, ratio 21", () => {
    expect(relativeLuminance("#000000")).toBeCloseTo(0, 5);
    expect(relativeLuminance("#FFFFFF")).toBeCloseTo(1, 5);
    expect(contrastRatio("#000000", "#FFFFFF")).toBeCloseTo(21, 0);
  });

  it("pass/fail thresholds", () => {
    expect(passesNormalText("#111111", "#FFFFFF")).toBe(true);
    expect(passesNormalText("#AAAAAA", "#FFFFFF")).toBe(false);
    expect(passesLargeText("#22D3EE", "#0B1220")).toBe(true);
  });

  it("chooseReadableTextColor picks the most contrasting candidate", () => {
    expect(chooseReadableTextColor("#F2F2F2", ["#E8F0F2", "#111111", "#22D3EE"]))
      .toBe("#111111");
    expect(chooseReadableTextColor("#0B1220", ["#111111", "#E8F0F2"]))
      .toBe("#E8F0F2");
  });
});

describe("icon registry", () => {
  it("contains ≥28 original icons, uniform 24×24 viewBox", () => {
    const names = Object.keys(BUILTIN_ICONS);
    expect(names.length).toBeGreaterThanOrEqual(28);
    for (const n of names) {
      const ic = BUILTIN_ICONS[n]!;
      expect(ic.viewBox).toBe("0 0 24 24");
      expect(ic.paths.length).toBeGreaterThan(0);
      for (const d of ic.paths) expect(d).toMatch(/^M[\s\d.,MLaAcCQqZz-]+$/);
    }
  });

  it("names are unique and stable; legacy aliases resolve", () => {
    expect(builtinIcon("check")).toBeDefined();
    expect(builtinIcon("arrow")?.viewBox).toBe("0 0 24 24"); // alias
    expect(builtinIcon("nope")).toBeUndefined();
    expect(listBuiltinIcons()).toContain("brain");
    expect(listBuiltinIcons()).toContain("shield");
  });
});

describe("deterministic decorations", () => {
  const decoOf = (theme: string) => {
    const s = spec({ theme });
    return resolveLayout(s, resolveTheme(s)).decorations;
  };

  it("medium density: underline + corner dots + accent band", () => {
    const d = decoOf("educational_cartoon_white");
    expect(d.map((x) => x.kind).sort()).toEqual(
      ["accent_band", "accent_underline", "corner_dots"]);
    // second run: identical placement (determinism)
    expect(decoOf("educational_cartoon_white")).toEqual(d);
  });

  it("low density: underline only; none: nothing", () => {
    expect(decoOf("professional_light").map((d) => d.kind)).toEqual(["accent_underline"]);
    const t = { ...resolveTheme(spec()), tokens: { ...resolveVisualTokens(resolveTheme(spec())), decorationDensity: "none" as const } };
    expect(resolveLayout(spec(), t).decorations).toEqual([]);
  });

  it("decorations stay inside the canvas and use theme colors", () => {
    for (const d of decoOf("dark_tech")) {
      expect(d.box.x).toBeGreaterThanOrEqual(0);
      expect(d.box.x + d.box.w).toBeLessThanOrEqual(1920);
      expect(d.box.y + d.box.h).toBeLessThanOrEqual(1080);
    }
    const dots = decoOf("dark_tech").find((d) => d.kind === "corner_dots")!;
    expect(dots.fill).toBe("#818CF8"); // secondary of dark_tech
  });
});

describe("plan integration", () => {
  const planOf = (theme: string) => {
    const s = spec({ theme });
    return buildRenderPlan({
      spec: s, theme: resolveTheme(s),
      layout: resolveLayout(s, resolveTheme(s)),
      assets: new Map(), timeline: compileTimeline(s),
    });
  };

  it("emits decor nodes with fill + theme icon/connector tokens", () => {
    const p = planOf("educational_cartoon_white");
    expect(p.iconStroke).toBe(2.4);
    expect(p.connectorArrowScale).toBe(3);
    const decors = p.nodes.filter((n) => n.kind === "decor");
    expect(decors.length).toBe(3);
    expect(decors[0]!.z).toBeLessThan(0); // behind content
  });

  it("fixes inside-label contrast (dark theme ink on light shape)", () => {
    const s = spec({
      theme: "dark_tech",
      layout: { type: "process", slots: { steps: ["s1", "s1t"] } },
      elements: [
        { id: "s1", type: "shape", shape: "rounded_rect", fill: "#F2F2F2" },
        { id: "s1t", type: "text", role: "label", content: "Step" },
      ],
    });
    const th = resolveTheme(s);
    const p = buildRenderPlan({
      spec: s, theme: th, layout: resolveLayout(s, th),
      assets: new Map(), timeline: compileTimeline(s),
    });
    const txt = p.nodes.find((n) => n.id === "s1t");
    // s1t flows inside s1's light fill → readable dark text chosen
    expect((txt as { color: string }).color).not.toBe("#E8F0F2");
    expect(contrastRatio((txt as { color: string }).color, "#F2F2F2")).toBeGreaterThanOrEqual(3);
  });

  it("comparison/three_column groups get card chrome with accent topBar", () => {
    const s = spec({
      layout: { type: "comparison", slots: { left: ["g1"], right: ["g2"] } },
      elements: [
        { id: "g1", type: "group", slot: "left", children: ["g1t"] },
        { id: "g1t", type: "text", role: "label", content: "A" },
        { id: "g2", type: "group", slot: "right", children: ["g2t"] },
        { id: "g2t", type: "text", role: "label", content: "B" },
      ],
    });
    const th = resolveTheme(s);
    const p = buildRenderPlan({
      spec: s, theme: th, layout: resolveLayout(s, th),
      assets: new Map(), timeline: compileTimeline(s),
    });
    const g1 = p.nodes.find((n) => n.id === "g1") as { card?: { topBar?: string } };
    const g2 = p.nodes.find((n) => n.id === "g2") as { card?: { topBar?: string } };
    expect(g1.card?.topBar).toBeDefined();
    expect(g2.card?.topBar).toBeDefined();
    expect(g1.card!.topBar).not.toBe(g2.card!.topBar);
  });
});

describe("visual diagnostics", () => {
  it("flags imbalance when mass is skewed to one half", () => {
    const s = spec({
      layout: { type: "split", slots: { left: ["a"], right: ["b"] } },
      elements: [
        { id: "a", type: "shape", shape: "rect" },
        { id: "b", type: "icon", asset_id: "x", size: 24, position: { mode: "absolute", x: 1700, y: 900 } },
      ],
      assets: [{ asset_id: "x", type: "builtin_icon", ref: "check", mime: "image/svg+xml" }],
    });
    const l = resolveLayout(s, resolveTheme(s));
    expect(l.diagnostics.some((d) => d.code === "VISUAL_IMBALANCE")).toBe(true);
  });

  it("flags underutilized sparse compositions (except sparse-by-design)", () => {
    const s = spec({
      layout: { type: "three_column", slots: { left: ["a"], center: ["b"], right: ["c"] } },
      elements: [
        { id: "a", type: "icon", asset_id: "x", size: 24, position: { mode: "absolute", x: 200, y: 500 } },
        { id: "b", type: "icon", asset_id: "x", size: 24, position: { mode: "absolute", x: 900, y: 500 } },
        { id: "c", type: "icon", asset_id: "x", size: 24, position: { mode: "absolute", x: 1600, y: 500 } },
      ],
      assets: [{ asset_id: "x", type: "builtin_icon", ref: "check", mime: "image/svg+xml" }],
    });
    const l = resolveLayout(s, resolveTheme(s));
    expect(l.diagnostics.some((d) => d.code === "VISUAL_UNDERUTILIZED")).toBe(true);
    // quote layout is intentionally sparse → no flag
    const q = spec({
      layout: { type: "quote", slots: { quote: ["q"] } },
      elements: [{ id: "q", type: "text", role: "quote", content: "Short." }],
    });
    expect(resolveLayout(q, resolveTheme(q)).diagnostics
      .some((d) => d.code === "VISUAL_UNDERUTILIZED")).toBe(false);
  });
});
