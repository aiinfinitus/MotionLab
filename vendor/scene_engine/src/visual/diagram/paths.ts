/**
 * Phase 7C — original procedural SVG path primitives for the semantic
 * diagram vocabulary. Every generator is a pure deterministic function:
 * same inputs → same path string. No randomness, no copied geometry.
 *
 * Convention: all generators emit path `d` strings in LOCAL pixel
 * coordinates matching the element's viewBox "0 0 w h" (viewBox = pixel
 * box — the layout resolver maps it to a px-sized placement).
 * Coordinates are rounded to 2 decimals for canonical serialization.
 */

/** Canonical 2-decimal rounding for path coordinates. */
export const n = (v: number): number => Math.round(v * 100) / 100;

const P = (...xs: Array<number | string>): string =>
  xs.map((x) => (typeof x === "number" ? String(n(x)) : x)).join(" ");

/** Rounded rectangle path. */
export function roundedRectD(w: number, h: number, r: number): string {
  const rr = Math.min(r, w / 2, h / 2);
  return P("M", rr, 0, "L", w - rr, 0, "Q", w, 0, w, rr,
    "L", w, h - rr, "Q", w, h, w - rr, h,
    "L", rr, h, "Q", 0, h, 0, h - rr,
    "L", 0, rr, "Q", 0, 0, rr, 0, "Z");
}

/** Stadium/capsule path — radius = half the short side. */
export function capsuleD(w: number, h: number): string {
  return roundedRectD(w, h, Math.min(w, h) / 2);
}

/** Flat-top hexagon node (horizontal cuts at 20% of width). */
export function hexD(w: number, h: number): string {
  const c = Math.min(w * 0.2, h * 0.5);
  return P("M", c, 0, "L", w - c, 0, "L", w, h / 2,
    "L", w - c, h, "L", c, h, "L", 0, h / 2, "Z");
}

/** Decision diamond (rhombus). */
export function diamondD(w: number, h: number): string {
  return P("M", w / 2, 0, "L", w, h / 2, "L", w / 2, h, "L", 0, h / 2, "Z");
}

/** Ellipse path (center cx,cy; radii rx,ry) as two arcs. */
export function ellipseD(cx: number, cy: number, rx: number, ry: number): string {
  return P("M", cx - rx, cy,
    "A", rx, ry, 0, 1, 0, cx + rx, cy,
    "A", rx, ry, 0, 1, 0, cx - rx, cy, "Z");
}

/**
 * Ring / annulus path (donut). Outer circle clockwise + inner circle
 * counter-clockwise — the nonzero fill rule punches the hole.
 */
export function ringD(cx: number, cy: number, rOuter: number, rInner: number): string {
  return P(
    "M", cx - rOuter, cy,
    "A", rOuter, rOuter, 0, 1, 0, cx + rOuter, cy,
    "A", rOuter, rOuter, 0, 1, 0, cx - rOuter, cy, "Z",
    "M", cx - rInner, cy,
    "A", rInner, rInner, 0, 1, 1, cx + rInner, cy,
    "A", rInner, rInner, 0, 1, 1, cx - rInner, cy, "Z");
}

/**
 * Open arc path (no fill) from angle a0 to a1 (radians, 0 = +x axis,
 * positive clockwise in screen space). Returns the path plus the
 * endpoint and outward tangent — enough to attach an arrowhead.
 */
export function arcD(
  cx: number, cy: number, rx: number, ry: number,
  a0: number, a1: number,
): { d: string; endX: number; endY: number; tangent: number } {
  const x0 = cx + rx * Math.cos(a0), y0 = cy + ry * Math.sin(a0);
  const x1 = cx + rx * Math.cos(a1), y1 = cy + ry * Math.sin(a1);
  const delta = a1 - a0;
  const large = Math.abs(delta) > Math.PI ? 1 : 0;
  const sweep = delta >= 0 ? 1 : 0;
  // Tangent direction at the endpoint (derivative of parametric ellipse).
  const tx = -rx * Math.sin(a1), ty = ry * Math.cos(a1);
  const tangent = Math.atan2(delta >= 0 ? ty : -ty, delta >= 0 ? tx : -tx);
  return {
    d: P("M", x0, y0, "A", rx, ry, 0, large, sweep, x1, y1),
    endX: x1, endY: y1, tangent,
  };
}

