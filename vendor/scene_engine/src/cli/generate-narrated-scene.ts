/**
 * Host orchestration CLI (Phase 9C2) — the machine boundary.
 *
 *   generate-narrated-scene --request <file>
 *   generate-narrated-scene --request -     (request JSON on stdin)
 *
 * Contract:
 *   stdout  — exactly one JSON result object (status ok | error)
 *   stderr  — human logs + "asm-progress <json>" progress events
 *   exit    — stable code classes (see orchestration/protocol.ts)
 *
 * Cancellation: SIGTERM/SIGINT aborts provider subprocesses and closes
 * the owned browser before exiting with code 40.
 */

import { readFileSync } from "node:fs";

import { closeBrowserSession } from "../browser/render-page.js";
import { generateNarratedScene } from "../orchestration/generate.js";
import {
  ERROR_KIND_TO_EXIT,
  ORCHESTRATION_PROTOCOL,
  ORCHESTRATION_VERSION,
  OrchestrationError,
  type OrchestrationErrorKind,
  type OrchestrationResultError,
  type ProgressEvent,
} from "../orchestration/protocol.js";
import { parseGenerateRequest, parseRequestJson } from "../orchestration/request.js";

function emitProgress(e: ProgressEvent): void {
  process.stderr.write(`asm-progress ${JSON.stringify(e)}\n`);
}

function errorResult(
  kind: OrchestrationErrorKind,
  message: string,
  issues?: { path: string; message: string }[],
): OrchestrationResultError {
  return {
    protocol: ORCHESTRATION_PROTOCOL,
    version: ORCHESTRATION_VERSION,
    status: "error",
    error: { kind, message, ...(issues ? { issues } : {}) },
  };
}

async function readRequestSource(flag: string): Promise<string> {
  if (flag === "-") {
    const chunks: Buffer[] = [];
    for await (const c of process.stdin) chunks.push(c as Buffer);
    return Buffer.concat(chunks).toString("utf8");
  }
  return readFileSync(flag, "utf8");
}

async function main(): Promise<number> {
  const args = process.argv.slice(2);
  const reqIdx = args.indexOf("--request");
  const reqSource = reqIdx >= 0 ? args[reqIdx + 1] : undefined;
  if (!reqSource) {
    process.stderr.write(
      "usage: generate-narrated-scene --request <file|->\n");
    return 2;
  }

  const controller = new AbortController();
  const onSignal = () => { controller.abort(); };
  process.on("SIGTERM", onSignal);
  process.on("SIGINT", onSignal);

  let raw: string;
  try {
    raw = await readRequestSource(reqSource);
  } catch {
    process.stdout.write(JSON.stringify(
      errorResult("invalid_request", "Request file is not readable.")) + "\n");
    return 10;
  }

  let request;
  try {
    request = parseGenerateRequest(parseRequestJson(raw));
  } catch (e) {
    if (e instanceof OrchestrationError) {
      process.stdout.write(JSON.stringify(
        errorResult(e.kind, e.message, e.issues)) + "\n");
      return ERROR_KIND_TO_EXIT[e.kind];
    }
    process.stdout.write(JSON.stringify(
      errorResult("internal", "Request parsing failed.")) + "\n");
    return 1;
  }

  try {
    const result = await generateNarratedScene(request, {
      onProgress: emitProgress,
      signal: controller.signal,
    });
    process.stdout.write(JSON.stringify(result) + "\n");
    return 0;
  } catch (e) {
    const kind = e instanceof OrchestrationError ? e.kind : "internal";
    const message = e instanceof OrchestrationError
      ? e.message
      : "Generation failed.";
    process.stdout.write(JSON.stringify(
      errorResult(kind, message,
        e instanceof OrchestrationError ? e.issues : undefined)) + "\n");
    return ERROR_KIND_TO_EXIT[kind];
  } finally {
    await closeBrowserSession().catch(() => undefined);
    process.off("SIGTERM", onSignal);
    process.off("SIGINT", onSignal);
  }
}

process.exitCode = await main();
