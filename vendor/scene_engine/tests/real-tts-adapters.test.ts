/**
 * Phase 8D1 — real TTS provider adapter tests.
 *
 * Layers:
 *  1. Pure: WAV/PCM helpers, capability declarations, voice resolution,
 *     availability diagnostics. No python, no ffmpeg, no network.
 *  2. FFmpeg-gated (ASM_SCENE_FFMPEG): PCM assembly, word offset math,
 *     inter-segment pauses, invalid word rejection — all with synthetic
 *     provider WAVs written by this suite (no provider calls).
 *  3. Bridge-gated (ASM_TTS_PYTHON): malformed input / unknown provider /
 *     missing field handling through the real python bridge process.
 *  4. Real-provider gated:
 *     ASM_ENABLE_EDGE_TTS_REAL=1   → live Edge synthesis (network, no key)
 *     ASM_ENABLE_KOKORO_REAL=1     → live Kokoro synthesis (local models)
 *     plus ASM_TTS_PYTHON + ASM_SCENE_FFMPEG + ASM_SCENE_FFPROBE.
 *     Kokoro assets resolve via KOKORO_MODEL_PATH / KOKORO_VOICES_PATH.
 */

import { existsSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterAll, describe, expect, it } from "vitest";

import {
  KokoroOnnxTtsAdapter,
  KOKORO_VOICES,
  MicrosoftEdgeTtsAdapter,
  NarrationAdapterError,
  compileNarrationSync,
  generateNarrationFromTts,
  validateNarrationSyncPlan,
  validateNarrationTiming,
  verifyNarrationAudioAttachment,
  type NarrationScript,
} from "../src/index.js";
import { assembleNarration } from "../src/narration/adapters/real/assemble.js";
import {
  PCM_RATE_HZ,
  pcmDurationMs,
  silencePcm,
  wavS16,
} from "../src/narration/adapters/real/pcm.js";
import { runTtsBridge } from "../src/narration/adapters/real/python-bridge.js";
import { baseSpec } from "./helpers.js";

const FFMPEG = process.env.ASM_SCENE_FFMPEG ?? "";
const FFPROBE = process.env.ASM_SCENE_FFPROBE ?? "";
const PYTHON = process.env.ASM_TTS_PYTHON ?? "";
const KOKORO_MODEL = process.env.KOKORO_MODEL_PATH ?? "";
const KOKORO_VOICES_BIN = process.env.KOKORO_VOICES_PATH ?? "";
const EDGE_REAL = process.env.ASM_ENABLE_EDGE_TTS_REAL === "1";
const KOKORO_REAL = process.env.ASM_ENABLE_KOKORO_REAL === "1";

const hasFfmpeg = FFMPEG.length > 0 && existsSync(FFMPEG);
const hasFfprobe = FFPROBE.length > 0 && existsSync(FFPROBE);
const hasPython = PYTHON.length > 0 && existsSync(PYTHON);
const hasKokoroAssets =
  KOKORO_MODEL.length > 0 &&
  KOKORO_VOICES_BIN.length > 0 &&
  existsSync(KOKORO_MODEL) &&
  existsSync(KOKORO_VOICES_BIN);

const tmps: string[] = [];
afterAll(() => {
  for (const d of tmps) rmSync(d, { recursive: true, force: true });
});
function tmpDir(tag: string): string {
  const d = mkdtempSync(join(tmpdir(), `asm-8d1-${tag}-`));
  tmps.push(d);
  return d;
}

function issueCodes(e: unknown): string[] {
  if (e instanceof NarrationAdapterError) return e.issues.map((i) => i.code);
  return [];
}

function script(language?: string): NarrationScript {
  return {
    scene_id: "scene-8d1",
    ...(language ? { language } : {}),
    segments: [
      { id: "beat-001", text: "The proposal is drafted." },
      { id: "beat-002", text: "It is then put to a vote." },
      { id: "beat-003", text: "Finally, it becomes law." },
    ],
  };
}

// ------------------------------------------------------------------
// 1. Pure tests — no external tools.
// ------------------------------------------------------------------

