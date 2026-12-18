/**
 * Phase 7C — semantic diagram vocabulary: composition context, emit
 * helpers, node factory and scene assembly.
 *
 * Builders are PURE functions over (model, region, ctx) that append
 * SceneSpec v1 elements: free-layout groups (semantic nodes), procedural
 * svg primitives, text labels and connectors — all with absolute canvas
 * coordinates computed here, so the layout resolver just materializes
 * intrinsic sizes. This is the HOW layer: a future planner decides WHAT
 * composition to request; these builders decide the geometry.
 */

import type {
  Animation,
  AssetRef,
  Color,
  ConnectorElement,
  GroupElement,
  IconElement,
  SceneElement,
  SceneSpec,
  SvgElement,
  TextElement,
} from "../../schema/types.js";
import type { ResolvedTheme, ThemeTokens } from "../../renderer/theme-resolver.js";
import { resolveTheme, resolveVisualTokens } from "../../renderer/theme-resolver.js";
import { safeMargin, spacingScale } from "../../renderer/spacing.js";
import {
  roleTypography,
  estimateTextWidth,
  estimateTextHeight,
  fitTextSize,
} from "../../renderer/typography.js";
import type { Rect } from "../../renderer/geometry.js";
import { rect } from "../../renderer/geometry.js";
import { chooseReadableTextColor } from "../contrast.js";
import {
  roundedRectD, capsuleD, hexD, diamondD, ellipseD, ringD,
  arrowheadD, chamberD,
} from "./paths.js";

// ── context ────────────────────────────────────────────────────

export type Variant =
  | "primary" | "secondary" | "accent" | "neutral"
  | "success" | "warning" | "danger";

export type NodeKind =
  | "circle" | "rounded" | "capsule" | "hex" | "diamond"
  | "ring" | "double_ring" | "hub" | "marker";

export interface ComposeCtx {
  readonly W: number;
  readonly H: number;
  readonly theme: ResolvedTheme;
  readonly tokens: ThemeTokens;
  readonly elements: SceneElement[];
  readonly animations: Animation[];
  readonly assets: Map<string, AssetRef>;
  /** Scale factor vs the canonical 1920 canvas — sizes scale, floors hold. */
  readonly scale: number;
}

export function makeCtx(spec: Pick<SceneSpec, "canvas"> & { theme: string }): ComposeCtx {
  const stub = { theme: spec.theme } as SceneSpec;
  const theme = resolveTheme({ ...stub, canvas: spec.canvas } as SceneSpec);
  return {
    W: spec.canvas.width,
    H: spec.canvas.height,
    theme,
    tokens: resolveVisualTokens(theme),
    elements: [],
    animations: [],
    assets: new Map(),
    scale: Math.max(0.5, spec.canvas.width / 1920),
  };
}

// ── variants ───────────────────────────────────────────────────

export interface VariantPaint { fill: Color; stroke: Color; text: Color }

/** Semantic variant → theme token colors (precedence: token > palette). */
export function variantPaint(ctx: ComposeCtx, v: Variant): VariantPaint {
  const c = ctx.tokens.colors;
  const p = ctx.theme.palette;
  const map: Record<Variant, { fill: Color; stroke: Color }> = {
    primary: { fill: c.primary, stroke: c.outline },
    secondary: { fill: c.secondary, stroke: c.outline },
    accent: { fill: c.accent, stroke: c.outline },
    neutral: { fill: c.surfaceAlt === p.surface ? p.surface : c.surfaceAlt, stroke: c.outline },
    success: { fill: c.success, stroke: c.outline },
    warning: { fill: c.warning, stroke: c.outline },
    danger: { fill: c.danger, stroke: c.outline },
  };
  const m = map[v];
  return {
    fill: m.fill,
    stroke: m.stroke,
    text: chooseReadableTextColor(m.fill, [p.ink, p.background]),
  };
}

