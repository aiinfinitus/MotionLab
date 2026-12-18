/**
 * Phase 6 — AnimatedScenePackage v1 exporter.
 * Contract owned by AnimatedSlidesMaker (directory package: manifest.json
 * + scenes/*.mp4). This suite exercises validation, determinism, byte
 * parity, atomic behavior and the inspector — dummy MP4 fixtures only.
 */

import { describe, it, expect, beforeAll, afterAll } from "vitest";
import {
  mkdtempSync, rmSync, writeFileSync, readFileSync, mkdirSync,
  utimesSync, copyFileSync, readdirSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createHash } from "node:crypto";

import {
  exportAnimatedScenePackage,
  inspectAnimatedScenePackage,
  PACKAGE_FORMAT,
  PACKAGE_VERSION,
  PACKAGE_MAX_SCENES,
  DEFAULT_PRODUCER,
} from "../src/scene-package/exporter.js";
import { PackageError } from "../src/scene-package/errors.js";

let root: string;
const mp4 = (seed: string) =>
  Buffer.concat([Buffer.from("\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom"),
    createHash("sha256").update(seed).digest()]);

const sha = (p: string) => createHash("sha256").update(readFileSync(p)).digest("hex");

function makeVideo(dir: string, name: string, seed: string): string {
  const p = join(dir, name);
  writeFileSync(p, mp4(seed));
  return p;
}

beforeAll(() => { root = mkdtempSync(join(tmpdir(), "asmpkg-")); });
afterAll(() => { rmSync(root, { recursive: true, force: true }); });

const code = (e: unknown) => (e as PackageError).code;

describe("export — happy path", () => {
  it("exports a single scene with strict manifest + canonical name", async () => {
    const v = makeVideo(root, "01-title-only.mp4", "a");
    const out = join(root, "pkg-1");
    const r = await exportAnimatedScenePackage(
      { scenes: [{ id: "s01", videoPath: v, title: "Abertura" }] }, out);

    expect(r.format).toBe(PACKAGE_FORMAT);
    expect(r.version).toBe(PACKAGE_VERSION);
    expect(r.sceneCount).toBe(1);
    expect(r.producer).toBe(DEFAULT_PRODUCER);
    expect(r.scenes[0]!.packageVideoPath).toBe("scenes/scene-001.mp4");

    const m = JSON.parse(readFileSync(join(out, "manifest.json"), "utf8"));
    expect(Object.keys(m).sort()).toEqual(["format", "producer", "scenes", "version"]);
    expect(m.format).toBe("AnimatedScenePackage");
    expect(m.version).toBe(1);
    expect(Object.keys(m.scenes[0]).sort()).toEqual(["id", "title", "video"]);
    expect(m.scenes[0]).toEqual({
      id: "s01", video: "scenes/scene-001.mp4", title: "Abertura" });

    // byte parity: packaged == source
    expect(sha(join(out, "scenes", "scene-001.mp4"))).toBe(sha(v));
  });

  it("preserves caller scene order across 4 scenes", async () => {
    const ids = ["d", "a", "c", "b"]; // intentionally unsorted
    const vids = ids.map((id, i) => makeVideo(root, `v${id}.mp4`, `v${i}`));
    const out = join(root, "pkg-4");
    const r = await exportAnimatedScenePackage(
      { scenes: ids.map((id, i) => ({ id, videoPath: vids[i]! })) }, out);
    expect(r.scenes.map((s) => s.id)).toEqual(ids);
    const m = JSON.parse(readFileSync(join(out, "manifest.json"), "utf8"));
    expect(m.scenes.map((s: { id: string }) => s.id)).toEqual(ids);
    expect(m.scenes.map((s: { video: string }) => s.video)).toEqual([
      "scenes/scene-001.mp4", "scenes/scene-002.mp4",
      "scenes/scene-003.mp4", "scenes/scene-004.mp4"]);
  });

  it("accepts unicode titles and omits absent ones", async () => {
    const v = makeVideo(root, "u.mp4", "u");
    const out = join(root, "pkg-u");
    await exportAnimatedScenePackage(
      { scenes: [
          { id: "uni", videoPath: v, title: "Coração e circulação 🫀" },
          { id: "none", videoPath: v },
        ] }, out);
    const m = JSON.parse(readFileSync(join(out, "manifest.json"), "utf8"));
    expect(m.scenes[0].title).toBe("Coração e circulação 🫀");
    expect(m.scenes[1]).not.toHaveProperty("title");
    // manifest is UTF-8 without BOM
    const raw = readFileSync(join(out, "manifest.json"));
    expect(raw[0]).not.toBe(0xef);
  });

  it("respects a custom producer within limits", async () => {
    const v = makeVideo(root, "p.mp4", "p");
    const r = await exportAnimatedScenePackage(
      { producer: "ASM Scene Engine 0.0.1", scenes: [{ id: "s", videoPath: v }] },
      join(root, "pkg-p"));
    expect(r.producer).toBe("ASM Scene Engine 0.0.1");
  });
});

