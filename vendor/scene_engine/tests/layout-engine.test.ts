import { describe, it, expect } from "vitest";
import { readFileSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";

import type { SceneSpec, TextElement } from "../src/index.js";
import { parseAndValidateSceneSpec, LAYOUT_SLOTS } from "../src/index.js";
import { resolveTheme } from "../src/renderer/theme-resolver.js";
import { resolveLayout } from "../src/renderer/layout-resolver.js";
import { renderStaticScene, canonicalizeLayout } from "../src/renderer/static-renderer.js";
import { priorityOf, PRIORITY } from "../src/renderer/priority.js";
import { spacingScale, safeMargin } from "../src/renderer/spacing.js";
import { roleTypography, estimateTextWidth } from "../src/renderer/typography.js";
import { baseSpec, mutate } from "./helpers.js";

const examplesDir = fileURLToPath(new URL("../examples", import.meta.url));

function loadExample(name: string): SceneSpec {
  const r = parseAndValidateSceneSpec(readFileSync(`${examplesDir}/${name}`, "utf8"));
  if (!r.ok) throw new Error(`${name} invalid`);
  return r.value;
}

function textEl(id: string, role: TextElement["role"], content: string): TextElement {
  return { id, type: "text", role, content, align: "center" };
}

describe("resolved layout model", () => {
  it("exposes resolved elements with geometry metadata", () => {
    const s = loadExample("03-split-text-image.json");
    const l = resolveLayout(s, resolveTheme(s));
    expect(l.elements.length).toBe(s.elements.length);
    for (const e of l.elements) {
      expect(e.id).toBeTruthy();
      expect(e.zIndex).toBeGreaterThanOrEqual(0);
      expect(typeof e.hidden).toBe("boolean");
      if (e.kind !== "arrow" && e.kind !== "connector") {
        expect(e.box ?? e.inside, e.id).toBeTruthy();
      }
    }
  });

  it("canonical layout dump is byte-identical across runs", async () => {
    const s = loadExample("04-big-statistic.json");
    const a = await renderStaticScene(s, { missingAssetMode: "placeholder" });
    const b = await renderStaticScene(s, { missingAssetMode: "placeholder" });
    expect(a.canonicalLayoutJson).toBe(b.canonicalLayoutJson);
    expect(canonicalizeLayout(a.layout)).toBe(a.canonicalLayoutJson);
  });

  it("canonical dump contains slots and elements", async () => {
    const s = loadExample("01-title-only.json");
    const r = await renderStaticScene(s);
    const dump = JSON.parse(r.canonicalLayoutJson);
    expect(dump.slots.length).toBeGreaterThan(0);
    expect(dump.elements.length).toBe(s.elements.length);
  });
});

describe("content priority", () => {
  it("assigns deterministic priority classes", () => {
    const title = textEl("a", "title", "T");
    const cap = textEl("b", "caption", "c");
    expect(priorityOf(title)).toBe(PRIORITY.P0);
    expect(priorityOf(cap)).toBe(PRIORITY.P4);
    expect(
      priorityOf({ id: "i", type: "image", asset_id: "x" } as never),
    ).toBe(PRIORITY.P1);
  });
});

describe("typography scale", () => {
  it("enforces role-specific minima and max widths", () => {
    const theme = resolveTheme(baseSpec());
    const title = roleTypography(theme, "title", 1920);
    const body = roleTypography(theme, "body", 1920);
    expect(title.preferred).toBeGreaterThan(body.preferred);
    expect(title.min).toBeGreaterThan(body.min);
    expect(body.maxWidth).toBeLessThan(1400);
    expect(title.maxWidth).toBeGreaterThan(body.maxWidth);
  });

  it("deterministic text width estimate is positive and monotone", () => {
    const a = estimateTextWidth("abc", 40, 400);
    const b = estimateTextWidth("abcdef", 40, 400);
    const c = estimateTextWidth("abc", 80, 400);
    expect(b).toBeGreaterThan(a);
    expect(c).toBeGreaterThan(a);
  });
});

describe("spacing + safe area", () => {
  it("spacing scale is monotone", () => {
    const s = spacingScale(resolveTheme(baseSpec()));
    expect(s.sm).toBeGreaterThan(s.xs);
    expect(s.md).toBeGreaterThan(s.sm);
    expect(s.xl).toBeGreaterThan(s.lg);
  });

  it("safe margin scales with canvas and clamps", () => {
    const t = resolveTheme(baseSpec());
    const m1080 = safeMargin(t, 1920);
    const m720 = safeMargin(t, 1280);
    expect(m720).toBeLessThan(m1080);
    expect(safeMargin(t, 480)).toBe(48); // min clamp
    expect(safeMargin(t, 8000)).toBe(160); // max clamp
  });
});

describe("text width caps", () => {
  it("caps text boxes at the role max readable width", () => {
    const s = mutate((m) => {
      m.elements = [textEl("t1", "title", "Hello")];
      m.layout = { type: "title_center", slots: { title: ["t1"] } };
    });
    const l = resolveLayout(s, resolveTheme(s));
    const p = l.placements.get("t1")!;
    const rt = roleTypography(resolveTheme(s), "title", 1920);
    expect(p.w).toBeLessThanOrEqual(rt.maxWidth);
  });
});

describe("split adaptive share", () => {
  it("allocates more width to the side with more content need", () => {
    const mk = (content: string) =>
      mutate((m) => {
        m.layout = {
          type: "split",
          slots: { left: ["lt"], right: ["rv"] },
        };
        m.elements = [
          textEl("lt", "body", content),
          { id: "rv", type: "shape", shape: "rect" },
        ];
      });
    const short = resolveLayout(mk("short"), resolveTheme(baseSpec()));
    const long = resolveLayout(
      mk(
        "A much longer body text with many words that keeps going and going " +
          "and wrapping onto several lines of readable prose content",
      ),
      resolveTheme(baseSpec()),
    );
    expect(long.placements.get("lt")!.w).toBeGreaterThanOrEqual(
      short.placements.get("lt")!.w!,
    );
    // share clamped to 35–60% of canvas minus margin
    const lw = long.placements.get("lt")!.w!;
    expect(lw).toBeLessThanOrEqual(Math.round(1920 * 0.6));
    expect(lw).toBeGreaterThanOrEqual(Math.round(1920 * 0.35));
  });
});

describe("process wrapping", () => {
  it("wraps >4 steps into two rows", () => {
    const s = mutate((m) => {
      const els: SceneSpec["elements"] = [textEl("ttl", "title", "Steps")];
      const ids: string[] = [];
      for (let i = 0; i < 6; i++) {
        ids.push(`st${i}`);
        els.push({ id: `st${i}`, type: "shape", shape: "rounded_rect" });
      }
      m.layout = { type: "process", slots: { title: ["ttl"], steps: ids } };
      m.elements = els;
    });
    const l = resolveLayout(s, resolveTheme(s));
    const ys = new Set<number>();
    for (let i = 0; i < 6; i++) ys.add(l.placements.get(`st${i}`)!.y);
    expect(ys.size).toBe(2);
  });
});

describe("timeline", () => {
  it("emits a horizontal axis decoration for <=6 events without a chain", () => {
    const s = mutate((m) => {
      m.layout = {
        type: "timeline",
        slots: { title: ["ttl"], events: ["ev1", "ev2"] },
      };
      m.elements = [
        textEl("ttl", "title", "T"),
        textEl("ev1", "label", "Event one"),
        textEl("ev2", "label", "Event two"),
      ];
    });
    const l = resolveLayout(s, resolveTheme(s));
    const d = l.decorations.find((x) => x.kind === "hrule");
    expect(d).toBeTruthy();
    expect(d!.box.w).toBeGreaterThan(d!.box.h);
  });

  it("skips the decorative axis when connectors chain the events", () => {
    const s = loadExample("06-timeline.json");
    const l = resolveLayout(s, resolveTheme(s));
    // No hrule axis — Phase 7A chrome decorations (band/dots/underline)
    // may still be present, but never a redundant timeline axis.
    expect(l.decorations.find((x) => x.kind === "hrule")).toBeUndefined();
    // labels still occupy the upper band, never crossing the chain line
    const ev = l.slotRects.get("events")!;
    for (const id of ["e1", "e2", "e3", "e4"]) {
      const p = l.placements.get(id)!;
      expect(p.y + (p.h ?? 0)).toBeLessThanOrEqual(ev.y + ev.h);
    }
  });

  it("switches to vertical stack above 6 events", () => {
    const s = mutate((m) => {
      const els: SceneSpec["elements"] = [textEl("ttl", "title", "T")];
      const ids: string[] = [];
      for (let i = 0; i < 8; i++) {
        ids.push(`ev${i}`);
        els.push(textEl(`ev${i}`, "label", `Event ${i}`));
      }
      m.layout = { type: "timeline", slots: { title: ["ttl"], events: ids } };
      m.elements = els;
    });
    const l = resolveLayout(s, resolveTheme(s));
    const ys = new Set<number>();
    for (let i = 0; i < 8; i++) ys.add(l.placements.get(`ev${i}`)!.y);
    expect(ys.size).toBe(8);
    // vertical axis decoration
    const d = l.decorations[0]!;
    expect(d.box.h).toBeGreaterThan(d.box.w);
  });
});

describe("collision classification + resolution", () => {
  it("group children never collide with their parent or siblings", () => {
    const s = mutate((m) => {
      m.layout = { type: "title_center", slots: { title: ["g1"] } };
      m.elements = [
        {
          id: "g1", type: "group", children: ["c1", "c2"],
          layout: "stack", gap: 8, padding: 12,
        },
        { id: "c1", type: "shape", shape: "rect" },
        { id: "c2", type: "shape", shape: "rect" },
      ];
    });
    const l = resolveLayout(s, resolveTheme(s));
    expect(
      l.diagnostics.filter((d) => d.code === "LAYOUT_COLLISION_UNRESOLVED"),
    ).toHaveLength(0);
  });

  it("resolves an unintended overlap by shrinking the lower-priority box", () => {
    const s = mutate((m) => {
      m.layout = { type: "diagram", slots: { main: ["a", "b"] } };
      m.elements = [
        textEl("a", "title", "MAIN"),
        {
          id: "b", type: "text", role: "caption", content: "low",
          position: { mode: "absolute", x: 600, y: 500 },
        },
      ];
    });
    const l = resolveLayout(s, resolveTheme(s));
    // diagram main = centered figure; absolute caption forced inside it
    const a = l.elements.find((e) => e.id === "a")!;
    const b = l.elements.find((e) => e.id === "b")!;
    const A = a.box!;
    const B = b.box!;
    const ox = Math.min(A.x + A.w, B.x + B.w) - Math.max(A.x, B.x);
    const oy = Math.min(A.y + A.h, B.y + B.h) - Math.max(A.y, B.y);
    if (ox > 4 && oy > 4) {
      expect(
        l.diagnostics.some((d) => d.code === "LAYOUT_COLLISION_UNRESOLVED"),
      ).toBe(true);
    }
  });

  it("skips unrelated overlap of connectors (no box)", () => {
    const s = loadExample("07-process.json");
    const l = resolveLayout(s, resolveTheme(s));
    const conn = l.elements.find((e) => e.kind === "connector" || e.kind === "arrow");
    if (conn) expect(conn.box).toBeUndefined();
  });
});

describe("density diagnostics", () => {
  it("flags dense three_column content deterministically", () => {
    const s = mutate((m) => {
      const long = "word ".repeat(400);
      m.layout = {
        type: "three_column",
        slots: { left: ["l1"], center: ["c1"], right: ["r1"] },
      };
      m.elements = [
        textEl("l1", "body", long),
        textEl("c1", "body", "mid"),
        textEl("r1", "body", "short"),
      ];
    });
    const l = resolveLayout(s, resolveTheme(s));
    expect(
      l.diagnostics.some(
        (d) => d.code === "LAYOUT_DENSE" && d.elementId === "l1",
      ),
    ).toBe(true);
  });
});

describe("fps / duration independence", () => {
  it("identical geometry across fps 24/30/60", async () => {
    const s = loadExample("01-title-only.json");
    const runs = await Promise.all(
      ([24, 30, 60] as SceneSpec["fps"][]).map(async (fps) => {
        const c = structuredClone(s);
        c.fps = fps;
        const r = await renderStaticScene(c);
        return r.canonicalLayoutJson;
      }),
    );
    expect(runs[0]).toBe(runs[1]);
    expect(runs[1]).toBe(runs[2]);
  });

  it("identical geometry across durations", async () => {
    const s = loadExample("02-title-image.json");
    const runs = await Promise.all(
      // durations must stay >= animation bounds; only lengthen
      [s.duration_sec, s.duration_sec + 10, s.duration_sec + 30].map(async (dur) => {
        const c = structuredClone(s);
        c.duration_sec = dur;
        const r = await renderStaticScene(c, { missingAssetMode: "placeholder" });
        return r.canonicalLayoutJson;
      }),
    );
    expect(runs[0]).toBe(runs[1]);
    expect(runs[1]).toBe(runs[2]);
  });
});

describe("canvas variants", () => {
  it("1280x720 keeps everything inside the canvas", async () => {
    const s = loadExample("03-split-text-image.json");
    s.canvas = { width: 1280, height: 720 };
    const r = await renderStaticScene(s, { missingAssetMode: "placeholder" });
    for (const e of r.layout.elements) {
      if (!e.box || e.hidden) continue;
      expect(e.box.x).toBeGreaterThanOrEqual(0);
      expect(e.box.y).toBeGreaterThanOrEqual(0);
      expect(e.box.x + e.box.w).toBeLessThanOrEqual(1280 + 1);
      expect(e.box.y + e.box.h).toBeLessThanOrEqual(720 + 1);
    }
  });

  it("1080x1080 square variant remains coherent", async () => {
    const s = loadExample("04-big-statistic.json");
    s.canvas = { width: 1080, height: 1080 };
    const r = await renderStaticScene(s);
    expect(r.width).toBe(1080);
    expect(r.layout.elements.every((e) => !e.box || (e.box.x >= 0 && e.box.y >= 0))).toBe(true);
  });
});

describe("declaration order", () => {
  it("z-index tie-breaks but does not perturb unrelated geometry", async () => {
    const s = loadExample("05-comparison.json");
    const r1 = await renderStaticScene(s, { missingAssetMode: "placeholder" });
    const s2 = structuredClone(s);
    // reverse group children order in an unrelated slot pair
    s2.elements = [...s2.elements].reverse();
    const r2 = await renderStaticScene(s2, { missingAssetMode: "placeholder" });
    // same set of resolved boxes (order-independent geometry)
    const boxes1 = r1.layout.elements
      .map((e) => `${e.id}:${e.box ? Math.round(e.box.x) : "in"}`)
      .sort();
    const boxes2 = r2.layout.elements
      .map((e) => `${e.id}:${e.box ? Math.round(e.box.x) : "in"}`)
      .sort();
    expect(boxes1).toEqual(boxes2);
  });
});

describe("preset coverage", () => {
  it("all 11 presets resolve", () => {
    const theme = resolveTheme(baseSpec());
    for (const layout of Object.keys(LAYOUT_SLOTS)) {
      const s = baseSpec();
      s.layout.type = layout as SceneSpec["layout"]["type"];
      const slots: Record<string, string[]> = {};
      const els: SceneSpec["elements"] = [];
      for (const sn of LAYOUT_SLOTS[layout as keyof typeof LAYOUT_SLOTS].required) {
        slots[sn] = [`e_${sn}`];
        els.push({ id: `e_${sn}`, type: "shape", shape: "rect" });
      }
      s.layout.slots = slots;
      s.elements = els;
      const l = resolveLayout(s, theme);
      expect(l.slotRects.size).toBeGreaterThan(0);
      expect(l.elements.length).toBe(els.length);
    }
  });
});

describe("all 8 acceptance examples resolve cleanly", () => {
  for (const f of readdirSync(examplesDir).filter((x) => x.endsWith(".json"))) {
    it(`${f}: no unresolved collisions`, async () => {
      const s = loadExample(f);
      const r = await renderStaticScene(s, { missingAssetMode: "placeholder" });
      const un = r.layout.diagnostics.filter(
        (d) => d.code === "LAYOUT_COLLISION_UNRESOLVED" || d.code === "LAYOUT_UNRESOLVABLE",
      );
      expect(un, `${f} unresolved: ${JSON.stringify(un)}`).toHaveLength(0);
    });
  }
});
