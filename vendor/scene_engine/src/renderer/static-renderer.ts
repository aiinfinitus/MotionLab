/**
 * Public static renderer entry point.
 *
 * Pipeline: validate → resolve theme → resolve layout → resolve assets →
 * build plan → emit self-contained HTML (plan JSON + page runtime).
 * Animations are NOT executed — the static render is the final resting
 * composition of all visible elements.
 */

import { validateSceneSpec } from "../schema/validator.js";
import { PAGE_RUNTIME_JS } from "../browser/page-runtime.js";
import { resolveTheme } from "./theme-resolver.js";
import { resolveLayout, type ResolvedLayout } from "./layout-resolver.js";
import { compileTimeline } from "../anim/compiler.js";
import type { CompiledTimeline } from "../anim/compiler.js";
import { buildRenderPlan, type RenderPlan } from "./plan-builder.js";
import {
  resolveAsset,
  type MissingAssetMode,
  type ResolvedAsset,
} from "./asset-resolver.js";
import { RenderError } from "./errors.js";

export interface StaticRenderOptions {
  /** Directory that local/generated asset refs resolve under. */
  assetRoot?: string;
  /** "error" (default) fails on missing assets; "placeholder" renders a
   *  deterministic labeled box — development preview only. */
  missingAssetMode?: MissingAssetMode;
}

export interface StaticSceneRender {
  sceneId: string;
  width: number;
  height: number;
  /** Self-contained HTML document (plan + runtime, no external refs). */
  html: string;
  plan: RenderPlan;
  /** Phase 2 resolved geometry + diagnostics (Pass 1). */
  layout: ResolvedLayout;
  /** Phase 3 compiled deterministic timeline. */
  timeline: CompiledTimeline;
  /** Canonical JSON dump of resolved geometry — deterministic across runs. */
  canonicalLayoutJson: string;
}

export async function renderStaticScene(
  input: unknown,
  options: StaticRenderOptions = {},
): Promise<StaticSceneRender> {
  const result = validateSceneSpec(input);
  if (!result.ok) {
    const first = result.errors[0];
    throw new RenderError(
      "RENDER_VALIDATION_FAILED",
      first?.path ?? "$",
      `SceneSpec validation failed: ${first?.code ?? "UNKNOWN"} at ${first?.path ?? "$"}.`,
    );
  }
  const spec = result.value;
  const theme = resolveTheme(spec);
  const layout = resolveLayout(spec, theme);
  const timeline = compileTimeline(spec);

  const missing = options.missingAssetMode ?? "error";
  const assets = new Map<string, ResolvedAsset>();
  for (const a of spec.assets) {
    assets.set(a.asset_id, await resolveAsset(a, options.assetRoot, missing));
  }

  const plan = buildRenderPlan({ spec, theme, layout, assets, timeline });
  const html = emitHtml(plan);
  return {
    sceneId: spec.scene_id,
    width: spec.canvas.width,
    height: spec.canvas.height,
    html,
    plan,
    layout,
    timeline,
    canonicalLayoutJson: canonicalizeLayout(layout),
  };
}

/**
 * Canonical resolved-layout dump: sorted keys, rounded geometry, stable
 * element order — byte-identical for identical inputs (determinism test).
 */
export function canonicalizeLayout(layout: ResolvedLayout): string {
  const round = (n: number) => Math.round(n * 100) / 100;
  const dump = {
    slots: [...layout.slotRects.entries()]
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([name, r]) => ({
        slot: name,
        x: round(r.x), y: round(r.y), w: round(r.w), h: round(r.h),
      })),
    elements: layout.elements.map((e) => ({
      id: e.id,
      kind: e.kind,
      ...(e.slot !== undefined ? { slot: e.slot } : {}),
      ...(e.box
        ? {
            x: round(e.box.x), y: round(e.box.y),
            w: round(e.box.w), h: round(e.box.h),
          }
        : {}),
      ...(e.inside !== undefined ? { inside: e.inside } : {}),
      zIndex: e.zIndex,
      priority: e.priority,
      hidden: e.hidden,
    })),
    decorations: layout.decorations.map((d) => ({
      kind: d.kind,
      slot: d.slot,
      x: round(d.box.x), y: round(d.box.y),
      w: round(d.box.w), h: round(d.box.h),
    })),
    diagnostics: layout.diagnostics.map((d) => ({
      code: d.code,
      ...(d.elementId !== undefined ? { elementId: d.elementId } : {}),
      ...(d.slot !== undefined ? { slot: d.slot } : {}),
    })),
  };
  return JSON.stringify(dump, null, 2) + "\n";
}

/** Self-contained HTML. Plan JSON is `<`-escaped to be script-tag safe. */
function emitHtml(plan: RenderPlan): string {
  const json = JSON.stringify(plan).replace(/</g, "\\u003c");
  return [
    "<!doctype html>",
    '<html lang="en"><head><meta charset="utf-8">',
    '<meta name="viewport" content="width=device-width,initial-scale=1">',
    "<style>",
    "html,body{margin:0;padding:0;overflow:hidden}",
    "#asm-scene-root{position:relative}",
    "</style></head><body>",
    '<div id="asm-scene-root"></div>',
    `<script id="asm-plan" type="application/json">${json}</script>`,
    `<script type="module">${PAGE_RUNTIME_JS}</script>`,
    "</body></html>",
  ].join("\n");
}