describe("export — validation", () => {
  const v = () => makeVideo(root, `src-${Math.random().toString(16).slice(2)}.mp4`, "x");

  it("rejects empty scene list", async () => {
    await expect(exportAnimatedScenePackage({ scenes: [] }, join(root, "e0")))
      .rejects.toMatchObject({ code: "PACKAGE_SCENE_LIMIT" });
  });

  it("rejects >50 scenes", async () => {
    const video = v();
    const scenes = Array.from({ length: PACKAGE_MAX_SCENES + 1 }, (_, i) =>
      ({ id: `s${i}`, videoPath: video }));
    await expect(exportAnimatedScenePackage({ scenes }, join(root, "e51")))
      .rejects.toMatchObject({ code: "PACKAGE_SCENE_LIMIT" });
  });

  it("rejects duplicate scene ids", async () => {
    const video = v();
    await expect(exportAnimatedScenePackage(
      { scenes: [{ id: "dup", videoPath: video }, { id: "dup", videoPath: video }] },
      join(root, "e-dup"))).rejects.toMatchObject({ code: "PACKAGE_DUPLICATE_SCENE_ID" });
  });

  it.each(["", "  ", "a b", "a/b", "a\\b", "ç", "...", ".", "x".repeat(65)])(
    "rejects invalid id %j", async (id) => {
      await expect(exportAnimatedScenePackage(
        { scenes: [{ id, videoPath: v() }] }, join(root, "e-id")))
        .rejects.toMatchObject({ code: "PACKAGE_SCENE_ID_INVALID" });
    });

  it("rejects title >200 chars and producer >128 chars", async () => {
    const video = v();
    await expect(exportAnimatedScenePackage(
      { scenes: [{ id: "s", videoPath: video, title: "t".repeat(201) }] },
      join(root, "e-t"))).rejects.toMatchObject({ code: "PACKAGE_TITLE_INVALID" });
    await expect(exportAnimatedScenePackage(
      { producer: "p".repeat(129), scenes: [{ id: "s", videoPath: video }] },
      join(root, "e-pr"))).rejects.toMatchObject({ code: "PACKAGE_PRODUCER_INVALID" });
  });

  it("rejects missing and non-MP4 videos", async () => {
    await expect(exportAnimatedScenePackage(
      { scenes: [{ id: "s", videoPath: join(root, "nope.mp4") }] },
      join(root, "e-mv"))).rejects.toMatchObject({ code: "PACKAGE_VIDEO_MISSING" });
    const bad = join(root, "bad.mp4");
    writeFileSync(bad, Buffer.from("not a real mp4 at all"));
    await expect(exportAnimatedScenePackage(
      { scenes: [{ id: "s", videoPath: bad }] },
      join(root, "e-bad"))).rejects.toMatchObject({ code: "PACKAGE_VIDEO_INVALID" });
    const empty = join(root, "empty.mp4");
    writeFileSync(empty, Buffer.alloc(0));
    await expect(exportAnimatedScenePackage(
      { scenes: [{ id: "s", videoPath: empty }] },
      join(root, "e-empty"))).rejects.toMatchObject({ code: "PACKAGE_VIDEO_MISSING" });
  });

  it("fails closed on existing output unless overwrite", async () => {
    const video = v();
    const out = join(root, "pkg-exists");
    await exportAnimatedScenePackage({ scenes: [{ id: "s", videoPath: video }] }, out);
    await expect(exportAnimatedScenePackage(
      { scenes: [{ id: "s", videoPath: video }] }, out))
      .rejects.toMatchObject({ code: "PACKAGE_OUTPUT_EXISTS" });
    await exportAnimatedScenePackage(
      { scenes: [{ id: "s2", videoPath: video }] }, out, { overwrite: true });
    const m = JSON.parse(readFileSync(join(out, "manifest.json"), "utf8"));
    expect(m.scenes[0].id).toBe("s2");
  });

  it("cleans staging on failure", async () => {
    const video = v();
    const occupied = join(root, "pkg-blocked");
    mkdirSync(occupied);
    await expect(exportAnimatedScenePackage(
      { scenes: [{ id: "s", videoPath: video }] }, occupied))
      .rejects.toMatchObject({ code: "PACKAGE_OUTPUT_EXISTS" });
    // only the pre-existing dir remains — no *.package.__tmp__* left behind
    const leftovers = readdirSync(root).filter((n) => n.includes(".package.__tmp__"));
    expect(leftovers).toEqual([]);
  });
});

