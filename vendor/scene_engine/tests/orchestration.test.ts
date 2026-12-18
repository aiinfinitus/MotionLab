/**
 * Phase 9C2 — host orchestration protocol tests.
 *
 *  - Request validation: protocol envelope, unknown fields, segment rules
 *    (deterministic, no env).
 *  - Error mapping: provider unavailable / capability failures route to
 *    stable OrchestrationError kinds (in-process, fake adapters).
 *  - CLI contract: exit-code classes + single-JSON stdout (no media needed
 *    for rejection paths — request fails before any provider/render work).
 *  - Full pipeline (env-gated on ASM_SCENE_FFMPEG/ASM_SCENE_FFPROBE):
 *    fake TTS adapter → real capture/encode/export → package v2 bytes.
 *  - Real providers stay behind ASM_TTS_PYTHON / provider gates (8D1).
 */

import { describe, it, expect, afterAll } from "vitest";
import { spawn } from "node:child_process";
import {
  existsSync, mkdtempSync, rmSync, writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import {
  OrchestrationError,
  parseGenerateRequest,
  parseDescribeRequest,
  parseRequestJson,
  generateNarratedScene,
  closeBrowserSession,
  inspectAnimatedScenePackageV2,
} from "../src/index.js";
import type {
  NarrationTtsAdapter,
  TtsProviderResult,
} from "../src/index.js";
import { mutate } from "./helpers.js";

const repoRoot = fileURLToPath(new URL("..", import.meta.url));
const tsxCli = join(repoRoot, "node_modules", "tsx", "dist", "cli.mjs");
const genCli = join(repoRoot, "src", "cli", "generate-narrated-scene.ts");
const describeCli = join(repoRoot, "src", "cli", "describe-providers.ts");

const FFMPEG = process.env.ASM_SCENE_FFMPEG ?? "";
const FFPROBE = process.env.ASM_SCENE_FFPROBE ?? "";
const hasTools = FFMPEG.length > 0 && FFPROBE.length > 0;

afterAll(async () => {
  await closeBrowserSession();
}, 30000);

const RUNTIME = {
  python_path: process.execPath,
  ffmpeg_path: FFMPEG || "ffmpeg",
  ffprobe_path: FFPROBE || "ffprobe",
};

function makeRequest(overrides: Record<string, unknown> = {}) {
  return {
    protocol: "asm-scene-generation",
    version: 1,
    scene_spec_path: "spec.json",
    narration: {
      language: "en-US",
      segments: [
        { id: "beat-001", text: "First beat." },
        { id: "beat-002", text: "Second beat." },
      ],
    },
    tts: { provider: "ms-edge-tts", voice: "en-US-TestNeural" },
    runtime: RUNTIME,
    output_dir: "out-package",
    ...overrides,
  };
}

/** Fake offline adapter: deterministic WAV bytes + segment timing. */
class FakeTtsAdapter implements NarrationTtsAdapter {
  readonly adapter_id = "fake-tts";
  readonly adapter_version = "0.0.1";
  readonly capabilities = {
    supports_tts: true,
    supports_segment_timestamps: true,
    supports_word_timestamps: false,
    supports_voice_selection: true,
  } as const;
  describeAvailability() { return { available: true }; }
  async synthesize(request: {
    script: { segments: { id: string; text: string }[] };
  }): Promise<TtsProviderResult> {
    // 400ms PCM-s16le mono @48k per segment, concatenated.
    const rate = 48000;
    const perSeg = Math.round(0.4 * rate);
    const frames = perSeg * request.script.segments.length;
    const buf = Buffer.alloc(44 + frames * 2);
    buf.write("RIFF", 0); buf.writeUInt32LE(36 + frames * 2, 4);
    buf.write("WAVE", 8); buf.write("fmt ", 12);
    buf.writeUInt32LE(16, 16); buf.writeUInt16LE(1, 20);
    buf.writeUInt16LE(1, 22); buf.writeUInt32LE(rate, 24);
    buf.writeUInt32LE(rate * 2, 28); buf.writeUInt16LE(2, 32);
    buf.writeUInt16LE(16, 34); buf.write("data", 36);
    buf.writeUInt32LE(frames * 2, 40);
    for (let i = 0; i < frames; i++) {
      buf.writeInt16LE(
        Math.round(9000 * Math.sin((2 * Math.PI * 330 * i) / rate)),
        44 + i * 2);
    }
    const t = Math.round(0.4 * 1000);
    return {
      audio: { kind: "bytes", data: new Uint8Array(buf), ownership: "adapter_temporary" },
      timing: {
        unit: "milliseconds",
        duration: t * request.script.segments.length,
        segments: request.script.segments.map((s, i) => ({
          segment_id: s.id, start: i * t, end: (i + 1) * t, text: s.text,
        })),
      },
    };
  }
}

const fakeFactory = () => new FakeTtsAdapter();

function kindOf(e: unknown): string {
  expect(e).toBeInstanceOf(OrchestrationError);
  return (e as OrchestrationError).kind;
}

describe("request envelope validation", () => {
  it("accepts a minimal valid request", () => {
    const r = parseGenerateRequest(parseRequestJson(JSON.stringify(makeRequest())));
    expect(r.tts.provider).toBe("ms-edge-tts");
    expect(r.narration.segments).toHaveLength(2);
  });

  it("rejects wrong protocol id", () => {
    expect(() => parseGenerateRequest(
      parseRequestJson(JSON.stringify(makeRequest({ protocol: "other" }))),
    )).toThrowError(/asm-scene-generation/);
  });

  it("rejects unknown protocol version", () => {
    const e = parseGenerateRequest.bind(null,
      parseRequestJson(JSON.stringify(makeRequest({ version: 2 }))));
    expect(e).toThrowError(OrchestrationError);
  });

  it("rejects malformed JSON body", () => {
    expect(() => parseRequestJson("{nope")).toThrowError(OrchestrationError);
  });

  it("rejects unknown top-level fields (strict schema)", () => {
    expect(() => parseGenerateRequest(
      parseRequestJson(JSON.stringify(makeRequest({ surprise: 1 }))),
    )).toThrowError(OrchestrationError);
  });

  it("rejects empty/duplicate segment ids and blank text", () => {
    for (const segments of [
      [{ id: "a", text: "" }],
      [{ id: "b ad!", text: "x" }],
      [{ id: "a", text: "x" }, { id: "a", text: "y" }],
      [],
    ]) {
      expect(() => parseGenerateRequest(parseRequestJson(JSON.stringify(
        makeRequest({ narration: { segments } }),
      )))).toThrowError(OrchestrationError);
    }
  });

  it("rejects bad provider/voice/precision shapes", () => {
    for (const tts of [
      { provider: "edge;rm -rf", voice: "v" },
      { provider: "ms-edge-tts", voice: "" },
      { provider: "ms-edge-tts", voice: "v", precision: "phoneme" },
    ]) {
      expect(() => parseGenerateRequest(parseRequestJson(JSON.stringify(
        makeRequest({ tts }),
      )))).toThrowError(OrchestrationError);
    }
  });

  it("rejects bad language tags", () => {
    expect(() => parseGenerateRequest(parseRequestJson(JSON.stringify(
      makeRequest({ narration: { language: "../../x", segments: [{ id: "a", text: "x" }] } }),
    )))).toThrowError(OrchestrationError);
  });

  it("accepts runtime.tts_bridge_argv (packaged self-bridge mode)", () => {
    const req = makeRequest({
      runtime: { ...RUNTIME, tts_bridge_argv: [process.execPath, "--flag"] },
    });
    const r = parseGenerateRequest(parseRequestJson(JSON.stringify(req)));
    expect(r.runtime.tts_bridge_argv).toEqual(
      [process.execPath, "--flag"]);
  });

  it("rejects malformed runtime.tts_bridge_argv", () => {
    for (const argv of [
      [], ["ok", ""], ["ok", 5], ["a".repeat(3000)],
      Array.from({ length: 40 }, () => "x"), "not-an-array",
    ]) {
      const req = makeRequest({
        runtime: { ...RUNTIME, tts_bridge_argv: argv },
      });
      expect(() => parseGenerateRequest(parseRequestJson(JSON.stringify(req))))
        .toThrowError(OrchestrationError);
    }
  });

  it("accepts optional asset_root and resolves it to an absolute path", () => {
    const r = parseGenerateRequest(parseRequestJson(JSON.stringify(
      makeRequest({ asset_root: "." }),
    )));
    expect(r.asset_root).toBeDefined();
    expect(r.asset_root!.length).toBeGreaterThan(0);
  });

  it("rejects malformed asset_root values", () => {
    for (const asset_root of ["", 5, null, {}]) {
      expect(() => parseGenerateRequest(parseRequestJson(JSON.stringify(
        makeRequest({ asset_root }),
      )))).toThrowError(OrchestrationError);
    }
  });
});

describe("describe-providers request", () => {
  const base = { protocol: "asm-scene-generation", version: 1, runtime: RUNTIME };

  it("accepts minimal request", () => {
    const r = parseDescribeRequest(parseRequestJson(JSON.stringify(base)));
    expect(r.runtime.python_path).toBe(process.execPath);
  });

  it("rejects unknown provider filter shape", () => {
    expect(() => parseDescribeRequest(parseRequestJson(JSON.stringify(
      { ...base, provider: "a b" },
    )))).toThrowError(OrchestrationError);
    expect(() => parseDescribeRequest(parseRequestJson(JSON.stringify(
      { ...base, provider: "../x" },
    )))).toThrowError(OrchestrationError);
  });
});

describe("error kind mapping (in-process)", () => {
  const dir = () => mkdtempSync(join(tmpdir(), "asm-orch-"));

  it("missing scene file → invalid_scene_spec", async () => {
    const d = dir();
    try {
      const req = makeRequest({
        scene_spec_path: join(d, "nope.json"),
        output_dir: join(d, "pkg"),
      });
      const kind = await generateNarratedScene(
        parseGenerateRequest(parseRequestJson(JSON.stringify(req))),
        { adapterFactory: fakeFactory },
      ).then(() => "unexpected-ok", (e) => kindOf(e));
      expect(kind).toBe("invalid_scene_spec");
    } finally {
      rmSync(d, { recursive: true, force: true });
    }
  });

  it("malformed SceneSpec → invalid_scene_spec", async () => {
    const d = dir();
    try {
      writeFileSync(join(d, "bad.json"), "{\"format\":\"Nope\"}");
      const req = makeRequest({
        scene_spec_path: join(d, "bad.json"),
        output_dir: join(d, "pkg"),
      });
      const kind = await generateNarratedScene(
        parseGenerateRequest(parseRequestJson(JSON.stringify(req))),
        { adapterFactory: fakeFactory },
      ).then(() => "unexpected-ok", (e) => kindOf(e));
      expect(kind).toBe("invalid_scene_spec");
    } finally {
      rmSync(d, { recursive: true, force: true });
    }
  });

  it("sync plan binding to unknown beat → invalid_sync_plan (pre-TTS)", async () => {
    const d = dir();
    try {
      const spec = mutate((m) => { m.scene_id = "orch_sync"; m.duration_sec = 1; });
      writeFileSync(join(d, "spec.json"), JSON.stringify(spec));
      writeFileSync(join(d, "plan.json"), JSON.stringify({
        format: "ASMNarrationSyncPlan", version: 1,
        scene_id: "orch_sync",
        bindings: [{ segment_id: "beat-999", actions: [] }],
      }));
      const req = makeRequest({
        scene_spec_path: join(d, "spec.json"),
        sync_plan_path: join(d, "plan.json"),
        output_dir: join(d, "pkg"),
      });
      const kind = await generateNarratedScene(
        parseGenerateRequest(parseRequestJson(JSON.stringify(req))),
        { adapterFactory: fakeFactory },
      ).then(() => "unexpected-ok", (e) => kindOf(e));
      expect(kind).toBe("invalid_sync_plan");
    } finally {
      rmSync(d, { recursive: true, force: true });
    }
  });

  it("sync plan with narration pin → invalid_sync_plan", async () => {
    const d = dir();
    try {
      const spec = mutate((m) => { m.scene_id = "orch_pin"; m.duration_sec = 1; });
      writeFileSync(join(d, "spec.json"), JSON.stringify(spec));
      writeFileSync(join(d, "plan.json"), JSON.stringify({
        format: "ASMNarrationSyncPlan", version: 1,
        scene_id: "orch_pin",
        narration_sha256: "0".repeat(64),
        bindings: [],
      }));
      const req = makeRequest({
        scene_spec_path: join(d, "spec.json"),
        sync_plan_path: join(d, "plan.json"),
        output_dir: join(d, "pkg"),
      });
      const kind = await generateNarratedScene(
        parseGenerateRequest(parseRequestJson(JSON.stringify(req))),
        { adapterFactory: fakeFactory },
      ).then(() => "unexpected-ok", (e) => kindOf(e));
      expect(kind).toBe("invalid_sync_plan");
    } finally {
      rmSync(d, { recursive: true, force: true });
    }
  });

  it("unknown provider id → unsupported_capability", async () => {
    const d = dir();
    try {
      const spec = mutate((m) => { m.scene_id = "orch_prov"; m.duration_sec = 1; });
      writeFileSync(join(d, "spec.json"), JSON.stringify(spec));
      const req = makeRequest({
        scene_spec_path: join(d, "spec.json"),
        output_dir: join(d, "pkg"),
        tts: { provider: "no-such-tts", voice: "v" },
      });
      // default factory: the real provider registry (no injection) —
      // unknown ids are rejected before any provider call is made.
      const kind = await generateNarratedScene(
        parseGenerateRequest(parseRequestJson(JSON.stringify(req))),
      ).then(() => "unexpected-ok", (e) => kindOf(e));
      expect(kind).toBe("unsupported_capability");
    } finally {
      rmSync(d, { recursive: true, force: true });
    }
  });

  it("word precision on segment-only adapter → unsupported_capability", async () => {
    const d = dir();
    try {
      const spec = mutate((m) => { m.scene_id = "orch_prec"; m.duration_sec = 1; });
      writeFileSync(join(d, "spec.json"), JSON.stringify(spec));
      const req = makeRequest({
        scene_spec_path: join(d, "spec.json"),
        output_dir: join(d, "pkg"),
        tts: { provider: "ms-edge-tts", voice: "v", precision: "word" },
      });
      const kind = await generateNarratedScene(
        parseGenerateRequest(parseRequestJson(JSON.stringify(req))),
        { adapterFactory: fakeFactory },
      ).then(() => "unexpected-ok", (e) => kindOf(e));
      expect(kind).toBe("unsupported_capability");
    } finally {
      rmSync(d, { recursive: true, force: true });
    }
  });

  it("unavailable adapter → provider_unavailable", async () => {
    const d = dir();
    try {
      const spec = mutate((m) => { m.scene_id = "orch_avail"; m.duration_sec = 1; });
      writeFileSync(join(d, "spec.json"), JSON.stringify(spec));
      const req = makeRequest({
        scene_spec_path: join(d, "spec.json"),
        output_dir: join(d, "pkg"),
      });
      class DownAdapter extends FakeTtsAdapter {
        override describeAvailability() {
          return { available: false, reason: "missing_model" };
        }
      }
      const kind = await generateNarratedScene(
        parseGenerateRequest(parseRequestJson(JSON.stringify(req))),
        { adapterFactory: () => new DownAdapter() },
      ).then(() => "unexpected-ok", (e) => kindOf(e));
      expect(kind).toBe("provider_unavailable");
    } finally {
      rmSync(d, { recursive: true, force: true });
    }
  });
});

// ── CLI contract: exit codes + clean stdout (no tools needed) ────────

function runCli(
  cli: string, request: unknown,
): Promise<{ code: number | null; stdout: string; stderr: string }> {
  return new Promise((resolveP, reject) => {
    const child = spawn(process.execPath, [tsxCli, cli, "--request", "-"], {
      cwd: repoRoot, stdio: ["pipe", "pipe", "pipe"],
    });
    let stdout = "", stderr = "";
    child.stdout.on("data", (d) => (stdout += d));
    child.stderr.on("data", (d) => (stderr += d));
    child.on("error", reject);
    child.on("close", (code) => resolveP({ code, stdout, stderr }));
    child.stdin.end(typeof request === "string" ? request : JSON.stringify(request));
  });
}

describe("CLI protocol contract", () => {
  it("malformed JSON → exit 10, single JSON error on stdout", async () => {
    const r = await runCli(genCli, "{not json");
    expect(r.code).toBe(10);
    const out = JSON.parse(r.stdout);
    expect(out.status).toBe("error");
    expect(out.error.kind).toBe("invalid_request");
    // stdout must be ONLY the result object
    expect(r.stdout.trim().split("\n")).toHaveLength(1);
  }, 30000);

  it("wrong version → exit 10", async () => {
    const r = await runCli(genCli, makeRequest({ version: 99 }));
    expect(r.code).toBe(10);
    expect(JSON.parse(r.stdout).error.kind).toBe("invalid_request");
  }, 30000);

  it("unknown provider → exit 13", async () => {
    const d = mkdtempSync(join(tmpdir(), "asm-cli-"));
    try {
      const spec = mutate((m) => { m.scene_id = "cli_prov"; m.duration_sec = 1; });
      const specPath = join(d, "spec.json");
      writeFileSync(specPath, JSON.stringify(spec));
      const r = await runCli(genCli, makeRequest({
        scene_spec_path: specPath,
        output_dir: join(d, "pkg"),
        tts: { provider: "bad-provider", voice: "v" },
      }));
      expect(r.code).toBe(13);
      expect(JSON.parse(r.stdout).error.kind).toBe("unsupported_capability");
    } finally {
      rmSync(d, { recursive: true, force: true });
    }
  }, 30000);

  it("invalid scene file → exit 11", async () => {
    const d = mkdtempSync(join(tmpdir(), "asm-cli-"));
    try {
      writeFileSync(join(d, "spec.json"), "{]");
      const r = await runCli(genCli, makeRequest({
        scene_spec_path: join(d, "spec.json"),
        output_dir: join(d, "pkg"),
      }));
      expect(r.code).toBe(11);
      expect(JSON.parse(r.stdout).error.kind).toBe("invalid_scene_spec");
    } finally {
      rmSync(d, { recursive: true, force: true });
    }
  }, 30000);

  it("describe-providers: envelope errors → exit 10", async () => {
    const r = await runCli(describeCli, { protocol: "nope" });
    expect(r.code).toBe(10);
  }, 30000);

  it("missing --request flag → exit 2", async () => {
    const r = await new Promise<{ code: number | null }>((res, rej) => {
      const child = spawn(process.execPath, [tsxCli, genCli], { cwd: repoRoot });
      child.on("error", rej);
      child.on("close", (code) => res({ code }));
      child.stdout.on("data", () => undefined);
      child.stderr.on("data", () => undefined);
    });
    expect(r.code).toBe(2);
  }, 30000);
});

// ── Full pipeline (needs real capture + ffmpeg) ──────────────────────

describe.skipIf(!hasTools)("end-to-end with fake adapter", () => {
  it("produces a valid AnimatedScenePackage v2", async () => {
    const d = mkdtempSync(join(tmpdir(), "asm-orch-e2e-"));
    try {
      const spec = mutate((m) => {
        m.scene_id = "orch_e2e";
        m.canvas = { width: 320, height: 240 };
        m.fps = 24;
        m.duration_sec = 0.9;
        m.animations = [];
      });
      const specPath = join(d, "spec.json");
      writeFileSync(specPath, JSON.stringify(spec));
      const outDir = join(d, "pkg");
      const req = parseGenerateRequest(parseRequestJson(JSON.stringify(
        makeRequest({
          scene_spec_path: specPath,
          output_dir: outDir,
          runtime: RUNTIME,
        }),
      )));
      const phases: string[] = [];
      const res = await generateNarratedScene(req, {
        adapterFactory: fakeFactory,
        onProgress: (e) => phases.push(e.phase),
      });
      expect(res.status).toBe("ok");
      expect(res.scene_id).toBe("orch_e2e");
      expect(res.precision).toBe("segment");
      expect(res.segment_count).toBe(2);
      expect(phases[0]).toBe("validate_scene");
      expect(phases).toContain("capture_frames");
      expect(phases.at(-1)).toBe("complete");

      // Consumer-side: the exported package must pass independent inspection.
      const insp = inspectAnimatedScenePackageV2(outDir);
      expect(insp.version).toBe(2);
      expect(insp.narratedCount).toBe(1);
      expect(insp.scenes[0]?.narration?.audio).toMatch(/^narration\//);
      // workspace cleaned
      expect(existsSync(`${outDir}.workspace`)).toBe(false);
    } finally {
      rmSync(d, { recursive: true, force: true });
    }
  }, 120000);
});