describe("pcm/wav helpers", () => {
  it("wavS16 emits a canonical 44-byte RIFF header", () => {
    const pcm = silencePcm(100); // 2400 frames * 2 bytes
    const wav = wavS16(pcm);
    expect(wav.subarray(0, 4).toString("ascii")).toBe("RIFF");
    expect(wav.subarray(8, 12).toString("ascii")).toBe("WAVE");
    expect(wav.readUInt32LE(24)).toBe(PCM_RATE_HZ);
    expect(wav.readUInt16LE(34)).toBe(16);
    expect(wav.length).toBe(44 + pcm.length);
  });

  it("pcmDurationMs is exact for s16le mono", () => {
    const oneSecond = silencePcm(1000);
    expect(oneSecond.length).toBe(PCM_RATE_HZ * 2);
    expect(pcmDurationMs(oneSecond)).toBeCloseTo(1000, 6);
  });

  it("silencePcm is all zeros and deterministic", () => {
    const a = silencePcm(250);
    const b = silencePcm(250);
    expect(a.equals(b)).toBe(true);
    expect(a.every((x) => x === 0)).toBe(true);
  });
});

describe("capability declarations", () => {
  const edge = new MicrosoftEdgeTtsAdapter({
    pythonPath: PYTHON || "x",
    ffmpegPath: FFMPEG || "x",
  });
  const kokoro = new KokoroOnnxTtsAdapter({
    pythonPath: PYTHON || "x",
    ffmpegPath: FFMPEG || "x",
    modelPath: KOKORO_MODEL || "x",
    voicesPath: KOKORO_VOICES_BIN || "x",
  });

  it("edge declares online + word timing; kokoro declares offline segment-only", () => {
    expect(edge.capabilities.supports_word_timestamps).toBe(true);
    expect(edge.capabilities.requires_network).toBe(true);
    expect(kokoro.capabilities.supports_word_timestamps).toBe(false);
    expect(kokoro.capabilities.requires_network).toBe(false);
    expect(kokoro.capabilities.supports_segment_timestamps).toBe(true);
  });

  it("kokoro word precision fails before any provider invocation", async () => {
    try {
      await generateNarrationFromTts(
        kokoro, { script: script(), timing: "word" }, { ffprobePath: "x" });
      expect.unreachable();
    } catch (e) {
      expect(issueCodes(e)).toContain("NARRATION_ADAPTER_UNSUPPORTED_CAPABILITY");
    }
  });

  it("kokoro rejects languages outside the audited registry", async () => {
    try {
      await generateNarrationFromTts(
        kokoro,
        { script: script("fr-FR"), timing: "segment" },
        { ffprobePath: "x" },
      );
      expect.unreachable();
    } catch (e) {
      expect(issueCodes(e)).toContain("NARRATION_ADAPTER_UNSUPPORTED_LANGUAGE");
    }
  });

  it("kokoro registry mirrors the audited source (13 voices)", () => {
    expect(KOKORO_VOICES.length).toBe(13);
    expect(KOKORO_VOICES.map((v) => v.voice_id)).toContain("pf_dora");
    expect(KOKORO_VOICES.map((v) => v.voice_id)).toContain("af_heart");
  });

  it("kokoro unknown voice id is rejected deterministically", async () => {
    try {
      await kokoro.synthesize(
        { script: script(), timing: "segment", voice_id: "nope_123" });
      expect.unreachable();
    } catch (e) {
      expect(issueCodes(e)).toContain("NARRATION_ADAPTER_INVALID_RESULT");
      expect(String(e)).not.toMatch(/[A-Z]:\\/);
    }
  });

  it("edge missing voice_id is rejected deterministically", async () => {
    try {
      await edge.synthesize({ script: script(), timing: "word" });
      expect.unreachable();
    } catch (e) {
      expect(issueCodes(e)).toContain("NARRATION_ADAPTER_INVALID_RESULT");
    }
  });

  it("availability diagnostics expose reason classes, not paths", () => {
    const missing = new KokoroOnnxTtsAdapter({
      pythonPath: "/definitely/missing/python",
      ffmpegPath: "x",
      modelPath: "/definitely/missing/model.onnx",
      voicesPath: "/definitely/missing/voices.bin",
    });
    const a = missing.describeAvailability();
    expect(a.available).toBe(false);
    if (!a.available) expect(a.reason).toBe("missing_python_dependency");
    const edgeMissing = new MicrosoftEdgeTtsAdapter({
      pythonPath: "/definitely/missing/python",
      ffmpegPath: "x",
    });
    expect(edgeMissing.describeAvailability().available).toBe(false);
  });
});