describe("determinism", () => {
  it("produces identical package digest across 3 exports", async () => {
    const video = makeVideo(root, "det.mp4", "det");
    const digests = await Promise.all([1, 2, 3].map(async (n) =>
      (await exportAnimatedScenePackage(
        { scenes: [{ id: "s", videoPath: video, title: "T" }] },
        join(root, `det-${n}`))).packageSha256));
    expect(digests[0]).toBe(digests[1]);
    expect(digests[1]).toBe(digests[2]);
  });

  it("is independent of source mtime, filename and directory", async () => {
    const a = makeVideo(root, "source-a.mp4", "same");
    const r1 = await exportAnimatedScenePackage(
      { scenes: [{ id: "s", videoPath: a }] }, join(root, "ind-1"));

    const dirB = join(root, "elsewhere");
    mkdirSync(dirB, { recursive: true });
    const b = join(dirB, "totally-different-name éî.mp4");
    copyFileSync(a, b);
    utimesSync(b, new Date("2001-01-01"), new Date("2001-01-01"));

    const r2 = await exportAnimatedScenePackage(
      { scenes: [{ id: "s", videoPath: b }] }, join(root, "ind-2"));
    expect(r2.packageSha256).toBe(r1.packageSha256);
    // identical bytes too
    expect(sha(join(root, "ind-2", "scenes", "scene-001.mp4")))
      .toBe(sha(join(root, "ind-1", "scenes", "scene-001.mp4")));
  });
});

describe("inspectAnimatedScenePackage", () => {
  it("inspects a valid package: entries, order, hashes", async () => {
    const vids = ["i1", "i2"].map((s) => makeVideo(root, `iv-${s}.mp4`, s));
    const out = join(root, "pkg-insp");
    await exportAnimatedScenePackage(
      { scenes: [
          { id: "b-scene", videoPath: vids[0]!, title: "T" },
          { id: "a-scene", videoPath: vids[1]! },
        ] }, out);
    const ins = inspectAnimatedScenePackage(out);
    expect(ins.format).toBe("AnimatedScenePackage");
    expect(ins.version).toBe(1);
    expect(ins.sceneCount).toBe(2);
    expect(ins.entries).toEqual([
      "manifest.json", "scenes/scene-001.mp4", "scenes/scene-002.mp4"]);
    expect(ins.scenes.map((s) => s.id)).toEqual(["b-scene", "a-scene"]);
    expect(ins.scenes[0]!.videoSha256).toBe(sha(vids[0]!));
    expect(ins.unexpectedEntries).toEqual([]);
  });

  it("reports unexpected extra files", async () => {
    const v = makeVideo(root, "ix.mp4", "ix");
    const out = join(root, "pkg-extra");
    await exportAnimatedScenePackage({ scenes: [{ id: "s", videoPath: v }] }, out);
    writeFileSync(join(out, "evil.exe"), "x");
    const ins = inspectAnimatedScenePackage(out);
    expect(ins.unexpectedEntries).toEqual(["evil.exe"]);
  });

  it("rejects unknown manifest/scene keys and unsafe video paths", async () => {
    const v = makeVideo(root, "iy.mp4", "iy");
    const out = join(root, "pkg-tamper");
    await exportAnimatedScenePackage({ scenes: [{ id: "s", videoPath: v }] }, out);
    const mp = join(out, "manifest.json");
    const orig = readFileSync(mp, "utf8");

    const tamper = (fn: (m: Record<string, unknown>) => void) => {
      const m = JSON.parse(orig) as Record<string, unknown>;
      fn(m);
      writeFileSync(mp, JSON.stringify(m));
    };

    tamper((m) => { m.engine = "x"; });
    expect(() => inspectAnimatedScenePackage(out))
      .toThrowError(/Unsupported manifest keys/);

    tamper((m) => { (m.scenes as object[])[0] = { id: "s", video: "scenes/scene-001.mp4", sha256: "x" }; });
    expect(() => inspectAnimatedScenePackage(out))
      .toThrowError(/Unsupported scene keys/);

    tamper((m) => { (m.scenes as { video: string }[])[0]!.video = "../escape.mp4"; });
    expect(() => inspectAnimatedScenePackage(out)).toThrowError(/unsafe video path/);

    tamper((m) => { (m.scenes as { video: string }[])[0]!.video = "scenes\\scene-001.mp4"; });
    expect(() => inspectAnimatedScenePackage(out)).toThrowError(/unsafe video path/);

    tamper((m) => { (m.scenes as { video: string }[])[0]!.video = "scenes/scene-999.mp4"; });
    try {
      inspectAnimatedScenePackage(out);
      expect.unreachable("should have thrown");
    } catch (e) {
      expect(code(e)).toBe("PACKAGE_VIDEO_MISSING");
    }
  });
});
