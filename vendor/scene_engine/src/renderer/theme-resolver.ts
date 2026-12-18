/**
 * Theme resolution: builtin theme registry + whitelisted theme_overrides.
 * Themes are engine-owned JSON; SceneSpec selects by name only — never a path.
 */

import { validateThemeSpec } from "../schema/validator.js";
import type { FontRole, SceneSpec, ThemePaletteKey } from "../schema/types.js";
import { renderError } from "./errors.js";

import educationalCartoonWhite from "../../themes/educational-cartoon-white.json" with { type: "json" };
import professionalLight from "../../themes/professional-light.json" with { type: "json" };
import darkTech from "../../themes/dark-tech.json" with { type: "json" };

export interface ThemeFont {
  family: string;
  size: number;
  weight: number;
  line_height: number;
}

/** Phase 7A semantic design tokens — normalized per theme. */
export interface ThemeTokens {
  colors: {
    surfaceAlt: string;
    mutedForeground: string;
    primary: string;
    secondary: string;
    accent: string;
    success: string;
    warning: string;
    danger: string;
    outline: string;
    connector: string;
    shadow: string;
  };
  strokes: { thin: number; normal: number; strong: number; hero: number };
  radii: { none: number; small: number; medium: number; large: number; pill: number };
  spacingScale: { xs: number; sm: number; md: number; lg: number; xl: number; xxl: number };
  icons: { strokeWidth: number };
  decorationDensity: "none" | "low" | "medium";
  connector: { arrowScale: number };
}

export interface ThemeSpec {
  schema_version: number;
  name: string;
  palette: Record<ThemePaletteKey, string>;
  fonts: Record<FontRole, ThemeFont>;
  stroke: { width: number; style: string };
  radius: number;
  shadow: string;
  spacing: { margin: number; gap: number; slot_gap: number };
  background: string;
  tokens?: ThemeTokens;
}

export type ResolvedTheme = ThemeSpec;

/**
 * Canonical Phase 1 font stack. Theme `family` values are symbolic
 * ("system-sans"); bundling real font files is deferred to a later phase.
 * "Segoe UI" is tried first, Arial is the metric fallback, generic
 * sans-serif last.
 */
export const PRIMARY_FONT_STACK = "'Segoe UI', Arial, sans-serif";

const BUILTIN_THEMES: readonly ThemeSpec[] = [
  educationalCartoonWhite as ThemeSpec,
  professionalLight as ThemeSpec,
  darkTech as ThemeSpec,
];

const themeRegistry = new Map<string, ThemeSpec>(
  BUILTIN_THEMES.map((t) => [t.name, t]),
);

export function listBuiltinThemes(): string[] {
  return [...themeRegistry.keys()];
}

/** Normalized semantic tokens. Themes without an explicit `tokens`
 *  section derive defaults from their legacy palette/stroke/radius so
 *  every resolved theme exposes the full token set. */
export function resolveVisualTokens(theme: ResolvedTheme): ThemeTokens {
  if (theme.tokens) return structuredClone(theme.tokens);
  return {
    colors: {
      surfaceAlt: theme.palette.surface,
      mutedForeground: theme.palette.muted,
      primary: theme.palette.accent1,
      secondary: theme.palette.accent2,
      accent: theme.palette.accent3,
      success: theme.palette.accent2,
      warning: theme.palette.accent3,
      danger: theme.palette.accent1,
      outline: theme.palette.ink,
      connector: theme.palette.ink,
      shadow: "transparent",
    },
    strokes: {
      thin: Math.max(1, theme.stroke.width / 2),
      normal: theme.stroke.width,
      strong: theme.stroke.width * 1.5,
      hero: theme.stroke.width * 2,
    },
    radii: {
      none: 0,
      small: theme.radius / 2,
      medium: theme.radius,
      large: theme.radius * 2,
      pill: 999,
    },
    spacingScale: {
      xs: theme.spacing.gap / 3,
      sm: theme.spacing.gap / 1.5,
      md: theme.spacing.gap,
      lg: theme.spacing.slot_gap,
      xl: theme.spacing.margin,
      xxl: theme.spacing.margin * 1.5,
    },
    icons: { strokeWidth: 2.4 },
    decorationDensity: "none",
    connector: { arrowScale: 3 },
  };
}

/** Resolve the scene's theme + whitelisted overrides. Fail closed. */
export function resolveTheme(spec: SceneSpec): ResolvedTheme {
  const base = themeRegistry.get(spec.theme);
  if (!base) {
    throw renderError(
      "RENDER_THEME_NOT_FOUND",
      spec.theme,
      `Unknown theme "${spec.theme}".`,
    );
  }
  const issues = validateThemeSpec(base);
  if (issues.length > 0) {
    throw renderError(
      "RENDER_THEME_INVALID",
      spec.theme,
      `Builtin theme "${spec.theme}" failed validation: ${issues[0]?.code}.`,
    );
  }
  const theme = structuredClone(base);
  const ov = spec.theme_overrides;
  if (ov?.palette) {
    for (const [key, color] of Object.entries(ov.palette)) {
      if (key in theme.palette) {
        theme.palette[key as ThemePaletteKey] = color;
      }
    }
  }
  if (ov?.fonts) {
    for (const [role, f] of Object.entries(ov.fonts)) {
      const font = theme.fonts[role as FontRole];
      if (font && f) font.size = font.size * f.size_scale;
    }
  }
  return theme;
}
