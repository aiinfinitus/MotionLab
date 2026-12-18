/**
 * Semantic validation for SceneSpec v1 — rules JSON Schema cannot express:
 * cross-references, slot definitions, group acyclicity/depth, timing bounds,
 * asset path safety, effect-specific params, chart shape consistency.
 */

import type { ValidationIssue, ErrorCode } from "./errors.js";
import type {
  Animation,
  SceneSpec,
  GroupElement,
  LayoutType,
} from "./types.js";

/** Required (R) and optional (o) slots per layout preset. */
export const LAYOUT_SLOTS: Record<
  LayoutType,
  { required: string[]; optional: string[] }
> = {
  title_center: { required: ["title"], optional: [] },
  title_visual: { required: ["title", "visual"], optional: [] },
  split: { required: ["left", "right"], optional: ["title"] },
  comparison: { required: ["left", "right"], optional: ["labels", "title"] },
  timeline: { required: ["events"], optional: ["title"] },
  process: { required: ["steps"], optional: ["title"] },
  statistic: { required: ["stat"], optional: ["label"] },
  quote: { required: ["quote"], optional: ["attribution"] },
  diagram: { required: ["main"], optional: ["title"] },
  image_focus: { required: ["image"], optional: ["caption"] },
  three_column: { required: ["left", "center", "right"], optional: ["title"] },
};

const MAX_GROUP_DEPTH = 4;
const MAX_TEXT_CHARS = 2000;
const TIMING_TOLERANCE = 1e-9;

const RE_REMOTE_SCHEME = /^[a-zA-Z][a-zA-Z0-9+.-]*:\/\//;
const RE_WINDOWS_DRIVE = /^[a-zA-Z]:[\\/]/;
const RE_BUILTIN_REF = /^[A-Za-z0-9_.-]+$/;

const RE_TRAILING_DOT_OR_SPACE = /[. ]([\\/]|$)/;

function hasControlChar(ref: string): boolean {
  for (const ch of ref) {
    const code = ch.codePointAt(0) ?? 0;
    if (code <= 0x1f || code === 0x7f) return true;
  }
  return false;
}

function isUnsafeAssetPath(ref: string): boolean {
  if (RE_REMOTE_SCHEME.test(ref)) return true; // http:// https:// file:// etc.
  if (ref.startsWith("file:")) return true;
  if (ref.startsWith("\\\\")) return true; // UNC
  if (RE_WINDOWS_DRIVE.test(ref)) return true;
  if (ref.startsWith("/")) return true; // POSIX absolute
  if (ref.startsWith("~")) return true;
  if (/(^|[\\/])\.\.([\\/]|$)/.test(ref)) return true; // ../ or ..\
  if (hasControlChar(ref)) return true; // ASCII control chars
  if (RE_TRAILING_DOT_OR_SPACE.test(ref)) return true; // Windows segment rules
  if (/[. ]$/.test(ref)) return true; // trailing dot/space on last segment
  return false;
}

