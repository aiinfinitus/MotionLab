import type { SceneSpec } from "../src/index.js";

/** Minimal valid SceneSpec — mutate copies for negative cases. */
export function baseSpec(): SceneSpec {
  return {
    schema_version: 1,
    scene_id: "scene_test",
    canvas: { width: 1920, height: 1080 },
    fps: 30,
    duration_sec: 5,
    theme: "educational_cartoon_white",
    background: { type: "solid", value: "#FFFFFF" },
    layout: { type: "title_center", slots: { title: ["t1"] } },
    elements: [
      { id: "t1", type: "text", role: "title", content: "Hello", align: "center" },
    ],
    animations: [
      { id: "a1", target: "t1", effect: "fade_in", start_sec: 0, duration_sec: 1 },
    ],
    assets: [],
    metadata: {},
  };
}

export function mutate(fn: (spec: SceneSpec) => void): SceneSpec {
  const spec = structuredClone(baseSpec());
  fn(spec);
  return spec;
}