// ── emitters ───────────────────────────────────────────────────

export interface SvgPathSpec { d: string; fill?: Color; stroke?: Color; stroke_width?: number }

/**
 * Absolute position with the schema floor (x>=0, y>=0). Content estimate
 * can extend slightly past an edge (e.g. centered label wider than its
 * node); clamping keeps the element schema-valid — the browser's text
 * fit and the group's intrinsic union absorb the few pixels.
 */
export function absPos(x: number, y: number): { mode: "absolute"; x: number; y: number } {
  return { mode: "absolute", x: Math.max(0, Math.round(x)), y: Math.max(0, Math.round(y)) };
}

/** Emit an svg element with pixel viewBox (0 0 w h) at absolute (x,y). */
export function emitSvg(
  ctx: ComposeCtx, id: string, x: number, y: number, w: number, h: number,
  paths: SvgPathSpec[], z?: number,
): SvgElement {
  const el: SvgElement = {
    id, type: "svg",
    viewBox: `0 0 ${Math.round(w)} ${Math.round(h)}`,
    paths,
    position: absPos(x, y),
  };
  if (z !== undefined) el.z_index = z;
  ctx.elements.push(el);
  return el;
}

export interface TextSpec {
  role?: "title" | "subtitle" | "body" | "caption" | "label" | "quote" | "number";
  size?: number;          // explicit px; otherwise role preferred
  weight?: 400 | 500 | 600 | 700 | 800 | 900;
  align?: "left" | "center" | "right";
  color?: Color;
  maxLines?: number;
}

/**
 * Emit a text element centered on (cx) at top y when `centerX` given, or
 * at absolute (x,y). Uses intrinsic text sizing — the box is the
 * deterministic estimate and the browser shrinks inside it if needed.
 */
export function emitText(
  ctx: ComposeCtx, id: string, content: string, x: number, y: number,
  spec: TextSpec = {},
  opts: { centerX?: number } = {},
): TextElement {
  const role = spec.role ?? "label";
  const rt = roleTypography(ctx.theme, role, ctx.W);
  const size = spec.size ?? rt.preferred;
  const weight = spec.weight ?? rt.weight;
  const estW = estimateTextWidth(content, size, weight);
  const ex = opts.centerX !== undefined ? opts.centerX - estW / 2 : x;
  const el: TextElement = {
    id, type: "text", role, content,
    font_size: size,
    align: spec.align ?? "center",
    position: absPos(ex, y),
  };
  if (spec.weight !== undefined) el.font_weight = spec.weight;
  if (spec.color !== undefined) el.color = spec.color;
  if (spec.maxLines !== undefined) el.max_lines = spec.maxLines;
  ctx.elements.push(el);
  return el;
}

/** Emit a builtin icon; registers its asset ref once per scene. */
export function emitIcon(
  ctx: ComposeCtx, id: string, name: string, x: number, y: number,
  size: number, color?: Color,
): IconElement {
  if (!ctx.assets.has(name)) {
    ctx.assets.set(name, {
      asset_id: name, type: "builtin_icon", ref: name, mime: "image/svg+xml",
    });
  }
  const el: IconElement = {
    id, type: "icon", asset_id: name, size: Math.round(size),
    position: absPos(x, y),
  };
  if (color !== undefined) el.color = color;
  ctx.elements.push(el);
  return el;
}

export function emitConnector(
  ctx: ComposeCtx, id: string,
  from: string, fromAnchor: "top" | "bottom" | "left" | "right" | "auto" | "center",
  to: string, toAnchor: "top" | "bottom" | "left" | "right" | "auto" | "center",
  opts: {
    kind?: "straight" | "elbow" | "curve";
    marker?: "arrow" | "dot" | "none";
    arrow?: boolean;
    stroke?: Color;
    width?: number;
    z?: number;
  } = {},
): ConnectorElement {
  const el: ConnectorElement = {
    id,
    type: opts.arrow === false ? "connector" : "arrow",
    from: { element: from, anchor: fromAnchor },
    to: { element: to, anchor: toAnchor },
  };
  if (opts.kind) el.kind = opts.kind;
  if (opts.marker) el.marker = opts.marker;
  el.stroke = opts.stroke ?? ctx.tokens.colors.connector;
  el.stroke_width = opts.width ?? ctx.tokens.strokes.normal;
  if (opts.z !== undefined) el.z_index = opts.z;
  ctx.elements.push(el);
  return el;
}

