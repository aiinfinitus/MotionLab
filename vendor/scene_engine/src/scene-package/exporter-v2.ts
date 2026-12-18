/**
 * Phase 9A — AnimatedScenePackage v2 exporter (visual + optional narration).
 *
 * v2 extends the v1 directory contract with an OPTIONAL `narration` block
 * per scene. v1 remains frozen: format/version/keys/behavior unchanged —
 * this module is separate and never rewrites v1 semantics.
 *
 *   <package-dir>/
 *     manifest.json                    strict keys: format/version/producer/scenes
 *     scenes/scene-001.mp4 ...         canonical names (same as v1)
 *     narration/
 *       scene-001.audio.<ext>          narration bytes, copied verbatim
 *       scene-001.timing.json          canonical ASMNarrationTiming v1
 *       scene-001.attachment.json      canonical ASMNarrationAudioAttachment v1
 *
 * Manifest scene entry (v2):
 *   {"id","video","title"?,"narration"?}
 *   narration: {"audio","timing","attachment"} — strict keys, all required.
 *
 * Resource naming binds narration to its scene unambiguously: the stem must
 * equal the video basename ("scene-001.mp4" → "scene-001.audio.wav").
 *
 * Boundary (same as v1): never renders, never encodes, never calls TTS or
 * any provider, never muxes. Video and audio bytes are copied verbatim
 * (SHA-256 proven). Timing/attachment are written as canonical JSON bytes
 * so equal inputs produce identical package digests.
 *
 * Export-time verification (no bypass):
 *   validateNarrationTiming → must be ok
 *   validateNarrationAudioAttachment → must be ok
 *   timing.scene_id === scene.id === attachment.scene_id
 *   attachment.narration_sha256 === sha256NarrationTiming(timing)
 *   sha256(audio bytes) === attachment.audio_sha256
 *   when ffprobePath is provided: verifyNarrationAudioAttachment against
 *   real media + video duration within one frame of the timing duration.
 */

import { createHash, randomUUID } from "node:crypto";
import {
  existsSync, mkdirSync, readFileSync, renameSync, rmSync,
  statSync, writeFileSync, readdirSync,
} from "node:fs";
import { basename, extname, join, resolve, sep } from "node:path";

import { PackageError } from "./errors.js";
import {
  PACKAGE_FORMAT, PACKAGE_MANIFEST_NAME, PACKAGE_SCENES_DIR,
  PACKAGE_MAX_SCENES, PACKAGE_MAX_PRODUCER_LEN,
  PACKAGE_MAX_SCENE_ID_LEN, PACKAGE_MAX_TITLE_LEN, PACKAGE_VIDEO_EXT,
  PACKAGE_TMP_SUFFIX, DEFAULT_PRODUCER,
} from "./exporter.js";
import { probeVideo, type VideoProbe } from "../video/probe.js";
import type { NarrationTiming } from "../narration/types.js";
import { validateNarrationTiming } from "../narration/validator.js";
import {
  canonicalizeNarrationTiming,
  sha256NarrationTiming,
} from "../narration/canonical.js";
import type { NarrationAudioAttachment } from "../narration/audio/types.js";
import { validateNarrationAudioAttachment } from "../narration/audio/validator.js";
import { verifyNarrationAudioAttachment } from "../narration/audio/attachment.js";
import { hashFileSha256 } from "../narration/audio/probe.js";
import { canonicalizeNarrationAudioAttachment } from "../narration/audio/canonical.js";
import { NarrationAudioValidationError } from "../narration/audio/errors.js";

// ── v2 contract constants (mirrors AnimatedSlidesMaker importer v2) ──
export const PACKAGE_VERSION_V2 = 2;
export const PACKAGE_NARRATION_DIR = "narration";
export const PACKAGE_AUDIO_EXTENSIONS = [
  ".wav", ".mp3", ".m4a", ".aac", ".ogg", ".flac",
] as const;
export const PACKAGE_TIMING_SUFFIX = ".timing.json";
export const PACKAGE_ATTACHMENT_SUFFIX = ".attachment.json";
/** Video↔narration tolerance: one frame at the probed rate + 1 ms rounding. */
export const PACKAGE_DURATION_FRAME_TOLERANCE_MS = 1;