// ------------------------------------------------------------------
// 2. FFmpeg-gated assembly tests — synthetic provider WAVs, no network.
// ------------------------------------------------------------------

describe("narration assembly (synthetic provider audio)", () => {
  it.runIf(hasFfmpeg)(
    "segment windows derive from decoded frames; words are offset", async () => {
      const d = tmpDir("asm");
      // Two segments: 500ms + 750ms of silence → exact windows.
      const f1 = join(d, "s1.wav");
      const f2 = join(d, "s2.wav");
      writeFileSync(f1, wavS16(silencePcm(500)));
      writeFileSync(f2, wavS16(silencePcm(750)));
      const r = await assembleNarration({
        ffmpegPath: FFMPEG,
        workDir: d,
        timeoutMs: 30000,
        interSegmentPauseMs: 0,
        requireWords: true,
        segments: [
          {
            id: "a", audio: f1, ext: "wav",
            words: [{ text: "coração", start_ms: 10, end_ms: 210 }],
          },
          {
            id: "b", audio: f2, ext: "wav",
            words: [{ text: "sangue.", start_ms: 100, end_ms: 400 }],
          },
        ],
      });
      expect(r.timing.unit).toBe("milliseconds");
      const [s1, s2] = r.timing.segments;
      expect(s1?.start).toBe(0);
      expect(s1?.end).toBeCloseTo(500, 3);
      expect(s2?.start).toBeCloseTo(500, 3);
      expect(s2?.end).toBeCloseTo(1250, 3);
      // Word offset by decoded segment start (Unicode preserved).
      expect(s2?.words?.[0]?.text).toBe("sangue.");
      expect(s2?.words?.[0]?.start).toBeCloseTo(600, 3);
      expect(r.timing.duration).toBeCloseTo(1250, 3);
      // Segment intermediates removed; final wav exists.
      expect(existsSync(f1)).toBe(false);
      expect(existsSync(join(d, "narration.wav"))).toBe(true);
    },
  );

  it.runIf(hasFfmpeg)(
    "explicit inter-segment pause contributes to the timing domain", async () => {
      const d = tmpDir("pause");
      writeFileSync(join(d, "s1.wav"), wavS16(silencePcm(400)));
      writeFileSync(join(d, "s2.wav"), wavS16(silencePcm(400)));
      const r = await assembleNarration({
        ffmpegPath: FFMPEG,
        workDir: d,
        timeoutMs: 30000,
        interSegmentPauseMs: 200,
        requireWords: false,
        segments: [
          { id: "a", audio: join(d, "s1.wav"), ext: "wav" },
          { id: "b", audio: join(d, "s2.wav"), ext: "wav" },
        ],
      });
      expect(r.timing.segments[1]?.start).toBeCloseTo(600, 3);
      expect(r.timing.duration).toBeCloseTo(1000, 3);
    },
  );

  it.runIf(hasFfmpeg)(
    "word beyond segment audio by > tolerance is rejected", async () => {
      const d = tmpDir("badword");
      writeFileSync(join(d, "s1.wav"), wavS16(silencePcm(300)));
      try {
        await assembleNarration({
          ffmpegPath: FFMPEG,
          workDir: d,
          timeoutMs: 30000,
          interSegmentPauseMs: 0,
          requireWords: true,
          segments: [{
            id: "a", audio: join(d, "s1.wav"), ext: "wav",
            words: [{ text: "x", start_ms: 0, end_ms: 900 }],
          }],
        });
        expect.unreachable();
      } catch (e) {
        expect(issueCodes(e)).toContain("NARRATION_ADAPTER_WORD_TIMING_INVALID");
      }
    },
  );

  it.runIf(hasFfmpeg)(
    "missing required word list is rejected", async () => {
      const d = tmpDir("nowords");
      writeFileSync(join(d, "s1.wav"), wavS16(silencePcm(300)));
      try {
        await assembleNarration({
          ffmpegPath: FFMPEG,
          workDir: d,
          timeoutMs: 30000,
          interSegmentPauseMs: 0,
          requireWords: true,
          segments: [{ id: "a", audio: join(d, "s1.wav"), ext: "wav" }],
        });
        expect.unreachable();
      } catch (e) {
        expect(issueCodes(e)).toContain("NARRATION_ADAPTER_INVALID_RESULT");
      }
    },
  );
});

