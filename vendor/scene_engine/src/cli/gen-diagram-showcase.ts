/**
 * Dev-only CLI: generate the Phase 7C semantic-diagram showcase specs.
 *
 *   npx tsx src/cli/gen-diagram-showcase.ts --out examples/visual/diagram
 *
 * Emits c01..c12 SceneSpec v1 JSON files — one per composition family —
 * built deterministically by src/visual/diagram builders. Re-run anytime;
 * output is byte-stable for the same builder code.
 */

import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";

import type { SceneSpec } from "../schema/types.js";
import { rect } from "../renderer/geometry.js";
import type { Rect } from "../renderer/geometry.js";
import type { ComposeCtx } from "../visual/diagram/compose.js";
import { composeScene } from "../visual/diagram/compose.js";
import {
  buildCycle, buildHierarchy, buildRadial, buildLayered, buildSystemMap,
  buildAnnotatedObject, buildCauseEffect, buildComparisonMap,
  buildContinuum, buildPathway, emitBracket, emitZone,
} from "../visual/diagram/compositions.js";

/** Staggered entrance: nodes fade up, connectors/flow draw in. */
function autoAnimate(ctx: ComposeCtx, opts: { title?: boolean } = {}): void {
  const children = new Set<string>();
  for (const e of ctx.elements) {
    if (e.type === "group") for (const c of e.children) children.add(c);
  }
  let step = 0;
  if (opts.title) {
    ctx.animations.push({
      id: "an_title", target: "title", effect: "fade_in",
      start_sec: 0, duration_sec: 0.6, easing: "ease_out",
    });
    step = 1;
  }
  for (const e of ctx.elements) {
    if (children.has(e.id)) continue;
    const t = 0.15 * step;
    if (e.type === "connector" || e.type === "arrow") {
      ctx.animations.push({
        id: `an_${e.id}`, target: e.id, effect: "draw",
        start_sec: 0.3 + t, duration_sec: 0.7, easing: "ease_in_out",
      });
      step += 1;
    } else if (e.type === "group" || e.type === "svg") {
      const neg = e.z_index !== undefined && e.z_index < 0;
      ctx.animations.push({
        id: `an_${e.id}`, target: e.id, effect: neg ? "fade_in" : "fade_up",
        start_sec: 0.2 + t, duration_sec: 0.6, easing: "ease_out",
        ...(neg ? {} : { params: { distance_px: 24 } }),
      });
      step += 1;
    } else if (e.type === "text") {
      ctx.animations.push({
        id: `an_${e.id}`, target: e.id, effect: "fade_in",
        start_sec: 0.35 + t, duration_sec: 0.5, easing: "ease_out",
      });
      step += 1;
    }
  }
}

const CANVAS = { width: 1920, height: 1080 };

interface Entry {
  file: string;
  sceneId: string;
  title: string;
  theme: string;
  duration: number;
  build: (ctx: ComposeCtx, region: Rect) => void;
}

