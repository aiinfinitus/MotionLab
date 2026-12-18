/**
 * Host orchestration CLI (Phase 9C2) — provider capability + voice
 * discovery through the same machine boundary.
 *
 *   describe-providers --request <file>
 *   describe-providers --request -     (request JSON on stdin)
 *
 * stdout carries one JSON result; stderr carries logs only.
 */

import { readFileSync } from "node:fs";

import { describeProviders } from "../orchestration/providers.js";
import {
  ERROR_KIND_TO_EXIT,
  ORCHESTRATION_PROTOCOL,
  ORCHESTRATION_VERSION,
  OrchestrationError,
  type OrchestrationErrorKind,
} from "../orchestration/protocol.js";
import { parseDescribeRequest, parseRequestJson } from "../orchestration/request.js";

function errorResult(kind: OrchestrationErrorKind, message: string) {
  return {
    protocol: ORCHESTRATION_PROTOCOL,
    version: ORCHESTRATION_VERSION,
    status: "error",
    error: { kind, message },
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
    process.stderr.write("usage: describe-providers --request <file|->\n");
    return 2;
  }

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
    request = parseDescribeRequest(parseRequestJson(raw));
  } catch (e) {
    const kind = e instanceof OrchestrationError ? e.kind : "internal";
    process.stdout.write(JSON.stringify(errorResult(
      kind, e instanceof OrchestrationError ? e.message : "Bad request.",
    )) + "\n");
    return ERROR_KIND_TO_EXIT[kind];
  }

  try {
    const providers = await describeProviders(request);
    process.stdout.write(JSON.stringify({
      protocol: ORCHESTRATION_PROTOCOL,
      version: ORCHESTRATION_VERSION,
      status: "ok",
      providers,
    }) + "\n");
    return 0;
  } catch (e) {
    const kind = e instanceof OrchestrationError ? e.kind : "internal";
    process.stdout.write(JSON.stringify(errorResult(
      kind, e instanceof OrchestrationError ? e.message : "Describe failed.",
    )) + "\n");
    return ERROR_KIND_TO_EXIT[kind];
  }
}

process.exitCode = await main();
