/**
 * Playwright bridge: renders the self-contained scene HTML in headless
 * Chromium and captures a pixel-exact PNG. All outbound requests are
 * intercepted — only data:/blob:/about: URLs are allowed through.
 *
 * Browser resolution order: bundled Playwright Chromium, then system
 * Chrome, then system Edge (dev fallback when the CDN download is
 * unavailable). All are Chromium-family; the executable used is reported
 * in the returned meta.
 */

import { chromium, type Browser, type Page } from "playwright";
import { RenderError } from "../renderer/errors.js";
import { playwrightDescendants, killProcessTree } from "./process-tree.js";

export interface RenderAudit {
  outside: string[];
  textOverflow: string[];
  collisions: string[];
  errors: string[];
  /** Phase 3: Pass-1 layout diagnostics + seek metadata. */
  layout?: string[];
  currentFrame?: number;
  currentTimeSec?: number;
  activeAnimations?: string[];
  completedAnimations?: string[];
}

export interface CaptureResult {
  png: Buffer;
  audit: RenderAudit;
  browser: string;
}

export interface BrowserSession {
  browser: Browser;
  browserLabel: string;
  /** Bounded graceful close; resolves with a close report. */
  close: (timeoutMs?: number) => Promise<BrowserCloseReport>;
}

/** Outcome of a bounded browser shutdown attempt. */
export interface BrowserCloseReport {
  /** close() resolved within the graceful window. */
  graceful: boolean;
  /** owned Playwright process tree had to be force-terminated. */
  forced: boolean;
  /** browser reported disconnected at the end (isConnected() === false). */
  disconnected: boolean;
  durationMs: number;
}

export const BROWSER_CLOSE_TIMEOUT_MS = 10_000;

/**
 * Bounded browser shutdown: graceful close() first; if it does not resolve
 * within `timeoutMs` and the browser is still connected, force-terminate
 * ONLY the Playwright-owned descendant tree of this process (driver →
 * browser → renderers, matched by Playwright path/driver markers — never
 * by generic binary name). Forced termination is abnormal and always
 * reported via `forced: true`.
 */
export async function closeBrowserBounded(
  browser: Browser,
  timeoutMs = BROWSER_CLOSE_TIMEOUT_MS,
): Promise<BrowserCloseReport> {
  const t0 = performance.now();
  let timer: NodeJS.Timeout | undefined;
  const timeout = new Promise<"timeout">((res) => {
    timer = setTimeout(() => res("timeout"), timeoutMs);
    timer.unref(); // the bound must never keep the event loop alive itself
  });
  const closing = browser.close().then(
    () => "closed" as const,
    () => "closed" as const, // close() rejection is verified via isConnected below
  );
  const outcome = await Promise.race([closing, timeout]);
  clearTimeout(timer);

  let forced = false;
  if (outcome === "timeout" && browser.isConnected()) {
    forced = true;
    try {
      const owned = await playwrightDescendants(process.pid);
      // Roots = entries whose parent is NOT itself an owned descendant
      // (the driver sits directly under our process; the tree under it).
      const ownedPids = new Set(owned.map((e) => e.pid));
      for (const e of owned) {
        if (!ownedPids.has(e.ppid)) await killProcessTree(e.pid);
      }
    } catch { /* enumeration failed — nothing else safe to do */ }
    // Bounded confirmation; isConnected() flips when the transport dies.
    const deadline = performance.now() + 5000;
    while (browser.isConnected() && performance.now() < deadline) {
      await new Promise((r) => setTimeout(r, 100));
    }
  }
  return {
    graceful: outcome === "closed",
    forced,
    disconnected: !browser.isConnected(),
    durationMs: performance.now() - t0,
  };
}

async function launchSession(): Promise<BrowserSession> {
  const attempts: Array<{ channel?: string; label: string }> = [
    { label: "chromium-bundled" },
    { channel: "chrome", label: "chrome-system" },
    { channel: "msedge", label: "msedge-system" },
  ];
  let lastErr: unknown;
  for (const a of attempts) {
    try {
      const browser = await chromium.launch({
        headless: true,
        ...(a.channel ? { channel: a.channel } : {}),
      });
      return {
        browser,
        browserLabel: `${a.label} ${browser.version()}`,
        close: (timeoutMs?: number) => closeBrowserBounded(browser, timeoutMs),
      };
    } catch (e) {
      lastErr = e;
    }
  }
  throw new RenderError(
    "RENDER_BROWSER_FAILED",
    "launch",
    `No Chromium-family browser available: ${lastErr instanceof Error ? lastErr.message.split("\n")[0] : String(lastErr)}`,
  );
}

