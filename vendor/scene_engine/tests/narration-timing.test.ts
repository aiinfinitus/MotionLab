import { describe, it, expect } from "vitest";
import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import {
  validateNarrationTiming,
  parseNarrationTiming,
  canonicalizeNarrationTiming,
  sha256NarrationTiming,
  stableStringify,
  secondsToMs,
  msToSeconds,
  segmentDurationMs,
  makeSegmentId,
  getSegmentById,
  segmentAtTime,
  segmentsInRange,
  gapBeforeMs,
  gapAfterMs,
  narrationPauses,
  narrationCoverage,
  compareNarrationToSceneDuration,
  loadNarrationTiming,
  writeNarrationTiming,
  NarrationValidationError,
  NARRATION_FORMAT,
  type NarrationTiming,
  type NarrationErrorCode,
} from "../src/index.js";

const EXAMPLES_DIR = fileURLToPath(new URL("../examples/narration/", import.meta.url));

function baseDoc(): NarrationTiming {
  return {
    format: "ASMNarrationTiming",
    version: 1,
    scene_id: "test-scene",
    duration_ms: 5000,
    language: "en-US",
    source: "manual",
    segments: [
      { id: "beat-001", start_ms: 0, end_ms: 2000, text: "First." },
      { id: "beat-002", start_ms: 2500, end_ms: 4000, text: "Second." },
      { id: "beat-003", start_ms: 4000, end_ms: 5000, text: "Third." },
    ],
  };
}

function clone(v: NarrationTiming): NarrationTiming {
  return JSON.parse(JSON.stringify(v)) as NarrationTiming;
}

function mut(fn: (d: NarrationTiming) => void): NarrationTiming {
  const d = clone(baseDoc());
  fn(d);
  return d;
}

function codesOf(input: unknown): NarrationErrorCode[] {
  const r = validateNarrationTiming(input);
  expect(r.ok).toBe(false);
  return r.ok ? [] : r.errors.map((e) => e.code);
}

describe("narration: fixtures", () => {
  const fixtures = [
    "narration-process-en.json",
    "narration-cell-en.json",
    "narration-heart-ptbr.json",
    "narration-words-ptbr.json",
  ];
  for (const f of fixtures) {
    it(`accepts ${f}`, () => {
      const r = loadNarrationTiming(join(EXAMPLES_DIR, f));
      expect(r.ok).toBe(true);
    });
  }
});

describe("narration: valid shapes", () => {
  it("accepts a minimal document (one segment, no text)", () => {
    const r = validateNarrationTiming({
      format: "ASMNarrationTiming",
      version: 1,
      scene_id: "s1",
      duration_ms: 1000,
      segments: [{ id: "a", start_ms: 0, end_ms: 1000 }],
    });
    expect(r.ok).toBe(true);
  });

  it("accepts touching segments and gaps", () => {
    expect(validateNarrationTiming(baseDoc()).ok).toBe(true);
  });

  it("accepts leading and trailing silence", () => {
    const d = mut((x) => {
      x.segments = [{ id: "only", start_ms: 300, end_ms: 1200 }];
    });
    expect(validateNarrationTiming(d).ok).toBe(true);
    const p = narrationPauses(d);
    expect(p).toEqual([
      { start_ms: 0, end_ms: 300, duration_ms: 300 },
      { start_ms: 1200, end_ms: 5000, duration_ms: 3800 },
    ]);
  });

  it("accepts Unicode segment and word text", () => {
    const d = mut((x) => {
      x.segments[0]!.text = "O coração bate 🫀";
      x.segments[0]!.words = [
        { text: "🫀", start_ms: 0, end_ms: 900 },
        { text: "coração", start_ms: 900, end_ms: 2000 },
      ];
    });
    const r = validateNarrationTiming(d);
    expect(r.ok).toBe(true);
    if (r.ok) expect(r.value.segments[0]!.words![0]!.text).toBe("🫀");
  });

  it("preserves punctuation/attached tokens in words", () => {
    const d = mut((x) => {
      x.segments[0]!.words = [
        { text: "don't", start_ms: 0, end_ms: 800 },
        { text: "stop.", start_ms: 800, end_ms: 2000 },
      ];
    });
    expect(validateNarrationTiming(d).ok).toBe(true);
  });
});