export function validateSemantics(spec: SceneSpec): ValidationIssue[] {
  const errors: ValidationIssue[] = [];
  const push = (code: ErrorCode, path: string, message: string): void => {
    errors.push({ code, path, message });
  };

  // ── ID uniqueness ──────────────────────────────────────────────
  const elementIds = new Set<string>();
  spec.elements.forEach((el, i) => {
    if (elementIds.has(el.id)) {
      push("DUPLICATE_ELEMENT_ID", `elements[${i}].id`, `Duplicate element id "${el.id}".`);
    }
    elementIds.add(el.id);
  });
  const animationIds = new Set<string>();
  spec.animations.forEach((a, i) => {
    if (animationIds.has(a.id)) {
      push("DUPLICATE_ANIMATION_ID", `animations[${i}].id`, `Duplicate animation id "${a.id}".`);
    }
    animationIds.add(a.id);
  });
  const assetIds = new Set<string>();
  spec.assets.forEach((a, i) => {
    if (assetIds.has(a.asset_id)) {
      push("DUPLICATE_ASSET_ID", `assets[${i}].asset_id`, `Duplicate asset id "${a.asset_id}".`);
    }
    assetIds.add(a.asset_id);
  });

  const groups = new Map<string, GroupElement>();
  for (const el of spec.elements) {
    if (el.type === "group") groups.set(el.id, el);
  }

  // ── Per-element checks ─────────────────────────────────────────
  spec.elements.forEach((el, i) => {
    const p = `elements[${i}]`;
    if (el.type === "text" && el.content.length > MAX_TEXT_CHARS) {
      push("TEXT_TOO_LONG", `${p}.content`, `Text exceeds ${MAX_TEXT_CHARS} chars.`);
    }
    if ((el.type === "image" || el.type === "icon") && !assetIds.has(el.asset_id)) {
      push("UNKNOWN_ASSET_REF", `${p}.asset_id`, `Unknown asset id "${el.asset_id}".`);
    }
    if (el.type === "icon" && assetIds.has(el.asset_id)) {
      const asset = spec.assets.find((a) => a.asset_id === el.asset_id);
      if (asset && asset.type !== "builtin_icon" && asset.type !== "generated_svg") {
        push("ASSET_TYPE_MISMATCH", `${p}.asset_id`,
          `Icon elements require builtin_icon or generated_svg assets, got "${asset.type}".`);
      }
    }
    if (el.type === "image" && assetIds.has(el.asset_id)) {
      const asset = spec.assets.find((a) => a.asset_id === el.asset_id);
      if (asset && asset.type === "builtin_icon") {
        push("ASSET_TYPE_MISMATCH", `${p}.asset_id`,
          `Image elements cannot reference builtin_icon assets.`);
      }
    }
    if (el.type === "arrow" || el.type === "connector") {
      for (const [key, ep] of [
        ["from", el.from],
        ["to", el.to],
      ] as const) {
        if (!elementIds.has(ep.element)) {
          push("UNKNOWN_ELEMENT_REF", `${p}.${key}.element`,
            `Connector endpoint references unknown element "${ep.element}".`);
        } else if (ep.element === el.id) {
          push("CONNECTOR_SELF_REF", `${p}.${key}.element`,
            `Connector cannot reference itself.`);
        }
      }
    }
    if (el.type === "group") {
      const seen = new Set<string>();
      el.children.forEach((child, ci) => {
        if (!elementIds.has(child)) {
          push("UNKNOWN_ELEMENT_REF", `${p}.children[${ci}]`,
            `Group child "${child}" does not exist.`);
        }
        if (seen.has(child)) {
          push("GROUP_DUPLICATE_CHILD", `${p}.children[${ci}]`,
            `Group contains duplicate child "${child}".`);
        }
        seen.add(child);
        if (child === el.id) {
          push("GROUP_CYCLE", `${p}.children[${ci}]`, `Group "${el.id}" contains itself.`);
        }
      });
    }
  });

  // ── Group cycles / depth ───────────────────────────────────────
  const state = new Map<string, 0 | 1 | 2>(); // 0 unvisited,1 visiting,2 done
  const depth = new Map<string, number>();
  const visit = (id: string, trail: string[]): number => {
    const el = spec.elements.find((e) => e.id === id);
    if (!el || el.type !== "group") return 1;
    const s = state.get(id);
    if (s === 1) {
      push("GROUP_CYCLE", `elements.${id}`, `Group cycle: ${[...trail, id].join(" -> ")}.`);
      return 1;
    }
    if (s === 2) return depth.get(id) ?? 1;
    state.set(id, 1);
    let max = 1;
    for (const c of el.children) {
      const childDepth = visit(c, [...trail, id]);
      max = Math.max(max, 1 + childDepth);
    }
    state.set(id, 2);
    depth.set(id, max);
    return max;
  };
  for (const g of groups.keys()) {
    const d = visit(g, []);
    if (d > MAX_GROUP_DEPTH) {
      push("GROUP_DEPTH_EXCEEDED", `elements.${g}`,
        `Group "${g}" nesting depth ${d} exceeds ${MAX_GROUP_DEPTH}.`);
    }
  }

  // ── Layout slots ───────────────────────────────────────────────
  const slotDef = LAYOUT_SLOTS[spec.layout.type];
  const allowedSlots = new Set([...slotDef.required, ...slotDef.optional]);
  const parentOf = new Map<string, string>(); // element id -> slot or group id
  for (const [slotName, ids] of Object.entries(spec.layout.slots)) {
    if (!allowedSlots.has(slotName)) {
      push("UNKNOWN_SLOT_NAME", `layout.slots.${slotName}`,
        `Slot "${slotName}" is not defined for layout "${spec.layout.type}".`);
      continue;
    }
    for (const id of ids) {
      if (!elementIds.has(id)) {
        push("UNKNOWN_ELEMENT_REF", `layout.slots.${slotName}`,
          `Slot references unknown element "${id}".`);
        continue;
      }
      if (parentOf.has(id)) {
        push("SLOT_MEMBERSHIP", `layout.slots.${slotName}`,
          `Element "${id}" is assigned to more than one container (${parentOf.get(id)} + ${slotName}).`);
      }
      parentOf.set(id, slotName);
    }
  }
  for (const req of slotDef.required) {
    if (!spec.layout.slots[req] || spec.layout.slots[req].length === 0) {
      push("MISSING_REQUIRED_SLOT", `layout.slots.${req}`,
        `Layout "${spec.layout.type}" requires slot "${req}".`);
    }
  }
  // group children are owned by their group, not by slots
  for (const [gid, g] of groups) {
    for (const c of g.children) {
      if (parentOf.has(c)) {
        push("SLOT_MEMBERSHIP", `elements.${gid}.children`,
          `Element "${c}" is both a group child of "${gid}" and a direct slot member "${parentOf.get(c)}".`);
      } else {
        parentOf.set(c, gid);
      }
    }
  }
  for (const el of spec.elements) {
    if (!parentOf.has(el.id)) {
      push("SLOT_MEMBERSHIP", `elements.${el.id}`,
        `Element "${el.id}" is not assigned to any layout slot or group.`);
    }
    if (el.slot !== undefined) {
      const owner = parentOf.get(el.id);
      if (owner !== undefined && groups.has(owner)) {
        push("SLOT_MEMBERSHIP", `elements.${el.id}.slot`,
          `Element "${el.id}" is a group child; "slot" must be omitted.`);
      } else if (owner !== el.slot) {
        push("SLOT_MEMBERSHIP", `elements.${el.id}.slot`,
          `Element "${el.id}".slot "${el.slot}" does not match layout assignment "${owner}".`);
      }
    }
  }

  // ── Animations ─────────────────────────────────────────────────
  spec.animations.forEach((a, i) => {
    const p = `animations[${i}]`;
    if (!elementIds.has(a.target)) {
      push("UNKNOWN_ELEMENT_REF", `${p}.target`, `Animation targets unknown element "${a.target}".`);
    }
    if (a.start_sec + a.duration_sec > spec.duration_sec + TIMING_TOLERANCE) {
      push("TIMING_OUT_OF_BOUNDS", `${p}`,
        `Animation ends at ${a.start_sec + a.duration_sec}s beyond scene duration ${spec.duration_sec}s.`);
    }
    checkEffectParams(a, p, push);
  });

  // ── Assets ─────────────────────────────────────────────────────
  spec.assets.forEach((a, i) => {
    const p = `assets[${i}]`;
    if (a.type === "builtin_icon") {
      if (!RE_BUILTIN_REF.test(a.ref)) {
        push("PATH_UNSAFE", `${p}.ref`,
          `builtin_icon ref must be a logical id [A-Za-z0-9_.-], got "${a.ref}".`);
      }
      if (a.mime !== "image/svg+xml") {
        push("ASSET_TYPE_MISMATCH", `${p}.mime`,
          `builtin_icon assets must use image/svg+xml.`);
      }
    } else {
      if (isUnsafeAssetPath(a.ref)) {
        push("PATH_UNSAFE", `${p}.ref`,
          `Asset ref "${a.ref}" is not a safe relative path.`);
      }
    }
    if (a.type === "generated_svg" && a.mime !== "image/svg+xml") {
      push("ASSET_TYPE_MISMATCH", `${p}.mime`,
        `generated_svg assets must use image/svg+xml.`);
    }
  });

  // ── Chart data shape ───────────────────────────────────────────
  spec.elements.forEach((el, i) => {
    if (el.type !== "chart") return;
    const p = `elements[${i}]`;
    if (el.chart === "bar" || el.chart === "line" || el.chart === "donut") {
      el.series.forEach((s, si) => {
        if (s.values.length !== el.labels.length) {
          push("CHART_DATA_MISMATCH", `${p}.series[${si}].values`,
            `Series "${s.name}" has ${s.values.length} values for ${el.labels.length} labels.`);
        }
      });
    }
    if (el.chart === "progress" || el.chart === "big_number") {
      for (const s of el.series) {
        if (s.values.length !== 1) {
          push("CHART_DATA_MISMATCH", `${p}.series`,
            `Chart "${el.chart}" requires exactly one value per series.`);
          break;
        }
      }
    }
    if (el.chart === "progress") {
      for (const s of el.series) {
        for (const v of s.values) {
          if (v < 0 || v > 1) {
            push("CHART_VALUE_OUT_OF_RANGE", `${p}.series`,
              `Progress values must be normalized to 0..1, got ${v}.`);
            break;
          }
        }
      }
    }
  });

  return errors;
}

