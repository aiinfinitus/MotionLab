/**
 * Phase 7C — diagram composition builders.
 *
 * Each builder is a pure function: (model, region, ctx) → appends
 * SceneSpec v1 elements to ctx. All geometry is computed deterministically
 * here; the layout resolver materializes intrinsic sizes and the browser
 * does authoritative text fit. No randomness, no adaptive loops.
 */

import type { Rect } from "../../renderer/geometry.js";
import { rect } from "../../renderer/geometry.js";
import { roleTypography, estimateTextWidth, fitTextSize } from "../../renderer/typography.js";
import { chooseReadableTextColor } from "../contrast.js";
import type { ComposeCtx, Variant, NodeKind } from "./compose.js";
import {
  emitNode, emitSvg, emitText, emitConnector, emitGroup,
  arrowheadPath, variantPaint, absPos,
} from "./compose.js";
import type { SvgPathSpec } from "./compose.js";
import {
  n, arcD, arrowheadD, bracketD, roundedRectD, ellipseD, ringD,
  diamondD, layerSlabD, chamberD,
} from "./paths.js";

// ── shared types ───────────────────────────────────────────────

export interface NodeInput {
  label?: string;
  icon?: string;
  variant?: Variant;
  sub?: string;
}

export interface BuiltRef { id: string; box: Rect }

const clamp = (v: number, lo: number, hi: number): number =>
  Math.max(lo, Math.min(hi, v));

/** Deterministic label-driven node size (bounded). */
function nodeSizeFor(ctx: ComposeCtx, label: string | undefined, base: number): number {
  if (!label) return base;
  const rt = roleTypography(ctx.theme, "label", ctx.W);
  const need = estimateTextWidth(label, Math.round(rt.preferred * 0.9), rt.weight);
  return Math.round(clamp(Math.max(base, need * 1.25), base * 0.75, base * 1.8));
}

// ── cycle ──────────────────────────────────────────────────────

export interface CycleModel {
  nodes: NodeInput[];
  direction?: "clockwise" | "counterclockwise";
  center?: NodeInput;
  nodeKind?: NodeKind;
}

/** Nodes on an ellipse + arc segments with arrowheads between them. */
export function buildCycle(model: CycleModel, region: Rect, ctx: ComposeCtx): BuiltRef[] {
  const count = model.nodes.length;
  const cx = region.x + region.w / 2;
  const cy = region.y + region.h / 2;
  const nodeD0 = Math.round(clamp(Math.min(region.w, region.h) / (count * 0.9), 110, 190));
  const gap0 = nodeD0 * 0.42;
  let rx = region.w / 2 - nodeD0 / 2 - 10;
  let ry = region.h / 2 - nodeD0 / 2 - 10;
  // Keep the ring inside the region.
  rx = Math.max(80, rx); ry = Math.max(80, ry);

  const dir = model.direction === "counterclockwise" ? -1 : 1;
  const kind = model.nodeKind ?? "circle";

  // Arcs behind nodes — each arc stops just outside the node boundary.
  // The flow layer gets a TIGHT box around the ring (local coords) so it
  // never collides with unrelated scene furniture.
  const pad = Math.ceil(Math.max(14, ctx.tokens.strokes.normal * ctx.tokens.connector.arrowScale)) + 4;
  const flowX = cx - rx - pad, flowY = cy - ry - pad;
  const flowW = rx * 2 + pad * 2, flowH = ry * 2 + pad * 2;
  const lcx = rx + pad, lcy = ry + pad; // ring center in local coords
  const arcPaths: SvgPathSpec[] = [];
  const arcStroke = Math.max(3, ctx.tokens.strokes.normal);
  const headSize = Math.max(14, arcStroke * ctx.tokens.connector.arrowScale);
  for (let i = 0; i < count; i++) {
    const a0 = -Math.PI / 2 + dir * (i * 2 * Math.PI) / count;
    const a1 = -Math.PI / 2 + dir * ((i + 1) * 2 * Math.PI) / count;
    // Angular half-width of a node box along the ellipse.
    const node = model.nodes[i]!;
    const next = model.nodes[(i + 1) % count]!;
    const dI = nodeSizeFor(ctx, node.label ?? node.icon, nodeD0);
    const dJ = nodeSizeFor(ctx, next.label ?? next.icon, nodeD0);
    const gapI = Math.asin(clamp((dI / 2 + gap0 * 0.3) / Math.max(rx, ry), 0.05, 0.45));
    const gapJ = Math.asin(clamp((dJ / 2 + gap0 * 0.3) / Math.max(rx, ry), 0.05, 0.45));
    const s0 = a0 + dir * gapI;
    const s1 = a1 - dir * gapJ;
    if (dir > 0 ? s1 <= s0 : s1 >= s0) continue; // degenerate: nodes nearly touch
    const arc = arcD(lcx, lcy, rx, ry, s0, s1);
    arcPaths.push({ d: arc.d, fill: "transparent", stroke: ctx.tokens.colors.connector, stroke_width: arcStroke });
    arcPaths.push({ d: arrowheadD(arc.endX, arc.endY, arc.tangent, headSize), fill: ctx.tokens.colors.connector });
  }
  emitSvg(ctx, "cyc__flow", flowX, flowY, flowW, flowH, arcPaths, -1);

  const out: BuiltRef[] = [];
  model.nodes.forEach((node, i) => {
    const a = -Math.PI / 2 + dir * (i * 2 * Math.PI) / count;
    const d = nodeSizeFor(ctx, node.label ?? node.icon, nodeD0);
    const ref = emitNode(ctx, {
      id: `cyc_n${i}`, kind, variant: node.variant ?? (i % 3 === 0 ? "primary" : i % 3 === 1 ? "secondary" : "accent"),
      cx: cx + rx * Math.cos(a), cy: cy + ry * Math.sin(a),
      w: d, h: d, label: node.label, icon: node.icon,
    });
    out.push(ref);
  });

  if (model.center) {
    const cd = Math.round(Math.min(rx, ry) * 0.9);
    const ref = emitNode(ctx, {
      id: "cyc_center", kind: "double_ring", variant: model.center.variant ?? "neutral",
      cx, cy, w: clamp(cd, 120, 220), h: clamp(cd, 120, 220),
      label: model.center.label, icon: model.center.icon,
    });
    // The hub sits inside the ring's bounding rect by design — wrap flow
    // layer + hub in one group (children switch to group-local coords) so
    // collision audits see them as related.
    const flow = ctx.elements.find((e) => e.id === "cyc__flow");
    if (flow) flow.position = absPos(0, 0);
    const hubGroup = ctx.elements.find((e) => e.id === ref.id);
    if (hubGroup) hubGroup.position = absPos(ref.box.x - flowX, ref.box.y - flowY);
    emitGroup(ctx, "cyc_wrap", flowX, flowY, ["cyc__flow", "cyc_center"], -1);
  }
  return out;
}

