/**
 * Phase 6 — AnimatedScenePackage v1 exporter.
 *
 * The package contract is owned by AnimatedSlidesMaker
 * (slide_import/scene_package.py) — this module only *produces* it:
 *
 *   <package-dir>/
 *     manifest.json              strict keys: format/version/producer/scenes
 *     scenes/scene-001.mp4 ...   canonical names, manifest order preserved
 *
 * Directory-based contract — ZIP is explicitly unsupported by the v1
 * importer, so no archive machinery exists here.
 *
 * Boundary: never renders, never encodes, never calls FFmpeg/ffprobe
 * for writing, never touches SceneSpec/timeline/frames. Input is
 * already-encoded MP4 bytes, copied byte-identically (SHA-256 proven).
 *
 * Determinism: fixed manifest serialization (key order, 2-space JSON,
 * LF, no BOM, no timestamps) + canonical scene names + byte-identical
 * copies → same inputs produce an identical package digest.
 */

import { createHash, randomUUID } from "node:crypto";
import {
  existsSync, mkdirSync, readFileSync, renameSync, rmSync,
  statSync, writeFileSync, readdirSync,
} from "node:fs";
import { basename, join, resolve, sep } from "node:path";

import { PackageError } from "./errors.js";
import { probeVideo, type VideoProbe } from "../video/probe.js";

// ── contract constants (mirrors AnimatedSlidesMaker importer v1) ──
export const PACKAGE_FORMAT = "AnimatedScenePackage";
export const PACKAGE_VERSION = 1;
export const PACKAGE_MANIFEST_NAME = "manifest.json";
export const PACKAGE_SCENES_DIR = "scenes";
export const PACKAGE_MAX_SCENES = 50;
export const PACKAGE_MAX_PRODUCER_LEN = 128;
export const PACKAGE_MAX_SCENE_ID_LEN = 64;
export const PACKAGE_MAX_TITLE_LEN = 200;
export const PACKAGE_VIDEO_EXT = ".mp4";
export const PACKAGE_TMP_SUFFIX = ".package.__tmp__";

const SCENE_ID_RE = /^[A-Za-z0-9_.-]+$/;

export interface ExportSceneInput {
  id: string;
  /** Absolute/relative path to an already-encoded MP4 — bytes copied verbatim. */
  videoPath: string;
  title?: string;
}

export interface ExportPackageInput {
  /** Defaults to a deterministic engine identity string. */
  producer?: string;
  scenes: ExportSceneInput[];
}

export interface ExportPackageOptions {
  overwrite?: boolean;
  /** Optional — when provided, each source MP4 is fully probed before
   *  packaging (stream/codec/dims/duration/audio). Without it a basic
   *  ISO-BMFF container sanity check still runs. */
  ffprobePath?: string;
}

export interface PackagedScene {
  id: string;
  title?: string;
  /** Canonical package-relative POSIX path, e.g. "scenes/scene-001.mp4". */
  packageVideoPath: string;
  videoSha256: string;
  bytes: number;
  probe?: VideoProbe;
}

export interface PackageExportResult {
  outputPath: string;
  packageSha256: string;
  format: typeof PACKAGE_FORMAT;
  version: typeof PACKAGE_VERSION;
  sceneCount: number;
  producer: string;
  scenes: PackagedScene[];
}

export interface PackageInspection {
  format: string;
  version: number;
  producer?: string;
  sceneCount: number;
  entries: string[]; // canonical POSIX relative paths present
  scenes: {
    id: string;
    video: string;
    title?: string;
    videoSha256: string;
    bytes: number;
  }[];
  unexpectedEntries: string[];
}

export const DEFAULT_PRODUCER = "ASM Scene Engine";

function sha256Buf(b: Buffer) {
  return createHash("sha256").update(b).digest("hex");
}

/** Minimal ISO-BMFF sanity: first box must be `ftyp`. */
function isIsoBmff(head: Buffer): boolean {
  return head.length >= 12 && head.subarray(4, 8).toString("ascii") === "ftyp";
}