const SHOWCASES: Entry[] = [
  {
    file: "c01-cycle-4", sceneId: "c01_cycle_4",
    title: "Iterative Research Cycle", theme: "educational_cartoon_white",
    duration: 6,
    build: (ctx, region) => {
      buildCycle({
        nodes: [
          { label: "Observe", icon: "eye" },
          { label: "Question", icon: "question" },
          { label: "Experiment", icon: "lightbulb" },
          { label: "Conclude", icon: "check" },
        ],
      }, region, ctx);
      autoAnimate(ctx, { title: true });
    },
  },
  {
    file: "c02-cycle-6", sceneId: "c02_cycle_6",
    title: "Six-Step Learning Loop", theme: "professional_light",
    duration: 7,
    build: (ctx, region) => {
      buildCycle({
        nodes: [
          { label: "Read", icon: "book" },
          { label: "Practice", icon: "star" },
          { label: "Test", icon: "question" },
          { label: "Review", icon: "search" },
          { label: "Reflect", icon: "brain" },
          { label: "Apply", icon: "check" },
        ],
        center: { label: "Mastery", icon: "target" },
        nodeKind: "rounded",
      }, region, ctx);
      autoAnimate(ctx, { title: true });
    },
  },
  {
    file: "c03-hierarchy", sceneId: "c03_hierarchy",
    title: "Classification Tree", theme: "educational_cartoon_white",
    duration: 7,
    build: (ctx, region) => {
      buildHierarchy({
        root: {
          label: "Living Things", icon: "leaf",
          children: [
            { label: "Plants", icon: "leaf", children: [
              { label: "Flowering" }, { label: "Conifers" },
            ] },
            { label: "Animals", icon: "network", children: [
              { label: "Vertebrates" }, { label: "Invertebrates" },
            ] },
          ],
        },
      }, region, ctx);
      autoAnimate(ctx, { title: true });
    },
  },
  {
    file: "c04-hierarchy-lr", sceneId: "c04_hierarchy_lr",
    title: "Org Structure", theme: "dark_tech",
    duration: 7,
    build: (ctx, region) => {
      buildHierarchy({
        orientation: "left_right",
        root: {
          label: "Team", icon: "people",
          children: [
            { label: "Design", children: [{ label: "Visual" }, { label: "UX" }] },
            { label: "Engineering", children: [{ label: "Core" }, { label: "Tools" }] },
            { label: "Ops", children: [{ label: "Infra" }] },
          ],
        },
      }, region, ctx);
      autoAnimate(ctx, { title: true });
    },
  },
  {
    file: "c05-layered", sceneId: "c05_layered",
    title: "Abstraction Layers", theme: "professional_light",
    duration: 6,
    build: (ctx, region) => {
      const body = rect(region.x, region.y, region.w - 220, region.h);
      const refs = buildLayered({
        layers: [
          { label: "Application", icon: "folder" },
          { label: "Service", icon: "gear" },
          { label: "Data", icon: "database" },
          { label: "Infrastructure", icon: "server" },
        ],
      }, body, ctx);
      const first = refs[0]!.box;
      const last = refs[refs.length - 1]!.box;
      emitBracket(ctx, "lay_br",
        rect(region.x + region.w - 170, first.y, 60, last.y + last.h - first.y),
        "right", { stroke: ctx.tokens.colors.mutedForeground });
      autoAnimate(ctx, { title: true });
    },
  },
  {
    file: "c06-radial", sceneId: "c06_radial",
    title: "Energy Sources", theme: "educational_cartoon_white",
    duration: 7,
    build: (ctx, region) => {
      buildRadial({
        hub: { label: "Energy", icon: "bolt" },
        satellites: [
          { label: "Solar", icon: "sun" },
          { label: "Wind", icon: "wave" },
          { label: "Water", icon: "droplet" },
          { label: "Heat", icon: "flame" },
          { label: "Biomass", icon: "leaf" },
          { label: "Storage", icon: "database" },
        ],
      }, region, ctx);
      autoAnimate(ctx, { title: true });
    },
  },
  {
    file: "c07-system", sceneId: "c07_system",
    title: "Feedback System", theme: "dark_tech",
    duration: 7,
    build: (ctx, region) => {
      buildSystemMap({
        stages: [
          { label: "Input", icon: "document" },
          { label: "Process", icon: "gear" },
          { label: "Output", icon: "chart" },
          { label: "Evaluate", icon: "search" },
        ],
        feedback: "corrective feedback",
      }, region, ctx);
      autoAnimate(ctx, { title: true });
    },
  },
  {
    file: "c08-annotated", sceneId: "c08_annotated",
    title: "Anatomy of a Cell", theme: "educational_cartoon_white",
    duration: 8,
    build: (ctx, region) => {
      buildAnnotatedObject({
        focal: "cell",
        internal: [
          { text: "nucleus", ax: 0.5, ay: 0.52 },
          { text: "cytoplasm", ax: 0.5, ay: 0.12 },
        ],
        callouts: [
          { text: "membrane controls passage", ax: 0.86, ay: 0.5 },
          { text: "stores genetic material", ax: 0.5, ay: 0.48 },
          { text: "energy production sites", ax: 0.2, ay: 0.7 },
          { text: "protein assembly", ax: 0.2, ay: 0.3 },
          { text: "rigid outer layer", ax: 0.5, ay: 0.02 },
        ],
      }, region, ctx);
      autoAnimate(ctx, { title: true });
    },
  },
  {
    file: "c09-cause-effect", sceneId: "c09_cause_effect",
    title: "Why Seasons Change", theme: "professional_light",
    duration: 7,
    build: (ctx, region) => {
      buildCauseEffect({
        causes: [
          { label: "Axial tilt", icon: "target" },
          { label: "Orbit", icon: "network" },
          { label: "Sunlight angle", icon: "sun" },
        ],
        event: { label: "Seasons", icon: "calendar" },
        effects: [
          { label: "Summer", icon: "sun" },
          { label: "Winter", icon: "snowflake" },
          { label: "Transitions", icon: "wave" },
        ],
      }, region, ctx);
      autoAnimate(ctx, { title: true });
    },
  },
  {
    file: "c10-comparison", sceneId: "c10_comparison",
    title: "Two Approaches", theme: "dark_tech",
    duration: 7,
    build: (ctx, region) => {
      buildComparisonMap({
        left: {
          label: "Method A", variant: "secondary",
          items: ["fast setup", "rigid", "low cost"],
        },
        right: {
          label: "Method B", variant: "primary",
          items: ["flexible", "scalable", "slower start"],
        },
        shared: { label: "Both", items: ["reliable", "tested"] },
      }, region, ctx);
      autoAnimate(ctx, { title: true });
    },
  },
  {
    file: "c11-continuum", sceneId: "c11_continuum",
    title: "Mastery Continuum", theme: "educational_cartoon_white",
    duration: 7,
    build: (ctx, region) => {
      buildContinuum({
        stops: [
          { label: "Novice", sub: "guided", variant: "neutral" },
          { label: "Beginner", sub: "rules", variant: "secondary" },
          { label: "Competent", sub: "patterns", variant: "accent" },
          { label: "Proficient", sub: "context", variant: "primary" },
          { label: "Expert", sub: "intuition", variant: "success" },
        ],
        minLabel: "first exposure",
        maxLabel: "fluent practice",
      }, region, ctx);
      autoAnimate(ctx, { title: true });
    },
  },
  {
    file: "c12-pathway", sceneId: "c12_pathway",
    title: "Decision Pathway", theme: "professional_light",
    duration: 8,
    build: (ctx, region) => {
      emitZone(ctx, "pw_zone",
        rect(region.x, region.y, region.w, Math.round(region.h * 0.62)));
      buildPathway({
        steps: [
          { label: "Start", icon: "home" },
          { label: "Gather", icon: "search" },
          { label: "Decide", icon: "question" },
          { label: "Act", icon: "bolt" },
          { label: "Done", icon: "check" },
        ],
        checkpoints: [2],
        branch: { at: 2, node: { label: "Re-plan", icon: "lightbulb" } },
        terminal: "marker",
      }, region, ctx);
      autoAnimate(ctx, { title: true });
    },
  },
];

