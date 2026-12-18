/**
 * Phase 8B1 — draw marker visibility.
 *
 * The draw effect hides the stroked path via dashoffset; engine-owned
 * markers belonging to the same drawable must follow the tip:
 *   - SVG marker-end (arrowheads / endpoint dots): shown at draw >= 0.95
 *   - SVG marker-start: shown at draw > 0
 *   - connector "to" target that is an svg element (endpoint marker
 *     element, e.g. diagram anchor dots): shown at draw >= 0.95
 * Reverse draws swap start/end rules. Non-draw animations and static
 * scenes are untouched.
 */
import { describe, it, expect, afterAll } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { createHash } from "node:crypto";

import {
  parseAndValidateSceneSpec,
  parseNarrationTiming,
  parseNarrationSyncPlan,
  compileNarrationSync,
  renderStaticScene,
  getBrowserSession,
  closeBrowserSession,
  type SceneSpec,
} from "../src/index.js";
import type { Page } from "playwright";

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
  return { page, context };
}

async function seek(page: Page, f: number) {
  await page.evaluate(
    (n) => (window as unknown as PageWindow).__ASM_TIMELINE__!.seekFrame(n), f);
  await page.waitForFunction(
    (n) => (window as unknown as PageWindow).__ASM_FRAME_READY__ === n,
    f, { timeout: 5000 });
}

/** marker-end attribute presence on the connector's stroked path. */
async function markerEndPresent(page: Page, elId: string): Promise<boolean> {
  return page.evaluate((id) => {
    const d = document.querySelector(`[data-asm-element-id="${id}"]`);
    const svg = d?.querySelector("svg");
    if (!svg) return false;
    for (const c of Array.from(svg.children)) {
      if (c.tagName === "defs") continue;
      if (c.hasAttribute("marker-end")) return true;
    }
    return false;
  }, elId);
}

async function dashOffset(page: Page, elId: string): Promise<number | null> {
  return page.evaluate((id) => {
    const d = document.querySelector(`[data-asm-element-id="${id}"]`);
    const svg = d?.querySelector("svg");
    if (!svg) return null;
    for (const c of Array.from(svg.children)) {
      if (c.tagName === "defs") continue;
      const off = c.getAttribute("stroke-dashoffset");
      if (off !== null) return Number(off);
    }
    return null;
  }, elId);
}

async function elVisibility(page: Page, elId: string): Promise<string> {
  return page.evaluate((id) => {
    const d = document.querySelector(`[data-asm-element-id="${id}"]`);
    return d ? getComputedStyle(d as HTMLElement).visibility : "missing";
  }, elId);
}

async function shotHash(page: Page): Promise<string> {
  const png = await page.screenshot();
  return createHash("sha256").update(png).digest("hex");
}