const SCENE_ID_RE = /^[A-Za-z0-9_.-]+$/;

export interface ExportNarrationInput {
  /** Path to already-produced narration media — bytes copied verbatim. */
  audioPath: string;
  /** Valid ASMNarrationTiming v1 for this scene (object, not a path). */
  timing: NarrationTiming;
  /** Valid ASMNarrationAudioAttachment v1 bound to timing + audio bytes. */
  attachment: NarrationAudioAttachment;
  /** Optional visual padding (ms) before/after the narration domain.
   *  Expected video duration = leadIn + timing.duration_ms + tailHold
   *  (± one frame). Absent or 0 → omitted from the manifest. */
  leadInMs?: number;
  tailHoldMs?: number;
}

export interface ExportSceneInputV2 {
  id: string;
  /** Absolute/relative path to an already-encoded MP4 — bytes copied verbatim. */
  videoPath: string;
  title?: string;
  /** Optional narration resources; absent → visual-only scene. */
  narration?: ExportNarrationInput;
}

export interface ExportPackageInputV2 {
  /** Defaults to a deterministic engine identity string. */
  producer?: string;
  scenes: ExportSceneInputV2[];
}

export interface ExportPackageOptionsV2 {
  overwrite?: boolean;
  /** Optional — when provided, each source MP4 is probed and narration
   *  media is fully verified (media metadata + duration compatibility). */
  ffprobePath?: string;
}

export interface PackagedNarration {
  /** Canonical package-relative POSIX paths. */
  packageAudioPath: string;
  packageTimingPath: string;
  packageAttachmentPath: string;
  audioSha256: string;
  timingSha256: string;
  bytes: number;
  audioDurationMs: number;
  narrationDurationMs: number;
  leadInMs: number;
  tailHoldMs: number;
}

export interface PackagedSceneV2 {
  id: string;
  title?: string;
  /** Canonical package-relative POSIX path, e.g. "scenes/scene-001.mp4". */
  packageVideoPath: string;
  videoSha256: string;
  bytes: number;
  probe?: VideoProbe;
  narration?: PackagedNarration;
}

export interface PackageExportResultV2 {
  outputPath: string;
  packageSha256: string;
  format: typeof PACKAGE_FORMAT;
  version: typeof PACKAGE_VERSION_V2;
  sceneCount: number;
  narratedCount: number;
  producer: string;
  scenes: PackagedSceneV2[];
}

export interface PackageInspectionV2 {
  format: string;
  version: number;
  producer?: string;
  sceneCount: number;
  narratedCount: number;
  entries: string[];
  scenes: {
    id: string;
    video: string;
    title?: string;
    videoSha256: string;
    bytes: number;
    narration?: {
      audio: string;
      timing: string;
      attachment: string;
      audioSha256: string;
      timingSha256: string;
    };
  }[];
  unexpectedEntries: string[];
}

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

function canonicalStem(index: number): string {
  return `scene-${String(index + 1).padStart(3, "0")}`;
}

// ── input validation (fail before writing) ──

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

function audioExtOf(audioPath: string, sceneId: string): string {
  const ext = extname(audioPath).toLowerCase();
  if (!(PACKAGE_AUDIO_EXTENSIONS as readonly string[]).includes(ext)) {
    throw new PackageError(
      "PACKAGE_NARRATION_INVALID", sceneId,
      `Scene "${sceneId}": narration audio extension ${JSON.stringify(ext)} ` +
      `is not in the package allowlist.`);
  }
  return ext;
}

function narrationRels(index: number, audioExt: string) {
  const stem = canonicalStem(index);
  return {
    audio: `${PACKAGE_NARRATION_DIR}/${stem}.audio${audioExt}`,
    timing: `${PACKAGE_NARRATION_DIR}/${stem}${PACKAGE_TIMING_SUFFIX}`,
    attachment: `${PACKAGE_NARRATION_DIR}/${stem}${PACKAGE_ATTACHMENT_SUFFIX}`,
  };
}

function fpsFromRational(r: string): number | undefined {
  const [a, b] = r.split("/").map(Number);
  if (!a || !b) return undefined;
  return a / b;
}