// ── hierarchy ──────────────────────────────────────────────────

export interface HierNode extends NodeInput {
  children?: HierNode[];
}

export interface HierarchyModel {
  root: HierNode;
  orientation?: "top_down" | "left_right";
  nodeKind?: NodeKind;
}

interface Measured { model: HierNode; w: number; h: number; children: Measured[] }

function measureTree(
  m: HierNode, ctx: ComposeCtx, nodeW: number, nodeH: number,
  gap: number, lr: boolean,
): Measured {
  const kids = (m.children ?? []).map((c) => measureTree(c, ctx, nodeW, nodeH, gap, lr));
  const own = lr ? nodeH : nodeSizeFor(ctx, m.label ?? m.icon, nodeW);
  const childSpan =
    kids.reduce((a, k) => a + (lr ? k.h : k.w), 0) + Math.max(0, kids.length - 1) * gap;
  const w = lr ? nodeW : Math.max(own, childSpan);
  const h = lr ? Math.max(nodeH, childSpan) : nodeH;
  return { model: m, w, h, children: kids };
}

function depthOf(m: HierNode): number {
  return 1 + Math.max(0, ...(m.children ?? []).map(depthOf));
}

/**
 * Bounded recursive tree layout: each subtree gets an extent equal to the
 * max of its own node and the sum of children; children are centered
 * next-to/under the parent in declaration order. Deterministic, O(n).
 * top_down: levels along y, siblings along x. left_right: transposed.
 */
export function buildHierarchy(model: HierarchyModel, region: Rect, ctx: ComposeCtx): BuiltRef[] {
  const depth = depthOf(model.root);
  const lr = model.orientation === "left_right";
  const gapX = Math.round(clamp(region.w * 0.03, 24, 72));
  const gapY = Math.round(clamp(region.h * 0.09, 32, 80));
  const gap = lr ? gapX : gapX; // sibling gap on the spread axis
  const nodeW = Math.round(clamp(region.w * 0.16, 130, 240));
  const nodeH = Math.round(clamp((region.h - gapY * (depth - 1)) / depth, 64, 120));
  const kind = model.nodeKind ?? "rounded";

  const tree = measureTree(model.root, ctx, nodeW, nodeH, gap, lr);
  const treeSpan = lr ? tree.h : tree.w;
  const regionSpan = lr ? region.h : region.w;
  const levelSpan = lr ? nodeW * depth + gapY * (depth - 1) : nodeH * depth + gapY * (depth - 1);
  const levelRegion = lr ? region.w : region.h;
  const scale = Math.min(1, regionSpan / treeSpan, levelRegion / levelSpan);

  const out: BuiltRef[] = [];
  let uid = 0;
  const place = (t: Measured, x: number, y: number, level: number): BuiltRef => {
    const w = t.w * scale;
    const h = t.h * scale;
    const selfW = nodeSizeFor(ctx, t.model.label ?? t.model.icon, nodeW) * scale;
    const selfH = Math.min(nodeH * scale, selfW * 0.72 + 40);
    const ref = emitNode(ctx, {
      id: `h_${uid++}`,
      kind, variant: t.model.variant ?? (level === 0 ? "primary" : "neutral"),
      cx: lr ? x + nodeW * scale / 2 : x + w / 2,
      cy: lr ? y + h / 2 : y + selfH / 2,
      w: lr ? Math.min(selfW, nodeW * scale) : selfW,
      h: lr ? nodeH * scale : selfH,
      label: t.model.label, icon: t.model.icon,
    });
    out.push(ref);
    const kidsSpan = t.children.reduce((a, k) => a + (lr ? k.h : k.w), 0) * scale
      + Math.max(0, t.children.length - 1) * gap * scale;
    if (lr) {
      let ky = y + (h - kidsSpan) / 2;
      for (const k of t.children) {
        const child = place(k, x + (nodeW + gapY) * scale, ky, level + 1);
        emitConnector(ctx, `e_${ref.id}_${child.id}`,
          ref.id, "right", child.id, "left",
          { kind: "elbow", marker: "arrow", arrow: false, width: Math.max(2, ctx.tokens.strokes.normal) });
        ky += k.h * scale + gap * scale;
      }
    } else {
      let kx = x + (w - kidsSpan) / 2;
      for (const k of t.children) {
        const child = place(k, kx, y + (nodeH + gapY) * scale, level + 1);
        emitConnector(ctx, `e_${ref.id}_${child.id}`,
          ref.id, "bottom", child.id, "top",
          { kind: "elbow", marker: "arrow", arrow: false, width: Math.max(2, ctx.tokens.strokes.normal) });
        kx += k.w * scale + gap * scale;
      }
    }
    return ref;
  };
  if (lr) {
    const sx = region.x + Math.max(0, (region.w - levelSpan * scale) / 2);
    place(tree, sx, region.y + (region.h - tree.h * scale) / 2, 0);
  } else {
    const sy = region.y + Math.max(0, (region.h - levelSpan * scale) / 2);
    place(tree, region.x + (region.w - tree.w * scale) / 2, sy, 0);
  }
  return out;
}