/** Emit a free-layout group at an absolute box; children listed by id. */
export function emitGroup(
  ctx: ComposeCtx, id: string, x: number, y: number,
  children: string[], z?: number,
): GroupElement {
  const el: GroupElement = {
    id, type: "group", layout: "free", children,
    position: absPos(x, y),
  };
  if (z !== undefined) el.z_index = z;
  ctx.elements.push(el);
  return el;
}

// ── node factory ───────────────────────────────────────────────

export interface NodeSpec {
  id: string;
  kind?: NodeKind;
  variant?: Variant;
  /** Center in canvas px and box size. */
  cx: number; cy: number; w: number; h?: number;
  label?: string | undefined;
  sub?: string | undefined;      // small second line
  icon?: string | undefined;     // builtin icon name
  number?: string | undefined;   // short stat instead of label/sub
  labelSize?: number | undefined; // explicit; otherwise fitted
  z?: number | undefined;
}

export interface EmittedNode {
  id: string;          // anchor id for connectors (the group, or svg)
  box: Rect;
}

/**
 * Body path set for a node kind inside a w×h box. Stroke inset applied so
 * stroked edges sit inside the viewBox.
 */
export function nodeBodyPaths(
  kind: NodeKind, w: number, h: number,
  fill: Color, stroke: Color, sw: number, radius: number,
): SvgPathSpec[] {
  const i = sw / 2;
  const iw = Math.max(1, w - sw);
  const ih = Math.max(1, h - sw);
  const cx = w / 2, cy = h / 2;
  const r = Math.min(iw, ih) / 2;
  switch (kind) {
    case "circle":
      return [{ d: ellipseD(cx, cy, r, r), fill, stroke, stroke_width: sw }];
    case "rounded":
      return [{ d: roundedRectD(iw, ih, radius), fill, stroke, stroke_width: sw }];
    case "capsule":
      return [{ d: capsuleD(iw, ih), fill, stroke, stroke_width: sw }];
    case "hex":
      return [{ d: hexD(iw, ih), fill, stroke, stroke_width: sw }];
    case "diamond":
      return [{ d: diamondD(iw, ih), fill, stroke, stroke_width: sw }];
    case "ring":
      return [
        { d: ringD(cx, cy, r, r - Math.max(6, r * 0.24)), fill, stroke_width: 0 },
        { d: ellipseD(cx, cy, r, r), fill: "transparent", stroke, stroke_width: sw },
        { d: ellipseD(cx, cy, r - Math.max(6, r * 0.24), r - Math.max(6, r * 0.24)), fill: "transparent", stroke, stroke_width: Math.max(1, sw * 0.6) },
      ];
    case "double_ring": {
      const inner = r * 0.62;
      return [
        { d: ellipseD(cx, cy, r - i, r - i), fill: "transparent", stroke, stroke_width: sw },
        { d: ellipseD(cx, cy, inner, inner), fill, stroke, stroke_width: Math.max(1, sw * 0.7) },
      ];
    }
    case "hub": {
      const core = r * 0.55;
      return [
        { d: ellipseD(cx, cy, r - i, r - i), fill: "transparent", stroke, stroke_width: Math.max(1, sw * 0.8) },
        { d: ellipseD(cx, cy, core, core), fill, stroke, stroke_width: sw },
      ];
    }
    case "marker":
      return [{ d: ellipseD(cx, cy, r, r), fill, stroke, stroke_width: Math.max(1, sw * 0.7) }];
    default:
      return [{ d: roundedRectD(iw, ih, radius), fill, stroke, stroke_width: sw }];
  }
}