/** Filled arrowhead triangle: tip at (x,y), opening backwards at angle. */
export function arrowheadD(x: number, y: number, angle: number, size: number): string {
  const back = angle + Math.PI;
  const spread = Math.PI / 7; // ~25.7° half-angle
  const p1x = x + size * Math.cos(back - spread);
  const p1y = y + size * Math.sin(back - spread);
  const p2x = x + size * Math.cos(back + spread);
  const p2y = y + size * Math.sin(back + spread);
  return P("M", x, y, "L", p1x, p1y, "L", p2x, p2y, "Z");
}

/**
 * Deterministic "organic" chamber blob — a closed cubic bezier loop with
 * fixed, parameterized asymmetry (k 0..1 shifts control-point spread).
 * No randomness: same (w,h,k) → same blob. k=0 yields a capsule-like form.
 */
export function chamberD(w: number, h: number, k = 0.35): string {
  const kk = Math.max(0, Math.min(1, k));
  const ax = w * (0.28 + 0.08 * kk);
  const ay = h * (0.30 - 0.10 * kk);
  const bx = w * (0.72 - 0.06 * kk);
  return P(
    "M", w * 0.5, h * 0.06,
    "C", bx, h * 0.02, w * (0.97), h * (0.30), w * 0.94, h * 0.52,
    "C", w * 0.98, h * 0.78, bx, h * 0.97, w * 0.5, h * 0.95,
    "C", ax, h * 0.99, w * 0.02, h * 0.80, w * 0.05, h * 0.54,
    "C", w * 0.01, ay, ax, h * 0.04, w * 0.5, h * 0.06, "Z");
}

/**
 * Square bracket (grouping mark) for ranges/layers.
 * side: which edge the bracket hugs — "top" opens downward, etc.
 */
export function bracketD(w: number, h: number, side: "top" | "bottom" | "left" | "right"): string {
  const t = Math.min(h, w, 18); // tick length
  switch (side) {
    case "top":
      return P("M", 0, t, "L", 0, 0, "L", w, 0, "L", w, t);
    case "bottom":
      return P("M", 0, h - t, "L", 0, h, "L", w, h, "L", w, h - t);
    case "left":
      return P("M", t, 0, "L", 0, 0, "L", 0, h, "L", t, h);
    default:
      return P("M", w - t, 0, "L", w, 0, "L", w, h, "L", w - t, h);
  }
}

/**
 * Extruded layer slab — parallelogram top face + front face, the classic
 * stratum/stack look. depth = vertical extrusion px.
 */
export function layerSlabD(w: number, h: number, skew: number): string {
  const s = Math.min(skew, w * 0.3);
  return P("M", s, 0, "L", w, 0, "L", w - s, h, "L", 0, h, "Z");
}

/** Horizontal continuum axis with end caps: line + small end ticks. */
export function axisD(w: number, tick: number): string {
  return P("M", 0, tick, "L", 0, 0, "L", w, 0, "L", w, tick);
}

/** Small checkpoint diamond marker (pathway checkpoint). */
export function checkpointD(r: number): string {
  return diamondD(r * 2, r * 2);
}

/** Terminal ring marker (pathway start/end states). */
export function terminalD(r: number, inner: number): string {
  return ringD(r, r, r, inner);
}

/** Sine wave segment — generic "wave" flow motif (deterministic). */
export function waveD(w: number, amp: number, periods = 2): string {
  const half = w / (periods * 2);
  let d = P("M", 0, amp);
  for (let i = 0; i < periods; i++) {
    d += " " + P("q", half / 2, -amp, half, 0, "q", half / 2, amp, half, 0);
  }
  return d;
}

/**
 * Split/merge fork path: one stem branching into n arms (or the mirror).
 * direction "split": stem at left, arms fan right; "merge": inverse.
 * Stems/arms are cubic curves — deterministic, readable.
 */
export function forkD(
  w: number, h: number, arms: number, direction: "split" | "merge",
): { d: string; tips: Array<{ x: number; y: number; angle: number }> } {
  const midY = h / 2;
  const ds: string[] = [];
  const tips: Array<{ x: number; y: number; angle: number }> = [];
  const armYs: number[] = [];
  for (let i = 0; i < arms; i++) {
    armYs.push(arms === 1 ? midY : (h * (i + 0.5)) / arms);
  }
  for (const ay of armYs) {
    if (direction === "split") {
      ds.push(P("M", 0, midY, "C", w * 0.4, midY, w * 0.6, ay, w, ay));
      tips.push({ x: w, y: ay, angle: 0 });
    } else {
      ds.push(P("M", 0, ay, "C", w * 0.4, ay, w * 0.6, midY, w, midY));
      tips.push({ x: 0, y: ay, angle: Math.PI });
    }
  }
  return { d: ds.join(" "), tips };
}
