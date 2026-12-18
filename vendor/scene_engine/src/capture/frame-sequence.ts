/**
 * Phase 4 — deterministic frame capture.
 *
 * Consumes the authoritative compiled timeline: seeks frame f for
 * f = 0..totalFrames-1 and captures one opaque PNG per frame from the
 * scene root element in a fresh, request-blocked browser context.
 *
 * Determinism contract:
 *  - pinned bundled Chromium only (system Chrome/Edge fallback is
 *    preview-only and rejected in authoritative mode)
 *  - fresh context + page per scene capture
 *  - forward sequential frame order (0..N-1), no parallelism
 *  - seekFrame → __ASM_FRAME_READY__ === f gate before every screenshot
 *  - rAF used ONLY as a paint-flush barrier; timeline time remains
 *    seek-controlled, never rAF/clock driven
 *  - atomic-ish staging: capture into `<out>.capture.__tmp__-*`, verify,
 *    then promote; failures leave no authoritative-looking output
 *  - manifest is deterministic: no timestamps, paths, or machine data
 */

import { createHash, randomUUID } from "node:crypto";
import {
  mkdirSync, writeFileSync, readFileSync, statSync,
  existsSync, renameSync, rmSync,
} from "node:fs";
import { join, basename } from "node:path";
import { fileURLToPath } from "node:url";

import type { Browser, BrowserContext, Page } from "playwright";

import type { SceneSpec } from "../schema/types.js";
import { sha256SceneSpec } from "../schema/validator.js";
import { renderStaticScene } from "../renderer/static-renderer.js";
import { RenderError } from "../renderer/errors.js";
import {
  launchOwnedBrowserSession,
  closeBrowserBounded,
} from "../browser/render-page.js";
import { CaptureError } from "./errors.js";

/** Authoritative rasterizer pin. Recorded in every manifest. */
export const AUTHORITATIVE_CHROMIUM_VERSION = "153.0.8010.12";
export const AUTHORITATIVE_PLAYWRIGHT_VERSION = "1.63.0";
export const FRAME_SEQUENCE_FORMAT = "ASMFrameSequence";
export const FRAME_SEQUENCE_VERSION = 1;
/** Recognizable non-authoritative staging prefix. Never a valid output. */
export const CAPTURE_TMP_SUFFIX = ".capture.__tmp__";

export interface FrameRecord {
  index: number;
  file: string; // relative: "frames/frame-000123.png"
  sha256: string;
  bytes: number;
}

export interface FrameSequenceManifest {
  format: typeof FRAME_SEQUENCE_FORMAT;
  version: typeof FRAME_SEQUENCE_VERSION;
  scene_id: string;
  engine_version: string;
  /** Optional caller-supplied revision (e.g. git SHA) — never queried per frame. */
  engine_revision?: string;
  scene_spec_sha256: string;
  fps: number;
  width: number;
  height: number;
  total_frames: number;
  browser: {
    playwright: string;
    chromium: string;
    device_scale_factor: number;
  };
  frames: FrameRecord[];
}

export interface CaptureTimings {
  /** ms — renderStaticScene + browser context + page ready. */
  initMs: number;
  /** ms — total wall time of the frame loop. */
  captureMs: number;
  /** ms per frame samples (seek + flush + screenshot + write + hash). */
  perFrameMs: number[];
  avgMsFrame: number;
  p50MsFrame: number;
  p95MsFrame: number;
  totalBytes: number;
}

/**
 * Caller-owned browser for in-process batches. When provided, the capture
 * uses it and does NOT close it — lifecycle stays with the caller. When
 * omitted, the capture launches a dedicated browser and closes it before
 * returning.
 */
export interface BrowserRef {
  browser: Browser;
  /** Provenance label, e.g. "chromium-bundled 153.0.8010.12". */
  label: string;
}

/** Runtime cleanup diagnostics — reported via onCleanup, NEVER in the manifest. */
export interface CaptureCleanup {
  pageClosed: boolean;
  contextClosed: boolean;
  /** true when an owned browser was confirmed closed; "external" when the
   *  caller supplied the browser (its lifecycle is not ours). */
  browserClosed: boolean | "external";
  /** owned browser needed force termination — abnormal path. */
  forcedBrowserClose: boolean;
  /** every owned layer closed gracefully (no force). */
  gracefulShutdown: boolean;
  closeMs: { page: number; context: number; browser: number };
}