/**
 * Emit a semantic node: a free group containing an svg body (absolute
 * 0,0 → defines group intrinsic) plus optional icon/number/label/sub
 * content. Labels are intrinsic-sized and centered by estimate.
 */
export function emitNode(ctx: ComposeCtx, s: NodeSpec): EmittedNode {
  const v = s.variant ?? "neutral";
  const paint = variantPaint(ctx, v);
  const sw = Math.max(2, ctx.tokens.strokes.normal);
  const radius = ctx.tokens.radii.medium;
  const kind = s.kind ?? "rounded";
  const w = Math.round(s.w);
  const h = Math.round(s.h ?? s.w);
  const x = Math.round(s.cx - w / 2);
  const y = Math.round(s.cy - h / 2);
  const bodyId = `${s.id}__body`;
  const children: string[] = [bodyId];
  const z = s.z ?? 0;

  // Local helper emitting a text child in group-local absolute coords,
  // centered on centerX when given (estimate-based; browser refits).
  const childText = (
    id: string, content: string, lx: number, ly: number, spec: TextSpec,
    centerX?: number,
  ) => {
    const role = spec.role ?? "label";
    const rt = roleTypography(ctx.theme, role, ctx.W);
    const size = spec.size ?? rt.preferred;
    const weight = spec.weight ?? rt.weight;
    const estW = estimateTextWidth(content, size, weight);
    const ex = centerX !== undefined ? centerX - estW / 2 : lx;
    const el: TextElement = {
      id, type: "text", role, content, font_size: size,
      align: spec.align ?? "center",
      position: absPos(ex, ly),
    };
    if (spec.weight !== undefined) el.font_weight = spec.weight;
    if (spec.color !== undefined) el.color = spec.color;
    el.max_lines = spec.maxLines ?? 1;
    ctx.elements.push(el);
    children.push(id);
  };

  const paths = nodeBodyPaths(kind, w, h, paint.fill, paint.stroke, sw, radius);
  const body: SvgElement = {
    id: bodyId, type: "svg", viewBox: `0 0 ${w} ${h}`,
    paths: paths.map((p) => ({ ...p })),
    position: absPos(0, 0),
  };
  ctx.elements.push(body);

  const labelRole = "label";
  const lr = roleTypography(ctx.theme, labelRole, ctx.W);
  const innerW = w * 0.86;
  const labelSize = s.labelSize ?? (
    s.label
      ? fitTextSize(s.label, lr.weight, lr.lineHeight, innerW, h * 0.5,
          Math.min(lr.preferred * 1.35, Math.round(h * 0.4)), lr.min, 2)
      : lr.preferred
  );
  const hasIcon = s.icon !== undefined;
  const hasNum = s.number !== undefined;
  const hasSub = s.sub !== undefined;

  if (hasNum) {
    const nrt = roleTypography(ctx.theme, "number", ctx.W);
    const nsize = Math.min(nrt.preferred, Math.round(h * 0.44));
    const yNum = hasSub ? h * 0.26 : h / 2 - estH(s.number!, nsize, nrt) / 2;
    childText(`${s.id}__num`, s.number!, 0, Math.max(0, yNum),
      { role: "number", size: nsize, weight: 800, color: paint.text }, w / 2);
  } else if (hasIcon) {
    const iconSize = Math.round(Math.min(w, h) * (hasSub || s.label ? 0.34 : 0.5));
    const iconY = s.label ? h * 0.2 : (h - iconSize) / 2;
    emitIconIn(ctx, `${s.id}__icon`, s.icon!, Math.round(w / 2 - iconSize / 2), Math.round(iconY), iconSize, paint.text);
    children.push(`${s.id}__icon`);
  }
  if (s.label) {
    const top = hasIcon
      ? h * 0.56
      : hasNum
        ? h * 0.62
        : (hasSub ? h * 0.30 : h / 2 - estH(s.label, labelSize, lr) / 2);
    childText(`${s.id}__label`, s.label, 0, Math.round(top),
      { size: labelSize, weight: 600, color: paint.text, maxLines: 2 }, w / 2);
  }
  if (s.sub) {
    const srt = roleTypography(ctx.theme, "caption", ctx.W);
    const ssize = Math.min(srt.preferred, Math.round(h * 0.17));
    const ySub = hasNum ? h * 0.66 : h * 0.62;
    childText(`${s.id}__sub`, s.sub, 0, Math.round(ySub),
      { role: "caption", size: ssize, color: paint.text, maxLines: 2 }, w / 2);
  }

  emitGroup(ctx, s.id, x, y, children, z);
  return { id: s.id, box: rect(x, y, w, h) };
}

