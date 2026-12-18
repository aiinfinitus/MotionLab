/**
 * Phase 8B browser gate: synchronized scenes render correctly in the
 * real Chromium timeline — visual progression follows narration beats.
 * Light-weight: one open + a few seeks per demo scene.
 */
import { describe, it, expect, afterAll } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import type { Page } from "playwright";

import {
  parseAndValidateSceneSpec,
  parseNarrationTiming,
  parseNarrationSyncPlan,
  compileNarrationSync,
  compileTimeline,
  renderStaticScene,
  getBrowserSession,
  closeBrowserSession,
  type SceneSpec,
  type NarrationSyncResult,
} from "../src/index.js";

const examplesDir = fileURLToPath(new URL("../examples", import.meta.url));

afterAll(async () => {
  await closeBrowserSession();
}, 30000);

type PageWindow = {
  __ASM_TIMELINE__?: { seekFrame(n: number): number };
  __ASM_RENDER_READY__?: boolean;
  __ASM_FRAME_READY__?: number;
};

interface Trio { name: string; specPath: string; timingPath: string; planPath: string }

const TRIOS: Trio[] = [
  {
    name: "process",
    specPath: "07-process.json",
    timingPath: "narration/narration-07-process.json",
    planPath: "sync/sync-process.json",
  },
  {
    name: "diagram",
    specPath: "visual/diagram/c08-annotated.json",
    timingPath: "narration/narration-c08-annotated.json",
    planPath: "sync/sync-diagram.json",
  },
  {
    name: "cycle",
    specPath: "visual/diagram/c01-cycle-4.json",
    timingPath: "narration/narration-c01-cycle.json",
    planPath: "sync/sync-cycle.json",
  },
];

function loadTrio(t: Trio): { spec: SceneSpec; sync: NarrationSyncResult } {
  const spec = parseAndValidateSceneSpec(
    readFileSync(`${examplesDir}/${t.specPath}`, "utf8"));
  const tim = parseNarrationTiming(
    readFileSync(`${examplesDir}/${t.timingPath}`, "utf8"));
  const pl = parseNarrationSyncPlan(
    readFileSync(`${examplesDir}/${t.planPath}`, "utf8"));
  if (!spec.ok) throw new Error(`invalid spec ${t.specPath}`);
  if (!tim.ok) throw new Error(`invalid timing ${t.timingPath}`);
  if (!pl.ok) throw new Error(`invalid plan ${t.planPath}`);
  return { spec: spec.value, sync: compileNarrationSync(spec.value, tim.value, pl.value) };
}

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

/**
 * Cross-channel visibility probe. An element counts as hidden when ANY
 * channel puts it in its "from" invisible state: opacity 0 (fade_*),
 * scale 0 matrix (scale_in scale_from:0), full clip (reveal), or a fully
 * offset stroke (draw). Elements/ids absent from the DOM count as hidden.
 */
async function hiddenOf(page: Page, id: string): Promise<boolean> {
  return page.evaluate((i) => {
    const d = document.querySelector(`[data-asm-element-id="${i}"]`);
    if (!d) return true;
    const cs = getComputedStyle(d as HTMLElement);
    if (cs.opacity === "0") return true;
    const m = /^matrix\(\s*([^)]*)\)$/.exec(cs.transform);
    if (m) {
      const v = m[1]!.split(",").map((x) => Number(x.trim()));
      if (Math.abs(v[0]!) < 0.01 && Math.abs(v[3]!) < 0.01) return true;
    }
    if (cs.clipPath.startsWith("inset(100%")) return true;
    const svg = d.querySelector("svg");
    if (svg) {
      for (const c of Array.from(svg.children)) {
        if (c.tagName === "defs") continue;
        if (!c.hasAttribute("stroke-dasharray") ||
            !c.hasAttribute("stroke-dashoffset")) continue;
        const da = Number(c.getAttribute("stroke-dasharray"));
        const off = Number(c.getAttribute("stroke-dashoffset"));
        if (Number.isFinite(da) && Number.isFinite(off) &&
            Math.abs(off) >= da * 0.99) {
          return true;
        }
      }
    }
    return false;
  }, id);
}

async function shownOf(page: Page, id: string): Promise<boolean> {
  return !(await hiddenOf(page, id));
}

describe("phase-8b narration-sync browser renders", () => {
  it("process: cards/connectors progress per narration beat", async () => {
    const { spec, sync } = loadTrio(TRIOS[0]!);
    const tl = compileTimeline(sync.scene);
    const { page, context } = await openScene(sync.scene);
    try {
      // beat-001 [0,2200ms]: s1 card + s1t label only
      await seek(page, Math.round(0.05 * 30));
      expect(await hiddenOf(page, "s2")).toBe(true);
      expect(await hiddenOf(page, "s3")).toBe(true);
      // mid beat-002 [2200,4600]: k12 drawing, s2 appearing; s3 still hidden
      await seek(page, Math.round(3.5 * 30));
      expect(await shownOf(page, "s1")).toBe(true);
      expect(await hiddenOf(page, "s3")).toBe(true);
      // late beat-003 [4600,7100]: everything visible
      await seek(page, tl.totalFrames - 1);
      expect(await shownOf(page, "s1")).toBe(true);
      expect(await shownOf(page, "s2")).toBe(true);
      expect(await shownOf(page, "s3")).toBe(true);
      void spec;
    } finally {
      await context.close();
    }
  }, 60000);

  it("diagram: callouts do not appear before their beat", async () => {
    const { sync } = loadTrio(TRIOS[1]!);
    const tl = compileTimeline(sync.scene);
    const { page, context } = await openScene(sync.scene);
    try {
      // frame 40 (≈1.3s): focal visible, but callout c1 (beat-003 @5000ms) hidden
      await seek(page, 40);
      expect(await shownOf(page, "obj__focal")).toBe(true);
      expect(await hiddenOf(page, "obj_c1")).toBe(true);
      expect(await hiddenOf(page, "obj_l1")).toBe(true);
      // frame 210 (≈7s, inside beat-003 outro): c1 label visible
      await seek(page, 210);
      expect(await shownOf(page, "obj_c1")).toBe(true);
      await seek(page, tl.totalFrames - 1);
      expect(await shownOf(page, "obj_c4")).toBe(true);
    } finally {
      await context.close();
    }
  }, 60000);

  it("cycle: nodes appear progressively in narration order", async () => {
    const { sync } = loadTrio(TRIOS[2]!);
    const tl = compileTimeline(sync.scene);
    const { page, context } = await openScene(sync.scene);
    try {
      await seek(page, 40); // beat-001: flow drawing, no nodes yet
      expect(await hiddenOf(page, "cyc_n0")).toBe(true);
      expect(await hiddenOf(page, "cyc_n3")).toBe(true);
      await seek(page, 100); // beat-002: n0 visible, n1+ not yet
      expect(await shownOf(page, "cyc_n0")).toBe(true);
      expect(await hiddenOf(page, "cyc_n1")).toBe(true);
      await seek(page, 250); // beat-004: n0..n2 visible, n3 not yet
      expect(await shownOf(page, "cyc_n2")).toBe(true);
      expect(await hiddenOf(page, "cyc_n3")).toBe(true);
      await seek(page, tl.totalFrames - 1);
      expect(await shownOf(page, "cyc_n3")).toBe(true);
    } finally {
      await context.close();
    }
  }, 60000);
});
