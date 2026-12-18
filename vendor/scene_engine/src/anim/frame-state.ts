/**
 * FrameState — pure per-frame animation state, computable in Node without
 * a browser. The ONLY inputs are the compiled timeline + frame index, so
 * seeking is idempotent, order-independent, and canonical-hashable.
 */

import type { SceneSpec } from "../schema/types.js";
import { secondsToFrame } from "../schema/validator.js";
import { renderError } from "../renderer/errors.js";
import { easeProgress } from "./easing.js";
import {
  DEFAULT_DISTANCE_PX,
  DEFAULT_SCALE_FROM,
  type Channel,
} from "./channels.js";
import type { CompiledTimeline, CompiledAnimation } from "./compiler.js";

/** Channel values are numeric; `text`/`numeric`/`draw`/`reveal`/`path`
 * hold eased progress ∈[0,1] — DOM formatting is an application detail. */
export type TargetState = Partial<Record<Channel, number>>;

export interface FrameState {
  frame: number;
  timeSec: number;
  targets: Record<string, TargetState>;
}

/** clamp/normalize: kills float dust at endpoints. */
const EPS = 1e-9;
function norm(v: number): number {
  if (Math.abs(v) < EPS) return 0;
  if (Math.abs(v - 1) < EPS) return 1;
  return Math.round(v * 1e6) / 1e6;
}

function channelRange(a: CompiledAnimation, ch: Channel): { from: number; to: number } {
  const d = a.params.distance_px ?? DEFAULT_DISTANCE_PX;
  const s = a.params.scale_from ?? DEFAULT_SCALE_FROM;
  switch (a.effect) {
    case "fade_in":
      return { from: 0, to: 1 };
    case "fade_out":
      return { from: 1, to: 0 };
    case "fade_up":
      return ch === "translateY" ? { from: d, to: 0 } : { from: 0, to: 1 };
    case "fade_down":
      return ch === "translateY" ? { from: -d, to: 0 } : { from: 0, to: 1 };
    case "slide_left": // enters from the right, traveling leftward
      return { from: d, to: 0 };
    case "slide_right": // enters from the left, traveling rightward
      return { from: -d, to: 0 };
    case "scale_in":
      return { from: s, to: 1 };
    case "scale_out":
      return { from: 1, to: s };
    default:
      // draw, reveal, typewriter, count_up, path_motion: progress 0→1
      return { from: 0, to: 1 };
  }
}

type Phase = "before" | "active" | "after";

function phaseOf(a: CompiledAnimation, f: number, totalFrames: number): Phase {
  if (f < a.startFrame) return "before";
  if (f >= a.endFrame) return "after";
  // Scene-tail rule: an animation ending at/after scene end reaches its
  // final state on the last displayable frame.
  if (f === totalFrames - 1 && a.endFrame >= totalFrames) return "after";
  return "active";
}

/**
 * Compute absolute state at frame f. Valid range: 0 <= f < totalFrames.
 * Per channel, the governing animation is the last one whose startFrame
 * <= f (hold semantics); if none has started, the first animation's
 * initial value applies.
 */
export function computeFrameState(
  spec: SceneSpec,
  tl: CompiledTimeline,
  frame: number,
): FrameState {
  if (!Number.isInteger(frame) || frame < 0 || frame >= tl.totalFrames) {
    throw renderError(
      "ANIMATION_FRAME_OUT_OF_RANGE",
      `frame ${frame}`,
      `Frame ${frame} outside valid range [0, ${tl.totalFrames}).`,
    );
  }
  const targets: Record<string, TargetState> = {};
  const hidden = new Set(tl.hiddenTargets);

  for (const track of Object.values(tl.tracks)) {
    const anims = track.animations;
    // channels touched by this target, in declared order
    const chanAnims = new Map<Channel, CompiledAnimation[]>();
    for (const a of anims) {
      for (const ch of a.channels) {
        const l = chanAnims.get(ch) ?? [];
        l.push(a);
        chanAnims.set(ch, l);
      }
    }
    const state: TargetState = {};
    for (const [ch, list] of chanAnims) {
      // governing segment: last animation with startFrame <= f, else first
      let gov = list[0]!;
      for (const a of list) {
        if (a.startFrame <= frame) gov = a; else break;
      }
      const ph = phaseOf(gov, frame, tl.totalFrames);
      const range = channelRange(gov, ch);
      let v: number;
      if (ph === "before") v = range.from;
      else if (ph === "after") v = range.to;
      else {
        const p = (frame - gov.startFrame) / gov.durationFrames;
        v = range.from + (range.to - range.from) * easeProgress(gov.easing, p);
      }
      state[ch] = norm(v);
    }
    if (Object.keys(state).length > 0 || hidden.has(track.targetId)) {
      targets[track.targetId] = state;
    }
  }
  return {
    frame,
    timeSec: norm(frame / tl.fps),
    targets,
  };
}

/** Map seconds → canonical frame; clamps the scene-end boundary to the
 * last displayable frame (documented final-state access). */
export function timeToFrame(tl: CompiledTimeline, seconds: number): number {
  const f = secondsToFrame(seconds, tl.fps);
  return Math.min(Math.max(0, f), Math.max(0, tl.totalFrames - 1));
}

/** Canonical serialization — byte-identical for identical state. */
export function canonicalizeFrameState(st: FrameState): string {
  const order: Channel[] = [
    "opacity", "translateX", "translateY", "scale",
    "reveal", "draw", "text", "numeric", "path",
  ];
  const targets = Object.keys(st.targets)
    .sort()
    .map((id) => {
      const t = st.targets[id]!;
      const chans = order
        .filter((c) => t[c] !== undefined)
        .map((c) => `${c}=${t[c]!.toFixed(6)}`)
        .join(",");
      return `${id}{${chans}}`;
    });
  return `f${st.frame}|t${st.timeSec.toFixed(6)}|${targets.join("|")}\n`;
}