function checkEffectParams(
  a: Animation,
  path: string,
  push: (code: ErrorCode, path: string, message: string) => void,
): void {
  const params = a.params ?? {};
  const need = (cond: boolean, msg: string): void => {
    if (!cond) push("EFFECT_PARAMS", `${path}.params`, msg);
  };
  switch (a.effect) {
    case "count_up":
      need(params.from !== undefined && params.to !== undefined,
        `count_up requires params.from and params.to.`);
      need(params.distance_px === undefined && params.scale_from === undefined &&
        params.direction === undefined && params.d === undefined && params.rotate === undefined,
        `count_up params must be limited to from/to/decimals/prefix/suffix.`);
      break;
    case "draw":
      need(params.direction === undefined || params.direction === "forward" || params.direction === "reverse",
        `draw direction must be "forward" or "reverse".`);
      break;
    case "reveal":
      need(params.direction === "left" || params.direction === "right" ||
        params.direction === "up" || params.direction === "down",
        `reveal requires direction in {left,right,up,down}.`);
      break;
    case "path_motion":
      need(typeof params.d === "string" && params.d.length > 0,
        `path_motion requires params.d (path data).`);
      break;
    case "scale_in":
    case "scale_out":
      need(params.direction === undefined && params.d === undefined && params.rotate === undefined,
        `${a.effect} params must be limited to scale_from/distance_px.`);
      break;
    case "typewriter":
      need(Object.keys(params).length === 0, `typewriter takes no params in v1.`);
      break;
    default:
      // fade_*/slide_*: distance_px only
      need(params.scale_from === undefined && params.direction === undefined &&
        params.from === undefined && params.to === undefined && params.d === undefined &&
        params.rotate === undefined && params.decimals === undefined &&
        params.prefix === undefined && params.suffix === undefined,
        `${a.effect} params must be limited to distance_px.`);
  }
}
