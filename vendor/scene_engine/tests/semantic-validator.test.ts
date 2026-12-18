import { describe, it, expect } from "vitest";
import { validateSceneSpec } from "../src/index.js";
import { mutate } from "./helpers.js";
import type { SceneSpec } from "../src/index.js";

function codes(s: SceneSpec): string[] {
  const r = validateSceneSpec(s);
  return r.ok ? [] : r.errors.map((e) => e.code);
}

describe("semantic: cross references", () => {
  it("rejects duplicate element ids", () => {
    expect(codes(mutate((s) => {
      s.layout.type = "split";
      s.layout.slots = { left: ["t1"], right: ["t1"] };
      s.elements.push({ id: "t1", type: "shape", shape: "rect" });
    }))).toContain("DUPLICATE_ELEMENT_ID");
  });

  it("rejects duplicate animation ids", () => {
    expect(codes(mutate((s) => {
      s.animations.push({ id: "a1", target: "t1", effect: "fade_out", start_sec: 1, duration_sec: 1 });
    }))).toContain("DUPLICATE_ANIMATION_ID");
  });

  it("rejects animation targeting unknown element", () => {
    expect(codes(mutate((s) => { s.animations[0]!.target = "ghost"; })))
      .toContain("UNKNOWN_ELEMENT_REF");
  });

  it("rejects image referencing unknown asset", () => {
    expect(codes(mutate((s) => {
      s.elements.push({ id: "i1", type: "image", asset_id: "ghost", fit: "contain" });
      s.layout.slots["title"]!.push("i1");
    }))).toContain("UNKNOWN_ASSET_REF");
  });

  it("rejects connector to unknown element and self-reference", () => {
    expect(codes(mutate((s) => {
      s.elements.push({
        id: "c1", type: "connector",
        from: { element: "t1", anchor: "right" },
        to: { element: "ghost", anchor: "left" },
      });
      s.layout.slots["title"]!.push("c1");
    }))).toContain("UNKNOWN_ELEMENT_REF");

    expect(codes(mutate((s) => {
      s.elements.push({
        id: "c1", type: "connector",
        from: { element: "c1", anchor: "right" },
        to: { element: "t1", anchor: "left" },
      });
      s.layout.slots["title"]!.push("c1");
    }))).toContain("CONNECTOR_SELF_REF");
  });
});

describe("semantic: groups", () => {
  const groupSpec = (children: string[][]): SceneSpec =>
    mutate((s) => {
      s.elements = children.map((ch, i) => ({
        id: `g${i}`, type: "group" as const, children: ch,
      }));
      s.layout.slots = { title: ["g0"] };
    });

  it("rejects group cycles", () => {
    expect(codes(groupSpec([["g1"], ["g0"]]))).toContain("GROUP_CYCLE");
    expect(codes(groupSpec([["g0"]]))).toContain("GROUP_CYCLE");
  });

  it("rejects depth > 4", () => {
    // g0→g1→g2→g3→g4→t1 is depth 5 at g0
    expect(codes(mutate((s) => {
      s.elements = [
        { id: "g0", type: "group", children: ["g1"] },
        { id: "g1", type: "group", children: ["g2"] },
        { id: "g2", type: "group", children: ["g3"] },
        { id: "g3", type: "group", children: ["g4"] },
        { id: "g4", type: "group", children: ["t1"] },
        { id: "t1", type: "text", role: "title", content: "x" },
      ];
      s.layout.slots = { title: ["g0"] };
    }))).toContain("GROUP_DEPTH_EXCEEDED");
  });

  it("accepts depth 4", () => {
    expect(codes(mutate((s) => {
      s.elements = [
        { id: "g0", type: "group", children: ["g1"] },
        { id: "g1", type: "group", children: ["g2"] },
        { id: "g2", type: "group", children: ["t1"] },
        { id: "t1", type: "text", role: "title", content: "x" },
      ];
      s.layout.slots = { title: ["g0"] };
    }))).toEqual([]);
  });

  it("rejects duplicate child and unknown child", () => {
    expect(codes(mutate((s) => {
      s.elements = [
        { id: "g0", type: "group", children: ["t1", "t1"] },
        { id: "t1", type: "text", role: "title", content: "x" },
      ];
      s.layout.slots = { title: ["g0"] };
    }))).toContain("GROUP_DUPLICATE_CHILD");
    expect(codes(mutate((s) => {
      s.elements = [
        { id: "g0", type: "group", children: ["ghost"] },
        { id: "t1", type: "text", role: "title", content: "x" },
      ];
      s.layout.slots = { title: ["g0", "t1"] };
    }))).toContain("UNKNOWN_ELEMENT_REF");
  });
});

