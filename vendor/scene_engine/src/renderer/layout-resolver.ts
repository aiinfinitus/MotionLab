/**
 * Phase 2 layout engine — deterministic resolved-geometry model.
 *
 * Pipeline: slot regions (per preset, theme-driven) → intrinsic sizing →
 * in-slot arrangement (stack / flow / diagram lanes) → text width caps →
 * collision classification + bounded resolution → diagnostics.
 *
 * Pass 1 (this module, Node): intrinsic-estimated geometry — no browser.
 * Pass 2 (page runtime): authoritative text measurement + fitting, then
 * connector geometry from final measured boxes, then overflow/collision
 * audit. No adaptive loops: Pass 1 bounded once, Pass 2 single fit pass.
 */

import type { SceneSpec, SceneElement, GroupElement, TextElement } from "../schema/types.js";
import type { ResolvedTheme } from "./theme-resolver.js";
import type { Rect } from "./geometry.js";
import { rect, insetRect, splitRow, splitColumn, centerRect } from "./geometry.js";
import { renderError } from "./errors.js";
import { resolveVisualTokens } from "./theme-resolver.js";
import { safeMargin, spacingScale, type SpacingScale } from "./spacing.js";
import { priorityOf, type PriorityClass } from "./priority.js";
import {
  roleTypography,
  estimateTextWidth,
  estimateTextHeight,
  fitTextSize,
} from "./typography.js";


// ── resolved model ──────────────────────────────────────────────

export interface Placement {
  x: number;
  y: number;
  w?: number;
  h?: number;
  inside?: string;
  pad?: number;
  /** Deterministic content-fit font size (Phase 7B) — used when the spec
   *  does not declare `font_size` explicitly. */
  labelSize?: number;
}

export interface ResolvedElement {
  id: string;
  kind: SceneElement["type"];
  slot?: string;
  box?: Rect;
  inside?: string;
  zIndex: number;
  order: number;
  hidden: boolean;
  priority: PriorityClass;
  /** Immediate parent group id, when the element is a group child. */
  groupId?: string;
  intrinsic?: { w: number; h: number };
}

export type LayoutDiagnosticCode =
  | "LAYOUT_TEXT_SHRUNK"
  | "LAYOUT_DENSE"
  | "LAYOUT_COLLISION_UNRESOLVED"
  | "LAYOUT_UNRESOLVABLE"
  | "VISUAL_IMBALANCE"
  | "VISUAL_UNDERUTILIZED";

export interface LayoutDiagnostic {
  code: LayoutDiagnosticCode;
  elementId?: string;
  slot?: string;
  message: string;
}

/** Engine-owned decorative primitive — deterministic placement, theme
 *  colors, always behind content (rendered at z ≪ 0). Never derived from
 *  content data: position comes only from slot regions/canvas margins. */
export type DecorationKind =
  | "hrule"
  | "accent_underline"
  | "corner_dots"
  | "accent_band";

export interface Decoration {
  kind: DecorationKind;
  box: Rect;
  stroke: string;
  strokeWidth: number;
  slot: string;
  fill?: string;
  radius?: number;
}

/** Composition occupancy metrics (Phase 7B) — deterministic geometry
 *  audit data; informational only, never fails a valid spec. */
export interface LayoutMetrics {
  /** Sum of visible element box areas (inside-labels excluded). */
  contentArea: number;
  /** contentArea / canvasArea. */
  contentFraction: number;
  /** Bounding box of all visible content, when any exists. */
  semanticBox?: Rect;
  /** Largest main-slot element (diagram focal figure), when present. */
  focal?: { id: string; w: number; h: number; fraction: number };
}

export interface ResolvedLayout {
  slotRects: ReadonlyMap<string, Rect>;
  placements: ReadonlyMap<string, Placement>;
  elements: ResolvedElement[];
  decorations: Decoration[];
  diagnostics: LayoutDiagnostic[];
  spacing: SpacingScale;
  margin: number;
  metrics: LayoutMetrics;
}

const FLOW_SLOTS = new Set(["steps", "events"]);
const CONTAINER_TYPES = new Set(["shape", "svg", "image", "chart"]);
const DIAGRAM_LANES = ["below", "above", "right", "left"] as const;

// ── intrinsic sizing ────────────────────────────────────────────

function intrinsicSize(
  el: SceneElement,
  theme: ResolvedTheme,
  W: number,
  byId?: ReadonlyMap<string, SceneElement>,
): { w: number; h: number } | undefined {
  switch (el.type) {
    case "text": {
      const t = el as TextElement;
      const rt = roleTypography(theme, t.role, W);
      const size = t.font_size ?? rt.preferred;
      const w = estimateTextWidth(t.content, size, t.font_weight ?? rt.weight);
      const widthCap = Math.min(rt.maxWidth, Math.max(240, w));
      const h = estimateTextHeight(
        t.content, size, t.font_weight ?? rt.weight,
        t.line_height ?? rt.lineHeight, widthCap, t.max_lines,
      ).height;
      return { w, h };
    }
    case "image":
      return undefined; // aspect preserved via fit; box = allocation
    case "svg": {
      const m = /^\s*[\d.-]+\s+[\d.-]+\s+([\d.-]+)\s+([\d.-]+)\s*$/.exec(el.viewBox);
      if (m) return { w: Number(m[1]), h: Number(m[2]) };
      return undefined;
    }
    case "icon":
      return { w: el.size ?? 48, h: el.size ?? 48 };
    case "chart":
      if (el.chart === "progress") return { w: 320, h: 120 };
      if (el.chart === "big_number") return { w: 480, h: 320 };
      return { w: 640, h: 420 };
    case "shape":
      return undefined; // fills allocation
    case "group": {
      // Free groups (Phase 7C compositions): intrinsic box = union of the
      // pixel-sized children's extents. Only children with absolute
      // position AND a hard px size (svg viewBox, icon, chart) contribute —
      // text children are estimate-sized and may legitimately overflow the
      // body (labels centered on a node must not widen it). A free group
      // therefore needs ≥1 absolutely positioned svg/icon/chart child.
      if ((el.layout ?? "stack") !== "free" || !byId) return undefined;
      const pad = el.padding ?? 0;
      let ex = 0, ey = 0, any = false;
      for (const cid of el.children) {
        const c = byId.get(cid);
        if (!c || !c.position || c.position.mode !== "absolute") continue;
        if (c.type === "text" || c.type === "shape") continue;
        const sz = intrinsicSize(c, theme, W, byId);
        if (!sz) continue;
        any = true;
        ex = Math.max(ex, c.position.x + sz.w);
        ey = Math.max(ey, c.position.y + sz.h);
      }
      return any ? { w: ex + pad, h: ey + pad } : undefined;
    }
    default:
      return undefined;
  }
}

