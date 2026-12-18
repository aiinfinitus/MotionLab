import { describe, it, expect, afterAll } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import type { SceneSpec } from "../src/index.js";
import { parseAndValidateSceneSpec } from "../src/index.js";
import { renderStaticScene } from "../src/renderer/static-renderer.js";
import {
  getBrowserSession,
  closeBrowserSession,
} from "../src/browser/render-page.js";
import { mutate } from "./helpers.js";

const examplesDir = fileURLToPath(new URL("../examples", import.meta.url));
function load(name: string): SceneSpec {
  const r = parseAndValidateSceneSpec(readFileSync(`${examplesDir}/${name}`, "utf8"));
  if (!r.ok) throw new Error(`${name} invalid`);
  return r.value;
}

afterAll(async () => {
  await closeBrowserSession();
}, 30000);

type PageWindow = {
  __ASM_TIMELINE__?: { seekFrame(n: number): number };
  __ASM_RENDER_READY__?: boolean;
  __ASM_FRAME_READY__?: number;
};

async function openScene(spec: SceneSpec) {
  const scene = await renderStaticScene(spec, { missingAssetMode: "placeholder" });
  const session = await getBrowserSession();
  const context = await session.browser.newContext({
    viewport: { width: scene.width, height: scene.height },
    deviceScaleFactor: 1,
  });
  const page = await context.newPage();
  await page.route("**/*", (route) => {
    const u = route.request().url();
    if (u.startsWith("data:") || u.startsWith("blob:") || u.startsWith("about:")) {
      void route.continue();
    } else {
      void route.abort();
    }
  });
  await page.setContent(scene.html, { waitUntil: "load" });
  await page.waitForFunction(
    () => (window as unknown as PageWindow).__ASM_RENDER_READY__ === true,
    undefined,
    { timeout: 15000 },
  );
  return { page, context, scene };
}

async function seek(page: import("playwright").Page, f: number) {
  await page.evaluate(
    (n) => (window as unknown as PageWindow).__ASM_TIMELINE__!.seekFrame(n),
    f,
  );
  await page.waitForFunction(
    (n) => (window as unknown as PageWindow).__ASM_FRAME_READY__ === n,
    f,
    { timeout: 5000 },
  );
}

/** data-asm-element-id of the node's DOM parent, or ROOT/#asm-scene-root. */
async function parentId(page: import("playwright").Page, id: string) {
  return page.evaluate((i) => {
    const d = document.querySelector(`[data-asm-element-id="${i}"]`);
    const p = d?.parentElement;
    if (!p) return "DETACHED";
    return p.getAttribute("data-asm-element-id") ?? p.id ?? "UNKNOWN";
  }, id);
}

async function rectLeft(page: import("playwright").Page, id: string) {
  return page.evaluate((i) => {
    const d = document.querySelector(`[data-asm-element-id="${i}"]`)!;
    return d.getBoundingClientRect().left;
  }, id);
}