export interface CaptureSceneFramesOptions {
  /** Final directory must not exist unless this is true. */
  overwrite?: boolean;
  assetRoot?: string;
  /** Authoritative Chromium pin; defaults to AUTHORITATIVE_CHROMIUM_VERSION. */
  expectedChromiumVersion?: string;
  /** Set false ONLY for preview captures — never for certified output. */
  requireAuthoritativeBrowser?: boolean;
  timeoutMs?: number;
  /** Engine revision stamped into manifest (e.g. git SHA resolved by caller). */
  engineRevision?: string;
  onProgress?: (index: number, total: number) => void;
  /** Caller-owned browser (batch reuse). Capture never closes it. */
  browser?: BrowserRef;
  /** Called once in teardown (success AND failure) with cleanup results. */
  onCleanup?: (cleanup: CaptureCleanup) => void;
}

export interface CaptureSceneFramesResult {
  sceneId: string;
  fps: number;
  width: number;
  height: number;
  totalFrames: number;
  frames: FrameRecord[];
  outputDir: string;
  manifestPath: string;
  timings: CaptureTimings;
}

export function frameFileName(index: number): string {
  return `frame-${String(index).padStart(6, "0")}.png`;
}

function sha256File(buf: Buffer): string {
  return createHash("sha256").update(buf).digest("hex");
}

/** PNG IHDR dimensions — guards against scale/viewport surprises. */
export function pngDimensions(png: Buffer): { width: number; height: number } {
  if (png.length < 24 || png.readUInt32BE(0) !== 0x89504e47) {
    throw new CaptureError(
      "CAPTURE_OUTPUT_INVALID", "png", "Captured frame is not a PNG.");
  }
  return { width: png.readUInt32BE(16), height: png.readUInt32BE(20) };
}

function percentile(sorted: number[], p: number): number {
  if (sorted.length === 0) return 0;
  const i = Math.min(sorted.length - 1, Math.floor((p / 100) * sorted.length));
  return sorted[i]!;
}

/** Resolve package version from the nearest package.json (src or dist). */
function engineVersion(): string {
  let dir = fileURLToPath(new URL(".", import.meta.url));
  for (let i = 0; i < 6; i++) {
    const p = join(dir, "package.json");
    if (existsSync(p)) {
      try {
        const pkg = JSON.parse(readFileSync(p, "utf8")) as { name?: string; version?: string };
        if (pkg.name === "asm-scene-engine" && pkg.version) return pkg.version;
      } catch { /* keep walking */ }
    }
    const parent = join(dir, "..");
    if (parent === dir) break;
    dir = parent;
  }
  return "unknown";
}

type PageWindow = {
  __ASM_RENDER_READY__?: boolean;
  __ASM_FRAME_READY__?: number;
  __ASM_TIMELINE__?: { seekFrame(n: number): number };
};