const THEMES = ["educational_cartoon_white", "professional_light", "dark_tech"];
const CANVASES = [
  { width: 1280, height: 720 },
  { width: 1080, height: 1080 },
];

async function main(): Promise<number> {
  const args = process.argv.slice(2);
  const outIdx = args.indexOf("--out");
  const outDir = path.resolve(
    outIdx >= 0 && args[outIdx + 1] ? args[outIdx + 1]! : "examples/visual/diagram",
  );
  mkdirSync(outDir, { recursive: true });
  for (const s of SHOWCASES) {
    const spec: SceneSpec = composeScene({
      sceneId: s.sceneId,
      title: s.title,
      canvas: CANVAS,
      durationSec: s.duration,
      theme: s.theme,
      build: s.build,
      metadata: { tags: ["diagram", "phase-7c", s.file.split("-")[1] ?? ""] },
    });
    const file = path.join(outDir, `${s.file}.json`);
    writeFileSync(file, JSON.stringify(spec, null, 2) + "\n", "utf8");
    process.stdout.write(`${s.file}.json  ${spec.elements.length} elements, ${spec.animations.length} anims\n`);
  }

  // Matrix variants: a representative subset on every theme and on the
  // smaller canvases — proves theme tokens and canvas scaling hold.
  if (args.includes("--matrix")) {
    const mxDir = path.join(outDir, "matrix");
    mkdirSync(mxDir, { recursive: true });
    const subset = SHOWCASES.filter((s) =>
      ["c01-cycle-4", "c04-hierarchy-lr", "c08-annotated", "c10-comparison"].includes(s.file));
    for (const theme of THEMES) {
      for (const s of subset) {
        const spec = composeScene({
          sceneId: `${s.sceneId}_${theme}`,
          title: s.title,
          canvas: CANVAS,
          durationSec: s.duration,
          theme,
          build: s.build,
          metadata: { tags: ["diagram", "phase-7c", "matrix", theme] },
        });
        writeFileSync(
          path.join(mxDir, `mx-${s.file}-${theme}.json`),
          JSON.stringify(spec, null, 2) + "\n",
          "utf8",
        );
      }
    }
    for (const canvas of CANVASES) {
      for (const s of subset) {
        const spec = composeScene({
          sceneId: `${s.sceneId}_${canvas.width}x${canvas.height}`,
          title: s.title,
          canvas,
          durationSec: s.duration,
          theme: s.theme,
          build: s.build,
          metadata: { tags: ["diagram", "phase-7c", "matrix", `${canvas.width}x${canvas.height}`] },
        });
        writeFileSync(
          path.join(mxDir, `mx-${s.file}-${canvas.width}x${canvas.height}.json`),
          JSON.stringify(spec, null, 2) + "\n",
          "utf8",
        );
      }
    }
    process.stdout.write(`matrix: ${subset.length * (THEMES.length + CANVASES.length)} variants\n`);
  }
  return 0;
}

process.exitCode = await main();