function canonicalVideoName(index: number): string {
  return `scene-${String(index + 1).padStart(3, "0")}.mp4`;
}

function sceneVideoRel(index: number): string {
  return `${PACKAGE_SCENES_DIR}/${canonicalVideoName(index)}`;
}

// ── input validation (mirrors importer semantics, fail before writing) ──

function validateSceneId(raw: string, index: number): string {
  const id = raw.trim();
  if (
    !id || id.length > PACKAGE_MAX_SCENE_ID_LEN ||
    !SCENE_ID_RE.test(id) || !id.replace(/\./g, "").length
  ) {
    throw new PackageError(
      "PACKAGE_SCENE_ID_INVALID", `scene ${index + 1}`,
      `Scene ${index + 1}: invalid id ${JSON.stringify(raw)} ` +
      `(1–${PACKAGE_MAX_SCENE_ID_LEN} chars, [A-Za-z0-9_.-]).`);
  }
  return id;
}

function validateTitle(raw: string | undefined, index: number): string | undefined {
  if (raw === undefined) return undefined;
  const t = raw.trim();
  if (!t) return undefined;
  if (t.length > PACKAGE_MAX_TITLE_LEN) {
    throw new PackageError(
      "PACKAGE_TITLE_INVALID", `scene ${index + 1}`,
      `Scene ${index + 1}: title exceeds ${PACKAGE_MAX_TITLE_LEN} characters.`);
  }
  return t;
}

function validateProducer(raw: string | undefined): string {
  const p = (raw ?? DEFAULT_PRODUCER).trim();
  if (!p || p.length > PACKAGE_MAX_PRODUCER_LEN) {
    throw new PackageError(
      "PACKAGE_PRODUCER_INVALID", "producer",
      `producer must be 1–${PACKAGE_MAX_PRODUCER_LEN} characters.`);
  }
  return p;
}