function estH(content: string, size: number, rt: { lineHeight: number; weight: number }): number {
  return estimateTextHeight(content, size, rt.weight, rt.lineHeight,
    Math.max(240, estimateTextWidth(content, size, rt.weight))).height;
}

function emitIconIn(ctx: ComposeCtx, id: string, name: string, x: number, y: number, size: number, color: Color): void {
  if (!ctx.assets.has(name)) {
    ctx.assets.set(name, {
      asset_id: name, type: "builtin_icon", ref: name, mime: "image/svg+xml",
    });
  }
  const el: IconElement = {
    id, type: "icon", asset_id: name, size: Math.round(size),
    color, position: absPos(x, y),
  };
  ctx.elements.push(el);
}

/** Estimate text box (deterministic) for layout math inside builders. */
export function estTextBox(
  ctx: ComposeCtx, content: string, size: number,
  role: "label" | "caption" | "body" = "label",
): { w: number; h: number } {
  const rt = roleTypography(ctx.theme, role, ctx.W);
  return {
    w: estimateTextWidth(content, size, rt.weight),
    h: estimateTextHeight(content, size, rt.weight, rt.lineHeight,
      Math.max(240, estimateTextWidth(content, size, rt.weight))).height,
  };
}

// ── chamber / region helper ────────────────────────────────────

/** Emit an organic chamber region (generic cell/vessel/compartment). */
export function emitChamber(
  ctx: ComposeCtx, id: string, x: number, y: number, w: number, h: number,
  opts: { fill?: Color; k?: number; z?: number } = {},
): SvgElement {
  const c = ctx.tokens.colors;
  return emitSvg(ctx, id, x, y, w, h, [
    {
      d: chamberD(w, h, opts.k ?? 0.35),
      fill: opts.fill ?? c.surfaceAlt,
      stroke: c.outline,
      stroke_width: ctx.tokens.strokes.normal,
    },
  ], opts.z);
}

/** Emit a concentric ring/membrane around (cx,cy). */
export function emitRing(
  ctx: ComposeCtx, id: string, cx: number, cy: number, rOuter: number,
  thickness: number, opts: { fill?: Color; stroke?: Color; z?: number } = {},
): SvgElement {
  const c = ctx.tokens.colors;
  const d = rOuter * 2;
  return emitSvg(ctx, id, cx - rOuter, cy - rOuter, d, d, [
    {
      d: ringD(rOuter, rOuter, rOuter - 2, Math.max(1, rOuter - 2 - thickness)),
      fill: opts.fill ?? c.surfaceAlt,
    },
    {
      d: ellipseD(rOuter, rOuter, rOuter - 2, rOuter - 2),
      fill: "transparent",
      stroke: opts.stroke ?? c.outline,
      stroke_width: ctx.tokens.strokes.normal,
    },
  ], opts.z);
}

// ── arrowhead on a free-flow path ──────────────────────────────