describe("narration: invalid corpus", () => {
  const cases: { name: string; doc: unknown; code: NarrationErrorCode }[] = [
    { name: "not object", doc: 42, code: "NARRATION_NOT_OBJECT" },
    { name: "array root", doc: [], code: "NARRATION_NOT_OBJECT" },
    { name: "wrong format", doc: mut((d) => { (d as unknown as Record<string, unknown>).format = "Other"; }), code: "NARRATION_INVALID_FORMAT" },
    { name: "version 2", doc: mut((d) => { (d as unknown as Record<string, unknown>).version = 2; }), code: "NARRATION_UNSUPPORTED_VERSION" },
    { name: "unknown key", doc: mut((d) => { (d as unknown as Record<string, unknown>).extra = 1; }), code: "NARRATION_SCHEMA_INVALID" },
    { name: "unknown segment key", doc: mut((d) => { (d.segments[0]! as unknown as Record<string, unknown>).note = "x"; }), code: "NARRATION_SCHEMA_INVALID" },
    { name: "negative duration", doc: mut((d) => { d.duration_ms = -5; }), code: "NARRATION_DURATION_INVALID" },
    { name: "zero duration", doc: mut((d) => { d.duration_ms = 0; }), code: "NARRATION_DURATION_INVALID" },
    { name: "float duration", doc: mut((d) => { d.duration_ms = 1.5; }), code: "NARRATION_DURATION_INVALID" },
    { name: "float start_ms", doc: mut((d) => { d.segments[0]!.start_ms = 0.5; }), code: "NARRATION_SCHEMA_INVALID" },
    { name: "empty segments", doc: mut((d) => { d.segments = []; }), code: "NARRATION_SCHEMA_INVALID" },
    { name: "duplicate id", doc: mut((d) => { d.segments[1]!.id = "beat-001"; }), code: "NARRATION_SEGMENT_DUPLICATE_ID" },
    { name: "unsorted", doc: mut((d) => { [d.segments[0], d.segments[1]] = [d.segments[1]!, d.segments[0]!]; }), code: "NARRATION_SEGMENT_UNSORTED" },
    { name: "overlap", doc: mut((d) => { d.segments[1]!.start_ms = 1999; }), code: "NARRATION_SEGMENT_OVERLAP" },
    { name: "segment beyond duration", doc: mut((d) => { d.segments[2]!.end_ms = 5001; }), code: "NARRATION_SEGMENT_OUT_OF_BOUNDS" },
    { name: "zero-length segment", doc: mut((d) => { d.segments[0]!.end_ms = 0; }), code: "NARRATION_SEGMENT_ZERO_LENGTH" },
    { name: "inverted segment", doc: mut((d) => { d.segments[0]!.start_ms = 3000; d.segments[1]!.start_ms = 3500; }), code: "NARRATION_SEGMENT_OUT_OF_BOUNDS" },
    { name: "word outside parent", doc: mut((d) => { d.segments[0]!.words = [{ text: "x", start_ms: 0, end_ms: 2500 }]; }), code: "NARRATION_WORD_OUT_OF_BOUNDS" },
    { name: "word zero length", doc: mut((d) => { d.segments[0]!.words = [{ text: "x", start_ms: 100, end_ms: 100 }]; }), code: "NARRATION_WORD_ZERO_LENGTH" },
    { name: "word unsorted", doc: mut((d) => { d.segments[0]!.words = [{ text: "a", start_ms: 500, end_ms: 900 }, { text: "b", start_ms: 100, end_ms: 400 }]; }), code: "NARRATION_WORD_UNSORTED" },
    { name: "word overlap", doc: mut((d) => { d.segments[0]!.words = [{ text: "a", start_ms: 0, end_ms: 900 }, { text: "b", start_ms: 500, end_ms: 1500 }]; }), code: "NARRATION_WORD_OVERLAP" },
    { name: "blank text", doc: mut((d) => { d.segments[0]!.text = "   "; }), code: "NARRATION_TEXT_EMPTY" },
    { name: "bad scene_id path", doc: mut((d) => { d.scene_id = "../evil"; }), code: "NARRATION_SCHEMA_INVALID" },
    { name: "audio_path rejected", doc: mut((d) => { (d as unknown as Record<string, unknown>).audio_path = "a.wav"; }), code: "NARRATION_SCHEMA_INVALID" },
    { name: "element binding rejected", doc: mut((d) => { (d.segments[0]! as unknown as Record<string, unknown>).target = "el1"; }), code: "NARRATION_SCHEMA_INVALID" },
  ];
  for (const c of cases) {
    it(`rejects: ${c.name}`, () => {
      expect(codesOf(c.doc)).toContain(c.code);
    });
  }

  it("rejects huge segment count", () => {
    const d = baseDoc();
    d.segments = Array.from({ length: 2001 }, (_, i) => ({
      id: `s-${i}`, start_ms: i, end_ms: i + 1,
    }));
    d.duration_ms = 3000;
    expect(codesOf(d)).toContain("NARRATION_SCHEMA_INVALID");
  });

  it("rejects document over byte limit", () => {
    const big = "x".repeat(300 * 1024);
    const r = parseNarrationTiming(
      JSON.stringify({ ...baseDoc(), _pad: big }).replace('"_pad"', '"segments"'),
    );
    expect(r.ok).toBe(false);
  });

  it("rejects malformed JSON", () => {
    const r = parseNarrationTiming("{not json");
    expect(r.ok).toBe(false);
    if (!r.ok) expect(r.errors[0]!.code).toBe("NARRATION_PARSE_ERROR");
  });
});

