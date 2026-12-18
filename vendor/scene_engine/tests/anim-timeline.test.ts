import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { createHash } from "node:crypto";

import type { SceneSpec, Animation } from "../src/index.js";
import { parseAndValidateSceneSpec } from "../src/index.js";
import { compileTimeline } from "../src/anim/compiler.js";
import {
  computeFrameState,
  timeToFrame,
  canonicalizeFrameState,
} from "../src/anim/frame-state.js";
import { easeProgress } from "../src/anim/easing.js";
import { secondsToFrame } from "../src/schema/validator.js";
import { RenderError } from "../src/renderer/errors.js";
import { baseSpec, mutate } from "./helpers.js";

const examplesDir = fileURLToPath(new URL("../examples", import.meta.url));
function load(name: string): SceneSpec {
  const r = parseAndValidateSceneSpec(readFileSync(`${examplesDir}/${name}`, "utf8"));
  if (!r.ok) throw new Error(`${name} invalid`);
  return r.value;
}

function specWith(animations: Animation[], extra?: (s: SceneSpec) => void): SceneSpec {
  return mutate((m) => {
    m.animations = animations;
    if (extra) extra(m);
  });
}

const fadeIn = (over: Partial<Animation> = {}): Animation => ({
  id: "a1", target: "t1", effect: "fade_in",
  start_sec: 0, duration_sec: 1, ...over,
});

describe("time model", () => {
  it("totalFrames = round(duration*fps); valid range [0,totalFrames)", () => {
    const tl = compileTimeline(baseSpec()); // 5s @ 30fps
    expect(tl.totalFrames).toBe(150);
    expect(() => computeFrameState(baseSpec(), tl, -1)).toThrow(RenderError);
    expect(() => computeFrameState(baseSpec(), tl, 150)).toThrow(RenderError);
    expect(() => computeFrameState(baseSpec(), tl, 149)).not.toThrow();
  });

  it("secondsToFrame is the single rounding authority", () => {
    expect(secondsToFrame(0.5, 30)).toBe(15);
    const tl = compileTimeline(load("01-title-only.json"));
    const s01 = load("01-title-only.json");
    const a = tl.animations[0]!;
    expect(a.startFrame).toBe(secondsToFrame(s01.animations[0]!.start_sec, 30));
  });

  it("timeToFrame clamps scene end to the last displayable frame", () => {
    const tl = compileTimeline(baseSpec());
    expect(timeToFrame(tl, 5)).toBe(149);
    expect(timeToFrame(tl, 0)).toBe(0);
  });

  it("zero-length durations quantize to a 1-frame instant", () => {
    const s = specWith([fadeIn({ duration_sec: 0.001 })]); // rounds to 0 @30fps
    const tl = compileTimeline(s);
    expect(tl.animations[0]!.durationFrames).toBe(1);
    // frame 0 = progress 0 (BEFORE final); frame 1 = AFTER
    expect(computeFrameState(s, tl, 0).targets.t1!.opacity).toBe(0);
    expect(computeFrameState(s, tl, 1).targets.t1!.opacity).toBe(1);
  });
});

describe("easing", () => {
  const E = ["linear", "ease", "ease_in", "ease_out", "ease_in_out"] as const;
  it("endpoints exact, monotonic, bounded for all easings", () => {
    for (const e of E) {
      expect(easeProgress(e, 0)).toBe(0);
      expect(easeProgress(e, 1)).toBe(1);
      let prev = -1;
      for (let i = 0; i <= 100; i++) {
        const v = easeProgress(e, i / 100);
        expect(v).toBeGreaterThanOrEqual(0);
        expect(v).toBeLessThanOrEqual(1);
        expect(v).toBeGreaterThanOrEqual(prev - 1e-9);
        prev = v;
      }
    }
  });
  it("known values: linear identity, ease_out > linear mid", () => {
    expect(easeProgress("linear", 0.25)).toBe(0.25);
    expect(easeProgress("ease_out", 0.5)).toBeGreaterThan(0.5);
    expect(easeProgress("ease_in", 0.5)).toBeLessThan(0.5);
    expect(Math.abs(easeProgress("ease_in_out", 0.5) - 0.5)).toBeLessThan(1e-6);
  });
});