export async function exportAnimatedScenePackageV2(
  input: ExportPackageInputV2,
  outputDir: string,
  options: ExportPackageOptionsV2 = {},
): Promise<PackageExportResultV2> {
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
  const scenes: PackagedSceneV2[] = [];
  const stagingFiles = new Map<string, Buffer>(); // rel → bytes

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
    const videoBytes = readFileSync(s.videoPath);
    if (videoBytes.length === 0) {
      throw new PackageError(
        "PACKAGE_VIDEO_MISSING", id, `Scene "${id}": video file is empty.`);
    }
    if (!isIsoBmff(videoBytes.subarray(0, 12))) {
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

    const scene: PackagedSceneV2 = {
      id,
      ...(title ? { title } : {}),
      packageVideoPath: sceneVideoRel(i),
      videoSha256: sha256Buf(videoBytes),
      bytes: videoBytes.length,
      ...(probe ? { probe } : {}),
    };
    stagingFiles.set(scene.packageVideoPath, videoBytes);

    if (s.narration !== undefined) {
      const n = s.narration;
      const tr = validateNarrationTiming(n.timing);
      if (!tr.ok) {
        const first = tr.errors[0]!;
        throw new PackageError(
          "PACKAGE_NARRATION_INVALID", id,
          `Scene "${id}": invalid NarrationTiming (${first.code}: ${first.message}).`);
      }
      const ar = validateNarrationAudioAttachment(n.attachment);
      if (!ar.ok) {
        const first = ar.errors[0]!;
        throw new PackageError(
          "PACKAGE_NARRATION_INVALID", id,
          `Scene "${id}": invalid NarrationAudioAttachment ` +
          `(${first.code}: ${first.message}).`);
      }
      const timing = tr.value;
      const attachment = ar.value;

      const leadInMs = n.leadInMs ?? 0;
      const tailHoldMs = n.tailHoldMs ?? 0;
      for (const [name, v] of [["leadInMs", leadInMs],
                               ["tailHoldMs", tailHoldMs]] as const) {
        if (!Number.isInteger(v) || v < 0 || v > 3_600_000) {
          throw new PackageError(
            "PACKAGE_NARRATION_INVALID", id,
            `Scene "${id}": narration.${name} must be a non-negative ` +
            `integer ms (received ${v}).`);
        }
      }

      if (timing.scene_id !== id || attachment.scene_id !== id) {
        throw new PackageError(
          "PACKAGE_NARRATION_INVALID", id,
          `Scene "${id}": narration scene_id does not match the scene id.`);
      }
      const timingSha = sha256NarrationTiming(timing);
      if (attachment.narration_sha256 !== timingSha) {
        throw new PackageError(
          "PACKAGE_NARRATION_HASH_MISMATCH", id,
          `Scene "${id}": attachment was not built for this NarrationTiming.`);
      }
      if (!n.audioPath || !existsSync(n.audioPath) || !statSync(n.audioPath).isFile()) {
        throw new PackageError(
          "PACKAGE_NARRATION_MISSING", id,
          `Scene "${id}": narration audio file not found.`);
      }
      const audioSha = await hashFileSha256(n.audioPath);
      if (audioSha !== attachment.audio_sha256) {
        throw new PackageError(
          "PACKAGE_NARRATION_HASH_MISMATCH", id,
          `Scene "${id}": audio bytes do not match the attached identity.`);
      }
      const audioExt = audioExtOf(n.audioPath, id);

      const audioDurationMs = attachment.duration_ms;
      if (options.ffprobePath) {
        try {
          await verifyNarrationAudioAttachment(
            attachment, timing, n.audioPath, options.ffprobePath);
        } catch (e) {
          if (e instanceof NarrationAudioValidationError) {
            const first = e.issues[0]!;
            throw new PackageError(
              "PACKAGE_NARRATION_INVALID", id,
              `Scene "${id}": narration media verification failed ` +
              `(${first.code}: ${first.message}).`);
          }
          throw e;
        }
        // Video duration vs narration domain: frame-quantized tolerance.
        // Expected = leadIn + timing.duration_ms + tailHold.
        const fps = probe ? fpsFromRational(probe.avgFrameRate) : undefined;
        const frameMs = fps ? 1000 / fps : 0;
        const tolerance = Math.ceil(frameMs) + PACKAGE_DURATION_FRAME_TOLERANCE_MS;
        const videoMs = probe ? Math.round(probe.durationSec * 1000) : 0;
        const expectedMs = leadInMs + timing.duration_ms + tailHoldMs;
        const diff = Math.abs(videoMs - expectedMs);
        if (probe && diff > tolerance) {
          throw new PackageError(
            "PACKAGE_NARRATION_DURATION_MISMATCH", id,
            `Scene "${id}": video duration ${videoMs} ms differs from the ` +
            `narration domain ${expectedMs} ms by ${diff} ms ` +
            `(tolerance ${tolerance} ms).`);
        }
      }

      const rels = narrationRels(i, audioExt);
      // canonical bytes + LF — identical output to writeNarrationTiming
      const timingBytes = Buffer.from(
        `${canonicalizeNarrationTiming(timing)}\n`, "utf8");
      const attachmentBytes = Buffer.from(
        `${canonicalizeNarrationAudioAttachment(attachment)}\n`, "utf8");
      stagingFiles.set(rels.timing, timingBytes);
      stagingFiles.set(rels.attachment, attachmentBytes);
      stagingFiles.set(rels.audio, readFileSync(n.audioPath));

      scene.narration = {
        packageAudioPath: rels.audio,
        packageTimingPath: rels.timing,
        packageAttachmentPath: rels.attachment,
        audioSha256: audioSha,
        timingSha256: timingSha,
        bytes: statSync(n.audioPath).size,
        audioDurationMs,
        narrationDurationMs: timing.duration_ms,
        leadInMs,
        tailHoldMs,
      };
    }
    scenes.push(scene);
  }

  if (existsSync(out) && !options.overwrite) {
    throw new PackageError(
      "PACKAGE_OUTPUT_EXISTS", basename(out),
      `Output package directory already exists (pass overwrite): ${basename(out)}`);
  }

  // ── manifest: strict importer keys only, deterministic serialization ──
  const manifestObj = {
    format: PACKAGE_FORMAT,
    version: PACKAGE_VERSION_V2,
    producer,
    scenes: scenes.map((s) => ({
      id: s.id,
      video: s.packageVideoPath,
      ...(s.title ? { title: s.title } : {}),
      ...(s.narration
        ? {
            narration: {
              audio: s.narration.packageAudioPath,
              timing: s.narration.packageTimingPath,
              attachment: s.narration.packageAttachmentPath,
              ...(s.narration.leadInMs
                ? { lead_in_ms: s.narration.leadInMs } : {}),
              ...(s.narration.tailHoldMs
                ? { tail_hold_ms: s.narration.tailHoldMs } : {}),
            },
          }
        : {}),
    })),
  };
  const manifestBytes = Buffer.from(
    JSON.stringify(manifestObj, null, 2) + "\n", "utf8");

  // ── staging → self-check → promote ──
  const tmp = `${out}${PACKAGE_TMP_SUFFIX}${randomUUID().slice(0, 8)}`;
  try {
    mkdirSync(join(tmp, PACKAGE_SCENES_DIR), { recursive: true });
    mkdirSync(join(tmp, PACKAGE_NARRATION_DIR), { recursive: true });
    writeFileSync(join(tmp, PACKAGE_MANIFEST_NAME), manifestBytes);
    const orderedRels = [...stagingFiles.keys()];
    for (const rel of orderedRels) {
      const dest = join(tmp, ...rel.split("/"));
      mkdirSync(join(tmp, ...rel.split("/").slice(0, -1)), { recursive: true });
      writeFileSync(dest, stagingFiles.get(rel)!);
    }

    // self-check: repackaged bytes must equal source bytes
    for (const s of scenes) {
      const back = readFileSync(join(tmp, ...s.packageVideoPath.split("/")));
      if (sha256Buf(back) !== s.videoSha256) {
        throw new PackageError(
          "PACKAGE_SELF_CHECK_FAILED", s.id,
          `Scene "${s.id}": packaged bytes differ from source.`);
      }
      if (s.narration) {
        const backAudio = readFileSync(
          join(tmp, ...s.narration.packageAudioPath.split("/")));
        if (sha256Buf(backAudio) !== s.narration.audioSha256) {
          throw new PackageError(
            "PACKAGE_SELF_CHECK_FAILED", s.id,
            `Scene "${s.id}": packaged audio bytes differ from source.`);
        }
        const backTiming = readFileSync(
          join(tmp, ...s.narration.packageTimingPath.split("/")));
        const rt = validateNarrationTiming(
          JSON.parse(backTiming.toString("utf8")));
        if (!rt.ok || sha256NarrationTiming(rt.value) !== s.narration.timingSha256) {
          throw new PackageError(
            "PACKAGE_SELF_CHECK_FAILED", s.id,
            `Scene "${s.id}": packaged timing differs from source document.`);
        }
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
  for (const s of scenes) {
    h.update(s.packageVideoPath).update(s.videoSha256);
    if (s.narration) {
      h.update(s.narration.packageAudioPath).update(s.narration.audioSha256);
      h.update(s.narration.packageTimingPath).update(s.narration.timingSha256);
      h.update(s.narration.packageAttachmentPath)
        .update(sha256Buf(stagingFiles.get(s.narration.packageAttachmentPath)!));
    }
  }
  const packageSha256 = h.digest("hex");

  return {
    outputPath: out,
    packageSha256,
    format: PACKAGE_FORMAT,
    version: PACKAGE_VERSION_V2,
    sceneCount: scenes.length,
    narratedCount: scenes.filter((s) => s.narration).length,
    producer,
    scenes,
  };
}

/**
 * Read-only inspector for v2 packages: validates manifest strictness,
 * narration binding, enumerates entries and hashes resources.
 * Mirrors importer rules without importing anything.
 */
export function inspectAnimatedScenePackageV2(packageDir: string): PackageInspectionV2 {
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
      `Unsupported manifest keys: ${unknown.join(",")}.`);
  }
  if (data.format !== PACKAGE_FORMAT || data.version !== PACKAGE_VERSION_V2) {
    throw new PackageError(
      "PACKAGE_MANIFEST_INVALID", "format/version",
      "Manifest format/version mismatch (expected AnimatedScenePackage v2).");
  }
  const list = data.scenes;
  if (!Array.isArray(list) || list.length === 0 || list.length > PACKAGE_MAX_SCENES) {
    throw new PackageError(
      "PACKAGE_MANIFEST_INVALID", "scenes", "scenes must be a non-empty list within limits.");
  }

  const entries: string[] = [PACKAGE_MANIFEST_NAME];
  const scenes: PackageInspectionV2["scenes"] = [];
  const seenIds = new Set<string>();
  const seen = new Set<string>();
  const checkRel = (rel: string, sceneIndex: number, kind: string) => {
    if (rel.includes("\\") || rel.includes(":") || rel.startsWith("/") ||
        rel.split("/").includes("..")) {
      throw new PackageError(
        "PACKAGE_PATH_UNSAFE", `scene ${sceneIndex + 1}`,
        `Scene ${sceneIndex + 1}: unsafe ${kind} path ${JSON.stringify(rel)}.`);
    }
    const abs = resolve(root, rel);
    if (!abs.startsWith(root + sep) || !existsSync(abs) || !statSync(abs).isFile()) {
      throw new PackageError(
        "PACKAGE_NARRATION_MISSING", `scene ${sceneIndex + 1}`,
        `Scene ${sceneIndex + 1}: packaged ${kind} missing: ${JSON.stringify(rel)}.`);
    }
    if (seen.has(rel)) {
      throw new PackageError(
        "PACKAGE_NARRATION_INVALID", rel, `Duplicate resource path: ${rel}.`);
    }
    seen.add(rel);
    return abs;
  };

  for (const [i, e] of list.entries()) {
    const rec = e as Record<string, unknown>;
    const extra = Object.keys(rec).filter(
      (k) => !["id", "video", "title", "narration"].includes(k));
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
    const videoAbs = checkRel(video, i, "video");
    if (!video.startsWith(`${PACKAGE_SCENES_DIR}/`) || !video.endsWith(PACKAGE_VIDEO_EXT)) {
      throw new PackageError(
        "PACKAGE_PATH_UNSAFE", `scene ${i + 1}`,
        `Scene ${i + 1}: video must be ${PACKAGE_SCENES_DIR}/*.mp4.`);
    }
    const vbuf = readFileSync(videoAbs);
    entries.push(video);
    const stem = video.slice(
      `${PACKAGE_SCENES_DIR}/`.length, -PACKAGE_VIDEO_EXT.length);

    const outScene: PackageInspectionV2["scenes"][number] = {
      id, video,
      ...(typeof rec.title === "string" && rec.title.trim() ? { title: rec.title.trim() } : {}),
      videoSha256: sha256Buf(vbuf),
      bytes: vbuf.length,
    };

    if (rec.narration !== undefined) {
      const n = rec.narration as Record<string, unknown>;
      const nextra = Object.keys(n ?? {}).filter(
        (k) => !["audio", "timing", "attachment"].includes(k));
      if (typeof n !== "object" || n === null || Array.isArray(n) || nextra.length) {
        throw new PackageError(
          "PACKAGE_NARRATION_INVALID", `scene ${i + 1}`,
          `Scene ${i + 1}: narration must be {audio,timing,attachment}.`);
      }
      const audio = String(n.audio ?? "");
      const timing = String(n.timing ?? "");
      const attachment = String(n.attachment ?? "");
      const audioAbs = checkRel(audio, i, "audio");
      const timingAbs = checkRel(timing, i, "timing");
      const attachmentAbs = checkRel(attachment, i, "attachment");
      if (!audio.startsWith(`${PACKAGE_NARRATION_DIR}/${stem}.audio.`)) {
        throw new PackageError(
          "PACKAGE_PATH_UNSAFE", `scene ${i + 1}`,
          `Scene ${i + 1}: audio must be narration/${stem}.audio.*.`);
      }
      if (timing !== `${PACKAGE_NARRATION_DIR}/${stem}${PACKAGE_TIMING_SUFFIX}`) {
        throw new PackageError(
          "PACKAGE_PATH_UNSAFE", `scene ${i + 1}`,
          `Scene ${i + 1}: timing must be narration/${stem}.timing.json.`);
      }
      if (attachment !== `${PACKAGE_NARRATION_DIR}/${stem}${PACKAGE_ATTACHMENT_SUFFIX}`) {
        throw new PackageError(
          "PACKAGE_PATH_UNSAFE", `scene ${i + 1}`,
          `Scene ${i + 1}: attachment must be narration/${stem}.attachment.json.`);
      }
      const tr = validateNarrationTiming(
        JSON.parse(readFileSync(timingAbs, "utf8")));
      if (!tr.ok || tr.value.scene_id !== id) {
        throw new PackageError(
          "PACKAGE_NARRATION_INVALID", id,
          `Scene "${id}": packaged timing invalid or scene_id mismatch.`);
      }
      const ar = validateNarrationAudioAttachment(
        JSON.parse(readFileSync(attachmentAbs, "utf8")));
      if (!ar.ok || ar.value.scene_id !== id) {
        throw new PackageError(
          "PACKAGE_NARRATION_INVALID", id,
          `Scene "${id}": packaged attachment invalid or scene_id mismatch.`);
      }
      const timingSha = sha256NarrationTiming(tr.value);
      if (ar.value.narration_sha256 !== timingSha) {
        throw new PackageError(
          "PACKAGE_NARRATION_HASH_MISMATCH", id,
          `Scene "${id}": attachment does not pin this timing document.`);
      }
      const audioSha = sha256Buf(readFileSync(audioAbs));
      if (audioSha !== ar.value.audio_sha256) {
        throw new PackageError(
          "PACKAGE_NARRATION_HASH_MISMATCH", id,
          `Scene "${id}": packaged audio bytes do not match the attachment.`);
      }
      entries.push(audio, timing, attachment);
      outScene.narration = {
        audio, timing, attachment,
        audioSha256: audioSha,
        timingSha256: timingSha,
      };
    }
    scenes.push(outScene);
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
    version: PACKAGE_VERSION_V2,
    ...(typeof data.producer === "string" ? { producer: data.producer } : {}),
    sceneCount: scenes.length,
    narratedCount: scenes.filter((s) => s.narration).length,
    entries,
    scenes,
    unexpectedEntries: unexpected,
  };
}
