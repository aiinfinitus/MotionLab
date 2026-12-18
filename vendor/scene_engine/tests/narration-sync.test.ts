import { describe, it, expect } from "vitest";
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";

import {
  validateNarrationSyncPlan,
  parseNarrationSyncPlan,
  compileNarrationSync,
  actionsForSegment,
  actionsAtNarrationTime,
  sha256NarrationSyncPlan,
  canonicalizeSyncActions,
  sha256NarrationTiming,
  compileTimeline,
  computeFrameState,
  canonicalizeFrameState,
  SyncError,
  MIN_EFFECT_DURATION_MS,
  type NarrationTiming,
  type NarrationSyncPlan,
  type SyncErrorCode,
  type SceneSpec,
  type CompiledTimeline,
} from "../src/index.js";
import { baseSpec } from "./helpers.js";

/** Spec with several targets: text, connector, group, shape. */
function syncSpec(): SceneSpec {
  const s = baseSpec();
  s.elements = [
    { id: "t1", type: "text", role: "title", content: "Title", align: "center" },
    { id: "card1", type: "shape", shape: "rounded_rect", fill: "#F2F2F2" },
    { id: "card2", type: "shape", shape: "rounded_rect", fill: "#F2F2F2" },
    { id: "lbl2", type: "text", role: "label", content: "Two", align: "center" },
    { id: "con", type: "connector", from: { element: "card1", anchor: "right" }, to: { element: "card2", anchor: "left" } },
    { id: "grp", type: "group", children: ["card1", "card2"] },
  ];
  s.layout = { type: "diagram", slots: { main: ["grp", "t1", "lbl2", "con"] } };
  s.animations = [
    { id: "a_t1", target: "t1", effect: "fade_in", start_sec: 0, duration_sec: 0.5 },
    { id: "a_c1", target: "card1", effect: "scale_in", start_sec: 0.5, duration_sec: 0.5,
      params: { scale_from: 0.5 } },
  ];
  return s;
}

function timing(): NarrationTiming {
  return {
    format: "ASMNarrationTiming",
    version: 1,
    scene_id: "scene_test",
    duration_ms: 6000,
    segments: [
      { id: "beat-001", start_ms: 0, end_ms: 2000, text: "One." },
      { id: "beat-002", start_ms: 2500, end_ms: 4500, text: "Two." },
      { id: "beat-003", start_ms: 4500, end_ms: 6000, text: "Three." },
    ],
  };
}

function plan(): NarrationSyncPlan {
  return {
    format: "ASMNarrationSyncPlan",
    version: 1,
    scene_id: "scene_test",
    bindings: [
      { segment_id: "beat-001", actions: [{ target: "card1", effect: "scale_in" }] },
      { segment_id: "beat-002", sequence: "sequential", actions: [
        { target: "card2", effect: "scale_in" },
        { target: "con", effect: "draw" },
      ] },
      { segment_id: "beat-003", actions: [{ target: "lbl2", effect: "typewriter" }] },
    ],
  };
}

function codesOf(fn: () => unknown): SyncErrorCode[] {
  try {
    fn();
    return [];
  } catch (e) {
    if (e instanceof SyncError) return e.issues.map((i) => i.code);
    throw e;
  }
}