describe("narration: canonicalization + hash", () => {
  it("same document → same canonical bytes and hash", () => {
    const d = baseDoc();
    expect(canonicalizeNarrationTiming(d)).toBe(canonicalizeNarrationTiming(clone(d)));
    expect(sha256NarrationTiming(d)).toMatch(/^[0-9a-f]{64}$/);
    expect(sha256NarrationTiming(d)).toBe(sha256NarrationTiming(clone(d)));
  });

  it("input property order does not affect hash", () => {
    const a = baseDoc();
    const reordered = {} as Record<string, unknown>;
    for (const k of Object.keys(a).reverse()) {
      reordered[k] = (a as unknown as Record<string, unknown>)[k];
    }
    expect(sha256NarrationTiming(reordered as unknown as NarrationTiming))
      .toBe(sha256NarrationTiming(a));
    const segReorder = clone(a);
    const s0 = segReorder.segments[0]!;
    segReorder.segments[0] = {
      text: s0.text, end_ms: s0.end_ms, start_ms: s0.start_ms, id: s0.id,
    } as typeof s0;
    expect(sha256NarrationTiming(segReorder)).toBe(sha256NarrationTiming(a));
  });

  const mutations: { name: string; fn: (d: NarrationTiming) => void }[] = [
    { name: "one ms", fn: (d) => { d.segments[0]!.end_ms += 1; } },
    { name: "one char", fn: (d) => { d.segments[0]!.text = "First?"; } },
    { name: "segment order", fn: (d) => { d.segments.reverse(); } },
    { name: "duration", fn: (d) => { d.duration_ms += 1; } },
    { name: "id", fn: (d) => { d.segments[0]!.id = "other"; } },
    { name: "word boundary", fn: (d) => { d.segments[0]!.words = [{ text: "a", start_ms: 0, end_ms: 2001 }]; } },
  ];
  for (const m of mutations) {
    it(`mutation changes hash: ${m.name}`, () => {
      const d = baseDoc();
      const before = sha256NarrationTiming(d);
      m.fn(d);
      expect(sha256NarrationTiming(d)).not.toBe(before);
    });
  }

  it("contains no timestamps or machine data", () => {
    const c = canonicalizeNarrationTiming(baseDoc());
    expect(c).not.toMatch(/created|modified|path|host/i);
  });

  it("cross-process: identical hash in a fresh node process", () => {
    const distValidator = fileURLToPath(
      new URL("../dist/src/narration/canonical.js", import.meta.url),
    );
    if (!existsSync(distValidator)) return; // environment-gated: needs npm run build
    const doc = JSON.stringify(baseDoc());
    const script =
      `import(${JSON.stringify(`file://${distValidator.replaceAll("\\", "/")}`)})` +
      `.then(m=>process.stdout.write(m.sha256NarrationTiming(${doc})))`;
    const p = spawnSync(process.execPath, ["--input-type=module", "-e", script]);
    expect(p.status).toBe(0);
    expect(p.stdout.toString()).toBe(sha256NarrationTiming(baseDoc()));
  });
});

