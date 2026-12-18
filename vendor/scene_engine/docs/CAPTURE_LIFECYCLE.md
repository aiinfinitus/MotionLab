# Capture Lifecycle — Phase 7D

Ownership, cleanup, and shutdown policy for the Playwright/Chromium
resources used by capture and preview. Determinism contract unchanged —
this phase hardens process lifecycle only.

## Ownership model

Three distinct ways a `Browser` enters a call:

| caller | browser source | who closes it |
|---|---|---|
| `captureSceneFrames` default | `launchOwnedBrowserSession()` — dedicated launch per call | the capture, in `finally` |
| `captureSceneFrames` with `options.browser: BrowserRef` | caller-provided | the CALLER — capture never closes it |
| `captureSceneHtml` (preview) | `getBrowserSession()` shared singleton | `closeBrowserSession()` — by the caller/harness |

Rules:

- **Owned = closes.** Any resource a call creates itself is closed by that
  call, in `finally`, on success AND failure paths.
- **External = untouched.** `options.browser` marks the browser as
  caller-owned; the capture reports `browserClosed: "external"` and
  leaves it connected. Intended for in-process batches that reuse one
  browser across many scenes.
- The shared preview singleton (`getBrowserSession`) is a convenience for
  render/preview workloads; authoritative `captureSceneFrames` does NOT
  use it by default — it launches a dedicated browser so the process can
  always tear down deterministically.
- `closeBrowserSession()` resets the singleton. A failed launch no longer
  poisons it — the next caller gets a fresh attempt.

## Layered cleanup order

```
page → context → (owned) browser
```

`captureSceneFrames` teardown:

1. `page.close()` — verified via `page.isClosed()`.
2. `context.close()` — verified via `browser.contexts()` membership.
3. If owned: `closeBrowserBounded(browser)` — verified via
   `browser.isConnected() === false`.

Every step is timed and reported through `options.onCleanup(cleanup)`
(runtime diagnostics only — never in the manifest):

```ts
interface CaptureCleanup {
  pageClosed: boolean;
  contextClosed: boolean;
  browserClosed: boolean | "external";
  forcedBrowserClose: boolean;
  gracefulShutdown: boolean;
  closeMs: { page: number; context: number; browser: number };
}
```

`gracefulShutdown === true` is the expected routine result. A forced
browser termination reports `forcedBrowserClose: true` and flips
`gracefulShutdown` to `false` — it is not hidden.

## Bounded close + force fallback

`closeBrowserBounded(browser, timeoutMs = 10_000)`:

1. `browser.close()` raced against a bounded `unref`'d timer.
2. If the timer wins and the browser is still connected, the
   Playwright-owned descendant tree of THIS process is enumerated
   (pid/ppid/cmdline via the OS process table) and filtered to
   Playwright markers (`ms-playwright`, `headless_shell`, driver) —
   tree roots are killed via `taskkill /PID <owned-pid> /T /F`
   (Windows) or bottom-up `SIGKILL` (POSIX). Exact PIDs only — never
   name-based global kills.
3. Disconnect is confirmed within a bounded 5 s window.

Normal captures never reach step 2; the force path exists solely so a
wedged browser cannot hang the process forever. It is an abnormal
cleanup path and is reported as such.

## Browser/profile isolation

`chromium.launch(headless: true)` gives every invocation an ephemeral,
Playwright-managed user-data dir — no persistent shared profile, no
cross-CLI lock. Two concurrent capture CLIs launch independent browsers
and do not contend. Attempt order: bundled Chromium → system Chrome →
system Edge (preview fallback only; authoritative captures pin the
bundled build and its version).

User-installed Chrome is out of scope and never touched — owned
processes are identified by PID descent + Playwright path markers, not
by binary name.

## CLI behavior

`capture:frames` resolves `process.exitCode = await main()` and exits
naturally: the owned browser is closed inside the capture call, the
shared-session close is defensive. No `process.exit()` on success —
the process exits when the event loop drains, which is the actual
guarantee we are asserting (measured manifest→exit latency: ~150–400 ms
on the small fixture, ~300–2000 ms on 1080p real scenes).

`encode:video` and `export:package` follow the same `exitCode` pattern;
their ffmpeg/ffprobe children are spawned argv-array `shell:false` with
cleared timers and removed abort listeners.

## Verified

`tests/capture-lifecycle.test.ts` (8 tests): owned-browser close,
caller-owned non-close, no context accumulation across captures,
mid-capture failure cleanup, pre-launch failure cleanliness, CLI
success/failure/batch natural exit.

Heavy gates (artifacts in `phase-7d/`): 20 sequential shared-browser
captures, 10 sequential CLI captures, 3 real Phase-7C scenes × 3 runs,
2 concurrent CLI captures — all exited naturally with zero owned
processes remaining.