/** Placement for a spec-positioned element (absolute/relative). Position
 *  sets x/y; size comes from intrinsic size when the element carries one
 *  (svg viewBox, icon, chart, text estimate, free-group union) — otherwise
 *  it spans to the bottom-right corner of the containing space. */
function placedBox(
  pos: { mode: "absolute" | "relative"; x: number; y: number },
  space: Rect,
  intrinsic: { w: number; h: number } | undefined,
): Placement {
  const x = pos.mode === "absolute" ? space.x + pos.x : space.x + pos.x * space.w;
  const y = pos.mode === "absolute" ? space.y + pos.y : space.y + pos.y * space.h;
  const p: Placement = { x, y };
  if (intrinsic) {
    p.w = intrinsic.w;
    p.h = intrinsic.h;
  } else {
    p.w = Math.max(0, space.x + space.w - x);
    p.h = Math.max(0, space.y + space.h - y);
  }
  return p;
}

// ── slot regions ────────────────────────────────────────────────

function slotRegions(
  spec: SceneSpec,
  theme: ResolvedTheme,
  m: number,
  g: number,
): Map<string, Rect> {
  const W = spec.canvas.width;
  const H = spec.canvas.height;
  // bottom_reserve_px carves a content-free band off the bottom (used by
  // burned-in captions); every region math below runs against Hc.
  const reserve = Math.min(
    Math.max(0, Math.round(spec.layout.bottom_reserve_px ?? 0)),
    Math.round(H * 0.4));
  const Hc = H - reserve;
  const regions = new Map<string, Rect>();
  const fw = W - 2 * m;
  const hasTitle = (spec.layout.slots.title?.length ?? 0) > 0;

  switch (spec.layout.type) {
    case "title_center":
      // Title sits in the upper-middle band: strong hierarchy + whitespace.
      regions.set("title", rect(m, Math.round(Hc * 0.28), fw, Math.round(Hc * 0.44)));
      break;
    case "title_visual": {
      const th = Math.round(Hc * 0.16);
      regions.set("title", rect(m, m, fw, th));
      regions.set("visual", rect(m, m + th + g, fw, Hc - 2 * m - th - g));
      break;
    }
    case "split": {
      // Adaptive share is resolved later; provisional 50/50 regions.
      const cw = Math.round(W * 0.42);
      const th = hasTitle ? Math.round(Hc * 0.11) : 0;
      if (hasTitle) regions.set("title", rect(m, m, fw, th));
      const y = hasTitle ? m + th + g : Math.round(Hc * 0.15);
      const h = Hc - m - y;
      regions.set("left", rect(m, y, cw, h));
      regions.set("right", rect(W - m - cw, y, cw, h));
      break;
    }
    case "comparison": {
      const cw = Math.round(W * 0.36);
      const th = hasTitle ? Math.round(Hc * 0.11) : 0;
      if (hasTitle) regions.set("title", rect(m, m, fw, th));
      const y = hasTitle ? m + th + g : Math.round(Hc * 0.15);
      const h = hasTitle ? Hc - m - y : Math.round(Hc * 0.7);
      regions.set("left", rect(m, y, cw, h));
      regions.set("right", rect(W - m - cw, y, cw, h));
      regions.set(
        "labels",
        rect(Math.round(W / 2 - W * 0.08), Math.round(Hc * 0.42),
          Math.round(W * 0.16), Math.round(Hc * 0.16)),
      );
      break;
    }
    case "timeline": {
      regions.set("title", rect(m, m, fw, Math.round(Hc * 0.12)));
      regions.set("events", rect(m, Math.round(Hc * 0.34), fw, Math.round(Hc * 0.3)));
      break;
    }
    case "process": {
      regions.set("title", rect(m, m, fw, Math.round(Hc * 0.12)));
      regions.set("steps", rect(m, Math.round(Hc * 0.28), fw, Math.round(Hc * 0.48)));
      break;
    }
    case "statistic": {
      regions.set("stat", rect(m, Math.round(Hc * 0.12), fw, Math.round(Hc * 0.52)));
      regions.set("label", rect(Math.round(W * 0.25), Math.round(Hc * 0.68),
        Math.round(W * 0.5), Math.round(Hc * 0.2)));
      break;
    }
    case "quote": {
      regions.set("quote", rect(Math.round(W * 0.14), Math.round(Hc * 0.2),
        Math.round(W * 0.72), Math.round(Hc * 0.44)));
      regions.set("attribution", rect(Math.round(W * 0.14), Math.round(Hc * 0.68),
        Math.round(W * 0.72), Math.round(Hc * 0.12)));
      break;
    }
    case "diagram": {
      const th = hasTitle ? Math.round(Hc * 0.11) : 0;
      if (hasTitle) regions.set("title", rect(m, m, fw, th));
      regions.set("main", rect(m, m + th + (hasTitle ? g : 0), fw,
        Hc - 2 * m - th - (hasTitle ? g : 0)));
      break;
    }
    case "image_focus": {
      const hasCaption = (spec.layout.slots.caption?.length ?? 0) > 0;
      const capH = hasCaption ? Math.round(Hc * 0.1) : 0;
      regions.set("image", centerRect(
        rect(m, m, fw, Hc - 2 * m - (hasCaption ? capH + g : 0)),
        Math.round(Math.min(fw, (Hc - 2 * m) * 1.2)), Math.round(Hc - 2 * m - (hasCaption ? capH + g : 0)),
      ));
      if (hasCaption) {
        regions.set("caption", rect(m, Hc - m - capH, fw, capH));
      }
      break;
    }
    case "three_column": {
      const th = hasTitle ? Math.round(Hc * 0.11) : 0;
      if (hasTitle) regions.set("title", rect(m, m, fw, th));
      const y = hasTitle ? m + th + g : Math.round(Hc * 0.14);
      const cols = splitRow(rect(m, y, fw, Hc - m - y), 3, g);
      regions.set("left", cols[0]!);
      regions.set("center", cols[1]!);
      regions.set("right", cols[2]!);
      break;
    }
    default:
      throw renderError(
        "RENDER_LAYOUT_NOT_IMPLEMENTED",
        spec.layout.type,
        `Layout "${spec.layout.type}" is not implemented by the layout engine.`,
      );
  }
  return regions;
}

// ── main resolver ───────────────────────────────────────────────

