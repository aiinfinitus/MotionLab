/**
 * Spacing scale + safe area. Finite scale derived from the theme's base
 * spacing so layouts never scatter arbitrary numbers.
 */

import type { ResolvedTheme } from "./theme-resolver.js";

export interface SpacingScale {
  xs: number;
  sm: number;
  md: number;
  lg: number;
  xl: number;
  xxl: number;
}

export function spacingScale(theme: ResolvedTheme): SpacingScale {
  const g = theme.spacing.gap; // 24 in the builtin theme
  return {
    xs: Math.round(g / 3), // 8
    sm: Math.round((g * 2) / 3), // 16
    md: g, // 24
    lg: theme.spacing.slot_gap, // 48
    xl: theme.spacing.margin, // 96
    xxl: Math.round(theme.spacing.margin * 1.5), // 144
  };
}

/**
 * Safe-area margin: theme margin scaled with canvas width relative to the
 * canonical 1920 baseline, clamped so small canvases keep breathing room
 * and huge canvases do not waste space.
 */
export function safeMargin(theme: ResolvedTheme, canvasWidth: number): number {
  const scaled = Math.round((theme.spacing.margin * canvasWidth) / 1920);
  return Math.min(160, Math.max(48, scaled));
}
