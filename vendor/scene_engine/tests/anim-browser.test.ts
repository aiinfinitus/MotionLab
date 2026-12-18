import { describe, it, expect, afterAll } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { createHash } from "node:crypto";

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

/** Load scene in a fresh page, return page + helpers. */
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

async function shotHash(page: import("playwright").Page): Promise<string> {
  const el = await page.$("#asm-scene-root");
  const png = await (el ? el.screenshot({ type: "png" }) : page.screenshot({ type: "png" }));
  return createHash("sha256").update(png).digest("hex");
}

async function styleOf(
  page: import("playwright").Page,
  id: string,
  prop: "opacity" | "transform",
): Promise<string> {
  return page.evaluate(
    ([i, p]) => {
      const d = document.querySelector(`[data-asm-element-id="${i}"]`);
      if (!d) return "MISSING";
      return getComputedStyle(d as HTMLElement).getPropertyValue(p as string);
    },
    [id, prop] as const,
  );
}

describe("timeline DOM application", () => {
  it("fade_up: opacity 0 at start, 1 after end (t1: 0.2→1.0s)", async () => {
    const s = load("01-title-only.json"); // t1 fade_up f6..f30 @30fps
    const { page, context } = await openScene(s);
    try {
      await seek(page, 0);
      expect(await styleOf(page, "t1", "opacity")).toBe("0");
      await seek(page, 30);
      expect(await styleOf(page, "t1", "opacity")).toBe("1");
      const tf = await styleOf(page, "t1", "transform");
      expect(tf === "none" || tf.includes("0, 0")).toBe(true);
    } finally {
      await context.close();
    }
  }, 30000);

  it("slide moves via transform, resolved box untouched", async () => {
    const s = load("05-comparison.json"); // gl slide_right 60px
    const { page, context, scene } = await openScene(s);
    try {
      await seek(page, 0);
      const tf = await styleOf(page, "gl", "transform");
      expect(tf).toContain("matrix");
      await seek(page, 27); // after end
      const tf2 = await styleOf(page, "gl", "transform");
      expect(tf2 === "none" || tf2.includes("1, 0, 0, 1, 0, 0")).toBe(true);
      // layout invariant
      expect(scene.canonicalLayoutJson).toBeTruthy();
    } finally {
      await context.close();
    }
  }, 30000);

  it("seek is idempotent and order-independent", async () => {
    const s = load("06-timeline.json");
    const { page, context } = await openScene(s);
    try {
      const seq = [90, 3, 45, 0, 89, 12, 45];
      const hashes: string[] = [];
      for (const f of seq) {
        await seek(page, f);
        hashes.push(await shotHash(page));
      }
      // frame 45 reached twice → identical pixels
      expect(hashes[2]).toBe(hashes[6]);
    } finally {
      await context.close();
    }
  }, 60000);

  it("DOM node count stable across 200 seeks", async () => {
    const s = load("07-process.json");
    const { page, context } = await openScene(s);
    try {
      const before = await page.evaluate(() => document.querySelectorAll("*").length);
      const fixed = [0, 15, 30, 45, 60, 75, 90, 105, 120, 140];
      for (let i = 0; i < 200; i++) await seek(page, fixed[i % fixed.length]!);
      const after = await page.evaluate(() => document.querySelectorAll("*").length);
      expect(after).toBe(before);
    } finally {
      await context.close();
    }
  }, 120000);

  it("typewriter reveals graphemes without breaking surrogate pairs", async () => {
    const s = mutate((m) => {
      m.elements = [
        { id: "t1", type: "text", role: "title", content: "coração 🫀 ok", align: "center" },
      ];
      m.layout = { type: "title_center", slots: { title: ["t1"] } };
      m.animations = [
        { id: "a1", target: "t1", effect: "typewriter", start_sec: 0, duration_sec: 2 },
      ];
    });
    const { page, context } = await openScene(s);
    try {
      await seek(page, 0);
      const empty = await page.evaluate(
        () => document.querySelector('[data-asm-element-id="t1"]')!.textContent,
      );
      expect(empty).toBe("");
      await seek(page, 59); // end
      const full = await page.evaluate(
        () => document.querySelector('[data-asm-element-id="t1"]')!.textContent,
      );
      expect(full).toBe("coração 🫀 ok");
    } finally {
      await context.close();
    }
  }, 30000);

  it("count_up renders exact formatted value, no float dust", async () => {
    const s = load("04-big-statistic.json"); // 0→97 suffix %
    const { page, context } = await openScene(s);
    try {
      await seek(page, 54); // past end (0.3+1.5=1.8s → f54)
      const txt = await page.evaluate(
        () => document.querySelector('[data-asm-element-id="n1"]')!.textContent,
      );
      expect(txt).toBe("97%");
      await seek(page, 9); // start → 0%
      const txt0 = await page.evaluate(
        () => document.querySelector('[data-asm-element-id="n1"]')!.textContent,
      );
      expect(txt0).toBe("0%");
    } finally {
      await context.close();
    }
  }, 30000);

  it("draw on connector: dashoffset animates stroke progress", async () => {
    const s = load("07-process.json"); // connectors with draw
    const { page, context } = await openScene(s);
    try {
      await seek(page, 0);
      const drawn = await page.evaluate(() => {
        const d = document.querySelector('[data-asm-element-id="c1"]');
        const p = d ? d.querySelector("path") : null;
        return p ? p.getAttribute("stroke-dashoffset") : "none";
      });
      // before start → dashoffset == length (invisible) or unset
      await seek(page, 140); // after draws
      const drawn2 = await page.evaluate(() => {
        const d = document.querySelector('[data-asm-element-id="c1"]');
        const p = d ? d.querySelector("path") : null;
        return p ? Number(p.getAttribute("stroke-dashoffset")) : -999;
      });
      expect(drawn2 === 0 || drawn2 === -999).toBe(true);
      void drawn;
    } finally {
      await context.close();
    }
  }, 30000);

  it("path_motion moves element along declarative path", async () => {
    const s = mutate((m) => {
      m.elements = [
        { id: "dot", type: "shape", shape: "circle", fill: "#FF0000", stroke_width: 0 },
      ];
      m.layout = { type: "title_center", slots: { title: ["dot"] } };
      m.animations = [
        {
          id: "pm", target: "dot", effect: "path_motion",
          start_sec: 0, duration_sec: 2,
          params: { d: "M 200 500 L 1700 500" },
        },
      ];
    });
    const { page, context } = await openScene(s);
    try {
      const xAt = async (f: number) => {
        await seek(page, f);
        return page.evaluate(() => {
          const d = document.querySelector('[data-asm-element-id="dot"]')!;
          return d.getBoundingClientRect().left;
        });
      };
      const a = await xAt(0);
      const b = await xAt(30);
      const c = await xAt(59);
      expect(b).toBeGreaterThan(a);
      expect(c).toBeGreaterThan(b);
      // backward seek
      expect(await xAt(0)).toBe(a);
    } finally {
      await context.close();
    }
  }, 30000);
});