export function resolveLayout(spec: SceneSpec, theme: ResolvedTheme): ResolvedLayout {
  const W = spec.canvas.width;
  const H = spec.canvas.height;
  const m = safeMargin(theme, W);
  const spacing = spacingScale(theme);
  const regions = slotRegions(spec, theme, m, spacing.lg);
  const placements = new Map<string, Placement>();
  const diagnostics: LayoutDiagnostic[] = [];
  const decorations: Decoration[] = [];
  const byId = new Map<string, SceneElement>(spec.elements.map((e) => [e.id, e]));
  const groups = new Map<string, GroupElement>();
  for (const el of spec.elements) {
    if (el.type === "group") groups.set(el.id, el);
  }
  const childOf = new Map<string, string>();
  for (const [gid, g] of groups) for (const c of g.children) childOf.set(c, gid);

  const connectorEndpoints = new Set<string>();
  const connectorAnchor = new Map<string, string>();
  for (const el of spec.elements) {
    if (el.type === "arrow" || el.type === "connector") {
      connectorEndpoints.add(el.from.element);
      connectorEndpoints.add(el.to.element);
      connectorAnchor.set(el.from.element, el.from.anchor);
    }
  }

  // Position overrides (absolute/relative → content-sized).
  for (const el of spec.elements) {
    if (el.type === "arrow" || el.type === "connector") continue;
    const pos = el.position;
    if (pos && pos.mode !== "slot") {
      placements.set(
        el.id,
        placedBox(pos, rect(0, 0, W, H), intrinsicSize(el, theme, W, byId)),
      );
    }
  }

  // Adaptive split share: left need vs right need, clamped 35–60%.
  if (spec.layout.type === "split") {
    const leftIds = spec.layout.slots.left ?? [];
    const need = leftIds
      .map((id) => byId.get(id))
      .filter((e): e is SceneElement => e !== undefined)
      .map((e) => intrinsicEstimate(e, groups, byId, theme, W))
      .reduce((a, b) => Math.max(a, b), 0);
    const share = Math.min(0.6, Math.max(0.35, need === 0 ? 0.5 : need / W + 0.06));
    const lw = Math.round(W * share - m);
    const right = regions.get("right")!;
    const left = regions.get("left")!;
    regions.set("left", rect(m, left.y, Math.min(lw, Math.round(W * 0.6)), left.h));
    regions.set("right", rect(m + Math.min(lw, Math.round(W * 0.6)) + spacing.lg,
      right.y, W - m - (m + Math.min(lw, Math.round(W * 0.6)) + spacing.lg), right.h));
  }

  // Slot content placement.
  for (const [slotName, ids] of Object.entries(spec.layout.slots)) {
    const region = regions.get(slotName);
    if (!region) continue;
    const items = ids
      .map((id) => byId.get(id))
      .filter((e): e is SceneElement => e !== undefined)
      .filter((e) => e.type !== "arrow" && e.type !== "connector")
      .filter((e) => !placements.has(e.id));
    if (items.length === 0) continue;

    if (slotName === "main" && spec.layout.type === "diagram") {
      placeDiagramMain(items, region, connectorAnchor, placements, spec.elements, theme, W);
    } else if (FLOW_SLOTS.has(slotName)) {
      placeFlowSlot(items, region, connectorEndpoints, spec.layout.type, placements, theme, W);
    } else {
      placeStackSlot(items, region, spacing.md, placements);
    }
  }

  // Groups — outermost first so a nested (free) group places its members
  // against the final parent box, not a provisional one.
  const groupDepth = (id: string): number => {
    let d = 0;
    let cur = childOf.get(id);
    while (cur !== undefined && d <= spec.elements.length) {
      d++;
      cur = childOf.get(cur);
    }
    return d;
  };
  const orderedGroups = spec.elements
    .filter((e): e is GroupElement => e.type === "group")
    .sort((a, b) => groupDepth(a.id) - groupDepth(b.id));
  for (const el of orderedGroups) {
    const gp = placements.get(el.id);
    if (!gp) {
      throw renderError(
        "RENDER_GEOMETRY_INVALID",
        el.id,
        `Group "${el.id}" has no resolvable box.`,
      );
    }
    placeGroupChildren(el, gp, byId, spacing, placements, theme, W);
  }

  // Text readable-width caps: a text box wider than its role's max width
  // is narrowed and re-centered inside its region (never widened).
  // Content-fit labels (labelSize) already carry a purpose-sized box —
  // narrowing their chip would break the fit.
  for (const el of spec.elements) {
    if (el.type !== "text") continue;
    const p = placements.get(el.id);
    if (!p || p.inside || p.w === undefined || p.labelSize !== undefined) continue;
    const rt = roleTypography(theme, el.role, W);
    if (p.w > rt.maxWidth) {
      const dw = p.w - rt.maxWidth;
      p.w = rt.maxWidth;
      p.x = p.x + dw / 2;
    }
  }

  // Timeline axis decoration (engine-owned, deterministic).
  if (spec.layout.type === "timeline") {
    const ev = regions.get("events");
    const eventIds = new Set(spec.layout.slots.events ?? []);
    const nItems = [...eventIds].filter((id) => {
      const e = byId.get(id);
      return e && e.type !== "arrow" && e.type !== "connector";
    }).length;
    // If connectors already chain the events, they form the timeline —
    // a decorative axis would be redundant.
    const hasChain = spec.elements.some(
      (e) =>
        (e.type === "connector" || e.type === "arrow") &&
        eventIds.has(e.from.element) &&
        eventIds.has(e.to.element),
    );
    if (ev && nItems <= 6 && !hasChain) {
      decorations.push({
        kind: "hrule",
        box: rect(ev.x, ev.y + Math.round(ev.h * 0.72) - 2, ev.w, 4),
        stroke: theme.palette.ink,
        strokeWidth: 4,
        slot: "events",
      });
    } else if (ev && nItems > 6 && !hasChain) {
      decorations.push({
        kind: "hrule",
        box: rect(ev.x + Math.round(ev.w * 0.18) - 2, ev.y, 4, ev.h),
        stroke: theme.palette.ink,
        strokeWidth: 4,
        slot: "events",
      });
    }
  }

  // Theme decorations (Phase 7A): deterministic placement derived only
  // from slot regions + canvas margins, gated by decorationDensity.
  placeThemeDecorations(spec, resolveVisualTokens(theme), regions, m, decorations);

  // Visual-mass diagnostics (info only — never fails a valid spec).
  emitVisualDiagnostics(spec, theme, placements, diagnostics);

  // Density diagnostics: three_column min readable width.
  if (spec.layout.type === "three_column") {
    for (const sn of ["left", "center", "right"]) {
      const r = regions.get(sn)!;
      const ids = spec.layout.slots[sn] ?? [];
      for (const id of ids) {
        const el = byId.get(id);
        if (!el) continue;
        // Density = estimated wrapped height vs column height.
        let estH = 0;
        if (el.type === "text") {
          const rt = roleTypography(theme, el.role, W);
          const size = el.font_size ?? rt.preferred;
          const weight = el.font_weight ?? rt.weight;
          estH = estimateTextHeight(
            el.content, size, weight, el.line_height ?? rt.lineHeight,
            r.w, undefined,
          ).height;
        } else {
          estH = intrinsicEstimate(el, groups, byId, theme, W);
        }
        if (estH > r.h * 0.9) {
          diagnostics.push({
            code: "LAYOUT_DENSE",
            elementId: id,
            slot: sn,
            message: `Column "${sn}" content is likely dense for ${r.w}px width.`,
          });
        }
      }
    }
  }

  // Resolved element model + collision classification.
  const elements: ResolvedElement[] = spec.elements.map((el, order) => {
    const p = placements.get(el.id);
    const resolved: ResolvedElement = {
      id: el.id,
      kind: el.type,
      zIndex: el.z_index ?? 0,
      order,
      hidden: el.visibility === "hidden",
      priority: priorityOf(el),
    };
    const grp = childOf.get(el.id);
    if (grp) resolved.groupId = grp;
    const slotName = el.slot ?? slotOf(spec, el.id);
    if (slotName) resolved.slot = slotName;
    if (p?.inside) {
      resolved.inside = p.inside;
    } else if (p) {
      resolved.box = rect(p.x, p.y, p.w ?? 0, p.h ?? 0);
    }
    const intr = intrinsicSize(el, theme, W);
    if (intr) resolved.intrinsic = intr;
    return resolved;
  });

  resolveCollisions(elements, childOf, diagnostics);

  // Collision resolution may have shrunk boxes — sync placements.
  for (const e of elements) {
    if (e.box && !e.inside) {
      const prev = placements.get(e.id);
      placements.set(e.id, {
        x: e.box.x, y: e.box.y, w: e.box.w, h: e.box.h,
        ...(prev?.labelSize !== undefined ? { labelSize: prev.labelSize } : {}),
      });
    }
  }

  return {
    slotRects: regions,
    placements,
    elements,
    decorations,
    diagnostics,
    spacing,
    margin: m,
    metrics: layoutMetrics(spec, elements, W, H),
  };
}