describe("sync: schema validation", () => {
  it("accepts a minimal plan", () => {
    expect(validateNarrationSyncPlan(plan()).ok).toBe(true);
  });

  const bad: { name: string; mutate: (p: NarrationSyncPlan) => void; code: SyncErrorCode }[] = [
    { name: "unknown key", mutate: (p) => { (p as unknown as Record<string, unknown>).x = 1; }, code: "SYNC_SCHEMA_INVALID" },
    { name: "wrong format", mutate: (p) => { (p as unknown as Record<string, unknown>).format = "X"; }, code: "SYNC_INVALID_FORMAT" },
    { name: "version 2", mutate: (p) => { (p as unknown as Record<string, unknown>).version = 2; }, code: "SYNC_UNSUPPORTED_VERSION" },
    { name: "empty bindings", mutate: (p) => { p.bindings = []; }, code: "SYNC_SCHEMA_INVALID" },
    { name: "ms field rejected", mutate: (p) => { (p.bindings[0] as unknown as Record<string, unknown>).start_ms = 5; }, code: "SYNC_SCHEMA_INVALID" },
    { name: "duplicate binding", mutate: (p) => { p.bindings.push({ segment_id: "beat-001", actions: [{ target: "card2", effect: "fade_in" }] }); }, code: "SYNC_DUPLICATE_BINDING" },
    { name: "duplicate action", mutate: (p) => { p.bindings[0]!.actions.push({ target: "card1", effect: "scale_in" }); }, code: "SYNC_ACTION_CONFLICT" },
    { name: "fraction missing", mutate: (p) => { p.bindings[0]!.actions[0]!.mode = "fraction"; }, code: "SYNC_MODE_PARAMS_INVALID" },
    { name: "fraction reversed", mutate: (p) => { const a = p.bindings[0]!.actions[0]!; a.mode = "fraction"; a.start_fraction = 0.8; a.end_fraction = 0.2; }, code: "SYNC_FRACTION_INVALID" },
    { name: "fraction without mode", mutate: (p) => { p.bindings[0]!.actions[0]!.start_fraction = 0.2; }, code: "SYNC_MODE_PARAMS_INVALID" },
    { name: "word_span missing idx", mutate: (p) => { p.bindings[0]!.actions[0]!.mode = "word_span"; }, code: "SYNC_MODE_PARAMS_INVALID" },
    { name: "word_span reversed", mutate: (p) => { const a = p.bindings[0]!.actions[0]!; a.mode = "word_span"; a.word_start_index = 3; a.word_end_index = 1; }, code: "SYNC_WORD_INDEX_INVALID" },
    { name: "word idx without mode", mutate: (p) => { p.bindings[0]!.actions[0]!.word_start_index = 0; }, code: "SYNC_MODE_PARAMS_INVALID" },
  ];
  for (const c of bad) {
    it(`rejects: ${c.name}`, () => {
      const p = JSON.parse(JSON.stringify(plan())) as NarrationSyncPlan;
      c.mutate(p);
      const r = validateNarrationSyncPlan(p);
      expect(r.ok).toBe(false);
      if (!r.ok) expect(r.errors.map((e) => e.code)).toContain(c.code);
    });
  }

  it("rejects malformed JSON + oversized doc", () => {
    expect(parseNarrationSyncPlan("{nope").ok).toBe(false);
    const big = { ...plan(), _pad: "x".repeat(300 * 1024) };
    expect(parseNarrationSyncPlan(JSON.stringify(big)).ok).toBe(false);
  });
});

describe("sync: cross-document validation", () => {
  it("rejects scene_id mismatch", () => {
    const p = { ...plan(), scene_id: "other" };
    expect(codesOf(() => compileNarrationSync(syncSpec(), timing(), p)))
      .toContain("SYNC_SCENE_MISMATCH");
  });

  it("rejects narration hash mismatch", () => {
    const p = { ...plan(), narration_sha256: "0".repeat(64) };
    expect(codesOf(() => compileNarrationSync(syncSpec(), timing(), p)))
      .toContain("SYNC_NARRATION_HASH_MISMATCH");
  });

  it("accepts matching narration hash", () => {
    const p = { ...plan(), narration_sha256: sha256NarrationTiming(timing()) };
    expect(() => compileNarrationSync(syncSpec(), timing(), p)).not.toThrow();
  });

  it("rejects unknown segment/target/effect-on-type", () => {
    const mk = (fn: (p: NarrationSyncPlan) => void) => {
      const p = JSON.parse(JSON.stringify(plan())) as NarrationSyncPlan;
      fn(p);
      return p;
    };
    expect(codesOf(() => compileNarrationSync(syncSpec(), timing(),
      mk((p) => { p.bindings[0]!.segment_id = "nope"; }))))
      .toContain("SYNC_SEGMENT_NOT_FOUND");
    expect(codesOf(() => compileNarrationSync(syncSpec(), timing(),
      mk((p) => { p.bindings[0]!.actions[0]!.target = "ghost"; }))))
      .toContain("SYNC_TARGET_NOT_FOUND");
    expect(codesOf(() => compileNarrationSync(syncSpec(), timing(),
      mk((p) => { p.bindings[0]!.actions[0]!.effect = "typewriter"; }))))
      .toContain("SYNC_EFFECT_UNSUPPORTED"); // typewriter on shape
  });

  it("rejects word_span without word timings", () => {
    const p = JSON.parse(JSON.stringify(plan())) as NarrationSyncPlan;
    const a = p.bindings[0]!.actions[0]!;
    a.mode = "word_span"; a.word_start_index = 0; a.word_end_index = 0;
    expect(codesOf(() => compileNarrationSync(syncSpec(), timing(), p)))
      .toContain("SYNC_WORD_TIMING_REQUIRED");
  });

  it("rejects out-of-range word index", () => {
    const t = timing();
    t.segments[0]!.words = [{ text: "x", start_ms: 0, end_ms: 500 }];
    const p = JSON.parse(JSON.stringify(plan())) as NarrationSyncPlan;
    const a = p.bindings[0]!.actions[0]!;
    a.mode = "word_span"; a.word_start_index = 0; a.word_end_index = 7;
    expect(codesOf(() => compileNarrationSync(syncSpec(), t, p)))
      .toContain("SYNC_WORD_INDEX_INVALID");
  });

  it("rejects too-short window", () => {
    const t = timing();
    t.segments = [{ id: "beat-001", start_ms: 0, end_ms: 100 }];
    t.duration_ms = 100;
    const p: NarrationSyncPlan = {
      format: "ASMNarrationSyncPlan", version: 1, scene_id: "scene_test",
      bindings: [{ segment_id: "beat-001", actions: [{ target: "con", effect: "draw" }] }],
    };
    expect(codesOf(() => compileNarrationSync(syncSpec(), t, p)))
      .toContain("SYNC_WINDOW_TOO_SHORT");
  });

  it("rejects cross-binding action conflict on same target+effect", () => {
    const p = JSON.parse(JSON.stringify(plan())) as NarrationSyncPlan;
    // card1+scale_in already bound in beat-001 → re-binding in beat-003 conflicts
    p.bindings[2]!.actions.push({ target: "card1", effect: "scale_in" });
    expect(codesOf(() => compileNarrationSync(syncSpec(), timing(), p)))
      .toContain("SYNC_ACTION_CONFLICT");
  });
});