// ── radial ─────────────────────────────────────────────────────

export interface RadialModel {
  hub: NodeInput;
  satellites: NodeInput[];
  nodeKind?: NodeKind;
}

/** Central hub + satellites on a ring; spokes stop at boundaries. */
export function buildRadial(model: RadialModel, region: Rect, ctx: ComposeCtx): BuiltRef[] {
  const nSat = model.satellites.length;
  const cx = region.x + region.w / 2;
  const cy = region.y + region.h / 2;
  const hubD = Math.round(clamp(Math.min(region.w, region.h) * 0.22, 130, 230));
  const satD0 = Math.round(clamp(Math.min(region.w, region.h) / (nSat * 0.72), 96, 170));
  const rx = Math.max(90, region.w / 2 - satD0 / 2 - 16);
  const ry = Math.max(90, region.h / 2 - satD0 / 2 - 16);

  const hub = emitNode(ctx, {
    id: "rad_hub", kind: "hub", variant: model.hub.variant ?? "primary",
    cx, cy, w: hubD, h: hubD, label: model.hub.label, icon: model.hub.icon,
  });
  const out: BuiltRef[] = [hub];

  model.satellites.forEach((s, i) => {
    const a = -Math.PI / 2 + (i * 2 * Math.PI) / nSat;
    const d = nodeSizeFor(ctx, s.label ?? s.icon, satD0);
    const ref = emitNode(ctx, {
      id: `rad_s${i}`, kind: model.nodeKind ?? "circle",
      variant: s.variant ?? "neutral",
      cx: cx + rx * Math.cos(a), cy: cy + ry * Math.sin(a), w: d, h: d,
      label: s.label, icon: s.icon,
    });
    emitConnector(ctx, `rad_e${i}`, hub.id, "auto", ref.id, "auto",
      { marker: "none", arrow: false, width: Math.max(2, ctx.tokens.strokes.thin + 1) });
    out.push(ref);
  });
  return out;
}

// ── layered ────────────────────────────────────────────────────

export interface LayeredModel {
  layers: NodeInput[];
  orientation?: "vertical" | "horizontal";
  style?: "flat" | "strata";
}

/** Stacked bands (flat) or extruded slabs (strata) — generic layers. */
export function buildLayered(model: LayeredModel, region: Rect, ctx: ComposeCtx): BuiltRef[] {
  const count = model.layers.length;
  const horiz = model.orientation === "horizontal";
  const gap = Math.round(clamp((horiz ? region.w : region.h) * 0.03, 14, 40));
  const out: BuiltRef[] = [];

  if (model.style === "strata" && !horiz) {
    const skew = Math.round(region.w * 0.04);
    const bh = Math.round((region.h - gap * (count - 1)) / count);
    const bw = Math.round(region.w * 0.86);
    const bx = region.x + (region.w - bw) / 2 + skew;
    const paintOrder: Variant[] = ["primary", "secondary", "accent", "success", "warning", "danger"];
    model.layers.forEach((l, i) => {
      const paint = variantPaint(ctx, l.variant ?? paintOrder[i % paintOrder.length]!);
      const y = region.y + i * (bh + gap);
      // Slab + label in one free group — the label sits ON the slab, so
      // they are intentionally related for the collision audit.
      const slabId = `lay_s${i}`;
      ctx.elements.push({
        id: slabId, type: "svg",
        viewBox: `0 0 ${bw} ${bh}`,
        paths: [{ d: layerSlabD(bw, bh, skew), fill: paint.fill, stroke: paint.stroke, stroke_width: ctx.tokens.strokes.normal }],
        position: absPos(0, 0),
      });
      const rt = roleTypography(ctx.theme, "label", ctx.W);
      const size = Math.min(rt.preferred, Math.round(bh * 0.4));
      ctx.elements.push({
        id: `lay_t${i}`, type: "text", role: "label",
        content: l.label ?? `Layer ${i + 1}`,
        font_size: size, font_weight: 700, align: "left",
        color: paint.text,
        position: absPos(skew + 24, bh / 2 - size * 0.65),
      });
      emitGroup(ctx, `lay_g${i}`, bx, y, [slabId, `lay_t${i}`]);
      out.push({ id: `lay_g${i}`, box: rect(bx, y, bw, bh) });
    });
    return out;
  }

  const bw = horiz ? Math.round((region.w - gap * (count - 1)) / count) : region.w;
  const bh = horiz ? region.h : Math.round((region.h - gap * (count - 1)) / count);
  model.layers.forEach((l, i) => {
    const x = region.x + (horiz ? i * (bw + gap) : 0);
    const y = region.y + (horiz ? 0 : i * (bh + gap));
    const ref = emitNode(ctx, {
      id: `lay_n${i}`, kind: "rounded", variant: l.variant ?? "neutral",
      cx: x + bw / 2, cy: y + bh / 2, w: bw, h: bh,
      icon: l.icon, label: l.label, sub: l.sub,
    });
    out.push(ref);
  });
  return out;
}

// ── system map ─────────────────────────────────────────────────

export interface SystemMapModel {
  stages: NodeInput[];
  /** Optional labelled feedback path last → first (drawn below). */
  feedback?: string;
  nodeKind?: NodeKind;
}

