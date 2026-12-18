/**
 * Pixel-space geometry primitives for the static renderer.
 * All rects are canvas-absolute CSS pixels.
 */

export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

export function rect(x: number, y: number, w: number, h: number): Rect {
  return { x, y, w, h };
}

export function insetRect(r: Rect, px: number, py = px): Rect {
  return {
    x: r.x + px,
    y: r.y + py,
    w: Math.max(0, r.w - 2 * px),
    h: Math.max(0, r.h - 2 * py),
  };
}

/** Split `r` into `n` equal horizontal cells separated by `gap`. */
export function splitRow(r: Rect, n: number, gap: number): Rect[] {
  if (n <= 0) return [];
  const w = (r.w - gap * (n - 1)) / n;
  const cells: Rect[] = [];
  for (let i = 0; i < n; i++) {
    cells.push(rect(r.x + i * (w + gap), r.y, Math.max(0, w), r.h));
  }
  return cells;
}

/** Split `r` into `n` equal vertical cells separated by `gap`. */
export function splitColumn(r: Rect, n: number, gap: number): Rect[] {
  if (n <= 0) return [];
  const h = (r.h - gap * (n - 1)) / n;
  const cells: Rect[] = [];
  for (let i = 0; i < n; i++) {
    cells.push(rect(r.x, r.y + i * (h + gap), r.w, Math.max(0, h)));
  }
  return cells;
}

export function centerRect(container: Rect, w: number, h: number): Rect {
  return rect(
    container.x + (container.w - w) / 2,
    container.y + (container.h - h) / 2,
    Math.max(0, w),
    Math.max(0, h),
  );
}