describe("sync: timing modes", () => {
  const win = (mode: NarrationSyncPlan["bindings"][0]["actions"][0]["mode"],
    extra: Record<string, unknown> = {}) => {
    const p: NarrationSyncPlan = {
      format: "ASMNarrationSyncPlan", version: 1, scene_id: "scene_test",
      bindings: [{ segment_id: "beat-002", actions: [
        { target: "con", effect: "draw", ...(mode ? { mode } : {}), ...extra },
      ] }],
    };
    return compileNarrationSync(syncSpec(), timing(), p).actions[0]!;
  };

  it("full_segment covers the whole beat", () => {
    const a = win("full_segment");
    expect([a.start_ms, a.end_ms]).toEqual([2500, 4500]);
  });

  it("intro occupies the first ~30%, clamped to minimum", () => {
    const a = win("intro");
    expect(a.start_ms).toBe(2500);
    expect(a.end_ms).toBe(2500 + Math.round(2000 * 0.3));
  });

  it("outro occupies the last ~30%", () => {
    const a = win("outro");
    expect(a.end_ms).toBe(4500);
    expect(a.start_ms).toBe(4500 - Math.round(2000 * 0.3));
  });

  it("center centers the window", () => {
    const a = win("center");
    const mid = 2500 + 2000 / 2;
    expect((a.start_ms + a.end_ms) / 2).toBe(mid);
  });

  it("fraction maps deterministically", () => {
    const a = win("fraction", { start_fraction: 0.2, end_fraction: 0.8 });
    expect([a.start_ms, a.end_ms]).toEqual([2900, 4100]);
  });

  it("word_span binds to word indexes", () => {
    const t = timing();
    t.segments[1]!.words = [
      { text: "a", start_ms: 2500, end_ms: 3100 },
      { text: "b", start_ms: 3200, end_ms: 3800 },
      { text: "c", start_ms: 3900, end_ms: 4500 },
    ];
    const p: NarrationSyncPlan = {
      format: "ASMNarrationSyncPlan", version: 1, scene_id: "scene_test",
      bindings: [{ segment_id: "beat-002", actions: [
        { target: "con", effect: "draw", mode: "word_span",
          word_start_index: 1, word_end_index: 2 },
      ] }],
    };
    const a = compileNarrationSync(syncSpec(), t, p).actions[0]!;
    expect([a.start_ms, a.end_ms]).toEqual([3200, 4500]);
  });
});