/** Generic source → transform → sink chain with optional feedback arc. */
export function buildSystemMap(model: SystemMapModel, region: Rect, ctx: ComposeCtx): BuiltRef[] {
  const count = model.stages.length;
  const gap = Math.round(clamp(region.w * 0.05, 40, 120));
  const nodeW = Math.round(clamp((region.w - gap * (count - 1)) / count, 150, 300));
  const nodeH = Math.round(clamp(region.h * 0.42, 120, 240));
  const y = region.y + (region.h - nodeH) / 2;
  const kind = model.nodeKind ?? "capsule";
  const out: BuiltRef[] = [];

  const total = nodeW * count + gap * (count - 1);
  let x = region.x + (region.w - total) / 2;
  let prev: BuiltRef | undefined;
  model.stages.forEach((s, i) => {
    const ref = emitNode(ctx, {
      id: `sys_n${i}`, kind, variant: s.variant ?? "neutral",
      cx: x + nodeW / 2, cy: y + nodeH / 2, w: nodeW, h: nodeH,
      icon: s.icon, label: s.label, sub: s.sub,
    });
    if (prev) {
      emitConnector(ctx, `sys_e${i}`, prev.id, "right", ref.id, "left",
        { marker: "arrow", width: Math.max(3, ctx.tokens.strokes.normal) });
    }
    prev = ref;
    out.push(ref);
    x += nodeW + gap;
  });

  if (model.feedback && out.length > 1) {
    const first = out[0]!.box;
    const last = out[out.length - 1]!.box;
    const yb = Math.min(region.y + region.h - 20, last.y + last.h + 34);
    const arcH = Math.max(24, yb - (last.y + last.h));
    const sw = Math.max(3, ctx.tokens.strokes.normal);
    emitSvg(ctx, "sys_feedback", first.x + first.w / 2, last.y + last.h,
      last.x + last.w / 2 - (first.x + first.w / 2), arcH + sw, [
        {
          d: `M ${n(last.x + last.w / 2 - (first.x + first.w / 2))} 0 ` +
            `C ${n(last.x + last.w / 2 - (first.x + first.w / 2))} ${n(arcH)} ${n(0)} ${n(arcH)} 0 ${n(arcH)}` +
            ` L 0 ${n(arcH - 1)}`,
          fill: "transparent", stroke: ctx.tokens.colors.connector, stroke_width: sw,
        },
        arrowheadPath(ctx, 4, arcH - 2, Math.PI / 2 + Math.PI, sw),
      ]);
    if (model.feedback) {
      const rt = roleTypography(ctx.theme, "caption", ctx.W);
      emitText(ctx, "sys_fb_lbl", model.feedback,
        (first.x + last.x + last.w) / 2, last.y + last.h + arcH + 8,
        { role: "caption", size: Math.min(rt.preferred, 26), color: ctx.tokens.colors.mutedForeground },
        { centerX: (first.x + last.x + last.w) / 2 });
    }
  }
  return out;
}

// ── annotated object ───────────────────────────────────────────

export interface AnnotatedCallout {
  text: string;
  /** Anchor on the focal object, normalized 0..1. */
  ax: number; ay: number;
}

export interface AnnotatedObjectModel {
  /** Focal visual: "chamber" blob | "cell" (ring + chamber) | "vessel". */
  focal?: "chamber" | "cell" | "vessel";
  variant?: Variant;
  /** Internal labels: normalized position inside the focal object. */
  internal?: Array<{ text: string; ax: number; ay: number }>;
  callouts: AnnotatedCallout[];
  /** Optional leader-line endpoint markers. Default dot. */
  marker?: "dot" | "none";
}

/**
 * Generalizes the 08 diagram: a focal vector object + internal labels +
 * lane-placed external callout chips with leader lines. Lane assignment
 * is deterministic (anchor quadrant → lane, ordered along the lane axis
 * = simple crossing minimization).
 */