describe("semantic: slots", () => {
  it("rejects unknown slot name for layout", () => {
    expect(codes(mutate((s) => {
      s.layout.slots = { title: ["t1"], bogus: ["t1"] };
    }))).toContain("UNKNOWN_SLOT_NAME");
  });

  it("rejects missing required slot", () => {
    expect(codes(mutate((s) => {
      s.layout.type = "split";
      s.layout.slots = { left: ["t1"] };
    }))).toContain("MISSING_REQUIRED_SLOT");
  });

  it("rejects orphan element", () => {
    expect(codes(mutate((s) => {
      s.elements.push({ id: "orphan", type: "shape", shape: "rect" });
    }))).toContain("SLOT_MEMBERSHIP");
  });

  it("rejects element in two slots", () => {
    expect(codes(mutate((s) => {
      s.layout.type = "split";
      s.layout.slots = { left: ["t1"], right: ["t1"] };
    }))).toContain("SLOT_MEMBERSHIP");
  });

  it("rejects element.slot mismatching layout assignment", () => {
    expect(codes(mutate((s) => {
      s.elements[0]!.slot = "wrong";
    }))).toContain("SLOT_MEMBERSHIP");
  });
});

describe("semantic: timing", () => {
  it("rejects animation ending beyond scene duration", () => {
    expect(codes(mutate((s) => {
      s.animations[0]!.start_sec = 4.5;
      s.animations[0]!.duration_sec = 1;
    }))).toContain("TIMING_OUT_OF_BOUNDS");
  });

  it("accepts boundary within tolerance", () => {
    expect(codes(mutate((s) => {
      s.animations[0]!.start_sec = 4.9999999999;
      s.animations[0]!.duration_sec = 0.0000000001;
    }))).toEqual([]);
  });
});

describe("semantic: asset safety", () => {
  const assetSpec = (ref: string, type = "local_file" as const): SceneSpec =>
    mutate((s) => {
      s.assets.push({ asset_id: "a1", type, ref, mime: "image/png" });
      s.elements.push({ id: "i1", type: "image", asset_id: "a1", fit: "cover" });
      s.layout.slots["title"]!.push("i1");
    });

  it("rejects remote URLs, absolute paths, traversal", () => {
    for (const ref of [
      "https://evil.example/x.png",
      "http://x/y.png",
      "file:///c:/x.png",
      "C:\\Windows\\x.png",
      "/etc/passwd",
      "\\\\server\\share\\x.png",
      "../escape.png",
      "a\\..\\b.png",
      "~/secret.png",
    ]) {
      expect(codes(assetSpec(ref)), `ref=${ref}`).toContain("PATH_UNSAFE");
    }
  });

  it("accepts safe relative refs and builtin_icon ids", () => {
    expect(codes(assetSpec("images/icon.png"))).toEqual([]);
    expect(codes(assetSpec("sub/dir/pic.webp"))).toEqual([]);
    const s = mutate((sp) => {
      sp.assets.push({ asset_id: "ic1", type: "builtin_icon", ref: "heart-outline", mime: "image/svg+xml" });
      sp.elements.push({ id: "ic", type: "icon", asset_id: "ic1" });
      sp.layout.slots["title"]!.push("ic");
    });
    expect(codes(s)).toEqual([]);
  });

  it("rejects builtin_icon with path-like ref and wrong mime", () => {
    const s = mutate((sp) => {
      sp.assets.push({ asset_id: "ic1", type: "builtin_icon", ref: "../bad", mime: "image/png" });
      sp.elements.push({ id: "ic", type: "icon", asset_id: "ic1" });
      sp.layout.slots["title"]!.push("ic");
    });
    expect(codes(s)).toEqual(expect.arrayContaining(["PATH_UNSAFE", "ASSET_TYPE_MISMATCH"]));
  });

  it("0B1: rejects control chars and trailing dot/space segments", () => {
    for (const ref of [
      "foo\nbar.png", "foo\tbar.png", "foo\u0000bar.png", "images/\rtest.png",
      "foo\x7f.png",
      "foo.png.", "foo.png ", "dir./foo.png", "dir /foo.png", "dir/foo. ",
    ]) {
      expect(codes(assetSpec(ref)), `ref=${JSON.stringify(ref)}`)
        .toContain("PATH_UNSAFE");
    }
  });

  it("0B1: accepts internal spaces", () => {
    expect(codes(assetSpec("my image.png"))).toEqual([]);
    expect(codes(assetSpec("folder/my image.png"))).toEqual([]);
  });
});

