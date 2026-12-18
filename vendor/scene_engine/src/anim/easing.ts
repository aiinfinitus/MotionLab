/**
 * Deterministic easing — exact cubic-bezier solver matching CSS semantics.
 * linear, ease, ease_in, ease_out, ease_in_out. Input/output ∈ [0,1],
 * endpoints exact, monotonic. No browser delegation.
 */

import type { Easing } from "../schema/types.js";

type Bezier = readonly [number, number, number, number];

/** CSS-standard control points. */
const CURVES: Record<Easing, Bezier> = {
  linear: [0, 0, 1, 1],
  ease: [0.25, 0.1, 0.25, 1],
  ease_in: [0.42, 0, 1, 1],
  ease_out: [0, 0, 0.58, 1],
  ease_in_out: [0.42, 0, 0.58, 1],
};

/** b = [x1, y1, x2, y2] cubic-bezier control points (endpoints 0,0/1,1). */
function sampleX(b: Bezier, t: number): number {
  const u = 1 - t;
  return 3 * u * u * t * b[0] + 3 * u * t * t * b[2] + t * t * t;
}
function sampleY(b: Bezier, t: number): number {
  const u = 1 - t;
  return 3 * u * u * t * b[1] + 3 * u * t * t * b[3] + t * t * t;
}
function sampleDx(b: Bezier, t: number): number {
  const u = 1 - t;
  return 3 * u * u * b[0] + 6 * u * t * (b[2] - b[0]) + 3 * t * t * (1 - b[2]);
}

/** Solve y = bezier(x) for progress p∈[0,1] via Newton + bisection fallback. */
export function easeProgress(easing: Easing, p: number): number {
  if (p <= 0) return 0;
  if (p >= 1) return 1;
  if (easing === "linear") return p;
  const b = CURVES[easing];
  let t = p;
  for (let i = 0; i < 8; i++) {
    const x = sampleX(b, t) - p;
    if (Math.abs(x) < 1e-7) return sampleY(b, t);
    const d = sampleDx(b, t);
    if (Math.abs(d) < 1e-7) break;
    t -= x / d;
  }
  let lo = 0, hi = 1;
  t = p;
  for (let i = 0; i < 40; i++) {
    const x = sampleX(b, t);
    if (Math.abs(x - p) < 1e-7) break;
    if (x < p) lo = t; else hi = t;
    t = (lo + hi) / 2;
  }
  return sampleY(b, t);
}
