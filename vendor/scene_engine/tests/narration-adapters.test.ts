import { spawnSync } from "node:child_process";
import {
  existsSync,
  mkdtempSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { afterAll, describe, expect, it } from "vitest";

import {
  attachNarrationFromAlignment,
  canonicalizeNarrationScript,
  compileNarrationSync,
  compileTimeline,
  generateNarrationFromTts,
  NarrationAdapterError,
  normalizeProviderTiming,
  requireNarrationScript,
  sha256NarrationScript,
  sha256NarrationTiming,
  validateNarrationSyncPlan,
  validateNarrationTiming,
  type NarrationAlignmentAdapter,
  type NarrationScript,
  type NarrationTtsAdapter,
  type ProviderTimingResult,
  type TtsProviderResult,
} from "../src/index.js";
import { baseSpec } from "./helpers.js";

const FFPROBE = process.env.ASM_SCENE_FFPROBE ?? "";
const hasFfprobe = FFPROBE.length > 0;

const tmps: string[] = [];
afterAll(() => {
  for (const d of tmps) rmSync(d, { recursive: true, force: true });
});
function tmpDir(tag: string): string {
  const d = mkdtempSync(join(tmpdir(), `asm-8d-${tag}-`));
  tmps.push(d);
  return d;
}

/** Deterministic PCM-s16le mono WAV (integer-ms duration, exact). */
function writeWav(path: string, ms: number, rate = 48000): void {
  const frames = Math.round((ms * rate) / 1000);
  const dataLen = frames * 2;
  const buf = Buffer.alloc(44 + dataLen);
  buf.write("RIFF", 0); buf.writeUInt32LE(36 + dataLen, 4); buf.write("WAVE", 8);
  buf.write("fmt ", 12); buf.writeUInt32LE(16, 16); buf.writeUInt16LE(1, 20);
  buf.writeUInt16LE(1, 22); buf.writeUInt32LE(rate, 24);
  buf.writeUInt32LE(rate * 2, 28); buf.writeUInt16LE(2, 32);
  buf.writeUInt16LE(16, 34); buf.write("data", 36); buf.writeUInt32LE(dataLen, 40);
  // deterministic quiet tone
  for (let i = 0; i < frames; i++) {
    buf.writeInt16LE(Math.round(9000 * Math.sin((2 * Math.PI * 220 * i) / rate)), 44 + i * 2);
  }
  writeFileSync(path, buf);
}

function script(over: Partial<NarrationScript> = {}): NarrationScript {
  return {
    scene_id: "scene_8d",
    language: "en-US",
    segments: [
      { id: "beat-001", text: "The proposal is drafted." },
      { id: "beat-002", text: "It is then put to a vote." },
      { id: "beat-003", text: "Finally, it becomes law." },
    ],
    ...over,
  };
}

const issueCodes = (e: unknown): string[] => {
  expect(e).toBeInstanceOf(NarrationAdapterError);
  return (e as NarrationAdapterError).issues.map((i) => i.code);
};

/** TEST-ONLY deterministic mock TTS adapter — emits tone WAV, not speech. */
const mockTts: NarrationTtsAdapter<{ outDir: string }> = {
  adapter_id: "mock-tone-tts",
  adapter_version: "0.1.0-test",
  capabilities: {
    supports_tts: true,
    supports_segment_timestamps: true,
    supports_word_timestamps: true,
    supported_languages: ["en-US", "pt-BR"],
    returns_encoded_audio: true,
  },
  async synthesize(request, opts) {
    const dir = opts?.adapterOptions?.outDir;
    if (!dir) throw new Error("mock requires outDir");
    let t = 0;
    const segments = request.script.segments.map((s) => {
      const words = s.text.trim().split(/\s+/);
      const start = t;
      const w = words.map((wtext, i) => ({
        text: wtext, start: start + i * 150, end: start + i * 150 + 150,
      }));
      t += words.length * 150 + 100;
      const r = { segment_id: s.id, start, end: t, words: w };
      t += 120; // deterministic inter-segment gap
      return r;
    });
    const duration = t - 120 + 300; // trailing silence
    const path = join(dir, "mock-tts.wav");
    writeWav(path, duration);
    return {
      audio: { kind: "file", path, ownership: "adapter_temporary" },
      timing: { unit: "milliseconds", duration, segments },
      diagnostics: { provider: "mock", deterministic: true },
    };
  },
};

/** TEST-ONLY deterministic mock alignment adapter — even segment splits. */
const mockAligner: NarrationAlignmentAdapter<{ durationMs: number }> = {
  adapter_id: "mock-even-aligner",
  adapter_version: "0.1.0-test",
  capabilities: {
    supports_alignment: true,
    supports_segment_timestamps: true,
    supports_word_timestamps: true,
  },
  async align(request, opts) {
    const total = opts?.adapterOptions?.durationMs ?? 1000;
    const n = request.script.segments.length;
    const segments = request.script.segments.map((s, i) => {
      const start = Math.round((total * i) / n);
      const end = Math.round((total * (i + 1)) / n);
      const words = s.text.trim().split(/\s+/);
      return {
        segment_index: i,
        start, end,
        words: words.map((wtext, j) => ({
          text: wtext,
          start: Math.round(start + ((end - start) * j) / words.length),
          end: Math.round(start + ((end - start) * (j + 1)) / words.length),
        })),
      };
    });
    return { timing: { unit: "milliseconds", duration: total, segments } };
  },
};

describe("adapters: NarrationScript", () => {
  it("valid script passes; hash is canonical and order-stable", () => {
    const s = script();
    expect(requireNarrationScript(s)).toBe(s);
    expect(sha256NarrationScript(s)).toMatch(/^[0-9a-f]{64}$/);
    const reordered = {
      segments: s.segments, scene_id: s.scene_id, language: s.language,
    } as NarrationScript;
    expect(canonicalizeNarrationScript(reordered)).toBe(
      canonicalizeNarrationScript(s),
    );
  });

  it("rejects invalid scripts deterministically", () => {
    const bad = (v: unknown) => {
      try {
        requireNarrationScript(v);
        return [];
      } catch (e) {
        return issueCodes(e);
      }
    };
    expect(bad(null)).toContain("NARRATION_ADAPTER_SCRIPT_INVALID");
    expect(bad({ ...script(), scene_id: "bad id!" }))
      .toContain("NARRATION_ADAPTER_SCRIPT_INVALID");
    expect(bad({ ...script(), segments: [] }))
      .toContain("NARRATION_ADAPTER_SCRIPT_INVALID");
    expect(bad({ ...script(), language: "!!!" }))
      .toContain("NARRATION_ADAPTER_SCRIPT_INVALID");
    expect(
      bad({
        ...script(),
        segments: [
          { id: "a", text: "x" },
          { id: "a", text: "y" },
        ],
      }),
    ).toContain("NARRATION_ADAPTER_SCRIPT_INVALID");
    expect(bad({ ...script(), segments: [{ id: "a", text: "  " }] }))
      .toContain("NARRATION_ADAPTER_SCRIPT_INVALID");
  });
});

describe("adapters: normalization (pure)", () => {
  const s = script();
  const mkSeg = (i: number, start: number, end: number, extra = {}) => ({
    segment_id: `beat-00${i + 1}`, start, end, ...extra,
  });

  it("seconds → ms quantization, order restored, script text preserved", () => {
    const r = normalizeProviderTiming(
      {
        unit: "seconds",
        duration: 3.4,
        segments: [
          mkSeg(2, 1.6, 3.0),
          mkSeg(0, 0.0, 0.7),
          mkSeg(1, 0.8, 1.5),
        ],
      },
      s,
    );
    expect(r.duration_ms).toBe(3400);
    expect(r.segments.map((x) => x.id)).toEqual(["beat-001", "beat-002", "beat-003"]);
    expect(r.segments[0]).toMatchObject({ start_ms: 0, end_ms: 700, text: "The proposal is drafted." });
    // provider ordering is normalized to timing order
    expect(validateNarrationTiming({ format: "ASMNarrationTiming", version: 1, ...r }).ok).toBe(true);
  });

  it("samples unit requires rate; milliseconds pass through", () => {
    const r = normalizeProviderTiming(
      {
        unit: "samples", sample_rate_hz: 48000,
        segments: [mkSeg(0, 0, 48000), mkSeg(1, 48000, 96000), mkSeg(2, 96000, 144000)],
      }, s,
    );
    expect(r.segments[1]).toMatchObject({ start_ms: 1000, end_ms: 2000 });
    try {
      normalizeProviderTiming(
        { unit: "samples", segments: [mkSeg(0, 0, 48000)] }, s,
      );
      expect.unreachable();
    } catch (e) {
      expect(issueCodes(e)).toContain("NARRATION_ADAPTER_UNIT_INVALID");
    }
  });

  it("gaps, leading silence, trailing silence preserved", () => {
    const r = normalizeProviderTiming(
      {
        unit: "milliseconds", duration: 5000,
        segments: [mkSeg(0, 400, 900), mkSeg(1, 1400, 2000), mkSeg(2, 3000, 4000)],
      }, s,
    );
    expect(r.segments[0]!.start_ms).toBe(400); // leading silence preserved
    expect(r.duration_ms).toBe(5000); // trailing silence preserved
    expect(r.segments[1]!.start_ms - r.segments[0]!.end_ms).toBe(500); // gap preserved
  });

  it("word timing normalized; Unicode/punctuation/emoji preserved", () => {
    const pt: NarrationScript = {
      scene_id: "scene_8d", language: "pt-BR",
      segments: [{ id: "s1", text: "O coração bombeia o sangue. ❤️" }],
    };
    const r = normalizeProviderTiming(
      {
        unit: "seconds",
        segments: [{
          segment_id: "s1", start: 0, end: 2.2,
          words: [
            { text: "O", start: 0, end: 0.2 },
            { text: "coração", start: 0.3, end: 0.9 },
            { text: "bombeia", start: 0.9, end: 1.4 },
            { text: "o", start: 1.4, end: 1.55 },
            { text: "sangue.", start: 1.55, end: 2.0 },
            { text: "❤️", start: 2.0, end: 2.2 },
          ],
        }],
      }, pt,
    );
    const w = r.segments[0]!.words!;
    expect(w.map((x) => x.text)).toEqual(["O", "coração", "bombeia", "o", "sangue.", "❤️"]);
    expect(w[1]).toMatchObject({ start_ms: 300, end_ms: 900 });
    expect(validateNarrationTiming({ format: "ASMNarrationTiming", version: 1, ...r }).ok).toBe(true);
  });

  it("segment mapping: explicit ids, explicit index, positional; failures deterministic", () => {
    // index mapping
    const rIdx = normalizeProviderTiming(
      { unit: "milliseconds", segments: [
        { segment_index: 0, start: 0, end: 500 },
        { segment_index: 1, start: 600, end: 1100 },
        { segment_index: 2, start: 1200, end: 1700 },
      ] }, s,
    );
    expect(rIdx.segments.map((x) => x.id)).toEqual(["beat-001", "beat-002", "beat-003"]);
    // positional mapping (no ids, equal count)
    const rPos = normalizeProviderTiming(
      { unit: "milliseconds", segments: [
        { start: 0, end: 500 }, { start: 600, end: 1100 }, { start: 1200, end: 1700 },
      ] }, s,
    );
    expect(rPos.segments[1]!.id).toBe("beat-002");
    const code = (t: ProviderTimingResult) => {
      try { normalizeProviderTiming(t, s); return "OK"; }
      catch (e) { return issueCodes(e)[0]; }
    };
    expect(code({ unit: "milliseconds", segments: [{ start: 0, end: 1 }] }))
      .toBe("NARRATION_ADAPTER_SEGMENT_MAPPING_FAILED"); // ambiguous positional
    expect(code({ unit: "milliseconds", segments: [mkSeg(0, 0, 1), { segment_id: "nope", start: 1, end: 2 }, mkSeg(2, 2, 3)] }))
      .toBe("NARRATION_ADAPTER_SEGMENT_MAPPING_FAILED");
    expect(code({ unit: "milliseconds", segments: [mkSeg(0, 0, 1), mkSeg(0, 1, 2), mkSeg(2, 2, 3)] }))
      .toBe("NARRATION_ADAPTER_SEGMENT_MAPPING_FAILED"); // duplicate mapping
    expect(code({ unit: "milliseconds", segments: [mkSeg(0, 0, 1), { segment_index: 9, start: 1, end: 2 }, mkSeg(2, 2, 3)] }))
      .toBe("NARRATION_ADAPTER_SEGMENT_MAPPING_FAILED");
  });

  it("rejects NaN/negative/end<start/word-out-of-bounds; never repairs", () => {
    const code = (t: ProviderTimingResult) => {
      try { normalizeProviderTiming(t, s); return "OK"; }
      catch (e) { return issueCodes(e)[0]; }
    };
    expect(code({ unit: "milliseconds", segments: [mkSeg(0, -5, 1), mkSeg(1, 1, 2), mkSeg(2, 2, 3)] }))
      .toBe("NARRATION_ADAPTER_TIME_INVALID");
    expect(code({ unit: "milliseconds", segments: [mkSeg(0, Number.NaN, 1), mkSeg(1, 1, 2), mkSeg(2, 2, 3)] }))
      .toBe("NARRATION_ADAPTER_TIME_INVALID");
    expect(code({ unit: "milliseconds", segments: [mkSeg(0, 5, 1), mkSeg(1, 1, 2), mkSeg(2, 2, 3)] }))
      .toBe("NARRATION_ADAPTER_TIME_INVALID");
    expect(code({ unit: "milliseconds", segments: [
      mkSeg(0, 0, 100, { words: [{ text: "x", start: 0, end: 500 }] }),
      mkSeg(1, 100, 200), mkSeg(2, 200, 300),
    ] })).toBe("NARRATION_ADAPTER_WORD_TIMING_INVALID");
  });

  it("same provider result → identical canonical NarrationTiming bytes", () => {
    const t: ProviderTimingResult = {
      unit: "seconds", duration: 1.5,
      segments: [mkSeg(0, 0, 0.4), mkSeg(1, 0.5, 0.9), mkSeg(2, 1.0, 1.4)],
    };
    const a = normalizeProviderTiming(structuredClone(t), s);
    const b = normalizeProviderTiming(structuredClone(t), s);
    const full = (x: typeof a) => ({ format: "ASMNarrationTiming" as const, version: 1 as const, ...x });
    expect(sha256NarrationTiming(full(a))).toBe(sha256NarrationTiming(full(b)));
  });
});

describe("adapters: capability gating + provider failure (no ffprobe)", () => {
  it("segment-only adapter rejects a word-timing request before execution", async () => {
    const segOnly: NarrationTtsAdapter = {
      adapter_id: "seg-only", adapter_version: "0.0.0",
      capabilities: { supports_tts: true, supports_segment_timestamps: true, supports_word_timestamps: false },
      async synthesize() { throw new Error("should not be called"); },
    };
    try {
      await generateNarrationFromTts(segOnly, { script: script(), timing: "word" }, { ffprobePath: "x" });
      expect.unreachable();
    } catch (e) {
      expect(issueCodes(e)).toContain("NARRATION_ADAPTER_UNSUPPORTED_CAPABILITY");
    }
  });

  it("unsupported declared language rejects; voice without capability rejects", async () => {
    try {
      await generateNarrationFromTts(
        mockTts,
        { script: script({ language: "fr-FR" }), timing: "segment" },
        { ffprobePath: "x" }, { adapterOptions: { outDir: "x" } },
      );
      expect.unreachable();
    } catch (e) {
      expect(issueCodes(e)).toContain("NARRATION_ADAPTER_UNSUPPORTED_LANGUAGE");
    }
    try {
      await generateNarrationFromTts(
        mockTts, { script: script(), timing: "segment", voice_id: "v1" },
        { ffprobePath: "x" }, { adapterOptions: { outDir: "x" } },
      );
      expect.unreachable();
    } catch (e) {
      expect(issueCodes(e)).toContain("NARRATION_ADAPTER_UNSUPPORTED_CAPABILITY");
    }
  });

  it("provider exceptions are sanitized (no URL/payload leakage)", async () => {
    const leaky: NarrationTtsAdapter = {
      adapter_id: "leaky", adapter_version: "0.0.0",
      capabilities: { supports_tts: true, supports_segment_timestamps: true, supports_word_timestamps: true },
      async synthesize() {
        throw new Error("POST https://api.evil.example/v1 failed: key=SECRET123 req=r_99");
      },
    };
    try {
      await generateNarrationFromTts(leaky, { script: script(), timing: "segment" }, { ffprobePath: "x" });
      expect.unreachable();
    } catch (e) {
      expect(issueCodes(e)).toContain("NARRATION_ADAPTER_PROVIDER_ERROR");
      expect(String(e)).not.toContain("https://");
      expect(String(e)).not.toContain("SECRET123");
      expect(String(e)).not.toContain("evil.example");
    }
  });

  it("abort before and after provider call → ABORTED", async () => {
    const ac = new AbortController();
    ac.abort();
    try {
      await generateNarrationFromTts(
        mockTts, { script: script(), timing: "word" },
        { ffprobePath: "x", signal: ac.signal },
        { adapterOptions: { outDir: tmpDir("abort") } },
      );
      expect.unreachable();
    } catch (e) {
      expect(issueCodes(e)).toContain("NARRATION_ADAPTER_ABORTED");
    }
  });

  it("missing audio → AUDIO_MISSING; missing timing → TIMING_MISSING + temp cleanup", async () => {
    const noAudio: NarrationTtsAdapter = {
      ...mockTts, adapter_id: "no-audio",
      async synthesize() { return { audio: undefined as never }; },
    };
    try {
      await generateNarrationFromTts(noAudio, { script: script(), timing: "word" }, { ffprobePath: "x" });
      expect.unreachable();
    } catch (e) {
      expect(issueCodes(e)).toContain("NARRATION_ADAPTER_AUDIO_MISSING");
    }
    const d = tmpDir("clean");
    const badTiming: NarrationTtsAdapter<{ outDir: string }> = {
      ...mockTts, adapter_id: "bad-timing",
      async synthesize(_r, o) {
        const base = await mockTts.synthesize(_r, o);
        const out: TtsProviderResult = { audio: base.audio };
        if (base.diagnostics) out.diagnostics = base.diagnostics;
        return out;
      },
    };
    try {
      await generateNarrationFromTts(badTiming, { script: script(), timing: "word" },
        { ffprobePath: "x" }, { adapterOptions: { outDir: d } });
      expect.unreachable();
    } catch (e) {
      expect(issueCodes(e)).toContain("NARRATION_ADAPTER_TIMING_MISSING");
      // adapter_temporary audio was cleaned up
      expect(existsSync(join(d, "mock-tts.wav"))).toBe(false);
    }
  });
});

describe.runIf(hasFfprobe)("adapters: full pipelines (real ffprobe)", () => {
  it("mock TTS: script → WAV → NarrationTiming → attachment → verify", { timeout: 30000 }, async () => {
    const d = tmpDir("tts");
    const res = await generateNarrationFromTts(
      mockTts, { script: script(), timing: "word" },
      { ffprobePath: FFPROBE, persistTo: join(d, "final.wav") },
      { adapterOptions: { outDir: d } },
    );
    expect(validateNarrationTiming(res.timing).ok).toBe(true);
    expect(res.duration.status).toBe("MATCH");
    expect(res.audio.ownership).toBe("persisted");
    expect(res.audio.path).toBe(join(d, "final.wav"));
    expect(existsSync(join(d, "final.wav"))).toBe(true);
    // segment texts + ids preserved from the ASM script
    expect(res.timing.segments.map((x) => x.id)).toEqual(["beat-001", "beat-002", "beat-003"]);
    expect(res.timing.segments[0]!.text).toBe("The proposal is drafted.");
    expect(res.timing.segments[0]!.words!.map((w) => w.text)).toEqual(
      ["The", "proposal", "is", "drafted."],
    );
    // gaps preserved: beat-002 starts after beat-001 ends
    expect(res.timing.segments[1]!.start_ms).toBeGreaterThan(res.timing.segments[0]!.end_ms);
  });

  it("mock alignment: imported WAV + script → timing → attachment → verify; caller file kept", { timeout: 30000 }, async () => {
    const d = tmpDir("align");
    const wav = join(d, "imported.wav");
    writeWav(wav, 1500);
    const res = await attachNarrationFromAlignment(
      mockAligner,
      { script: script(), audioFilePath: wav, timing: "word" },
      { ffprobePath: FFPROBE },
      { adapterOptions: { durationMs: 1500 } },
    );
    expect(validateNarrationTiming(res.timing).ok).toBe(true);
    expect(res.duration.status).toBe("MATCH");
    expect(res.audio.ownership).toBe("caller_provided");
    expect(res.audio.path).toBe(wav);
    expect(existsSync(wav)).toBe(true); // never deleted
  });

  it("duration mismatch between normalized timing and audio rejects", { timeout: 30000 }, async () => {
    const d = tmpDir("mismatch");
    const wav = join(d, "imported.wav");
    writeWav(wav, 1500);
    try {
      await attachNarrationFromAlignment(
        mockAligner,
        { script: script(), audioFilePath: wav, timing: "segment" },
        { ffprobePath: FFPROBE },
        { adapterOptions: { durationMs: 9000 } }, // wildly wrong
      );
      expect.unreachable();
    } catch (e) {
      const codes = issueCodes(e);
      expect(
        codes.includes("NARRATION_ADAPTER_DURATION_MISMATCH") ||
          codes.includes("NARRATION_AUDIO_DURATION_MISMATCH"),
      ).toBe(true);
    }
    expect(existsSync(wav)).toBe(true); // caller file survives failure
  });

  it("8B compatibility: adapter-produced timing feeds compileNarrationSync", { timeout: 30000 }, async () => {
    const d = tmpDir("sync");
    const res = await generateNarrationFromTts(
      mockTts, { script: script(), timing: "word" },
      { ffprobePath: FFPROBE }, { adapterOptions: { outDir: d } },
    );
    const spec = baseSpec();
    spec.scene_id = "scene_8d";
    spec.duration_sec = Math.ceil(res.timing.duration_ms / 1000) + 1;
    spec.elements = [
      { id: "t1", type: "text", role: "title", content: "T", align: "center" },
      { id: "t2", type: "text", role: "label", content: "B", align: "center" },
      { id: "t3", type: "text", role: "label", content: "L", align: "center" },
    ];
    spec.animations = [];
    const plan = {
      format: "ASMNarrationSyncPlan" as const, version: 1 as const,
      scene_id: "scene_8d",
      narration_sha256: sha256NarrationTiming(res.timing),
      bindings: [
        { segment_id: "beat-001", actions: [{ target: "t1", effect: "fade_in" as const }] },
        { segment_id: "beat-002", actions: [{ target: "t2", effect: "fade_up" as const }] },
        { segment_id: "beat-003", actions: [{ target: "t3", effect: "fade_in" as const }] },
      ],
    };
    expect(validateNarrationSyncPlan(plan).ok).toBe(true);
    const compiled = compileNarrationSync(spec, res.timing, plan);
    expect(compiled.actions.length).toBe(3);
    const tl = compileTimeline(compiled.scene);
    expect(tl.totalFrames).toBeGreaterThan(0);
    // action windows follow narration beats, not scene defaults
    expect(compiled.actions[0]!.start_ms).toBe(0);
    expect(compiled.actions[1]!.start_ms).toBe(res.timing.segments[1]!.start_ms);
  });
});

describe("adapters: determinism", () => {
  it("cross-process: identical normalized timing hash in a fresh node process", () => {
    const distNorm = fileURLToPath(
      new URL("../dist/src/narration/adapters/normalize.js", import.meta.url),
    );
    const distCanon = fileURLToPath(
      new URL("../dist/src/narration/canonical.js", import.meta.url),
    );
    if (!existsSync(distNorm) || !existsSync(distCanon)) return; // needs npm run build
    const s = script();
    const t: ProviderTimingResult = {
      unit: "seconds", duration: 1.5,
      segments: [
        { segment_id: "beat-001", start: 0, end: 0.4 },
        { segment_id: "beat-002", start: 0.5, end: 0.9 },
        { segment_id: "beat-003", start: 1.0, end: 1.4 },
      ],
    };
    const scriptSrc =
      `Promise.all([import(${JSON.stringify(`file://${distNorm.replaceAll("\\", "/")}`)}),` +
      `import(${JSON.stringify(`file://${distCanon.replaceAll("\\", "/")}`)})]).then(([n,c])=>{` +
      `const r=n.normalizeProviderTiming(${JSON.stringify(t)},${JSON.stringify(s)});` +
      `process.stdout.write(c.sha256NarrationTiming({format:"ASMNarrationTiming",version:1,...r}))})`;
    const p = spawnSync(process.execPath, ["--input-type=module", "-e", scriptSrc]);
    expect(p.status).toBe(0);
    const local = normalizeProviderTiming(t, s);
    expect(p.stdout.toString()).toBe(
      sha256NarrationTiming({ format: "ASMNarrationTiming", version: 1, ...local }),
    );
  });
});