/** Occupancy accounting: content area, semantic bbox and focal figure. */
function layoutMetrics(
  spec: SceneSpec,
  elements: ResolvedElement[],
  W: number,
  H: number,
): LayoutMetrics {
  const canvasArea = W * H;
  let contentArea = 0;
  let sx = Infinity, sy = Infinity, ex = -Infinity, ey = -Infinity;
  let focal: LayoutMetrics["focal"];
  const inMain = new Set(spec.layout.slots.main ?? []);
  for (const e of elements) {
    if (!e.box || e.hidden || e.inside) continue;
    if (e.kind === "arrow" || e.kind === "connector") continue;
    const b = e.box;
    contentArea += b.w * b.h;
    sx = Math.min(sx, b.x); sy = Math.min(sy, b.y);
    ex = Math.max(ex, b.x + b.w); ey = Math.max(ey, b.y + b.h);
    if (inMain.has(e.id)) {
      const a = b.w * b.h;
      if (!focal || a > focal.w * focal.h) {
        focal = { id: e.id, w: b.w, h: b.h, fraction: a / canvasArea };
      }
    }
  }
  const metrics: LayoutMetrics = {
    contentArea,
    contentFraction: contentArea / canvasArea,
  };
  if (isFinite(sx)) {
    metrics.semanticBox = rect(sx, sy, ex - sx, ey - sy);
  }
  if (focal) metrics.focal = focal;
  return metrics;
}

function slotOf(spec: SceneSpec, id: string): string | undefined {
  for (const [name, ids] of Object.entries(spec.layout.slots)) {
    if (ids.includes(id)) return name;
  }
  return undefined;
}

function intrinsicEstimate(
  el: SceneElement,
  groups: ReadonlyMap<string, GroupElement>,
  byId: ReadonlyMap<string, SceneElement>,
  theme: ResolvedTheme,
  W: number,
): number {
  if (el.type === "text") {
    const rt = roleTypography(theme, el.role, W);
    return Math.min(
      rt.maxWidth,
      estimateTextWidth(el.content, el.font_size ?? rt.preferred, el.font_weight ?? rt.weight),
    );
  }
  if (el.type === "group") {
    return el.children
      .map((c) => byId.get(c))
      .filter((c): c is SceneElement => c !== undefined)
      .map((c) => intrinsicEstimate(c, groups, byId, theme, W))
      .reduce((a, b) => Math.max(a, b), 0);
  }
  if (el.type === "image" || el.type === "svg" || el.type === "chart") return W * 0.4;
  return 240;
}

// ── theme decorations (deterministic, content-free placement) ───

function placeThemeDecorations(
  spec: SceneSpec,
  tokens: ReturnType<typeof resolveVisualTokens>,
  regions: ReadonlyMap<string, Rect>,
  margin: number,
  decorations: Decoration[],
): void {
  const density = tokens.decorationDensity;
  if (density === "none") return;
  const W = spec.canvas.width;
  const H = spec.canvas.height;
  const c = tokens.colors;

  // Accent underline centered beneath any "title" slot — the classic
  // educational title marker. Sits at the slot's bottom edge.
  const title = regions.get("title");
  if (title) {
    const w = Math.min(280, Math.round(title.w * 0.22));
    const h = Math.max(4, Math.round(tokens.strokes.strong));
    decorations.push({
      kind: "accent_underline",
      box: rect(title.x + Math.round((title.w - w) / 2), title.y + title.h - h, w, h),
      stroke: c.primary,
      strokeWidth: 0,
      fill: c.primary,
      radius: Math.round(h / 2),
      slot: "title",
    });
  }

  if (density === "medium") {
    // Dot cluster anchored in the top-right margin band — pure margin
    // space (never inside a slot region).
    const dot = Math.max(6, Math.round(tokens.strokes.normal * 2));
    const gap = dot * 2;
    const cw = 3 * gap + dot;
    const ch = 2 * gap + dot;
    decorations.push({
      kind: "corner_dots",
      box: rect(W - margin - cw, Math.max(8, Math.round(margin * 0.35)), cw, ch),
      stroke: c.secondary,
      strokeWidth: 0,
      fill: c.secondary,
      radius: dot,
      slot: "canvas",
    });
    // Full-width accent band along the very bottom edge.
    const band = Math.max(8, Math.round(tokens.strokes.hero));
    decorations.push({
      kind: "accent_band",
      box: rect(0, H - band, W, band),
      stroke: c.primary,
      strokeWidth: 0,
      fill: c.primary,
      radius: 0,
      slot: "canvas",
    });
  }
}