// 07-process: k12 draw [1.2, 1.7]s → frames 36–51 @30fps
describe("draw marker: svg marker-end follows the stroke tip", () => {
  it("arrowhead hidden before/during draw, appears at completion", async () => {
    const spec = load("07-process.json");
    const { page, context } = await openScene(spec);
    try {
      await seek(page, 35); // one frame before draw
      expect(await dashOffset(page, "k12")).not.toBeNull(); // path gated
      expect(await markerEndPresent(page, "k12")).toBe(false);

      await seek(page, 43); // mid draw (~77% eased) — still hidden
      expect(await markerEndPresent(page, "k12")).toBe(false);

      await seek(page, 48); // ~98% eased — tip arrives, arrowhead appears
      expect(await markerEndPresent(page, "k12")).toBe(true);

      await seek(page, 51); // draw complete
      expect(await markerEndPresent(page, "k12")).toBe(true);

      await seek(page, 100); // stays
      expect(await markerEndPresent(page, "k12")).toBe(true);
    } finally {
      await context.close();
    }
  }, 30000);

  it("marker-start/end swap under reverse draw", async () => {
    const spec = load("07-process.json");
    const a = spec.animations.find((x) => x.target === "k12" && x.effect === "draw");
    a!.params = { ...(a!.params ?? {}), direction: "reverse" };
    const { page, context } = await openScene(spec);
    try {
      await seek(page, 35);
      expect(await markerEndPresent(page, "k12")).toBe(false);
      await seek(page, 37); // reverse: tip at the endpoint from the start
      expect(await markerEndPresent(page, "k12")).toBe(true);
      await seek(page, 51);
      expect(await markerEndPresent(page, "k12")).toBe(true);
    } finally {
      await context.close();
    }
  }, 30000);

  it("static connector keeps its marker at every frame (no draw anim)", async () => {
    const spec = load("07-process.json");
    spec.animations = spec.animations.filter((a) => a.target !== "k12");
    const { page, context } = await openScene(spec);
    try {
      await seek(page, 0);
      expect(await markerEndPresent(page, "k12")).toBe(true);
      await seek(page, 50);
      expect(await markerEndPresent(page, "k12")).toBe(true);
    } finally {
      await context.close();
    }
  }, 30000);

  it("non-draw animation on a connector does not gate the marker", async () => {
    const spec = load("07-process.json");
    const a = spec.animations.find((x) => x.target === "k12");
    a!.effect = "fade_in";
    delete a!.params;
    const { page, context } = await openScene(spec);
    try {
      await seek(page, 0);
      expect(await markerEndPresent(page, "k12")).toBe(true);
      await seek(page, 43);
      expect(await markerEndPresent(page, "k12")).toBe(true);
    } finally {
      await context.close();
    }
  }, 30000);

  it("backward seek re-hides and re-shows the marker deterministically", async () => {
    const spec = load("07-process.json");
    const { page, context } = await openScene(spec);
    try {
      const seq = [51, 30, 45, 30, 51, 0];
      const expected = [true, false, false, false, true, false];
      for (let i = 0; i < seq.length; i++) {
        await seek(page, seq[i]!);
        expect(await markerEndPresent(page, "k12")).toBe(expected[i]);
      }
    } finally {
      await context.close();
    }
  }, 30000);

  it("same frame twice: identical marker state (idempotence)", async () => {
    const spec = load("07-process.json");
    const { page, context } = await openScene(spec);
    try {
      await seek(page, 51);
      const h1 = await shotHash(page);
      await seek(page, 51);
      const h2 = await shotHash(page);
      await seek(page, 40);
      await seek(page, 51);
      const h3 = await shotHash(page);
      expect(h1).toBe(h2);
      expect(h1).toBe(h3);
    } finally {
      await context.close();
    }
  }, 30000);
});

// c08-annotated: obj_l0 draw [1.35, 2.05]s → f40–61; endpoint marker obj_mk0
describe("draw marker: endpoint marker element follows the tip", () => {
  it("diagram anchor dot hidden before the leader draw completes", async () => {
    const spec = load("visual/diagram/c08-annotated.json");
    const { page, context } = await openScene(spec);
    try {
      await seek(page, 39); // before an_obj_l0 draw
      expect(await elVisibility(page, "obj_mk0")).toBe("hidden");
      expect(await elVisibility(page, "obj_mk1")).toBe("hidden"); // future beat too

      await seek(page, 50); // mid draw (~48%)
      expect(await elVisibility(page, "obj_mk0")).toBe("hidden");

      await seek(page, 61); // draw complete → dot revealed
      expect(await elVisibility(page, "obj_mk0")).toBe("visible");

      await seek(page, 200);
      expect(await elVisibility(page, "obj_mk0")).toBe("visible"); // persists
    } finally {
      await context.close();
    }
  }, 30000);

  it("non-connector svg endpoints are not touched", async () => {
    const spec = load("visual/diagram/c08-annotated.json");
    const { page, context } = await openScene(spec);
    try {
      await seek(page, 39);
      // focal body svgs are not connector endpoints → unaffected
      expect(await elVisibility(page, "obj__body")).toBe("visible");
    } finally {
      await context.close();
    }
  }, 30000);
});

