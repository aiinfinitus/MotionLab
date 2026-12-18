/**
 * SceneSpec v1 — TypeScript contract types.
 *
 * These types mirror schemas/scene-spec-v1.schema.json. The JSON Schema is
 * the canonical contract; these types describe the validated output shape.
 * No `any` — strict discriminated unions only.
 */

export const SCENE_SPEC_VERSION = 1 as const;

export type Id = string;
export type Color = string; // "#RRGGBB" | "#RRGGBBAA" | "transparent"
export type Anchor = "top" | "bottom" | "left" | "right" | "center" | "auto";

export interface Canvas {
  width: number;
  height: number;
}

export type Fps = 24 | 25 | 30 | 50 | 60;

export type Visibility = "visible" | "hidden";

export type PositionMode = "slot" | "relative" | "absolute";

export interface SlotPosition {
  mode: "slot";
}

export interface RelativePosition {
  mode: "relative";
  /** Fraction of canvas width, 0..1 */
  x: number;
  /** Fraction of canvas height, 0..1 */
  y: number;
}

export interface AbsolutePosition {
  mode: "absolute";
  /** Pixels from canvas left edge. */
  x: number;
  /** Pixels from canvas top edge. */
  y: number;
}

export type Position = SlotPosition | RelativePosition | AbsolutePosition;

export interface ElementStyle {
  opacity?: number;
}

export interface ElementBase {
  id: Id;
  slot?: string;
  z_index?: number;
  visibility?: Visibility;
  position?: Position;
  style?: ElementStyle;
}

export type TextRole =
  | "title"
  | "subtitle"
  | "body"
  | "caption"
  | "label"
  | "quote"
  | "number";

export type TextFit = "shrink" | "ellipsis" | "error";

export interface TextElement extends ElementBase {
  type: "text";
  /** Plain text only. May legitimately contain <, >, &, quotes; the renderer
   *  must inject via textContent, never innerHTML. */
  content: string;
  role: TextRole;
  fit?: TextFit;
  font_family?: string;
  font_size?: number;
  font_weight?: 400 | 500 | 600 | 700 | 800 | 900;
  line_height?: number;
  align?: "left" | "center" | "right";
  color?: Color;
  max_lines?: number;
}

export interface ImageCrop {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface ImageElement extends ElementBase {
  type: "image";
  asset_id: Id;
  fit: "contain" | "cover";
  crop?: ImageCrop;
  mask?: "none" | "circle" | "rounded";
  border_radius?: number;
  opacity?: number;
}

export interface ShapeElement extends ElementBase {
  type: "shape";
  shape: "rect" | "rounded_rect" | "circle" | "ellipse" | "line";
  fill?: Color;
  stroke?: Color;
  stroke_width?: number;
}

export interface SvgPath {
  d: string;
  fill?: Color;
  stroke?: Color;
  stroke_width?: number;
}

/** Declarative SVG: path data only, never markup. The engine builds nodes. */
export interface SvgElement extends ElementBase {
  type: "svg";
  viewBox: string;
  paths: SvgPath[];
}

export interface IconElement extends ElementBase {
  type: "icon";
  asset_id: Id;
  size?: number;
  color?: Color;
}

export interface Endpoint {
  element: Id;
  anchor: Anchor;
}

export interface ConnectorElement extends ElementBase {
  type: "arrow" | "connector";
  from: Endpoint;
  to: Endpoint;
  kind?: "straight" | "elbow" | "curve";
  marker?: "arrow" | "dot" | "none";
  stroke?: Color;
  stroke_width?: number;
}

export type ChartKind = "bar" | "line" | "donut" | "progress" | "big_number";

export interface ChartSeries {
  name: string;
  values: number[];
}

export interface ChartElement extends ElementBase {
  type: "chart";
  chart: ChartKind;
  labels: string[];
  series: ChartSeries[];
  axis?: { x_label?: string; y_label?: string };
  legend?: boolean;
  format?: { decimals?: number; prefix?: string; suffix?: string };
}

export interface GroupElement extends ElementBase {
  type: "group";
  children: Id[];
  layout?: "stack" | "hstack" | "free";
  gap?: number;
  padding?: number;
  align?: "start" | "center" | "end" | "stretch";
}

export type SceneElement =
  | TextElement
  | ImageElement
  | ShapeElement
  | SvgElement
  | IconElement
  | ConnectorElement
  | ChartElement
  | GroupElement;

export type Easing = "linear" | "ease" | "ease_in" | "ease_out" | "ease_in_out";

export type AnimationEffect =
  | "fade_in"
  | "fade_out"
  | "fade_up"
  | "fade_down"
  | "slide_left"
  | "slide_right"
  | "scale_in"
  | "scale_out"
  | "draw"
  | "reveal"
  | "typewriter"
  | "count_up"
  | "path_motion";

export interface AnimationParams {
  distance_px?: number;
  scale_from?: number;
  direction?: "forward" | "reverse" | "left" | "right" | "up" | "down";
  from?: number;
  to?: number;
  decimals?: number;
  prefix?: string;
  suffix?: string;
  d?: string;
  rotate?: boolean;
}

export interface Animation {
  id: Id;
  /** SceneSpec element id only — never a selector. */
  target: Id;
  effect: AnimationEffect;
  start_sec: number;
  duration_sec: number;
  easing?: Easing;
  params?: AnimationParams;
}

export type AssetType =
  | "local_file"
  | "generated_image"
  | "generated_svg"
  | "builtin_icon";

export type AssetMime =
  | "image/png"
  | "image/jpeg"
  | "image/webp"
  | "image/svg+xml";

export interface AssetRef {
  asset_id: Id;
  type: AssetType;
  /** Relative path for local/generated assets; logical id for builtin_icon. */
  ref: string;
  mime: AssetMime;
  sha256?: string;
}

export type LayoutType =
  | "title_center"
  | "title_visual"
  | "split"
  | "comparison"
  | "timeline"
  | "process"
  | "statistic"
  | "quote"
  | "diagram"
  | "image_focus"
  | "three_column";

export interface Layout {
  type: LayoutType;
  /** Semantic slot name -> element ids. Authority for slot assignment. */
  slots: Record<string, Id[]>;
  /** Pixels reserved at the bottom of the canvas (e.g. burned-in
   *  captions). Slot regions are computed inside the remaining height.
   *  Clamped to 40% of canvas height at resolve time. */
  bottom_reserve_px?: number;
}

export interface Background {
  type: "solid";
  value: Color;
}

export type ThemePaletteKey =
  | "background"
  | "ink"
  | "accent1"
  | "accent2"
  | "accent3"
  | "muted"
  | "surface";

export type FontRole =
  | "title"
  | "subtitle"
  | "body"
  | "caption"
  | "label"
  | "quote"
  | "number";

export interface FontOverride {
  size_scale: number; // >0, <=4
}

/** Whitelisted overrides only — no families, spacing, radius, shadow. */
export interface ThemeOverrides {
  palette?: Partial<Record<ThemePaletteKey, Color>>;
  fonts?: Partial<Record<FontRole, FontOverride>>;
}

export interface SceneMetadata {
  title?: string;
  description?: string;
  tags?: string[];
}

export interface SceneSpec {
  schema_version: typeof SCENE_SPEC_VERSION;
  scene_id: Id;
  canvas: Canvas;
  fps: Fps;
  duration_sec: number;
  theme: string;
  theme_overrides?: ThemeOverrides;
  background: Background;
  layout: Layout;
  elements: SceneElement[];
  animations: Animation[];
  assets: AssetRef[];
  metadata: SceneMetadata;
}