/** Arrowhead path spec at tip (x,y) pointing along `angle`. */
export function arrowheadPath(
  ctx: ComposeCtx, x: number, y: number, angle: number, strokeWidth: number,
): SvgPathSpec {
  const size = Math.max(10, strokeWidth * ctx.tokens.connector.arrowScale);
  return { d: arrowheadD(x, y, angle, size), fill: ctx.tokens.colors.connector };
}

// ── scene assembly ─────────────────────────────────────────────

export interface ComposeSceneOpts {
  sceneId: string;
  title?: string;
  canvas: { width: number; height: number };
  durationSec: number;
  theme: string;
  fps?: SceneSpec["fps"];
  /** Composition builder — appends elements inside `region`. */
  build: (ctx: ComposeCtx, region: Rect) => void;
  metadata?: Partial<SceneSpec["metadata"]>;
}

/**
 * Assemble a full SceneSpec v1 for a composed diagram scene. The builder
 * receives the content region (the `visual` slot area of title_visual —
 * same formula as the layout engine) and emits absolute-positioned
 * elements; all are registered under the visual/main slot for ownership.
 */
export function composeScene(opts: ComposeSceneOpts): SceneSpec {
  const { width: W, height: H } = opts.canvas;
  const theme = opts.theme;
  const hasTitle = opts.title !== undefined;
  // Resolve theme against a minimal spec to reuse theme resolution rules.
  const probe = {
    schema_version: 1 as const,
    scene_id: opts.sceneId,
    canvas: opts.canvas,
    fps: (opts.fps ?? 30) as SceneSpec["fps"],
    duration_sec: opts.durationSec,
    theme,
    background: { type: "solid" as const, value: "#FFFFFF" },
    layout: { type: "title_visual" as const, slots: { title: ["t"], visual: [] as string[] } },
    elements: [] as SceneElement[],
    animations: [] as Animation[],
    assets: [] as AssetRef[],
    metadata: {},
  };
  const resolved = resolveTheme(probe as SceneSpec);
  const tokens = resolveVisualTokens(resolved);
  const m = safeMargin(resolved, W);
  const g = spacingScale(resolved).lg;
  const th = Math.round(H * 0.16);
  const region = hasTitle
    ? rect(m, m + th + g, W - 2 * m, H - 2 * m - th - g)
    : rect(m, m, W - 2 * m, H - 2 * m);

  const ctx: ComposeCtx = {
    W, H, theme: resolved, tokens,
    elements: [], animations: [], assets: new Map(),
    scale: Math.max(0.5, W / 1920),
  };
  opts.build(ctx, region);

  const elements: SceneElement[] = [];
  const slots: Record<string, string[]> = {};
  // Group children are owned by their group — never by slots.
  const childIds = new Set<string>();
  for (const e of ctx.elements) {
    if (e.type === "group") for (const c of e.children) childIds.add(c);
  }
  const topLevel = ctx.elements.filter((e) => !childIds.has(e.id));
  if (hasTitle) {
    elements.push({
      id: "title", type: "text", role: "title",
      content: opts.title!, align: "center",
    });
    slots.title = ["title"];
    slots.visual = topLevel.map((e) => e.id);
  } else {
    slots.main = topLevel.map((e) => e.id);
  }
  elements.push(...ctx.elements);

  const spec: SceneSpec = {
    schema_version: 1,
    scene_id: opts.sceneId,
    canvas: { width: W, height: H },
    fps: opts.fps ?? 30,
    duration_sec: opts.durationSec,
    theme,
    background: { type: "solid", value: resolved.background },
    layout: { type: hasTitle ? "title_visual" : "diagram", slots },
    elements,
    animations: ctx.animations,
    assets: [...ctx.assets.values()],
    metadata: { title: opts.title ?? opts.sceneId, ...(opts.metadata ?? {}) },
  };
  return spec;
}
