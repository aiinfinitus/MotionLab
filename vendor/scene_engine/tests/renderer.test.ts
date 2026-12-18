import { describe, it, expect } from "vitest";
import { mkdtemp, writeFile, rm, symlink } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { readFileSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";

import type { SceneSpec } from "../src/index.js";
import { parseAndValidateSceneSpec, LAYOUT_SLOTS } from "../src/index.js";
import { resolveTheme, PRIMARY_FONT_STACK } from "../src/renderer/theme-resolver.js";
import { resolveLayout } from "../src/renderer/layout-resolver.js";
import { renderStaticScene } from "../src/renderer/static-renderer.js";
import {
  resolveAssetPath,
  resolveAsset,
  listBuiltinIcons,
} from "../src/renderer/asset-resolver.js";
import { RenderError } from "../src/renderer/errors.js";
import { mutate } from "./helpers.js";

const examplesDir = fileURLToPath(new URL("../examples", import.meta.url));

function spec(): SceneSpec {
  const r = parseAndValidateSceneSpec(
    readFileSync(`${examplesDir}/01-title-only.json`, "utf8"),
  );
  if (!r.ok) throw new Error("example invalid");
  return r.value;
}

describe("theme resolution", () => {
  it("resolves the builtin theme", () => {
    const t = resolveTheme(spec());
    expect(t.name).toBe("educational_cartoon_white");
    expect(t.palette.ink).toBe("#111111");
  });

  it("fails closed on unknown theme", () => {
    const s = spec();
    s.theme = "nope_theme";
    // theme name format allows it through schema; resolver must reject
    try {
      resolveTheme(s);
      expect.unreachable();
    } catch (e) {
      expect((e as RenderError).code).toBe("RENDER_THEME_NOT_FOUND");
    }
  });

  it("applies whitelisted palette + font size_scale overrides", () => {
    const s = spec();
    s.theme_overrides = {
      palette: { accent1: "#00FF00" },
      fonts: { title: { size_scale: 2 } },
    };
    const t = resolveTheme(s);
    expect(t.palette.accent1).toBe("#00FF00");
    expect(t.fonts.title.size).toBe(144); // 72 * 2
  });

  it("exposes the canonical font stack decision", () => {
    expect(PRIMARY_FONT_STACK).toBe("'Segoe UI', Arial, sans-serif");
  });
});

describe("layout resolver", () => {
  it("resolves slot rects for all 11 presets", () => {
    const theme = resolveTheme(spec());
    for (const layout of Object.keys(LAYOUT_SLOTS)) {
      const s = spec();
      s.layout.type = layout as SceneSpec["layout"]["type"];
      // give every slot a shape so regions exist meaningfully
      const slots: Record<string, string[]> = {};
      const els: SceneSpec["elements"] = [];
      for (const sn of [
        ...LAYOUT_SLOTS[layout as keyof typeof LAYOUT_SLOTS].required,
      ]) {
        slots[sn] = [`e_${sn}`];
        els.push({
          id: `e_${sn}`,
          type: "shape",
          shape: "rect",
        });
      }
      s.layout.slots = slots;
      s.elements = els;
      const r = resolveLayout(s, theme);
      expect(r.placements.size).toBeGreaterThan(0);
      for (const [, p] of r.placements) {
        expect(p.x).toBeGreaterThanOrEqual(0);
        expect(p.y).toBeGreaterThanOrEqual(0);
      }
    }
  });

  it("inlines a label text inside the preceding shape in flow slots", () => {
    const r7 = parseAndValidateSceneSpec(
      readFileSync(`${examplesDir}/07-process.json`, "utf8"),
    );
    if (!r7.ok) throw new Error("invalid");
    const layout = resolveLayout(r7.value, resolveTheme(r7.value));
    expect(layout.placements.get("s1t")?.inside).toBe("s1");
    expect(layout.placements.get("s2t")?.inside).toBe("s2");
    expect(layout.placements.get("s3t")?.inside).toBe("s3");
  });

  it("gives connector-endpoint callouts their own box (diagram)", () => {
    const r8 = parseAndValidateSceneSpec(
      readFileSync(`${examplesDir}/08-educational-diagram.json`, "utf8"),
    );
    if (!r8.ok) throw new Error("invalid");
    const layout = resolveLayout(r8.value, resolveTheme(r8.value));
    const nl = layout.placements.get("nucleus_lbl");
    const ml = layout.placements.get("membrane_lbl");
    expect(nl?.inside).toBeUndefined();
    expect(ml?.inside).toBeUndefined();
    expect(nl?.y).toBeGreaterThan(ml?.y ?? 0); // nucleus label below, membrane above
  });
});

describe("renderStaticScene", () => {
  it("produces self-contained HTML with exact canvas", async () => {
    const r = await renderStaticScene(spec());
    expect(r.width).toBe(1920);
    expect(r.height).toBe(1080);
    expect(r.html).toContain('id="asm-scene-root"');
    expect(r.html).toContain("data-asm-element-id");
    expect(r.html).not.toContain("http://fonts");
    expect(r.html).not.toContain("https://");
  });

  it("fails closed on invalid spec", async () => {
    const bad = mutate((s) => {
      s.elements = [];
    });
    await expect(renderStaticScene(bad)).rejects.toMatchObject({
      code: "RENDER_VALIDATION_FAILED",
    });
  });

  it("hidden elements stay in the plan but marked hidden", async () => {
    const s = spec();
    s.elements[0]!.visibility = "hidden";
    const r = await renderStaticScene(s);
    const node = r.plan.nodes.find((n) => n.id === "t1");
    expect(node?.hidden).toBe(true);
  });
});

describe("asset resolution", () => {
  it("rejects escape from assetRoot", async () => {
    const dir = await mkdtemp(path.join(tmpdir(), "asm-assets-"));
    try {
      await expect(
        resolveAssetPath(dir, "..\\escape.png", "a1"),
      ).rejects.toMatchObject({ code: "RENDER_ASSET_UNSAFE" });
      await expect(
        resolveAssetPath(dir, "sub/../../escape.png", "a1"),
      ).rejects.toMatchObject({ code: "RENDER_ASSET_UNSAFE" });
    } finally {
      await rm(dir, { recursive: true, force: true });
    }
  });

  it("resolves a contained file to a data URI", async () => {
    const dir = await mkdtemp(path.join(tmpdir(), "asm-assets-"));
    try {
      await writeFile(path.join(dir, "px.png"), Buffer.from([1, 2, 3]));
      const a = await resolveAsset(
        {
          asset_id: "a1",
          type: "local_file",
          ref: "px.png",
          mime: "image/png",
        },
        dir,
        "error",
      );
      expect(a.dataUri).toBe("data:image/png;base64,AQID");
    } finally {
      await rm(dir, { recursive: true, force: true });
    }
  });

  it("missing asset: error by default, labeled placeholder on request", async () => {
    const s = mutate((m) => {
      m.layout = { type: "title_visual", slots: { title: ["t1"], visual: ["i1"] } };
      m.elements.push({
        id: "i1",
        type: "image",
        slot: "visual",
        asset_id: "missing",
        fit: "contain",
      });
      m.assets.push({
        asset_id: "missing",
        type: "local_file",
        ref: "images/nope.png",
        mime: "image/png",
      });
    });
    await expect(renderStaticScene(s)).rejects.toMatchObject({
      code: "RENDER_ASSET_NOT_FOUND",
    });
    const r = await renderStaticScene(s, { missingAssetMode: "placeholder" });
    const img = r.plan.nodes.find((n) => n.id === "i1");
    expect(img && img.kind === "image" ? img.placeholderLabel : undefined)
      .toBe("Missing asset: missing");
  });

  it("symlink escape is rejected when platform permits", async () => {
    const dir = await mkdtemp(path.join(tmpdir(), "asm-assets-"));
    const outside = await mkdtemp(path.join(tmpdir(), "asm-outside-"));
    try {
      await writeFile(path.join(outside, "secret.png"), "x");
      try {
        await symlink(
          path.join(outside, "secret.png"),
          path.join(dir, "link.png"),
        );
      } catch {
        return; // symlink creation requires privilege on Windows — skip
      }
      await expect(
        resolveAsset(
          {
            asset_id: "a1",
            type: "local_file",
            ref: "link.png",
            mime: "image/png",
          },
          dir,
          "error",
        ),
      ).rejects.toMatchObject({ code: "RENDER_ASSET_UNSAFE" });
    } finally {
      await rm(dir, { recursive: true, force: true });
      await rm(outside, { recursive: true, force: true });
    }
  });
});

describe("builtin icons", () => {
  it("exposes a deterministic builtin set", () => {
    expect(listBuiltinIcons().sort()).toEqual([
      "arrow", "arrow-down", "arrow-left", "arrow-right", "arrow-up",
      "bolt", "book", "brain", "calendar", "chart", "check", "circle",
      "clock", "cloud", "cross", "database", "document", "droplet",
      "eye", "flame", "folder", "gear", "heart", "home", "info", "key",
      "leaf", "lightbulb", "location", "lock", "minus", "molecule",
      "network", "people", "person", "plus", "question", "search",
      "server", "shield", "snowflake", "star", "sun", "target",
      "warning", "wave",
    ]);
  });
});

describe("plan determinism", () => {
  it("identical spec produces byte-identical HTML", async () => {
    const s = spec();
    const r1 = await renderStaticScene(s);
    const r2 = await renderStaticScene(s);
    expect(r1.html).toBe(r2.html);
  });

  it("all 8 examples produce plans with every element id present", async () => {
    for (const f of readdirSync(examplesDir).filter((x) => x.endsWith(".json"))) {
      const r = parseAndValidateSceneSpec(readFileSync(`${examplesDir}/${f}`));
      if (!r.ok) throw new Error(`${f} invalid`);
      const out = await renderStaticScene(r.value, {
        missingAssetMode: "placeholder",
      });
      for (const el of r.value.elements) {
        expect(
          out.plan.nodes.some((n) => n.id === el.id),
          `${f}:${el.id}`,
        ).toBe(true);
      }
    }
  });
});
