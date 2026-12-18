/**
 * Content priority classes — deterministic sacrifice order when layout
 * gets tight. Lower number = more important; P0 never yields space.
 */

import type { SceneElement } from "../schema/types.js";

export const PRIORITY = {
  /** Title / primary number — dominant content. */
  P0: 0,
  /** Key visual: image, svg diagram, chart, primary shape. */
  P1: 1,
  /** Subtitle / quote — strong supporting text. */
  P2: 2,
  /** Body text / labels / secondary visuals. */
  P3: 3,
  /** Captions / decorative support. */
  P4: 4,
} as const;

export type PriorityClass = (typeof PRIORITY)[keyof typeof PRIORITY];

export function priorityOf(el: SceneElement): PriorityClass {
  switch (el.type) {
    case "text":
      switch (el.role) {
        case "title":
        case "number":
          return PRIORITY.P0;
        case "subtitle":
        case "quote":
          return PRIORITY.P2;
        case "body":
        case "label":
          return PRIORITY.P3;
        case "caption":
          return PRIORITY.P4;
      }
      return PRIORITY.P3;
    case "image":
    case "svg":
    case "chart":
      return PRIORITY.P1;
    case "shape":
      return PRIORITY.P1;
    case "icon":
      return PRIORITY.P3;
    case "group":
      return PRIORITY.P2; // containers yield to their children in practice
    case "arrow":
    case "connector":
      return PRIORITY.P4;
  }
}