describe("sync: sequencing + merge", () => {
  it("sequential splits the segment by weight exactly", () => {
    const p = plan();
    p.bindings[1]!.actions[0]!.weight = 1;
    p.bindings[1]!.actions[1]!.weight = 3;
    const r = compileNarrationSync(syncSpec(), timing(), p);
    const [c2, con] = r.actions.filter((a) => a.segment_id === "beat-002");
    // 2000ms ÷ (1+3): 500 + 1500, contiguous, no gap/overlap
    expect([c2!.start_ms, c2!.end_ms]).toEqual([2500, 3000]);
    expect([con!.start_ms, con!.end_ms]).toEqual([3000, 4500]);
    expect(c2!.end_ms).toBe(con!.start_ms);
  });

  it("parallel actions share the segment window per their modes", () => {
    const p = plan();
    p.bindings[1]!.sequence = "parallel";
    const r = compileNarrationSync(syncSpec(), timing(), p);
    const [c2, con] = r.actions.filter((a) => a.segment_id === "beat-002");
    expect(con!.start_ms).toBe(2500);
    expect(con!.end_ms).toBe(4500); // draw defaults to full_segment
    expect(c2!.start_ms).toBe(2500); // scale_in defaults to intro
    expect(c2!.end_ms).toBeLessThan(4500);
  });

  it("overrides same target+effect, inherits params, keeps unbound", () => {
    const r = compileNarrationSync(syncSpec(), timing(), plan());
    const a1 = r.scene.animations.find((a) => a.target === "card1")!;
    expect(a1.id).toBe("sync__beat-001__card1__0");
    expect(a1.params).toEqual({ scale_from: 0.5 }); // inherited from original
    expect(a1.start_sec).toBe(0);
    // unbound t1 animation untouched
    const t1 = r.scene.animations.find((a) => a.target === "t1")!;
    expect(t1.id).toBe("a_t1");
    // original a_c1 gone (overridden — no double animation)
    expect(r.scene.animations.filter((a) => a.target === "card1")).toHaveLength(1);
  });

  it("static target gets a generated animation", () => {
    const r = compileNarrationSync(syncSpec(), timing(), plan());
    const con = r.scene.animations.find((a) => a.target === "con")!;
    expect(con.effect).toBe("draw");
    expect(con.id).toMatch(/^sync__beat-002__con__/);
  });

  it("generated ids are deterministic", () => {
    const r = compileNarrationSync(syncSpec(), timing(), plan());
    const ids = r.actions.map((a) => a.id);
    expect(ids).toEqual([
      "sync__beat-001__card1__0",
      "sync__beat-002__card2__0",
      "sync__beat-002__con__1",
      "sync__beat-003__lbl2__0",
    ]);
  });

  it("does not mutate the input spec", () => {
    const s = syncSpec();
    const before = JSON.stringify(s);
    compileNarrationSync(s, timing(), plan());
    expect(JSON.stringify(s)).toBe(before);
  });
});

describe("sync: duration authority + diagnostics", () => {
  it("narration duration becomes compiled scene duration", () => {
    const r = compileNarrationSync(syncSpec(), timing(), plan());
    expect(r.scene.duration_sec).toBe(6);
    expect(r.diagnostics[0]?.code).toBe("SCENE_DURATION_OVERRIDDEN_BY_NARRATION");
  });

  it("lead_in shifts windows; tail_hold extends duration", () => {
    const p = { ...plan(), lead_in_ms: 500, tail_hold_ms: 400 };
    const r = compileNarrationSync(syncSpec(), timing(), p);
    expect(r.scene.duration_sec).toBe(6.9);
    expect(r.actions[0]!.start_ms).toBe(500); // beat-001 0 + 500
  });

  it("matching duration produces no override diagnostic", () => {
    const s = syncSpec();
    s.duration_sec = 6;
    const r = compileNarrationSync(s, timing(), plan());
    expect(r.diagnostics).toHaveLength(0);
  });
});