export function buildAnnotatedObject(
  model: AnnotatedObjectModel, region: Rect, ctx: ComposeCtx,
): BuiltRef[] {
  const lanes: Record<string, AnnotatedCallout[]> = { left: [], right: [], top: [], bottom: [] };
  for (const c of model.callouts) {
    const dx = Math.abs(c.ax - 0.5), dy = Math.abs(c.ay - 0.5);
    if (dx >= dy) lanes[c.ax < 0.5 ? "left" : "right"]!.push(c);
    else lanes[c.ay < 0.5 ? "top" : "bottom"]!.push(c);
  }
  // Order along lane axis for crossing minimization.
  lanes.left!.sort((a, b) => a.ay - b.ay);
  lanes.right!.sort((a, b) => a.ay - b.ay);
  lanes.top!.sort((a, b) => a.ax - b.ax);
  lanes.bottom!.sort((a, b) => a.ax - b.ax);

  const chipH = Math.round(clamp(region.h * 0.075, 44, 72));
  const laneDepth = chipH + Math.round(clamp(region.h * 0.04, 20, 56));
  const laneW = Math.round(clamp(region.w * 0.2, 150, 300));
  const sideLaneW = (lanes.left!.length > 0 ? laneW : 0) + (lanes.right!.length > 0 ? laneW : 0);
  const topLaneH = (lanes.top!.length > 0 ? laneDepth : 0);
  const botLaneH = (lanes.bottom!.length > 0 ? laneDepth : 0);

  // Focal occupies the lane-adjusted region (7B focal model, generalized).
  const avail = rect(
    region.x + (lanes.left!.length ? laneW : 0),
    region.y + topLaneH,
    region.w - sideLaneW,
    region.h - topLaneH - botLaneH,
  );
  const fSize = Math.round(Math.min(avail.w, avail.h) * 0.92);
  const fx = avail.x + (avail.w - fSize) / 2;
  const fy = avail.y + (avail.h - fSize) / 2;
  const paint = variantPaint(ctx, model.variant ?? "neutral");
  const sw = ctx.tokens.strokes.normal;

  const focalKids: string[] = [];
  const focalPaths: SvgPathSpec[] = [];
  if (model.focal === "cell" || model.focal === undefined) {
    // Generic cell-like: outer membrane ring + inner chamber + nucleus.
    const r = fSize / 2;
    focalPaths.push(
      { d: ringD(r, r, r - 3, r - 3 - Math.max(10, fSize * 0.035)), fill: paint.fill },
      { d: ellipseD(r, r, r - 3, r - 3), fill: "transparent", stroke: paint.stroke, stroke_width: sw },
      { d: chamberD(fSize * 0.72, fSize * 0.6, 0.3), fill: "transparent", stroke: paint.stroke, stroke_width: Math.max(2, sw * 0.6) },
    );
    // inner chamber path must be offset — paths share the viewBox, so
    // wrap the chamber in its own svg child instead.
    focalPaths.pop();
  } else if (model.focal === "vessel") {
    focalPaths.push(
      { d: roundedRectD(fSize - sw, fSize * 0.72 - sw, ctx.tokens.radii.large), fill: paint.fill, stroke: paint.stroke, stroke_width: sw },
    );
  } else {
    focalPaths.push(
      { d: chamberD(fSize - sw, fSize - sw, 0.4), fill: paint.fill, stroke: paint.stroke, stroke_width: sw },
    );
  }

  const focalBodyId = "obj__body";
  focalKids.push(focalBodyId);
  ctx.elements.push({
    id: focalBodyId, type: "svg",
    viewBox: `0 0 ${fSize} ${fSize}`,
    paths: focalPaths,
    position: absPos(0, 0),
  });

  // Inner chamber as separate child for the "cell" look.
  if (model.focal === "cell" || model.focal === undefined) {
    const cw = fSize * 0.72, ch = fSize * 0.6;
    const cx0 = (fSize - cw) / 2, cy0 = (fSize - ch) / 2 + fSize * 0.02;
    ctx.elements.push({
      id: "obj__inner", type: "svg",
      viewBox: `0 0 ${Math.round(cw)} ${Math.round(ch)}`,
      paths: [{ d: chamberD(cw, ch, 0.3), fill: "transparent", stroke: paint.stroke, stroke_width: Math.max(2, sw * 0.6) }],
      position: absPos(cx0, cy0),
    });
    focalKids.push("obj__inner");
    // nucleus
    const nw = fSize * 0.3;
    ctx.elements.push({
      id: "obj__core", type: "svg",
      viewBox: `0 0 ${Math.round(nw)} ${Math.round(nw * 0.72)}`,
      paths: [{ d: ellipseD(nw / 2, nw * 0.36, nw / 2 - 3, nw * 0.36 - 3), fill: ctx.tokens.colors.accent, stroke: paint.stroke, stroke_width: Math.max(2, sw * 0.8) }],
      position: absPos((fSize - nw) / 2, fSize * 0.44),
    });
    focalKids.push("obj__core");
  }

  // Internal labels inside the focal group.
  const il = model.internal ?? [];
  il.forEach((t, i) => {
    const rt = roleTypography(ctx.theme, "label", ctx.W);
    const size = Math.min(rt.preferred, Math.round(fSize * 0.075));
    const tw = estimateTextWidth(t.text, size, rt.weight);
    ctx.elements.push({
      id: `obj_il${i}`, type: "text", role: "label", content: t.text,
      font_size: size, align: "center", max_lines: 2,
      color: paint.text,
      position: absPos(t.ax * fSize - tw / 2, t.ay * fSize),
    });
    focalKids.push(`obj_il${i}`);
  });
  emitGroup(ctx, "obj__focal", fx, fy, focalKids, 0);

  // Callout endpoint markers at the anchor points (group children).
  const markerR = Math.max(6, Math.round(fSize * 0.014));
  model.callouts.forEach((c, i) => {
    if (model.marker === "none") return;
    ctx.elements.push({
      id: `obj_mk${i}`, type: "svg",
      viewBox: `0 0 ${markerR * 2} ${markerR * 2}`,
      paths: [{ d: ellipseD(markerR, markerR, markerR - 1, markerR - 1), fill: ctx.tokens.colors.connector }],
      position: absPos(c.ax * fSize - markerR, c.ay * fSize - markerR),
    });
    focalKids.push(`obj_mk${i}`);
  });

  // Lane callouts: sized-to-content chips centered in the lane band,
  // leader line chip → endpoint marker on the focal object.
  const chipW = laneW;
  const placeLane = (list: AnnotatedCallout[], lane: "left" | "right" | "top" | "bottom") => {
    const rt = roleTypography(ctx.theme, "label", ctx.W);
    // Top/bottom lanes share the focal span horizontally: divide it into
    // non-overlapping slots. Side lanes use the full lane depth.
    const effW = lane === "top" || lane === "bottom"
      ? Math.min(chipW, Math.floor(avail.w / Math.max(1, list.length)) - 14)
      : chipW;
    list.forEach((c, i) => {
      const idx = model.callouts.indexOf(c);
      const cap = Math.min(rt.preferred, Math.round(chipH * 0.44));
      const size = fitTextSize(c.text, rt.weight, rt.lineHeight, effW - 18, Math.round(chipH * 1.5), cap, rt.min, 2);
      // The intrinsic text box spans the longest line — hard-wrap at the
      // space nearest the midpoint when it would overflow the lane.
      let content = c.text;
      if (estimateTextWidth(content, size, rt.weight) > effW - 18) {
        const words = content.split(" ");
        if (words.length > 1) {
          let best = 0, bestD = Infinity;
          let acc = 0;
          for (let wi = 0; wi < words.length - 1; wi++) {
            acc += words[wi]!.length;
            const d = Math.abs(acc - content.length / 2);
            if (d < bestD) { bestD = d; best = wi; }
          }
          content = words.slice(0, best + 1).join(" ") + "\n" + words.slice(best + 1).join(" ");
        }
      }
      let cx0: number, y: number, fromAnchor: "left" | "right" | "top" | "bottom";
      if (lane === "right") {
        cx0 = region.x + region.w - chipW / 2;
        y = avail.y + (avail.h / (list.length + 1)) * (i + 1) - chipH / 2;
        fromAnchor = "left";
      } else if (lane === "left") {
        cx0 = region.x + chipW / 2;
        y = avail.y + (avail.h / (list.length + 1)) * (i + 1) - chipH / 2;
        fromAnchor = "right";
      } else if (lane === "top") {
        cx0 = avail.x + (avail.w * (i + 0.5)) / list.length;
        y = region.y;
        fromAnchor = "bottom";
      } else {
        cx0 = avail.x + (avail.w * (i + 0.5)) / list.length;
        y = region.y + region.h - chipH;
        fromAnchor = "top";
      }
      emitText(ctx, `obj_c${idx}`, content, 0, y,
        { size, weight: 600, maxLines: 2 }, { centerX: cx0 });
      // Leader line: chip → marker on the focal object.
      const toId = model.marker === "none" ? "obj__focal" : `obj_mk${idx}`;
      const toAnchor = lane === "right" ? "right" : lane === "left" ? "left" : lane === "top" ? "top" : "bottom";
      emitConnector(ctx, `obj_l${idx}`, `obj_c${idx}`, fromAnchor, toId,
        model.marker === "none" ? toAnchor : "center",
        { kind: lane === "top" || lane === "bottom" ? "straight" : "elbow", marker: "none", arrow: false, width: Math.max(2, sw * 0.8) });
    });
  };
  placeLane(lanes.left!, "left");
  placeLane(lanes.right!, "right");
  placeLane(lanes.top!, "top");
  placeLane(lanes.bottom!, "bottom");

  return [{ id: "obj__focal", box: rect(fx, fy, fSize, fSize) }];
}

