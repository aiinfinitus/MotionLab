/**
 * Phase 7D — capture/browser lifecycle hardening.
 *
 * Contract under test:
 *  - captureSceneFrames owns its browser by default and MUST close it
 *    (page → context → browser, graceful — no force on the happy path);
 *  - a caller-supplied BrowserRef is never closed by the capture;
 *  - contexts/pages do not accumulate across captures;
 *  - the capture CLI exits naturally (code 0 success / non-zero failure),
 *    within a bounded interval after the last output is written;
 *  - no process.exit on the success path.
 */

import { describe, it, expect, afterAll } from "vitest";
import { spawn } from "node:child_process";
import { mkdtempSync, existsSync, statSync, readdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import type { SceneSpec } from "../src/index.js";
import {
  captureSceneFrames,
  closeBrowserSession,
  launchOwnedBrowserSession,
  AUTHORITATIVE_CHROMIUM_VERSION,
} from "../src/index.js";
import type {
  CaptureCleanup,
} from "../src/index.js";
import { mutate } from "./helpers.js";

const repoRoot = fileURLToPath(new URL("..", import.meta.url));
const tsxCli = join(repoRoot, "node_modules", "tsx", "dist", "cli.mjs");
const captureCli = join(repoRoot, "src", "cli", "capture-frames.ts");

afterAll(async () => {
  await closeBrowserSession();
}, 30000);

/** Small fast fixture: 320x240, 24fps, 0.5s → 12 frames. */
function smallSpec(): SceneSpec {
  return mutate((m) => {
    m.scene_id = "lc_small";
    m.canvas = { width: 320, height: 240 };
    m.fps = 24;
    m.duration_sec = 0.5;
    m.animations = [];
  });
}

/**
 * Spec that fails asset resolution BEFORE any browser is launched —
 * assets resolve eagerly in renderStaticScene, no image element needed.
 */
function missingAssetSpec(): SceneSpec {
  return mutate((m) => {
    m.scene_id = "lc_missing_asset";
    m.canvas = { width: 320, height: 240 };
    m.fps = 24;
    m.duration_sec = 0.5;
    m.animations = [];
    m.assets = [
      {
        asset_id: "nope",
        type: "local_file",
        ref: "images/definitely-not-there.png",
        mime: "image/png",
      } as unknown as SceneSpec["assets"][number],
    ];
  });
}

function tmpOut(tag: string): { parent: string; out: string } {
  const parent = mkdtempSync(join(tmpdir(), `asm-lc-${tag}-`));
  return { parent, out: join(parent, "seq") };
}

interface CliRun {
  code: number | null;
  exitedNaturally: boolean;
  exitAfterManifestMs: number | null;
  wallMs: number;
}

/** Spawn the capture CLI as a real child process; never kills it. */
function runCli(specJson: string, outDir: string, watchMs = 90000): Promise<CliRun> {
  return new Promise((resolve, reject) => {
    const t0 = performance.now();
    const manifest = join(outDir, "manifest.json");
    const child = spawn(
      process.execPath,
      [tsxCli, captureCli, specJson, "--out", outDir, "--overwrite"],
      { cwd: repoRoot, stdio: ["ignore", "pipe", "pipe"] },
    );
    child.stdout.on("data", () => undefined);
    child.stderr.on("data", () => undefined);
    let manifestAt: number | null = null;
    const poll = setInterval(() => {
      if (manifestAt === null && existsSync(manifest)) {
        manifestAt = statSync(manifest).mtimeMs;
      }
    }, 50);
    const guard = setTimeout(() => {
      clearInterval(poll);
      reject(new Error("capture CLI did not exit within the watch window"));
    }, watchMs);
    child.on("error", (e) => {
      clearInterval(poll);
      clearTimeout(guard);
      reject(e);
    });
    child.on("exit", (code, signal) => {
      clearInterval(poll);
      clearTimeout(guard);
      resolve({
        code,
        exitedNaturally: signal === null,
        exitAfterManifestMs:
          manifestAt === null ? null : Math.round(Date.now() - manifestAt),
        wallMs: performance.now() - t0,
      });
    });
  });
}

describe("phase-7d capture lifecycle", () => {
  it("owned browser: page/context/browser closed gracefully after capture", async () => {
    const { out } = tmpOut("owned");
    let cleanup: CaptureCleanup | undefined;
    const r = await captureSceneFrames(smallSpec(), out, {
      onCleanup: (c) => { cleanup = c; },
    });
    expect(r.totalFrames).toBe(12);
    expect(cleanup).toBeDefined();
    expect(cleanup!.pageClosed).toBe(true);
    expect(cleanup!.contextClosed).toBe(true);
    expect(cleanup!.browserClosed).toBe(true);
    expect(cleanup!.forcedBrowserClose).toBe(false);
    expect(cleanup!.gracefulShutdown).toBe(true);
  }, 60000);

  it("caller-owned browser is used but never closed by capture", async () => {
    const session = await launchOwnedBrowserSession();
    try {
      expect(session.browser.version()).toBe(AUTHORITATIVE_CHROMIUM_VERSION);
      const { out } = tmpOut("ext");
      let cleanup: CaptureCleanup | undefined;
      await captureSceneFrames(smallSpec(), out, {
        browser: {
          browser: session.browser,
          label: session.browserLabel,
        },
        onCleanup: (c) => { cleanup = c; },
      });
      expect(cleanup!.pageClosed).toBe(true);
      expect(cleanup!.contextClosed).toBe(true);
      expect(cleanup!.browserClosed).toBe("external");
      expect(cleanup!.forcedBrowserClose).toBe(false);
      expect(session.browser.isConnected()).toBe(true);
    } finally {
      await session.close();
    }
    expect(session.browser.isConnected()).toBe(false);
  }, 90000);

  it("no context accumulation across sequential captures on a shared browser", async () => {
    const session = await launchOwnedBrowserSession();
    try {
      for (let i = 0; i < 3; i++) {
        const { out } = tmpOut(`ctx${i}`);
        await captureSceneFrames(smallSpec(), out, {
          browser: { browser: session.browser, label: session.browserLabel },
        });
        expect(session.browser.contexts()).toHaveLength(0);
      }
    } finally {
      await session.close();
    }
  }, 120000);

  it("mid-capture failure still closes the owned browser", async () => {
    const { parent, out } = tmpOut("failmid");
    let cleanup: CaptureCleanup | undefined;
    // 1ms timeout guarantees a mid-session failure after browser+context exist.
    await expect(
      captureSceneFrames(smallSpec(), out, {
        timeoutMs: 1,
        onCleanup: (c) => { cleanup = c; },
      }),
    ).rejects.toBeDefined();
    expect(cleanup).toBeDefined();
    expect(cleanup!.browserClosed).toBe(true);
    expect(cleanup!.forcedBrowserClose).toBe(false);
    // staging dir cleaned — no authoritative-looking leftovers
    expect(existsSync(out)).toBe(false);
    expect(
      readdirSync(parent).filter((d) => d.includes(".__tmp__")),
    ).toHaveLength(0);
  }, 60000);

  it("missing asset fails before browser launch, cleans staging", async () => {
    const { parent, out } = tmpOut("noasset");
    await expect(
      captureSceneFrames(missingAssetSpec(), out),
    ).rejects.toMatchObject({ code: "CAPTURE_ASSET_MISSING" });
    expect(existsSync(out)).toBe(false);
    expect(
      readdirSync(parent).filter((d) => d.includes(".__tmp__")),
    ).toHaveLength(0);
  }, 30000);

  it("CLI: successful capture exits naturally with code 0, bounded latency", async () => {
    const { parent, out } = tmpOut("cli-ok");
    const specPath = join(parent, "spec.json");
    const spec = smallSpec();
    const { writeFileSync } = await import("node:fs");
    writeFileSync(specPath, JSON.stringify(spec, null, 2));
    const r = await runCli(specPath, out);
    expect(r.code).toBe(0);
    expect(r.exitedNaturally).toBe(true);
    expect(existsSync(join(out, "manifest.json"))).toBe(true);
    // graceful-close budget: well under any environmental noise floor
    expect(r.exitAfterManifestMs).not.toBeNull();
    expect(r.exitAfterManifestMs!).toBeLessThan(15000);
  }, 90000);

  it("CLI: mid-capture failure exits naturally with non-zero code", async () => {
    const { parent, out } = tmpOut("cli-fail");
    const specPath = join(parent, "spec.json");
    const { writeFileSync } = await import("node:fs");
    writeFileSync(specPath, JSON.stringify(missingAssetSpec(), null, 2));
    const r = await runCli(specPath, out);
    expect(r.code).toBe(1);
    expect(r.exitedNaturally).toBe(true);
    expect(existsSync(join(out, "manifest.json"))).toBe(false);
  }, 90000);

  it("CLI: sequential invocations each exit naturally (batch safety)", async () => {
    const specPath = join(tmpdir(), `asm-lc-batch-${process.pid}.json`);
    const { writeFileSync } = await import("node:fs");
    writeFileSync(specPath, JSON.stringify(smallSpec(), null, 2));
    for (let i = 0; i < 3; i++) {
      const { out } = tmpOut(`cli-batch${i}`);
      const r = await runCli(specPath, out);
      expect(r.code).toBe(0);
      expect(r.exitedNaturally).toBe(true);
    }
  }, 240000);
});