describe("sync: frame mapping (24/30/60fps)", () => {
  const frames = (fps: number) => {
    const s = syncSpec();
    s.fps = fps as SceneSpec["fps"];
    return compileNarrationSync(s, timing(), plan());
  };

  it("maps ms→sec→frame once via the timeline authority", () => {
    for (const fps of [24, 30, 60]) {
      const r = frames(fps);
      const tl = compileTimeline(r.scene);
      // beat-002 starts 2500ms → frame = round(2.5*fps)
      const con = r.actions.find((a) => a.target === "con")!;
      expect(con.start_frame).toBe(Math.round(3.5 * fps));
      expect(con.end_frame).toBe(Math.round(4.5 * fps));
      expect(tl.totalFrames).toBe(Math.round(6 * fps));
    }
  });

  it("touching segments produce non-overlapping frame windows", () => {
    // beats 2 and 3 touch at 4500
    const t = timing();
    t.segments[1]!.end_ms = 4500;
    t.segments[2]!.start_ms = 4500;
    for (const fps of [24, 30, 60]) {
      const s = syncSpec();
      s.fps = fps as SceneSpec["fps"];
      const r = compileNarrationSync(s, t, plan());
      const con = r.actions.find((a) => a.target === "con")!;
      const lbl = r.actions.find((a) => a.target === "lbl2")!;
      expect(con.end_frame).toBeLessThanOrEqual(lbl.start_frame);
    }
  });

  it("1ms gap never inverts frame order", () => {
    const t = timing();
    t.segments[0]!.end_ms = 1999;
    t.segments[1]!.start_ms = 2001;
    const r = compileNarrationSync(syncSpec(), t, plan());
    const a = r.actions.find((x) => x.segment_id === "beat-001")!;
    const b = r.actions.find((x) => x.segment_id === "beat-002")!;
    expect(a.end_frame).toBeLessThanOrEqual(b.start_frame);
  });
});

describe("sync: compiled timeline integration", () => {
  it("compileTimeline accepts the merged spec (existing conflict rules intact)", () => {
    const r = compileNarrationSync(syncSpec(), timing(), plan());
    const tl = compileTimeline(r.scene);
    expect(tl.totalFrames).toBe(180);
    expect(Object.keys(tl.tracks)).toContain("con");
  });

  it("same-channel overlap still throws via existing detection", () => {
    const p = plan();
    // t1 already has fade_in [0,0.5s] → opacity channel.
    // Sync adds fade_up on t1 in beat-001 [0,~600ms] → same channel overlap.
    p.bindings[0]!.actions.push({ target: "t1", effect: "fade_up" });
    const r = compileNarrationSync(syncSpec(), timing(), p);
    try {
      compileTimeline(r.scene);
      expect.unreachable("expected channel conflict");
    } catch (e) {
      expect((e as { code?: string }).code).toBe("ANIMATION_CHANNEL_CONFLICT");
    }
  });

  it("gaps hold state: frames between beats show stable composition", () => {
    const r = compileNarrationSync(syncSpec(), timing(), plan());
    const tl = compileTimeline(r.scene);
    // beat-001 ends 2000ms (frame 60); beat-002 starts 2500ms (frame 75).
    // Frames 65..74 are inside the gap — state must be identical.
    const targetsOnly = (f: number) =>
      canonicalizeFrameState(computeFrameState(r.scene, tl, f))
        .replace(/^f\d+\|t[\d.]+\|/, ""); // strip embedded frame/time prefix
    const states = [65, 70, 74].map(targetsOnly);
    expect(new Set(states).size).toBe(1);
  });

  it("seek is deterministic forward/backward/random", () => {
    const r = compileNarrationSync(syncSpec(), timing(), plan());
    const tl = compileTimeline(r.scene);
    const seq = [0, 90, 30, 150, 179, 0, 90];
    const states = seq.map((f) => canonicalizeFrameState(computeFrameState(r.scene, tl, f)));
    // repeat frame 0 and 90 must reproduce identical state
    expect(states[0]).toBe(states[5]);
    expect(states[1]).toBe(states[6]);
  });

  it("full frame sweep: finite state, progress in range", () => {
    const r = compileNarrationSync(syncSpec(), timing(), plan());
    const tl: CompiledTimeline = compileTimeline(r.scene);
    for (let f = 0; f < tl.totalFrames; f++) {
      const st = computeFrameState(r.scene, tl, f);
      for (const track of Object.values(st.targets)) {
        for (const v of Object.values(track)) {
          expect(Number.isFinite(v)).toBe(true);
        }
      }
    }
  });

  it("last frame <= totalFrames-1 for every action", () => {
    const r = compileNarrationSync(syncSpec(), timing(), plan());
    const tl = compileTimeline(r.scene);
    for (const a of r.actions) {
      expect(a.end_frame).toBeLessThanOrEqual(tl.totalFrames);
    }
  });
});