// ── visual-mass diagnostics ─────────────────────────────────────

function emitVisualDiagnostics(
  spec: SceneSpec,
  theme: ResolvedTheme,
  placements: ReadonlyMap<string, Placement>,
  diagnostics: LayoutDiagnostic[],
): void {
  const W = spec.canvas.width;
  const H = spec.canvas.height;
  const canvasArea = W * H;
  const byId = new Map(spec.elements.map((e) => [e.id, e]));
  let left = 0;
  let right = 0;
  let total = 0;
  for (const [id, p] of placements) {
    const el = byId.get(id);
    if (!el || el.type === "arrow" || el.type === "connector") continue;
    if (el.visibility === "hidden" || p.inside) continue;
    // Absolute/relative positions carry no w/h — use intrinsic size.
    const intr = p.w === undefined || p.h === undefined
      ? intrinsicSize(el, theme, W) : undefined;
    const w = p.w ?? intr?.w ?? 0;
    const h = p.h ?? intr?.h ?? 0;
    if (w <= 0 || h <= 0) continue;
    const mass = w * h * (el.type === "text" ? 0.7 : 1);
    total += mass;
    // Split mass by the box's overlap with each canvas half — centered
    // elements count symmetrically instead of tipping one side.
    const leftW = Math.max(0, Math.min(p.x + w, W / 2) - Math.max(p.x, 0));
    const rightW = Math.max(0, Math.min(p.x + w, W) - Math.max(p.x, W / 2));
    const frac = leftW + rightW > 0 ? leftW / (leftW + rightW) : 0.5;
    left += mass * frac;
    right += mass * (1 - frac);
  }
  const [hi, lo] = left >= right ? [left, right] : [right, left];
  const ratio = lo === 0 ? Infinity : hi / lo;
  if (ratio > 4 || (lo === 0 && hi > canvasArea * 0.05)) {
    diagnostics.push({
      code: "VISUAL_IMBALANCE",
      message:
        `Visual mass is strongly skewed ` +
        `(left ${(left / canvasArea * 100).toFixed(1)}% / ` +
        `right ${(right / canvasArea * 100).toFixed(1)}% of canvas).`,
    });
  }
  const sparseOk = spec.layout.type === "title_center"
    || spec.layout.type === "quote" || spec.layout.type === "statistic";
  if (!sparseOk && total < canvasArea * 0.12) {
    diagnostics.push({
      code: "VISUAL_UNDERUTILIZED",
      message:
        `Elements occupy only ${(total / canvasArea * 100).toFixed(1)}% ` +
        `of the canvas — the composition may look sparse.`,
    });
  }
}

// ── in-slot arrangement ─────────────────────────────────────────

function placeStackSlot(
  items: SceneElement[],
  region: Rect,
  gap: number,
  placements: Map<string, Placement>,
): void {
  const cells = splitColumn(region, items.length, gap);
  items.forEach((el, i) => {
    const c = cells[i]!;
    placements.set(el.id, { x: c.x, y: c.y, w: c.w, h: c.h });
  });
}

function placeFlowSlot(
  items: SceneElement[],
  region: Rect,
  connectorEndpoints: ReadonlySet<string>,
  layoutType: string,
  placements: Map<string, Placement>,
  theme: ResolvedTheme,
  W: number,
): void {
  const topLevel: SceneElement[] = [];
  const inlined: Array<{ el: SceneElement; parent: string }> = [];
  for (const el of items) {
    const prev = topLevel[topLevel.length - 1];
    if (
      el.type === "text" &&
      prev &&
      CONTAINER_TYPES.has(prev.type) &&
      !connectorEndpoints.has(el.id)
    ) {
      inlined.push({ el, parent: prev.id });
    } else {
      topLevel.push(el);
    }
  }
  const gutter = Math.min(96, Math.max(32, Math.round(region.w * 0.04)));

  // Dense timeline switches to a deterministic vertical stack (>6 events).
  if (layoutType === "timeline" && topLevel.length > 6) {
    const rows = splitColumn(region, topLevel.length, spacingGap(gutter));
    topLevel.forEach((el, i) => {
      const r = rows[i]!;
      const w = Math.min(r.w, 560);
      placements.set(el.id, {
        x: r.x + Math.round(r.w * 0.18) + 16, y: r.y, w, h: r.h,
      });
    });
  } else if (layoutType === "process") {
    placeProcessSteps(topLevel, inlined, region, gutter, placements, theme, W);
    return;
  } else if (layoutType === "timeline") {
    // Horizontal timeline: labels occupy the upper band; the axis rule
    // sits below them, so text never crosses the axis.
    const cells = splitRow(region, topLevel.length, gutter);
    topLevel.forEach((el, i) => {
      const c = cells[i]!;
      placements.set(el.id, {
        x: c.x, y: c.y, w: c.w, h: Math.round(region.h * 0.55),
      });
    });
  } else {
    const cells = splitRow(region, topLevel.length, gutter);
    topLevel.forEach((el, i) => {
      const c = cells[i]!;
      placements.set(el.id, { x: c.x, y: c.y, w: c.w, h: c.h });
    });
  }
  for (const { el, parent } of inlined) {
    placements.set(el.id, { x: 0, y: 0, inside: parent, pad: 16 });
  }
}

// ── process composition (Phase 7B) ──────────────────────────────

/**
 * Deterministic badge diameter for a process step card. Exported so the
 * plan builder renders the badge chrome with the same size the layout
 * reserved for it.
 */
export function stepBadgeSize(cardW: number): number {
  return Math.min(68, Math.max(44, Math.round(cardW * 0.14)));
}

/** Interior padding for process step cards (content-proportional). */
function stepPad(cardW: number): number {
  return Math.min(32, Math.max(18, Math.round(cardW * 0.06)));
}

/**
 * Semantic process composition: each top-level step is a card; texts
 * inlined into a step are its label content. Card geometry is derived
 * from the label's boosted fit — short labels scale up substantially
 * (bounded by the subtitle scale), long labels wrap/shrink instead of
 * inflating the card. Cards are uniform per scene, vertically centered
 * as a group inside the steps region, and horizontally centered inside
 * their cells so connector gaps stay rhythmic. >4 steps wraps to two
 * balanced rows. Fully deterministic: two bounded fit passes only.
 */