export async function exportAnimatedScenePackage(
  input: ExportPackageInput,
  outputDir: string,
  options: ExportPackageOptions = {},
): Promise<PackageExportResult> {
  const out = resolve(outputDir);
  if (!Array.isArray(input.scenes) || input.scenes.length === 0) {
    throw new PackageError(
      "PACKAGE_SCENE_LIMIT", "scenes", "Package must contain at least one scene.");
  }
  if (input.scenes.length > PACKAGE_MAX_SCENES) {
    throw new PackageError(
      "PACKAGE_SCENE_LIMIT", "scenes",
      `Maximum ${PACKAGE_MAX_SCENES} scenes exceeded (${input.scenes.length}).`);
  }

  const producer = validateProducer(input.producer);
  const seenIds = new Set<string>();
  const scenes: PackagedScene[] = [];

  // ── validate + read all sources before touching output ──
  for (const [i, s] of input.scenes.entries()) {
    const id = validateSceneId(s.id, i);
    if (seenIds.has(id)) {
      throw new PackageError(
        "PACKAGE_DUPLICATE_SCENE_ID", id, `Duplicate scene id: ${id}.`);
    }
    seenIds.add(id);
    const title = validateTitle(s.title, i);

    if (!s.videoPath || !existsSync(s.videoPath) || !statSync(s.videoPath).isFile()) {
      throw new PackageError(
        "PACKAGE_VIDEO_MISSING", id, `Scene "${id}": video file not found.`);
    }
    const bytes = readFileSync(s.videoPath);
    if (bytes.length === 0) {
      throw new PackageError(
        "PACKAGE_VIDEO_MISSING", id, `Scene "${id}": video file is empty.`);
    }
    if (!isIsoBmff(bytes.subarray(0, 12))) {
      throw new PackageError(
        "PACKAGE_VIDEO_INVALID", id,
        `Scene "${id}": not a readable MP4 (missing ftyp box).`);
    }

    let probe: VideoProbe | undefined;
    if (options.ffprobePath) {
      probe = await probeVideo(options.ffprobePath, s.videoPath, {});
      if (probe.videoStreams < 1 || probe.width <= 0 || probe.height <= 0 || probe.durationSec <= 0) {
        throw new PackageError(
          "PACKAGE_VIDEO_INVALID", id,
          `Scene "${id}": no usable video stream.`);
      }
    }
    scenes.push({
      id,
      ...(title ? { title } : {}),
      packageVideoPath: sceneVideoRel(i),
      videoSha256: sha256Buf(bytes),
      bytes: bytes.length,
      ...(probe ? { probe } : {}),
    });
    // keep source bytes for the copy step
    (scenes[scenes.length - 1] as { _src?: Buffer })._src = bytes;
  }

  if (existsSync(out) && !options.overwrite) {
    throw new PackageError(
      "PACKAGE_OUTPUT_EXISTS", basename(out),
      `Output package directory already exists (pass overwrite): ${basename(out)}`);
  }

  // ── manifest: strict importer keys only, deterministic serialization ──
  const manifestObj = {
    format: PACKAGE_FORMAT,
    version: PACKAGE_VERSION,
    producer,
    scenes: scenes.map((s) => ({
      id: s.id,
      video: s.packageVideoPath,
      ...(s.title ? { title: s.title } : {}),
    })),
  };
  const manifestBytes = Buffer.from(
    JSON.stringify(manifestObj, null, 2) + "\n", "utf8");

  // ── staging → self-check → promote ──
  const tmp = `${out}${PACKAGE_TMP_SUFFIX}${randomUUID().slice(0, 8)}`;
  try {
    mkdirSync(join(tmp, PACKAGE_SCENES_DIR), { recursive: true });
    writeFileSync(join(tmp, PACKAGE_MANIFEST_NAME), manifestBytes);
    for (const s of scenes) {
      writeFileSync(join(tmp, s.packageVideoPath), (s as { _src?: Buffer })._src!);
      delete (s as { _src?: Buffer })._src;
    }

    // self-check: repackaged bytes must equal source bytes
    for (const s of scenes) {
      const back = readFileSync(join(tmp, s.packageVideoPath));
      if (sha256Buf(back) !== s.videoSha256) {
        throw new PackageError(
          "PACKAGE_SELF_CHECK_FAILED", s.id,
          `Scene "${s.id}": packaged bytes differ from source.`);
      }
    }

    if (existsSync(out)) rmSync(out, { recursive: true, force: true });
    renameSync(tmp, out);
  } catch (e) {
    rmSync(tmp, { recursive: true, force: true });
    throw e;
  }

  // deterministic package digest: manifest bytes + ordered name/hash pairs
  const h = createHash("sha256").update(manifestBytes);
  for (const s of scenes) h.update(s.packageVideoPath).update(s.videoSha256);
  const packageSha256 = h.digest("hex");

  return {
    outputPath: out,
    packageSha256,
    format: PACKAGE_FORMAT,
    version: PACKAGE_VERSION,
    sceneCount: scenes.length,
    producer,
    scenes,
  };
}

/**
 * Read-only inspector: validates manifest strictness, enumerates
 * entries, hashes packaged videos. Mirrors importer rules without
 * importing anything.
 */