describe("narration: helpers", () => {
  it("seconds ↔ ms conversions", () => {
    expect(secondsToMs(2.2)).toBe(2200);
    expect(secondsToMs(7.125)).toBe(7125);
    expect(msToSeconds(7125)).toBe(7.125);
    expect(() => secondsToMs(Number.NaN)).toThrow();
  });

  it("segmentDurationMs and makeSegmentId", () => {
    expect(segmentDurationMs({ id: "a", start_ms: 100, end_ms: 350 })).toBe(250);
    expect([0, 1, 10].map((i) => makeSegmentId(i))).toEqual([
      "beat-001", "beat-002", "beat-011",
    ]);
  });

  it("segmentAtTime: half-open boundary semantics", () => {
    const d = mut((x) => {
      x.segments = [
        { id: "a", start_ms: 1000, end_ms: 2000 },
        { id: "b", start_ms: 2000, end_ms: 3000 },
      ];
    });
    expect(segmentAtTime(d, 999)).toBeUndefined();
    expect(segmentAtTime(d, 1000)?.id).toBe("a");
    expect(segmentAtTime(d, 1999)?.id).toBe("a");
    expect(segmentAtTime(d, 2000)?.id).toBe("b"); // next begins exactly here
    expect(segmentAtTime(d, 3000)).toBeUndefined(); // gap/end of b
    expect(segmentAtTime(d, 5000)).toBeUndefined(); // duration endpoint
    expect(segmentAtTime(d, 5001)).toBeUndefined();
    expect(segmentAtTime(d, -1)).toBeUndefined();
  });

  it("segmentAtTime in a gap returns undefined", () => {
    expect(segmentAtTime(baseDoc(), 2250)).toBeUndefined();
  });

  it("segmentsInRange: overlap with half-open range", () => {
    const d = baseDoc();
    expect(segmentsInRange(d, 0, 500).map((s) => s.id)).toEqual(["beat-001"]);
    expect(segmentsInRange(d, 2000, 2500)).toEqual([]); // pure gap
    expect(segmentsInRange(d, 1900, 2600).map((s) => s.id)).toEqual([
      "beat-001", "beat-002",
    ]);
    expect(segmentsInRange(d, 4000, 5000).map((s) => s.id)).toEqual(["beat-003"]);
  });

  it("getSegmentById", () => {
    expect(getSegmentById(baseDoc(), "beat-002")?.start_ms).toBe(2500);
    expect(getSegmentById(baseDoc(), "nope")).toBeUndefined();
  });

  it("gap helpers", () => {
    const d = baseDoc();
    expect(gapBeforeMs(d, 1)).toBe(500);
    expect(gapAfterMs(d, 0)).toBe(500);
    expect(gapBeforeMs(d, 0)).toBe(0);
    expect(gapAfterMs(d, 2)).toBe(0);
  });

  it("narrationPauses: 500ms inter-segment pause", () => {
    const d = mut((x) => {
      x.segments = [
        { id: "a", start_ms: 0, end_ms: 1000 },
        { id: "b", start_ms: 1500, end_ms: 2500 },
      ];
      x.duration_ms = 2500;
    });
    expect(narrationPauses(d)).toEqual([
      { start_ms: 1000, end_ms: 1500, duration_ms: 500 },
    ]);
  });

  it("narrationCoverage", () => {
    const d = mut((x) => {
      x.duration_ms = 5000;
      x.segments = [
        { id: "a", start_ms: 0, end_ms: 2000 },
        { id: "b", start_ms: 2000, end_ms: 3500, words: [{ text: "w", start_ms: 2000, end_ms: 2500 }] },
      ];
    });
    const c = narrationCoverage(d);
    expect(c.speech_ms).toBe(3500);
    expect(c.silence_ms).toBe(1500);
    expect(c.coverage_ratio).toBeCloseTo(0.7);
    expect(c.segment_count).toBe(2);
    expect(c.word_count).toBe(1);
  });

  it("compareNarrationToSceneDuration", () => {
    expect(compareNarrationToSceneDuration(7000, 7)).toBe("equal");
    expect(compareNarrationToSceneDuration(6900, 7)).toBe("narration_shorter");
    expect(compareNarrationToSceneDuration(7100, 7)).toBe("narration_longer");
    expect(compareNarrationToSceneDuration(6950, 7, 100)).toBe("equal");
  });
});