// ------------------------------------------------------------------
// 3. Bridge robustness (needs python, no provider calls).
// ------------------------------------------------------------------

describe("python bridge boundary", () => {
  it.runIf(hasPython)("unknown provider → sanitized structured failure", async () => {
    const d = tmpDir("bridge");
    // Unknown provider names are a clean structured error, not a traceback.
    try {
      await runTtsBridge(
        {
          provider: "bogus" as "edge",
          voice: "x",
          work_dir: d,
          segments: [{ id: "s", text: "t" }],
        },
        { pythonPath: PYTHON, timeoutMs: 60000 },
      );
      expect.unreachable();
    } catch (e) {
      const codes = issueCodes(e);
      expect(codes).toContain("NARRATION_ADAPTER_INVALID_RESULT");
      expect(String(e)).not.toMatch(/Traceback/);
    }
  }, 90_000);

  it("missing python executable → sanitized provider error", async () => {
    try {
      await runTtsBridge(
        {
          provider: "edge",
          voice: "x",
          work_dir: tmpDir("nopy"),
          segments: [{ id: "s", text: "t" }],
        },
        { pythonPath: "/definitely/missing/python", timeoutMs: 5000 },
      );
      expect.unreachable();
    } catch (e) {
      expect(issueCodes(e)).toContain("NARRATION_ADAPTER_PROVIDER_ERROR");
      expect(String(e)).not.toContain("/definitely/missing");
    }
  });

  it("abort before invocation → ABORTED", async () => {
    const ac = new AbortController();
    ac.abort();
    try {
      await runTtsBridge(
        {
          provider: "edge",
          voice: "x",
          work_dir: tmpDir("abort"),
          segments: [{ id: "s", text: "t" }],
        },
        { pythonPath: PYTHON || "x", timeoutMs: 5000, signal: ac.signal },
      );
      expect.unreachable();
    } catch (e) {
      expect(issueCodes(e)).toContain("NARRATION_ADAPTER_ABORTED");
    }
  });
});

// ------------------------------------------------------------------
// 4. Real provider gates — never run in the default suite.
// ------------------------------------------------------------------

function syncPlanFor(narrationHash: string) {
  return {
    format: "ASMNarrationSyncPlan",
    version: 1,
    scene_id: "scene-8d1",
    narration_sha256: narrationHash,
    bindings: [
      {
        segment_id: "beat-001",
        actions: [{ target: "t1", effect: "fade_in" as const }],
      },
      {
        segment_id: "beat-003",
        actions: [{ target: "t2", effect: "fade_in" as const }],
      },
    ],
  };
}

function syncSpec() {
  const spec = baseSpec();
  spec.scene_id = "scene-8d1";
  spec.elements.push({
    id: "t2", type: "text", role: "body", content: "Law", align: "left",
  });
  return spec;
}