// Synced specs: narration-bound draws gate markers the same way
describe("draw marker: synced scenes", () => {
  it("process sync: connector arrowheads hidden until each beat's draw completes", async () => {
    const spec = load("07-process.json");
    const tim = parseNarrationTiming(
      readFileSync(`${examplesDir}/narration/narration-07-process.json`, "utf8"));
    const pl = parseNarrationSyncPlan(
      readFileSync(`${examplesDir}/sync/sync-process.json`, "utf8"));
    if (!tim.ok || !pl.ok) throw new Error("invalid narration inputs");
    const sync = compileNarrationSync(spec, tim.value, pl.value);
    const { page, context } = await openScene(sync.scene);
    try {
      // beat-002 k12 draw [2200,3000] → f66–90
      await seek(page, 65);
      expect(await markerEndPresent(page, "k12")).toBe(false);
      expect(await markerEndPresent(page, "k23")).toBe(false);
      await seek(page, 80); // mid draw — still hidden
      expect(await markerEndPresent(page, "k12")).toBe(false);
      await seek(page, 90); // beat-002 draw complete
      expect(await markerEndPresent(page, "k12")).toBe(true);
      expect(await markerEndPresent(page, "k23")).toBe(false);
      await seek(page, 224); // end — both shown
      expect(await markerEndPresent(page, "k12")).toBe(true);
      expect(await markerEndPresent(page, "k23")).toBe(true);
    } finally {
      await context.close();
    }
  }, 30000);

  it("diagram sync: anchor dot revealed when its leader draw completes", async () => {
    const spec = load("visual/diagram/c08-annotated.json");
    const tim = parseNarrationTiming(
      readFileSync(`${examplesDir}/narration/narration-c08-annotated.json`, "utf8"));
    const pl = parseNarrationSyncPlan(
      readFileSync(`${examplesDir}/sync/sync-diagram.json`, "utf8"));
    if (!tim.ok || !pl.ok) throw new Error("invalid narration inputs");
    const sync = compileNarrationSync(spec, tim.value, pl.value);
    const { page, context } = await openScene(sync.scene);
    try {
      // obj_l1 draw [5000,7200] → f150–216; mk1 dot at endpoint
      await seek(page, 40);
      expect(await elVisibility(page, "obj_mk1")).toBe("hidden");
      expect(await elVisibility(page, "obj_mk4")).toBe("hidden");
      await seek(page, 200); // mid draw
      expect(await elVisibility(page, "obj_mk1")).toBe("hidden");
      await seek(page, 216);
      expect(await elVisibility(page, "obj_mk1")).toBe("visible");
      expect(await elVisibility(page, "obj_mk4")).toBe("hidden"); // beat-006 not reached
      await seek(page, 431);
      expect(await elVisibility(page, "obj_mk4")).toBe("visible");
    } finally {
      await context.close();
    }
  }, 30000);

  it("word-level sync: draw arrowhead appears at end of word window", async () => {
    const spec = load("visual/word-sync-demo.json");
    const tim = parseNarrationTiming(
      readFileSync(`${examplesDir}/narration/narration-words-demo.json`, "utf8"));
    const pl = parseNarrationSyncPlan(
      readFileSync(`${examplesDir}/sync/sync-word-level.json`, "utf8"));
    if (!tim.ok || !pl.ok) throw new Error("invalid narration inputs");
    const sync = compileNarrationSync(spec, tim.value, pl.value);
    const { page, context } = await openScene(sync.scene);
    try {
      // flow draw word_span [1100,1900] → f33–57
      await seek(page, 32);
      expect(await markerEndPresent(page, "flow")).toBe(false);
      await seek(page, 45); // mid word "bombeia"
      expect(await markerEndPresent(page, "flow")).toBe(false);
      await seek(page, 57);
      expect(await markerEndPresent(page, "flow")).toBe(true);
    } finally {
      await context.close();
    }
  }, 30000);
});
