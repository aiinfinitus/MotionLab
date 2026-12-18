/**
 * Render plan: serializable node model produced in Node, consumed by the
 * in-page runtime. DOM construction, measurement-based fitting, connector
 * geometry and audit all happen in the page; the plan carries only
 * whitelisted, sanitized values.
 */

import type {
  SceneSpec,
  SceneElement,
  Anchor,
  Color,
} from "../schema/types.js";
import type { ResolvedTheme } from "./theme-resolver.js";
import { resolveVisualTokens } from "./theme-resolver.js";
import type { ResolvedLayout, LayoutDiagnostic } from "./layout-resolver.js";
import { stepBadgeSize } from "./layout-resolver.js";
import { roleTypography } from "./typography.js";
import { chooseReadableTextColor, contrastRatio } from "../visual/contrast.js";
import type { ResolvedAsset } from "./asset-resolver.js";
import { builtinIcon } from "./asset-resolver.js";
import { renderError } from "./errors.js";

export interface PlanBase {
  id: string;
  kind: string;
  z: number;
  order: number;
  hidden: boolean;
  opacity: number;
  x?: number;
  y?: number;
  w?: number;
  h?: number;
  inside?: string;
  pad?: number;
  /** Immediate parent group id — runtime nests the DOM node inside it. */
  group?: string;
}

export interface PlanText extends PlanBase {
  kind: "text";
  content: string;
  fontSize: number;
  fontWeight: number;
  lineHeight: number;
  color: Color;
  align: "left" | "center" | "right";
  fit: "shrink" | "ellipsis" | "error";
  maxLines?: number;
  /** Role-specific shrink floor — never below this. */
  minFontPx: number;
  /** Engine-owned callout chip (diagram lane labels, Phase 7B). */
  chip?: { fill: Color; stroke: Color; radius: number };
}

export interface PlanShape extends PlanBase {
  kind: "shape";
  shape: "rect" | "rounded_rect" | "circle" | "ellipse" | "line";
  fill: Color;
  stroke?: Color;
  strokeWidth: number;
  radius: number;
  /** Engine-owned step chrome (process preset, Phase 7B). */
  topBar?: Color;
  badge?: { text: string; fill: Color; color: Color; size: number };
}

export interface PlanSvgPath {
  d: string;
  fill?: Color;
  stroke?: Color;
  strokeWidth?: number;
}

export interface PlanSvg extends PlanBase {
  kind: "svg";
  viewBox: string;
  paths: PlanSvgPath[];
}

export interface PlanImage extends PlanBase {
  kind: "image";
  src?: string;
  placeholderLabel?: string;
  fit: "contain" | "cover";
  mask: "none" | "circle" | "rounded";
  borderRadius: number;
}

export interface PlanIcon extends PlanBase {
  kind: "icon";
  viewBox: string;
  paths: string[];
  size: number;
  color: Color;
  placeholderLabel?: string;
}

export interface PlanConnector extends PlanBase {
  kind: "connector";
  isArrow: boolean;
  from: { el: string; anchor: Anchor };
  to: { el: string; anchor: Anchor };
  connKind: "straight" | "elbow" | "curve";
  marker: "arrow" | "dot" | "none";
  stroke: Color;
  strokeWidth: number;
}

export interface PlanChart extends PlanBase {
  kind: "chart";
  chart: "bar" | "line" | "donut" | "progress" | "big_number";
  labels: string[];
  series: Array<{ name: string; values: number[] }>;
  axis?: { x_label?: string; y_label?: string };
  legend: boolean;
  format: { decimals: number; prefix: string; suffix: string };
  colors: Color[];
  fonts: {
    number: { size: number; weight: number };
    label: { size: number; weight: number };
    caption: { size: number; weight: number };
  };
}

export interface PlanGroup extends PlanBase {
  kind: "group";
  /** Engine-owned card chrome (comparison/process/three_column groups). */
  card?: {
    fill: Color;
    stroke: Color;
    strokeWidth: number;
    radius: number;
    /** Optional deterministic accent bar on the card's top edge. */
    topBar?: Color;
  };
}

