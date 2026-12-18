/**
 * Deterministic color-contrast helpers (WCAG 2.x relative luminance).
 * Engineering signal only — not an accessibility certification.
 * Thresholds: ≥4.5 normal text, ≥3.0 large text / non-text contrast.
 */

function channel(c: number): number {
  const v = c / 255;
  return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
}

/** WCAG relative luminance 0..1 for "#RRGGBB" ("#RRGGBBAA" alpha ignored). */
export function relativeLuminance(hex: string): number {
  const m = /^#([0-9A-Fa-f]{6})/.exec(hex.trim());
  if (!m) return 0;
  const n = parseInt(m[1]!, 16);
  const r = channel((n >> 16) & 0xff);
  const g = channel((n >> 8) & 0xff);
  const b = channel(n & 0xff);
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** Contrast ratio 1..21 between two solid hex colors ("transparent" → bg). */
export function contrastRatio(a: string, b: string): number {
  const l1 = relativeLuminance(a);
  const l2 = relativeLuminance(b);
  const [hi, lo] = l1 >= l2 ? [l1, l2] : [l2, l1];
  return (hi + 0.05) / (lo + 0.05);
}

export function passesNormalText(fg: string, bg: string): boolean {
  return contrastRatio(fg, bg) >= 4.5;
}

export function passesLargeText(fg: string, bg: string): boolean {
  return contrastRatio(fg, bg) >= 3;
}

/** Pick the highest-contrast candidate (deterministic order tie-break). */
export function chooseReadableTextColor(
  background: string,
  candidates: readonly string[],
): string {
  let best = candidates[0] ?? "#000000";
  let bestRatio = -1;
  for (const c of candidates) {
    const r = contrastRatio(c, background);
    if (r > bestRatio) {
      best = c;
      bestRatio = r;
    }
  }
  return best;
}