function placeProcessSteps(
  topLevel: SceneElement[],
  inlined: Array<{ el: SceneElement; parent: string }>,
  region: Rect,
  gutter: number,
  placements: Map<string, Placement>,
  theme: ResolvedTheme,
  W: number,
): void {
  const n = topLevel.length;
  const rows = n > 4 ? 2 : 1;
  const rowGap = Math.round(gutter * 0.6);
  const rowH = rows === 1 ? region.h : Math.round((region.h - rowGap) / 2);
  const firstRow = Math.ceil(n / rows);
  const secondCount = n - firstRow;
  const cellsRow0 = splitRow(
    rect(region.x, region.y, region.w, rowH), firstRow, gutter);
  const cellsRow1 = rows === 2
    ? splitRow(rect(region.x, region.y, region.w, rowH), secondCount, gutter)
    : [];
  const cellW = Math.min(cellsRow0[0]?.w ?? region.w, cellsRow1[0]?.w ?? region.w);

  const labelsOf = new Map<string, TextElement[]>();
  for (const it of inlined) {
    if (it.el.type !== "text") continue;
    const arr = labelsOf.get(it.parent) ?? [];
    arr.push(it.el as TextElement);
    labelsOf.set(it.parent, arr);
  }
  const textGap = Math.max(8, Math.round(rowH * 0.02));

  // Card content metrics vs a candidate width. The cap keeps short labels
  // prominent but bounded; explicit font_size always wins.
  const measure = (el: SceneElement, cardW: number) => {
    const texts = labelsOf.get(el.id) ?? [];
    const selfTexts: TextElement[] = el.type === "text" ? [el as TextElement] : [];
    const all = texts.concat(selfTexts);
    const pad = stepPad(cardW);
    const badge = texts.length > 0 ? stepBadgeSize(cardW) : 0;
    const innerW = Math.max(80, cardW - 2 * pad);
    const gaps = Math.max(0, all.length - 1) * textGap;
    const fitH = Math.max(24, rowH - badge - 2 * pad - gaps);
    const sizes = new Map<string, number>();
    let textH = 0;
    let needW = 0;
    for (const t of all) {
      const rt = roleTypography(theme, t.role, W);
      const weight = t.font_weight ?? rt.weight;
      const lh = t.line_height ?? rt.lineHeight;
      const cap = Math.min(
        Math.round(rt.preferred * 2.4),
        Math.round(theme.fonts.subtitle.size * 1.5),
      );
      const s = t.font_size ?? fitTextSize(
        t.content, weight, lh, innerW, fitH, cap, rt.preferred);
      sizes.set(t.id, s);
      const { lines } = estimateTextHeight(t.content, s, weight, lh, innerW, 3);
      textH += Math.ceil(lines * s * lh);
      needW = Math.max(
        needW, Math.min(innerW, estimateTextWidth(t.content, s, weight)));
    }
    const contentH = badge + 2 * pad + textH + gaps;
    const needCardW = Math.max(300, needW + 2 * pad + badge);
    return { all, sizes, contentH, needCardW };
  };

  // Pass A: measure at cell width → derive the uniform card footprint.
  let cardW = 0;
  let cardH = 0;
  const passA = new Map<string, ReturnType<typeof measure>>();
  topLevel.forEach((el, i) => {
    const cell = i < firstRow ? cellsRow0[i]! : cellsRow1[i - firstRow]!;
    const mm = measure(el, cell.w);
    passA.set(el.id, mm);
    cardW = Math.max(cardW, mm.needCardW);
    cardH = Math.max(cardH, mm.contentH);
  });
  cardW = Math.min(cellW, cardW);
  const minCardH = Math.max(96, Math.round(rowH * 0.34));
  cardH = Math.min(rowH, Math.max(minCardH, cardH));

  // Pass B: re-fit labels against the final card footprint (bounded once).
  const finalMetrics = new Map<string, ReturnType<typeof measure>>();
  for (const el of topLevel) {
    finalMetrics.set(el.id, measure(el, cardW));
  }
  cardH = Math.min(
    rowH,
    Math.max(minCardH, ...topLevel.map((el) => finalMetrics.get(el.id)!.contentH)),
  );

  // Center the whole stack vertically; each card centers in its cell so
  // connector gaps (cell remainder + gutter) stay uniform.
  const stackH = rows * cardH + (rows - 1) * rowGap;
  const baseY = region.y + Math.round((region.h - stackH) / 2);
  topLevel.forEach((el, i) => {
    const cell = i < firstRow ? cellsRow0[i]! : cellsRow1[i - firstRow]!;
    const y = baseY + (i < firstRow ? 0 : cardH + rowGap);
    const p: Placement = {
      x: cell.x + Math.round((cell.w - cardW) / 2),
      y,
      w: cardW,
      h: cardH,
    };
    const mm = finalMetrics.get(el.id)!;
    if (el.type === "text") {
      const s = mm.sizes.get(el.id);
      if (s !== undefined) p.labelSize = s;
    }
    placements.set(el.id, p);
  });

  const pad = stepPad(cardW);
  for (const it of inlined) {
    const p: Placement = { x: 0, y: 0, inside: it.parent, pad };
    const s = finalMetrics.get(it.parent)?.sizes.get(it.el.id);
    if (s !== undefined) p.labelSize = s;
    placements.set(it.el.id, p);
  }
}

function spacingGap(g: number): number {
  return Math.max(12, Math.round(g / 2));
}

/** Fraction of the viewBox actually painted by an SVG's path geometry.
 *  Deterministic approximation: all numeric coordinate pairs across the
 *  whitelisted path data → content bbox / viewBox. Control points are
 *  counted as content, so organic curves estimate slightly large — a
 *  conservative bound is fine for allocation. */
export function svgContentFraction(el: SceneElement): number {
  if (el.type !== "svg") return 1;
  const m = /^\s*[\d.-]+\s+[\d.-]+\s+([\d.-]+)\s+([\d.-]+)\s*$/.exec(el.viewBox);
  if (!m) return 1;
  const vbW = Number(m[1]);
  const vbH = Number(m[2]);
  if (!(vbW > 0) || !(vbH > 0)) return 1;
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  for (const p of el.paths) {
    const nums = (p.d.match(/-?\d*\.?\d+(?:e[-+]?\d+)?/gi) ?? []).map(Number);
    for (let i = 0; i + 1 < nums.length; i += 2) {
      minX = Math.min(minX, nums[i]!);
      maxX = Math.max(maxX, nums[i]!);
      minY = Math.min(minY, nums[i + 1]!);
      maxY = Math.max(maxY, nums[i + 1]!);
    }
  }
  if (!isFinite(minX) || maxX <= minX || maxY <= minY) return 1;
  const fw = (maxX - minX) / vbW;
  const fh = (maxY - minY) / vbH;
  return Math.min(1, Math.max(0.3, Math.max(fw, fh)));
}