describe.runIf(EDGE_REAL && hasPython && hasFfmpeg && hasFfprobe)(
  "edge real provider",
  () => {
    it("pt-BR word-precision pipeline + word_span sync", async () => {
      const d = tmpDir("edge");
      const adapter = new MicrosoftEdgeTtsAdapter({
        pythonPath: PYTHON, ffmpegPath: FFMPEG,
      });
      const res = await generateNarrationFromTts(
        adapter,
        {
          script: {
            scene_id: "scene-8d1",
            language: "pt-BR",
            segments: [
              { id: "beat-001", text: "O coração bombeia o sangue." },
              { id: "beat-002", text: "O sangue leva oxigênio." },
            ],
          },
          timing: "word",
          voice_id: "pt-BR-FranciscaNeural",
        },
        { ffprobePath: FFPROBE, persistTo: join(d, "edge-ptbr.wav") },
        { adapterOptions: { workDir: join(d, "work") } },
      );
      expect(res.timing.segments.length).toBe(2);
      expect(res.timing.segments[0]?.words?.length ?? 0).toBeGreaterThan(0);
      const v = validateNarrationTiming(res.timing);
      expect(v.ok).toBe(true);
      const verify = await verifyNarrationAudioAttachment(
        res.attachment, res.timing, res.audio.path, FFPROBE);
      expect(verify.ok).toBe(true);
      expect(res.duration.status).not.toBe("MISMATCH");

      // word_span proof: real provider word timing drives an animation.
      const { sha256NarrationTiming } = await import("../src/index.js");
      const words = res.timing.segments[0]?.words ?? [];
      const plan = {
        format: "ASMNarrationSyncPlan",
        version: 1,
        scene_id: "scene-8d1",
        narration_sha256: sha256NarrationTiming(res.timing),
        bindings: [{
          segment_id: "beat-001",
          actions: [{
            target: "t1", effect: "fade_in" as const,
            mode: "word_span" as const,
            word_start_index: 0,
            word_end_index: Math.min(1, words.length - 1),
          }],
        }],
      };
      const pv = validateNarrationSyncPlan(plan);
      expect(pv.ok).toBe(true);
      if (pv.ok) {
        const sync = compileNarrationSync(syncSpec(), res.timing, pv.value);
        expect(sync.actions.length).toBe(1);
        expect(sync.actions[0]?.start_ms).toBe(words[0]?.start_ms);
      }
    }, 180_000);
  },
);

describe.runIf(KOKORO_REAL && hasPython && hasFfmpeg && hasFfprobe && hasKokoroAssets)(
  "kokoro real provider",
  () => {
    it("en-US segment-precision pipeline (no fabricated words)", async () => {
      const d = tmpDir("kokoro");
      const adapter = new KokoroOnnxTtsAdapter({
        pythonPath: PYTHON, ffmpegPath: FFMPEG,
        modelPath: KOKORO_MODEL, voicesPath: KOKORO_VOICES_BIN,
      });
      const res = await generateNarrationFromTts(
        adapter,
        {
          script: script("en-us"),
          timing: "segment",
          voice_id: "kokoro:af_heart",
        },
        { ffprobePath: FFPROBE, persistTo: join(d, "kokoro-enus.wav") },
        { adapterOptions: { workDir: join(d, "work"), timeoutMs: 300_000 } },
      );
      expect(res.timing.segments.length).toBe(3);
      expect(res.timing.segments.every((s) => s.words === undefined)).toBe(true);
      const v = validateNarrationTiming(res.timing);
      expect(v.ok).toBe(true);
      const verify = await verifyNarrationAudioAttachment(
        res.attachment, res.timing, res.audio.path, FFPROBE);
      expect(verify.ok).toBe(true);
      expect(res.duration.status).not.toBe("MISMATCH");

      // Segment-level sync binding compiles.
      const { sha256NarrationTiming } = await import("../src/index.js");
      const plan = syncPlanFor(sha256NarrationTiming(res.timing));
      const pv = validateNarrationSyncPlan(plan);
      expect(pv.ok).toBe(true);
      if (pv.ok) {
        const sync = compileNarrationSync(syncSpec(), res.timing, pv.value);
        expect(sync.actions.length).toBe(2);
      }
    }, 600_000);
  },
);
