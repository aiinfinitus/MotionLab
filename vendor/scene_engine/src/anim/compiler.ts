/**
 * Timeline compiler: SceneSpec animations → CompiledTimeline.
 *
 * All seconds→frame conversion happens ONCE here via `secondsToFrame`
 * (the single rounding authority: Math.round). Every later stage works
 * purely in integer frames.
 *
 * Frame model:
 *   totalFrames = round(duration_sec * fps)
 *   valid frame range: 0 <= f < totalFrames
 *   animation covers [startFrame, endFrame), progress = (f-start)/dur
 *   durationFrames = max(1, secondsToFrame(duration_sec)) — a spec
 *   duration that quantizes to 0 frames becomes a 1-frame instant.
 *   Scene tail: an animation whose endFrame >= totalFrames renders its
 *   AFTER state on the last frame (totalFrames-1) so scene-final
 *   compositions are reachable before capture.
 */

import type { SceneSpec, Animation, AnimationParams, Easing } from "../schema/types.js";
import { secondsToFrame } from "../schema/validator.js";
import { renderError } from "../renderer/errors.js";
import { EFFECT_CHANNELS, type Channel } from "./channels.js";

export interface CompiledAnimation {
  id: string;
  targetId: string;
  effect: Animation["effect"];
  /** First active frame (progress 0). */
  startFrame: number;
  /** >=1 after quantization clamp. */
  durationFrames: number;
  /** First AFTER frame = startFrame + durationFrames. */
  endFrame: number;
  easing: Easing;
  params: AnimationParams;
  /** Channels this animation writes. */
  channels: readonly Channel[];
  /** Declaration order — stable tie-break. */
  order: number;
  /** typewriter: total grapheme units (compile-time, deterministic). */
  textUnits?: number;
}

/** Element kinds each effect may legally target. */
export const EFFECT_TARGET_TYPES: Record<Animation["effect"], ReadonlySet<string>> = {
  fade_in: new Set(["text", "image", "shape", "svg", "icon", "arrow", "connector", "chart", "group"]),
  fade_out: new Set(["text", "image", "shape", "svg", "icon", "arrow", "connector", "chart", "group"]),
  fade_up: new Set(["text", "image", "shape", "svg", "icon", "arrow", "connector", "chart", "group"]),
  fade_down: new Set(["text", "image", "shape", "svg", "icon", "arrow", "connector", "chart", "group"]),
  slide_left: new Set(["text", "image", "shape", "svg", "icon", "chart", "group"]),
  slide_right: new Set(["text", "image", "shape", "svg", "icon", "chart", "group"]),
  scale_in: new Set(["text", "image", "shape", "svg", "icon", "chart", "group"]),
  scale_out: new Set(["text", "image", "shape", "svg", "icon", "chart", "group"]),
  draw: new Set(["connector", "arrow", "svg", "icon", "shape"]),
  reveal: new Set(["text", "image", "shape", "svg", "icon", "chart", "group"]),
  typewriter: new Set(["text"]),
  count_up: new Set(["text", "chart"]),
  path_motion: new Set(["text", "image", "shape", "svg", "icon", "group"]),
};

/** Deterministic grapheme count (Intl.Segmenter; Node and Chromium agree). */
function graphemeCount(text: string): number {
  const seg = new Intl.Segmenter("en", { granularity: "grapheme" });
  return [...seg.segment(text)].length;
}

export interface TargetTrack {
  targetId: string;
  animations: CompiledAnimation[]; // sorted by startFrame, then order
}

export interface CompiledTimeline {
  fps: number;
  durationSec: number;
  totalFrames: number;
  animations: CompiledAnimation[];
  /** targetId → ordered animations. */
  tracks: Record<string, TargetTrack>;
  /** Ids of SceneSpec elements that remain hidden at all frames. */
  hiddenTargets: string[];
}

export function compileTimeline(spec: SceneSpec): CompiledTimeline {
  const totalFrames = Math.round(spec.duration_sec * spec.fps);
  const elementIds = new Set(spec.elements.map((e) => e.id));

  const elById = new Map(spec.elements.map((e) => [e.id, e]));
  const animations: CompiledAnimation[] = spec.animations.map((a, i) => {
    const el = elById.get(a.target);
    if (!elementIds.has(a.target) || !el) {
      throw renderError(
        "ANIMATION_TARGET_NOT_FOUND",
        a.id,
        `Animation "${a.id}" targets unknown element "${a.target}".`,
      );
    }
    if (!EFFECT_TARGET_TYPES[a.effect].has(el.type)) {
      throw renderError(
        "ANIMATION_COMPILE_FAILED",
        a.id,
        `Effect "${a.effect}" cannot target element type "${el.type}".`,
      );
    }
    if (a.effect === "path_motion" && !(a.params?.d && a.params.d.length > 0)) {
      throw renderError(
        "ANIMATION_PATH_INVALID",
        a.id,
        `path_motion on "${a.target}" requires a declarative params.d path.`,
      );
    }
    const startFrame = secondsToFrame(a.start_sec, spec.fps);
    const durationFrames = Math.max(1, secondsToFrame(a.duration_sec, spec.fps));
    const ca: CompiledAnimation = {
      id: a.id,
      targetId: a.target,
      effect: a.effect,
      startFrame,
      durationFrames,
      endFrame: startFrame + durationFrames,
      easing: a.easing ?? "ease",
      params: a.params ?? {},
      channels: EFFECT_CHANNELS[a.effect],
      order: i,
    };
    if (a.effect === "typewriter" && el.type === "text") {
      ca.textUnits = graphemeCount(el.content);
    }
    return ca;
  });

  // Per-target tracks, stable order; same-channel overlap = conflict.
  const tracks: Record<string, TargetTrack> = {};
  const byTarget = new Map<string, CompiledAnimation[]>();
  for (const a of animations) {
    const list = byTarget.get(a.targetId) ?? [];
    list.push(a);
    byTarget.set(a.targetId, list);
  }
  for (const [targetId, list] of byTarget) {
    list.sort((x, y) => x.startFrame - y.startFrame || x.order - y.order);
    for (let i = 0; i < list.length; i++) {
      for (let j = i + 1; j < list.length; j++) {
        const a = list[i]!, b = list[j]!;
        if (b.startFrame >= a.endFrame) break; // sorted → no overlap later
        const shared = a.channels.find((c) => b.channels.includes(c));
        if (shared) {
          throw renderError(
            "ANIMATION_CHANNEL_CONFLICT",
            targetId,
            `Animations "${a.id}" and "${b.id}" overlap on channel "${shared}" for target "${targetId}".`,
          );
        }
      }
    }
    tracks[targetId] = { targetId, animations: list };
  }

  const hiddenTargets = spec.elements
    .filter((e) => e.visibility === "hidden")
    .map((e) => e.id);

  return {
    fps: spec.fps,
    durationSec: spec.duration_sec,
    totalFrames,
    animations,
    tracks,
    hiddenTargets,
  };
}