/**
 * Diagram main: first item is the focal figure, scaled to its content
 * bounding box and centered inside the budget left over by the callout
 * lanes. Callouts choose lanes by their connector's declared anchor
 * (bottom-anchor source → above, top → below, left → right, right →
 * left), else the least-occupied lane in fixed priority order. Lane
 * boxes size to their boosted label fit; leader lines connect lane edge
 * to focal edge through the reserved gap. Deterministic; advanced
 * routing is Phase 8.
 */
function placeDiagramMain(
  items: SceneElement[],
  region: Rect,
  connectorAnchor: ReadonlyMap<string, string>,
  placements: Map<string, Placement>,
  allElements: readonly SceneElement[],
  theme: ResolvedTheme,
  W: number,
): void {
  // Same inline rule as flow slots: a text directly after a container
  // (shape/svg/image/chart) renders INSIDE it — callout labels belong
  // to their card. Exception: texts referenced by a connector (endpoint
  // callouts) keep their own lane box, e.g. "nucleus_lbl" in diagram 08.
  const connected = new Set<string>();
  for (const el of allElements) {
    if (el.type === "connector" || el.type === "arrow") {
      connected.add(el.from.element);
      connected.add(el.to.element);
    }
  }
  const topLevel: SceneElement[] = [];
  const inlined: Array<{ el: SceneElement; parent: string }> = [];
  for (const el of items) {
    const prev = topLevel[topLevel.length - 1];
    if (
      el.type === "text" &&
      prev &&
      CONTAINER_TYPES.has(prev.type) &&
      !connected.has(el.id)
    ) {
      inlined.push({ el, parent: prev.id });
    } else {
      topLevel.push(el);
    }
  }

  const [first, ...rest] = topLevel;

  const laneFor = (el: SceneElement): (typeof DIAGRAM_LANES)[number] | undefined => {
    const anchor = connectorAnchor.get(el.id);
    switch (anchor) {
      case "bottom": return "above";
      case "top": return "below";
      case "left": return "right";
      case "right": return "left";
      default: return undefined;
    }
  };

  // Lane assignment + callout boxes sized to their boosted label fit.
  const chipPadX = 24;
  const chipPadY = 14;
  const laneItems: Array<{
    el: SceneElement;
    lane: (typeof DIAGRAM_LANES)[number];
    w: number;
    h: number;
    labelSize?: number;
    /** Offset of this item inside its lane stack, along the stack axis. */
    off: number;
  }> = [];
  const used = new Map<string, number>();
  const laneOff = new Map<string, number>();
  for (const el of rest) {
    const wanted = laneFor(el);
    const lane =
      wanted !== undefined && (used.get(wanted) ?? 0) === 0
        ? wanted
        : DIAGRAM_LANES.find((l) => (used.get(l) ?? 0) === 0) ?? "below";
    used.set(lane, (used.get(lane) ?? 0) + 1);
    // Side lanes consume horizontal focal budget — their callout width is
    // capped tighter so the figure keeps ≥ ~50% of the region width on
    // narrow canvases. Vertical lanes only cost height; they stay wider.
    const laneWCap = lane === "left" || lane === "right"
      ? Math.min(360, Math.round(region.w * 0.22))
      : Math.min(360, Math.round(region.w * 0.34));
    let w = laneWCap;
    let h = 90;
    let labelSize: number | undefined;
    if (el.type === "text") {
      const t = el as TextElement;
      const rt = roleTypography(theme, t.role, W);
      const weight = t.font_weight ?? rt.weight;
      const lh = t.line_height ?? rt.lineHeight;
      // Callout cap: up to the subtitle scale — readable, still
      // hierarchically below title/body.
      const cap = Math.min(
        Math.round(rt.preferred * 1.6), theme.fonts.subtitle.size);
      labelSize = t.font_size ?? fitTextSize(
        t.content, weight, lh, w - 2 * chipPadX, 3 * rt.preferred * lh,
        cap, rt.preferred);
      w = Math.min(w, Math.max(160,
        estimateTextWidth(t.content, labelSize, weight) + 2 * chipPadX));
      h = Math.ceil(labelSize * lh) + 2 * chipPadY;
    }
    // Items inside a lane stack along the vertical axis with a fixed 8px
    // rhythm; `off` is this item's cumulative stack offset.
    const off = laneOff.get(lane) ?? 0;
    laneOff.set(lane, off + h + 8);
    laneItems.push({ el, lane, w, h, off, ...(labelSize !== undefined ? { labelSize } : {}) });
  }

  // Focal budget = region minus the reserved lane bands; content-fraction
  // normalization scales the figure by what its paths actually paint.
  const gap = Math.min(64, Math.max(28, Math.round(region.h * 0.04)));
  const stackH = (lane: string) => Math.max(0, (laneOff.get(lane) ?? 0) - 8);
  const laneDepth = (lane: string) =>
    laneItems.filter((i) => i.lane === lane).reduce((m, i) => Math.max(m, i.w), 0);
  const usedLanes = new Set(laneItems.map((i) => i.lane));
  const resL = usedLanes.has("left") ? laneDepth("left") + gap : 0;
  const resR = usedLanes.has("right") ? laneDepth("right") + gap : 0;
  const resT = usedLanes.has("above") ? stackH("above") + gap : 0;
  const resB = usedLanes.has("below") ? stackH("below") + gap : 0;
  const availW = Math.max(120, region.w - resL - resR);
  const availH = Math.max(120, region.h - resT - resB);
  const budget = Math.min(availW, availH);
  const cf = first ? svgContentFraction(first) : 1;
  // Target: painted content ≈ 80% of the lane-adjusted budget — the focal
  // dominates while lanes keep a deterministic gap band around it.
  const size = Math.min(
    budget,
    Math.max(Math.round(budget * 0.35), Math.round((budget * 0.8) / cf)),
  );
  const cx = region.x + resL + Math.round(availW / 2);
  const cy = region.y + resT + Math.round(availH / 2);
  const center = rect(cx - Math.round(size / 2), cy - Math.round(size / 2), size, size);
  if (first) placements.set(first.id, { ...center });

  for (const it of laneItems) {
    const fcx = center.x + center.w / 2;
    const fcy = center.y + center.h / 2;
    let p: Placement;
    switch (it.lane) {
      case "below":
        p = {
          x: Math.round(fcx - it.w / 2),
          y: center.y + center.h + gap + it.off,
          w: it.w, h: it.h,
        };
        break;
      case "above":
        p = {
          x: Math.round(fcx - it.w / 2),
          y: center.y - gap - it.off - it.h,
          w: it.w, h: it.h,
        };
        break;
      case "right":
        p = {
          x: center.x + center.w + gap,
          y: fcy - Math.round(stackH("right") / 2) + it.off,
          w: it.w, h: it.h,
        };
        break;
      case "left":
        p = {
          x: center.x - gap - it.w,
          y: fcy - Math.round(stackH("left") / 2) + it.off,
          w: it.w, h: it.h,
        };
        break;
    }
    if (it.labelSize !== undefined) p.labelSize = it.labelSize;
    placements.set(it.el.id, p);
  }

  // Internal labels: boosted to the focal interior, bounded by the
  // callout cap — readable inside-labels instead of tiny inset text.
  for (const { el, parent } of inlined) {
    const p: Placement = { x: 0, y: 0, inside: parent, pad: 12 };
    const pp = placements.get(parent);
    if (el.type === "text" && pp?.w !== undefined && pp.h !== undefined) {
      const t = el as TextElement;
      const rt = roleTypography(theme, t.role, W);
      const cap = Math.min(
        Math.round(rt.preferred * 1.6), theme.fonts.subtitle.size);
      p.labelSize = t.font_size ?? fitTextSize(
        t.content, t.font_weight ?? rt.weight, t.line_height ?? rt.lineHeight,
        pp.w - 24, pp.h - 24, cap, rt.preferred);
    }
    placements.set(el.id, p);
  }
}

