/**
 * Browser capture tests — require Playwright Chromium (dev dependency).
 * These prove the full pipeline: validated spec → DOM → deterministic PNG.
 */

import { describe, it, expect, afterAll } from "vitest";
import { createHash } from "node:crypto";
import { readFileSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { parseAndValidateSceneSpec } from "../src/index.js";
import { renderStaticScene } from "../src/renderer/static-renderer.js";
import { renderSceneToPng } from "../src/preview/static-preview.js";
import {
  captureSceneHtml,
  closeBrowserSession,
} from "../src/browser/render-page.js";
import { baseSpec } from "./helpers.js";

const examplesDir = fileURLToPath(new URL("../examples", import.meta.url));

const pngSize = (png: Buffer): { w: number; h: number } => ({
  w: png.readUInt32BE(16),
  h: png.readUInt32BE(20),
});
const sha = (b: Buffer): string => createHash("sha256").update(b).digest("hex");

afterAll(async () => {
  await closeBrowserSession();
}, 30000); // Chromium shutdown can exceed the 10s default on slow machines

describe("static capture", () => {
  it("renders example 01 to a 1920x1080 PNG with clean audit", async () => {
    const res = parseAndValidateSceneSpec(
      readFileSync(`${examplesDir}/01-title-only.json`),
    );
    expect(res.ok).toBe(true);
    if (!res.ok) return;
    const r = await renderSceneToPng(res.value);
    expect(pngSize(r.png)).toEqual({ w: 1920, h: 1080 });
    expect(r.png.length).toBeGreaterThan(5000);
    expect(r.audit.outside).toEqual([]);
    expect(r.audit.textOverflow).toEqual([]);
    expect(r.audit.errors).toEqual([]);
  }, 60000);

  it("renders all 8 acceptance specs (placeholder assets)", async () => {
    for (const f of readdirSync(examplesDir).filter((x) => x.endsWith(".json")).sort()) {
      const res = parseAndValidateSceneSpec(readFileSync(`${examplesDir}/${f}`));
      expect(res.ok).toBe(true);
      if (!res.ok) continue;
      const r = await renderSceneToPng(res.value, {
        missingAssetMode: "placeholder",
      });
      expect(pngSize(r.png), f).toEqual({ w: 1920, h: 1080 });
      expect(r.audit.errors, f).toEqual([]);
      expect(r.audit.outside, f).toEqual([]);
      expect(r.audit.textOverflow, f).toEqual([]);
    }
  }, 240000);

  it("PNG bytes are deterministic across captures", async () => {
    const res = parseAndValidateSceneSpec(
      readFileSync(`${examplesDir}/07-process.json`),
    );
    if (!res.ok) throw new Error("invalid");
    const a = await renderSceneToPng(res.value);
    const b = await renderSceneToPng(res.value);
    expect(sha(a.png)).toBe(sha(b.png));
  }, 120000);

  it("exposes element ids/types in the DOM for structural checks", async () => {
    const res = parseAndValidateSceneSpec(
      readFileSync(`${examplesDir}/07-process.json`),
    );
    if (!res.ok) throw new Error("invalid");
    const scene = await renderStaticScene(res.value);
    const { png: _png } = await captureSceneHtml(scene.html, {
      width: scene.width,
      height: scene.height,
    });
    void _png;
    // structure asserted via plan + DOM marker presence in emitted html
    for (const el of res.value.elements) {
      expect(scene.html).toContain(`"id":"${el.id}"`);
    }
  }, 60000);

  it("network-off: page attempts zero external requests", async () => {
    const res = parseAndValidateSceneSpec(
      readFileSync(`${examplesDir}/01-title-only.json`),
    );
    if (!res.ok) throw new Error("invalid");
    const scene = await renderStaticScene(res.value);
    const seen: string[] = [];
    await captureSceneHtml(scene.html, {
      width: scene.width,
      height: scene.height,
      onRequest: (u) => seen.push(u),
    });
    expect(seen).toEqual([]);
  }, 60000);

  it("fit=error surfaces RENDER_TEXT_OVERFLOW through the audit", async () => {
    const s = baseSpec();
    s.elements[0] = {
      id: "t1",
      type: "text",
      role: "body",
      fit: "error",
      max_lines: 1,
      content: "line one\nline two\nline three\nline four",
    };
    const scene = await renderStaticScene(s);
    const { audit } = await captureSceneHtml(scene.html, {
      width: scene.width,
      height: scene.height,
    });
    expect(audit.errors.join(" ")).toContain("RENDER_TEXT_OVERFLOW");
  }, 60000);
});