describe("narration: deterministic table-driven boundaries", () => {
  // Property-like: every combination of boundary alignments must validate
  // or reject deterministically — no randomness.
  const boundaryCases: { name: string; segs: [number, number][]; ok: boolean }[] = [
    { name: "touching", segs: [[0, 100], [100, 200]], ok: true },
    { name: "gap", segs: [[0, 100], [150, 200]], ok: true },
    { name: "single unit", segs: [[0, 1]], ok: true },
    { name: "adjacent overlap", segs: [[0, 100], [99, 200]], ok: false },
    { name: "contained", segs: [[0, 300], [50, 100]], ok: false },
    { name: "swap", segs: [[100, 200], [0, 50]], ok: false },
    { name: "touch at zero", segs: [[0, 50], [50, 100], [100, 150]], ok: true },
  ];
  for (const c of boundaryCases) {
    it(`segments ${c.name} → ${c.ok ? "valid" : "invalid"}`, () => {
      const d = mut((x) => {
        x.segments = c.segs.map(([s, e], i) => ({
          id: `s${i}`, start_ms: s, end_ms: e,
        }));
        x.duration_ms = 500;
      });
      expect(validateNarrationTiming(d).ok).toBe(c.ok);
    });
  }
});

describe("narration: file IO roundtrip", () => {
  it("write → load → identical hash", () => {
    const dir = mkdtempSync(join(tmpdir(), "narr-"));
    try {
      const d = baseDoc();
      const p = join(dir, "n.json");
      writeNarrationTiming(d, p);
      const r = loadNarrationTiming(p);
      expect(r.ok).toBe(true);
      if (r.ok) expect(sha256NarrationTiming(r.value)).toBe(sha256NarrationTiming(d));
      // canonical bytes are stable: second write is byte-identical
      writeNarrationTiming(d, p);
      expect(readFileSync(p, "utf8")).toBe(
        canonicalizeNarrationTiming(d) + "\n",
      );
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  });

  it("writeNarrationTiming refuses invalid documents", () => {
    const dir = mkdtempSync(join(tmpdir(), "narr-"));
    try {
      const bad = mut((x) => { x.segments[1]!.id = "beat-001"; });
      expect(() => writeNarrationTiming(bad, join(dir, "b.json")))
        .toThrow(NarrationValidationError);
      expect(existsSync(join(dir, "b.json"))).toBe(false);
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  });
});

describe("narration: determinism guarantees", () => {
  it("no clock/randomness: stableStringify ignores nothing but input", () => {
    const a = { b: 1, a: [{ y: 2, x: 3 }] };
    const b = { a: [{ x: 3, y: 2 }], b: 1 };
    expect(stableStringify(a)).toBe(stableStringify(b));
  });

  it("format/version constants", () => {
    expect(NARRATION_FORMAT).toBe("ASMNarrationTiming");
  });
});