describe("semantic: effect params", () => {
  it("rejects count_up without from/to", () => {
    expect(codes(mutate((s) => {
      s.animations[0]!.effect = "count_up";
      s.animations[0]!.params = {};
    }))).toContain("EFFECT_PARAMS");
  });

  it("rejects reveal without direction and typewriter with params", () => {
    expect(codes(mutate((s) => {
      s.animations[0]!.effect = "reveal";
      s.animations[0]!.params = {};
    }))).toContain("EFFECT_PARAMS");
    expect(codes(mutate((s) => {
      s.animations[0]!.effect = "typewriter";
      s.animations[0]!.params = { distance_px: 5 };
    }))).toContain("EFFECT_PARAMS");
  });

  it("rejects path_motion without d", () => {
    expect(codes(mutate((s) => {
      s.animations[0]!.effect = "path_motion";
      s.animations[0]!.params = {};
    }))).toContain("EFFECT_PARAMS");
  });
});

describe("semantic: charts", () => {
  it("rejects series/labels length mismatch on bar", () => {
    expect(codes(mutate((s) => {
      s.elements.push({
        id: "ch", type: "chart", chart: "bar",
        labels: ["a", "b"],
        series: [{ name: "s", values: [1, 2, 3] }],
      });
      s.layout.slots["title"]!.push("ch");
    }))).toContain("CHART_DATA_MISMATCH");
  });
});

describe("0B1: theme_overrides whitelist", () => {
  it("accepts known palette keys and font size_scale", () => {
    expect(codes(mutate((s) => {
      s.theme_overrides = {
        palette: { accent1: "#FF0000", ink: "#222222AA" },
        fonts: { title: { size_scale: 1.2 } },
      };
    }))).toEqual([]);
  });

  it("rejects unknown palette key", () => {
    expect(codes(mutate((s) => {
      s.theme_overrides = { palette: { bogus: "#123456" } as never };
    }))).toContain("SCHEMA_INVALID");
  });

  it("rejects unknown font role and family injection", () => {
    expect(codes(mutate((s) => {
      s.theme_overrides = { fonts: { bogus: { size_scale: 1 } } as never };
    }))).toContain("SCHEMA_INVALID");
    expect(codes(mutate((s) => {
      s.theme_overrides = { fonts: { title: { size_scale: 1, family: "evil" } } as never };
    }))).toContain("SCHEMA_INVALID");
  });

  it("rejects spacing/radius/shadow/unknown top-level override", () => {
    for (const k of ["spacing", "radius", "shadow", "bogus"]) {
      expect(codes(mutate((s) => {
        (s.theme_overrides as Record<string, unknown>) = { [k]: 1 };
      }))).toContain("SCHEMA_INVALID");
    }
  });

  it("rejects CSS-like palette values", () => {
    expect(codes(mutate((s) => {
      s.theme_overrides = { palette: { ink: "rgb(1,2,3)" } };
    }))).toContain("SCHEMA_INVALID");
  });

  it("rejects out-of-range size_scale", () => {
    expect(codes(mutate((s) => {
      s.theme_overrides = { fonts: { body: { size_scale: 9 } } };
    }))).toContain("SCHEMA_INVALID");
  });
});

describe("0B1: progress bounds", () => {
  const progressSpec = (v: number): SceneSpec =>
    mutate((s) => {
      s.elements = [{
        id: "p", type: "chart", chart: "progress",
        labels: [], series: [{ name: "p", values: [v] }],
      }];
      s.layout.slots = { title: ["p"] };
      s.animations = [];
    });

  it("accepts 0, 0.25, 0.5, 1", () => {
    for (const v of [0, 0.25, 0.5, 1]) {
      expect(codes(progressSpec(v)), `v=${v}`).toEqual([]);
    }
  });

  it("rejects -0.0001, -1, 1.0001, 2", () => {
    for (const v of [-0.0001, -1, 1.0001, 2]) {
      expect(codes(progressSpec(v)), `v=${v}`).toContain("CHART_VALUE_OUT_OF_RANGE");
    }
  });

  it("rejects NaN/Infinity progress", () => {
    for (const v of [NaN, Infinity]) {
      expect(codes(progressSpec(v)).length, `v=${v}`).toBeGreaterThan(0);
    }
  });

  it("big_number stays unrestricted (finite)", () => {
    for (const v of [-100, 0, 42, 1234567.89]) {
      const s = mutate((sp) => {
        sp.elements = [{
          id: "b", type: "chart", chart: "big_number",
          labels: [], series: [{ name: "n", values: [v] }],
        }];
        sp.layout.slots = { title: ["b"] };
        sp.animations = [];
      });
      expect(codes(s), `v=${v}`).toEqual([]);
    }
  });

  it("bar/line/donut keep unrestricted values", () => {
    for (const kind of ["bar", "line", "donut"] as const) {
      const s = mutate((sp) => {
        sp.elements = [{
          id: "c", type: "chart", chart: kind,
          labels: ["a", "b"], series: [{ name: "s", values: [-50, 9999] }],
        }];
        sp.layout.slots = { title: ["c"] };
        sp.animations = [];
      });
      expect(codes(s), `kind=${kind}`).toEqual([]);
    }
  });
});