export function inspectAnimatedScenePackage(packageDir: string): PackageInspection {
  const root = resolve(packageDir);
  const manifestPath = join(root, PACKAGE_MANIFEST_NAME);
  if (!existsSync(manifestPath)) {
    throw new PackageError(
      "PACKAGE_MANIFEST_INVALID", PACKAGE_MANIFEST_NAME,
      "manifest.json not found at package root.");
  }
  let data: Record<string, unknown>;
  try {
    data = JSON.parse(readFileSync(manifestPath, "utf8")) as Record<string, unknown>;
  } catch {
    throw new PackageError(
      "PACKAGE_MANIFEST_INVALID", PACKAGE_MANIFEST_NAME, "manifest.json is not valid JSON.");
  }
  const unknown = Object.keys(data).filter((k) => !["format", "version", "producer", "scenes"].includes(k));
  if (unknown.length) {
    throw new PackageError(
      "PACKAGE_MANIFEST_INVALID", unknown[0]!,
      `Unsupported manifest keys in v1: ${unknown.join(",")}.`);
  }
  if (data.format !== PACKAGE_FORMAT || data.version !== PACKAGE_VERSION) {
    throw new PackageError(
      "PACKAGE_MANIFEST_INVALID", "format/version",
      "Manifest format/version mismatch.");
  }
  const list = data.scenes;
  if (!Array.isArray(list) || list.length === 0 || list.length > PACKAGE_MAX_SCENES) {
    throw new PackageError(
      "PACKAGE_MANIFEST_INVALID", "scenes", "scenes must be a non-empty list within limits.");
  }

  const entries: string[] = [PACKAGE_MANIFEST_NAME];
  const scenes: PackageInspection["scenes"] = [];
  const seenIds = new Set<string>();
  const seen = new Set<string>();
  for (const [i, e] of list.entries()) {
    const rec = e as Record<string, unknown>;
    const extra = Object.keys(rec).filter((k) => !["id", "video", "title"].includes(k));
    if (extra.length) {
      throw new PackageError(
        "PACKAGE_MANIFEST_INVALID", `scene ${i + 1}`,
        `Unsupported scene keys: ${extra.join(",")}.`);
    }
    const id = validateSceneId(String(rec.id ?? ""), i);
    if (seenIds.has(id)) {
      throw new PackageError("PACKAGE_DUPLICATE_SCENE_ID", id, `Duplicate scene id: ${id}.`);
    }
    seenIds.add(id);
    const video = String(rec.video ?? "");
    if (video.includes("\\") || video.includes(":") || video.startsWith("/") ||
        video.split("/").includes("..")) {
      throw new PackageError(
        "PACKAGE_PATH_UNSAFE", `scene ${i + 1}`,
        `Scene ${i + 1}: unsafe video path ${JSON.stringify(video)}.`);
    }
    if (!video.startsWith(`${PACKAGE_SCENES_DIR}/`) || !video.endsWith(PACKAGE_VIDEO_EXT)) {
      throw new PackageError(
        "PACKAGE_PATH_UNSAFE", `scene ${i + 1}`,
        `Scene ${i + 1}: video must be ${PACKAGE_SCENES_DIR}/*.mp4.`);
    }
    const abs = resolve(root, video);
    if (!abs.startsWith(root + sep) || !existsSync(abs) || !statSync(abs).isFile()) {
      throw new PackageError(
        "PACKAGE_VIDEO_MISSING", id, `Scene "${id}": packaged video missing.`);
    }
    if (seen.has(video)) {
      throw new PackageError("PACKAGE_DUPLICATE_VIDEO", video, `Duplicate video path: ${video}.`);
    }
    seen.add(video);
    const buf = readFileSync(abs);
    scenes.push({
      id,
      video,
      ...(typeof rec.title === "string" && rec.title.trim() ? { title: rec.title.trim() } : {}),
      videoSha256: sha256Buf(buf),
      bytes: buf.length,
    });
    entries.push(video);
  }

  // unexpected files (importer tolerates, exporter never emits)
  const unexpected: string[] = [];
  const walk = (dir: string, rel: string) => {
    for (const f of readdirSync(dir, { withFileTypes: true })) {
      const r = rel ? `${rel}/${f.name}` : f.name;
      if (f.isDirectory()) walk(join(dir, f.name), r);
      else if (!entries.includes(r)) unexpected.push(r);
    }
  };
  walk(root, "");

  return {
    format: PACKAGE_FORMAT,
    version: PACKAGE_VERSION,
    ...(typeof data.producer === "string" ? { producer: data.producer } : {}),
    sceneCount: scenes.length,
    entries,
    scenes,
    unexpectedEntries: unexpected,
  };
}