// ── cause → effect ─────────────────────────────────────────────

export interface CauseEffectModel {
  causes: NodeInput[];
  event: NodeInput;
  effects: NodeInput[];
}

/** causes (left column) → focal event (center) → effects (right column). */
export function buildCauseEffect(model: CauseEffectModel, region: Rect, ctx: ComposeCtx): BuiltRef[] {
  const nodeW = Math.round(clamp(region.w * 0.24, 170, 300));
  const nodeH = Math.round(clamp(region.h * 0.14, 60, 110));
  const evW = Math.round(clamp(region.w * 0.24, 180, 320));
  const evH = Math.round(clamp(region.h * 0.22, 110, 190));
  const cxE = region.x + region.w / 2;
  const cyE = region.y + region.h / 2;

  const ev = emitNode(ctx, {
    id: "ce_event", kind: "diamond", variant: model.event.variant ?? "accent",
    cx: cxE, cy: cyE, w: evW, h: evH, label: model.event.label, icon: model.event.icon,
  });
  const out: BuiltRef[] = [ev];

  const column = (
    list: NodeInput[], x0: number, dir: "in" | "out",
  ): void => {
    const gap = Math.round(clamp(region.h * 0.05, 20, 56));
    const total = nodeH * list.length + gap * (list.length - 1);
    let y = cyE - total / 2;
    list.forEach((s, i) => {
      const ref = emitNode(ctx, {
        id: `ce_${dir}${i}`, kind: "rounded", variant: s.variant ?? (dir === "in" ? "secondary" : "primary"),
        cx: x0 + nodeW / 2, cy: y + nodeH / 2, w: nodeW, h: nodeH,
        label: s.label, icon: s.icon,
      });
      if (dir === "in") {
        emitConnector(ctx, `ce_i${i}`, ref.id, "right", ev.id, "left",
          { kind: "elbow", marker: "arrow", width: Math.max(3, ctx.tokens.strokes.normal) });
      } else {
        emitConnector(ctx, `ce_o${i}`, ev.id, "right", ref.id, "left",
          { kind: "elbow", marker: "arrow", width: Math.max(3, ctx.tokens.strokes.normal) });
      }
      out.push(ref);
      y += nodeH + gap;
    });
  };
  column(model.causes, region.x + Math.round(region.w * 0.06), "in");
  column(model.effects, region.x + region.w - nodeW - Math.round(region.w * 0.06), "out");
  return out;
}

// ── comparison map ─────────────────────────────────────────────

export interface ComparisonMapModel {
  left: { label: string; items: string[]; variant?: Variant };
  right: { label: string; items: string[]; variant?: Variant };
  shared?: { label: string; items: string[] };
}

/**
 * Two overlapping outline rings (abstract Venn) — left-specific,
 * shared center, right-specific. Emitted inside one free group so the
 * intentional overlap is intra-group (audit treats members as related).
 * Children use group-local coordinates.
 */