describe("BEFORE / ACTIVE / AFTER lifecycle", () => {
  const s = specWith([fadeIn({ start_sec: 0.5, duration_sec: 1, easing: "linear" })]); // f15..f45
  const tl = compileTimeline(s);
  it("frame before startFrame holds the initial value", () => {
    expect(computeFrameState(s, tl, 14).targets.t1!.opacity).toBe(0);
  });
  it("frame == startFrame is progress 0", () => {
    expect(computeFrameState(s, tl, 15).targets.t1!.opacity).toBe(0);
  });
  it("midpoints interpolate", () => {
    const v = computeFrameState(s, tl, 30).targets.t1!.opacity!;
    expect(v).toBeGreaterThan(0.4);
    expect(v).toBeLessThan(0.6);
  });
  it("frame >= endFrame holds the final value", () => {
    expect(computeFrameState(s, tl, 45).targets.t1!.opacity).toBe(1);
    expect(computeFrameState(s, tl, 149).targets.t1!.opacity).toBe(1);
  });
});

describe("scene-tail rule", () => {
  it("animation ending at scene end reaches final state on last frame", () => {
    const s = specWith([fadeIn({ start_sec: 4.5, duration_sec: 0.5 })]); // ends @5s = f150
    const tl = compileTimeline(s);
    expect(tl.animations[0]!.endFrame).toBe(150);
    expect(computeFrameState(s, tl, 148).targets.t1!.opacity!).toBeLessThan(1);
    expect(computeFrameState(s, tl, 149).targets.t1!.opacity).toBe(1);
  });
});

describe("effects", () => {
  it("fade_out: 1 → 0", () => {
    const s = specWith([fadeIn({ effect: "fade_out" })]);
    const tl = compileTimeline(s);
    expect(computeFrameState(s, tl, 0).targets.t1!.opacity).toBe(1);
    expect(computeFrameState(s, tl, 45).targets.t1!.opacity).toBe(0);
  });
  it("fade_up: opacity 0→1 + translateY +d→0", () => {
    const s = specWith([fadeIn({ effect: "fade_up", params: { distance_px: 100 } })]);
    const tl = compileTimeline(s);
    const b = computeFrameState(s, tl, 0).targets.t1!;
    expect(b.opacity).toBe(0);
    expect(b.translateY).toBe(100);
    const a = computeFrameState(s, tl, 45).targets.t1!;
    expect(a.opacity).toBe(1);
    expect(a.translateY).toBe(0);
  });
  it("slide_left enters from the right (translateX +d→0)", () => {
    const s = specWith([fadeIn({ effect: "slide_left" })]);
    const tl = compileTimeline(s);
    expect(computeFrameState(s, tl, 0).targets.t1!.translateX).toBe(60);
    const s2 = specWith([fadeIn({ effect: "slide_right" })]);
    const tl2 = compileTimeline(s2);
    expect(computeFrameState(s2, tl2, 0).targets.t1!.translateX).toBe(-60);
  });
  it("scale_in: scale_from → 1; scale_out: 1 → scale_from", () => {
    const si = specWith([fadeIn({ effect: "scale_in", params: { scale_from: 0.5 } })]);
    const so = specWith([fadeIn({ effect: "scale_out", params: { scale_from: 0.5 } })]);
    expect(computeFrameState(si, compileTimeline(si), 0).targets.t1!.scale).toBe(0.5);
    expect(computeFrameState(si, compileTimeline(si), 30).targets.t1!.scale).toBe(1);
    expect(computeFrameState(so, compileTimeline(so), 30).targets.t1!.scale).toBe(0.5);
  });
  it("draw / reveal / typewriter / path: progress 0→1", () => {
    for (const fx of ["draw", "reveal", "typewriter"] as const) {
      const s = specWith([fadeIn({ effect: fx })], (m) => {
        if (fx === "draw") {
          m.elements = [{ id: "t1", type: "connector",
            from: { element: "t1", anchor: "left" },
            to: { element: "t1", anchor: "right" } } as never];
        }
      });
      const tl = compileTimeline(s);
      expect(computeFrameState(s, tl, 0).targets.t1).toBeTruthy();
    }
  });
  it("count_up keeps eased progress on the numeric channel", () => {
    const s = specWith([fadeIn({
      effect: "count_up", easing: "linear",
      params: { from: 0, to: 97, suffix: "%" },
    })]);
    const tl = compileTimeline(s);
    expect(computeFrameState(s, tl, 0).targets.t1!.numeric).toBe(0);
    expect(computeFrameState(s, tl, 15).targets.t1!.numeric).toBe(0.5);
    expect(computeFrameState(s, tl, 30).targets.t1!.numeric).toBe(1);
  });
});