/** Engine-owned decorative primitive (timeline axis, accents). */
export interface PlanDecor extends PlanBase {
  kind: "decor";
  decor: "hrule" | "accent_underline" | "corner_dots" | "accent_band";
  stroke: Color;
  strokeWidth: number;
  fill?: Color;
  radius?: number;
}

export type PlanNode =
  | PlanText
  | PlanShape
  | PlanSvg
  | PlanImage
  | PlanIcon
  | PlanConnector
  | PlanChart
  | PlanGroup
  | PlanDecor;

export interface RenderPlan {
  version: 1;
  sceneId: string;
  canvas: { width: number; height: number };
  background: Color;
  fontStack: string;
  palette: Record<string, Color>;
  minFontPx: number;
  /** Theme icon stroke width + connector arrowhead scale (tokens). */
  iconStroke: number;
  connectorArrowScale: number;
  diagnostics: LayoutDiagnostic[];
  /** Compiled deterministic animation timeline (Phase 3). */
  timeline?: import("../anim/compiler.js").CompiledTimeline;
  nodes: PlanNode[];
}

/** Minimum rendered font size for the `shrink` fit strategy. */
export const MIN_FONT_PX = 12;

interface BuildCtx {
  spec: SceneSpec;
  theme: ResolvedTheme;
  layout: ResolvedLayout;
  assets: ReadonlyMap<string, ResolvedAsset>;
  timeline?: import("../anim/compiler.js").CompiledTimeline;
}