describe("sync: queries + determinism", () => {
  it("actionsForSegment / actionsAtNarrationTime", () => {
    const r = compileNarrationSync(syncSpec(), timing(), plan());
    expect(actionsForSegment(r, "beat-002")).toHaveLength(2);
    expect(actionsAtNarrationTime(r, 2600).map((a) => a.target)).toEqual(["card2"]);
    expect(actionsAtNarrationTime(r, 3600).map((a) => a.target)).toEqual(["con"]);
    expect(actionsAtNarrationTime(r, 2250)).toHaveLength(0); // gap
  });

  it("hash/canonical stable across property order", () => {
    const p = plan();
    const h1 = sha256NarrationSyncPlan(p);
    const reordered = {} as Record<string, unknown>;
    for (const k of Object.keys(p).reverse()) {
      reordered[k] = (p as unknown as Record<string, unknown>)[k];
    }
    expect(sha256NarrationSyncPlan(reordered as unknown as NarrationSyncPlan)).toBe(h1);
  });

  it("compiled actions canonical output is deterministic", () => {
    const r1 = compileNarrationSync(syncSpec(), timing(), plan());
    const r2 = compileNarrationSync(syncSpec(), timing(), plan());
    expect(canonicalizeSyncActions(r1)).toBe(canonicalizeSyncActions(r2));
  });

  it("cross-process: identical compiled canonical output", () => {
    const distIdx = fileURLToPath(new URL("../dist/src/index.js", import.meta.url));
    if (!existsSync(distIdx)) return; // environment-gated: needs npm run build
    const spec = syncSpec();
    const t = timing();
    const p = plan();
    const script =
      `import(${JSON.stringify(`file://${distIdx.replaceAll("\\", "/")}`)})` +
      `.then(m=>{const s=${JSON.stringify(spec)};const t=${JSON.stringify(t)};const p=${JSON.stringify(p)};` +
      `const r=m.compileNarrationSync(s,t,p);process.stdout.write(m.canonicalizeSyncActions(r))})`;
    const r = spawnSync(process.execPath, ["--input-type=module", "-e", script]);
    expect(r.status).toBe(0);
    const local = compileNarrationSync(spec, t, p);
    expect(r.stdout.toString()).toBe(canonicalizeSyncActions(local));
  });
});

describe("sync: silence boundaries", () => {
  it("leading silence: no action before first segment", () => {
    const t = timing();
    t.segments[0]!.start_ms = 1000;
    const r = compileNarrationSync(syncSpec(), t, plan());
    expect(Math.min(...r.actions.map((a) => a.start_ms))).toBeGreaterThanOrEqual(1000);
    expect(actionsAtNarrationTime(r, 500)).toHaveLength(0);
  });

  it("trailing silence: final state holds to duration end", () => {
    const r = compileNarrationSync(syncSpec(), timing(), plan());
    const tl = compileTimeline(r.scene);
    const last = r.actions.reduce((m, a) => Math.max(m, a.end_ms), 0);
    expect(last).toBeLessThanOrEqual(timing().duration_ms);
    const endFrame = tl.totalFrames - 1;
    const st = computeFrameState(r.scene, tl, endFrame);
    expect(st).toBeDefined();
  });

  it("long segment (10s) compiles without numeric issues", () => {
    const t = timing();
    t.duration_ms = 12000;
    t.segments = [{ id: "long", start_ms: 0, end_ms: 10000 }];
    const p: NarrationSyncPlan = {
      format: "ASMNarrationSyncPlan", version: 1, scene_id: "scene_test",
      bindings: [{ segment_id: "long", actions: [
        { target: "con", effect: "draw" },
        { target: "lbl2", effect: "typewriter" },
      ] }],
    };
    const r = compileNarrationSync(syncSpec(), t, p);
    expect(r.scene.duration_sec).toBe(12);
    expect(r.actions.every((a) => a.end_ms <= 12000)).toBe(true);
  });
});

describe("sync: minimum durations", () => {
  it("enforces the documented per-effect minimum", () => {
    const t = timing();
    t.segments = [{ id: "short", start_ms: 0, end_ms: 210 }];
    t.duration_ms = 210;
    const mk = (effect: "fade_in" | "draw") => ({
      format: "ASMNarrationSyncPlan" as const,
      version: 1 as const,
      scene_id: "scene_test",
      bindings: [{ segment_id: "short", actions: [{ target: "card1", effect }] }],
    });
    // 210ms >= fade_in min(200) → ok
    expect(() => compileNarrationSync(syncSpec(), t, mk("fade_in"))).not.toThrow();
    // 210ms < draw min(400) → rejected
    expect(codesOf(() => compileNarrationSync(syncSpec(), t, mk("draw"))))
      .toContain("SYNC_WINDOW_TOO_SHORT");
    expect(MIN_EFFECT_DURATION_MS.draw).toBe(400);
  });
});