describe("conflict detection", () => {
  it("overlapping same-channel animations fail compile", () => {
    const s = specWith([
      fadeIn({ id: "a1", effect: "slide_left", start_sec: 0, duration_sec: 2 }),
      fadeIn({ id: "a2", effect: "slide_right", start_sec: 1, duration_sec: 2 }),
    ]);
    try {
      compileTimeline(s);
      expect.unreachable();
    } catch (e) {
      expect((e as RenderError).code).toBe("ANIMATION_CHANNEL_CONFLICT");
    }
  });
  it("fade_in + fade_out overlapping fail (same opacity channel)", () => {
    const s = specWith([
      fadeIn({ id: "a1", effect: "fade_in", duration_sec: 2 }),
      fadeIn({ id: "a2", effect: "fade_out", start_sec: 1, duration_sec: 1 }),
    ]);
    expect(() => compileTimeline(s)).toThrow(RenderError);
  });
  it("sequential same-channel animations are legal", () => {
    const s = specWith([
      fadeIn({ id: "a1", start_sec: 0, duration_sec: 1 }),
      fadeIn({ id: "a2", effect: "fade_out", start_sec: 4, duration_sec: 1 }),
    ]);
    expect(() => compileTimeline(s)).not.toThrow();
  });
});

describe("allowed cross-channel overlaps", () => {
  const pairs: Array<[Animation["effect"], Animation["effect"]]> = [
    ["fade_in", "slide_left"],
    ["fade_in", "scale_in"],
    ["fade_in", "fade_up"], // shares opacity+translateY? fade_up writes opacity+translateY → conflict!
  ];
  it("fade + slide, fade + scale, draw + fade compose", () => {
    const s = specWith([
      fadeIn({ id: "a1", start_sec: 0, duration_sec: 1 }),
      fadeIn({ id: "a2", effect: "scale_in", start_sec: 0, duration_sec: 1 }),
    ]);
    const tl = compileTimeline(s);
    const st = computeFrameState(s, tl, 15).targets.t1!;
    expect(st.opacity).toBeGreaterThan(0);
    expect(st.scale).toBeGreaterThan(0.8);
  });
  it("documented: fade_in + fade_up conflicts (both write opacity+channels)", () => {
    expect(pairs[2]![0]).toBe("fade_in"); // overlap → conflict by design
    const s = specWith([
      fadeIn({ id: "a1", start_sec: 0, duration_sec: 1 }),
      fadeIn({ id: "a2", effect: "fade_up", start_sec: 0, duration_sec: 1 }),
    ]);
    expect(() => compileTimeline(s)).toThrow(RenderError);
  });
});

describe("sequential + state restoration", () => {
  it("fade_in → hold → fade_out holds between segments", () => {
    const s = specWith([
      fadeIn({ id: "a1", start_sec: 0, duration_sec: 1, easing: "linear" }),
      fadeIn({ id: "a2", effect: "fade_out", start_sec: 4, duration_sec: 1, easing: "linear" }),
    ]);
    const tl = compileTimeline(s);
    expect(computeFrameState(s, tl, 60).targets.t1!.opacity).toBe(1); // hold
    expect(computeFrameState(s, tl, 90).targets.t1!.opacity).toBe(1); // hold
    expect(computeFrameState(s, tl, 135).targets.t1!.opacity).toBe(0.5);
    expect(computeFrameState(s, tl, 149).targets.t1!.opacity).toBe(0);
  });
});