/**
 * Launch a dedicated, caller-owned browser session (NOT the shared
 * preview singleton). The caller MUST close() it; nothing else will.
 */
export async function launchOwnedBrowserSession(): Promise<BrowserSession> {
  return launchSession();
}

let sharedSession: Promise<BrowserSession> | undefined;

/** Reuse one browser process across preview captures in a session. */
export async function getBrowserSession(): Promise<BrowserSession> {
  if (!sharedSession) {
    const pending = launchSession();
    sharedSession = pending;
    try {
      return await pending;
    } catch (e) {
      // A failed launch must not poison the singleton — the next caller
      // gets a fresh attempt instead of a cached rejection.
      if (sharedSession === pending) sharedSession = undefined;
      throw e;
    }
  }
  return sharedSession;
}

export async function closeBrowserSession(): Promise<BrowserCloseReport | undefined> {
  const s = sharedSession ? await sharedSession.catch(() => undefined) : undefined;
  sharedSession = undefined;
  return s?.close();
}

export interface CaptureOptions {
  width: number;
  height: number;
  timeoutMs?: number;
  /** Collects every non-local request the page attempted. */
  onRequest?: (url: string) => void;
  /** Runs after render-ready, before the screenshot (e.g. timeline seek). */
  afterReady?: (page: Page) => Promise<void>;
}

export async function captureSceneHtml(
  html: string,
  opts: CaptureOptions,
): Promise<CaptureResult> {
  const session = await getBrowserSession();
  const context = await session.browser.newContext({
    viewport: { width: opts.width, height: opts.height },
    deviceScaleFactor: 1,
    offline: false, // we block via routing; offline:true also blocks nothing we need
  });
  const requests: string[] = [];
  let page: Page | undefined;
  try {
    page = await context.newPage();
    await page.route("**/*", (route) => {
      const url = route.request().url();
      const local =
        url.startsWith("data:") ||
        url.startsWith("blob:") ||
        url.startsWith("about:");
      if (local) {
        void route.continue();
      } else {
        requests.push(url);
        opts.onRequest?.(url);
        void route.abort();
      }
    });

    const timeout = opts.timeoutMs ?? 15000;
    await page.setContent(html, { waitUntil: "load", timeout });
    await page.waitForFunction(
      () =>
        (window as unknown as { __ASM_RENDER_READY__?: boolean })
          .__ASM_RENDER_READY__ === true,
      undefined,
      { timeout },
    );
    if (opts.afterReady) await opts.afterReady(page);
    const pg = page;
    const readAudit = () =>
      pg.evaluate(
        () =>
          (window as unknown as { __ASM_AUDIT__?: RenderAudit })
            .__ASM_AUDIT__,
      );
    let audit = await readAudit();
    for (let i = 0; audit === undefined && i < 20; i++) {
      await page.waitForTimeout(100);
      audit = await readAudit();
    }
    if (!audit) {
      throw new RenderError(
        "RENDER_BROWSER_FAILED",
        "audit",
        "Page runtime did not expose the render audit.",
      );
    }
    const el = await page.$("#asm-scene-root");
    const png = await (el
      ? el.screenshot({ type: "png" })
      : page.screenshot({ type: "png" }));
    if (requests.length > 0) {
      audit.errors.push(`blocked external requests: ${requests.join(", ")}`);
    }
    return { png, audit, browser: session.browserLabel };
  } catch (e) {
    if (e instanceof RenderError) throw e;
    const msg = (e instanceof Error ? e.message.split("\n")[0] : String(e)) ?? "unknown";
    const code =
      msg.includes("Timeout") || msg.includes("timeout")
        ? "RENDER_TIMEOUT"
        : "RENDER_BROWSER_FAILED";
    throw new RenderError(code, "capture", `Browser capture failed: ${msg}`);
  } finally {
    if (page) await page.close().catch(() => undefined);
    await context.close().catch(() => undefined);
  }
}