export function buildRenderPlan(ctx: BuildCtx): RenderPlan {
  const { spec, theme, layout } = ctx;
  const tokens = resolveVisualTokens(theme);
  const nodes: PlanNode[] = [];
  const chartColors = [
    tokens.colors.primary,
    tokens.colors.secondary,
    tokens.colors.accent,
    tokens.colors.outline,
    tokens.colors.mutedForeground,
  ];

  const cardsLayouts = new Set(["comparison", "three_column"]);
  let cardIdx = 0;

  // Phase 7B structural composition: connector endpoints (diagram
  // callouts get chip chrome) and process step sequencing (card badge).
  const connEndpoints = new Set<string>();
  for (const e of spec.elements) {
    if (e.type === "connector" || e.type === "arrow") {
      connEndpoints.add(e.from.element);
      connEndpoints.add(e.to.element);
    }
  }
  const insideParents = new Set<string>();
  for (const p of layout.placements.values()) {
    if (p.inside) insideParents.add(p.inside);
  }
  const stepIndex = new Map<string, number>();
  if (spec.layout.type === "process") {
    let idx = 0;
    for (const id of spec.layout.slots.steps ?? []) {
      const e = spec.elements.find((x) => x.id === id);
      if (e && e.type !== "text" && e.type !== "connector" &&
        e.type !== "arrow" && insideParents.has(id)) {
        stepIndex.set(id, idx++);
      }
    }
  }
  const bars = [tokens.colors.primary, tokens.colors.secondary, tokens.colors.accent];

  spec.elements.forEach((el, order) => {
    const base = baseOf(el, order, layout);
    switch (el.type) {
      case "text": {
        const role = theme.fonts[el.role];
        const rt = roleTypography(theme, el.role, spec.canvas.width);
        const placement = layout.placements.get(el.id);
        let color = el.color ?? theme.palette.ink;
        // Contrast safety for inside-labels: when the label sits inside a
        // container whose fill would make the default ink unreadable
        // (e.g. dark theme ink on a light explicit shape fill), pick the
        // most readable theme candidate. Explicit spec color always wins.
        if (el.color === undefined && base.inside) {
          const parent = spec.elements.find((e) => e.id === base.inside);
          if (parent?.type === "shape") {
            const bgFill = parent.fill ?? theme.palette.surface;
            if (contrastRatio(color, bgFill) < 3) {
              color = chooseReadableTextColor(bgFill, [
                theme.palette.ink,
                theme.palette.background,
                tokens.colors.outline,
              ]);
            }
          }
        }
        nodes.push({
          ...base,
          kind: "text",
          content: el.content,
          fontSize: el.font_size ?? placement?.labelSize ?? role.size,
          fontWeight: el.font_weight ?? role.weight,
          lineHeight: el.line_height ?? role.line_height,
          color,
          align: el.align ?? "left",
          fit: el.fit ?? "shrink",
          minFontPx: rt.min,
          ...(el.max_lines !== undefined ? { maxLines: el.max_lines } : {}),
          // Callout chips (Phase 7B/7C): any standalone text that is a
          // connector endpoint reads as an annotation chip — independent
          // of layout preset, so composed scenes get the same chrome.
          ...(!base.inside && base.group === undefined &&
            base.w !== undefined && connEndpoints.has(el.id)
            ? {
                chip: {
                  fill: tokens.colors.surfaceAlt,
                  stroke: tokens.colors.outline,
                  radius: tokens.radii.small,
                },
              }
            : {}),
        });
        break;
      }
      case "shape": {
        const node: PlanShape = {
          ...base,
          kind: "shape",
          shape: el.shape,
          fill: el.fill ?? theme.palette.surface,
          ...(el.stroke !== undefined ? { stroke: el.stroke } : {}),
          strokeWidth: el.stroke_width ?? theme.stroke.width,
          radius: theme.radius,
        };
        // Process step chrome: deterministic accent bar + numbered badge,
        // cycled through the accent family by step order (Phase 7B). A
        // step without a declared stroke still reads as a card — the 7A
        // card language gives it the theme outline.
        const si = stepIndex.get(el.id);
        if (si !== undefined) {
          if (el.stroke === undefined) {
            node.stroke = tokens.colors.outline;
            node.strokeWidth = Math.max(node.strokeWidth, tokens.strokes.normal);
          }
          const accent = bars[si % 3]!;
          node.topBar = accent;
          node.badge = {
            text: String(si + 1).padStart(2, "0"),
            fill: accent,
            color: chooseReadableTextColor(accent, [
              theme.palette.background,
              theme.palette.ink,
            ]),
            size: stepBadgeSize(node.w ?? 300),
          };
        }
        nodes.push(node);
        break;
      }
      case "svg":
        nodes.push({
          ...base,
          kind: "svg",
          viewBox: el.viewBox,
          paths: el.paths.map((p) => ({
            d: p.d,
            ...(p.fill !== undefined ? { fill: p.fill } : {}),
            ...(p.stroke !== undefined ? { stroke: p.stroke } : {}),
            ...(p.stroke_width !== undefined ? { strokeWidth: p.stroke_width } : {}),
          })),
        });
        break;
      case "image": {
        const asset = requireAsset(ctx, el.asset_id, el.id);
        nodes.push({
          ...base,
          kind: "image",
          ...(asset.dataUri !== undefined ? { src: asset.dataUri } : {}),
          ...(asset.placeholder
            ? { placeholderLabel: `Missing asset: ${el.asset_id}` }
            : {}),
          fit: el.fit,
          mask: el.mask ?? "none",
          borderRadius: el.border_radius ?? theme.radius,
        });
        break;
      }
      case "icon": {
        const assetRef = spec.assets.find((a) => a.asset_id === el.asset_id);
        const resolved = ctx.assets.get(el.asset_id);
        const builtin = assetRef ? builtinIcon(assetRef.ref) : undefined;
        const node: PlanIcon = {
          ...base,
          kind: "icon",
          viewBox: builtin?.viewBox ?? "0 0 24 24",
          paths: builtin ? [...builtin.paths] : [],
          size: el.size ?? 48,
          color: el.color ?? theme.palette.ink,
        };
        if (!builtin && resolved?.dataUri) {
          // generated_svg: extract whitelisted geometry only (viewBox + d).
          const svgText = Buffer.from(
            resolved.dataUri.split(",")[1] ?? "",
            "base64",
          ).toString("utf8");
          const vb = /viewBox="([^"]+)"/.exec(svgText);
          if (vb) node.viewBox = vb[1]!;
          node.paths = [...svgText.matchAll(/<path[^>]*\sd="([^"]+)"/g)].map(
            (m) => m[1]!,
          );
        }
        if (!builtin && node.paths.length === 0) {
          node.placeholderLabel = `Missing asset: ${el.asset_id}`;
        }
        nodes.push(node);
        break;
      }
      case "arrow":
      case "connector":
        nodes.push({
          ...base,
          kind: "connector",
          isArrow: el.type === "arrow",
          from: { el: el.from.element, anchor: el.from.anchor },
          to: { el: el.to.element, anchor: el.to.anchor },
          connKind: el.kind ?? (el.type === "arrow" ? "straight" : "straight"),
          marker: el.marker ?? (el.type === "arrow" ? "arrow" : "none"),
          stroke: el.stroke ?? tokens.colors.connector,
          strokeWidth: el.stroke_width ?? theme.stroke.width,
        });
        break;
      case "chart":
        nodes.push({
          ...base,
          kind: "chart",
          chart: el.chart,
          labels: el.labels,
          series: el.series.map((s) => ({ name: s.name, values: s.values })),
          ...(el.axis !== undefined ? { axis: el.axis } : {}),
          legend: el.legend ?? false,
          format: {
            decimals: el.format?.decimals ?? 0,
            prefix: el.format?.prefix ?? "",
            suffix: el.format?.suffix ?? "",
          },
          colors: chartColors,
          fonts: {
            number: { size: theme.fonts.number.size, weight: theme.fonts.number.weight },
            label: { size: theme.fonts.label.size, weight: theme.fonts.label.weight },
            caption: { size: theme.fonts.caption.size, weight: theme.fonts.caption.weight },
          },
        });
        break;
      case "group": {
        const node: PlanGroup = { ...base, kind: "group" };
        if (cardsLayouts.has(spec.layout.type)) {
          // Deterministic top accent bar, cycled through the accent
          // family by the group's card order — harmonious, not normative
          // (no side is privileged by a "better" color).
          node.card = {
            fill: theme.palette.surface,
            stroke: tokens.colors.outline,
            strokeWidth: tokens.strokes.normal,
            radius: tokens.radii.medium,
            topBar: bars[cardIdx % 3]!,
          };
          cardIdx += 1;
        }
        nodes.push(node);
        break;
      }
    }
  });

  // Engine-owned decorations (timeline axis etc.) render behind content.
  for (const d of layout.decorations) {
    nodes.push({
      id: `decor:${d.slot}:${d.kind}`,
      kind: "decor",
      z: -1000,
      order: -1,
      hidden: false,
      opacity: 1,
      x: d.box.x,
      y: d.box.y,
      w: d.box.w,
      h: d.box.h,
      decor: d.kind,
      stroke: d.stroke,
      strokeWidth: d.strokeWidth,
      ...(d.fill !== undefined ? { fill: d.fill } : {}),
      ...(d.radius !== undefined ? { radius: d.radius } : {}),
    });
  }

  return {
    version: 1,
    sceneId: spec.scene_id,
    canvas: { width: spec.canvas.width, height: spec.canvas.height },
    background: spec.background.value,
    fontStack: "'Segoe UI', Arial, sans-serif",
    palette: { ...theme.palette },
    minFontPx: MIN_FONT_PX,
    iconStroke: tokens.icons.strokeWidth,
    connectorArrowScale: tokens.connector.arrowScale,
    diagnostics: [...layout.diagnostics],
    ...(ctx.timeline ? { timeline: ctx.timeline } : {}),
    nodes,
  };
}

function baseOf(el: SceneElement, order: number, layout: ResolvedLayout): PlanBase {
  const p = layout.placements.get(el.id);
  const resolved = layout.elements.find((e) => e.id === el.id);
  const base: PlanBase = {
    id: el.id,
    kind: el.type,
    z: el.z_index ?? 0,
    order,
    hidden: el.visibility === "hidden",
    opacity: el.style?.opacity ?? 1,
    ...(resolved?.groupId ? { group: resolved.groupId } : {}),
  };
  if (p?.inside) {
    base.inside = p.inside;
    base.pad = p.pad ?? 16;
  } else if (p) {
    base.x = p.x;
    base.y = p.y;
    if (p.w !== undefined) base.w = p.w;
    if (p.h !== undefined) base.h = p.h;
  }
  return base;
}

function requireAsset(ctx: BuildCtx, assetId: string, elId: string): ResolvedAsset {
  const a = ctx.assets.get(assetId);
  if (!a) {
    throw renderError(
      "RENDER_ASSET_NOT_FOUND",
      elId,
      `No resolved asset for "${assetId}".`,
    );
  }
  return a;
}