export function buildComparisonMap(model: ComparisonMapModel, region: Rect, ctx: ComposeCtx): BuiltRef[] {
  // All coordinates below are LOCAL to the cmp group (= region origin).
  const cx = region.w / 2;
  const cy = region.h / 2;
  const r = Math.round(Math.min(region.h * 0.4, region.w * 0.21));
  const overlap = Math.round(r * 0.72);
  const lx = cx - overlap / 2 - r / 2;
  const rx2 = cx + overlap / 2 + r / 2;

  const lp = variantPaint(ctx, model.left.variant ?? "secondary");
  const rp = variantPaint(ctx, model.right.variant ?? "primary");
  const kids: string[] = [];

  // Left ring first, right ring on top (paint order = z).
  const ring = (id: string, cxr: number, paint: { fill: string; stroke: string }) => {
    ctx.elements.push({
      id, type: "svg",
      viewBox: `0 0 ${r * 2} ${r * 2}`,
      paths: [{
        d: ellipseD(r, r, r - 3, r - 3),
        fill: paint.fill, stroke: paint.stroke,
        stroke_width: ctx.tokens.strokes.normal,
      }],
      position: absPos(cxr - r, cy - r),
    });
    kids.push(id);
  };
  ring("cmp_left", lx, lp);
  ring("cmp_right", rx2, rp);

  const labelTop = cy - r - Math.round(region.h * 0.1);
  const head = (id: string, text: string, cxr: number) => {
    const rt = roleTypography(ctx.theme, "subtitle", ctx.W);
    const w = estimateTextWidth(text, rt.preferred, rt.weight);
    ctx.elements.push({
      id, type: "text", role: "subtitle", content: text,
      font_size: rt.preferred, font_weight: 700, align: "center",
      color: ctx.theme.palette.ink,
      position: absPos(cxr - w / 2, labelTop),
    });
    kids.push(id);
  };
  head("cmp_lt", model.left.label, lx);
  head("cmp_rt", model.right.label, rx2);
  if (model.shared) head("cmp_ct", model.shared.label, cx);

  const listItems = (items: string[], cx0: number, color: string, idp: string) => {
    const rt = roleTypography(ctx.theme, "label", ctx.W);
    const size = Math.min(rt.preferred, Math.round(r * 0.2));
    const lh = Math.round(size * rt.lineHeight * 1.5);
    let y = cy - (items.length * lh) / 2;
    items.forEach((t, i) => {
      const w = estimateTextWidth(t, size, 600);
      ctx.elements.push({
        id: `${idp}${i}`, type: "text", role: "label", content: t,
        font_size: size, font_weight: 600, align: "center",
        color, max_lines: 1,
        position: absPos(cx0 - w / 2, y),
      });
      kids.push(`${idp}${i}`);
      y += lh;
    });
  };
  listItems(model.left.items, lx, lp.text, "cmp_li");
  listItems(model.right.items, rx2, rp.text, "cmp_ri");
  if (model.shared) {
    listItems(
      model.shared.items, cx,
      chooseReadableTextColor(
        ctx.theme.palette.surface,
        [ctx.theme.palette.ink, ctx.theme.palette.background],
      ),
      "cmp_ci",
    );
  }
  emitGroup(ctx, "cmp", region.x, region.y, kids, 0);
  return [{ id: "cmp", box: region }];
}

// ── continuum / scale ──────────────────────────────────────────

export interface ContinuumModel {
  stops: Array<{ label: string; sub?: string; variant?: Variant }>;
  minLabel?: string;
  maxLabel?: string;
}

/** Horizontal low→high axis with milestone markers + alternating labels. */
export function buildContinuum(model: ContinuumModel, region: Rect, ctx: ComposeCtx): BuiltRef[] {
  const count = model.stops.length;
  const sw = Math.max(3, ctx.tokens.strokes.normal);
  const axisY = region.y + Math.round(region.h * 0.5);
  const x0 = region.x + Math.round(region.w * 0.06);
  const x1 = region.x + region.w - Math.round(region.w * 0.06);
  // Axis line + end cap + arrowhead + milestone markers, all in one tight
  // band svg — the markers sit on the axis by design (intra-path overlap
  // is never a collision). Band height fits the tallest content.
  const head = Math.max(12, sw * ctx.tokens.connector.arrowScale);
  const mR = Math.round(clamp(region.h * 0.045, 14, 26));
  const bandT = Math.max(Math.ceil(head / 2), mR) + 2;
  const bandB = bandT;
  const lx0 = 0, lx1 = x1 - x0, ly = bandT;
  const paths: SvgPathSpec[] = [
    { d: `M ${n(lx0)} ${n(ly)} L ${n(lx1)} ${n(ly)}`, fill: "transparent", stroke: ctx.tokens.colors.connector, stroke_width: sw },
    { d: arrowheadD(lx1, ly, 0, head), fill: ctx.tokens.colors.connector },
    { d: `M ${n(lx0)} ${n(ly - Math.min(10, bandT - 1))} L ${n(lx0)} ${n(ly + Math.min(10, bandB - 1))}`, fill: "transparent", stroke: ctx.tokens.colors.connector, stroke_width: sw },
  ];
  // Milestone markers as extra paths inside the band svg, keeping
  // per-stop variant fills. Edge stops pull inward so the first clears
  // the end cap and the last clears the arrowhead.
  model.stops.forEach((s, i) => {
    const xRaw = ((lx1 - lx0) * i) / Math.max(1, count - 1);
    const x = clamp(xRaw, mR + 2, lx1 - head - mR + 2);
    const paint = variantPaint(ctx, s.variant ?? "primary");
    paths.push({
      d: ellipseD(x, ly, mR - 2, mR - 2),
      fill: paint.fill, stroke: paint.stroke,
      stroke_width: Math.max(2, sw * 0.8),
    });
  });
  emitSvg(ctx, "cont_axis", x0, axisY - bandT, lx1 - lx0 + 2, bandT + bandB, paths, -1);

  const out: BuiltRef[] = [];
  model.stops.forEach((s, i) => {
    const xRaw = ((x1 - x0) * i) / Math.max(1, count - 1);
    const x = x0 + clamp(xRaw, mR + 2, lx1 - head - mR + 2);
    const rt = roleTypography(ctx.theme, "label", ctx.W);
    const size = Math.min(rt.preferred, 30);
    const above = i % 2 === 0;
    emitText(ctx, `cont_l${i}`, s.label, 0,
      above ? axisY - mR - size - 14 : axisY + mR + 10,
      { size, weight: 600, maxLines: 2 }, { centerX: x });
    if (s.sub) {
      const srt = roleTypography(ctx.theme, "caption", ctx.W);
      emitText(ctx, `cont_s${i}`, s.sub, 0,
        above ? axisY - mR - size - 14 - srt.preferred * 1.2 : axisY + mR + 10 + size * 1.4,
        { role: "caption", size: Math.min(srt.preferred, 22), color: ctx.tokens.colors.mutedForeground, maxLines: 1 },
        { centerX: x });
    }
    out.push({ id: `cont_m${i}`, box: rect(x - mR, axisY - mR, mR * 2, mR * 2) });
  });
  // End captions sit in the lane opposite the end stops' labels so they
  // never stack on top of them (stop 0 is always above; the last stop is
  // above when count is odd).
  const capSize = Math.min(roleTypography(ctx.theme, "caption", ctx.W).preferred, 22);
  const capBelow = axisY + mR + 12;
  const capAbove = axisY - mR - capSize - 16;
  if (model.minLabel && count >= 2) {
    emitText(ctx, "cont_min", model.minLabel, 0, capBelow,
      { role: "caption", size: capSize, color: ctx.tokens.colors.mutedForeground, maxLines: 1 }, { centerX: x0 });
  }
  if (model.maxLabel && count >= 2) {
    emitText(ctx, "cont_max", model.maxLabel, 0, (count - 1) % 2 === 0 ? capBelow : capAbove,
      { role: "caption", size: capSize, color: ctx.tokens.colors.mutedForeground, maxLines: 1 }, { centerX: x1 });
  }
  return out;
}