export async function captureSceneFrames(
  input: unknown,
  outputDir: string,
  options: CaptureSceneFramesOptions = {},
): Promise<CaptureSceneFramesResult> {
  const t0 = performance.now();

  // ── 1. static render: timeline + plan + html (authoritative path) ──
  let scene;
  try {
    scene = await renderStaticScene(input, {
      ...(options.assetRoot ? { assetRoot: options.assetRoot } : {}),
      missingAssetMode: "error", // placeholder renders are preview-only
    });
  } catch (e) {
    if (e instanceof RenderError && e.code === "RENDER_ASSET_NOT_FOUND") {
      throw new CaptureError(
        "CAPTURE_ASSET_MISSING", e.context,
        "Authoritative capture requires all assets resolvable (missingAssetMode=error).");
    }
    throw e;
  }
  const specForHash = input as SceneSpec; // already validated by renderStaticScene
  const tl = scene.timeline;
  const totalFrames = tl.totalFrames;

  if (existsSync(outputDir) && !options.overwrite) {
    throw new CaptureError(
      "CAPTURE_OUTPUT_EXISTS", basename(outputDir),
      `Output already exists (pass overwrite to replace): ${basename(outputDir)}`);
  }

  // ── 2. browser lease — explicit ownership model ──
  //   caller supplied `browser` → external, capture never closes it
  //   omitted → capture launches a dedicated browser and owns it
  const ownsBrowser = options.browser === undefined;
  const session = ownsBrowser
    ? await launchOwnedBrowserSession()
    : { browser: options.browser!.browser, browserLabel: options.browser!.label };

  const cleanup: CaptureCleanup = {
    pageClosed: false,
    contextClosed: false,
    browserClosed: ownsBrowser ? false : "external",
    forcedBrowserClose: false,
    gracefulShutdown: !ownsBrowser,
    closeMs: { page: 0, context: 0, browser: 0 },
  };

  // ── 3. staging dir ──
  const tmpDir = `${outputDir}${CAPTURE_TMP_SUFFIX}${randomUUID().slice(0, 8)}`;
  const tmpFrames = join(tmpDir, "frames");

  const frames: FrameRecord[] = [];
  const perFrame: number[] = [];
  let externalRequests = 0;
  let context: BrowserContext | undefined;

  try {
    // fingerprint gate lives INSIDE the ownership try: a rejected gate must
    // still run the finally that closes an owned browser.
    const authoritative = options.requireAuthoritativeBrowser !== false;
    if (authoritative && !session.browserLabel.startsWith("chromium-bundled")) {
      throw new CaptureError(
        "CAPTURE_BROWSER_UNAVAILABLE", session.browserLabel.split(" ")[0] ?? "unknown",
        "Authoritative capture requires bundled Playwright Chromium; system fallback is preview-only.");
    }
    const expected = options.expectedChromiumVersion ?? AUTHORITATIVE_CHROMIUM_VERSION;
    if (authoritative && session.browser.version() !== expected) {
      throw new CaptureError(
        "CAPTURE_BROWSER_VERSION_MISMATCH", session.browser.version(),
        `Chromium ${session.browser.version()} != pinned ${expected}.`);
    }

    mkdirSync(tmpFrames, { recursive: true });

    context = await session.browser.newContext({
      viewport: { width: scene.width, height: scene.height },
      deviceScaleFactor: 1,
    });
    let page: Page | undefined;
    try {
      page = await context.newPage();
      await page.route("**/*", (route) => {
        const u = route.request().url();
        if (u.startsWith("data:") || u.startsWith("blob:") || u.startsWith("about:")) {
          void route.continue();
        } else {
          externalRequests++;
          void route.abort();
        }
      });
      const timeout = options.timeoutMs ?? 15000;
      await page.setContent(scene.html, { waitUntil: "load", timeout });
      await page.waitForFunction(
        () => (window as unknown as PageWindow).__ASM_RENDER_READY__ === true,
        undefined, { timeout });
      const initMs = performance.now() - t0;

      const root = await page.$("#asm-scene-root");
      if (!root) {
        throw new CaptureError(
          "CAPTURE_OUTPUT_INVALID", "asm-scene-root", "Scene root element missing.");
      }

      // ── 4. forward sequential frame loop ──
      const captureStart = performance.now();
      for (let f = 0; f < totalFrames; f++) {
        const ft = performance.now();
        await page.evaluate(
          (n) => (window as unknown as PageWindow).__ASM_TIMELINE__!.seekFrame(n), f);
        try {
          await page.waitForFunction(
            (n) => (window as unknown as PageWindow).__ASM_FRAME_READY__ === n,
            f, { timeout: 5000 });
        } catch {
          throw new CaptureError(
            "CAPTURE_FRAME_OUT_OF_SYNC", `frame ${f}`,
            `Frame ${f}: ready signal did not confirm requested frame.`);
        }
        // paint flush ONLY — rAF is a render barrier, never a time source
        await page.evaluate(
          "new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))");

        let png: Buffer;
        try {
          png = await root.screenshot({ type: "png" });
        } catch (e) {
          throw new CaptureError(
            "CAPTURE_FRAME_FAILED", `frame ${f}`,
            `Frame ${f}: screenshot failed (${(e instanceof Error ? e.message.split("\n")[0] : String(e)) ?? "unknown"}).`);
        }
        const dim = pngDimensions(png);
        if (dim.width !== scene.width || dim.height !== scene.height) {
          throw new CaptureError(
            "CAPTURE_DIMENSION_MISMATCH", `frame ${f}`,
            `Frame ${f}: ${dim.width}x${dim.height} != canvas ${scene.width}x${scene.height}.`);
        }
        const file = `frames/${frameFileName(f)}`;
        writeFileSync(join(tmpDir, file), png);
        frames.push({ index: f, file, sha256: sha256File(png), bytes: png.length });
        perFrame.push(performance.now() - ft);
        options.onProgress?.(f + 1, totalFrames);
      }
      const captureMs = performance.now() - captureStart;

      if (externalRequests > 0) {
        throw new CaptureError(
          "CAPTURE_NETWORK_ATTEMPT", `${externalRequests} request(s)`,
          "Authoritative capture attempted external network requests.");
      }

      // ── 5. completeness verification (fail closed) ──
      if (frames.length !== totalFrames) {
        throw new CaptureError(
          "CAPTURE_OUTPUT_INVALID", "frame-count",
          `Expected ${totalFrames} frames, produced ${frames.length}.`);
      }
      for (const rec of frames) {
        const p = join(tmpDir, rec.file);
        if (!existsSync(p) || statSync(p).size === 0) {
          throw new CaptureError(
            "CAPTURE_OUTPUT_INVALID", `frame ${rec.index}`,
            `Frame ${rec.index}: missing or empty output.`);
        }
        if (sha256File(readFileSync(p)) !== rec.sha256) {
          throw new CaptureError(
            "CAPTURE_OUTPUT_INVALID", `frame ${rec.index}`,
            `Frame ${rec.index}: hash mismatch on verification.`);
        }
      }

      // ── 6. manifest + hash sidecar (deterministic content) ──
      const manifest: FrameSequenceManifest = {
        format: FRAME_SEQUENCE_FORMAT,
        version: FRAME_SEQUENCE_VERSION,
        scene_id: scene.sceneId,
        engine_version: engineVersion(),
        ...(options.engineRevision ? { engine_revision: options.engineRevision } : {}),
        scene_spec_sha256: sha256SceneSpec(specForHash),
        fps: specForHash.fps,
        width: scene.width,
        height: scene.height,
        total_frames: totalFrames,
        browser: {
          playwright: AUTHORITATIVE_PLAYWRIGHT_VERSION,
          chromium: session.browser.version(),
          device_scale_factor: 1,
        },
        frames,
      };
      writeFileSync(join(tmpDir, "manifest.json"), JSON.stringify(manifest, null, 2) + "\n");
      writeFileSync(
        join(tmpDir, "frames.sha256"),
        frames.map((r) => `${r.sha256}  ${r.file}`).join("\n") + "\n");

      const sorted = [...perFrame].sort((a, b) => a - b);
      const timings: CaptureTimings = {
        initMs,
        captureMs,
        perFrameMs: perFrame,
        avgMsFrame: perFrame.length ? captureMs / perFrame.length : 0,
        p50MsFrame: percentile(sorted, 50),
        p95MsFrame: percentile(sorted, 95),
        totalBytes: frames.reduce((a, r) => a + r.bytes, 0),
      };

      // ── 7. promote staging → final ──
      if (existsSync(outputDir)) {
        rmSync(outputDir, { recursive: true, force: true }); // overwrite=true verified staging
      }
      renameSync(tmpDir, outputDir);

      return {
        sceneId: scene.sceneId,
        fps: specForHash.fps,
        width: scene.width,
        height: scene.height,
        totalFrames,
        frames,
        outputDir,
        manifestPath: join(outputDir, "manifest.json"),
        timings,
      };
    } finally {
      const tp = performance.now();
      if (page) await page.close().catch(() => undefined);
      cleanup.closeMs.page = performance.now() - tp;
      cleanup.pageClosed = page === undefined || page.isClosed();
    }
  } catch (e) {
    // best-effort staging cleanup — tmp dirs are never authoritative
    rmSync(tmpDir, { recursive: true, force: true });
    throw e;
  } finally {
    if (context) {
      const tc = performance.now();
      await context.close().catch(() => undefined);
      cleanup.closeMs.context = performance.now() - tc;
      cleanup.contextClosed =
        !session.browser.isConnected() ||
        !session.browser.contexts().includes(context);
    } else {
      cleanup.contextClosed = true; // never created — nothing left to leak
    }
    if (ownsBrowser) {
      const rep = await closeBrowserBounded(session.browser);
      cleanup.closeMs.browser = rep.durationMs;
      cleanup.browserClosed = rep.disconnected;
      cleanup.forcedBrowserClose = rep.forced;
    }
    cleanup.gracefulShutdown =
      cleanup.pageClosed && cleanup.contextClosed &&
      !cleanup.forcedBrowserClose &&
      (cleanup.browserClosed === true || cleanup.browserClosed === "external");
    try {
      options.onCleanup?.(cleanup);
    } catch { /* a diagnostics hook must never break teardown */ }
  }
}
