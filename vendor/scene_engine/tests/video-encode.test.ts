import { describe, it, expect, afterAll, beforeAll } from "vitest";
import {
  mkdtempSync, existsSync, readFileSync, writeFileSync, readdirSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import {
  captureSceneFrames,
  encodeFrameSequence,
  ENCODE_PROFILE_ID,
  closeBrowserSession,
} from "../src/index.js";
import { mutate } from "./helpers.js";
import type { SceneSpec } from "../src/index.js";

afterAll(async () => {
  await closeBrowserSession();
}, 30000);

const FFMPEG = process.env.ASM_SCENE_FFMPEG ?? "";
const FFPROBE = process.env.ASM_SCENE_FFPROBE ?? "";
const hasTools = FFMPEG.length > 0 && FFPROBE.length > 0;

function smallSpec(): SceneSpec {
  return mutate((m) => {
    m.canvas = { width: 320, height: 240 };
    m.fps = 24;
    m.duration_sec = 0.5;
    m.animations = [
      { id: "a1", target: "t1", effect: "fade_in", start_sec: 0, duration_sec: 0.4 },
    ];
  });
}

let seqDir = "";
beforeAll(async () => {
  seqDir = join(mkdtempSync(join(tmpdir(), "asm-vid-seq-")), "seq");
  await captureSceneFrames(smallSpec(), seqDir);
}, 120000);

function readManifest(dir: string) {
  return JSON.parse(readFileSync(join(dir, "manifest.json"), "utf8")) as Record<string, unknown>;
}
function writeManifest(dir: string, m: unknown) {
  writeFileSync(join(dir, "manifest.json"), JSON.stringify(m));
}
function outPath(tag: string) {
  return join(mkdtempSync(join(tmpdir(), `asm-vid-out-${tag}-`)), "out.mp4");
}
const tools = () => ({ ffmpegPath: FFMPEG, ffprobePath: FFPROBE });

describe("phase-5 video encoding — validation layer (no ffmpeg needed)", () => {
  it("rejects missing tool paths (no PATH fallback)", async () => {
    await expect(
      encodeFrameSequence(seqDir, outPath("t"), { ffmpegPath: "", ffprobePath: "" }),
    ).rejects.toMatchObject({ code: "VIDEO_FFMPEG_UNAVAILABLE" });
    await expect(
      encodeFrameSequence(seqDir, outPath("t"), { ffmpegPath: "nope\\x.exe", ffprobePath: "" }),
    ).rejects.toMatchObject({ code: "VIDEO_FFMPEG_UNAVAILABLE" });
  });

  it("rejects malformed manifest: format/version/fps/count/traversal", async () => {
    if (!hasTools) return;
    const dir = join(mkdtempSync(join(tmpdir(), "asm-vid-bad-")), "seq");
    await captureSceneFrames(smallSpec(), dir);
    const cases: [string, (m: Record<string, unknown>) => void][] = [
      ["format", (m) => { m.format = "OTHER"; }],
      ["version", (m) => { m.version = 99; }],
      ["fps", (m) => { m.fps = 0; }],
      ["count", (m) => { m.total_frames = 9999; }],
      ["traversal", (m) => {
        (m.frames as { file: string }[])[0]!.file = "../escape.png";
      }],
    ];
    for (const [tag, tamper] of cases) {
      const m = readManifest(dir);
      tamper(m);
      writeManifest(dir, m);
      await expect(
        encodeFrameSequence(dir, outPath(`bad-${tag}`), tools()),
      ).rejects.toMatchObject({ name: "VideoError" });
    }
    writeManifest(dir, readManifest(seqDir)); // restore
  }, 120000);

  it("rejects corrupt frame (hash mismatch) before encode", async () => {
    if (!hasTools) return;
    const dir = join(mkdtempSync(join(tmpdir(), "asm-vid-hash-")), "seq");
    await captureSceneFrames(smallSpec(), dir);
    writeFileSync(join(dir, "frames", "frame-000003.png"), Buffer.from("tampered"));
    await expect(
      encodeFrameSequence(dir, outPath("hash"), tools()),
    ).rejects.toMatchObject({ code: "VIDEO_FRAME_HASH_MISMATCH" });
    expect(existsSync(outPath("hash"))).toBe(false);
  }, 120000);

  it("rejects non-contiguous sequence (deleted frame)", async () => {
    if (!hasTools) return;
    const dir = join(mkdtempSync(join(tmpdir(), "asm-vid-gap-")), "seq");
    await captureSceneFrames(smallSpec(), dir);
    const m = readManifest(dir);
    (m.frames as unknown[]).splice(4, 1); // drop index 4
    writeManifest(dir, m);
    await expect(
      encodeFrameSequence(dir, outPath("gap"), tools()),
    ).rejects.toMatchObject({ name: "VideoError" });
  }, 120000);
});

describe.runIf(hasTools)("phase-5 video encoding — real ffmpeg", () => {
  it("encodes a valid ASMFrameSequence to contract-correct MP4", async () => {
    const out = outPath("ok");
    const r = await encodeFrameSequence(seqDir, out, tools());
    expect(r.profile).toBe(ENCODE_PROFILE_ID);
    expect(r.codec).toBe("h264");
    expect(r.pixelFormat).toBe("yuv420p");
    expect(r.frameCount).toBe(12);
    expect(r.probe.videoStreams).toBe(1);
    expect(r.probe.audioStreams).toBe(0);
    expect(r.probe.width).toBe(320);
    expect(r.probe.height).toBe(240);
    expect(Math.abs(r.probe.durationSec - 0.5)).toBeLessThan(0.05);
    expect(r.videoSha256).toMatch(/^[0-9a-f]{64}$/);
    // deterministic video manifest, no abs paths / timestamps
    const vm = JSON.parse(readFileSync(r.videoManifestPath!, "utf8"));
    expect(vm.format).toBe("ASMEncodedVideo");
    expect(JSON.stringify(vm)).not.toMatch(/[A-Za-z]:[\\/]/);
  }, 120000);

  it("repeated encodes are byte-identical (asm-h264-v1)", async () => {
    const a = await encodeFrameSequence(seqDir, outPath("d1"), tools());
    const b = await encodeFrameSequence(seqDir, outPath("d2"), tools());
    expect(a.videoSha256).toBe(b.videoSha256);
  }, 120000);

  it("existing output fails closed; overwrite=true replaces", async () => {
    const out = outPath("ow");
    await encodeFrameSequence(seqDir, out, tools());
    await expect(
      encodeFrameSequence(seqDir, out, tools()),
    ).rejects.toMatchObject({ code: "VIDEO_OUTPUT_EXISTS" });
    await encodeFrameSequence(seqDir, out, { ...tools(), overwrite: true });
  }, 120000);

  it("timeout aborts encode and cleans tmp output", async () => {
    const out = outPath("to");
    await expect(
      encodeFrameSequence(seqDir, out, { ...tools(), timeoutMs: 150 }),
    ).rejects.toMatchObject({ code: "VIDEO_TIMEOUT" });
    expect(existsSync(out)).toBe(false);
    expect(
      readdirSync(join(out, "..")).filter((f) => f.includes(".__tmp__")),
    ).toHaveLength(0);
  }, 60000);

  it("rejects wrong binary fingerprint in strict mode", async () => {
    await expect(
      encodeFrameSequence(seqDir, outPath("fp"), {
        ...tools(), expectedFfmpegSha256: "0".repeat(64),
      }),
    ).rejects.toMatchObject({ code: "VIDEO_TOOL_VERSION_MISMATCH" });
  }, 30000);

  it("does not modify the source frame sequence", async () => {
    const before = readManifest(seqDir);
    const sidecarBefore = readFileSync(join(seqDir, "frames.sha256"), "utf8");
    await encodeFrameSequence(seqDir, outPath("src"), tools());
    expect(JSON.stringify(readManifest(seqDir))).toBe(JSON.stringify(before));
    expect(readFileSync(join(seqDir, "frames.sha256"), "utf8")).toBe(sidecarBefore);
  }, 120000);
});