function placeGroupChildren(
  group: GroupElement,
  gp: Placement,
  byId: ReadonlyMap<string, SceneElement>,
  spacing: SpacingScale,
  placements: Map<string, Placement>,
  theme: ResolvedTheme,
  W: number,
): void {
  const pad = group.padding ?? 0;
  const gap = group.gap ?? spacing.md;
  const box = rect(gp.x, gp.y, gp.w ?? 0, gp.h ?? 0);
  const inner = insetRect(box, pad);
  const layout = group.layout ?? "stack";
  const children = group.children
    .map((id) => byId.get(id))
    .filter((e): e is SceneElement => e !== undefined);

  if (layout === "free") {
    for (const child of children) {
      const pos = child.position;
      if (pos && pos.mode !== "slot") {
        placements.set(
          child.id,
          placedBox(pos, inner, intrinsicSize(child, theme, W, byId)),
        );
      } else if (!placements.has(child.id)) {
        placements.set(child.id, { x: inner.x, y: inner.y, w: inner.w, h: inner.h });
      }
    }
    return;
  }
  const cells =
    layout === "hstack"
      ? splitRow(inner, children.length, gap)
      : splitColumn(inner, children.length, gap);
  children.forEach((child, i) => {
    if (placements.has(child.id)) return;
    const c = cells[i]!;
    placements.set(child.id, { x: c.x, y: c.y, w: c.w, h: c.h });
  });
}

// ── collision pass ──────────────────────────────────────────────

/**
 * Classify pairwise overlaps on resolved boxes.
 * Expected: inside-label vs container, group vs descendants, connectors.
 * Unintended: unrelated visible boxes overlapping → bounded resolution:
 * shrink the lower-priority box so it ends above the other's top edge;
 * if that cannot yield a sane box, emit LAYOUT_COLLISION_UNRESOLVED.
 */
function resolveCollisions(
  elements: ResolvedElement[],
  childOf: ReadonlyMap<string, string>,
  diagnostics: LayoutDiagnostic[],
): void {
  // Containers (groups) and negative-z paint layers never participate:
  // a free group's box is derived from its children, and z<0 elements are
  // background paint that content is allowed to overlay (flow rings,
  // zones, axes) — same exclusion the browser audit applies.
  const boxed = elements.filter(
    (e) => e.box && !e.hidden && !e.inside && e.kind !== "group" && e.zIndex >= 0,
  );
  const insideOf = new Map<string, string>();
  for (const e of elements) if (e.inside) insideOf.set(e.id, e.inside);

  const ancestorChain = (id: string): Set<string> => {
    const chain = new Set<string>();
    let cur = childOf.get(id);
    while (cur !== undefined && !chain.has(cur)) {
      chain.add(cur);
      cur = childOf.get(cur);
    }
    return chain;
  };
  const related = (a: ResolvedElement, b: ResolvedElement): boolean => {
    if (insideOf.get(a.id) === b.id || insideOf.get(b.id) === a.id) return true;
    const aa = ancestorChain(a.id);
    if (aa.has(b.id)) return true;
    const ab = ancestorChain(b.id);
    if (ab.has(a.id)) return true;
    for (const anc of aa) if (ab.has(anc)) return true;
    return false;
  };

  for (let i = 0; i < boxed.length; i++) {
    for (let j = i + 1; j < boxed.length; j++) {
      const a = boxed[i]!;
      const b = boxed[j]!;
      if (related(a, b)) continue;
      const A = a.box!;
      const B = b.box!;
      const ox = Math.min(A.x + A.w, B.x + B.w) - Math.max(A.x, B.x);
      const oy = Math.min(A.y + A.h, B.y + B.h) - Math.max(A.y, B.y);
      if (ox <= 4 || oy <= 4) continue;

      // Bounded resolution: lower priority box yields vertical space.
      const loser = a.priority >= b.priority ? a : b;
      const winner = loser === a ? b : a;
      const lb = loser.box!;
      const wb = winner.box!;
      const gap = 8;
      let fixed = false;
      if (lb.y >= wb.y + wb.h - 1 || lb.y + lb.h <= wb.y + 1) continue;
      // Try shrinking the loser upward or downward to clear the winner.
      const above = wb.y - gap - lb.y;
      const below = lb.y + lb.h - (wb.y + wb.h + gap);
      if (lb.y < wb.y && above >= 24) {
        lb.h = above;
        fixed = true;
      } else if (lb.y + lb.h > wb.y + wb.h && below >= 24) {
        lb.h = below;
        lb.y = wb.y + wb.h + gap;
        fixed = true;
      }
      if (!fixed) {
        diagnostics.push({
          code: "LAYOUT_COLLISION_UNRESOLVED",
          elementId: loser.id,
          message: `Unresolved overlap between "${a.id}" and "${b.id}".`,
        });
      } else {
        diagnostics.push({
          code: "LAYOUT_TEXT_SHRUNK",
          elementId: loser.id,
          message: `Box of "${loser.id}" compressed to resolve overlap with "${winner.id}".`,
        });
      }
    }
  }
}