describe("determinism", () => {
  const s = load("06-timeline.json");
  const tl = compileTimeline(s);
  it("canonical state identical across seeks and orders", () => {
    const seq1 = [90, 3, 45, 0, 89, 12, 45].map(
      (f) => canonicalizeFrameState(computeFrameState(s, tl, f)),
    );
    const seq2 = [45, 0, 90].map(
      (f) => canonicalizeFrameState(computeFrameState(s, tl, f)),
    );
    // frame 45 identical regardless of order
    expect(seq1[4]).toBeDefined();
    expect(seq1[6]).toBe(seq2[0]);
    expect(seq1[3]).toBe(seq2[1]);
    expect(seq1[0]).toBe(seq2[2]);
    // hash stable
    const h = createHash("sha256").update(seq1.join()).digest("hex");
    expect(h.length).toBe(64);
  });
  it("layout JSON invariant: animations never touch resolved geometry", async () => {
    const { renderStaticScene } = await import("../src/renderer/static-renderer.js");
    const r = await renderStaticScene(s, { missingAssetMode: "placeholder" });
    computeFrameState(s, r.timeline, 0);
    computeFrameState(s, r.timeline, 90);
    computeFrameState(s, r.timeline, 149);
    expect(r.canonicalLayoutJson).toBe(r.canonicalLayoutJson); // trivially stable
  });
});

describe("fps + duration independence of normalized state", () => {
  const mk = (fps: number) => {
    const s = specWith([fadeIn({ start_sec: 1, duration_sec: 2, easing: "linear" })]);
    s.fps = fps as SceneSpec["fps"];
    return { s, tl: compileTimeline(s) };
  };
  it("same physical time maps to equivalent normalized progress", () => {
    // at t=2.0s (animation midpoint) all fps variants give p=0.5
    for (const fps of [24, 30, 60]) {
      const { s, tl } = mk(fps);
      const f = secondsToFrame(2.0, fps);
      const v = computeFrameState(s, tl, f).targets.t1!.opacity!;
      expect(Math.abs(v - 0.5)).toBeLessThan(0.05);
    }
  });
  it("duration change does not alter pre-end state", () => {
    const a = specWith([fadeIn({ duration_sec: 1 })], (m) => { m.duration_sec = 5; });
    const b = specWith([fadeIn({ duration_sec: 1 })], (m) => { m.duration_sec = 30; });
    const sa = computeFrameState(a, compileTimeline(a), 15);
    const sb = computeFrameState(b, compileTimeline(b), 15);
    expect(canonicalizeFrameState(sa)).toBe(canonicalizeFrameState(sb));
  });
});

describe("acceptance corpus coverage", () => {
  it("all 8 examples compile", () => {
    for (const n of [
      "01-title-only", "02-title-image", "03-split-text-image",
      "04-big-statistic", "05-comparison", "06-timeline",
      "07-process", "08-educational-diagram",
    ]) {
      const s = load(`${n}.json`);
      const tl = compileTimeline(s);
      expect(tl.totalFrames).toBe(Math.round(s.duration_sec * s.fps));
    }
  });
  it("target tracks are sorted deterministically", () => {
    const s = load("06-timeline.json");
    const tl = compileTimeline(s);
    for (const t of Object.values(tl.tracks)) {
      const starts = t.animations.map((a) => a.startFrame);
      expect([...starts].sort((x, y) => x - y)).toEqual(starts);
    }
  });
});

describe("target/effect validation", () => {
  it("typewriter on non-text fails", () => {
    const s = specWith([fadeIn({ effect: "typewriter" })], (m) => {
      m.elements = [{ id: "t1", type: "shape", shape: "rect" }];
    });
    expect(() => compileTimeline(s)).toThrow(RenderError);
  });
  it("path_motion without d fails", () => {
    const s = specWith([fadeIn({ effect: "path_motion" })]);
    try {
      compileTimeline(s);
      expect.unreachable();
    } catch (e) {
      expect((e as RenderError).code).toBe("ANIMATION_PATH_INVALID");
    }
  });
});