describe("phase-3b regression: nested render hierarchy", () => {
  it("group children remain descendants of their group node", async () => {
    const s = mutate((m) => {
      m.elements = [
        { id: "g1", type: "group", children: ["c1", "c2"], layout: "stack", gap: 8, padding: 16 },
        { id: "c1", type: "text", role: "subtitle", content: "Child one" },
        { id: "c2", type: "shape", shape: "rect", fill: "#2266FF" },
      ];
      m.layout = { type: "title_center", slots: { title: ["g1"] } };
      m.animations = [];
    });
    const { page, context } = await openScene(s);
    try {
      expect(await parentId(page, "c1")).toBe("g1");
      expect(await parentId(page, "c2")).toBe("g1");
      expect(await parentId(page, "g1")).toBe("asm-scene-root");
    } finally {
      await context.close();
    }
  }, 30000);

  it("inside labels remain descendants of their container", async () => {
    const s = load("07-process.json"); // s1t/s2t/s3t inside s1/s2/s3
    const { page, context } = await openScene(s);
    try {
      expect(await parentId(page, "s1t")).toBe("s1");
      expect(await parentId(page, "s2t")).toBe("s2");
      expect(await parentId(page, "s3t")).toBe("s3");
    } finally {
      await context.close();
    }
  }, 30000);

  it("group animation transform propagates to child rects", async () => {
    const s = mutate((m) => {
      m.elements = [
        { id: "g1", type: "group", children: ["c1"], layout: "stack", padding: 16 },
        { id: "c1", type: "text", role: "subtitle", content: "Rides with group" },
      ];
      m.layout = { type: "title_center", slots: { title: ["g1"] } };
      m.animations = [
        { id: "a1", target: "g1", effect: "slide_right", start_sec: 0, duration_sec: 1 },
      ];
    });
    const { page, context } = await openScene(s);
    try {
      await seek(page, 0);
      const before = await rectLeft(page, "c1");
      await seek(page, 15); // mid slide
      const mid = await rectLeft(page, "c1");
      await seek(page, 30); // after end
      const after = await rectLeft(page, "c1");
      // child must move purely via inherited group transform
      expect(mid).not.toBe(before);
      expect(after).not.toBe(mid);
      // the child itself carries no animation — no own transform expected
      const ownTf = await page.evaluate(() => {
        const d = document.querySelector('[data-asm-element-id="c1"]')!;
        return getComputedStyle(d as HTMLElement).transform;
      });
      expect(ownTf === "none" || ownTf.includes("1, 0, 0, 1, 0, 0")).toBe(true);
    } finally {
      await context.close();
    }
  }, 30000);

  it("nested groups: root > A > B > C, no flattening", async () => {
    const s = mutate((m) => {
      m.elements = [
        { id: "ga", type: "group", children: ["gb"], layout: "stack", padding: 16 },
        { id: "gb", type: "group", children: ["gc"], layout: "stack", padding: 8 },
        { id: "gc", type: "text", role: "body", content: "deep" },
      ];
      m.layout = { type: "title_center", slots: { title: ["ga"] } };
      m.animations = [];
    });
    const { page, context } = await openScene(s);
    try {
      expect(await parentId(page, "gb")).toBe("ga");
      expect(await parentId(page, "gc")).toBe("gb");
      expect(await parentId(page, "ga")).toBe("asm-scene-root");
      const count = await page.evaluate(
        () => document.querySelectorAll('[data-asm-element-id="gc"]').length,
      );
      expect(count).toBe(1);
    } finally {
      await context.close();
    }
  }, 30000);

  it("z-order reorders siblings inside a parent, never escapes it", async () => {
    const s = mutate((m) => {
      m.elements = [
        { id: "g1", type: "group", children: ["lo", "hi"], layout: "stack", gap: 4, padding: 8 },
        { id: "hi", type: "shape", shape: "rect", fill: "#FF0000", z_index: 10 },
        { id: "lo", type: "shape", shape: "rect", fill: "#00FF00", z_index: 0 },
      ];
      m.layout = { type: "title_center", slots: { title: ["g1"] } };
      m.animations = [];
    });
    const { page, context } = await openScene(s);
    try {
      expect(await parentId(page, "hi")).toBe("g1");
      expect(await parentId(page, "lo")).toBe("g1");
      // within g1, lo (z=0) precedes hi (z=10)
      const order = await page.evaluate(() => {
        const g = document.querySelector('[data-asm-element-id="g1"]')!;
        return [...g.children].map((c) => c.getAttribute("data-asm-element-id"));
      });
      expect(order).toEqual(["lo", "hi"]);
    } finally {
      await context.close();
    }
  }, 30000);

  it("same-z siblings keep declaration order (stable tie-break)", async () => {
    const s = mutate((m) => {
      m.elements = [
        { id: "a_first", type: "shape", shape: "rect", fill: "#111111" },
        { id: "b_second", type: "shape", shape: "rect", fill: "#222222" },
        { id: "c_third", type: "shape", shape: "rect", fill: "#333333" },
      ];
      m.layout = { type: "title_center", slots: { title: ["a_first", "b_second", "c_third"] } };
      m.animations = [];
    });
    const { page, context } = await openScene(s);
    try {
      const order = await page.evaluate(() => {
        const root = document.getElementById("asm-scene-root")!;
        return [...root.children]
          .map((c) => c.getAttribute("data-asm-element-id"))
          .filter((i) => i && i.endsWith("_") === false && ["a_first", "b_second", "c_third"].includes(i));
      });
      expect(order).toEqual(["a_first", "b_second", "c_third"]);
    } finally {
      await context.close();
    }
  }, 30000);

  it("05-comparison: group children owned by their group, not root", async () => {
    const s = load("05-comparison.json");
    const { page, context } = await openScene(s);
    try {
      expect(await parentId(page, "hl")).toBe("gl");
      expect(await parentId(page, "bl")).toBe("gl");
      expect(await parentId(page, "hr")).toBe("gr");
      expect(await parentId(page, "br")).toBe("gr");
      // headings inside their columns, not at root corner
      const hlLeft = await rectLeft(page, "hl");
      const hrLeft = await rectLeft(page, "hr");
      expect(hrLeft).toBeGreaterThan(hlLeft);
      expect(hlLeft).toBeGreaterThan(100); // not flattened to (32,32)
    } finally {
      await context.close();
    }
  }, 30000);

  it("07-process: step labels render inside their cards", async () => {
    const s = load("07-process.json");
    const { page, context } = await openScene(s);
    try {
      const inside = await page.evaluate(() => {
        const out: Record<string, boolean> = {};
        for (const [label, card] of [["s1t", "s1"], ["s2t", "s2"], ["s3t", "s3"]] as const) {
          const l = document.querySelector(`[data-asm-element-id="${label}"]`)!;
          const c = document.querySelector(`[data-asm-element-id="${card}"]`)!;
          const lr = l.getBoundingClientRect();
          const cr = c.getBoundingClientRect();
          out[label] =
            lr.left >= cr.left - 1 && lr.top >= cr.top - 1 &&
            lr.right <= cr.right + 1 && lr.bottom <= cr.bottom + 1;
        }
        return out;
      });
      expect(inside).toEqual({ s1t: true, s2t: true, s3t: true });
    } finally {
      await context.close();
    }
  }, 30000);

  it("connectors resolve nested targets with finite geometry", async () => {
    const s = load("07-process.json"); // connectors c1/c2 between steps
    const { page, context } = await openScene(s);
    try {
      const ds = await page.evaluate(() => {
        const out: string[] = [];
        for (const id of ["k12", "k23"]) {
          const d = document.querySelector(`[data-asm-element-id="${id}"]`);
          const p = d?.querySelector("path");
          out.push(p?.getAttribute("d") ?? "");
        }
        return out;
      });
      for (const d of ds) {
        expect(d.length).toBeGreaterThan(0);
        expect(d).not.toContain("NaN");
      }
    } finally {
      await context.close();
    }
  }, 30000);
});