// ── pathway ────────────────────────────────────────────────────

export interface PathwayModel {
  steps: NodeInput[];
  /** Index → branch node drawn below the path. */
  branch?: { at: number; node: NodeInput };
  /** Return connector branch → next main step. */
  returns?: boolean;
  checkpoints?: number[];        // step indices that get a marker
  terminal?: "marker" | "node";  // end marker style
}

/** Linear pathway + optional branch, checkpoints, terminal marker. */
export function buildPathway(model: PathwayModel, region: Rect, ctx: ComposeCtx): BuiltRef[] {
  const count = model.steps.length;
  const mainH = model.branch ? Math.round(region.h * 0.62) : region.h;
  const gap = Math.round(clamp(region.w * 0.04, 36, 110));
  const nodeW = Math.round(clamp((region.w - gap * (count - 1)) / count, 140, 260));
  const nodeH = Math.round(clamp(mainH * 0.5, 90, 170));
  const y = region.y + (mainH - nodeH) / 2;

  const out: BuiltRef[] = [];
  let x = region.x + Math.max(0, (region.w - (nodeW * count + gap * (count - 1))) / 2);
  let prev: BuiltRef | undefined;
  model.steps.forEach((s, i) => {
    const isLast = i === count - 1 && model.terminal === "marker";
    const ref = emitNode(ctx, {
      id: `pw_n${i}`,
      kind: isLast ? "double_ring" : model.checkpoints?.includes(i) ? "hex" : "capsule",
      variant: s.variant ?? (i === 0 ? "primary" : "neutral"),
      cx: x + nodeW / 2, cy: y + nodeH / 2, w: isLast ? nodeH : nodeW, h: nodeH,
      label: s.label, icon: s.icon,
    });
    if (prev) {
      emitConnector(ctx, `pw_e${i}`, prev.id, "right", ref.id, "left",
        { marker: "arrow", width: Math.max(3, ctx.tokens.strokes.normal) });
    }
    // checkpoint tick above the node
    if (model.checkpoints?.includes(i)) {
      const mR = 12;
      emitSvg(ctx, `pw_ck${i}`, x + nodeW / 2 - mR, y - mR - 14, mR * 2, mR * 2, [
        { d: diamondD(mR * 2 - 4, mR * 2 - 4), fill: ctx.tokens.colors.warning, stroke: ctx.tokens.colors.outline, stroke_width: 2 },
      ]);
    }
    prev = ref;
    out.push(ref);
    x += nodeW + gap;
  });

  if (model.branch) {
    const at = Math.min(model.branch.at, out.length - 2);
    const from = out[at]!.box;
    const to = out[at + 1]!.box;
    const bw = nodeW * 0.86;
    const bh = nodeH * 0.8;
    const bx = (from.x + from.w / 2 + to.x + to.w / 2) / 2 - bw / 2;
    const by = region.y + mainH + (region.h - mainH - bh) / 2;
    const b = emitNode(ctx, {
      id: "pw_branch", kind: "rounded", variant: model.branch.node.variant ?? "secondary",
      cx: bx + bw / 2, cy: by + bh / 2, w: bw, h: bh,
      label: model.branch.node.label, icon: model.branch.node.icon,
    });
    emitConnector(ctx, "pw_b1", out[at]!.id, "bottom", b.id, "top",
      { kind: "elbow", marker: "arrow", width: Math.max(2, ctx.tokens.strokes.normal) });
    if (model.returns !== false) {
      emitConnector(ctx, "pw_b2", b.id, "top", out[at + 1]!.id, "bottom",
        { kind: "elbow", marker: "arrow", width: Math.max(2, ctx.tokens.strokes.normal) });
    }
    out.push(b);
  }
  return out;
}

// ── bracket / zone highlight ───────────────────────────────────

/** Square bracket along one side of a box (grouping/range marker). */
export function emitBracket(
  ctx: ComposeCtx, id: string, box: Rect,
  side: "top" | "bottom" | "left" | "right",
  opts: { stroke?: string; width?: number; z?: number } = {},
): void {
  emitSvg(ctx, id, box.x, box.y, box.w, box.h, [
    {
      d: bracketD(box.w, box.h, side),
      fill: "transparent",
      stroke: opts.stroke ?? ctx.tokens.colors.connector,
      stroke_width: opts.width ?? Math.max(2, ctx.tokens.strokes.normal),
    },
  ], opts.z);
}

/** Soft flat-fill region behind a set of nodes (deterministic). */
export function emitZone(
  ctx: ComposeCtx, id: string, box: Rect,
  opts: { fill?: string; stroke?: string; radius?: number; z?: number } = {},
): void {
  emitSvg(ctx, id, box.x, box.y, box.w, box.h, [
    {
      d: roundedRectD(box.w, box.h, opts.radius ?? ctx.tokens.radii.large),
      fill: opts.fill ?? ctx.tokens.colors.surfaceAlt,
      stroke: opts.stroke ?? "transparent",
      stroke_width: 0,
    },
  ], opts.z ?? -2);
}
