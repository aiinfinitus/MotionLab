/**
 * Dev CLI — deterministic frame capture.
 *
 *   npm run capture:frames -- examples/07-process.json --out D:\temp\asm-07
 *   npm run capture:frames -- <spec.json> --out <dir> --overwrite
 *
 * Output: <dir>/manifest.json + frames/frame-NNNNNN.png + frames.sha256
 *
 * Lifecycle (Phase 7D): the capture launches and closes its own browser
 * unless a caller supplies one; this process must exit naturally — no
 * process.exit on the success path, no left-open browser handles.
 */

import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { execSync } from "node:child_process";

import { captureSceneFrames, type CaptureCleanup } from "../capture/frame-sequence.js";
import { closeBrowserSession } from "../browser/render-page.js";
import { CaptureError } from "../capture/errors.js";
import { RenderError } from "../renderer/errors.js";

function arg(flag: string): string | undefined {
  const i = process.argv.indexOf(flag);
  return i >= 0 ? process.argv[i + 1] : undefined;
}

async function main(): Promise<number> {
  const specPath = process.argv[2];
  const outDir = arg("--out");
  const overwrite = process.argv.includes("--overwrite");
  const assetRoot = arg("--asset-root");

  if (!specPath || specPath.startsWith("--") || !outDir) {
    console.error(
      "usage: npm run capture:frames -- <spec.json> --out <dir> [--overwrite] [--asset-root <dir>]");
    return 2;
  }

  let revision: string | undefined;
  try {
    revision = execSync("git rev-parse HEAD", { encoding: "utf8" }).trim();
  } catch { /* engine_revision omitted outside a git checkout */ }

  let cleanup: CaptureCleanup | undefined;
  try {
    const spec = JSON.parse(readFileSync(resolve(specPath), "utf8"));
    const t = performance.now();
    const r = await captureSceneFrames(spec, resolve(outDir), {
      overwrite,
      ...(assetRoot ? { assetRoot } : {}),
      ...(revision ? { engineRevision: revision } : {}),
      onCleanup: (c) => { cleanup = c; },
    });
    const mb = (r.timings.totalBytes / 1024 / 1024).toFixed(1);
    console.log(`scene_id      ${r.sceneId}`);
    console.log(`fps           ${r.fps}`);
    console.log(`canvas        ${r.width}x${r.height}`);
    console.log(`frames        ${r.totalFrames}`);
    console.log(`duration      ${((performance.now() - t) / 1000).toFixed(1)}s`);
    console.log(`avg/frame     ${r.timings.avgMsFrame.toFixed(1)}ms  p50=${r.timings.p50MsFrame.toFixed(1)}  p95=${r.timings.p95MsFrame.toFixed(1)}`);
    console.log(`total bytes   ${mb} MiB`);
    console.log(`output        ${r.outputDir}`);
    console.log(`manifest      ${r.manifestPath}`);
    // runtime diagnostic only — never part of the deterministic manifest
    if (cleanup) {
      console.error(
        `cleanup         page=${cleanup.pageClosed} ctx=${cleanup.contextClosed}` +
        ` browser=${cleanup.browserClosed} graceful=${cleanup.gracefulShutdown}` +
        ` forced=${cleanup.forcedBrowserClose}` +
        ` close_ms=${Math.round(cleanup.closeMs.page)}/` +
        `${Math.round(cleanup.closeMs.context)}/${Math.round(cleanup.closeMs.browser)}`,
      );
    }
    return 0;
  } catch (e) {
    if (e instanceof CaptureError || e instanceof RenderError) {
      console.error(`${e.name} ${e.code}: ${e.message}`);
      return 1;
    }
    throw e;
  } finally {
    // Defensive: capture owns its own browser; this only matters if some
    // other code path created the shared preview session in-process.
    await closeBrowserSession().catch(() => undefined);
  }
}

process.exitCode = await main();
