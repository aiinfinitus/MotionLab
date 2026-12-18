/**
 * High-level preview pipeline: SceneSpec (or JSON file) → PNG on disk.
 * Development/preview tooling — the browser is orchestrated via Playwright.
 */

import { readFile, writeFile, mkdir } from "node:fs/promises";
import path from "node:path";

import type { SceneSpec } from "../schema/types.js";
import { parseAndValidateSceneSpec } from "../schema/validator.js";
import {
  renderStaticScene,
  type StaticRenderOptions,
} from "../renderer/static-renderer.js";
import {
  captureSceneHtml,
  type RenderAudit,
} from "../browser/render-page.js";
import { RenderError } from "../renderer/errors.js";

export interface RenderPngOptions extends StaticRenderOptions {
  timeoutMs?: number;
  onRequest?: (url: string) => void;
}

export interface RenderPngResult {
  png: Buffer;
  width: number;
  height: number;
  sceneId: string;
  audit: RenderAudit;
  browser: string;
}

export async function renderSceneToPng(
  input: SceneSpec | unknown,
  options: RenderPngOptions = {},
): Promise<RenderPngResult> {
  const scene = await renderStaticScene(input, options);
  const { png, audit, browser } = await captureSceneHtml(scene.html, {
    width: scene.width,
    height: scene.height,
    timeoutMs: options.timeoutMs ?? 15000,
    ...(options.onRequest ? { onRequest: options.onRequest } : {}),
  });
  if (audit.errors.length > 0) {
    throw new RenderError(
      "RENDER_BROWSER_FAILED",
      scene.sceneId,
      `Render audit errors: ${audit.errors.join("; ")}`,
    );
  }
  return {
    png,
    width: scene.width,
    height: scene.height,
    sceneId: scene.sceneId,
    audit,
    browser,
  };
}

/**
 * Phase 3: render the exact visual state at integer frame `frame`.
 * Loads the scene, seeks the deterministic timeline, waits for the
 * frame-ready signal, screenshots — no sleeps, no clock.
 */
export async function renderSceneAtFrame(
  input: SceneSpec | unknown,
  frame: number,
  options: RenderPngOptions = {},
): Promise<RenderPngResult> {
  const scene = await renderStaticScene(input, options);
  const { png, audit, browser } = await captureSceneHtml(scene.html, {
    width: scene.width,
    height: scene.height,
    timeoutMs: options.timeoutMs ?? 15000,
    ...(options.onRequest ? { onRequest: options.onRequest } : {}),
    afterReady: async (page) => {
      await page.evaluate((f) => {
        const tl = (
          window as unknown as {
            __ASM_TIMELINE__?: { seekFrame(n: number): number };
          }
        ).__ASM_TIMELINE__;
        if (!tl) throw new Error("timeline API unavailable");
        tl.seekFrame(f);
      }, frame);
    },
  });
  if (audit.errors.length > 0) {
    throw new RenderError(
      "RENDER_BROWSER_FAILED",
      scene.sceneId,
      `Render audit errors: ${audit.errors.join("; ")}`,
    );
  }
  return {
    png,
    width: scene.width,
    height: scene.height,
    sceneId: scene.sceneId,
    audit,
    browser,
  };
}

/** Seconds → canonical frame → PNG. */
export async function renderSceneAtTime(
  input: SceneSpec | unknown,
  seconds: number,
  options: RenderPngOptions = {},
): Promise<RenderPngResult> {
  const scene = await renderStaticScene(input, options);
  const { png, audit, browser } = await captureSceneHtml(scene.html, {
    width: scene.width,
    height: scene.height,
    timeoutMs: options.timeoutMs ?? 15000,
    ...(options.onRequest ? { onRequest: options.onRequest } : {}),
    afterReady: async (page) => {
      await page.evaluate((s) => {
        const tl = (
          window as unknown as {
            __ASM_TIMELINE__?: { seekTime(sec: number): number };
          }
        ).__ASM_TIMELINE__;
        if (!tl) throw new Error("timeline API unavailable");
        tl.seekTime(s);
      }, seconds);
    },
  });
  if (audit.errors.length > 0) {
    throw new RenderError(
      "RENDER_BROWSER_FAILED",
      scene.sceneId,
      `Render audit errors: ${audit.errors.join("; ")}`,
    );
  }
  return {
    png,
    width: scene.width,
    height: scene.height,
    sceneId: scene.sceneId,
    audit,
    browser,
  };
}

/** Read a spec file, render it, write the PNG. Returns render metadata. */
export async function renderSpecFileToPng(
  specPath: string,
  outPath: string,
  options: RenderPngOptions = {},
): Promise<RenderPngResult> {
  const raw = await readFile(specPath);
  const res = parseAndValidateSceneSpec(raw);
  if (!res.ok) {
    const first = res.errors[0];
    throw new RenderError(
      "RENDER_VALIDATION_FAILED",
      first?.path ?? "$",
      `Invalid spec: ${first?.code} at ${first?.path}`,
    );
  }
  const result = await renderSceneToPng(res.value, options);
  await mkdir(path.dirname(outPath), { recursive: true });
  await writeFile(outPath, result.png);
  return result;
}
