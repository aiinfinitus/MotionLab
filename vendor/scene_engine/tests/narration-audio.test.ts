import { spawnSync } from "node:child_process";
import {
  copyFileSync,
  existsSync,
  mkdtempSync,
  readFileSync,
  renameSync,
  rmSync,
  statSync,
  utimesSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { afterAll, describe, expect, it } from "vitest";

import {
  canonicalizeNarrationAudioAttachment,
  compareAudioToNarrationDuration,
  createNarrationAudioAttachment,
  hashFileSha256,
  loadNarrationAudioAttachment,
  interpretAudioProbeOutput,
  NarrationAudioValidationError,
  parseNarrationAudioAttachment,
  sha256NarrationAudioAttachment,
  sha256NarrationTiming,
  validateNarrationAudioAttachment,
  verifyDurationCompatibility,
  verifyNarrationAudioAttachment,
  writeNarrationAudioAttachment,
  NARRATION_AUDIO_FORMAT,
  NARRATION_AUDIO_VERSION,
  DEFAULT_AUDIO_TOLERANCE_MS,
  type NarrationAudioAttachment,
  type NarrationTiming,
} from "../src/index.js";

const FFPROBE = process.env.ASM_SCENE_FFPROBE ?? "";
const hasFfprobe = FFPROBE.length > 0;

const tmps: string[] = [];
afterAll(() => {
  for (const d of tmps) rmSync(d, { recursive: true, force: true });
});
function tmpDir(tag: string): string {
  const d = mkdtempSync(join(tmpdir(), `asm-8c-${tag}-`));
  tmps.push(d);
  return d;
}

function baseTiming(overrides: Partial<NarrationTiming> = {}): NarrationTiming {
  return {
    format: "ASMNarrationTiming",
    version: 1,
    scene_id: "scene-8c",
    duration_ms: 500,
    segments: [{ id: "beat-001", start_ms: 0, end_ms: 500, text: "hello" }],
    ...overrides,
  };
}

function baseAttachment(
  overrides: Partial<NarrationAudioAttachment> = {},
): NarrationAudioAttachment {
  const t = baseTiming();
  return {
    format: NARRATION_AUDIO_FORMAT,
    version: NARRATION_AUDIO_VERSION,
    scene_id: t.scene_id,
    narration_sha256: sha256NarrationTiming(t),
    audio_sha256: "a".repeat(64),
    duration_ms: 500,
    media: {
      container: "wav",
      codec: "pcm_s16le",
      sample_rate_hz: 48000,
      channels: 1,
    },
    ...overrides,
  };
}

/** Deterministic PCM-s16le mono WAV (silence or tone). Test fixture only. */
function writeWav(
  path: string,
  opts: { seconds: number; rate?: number; channels?: number; tone?: boolean },
): void {
  const rate = opts.rate ?? 48000;
  const ch = opts.channels ?? 1;
  const frames = Math.round(opts.seconds * rate);
  const dataLen = frames * ch * 2;
  const buf = Buffer.alloc(44 + dataLen);
  buf.write("RIFF", 0);
  buf.writeUInt32LE(36 + dataLen, 4);
  buf.write("WAVE", 8);
  buf.write("fmt ", 12);
  buf.writeUInt32LE(16, 16);
  buf.writeUInt16LE(1, 20); // PCM
  buf.writeUInt16LE(ch, 22);
  buf.writeUInt32LE(rate, 24);
  buf.writeUInt32LE(rate * ch * 2, 28);
  buf.writeUInt16LE(ch * 2, 32);
  buf.writeUInt16LE(16, 34);
  buf.write("data", 36);
  buf.writeUInt32LE(dataLen, 40);
  if (opts.tone) {
    for (let i = 0; i < frames; i++) {
      const v = Math.round(12000 * Math.sin((2 * Math.PI * 440 * i) / rate));
      for (let c = 0; c < ch; c++) buf.writeInt16LE(v, 44 + (i * ch + c) * 2);
    }
  }
  writeFileSync(path, buf);
}

function issueCodes(e: unknown): string[] {
  expect(e).toBeInstanceOf(NarrationAudioValidationError);
  return (e as NarrationAudioValidationError).issues.map((i) => i.code);
}

describe("audio attachment: schema + canonical contract", () => {
  it("valid attachment passes; canonical bytes deterministic", () => {
    const a = baseAttachment();
    expect(validateNarrationAudioAttachment(a).ok).toBe(true);
    const c1 = canonicalizeNarrationAudioAttachment(a);
    const reordered = {
      media: {
        channels: a.media.channels,
        sample_rate_hz: a.media.sample_rate_hz,
        codec: a.media.codec,
        container: a.media.container,
      },
      duration_ms: a.duration_ms,
      version: a.version,
      scene_id: a.scene_id,
      format: a.format,
      audio_sha256: a.audio_sha256,
      narration_sha256: a.narration_sha256,
    } as NarrationAudioAttachment;
    expect(canonicalizeNarrationAudioAttachment(reordered)).toBe(c1);
    expect(sha256NarrationAudioAttachment(a)).toMatch(/^[0-9a-f]{64}$/);
  });

  it("rejects wrong format / version / shapes", () => {
    const bad = (o: unknown, code: string) => {
      const r = validateNarrationAudioAttachment(o);
      expect(r.ok).toBe(false);
      if (!r.ok) expect(r.errors.map((e) => e.code)).toContain(code);
    };
    bad(42, "NARRATION_AUDIO_NOT_OBJECT");
    bad(null, "NARRATION_AUDIO_NOT_OBJECT");
    bad({ ...baseAttachment(), format: "Other" }, "NARRATION_AUDIO_INVALID_FORMAT");
    bad({ ...baseAttachment(), version: 2 }, "NARRATION_AUDIO_UNSUPPORTED_VERSION");
    bad({ ...baseAttachment(), duration_ms: 0 }, "NARRATION_AUDIO_DURATION_INVALID");
    bad({ ...baseAttachment(), audio_sha256: "xyz" }, "NARRATION_AUDIO_SCHEMA_INVALID");
    bad({ ...baseAttachment(), extra: 1 }, "NARRATION_AUDIO_SCHEMA_INVALID");
    // schema enforces the bounds first; semantic codes are defense-in-depth
    bad(
      { ...baseAttachment(), media: { ...baseAttachment().media, channels: 0 } },
      "NARRATION_AUDIO_SCHEMA_INVALID",
    );
    bad(
      { ...baseAttachment(), media: { ...baseAttachment().media, channels: 33 } },
      "NARRATION_AUDIO_SCHEMA_INVALID",
    );
    bad(
      { ...baseAttachment(), media: { ...baseAttachment().media, sample_rate_hz: 999999 } },
      "NARRATION_AUDIO_SCHEMA_INVALID",
    );
    bad(
      { ...baseAttachment(), duration_ms: 4_000_000 },
      "NARRATION_AUDIO_SCHEMA_INVALID",
    );
  });

  it("parse guards bytes + malformed JSON; error messages carry no fs paths", () => {
    expect(parseNarrationAudioAttachment("{nope").ok).toBe(false);
    expect(parseNarrationAudioAttachment(Buffer.alloc(70 * 1024)).ok).toBe(false);
    const r = parseNarrationAudioAttachment(JSON.stringify(baseAttachment()));
    expect(r.ok).toBe(true);
    const msg = JSON.stringify(parseNarrationAudioAttachment("{bad"));
    expect(msg).not.toMatch(/C:\\|\\\\|tmp|Temp/);
  });

  it("io: write emits canonical bytes, reload identical", () => {
    const d = tmpDir("io");
    const p = join(d, "attach.json");
    writeNarrationAudioAttachment(baseAttachment(), p);
    const raw = readFileSync(p, "utf8");
    expect(raw).toBe(canonicalizeNarrationAudioAttachment(baseAttachment()) + "\n");
    const r = loadNarrationAudioAttachment(p);
    expect(r.ok && r.value).toEqual(baseAttachment());
  });

  it("cross-process: identical attachment hash in a fresh node process", () => {
    const distCanonical = fileURLToPath(
      new URL("../dist/src/narration/audio/canonical.js", import.meta.url),
    );
    if (!existsSync(distCanonical)) return; // environment-gated: needs npm run build
    const doc = JSON.stringify(baseAttachment());
    const script =
      `import(${JSON.stringify(`file://${distCanonical.replaceAll("\\", "/")}`)})` +
      `.then(m=>process.stdout.write(m.sha256NarrationAudioAttachment(${doc})))`;
    const p = spawnSync(process.execPath, ["--input-type=module", "-e", script]);
    expect(p.status).toBe(0);
    expect(p.stdout.toString()).toBe(sha256NarrationAudioAttachment(baseAttachment()));
  });
});

describe("audio attachment: duration comparison (pure)", () => {
  it("MATCH / WITHIN_TOLERANCE / MISMATCH with signed difference", () => {
    expect(compareAudioToNarrationDuration(500, 500).status).toBe("MATCH");
    const within = compareAudioToNarrationDuration(550, 500);
    expect(within.status).toBe("WITHIN_TOLERANCE");
    expect(within.difference_ms).toBe(50); // audio longer
    const shorter = compareAudioToNarrationDuration(450, 500);
    expect(shorter.status).toBe("WITHIN_TOLERANCE");
    expect(shorter.difference_ms).toBe(-50); // audio shorter
    const miss = compareAudioToNarrationDuration(800, 500);
    expect(miss.status).toBe("MISMATCH");
    expect(miss.absolute_difference_ms).toBe(300);
    expect(miss.tolerance_ms).toBe(DEFAULT_AUDIO_TOLERANCE_MS);
    // configurable tolerance
    expect(compareAudioToNarrationDuration(800, 500, 400).status).toBe(
      "WITHIN_TOLERANCE",
    );
  });

  it("verifyDurationCompatibility rejects MISMATCH only", () => {
    expect(
      verifyDurationCompatibility(550, baseTiming({ duration_ms: 500 })).status,
    ).toBe("WITHIN_TOLERANCE");
    try {
      verifyDurationCompatibility(900, baseTiming({ duration_ms: 500 }));
      expect.unreachable();
    } catch (e) {
      expect(issueCodes(e)).toContain("NARRATION_AUDIO_DURATION_MISMATCH");
    }
    try {
      verifyDurationCompatibility(500, baseTiming({ duration_ms: 500 }), -1);
      expect.unreachable();
    } catch (e) {
      expect(issueCodes(e)).toContain("NARRATION_AUDIO_DURATION_INVALID");
    }
  });
});

describe("audio attachment: probe interpretation (synthetic)", () => {
  const stream = (o: Record<string, unknown>) => ({
    codec_type: "audio",
    codec_name: "pcm_s16le",
    sample_rate: "48000",
    channels: 1,
    duration: "0.500000",
    ...o,
  });
  const okJson = () => ({
    streams: [stream({})],
    format: { format_name: "wav", duration: "0.500000" },
  });
  const code = (j: unknown): string => {
    try {
      interpretAudioProbeOutput(j);
      return "OK";
    } catch (e) {
      return issueCodes(e)[0]!;
    }
  };

  it("accepts a well-formed single-audio-stream probe", () => {
    const r = interpretAudioProbeOutput(okJson());
    expect(r.duration_ms).toBe(500);
    expect(r.media).toEqual({
      container: "wav",
      codec: "pcm_s16le",
      sample_rate_hz: 48000,
      channels: 1,
    });
  });

  it("rejects malformed / missing / hostile probe shapes", () => {
    expect(code(null)).toBe("NARRATION_AUDIO_PROBE_FAILED");
    expect(code({ streams: [] })).toBe("NARRATION_AUDIO_STREAM_MISSING");
    expect(code({ streams: [stream({}), stream({})], format: { format_name: "wav" } }))
      .toBe("NARRATION_AUDIO_STREAM_COUNT_INVALID");
    expect(
      code({
        streams: [stream({}), { codec_type: "video", codec_name: "h264" }],
        format: { format_name: "mov" },
      }),
    ).toBe("NARRATION_AUDIO_VIDEO_STREAM_PRESENT");
    expect(code({ streams: [stream({ codec_name: "" })], format: { format_name: "wav" } }))
      .toBe("NARRATION_AUDIO_CODEC_MISSING");
    expect(code({ streams: [stream({})], format: {} }))
      .toBe("NARRATION_AUDIO_CONTAINER_MISSING");
    expect(code({ streams: [stream({ duration: "N/A" })], format: { format_name: "wav" } }))
      .toBe("NARRATION_AUDIO_DURATION_INVALID");
    expect(
      code({ streams: [stream({ duration: undefined })], format: { format_name: "wav", duration: "x" } }),
    ).toBe("NARRATION_AUDIO_DURATION_INVALID");
    expect(
      code({ streams: [stream({ duration: undefined })], format: { format_name: "wav", duration: "2.5" } }),
    ).toBe("OK"); // format.duration fallback
    expect(code({ streams: [stream({ sample_rate: "N/A" })], format: { format_name: "wav" } }))
      .toBe("NARRATION_AUDIO_SAMPLE_RATE_INVALID");
    expect(code({ streams: [stream({ channels: 0 })], format: { format_name: "wav" } }))
      .toBe("NARRATION_AUDIO_CHANNELS_INVALID");
    expect(code({ streams: [stream({ channels: 99 })], format: { format_name: "wav" } }))
      .toBe("NARRATION_AUDIO_CHANNELS_INVALID");
  });
});

describe("audio attachment: file identity (no ffprobe needed)", () => {
  it("streaming sha256: rename/copy/mtime keep identity, byte mutation breaks it", async () => {
    const d = tmpDir("hash");
    const a = join(d, "voice.wav");
    writeWav(a, { seconds: 0.25 });
    const h1 = await hashFileSha256(a);
    // rename
    const b = join(d, "narration-final.wav");
    renameSync(a, b);
    expect(await hashFileSha256(b)).toBe(h1);
    // copy to different dir
    const d2 = tmpDir("hash2");
    const c = join(d2, "copy.wav");
    copyFileSync(b, c);
    expect(await hashFileSha256(c)).toBe(h1);
    // mtime change
    const t = new Date(statSync(c).mtimeMs + 60_000);
    utimesSync(c, t, t);
    expect(await hashFileSha256(c)).toBe(h1);
    // byte mutation
    const raw = readFileSync(c);
    raw[50]! ^= 0xff;
    writeFileSync(c, raw);
    expect(await hashFileSha256(c)).not.toBe(h1);
  });
});

describe("audio attachment: early verification rejections (no ffprobe)", () => {
  it("scene mismatch rejects before any probing", async () => {
    const a = baseAttachment({ scene_id: "scene-other" });
    await expect(
      verifyNarrationAudioAttachment(a, baseTiming(), "x", ""),
    ).rejects.toMatchObject({
      issues: [{ code: "NARRATION_AUDIO_SCENE_MISMATCH" }],
    });
  });

  it("timing hash mismatch: 1 ms change in NarrationTiming rejects", async () => {
    const a = baseAttachment();
    const mutated = baseTiming({ duration_ms: 501 });
    await expect(
      verifyNarrationAudioAttachment(a, mutated, "x", ""),
    ).rejects.toMatchObject({
      issues: [{ code: "NARRATION_AUDIO_TIMING_HASH_MISMATCH" }],
    });
  });

  it("invalid attachment shape and invalid timing reject with stable codes", async () => {
    const a = baseAttachment();
    const badShape = { ...a, media: { ...a.media, channels: 0 } };
    await expect(
      verifyNarrationAudioAttachment(badShape, baseTiming(), "x", ""),
    ).rejects.toBeInstanceOf(NarrationAudioValidationError);
    const badTiming = {
      ...baseTiming(),
      segments: [], // invalid per 8A rules
    } as unknown as NarrationTiming;
    await expect(
      verifyNarrationAudioAttachment(a, badTiming, "x", ""),
    ).rejects.toMatchObject({
      issues: [{ code: "NARRATION_AUDIO_TIMING_INVALID" }],
    });
  });
});

describe.runIf(hasFfprobe)("audio attachment: real media gate (audited ffprobe)", () => {
  it("probe deterministic WAV → create → verify → identity invariants", { timeout: 30000 }, async () => {
    const d = tmpDir("real");
    const wav = join(d, "narration.wav");
    writeWav(wav, { seconds: 0.5, tone: true });
    const timing = baseTiming({ duration_ms: 500 });

    const insp = await inspectAudio(wav);
    expect(insp.duration_ms).toBe(500);
    expect(insp.media).toEqual({
      container: "wav",
      codec: "pcm_s16le",
      sample_rate_hz: 48000,
      channels: 1,
    });

    const att = await createNarrationAudioAttachment(timing, wav, FFPROBE);
    expect(att.scene_id).toBe(timing.scene_id);
    expect(att.narration_sha256).toBe(sha256NarrationTiming(timing));
    expect(att.duration_ms).toBe(500);
    const v = await verifyNarrationAudioAttachment(att, timing, wav, FFPROBE);
    expect(v.duration.status).toBe("MATCH");

    // copy + rename keep identity
    const wav2 = join(tmpDir("real2"), "moved.dat"); // spoof extension
    copyFileSync(wav, wav2);
    const att2 = await createNarrationAudioAttachment(timing, wav2, FFPROBE);
    expect(att2).toEqual(att);
    expect(
      canonicalizeNarrationAudioAttachment(att2),
    ).toBe(canonicalizeNarrationAudioAttachment(att));

    // mtime independence
    const t = new Date(statSync(wav).mtimeMs + 90_000);
    utimesSync(wav, t, t);
    await verifyNarrationAudioAttachment(att, timing, wav, FFPROBE);

    // byte mutation → FILE_HASH_MISMATCH
    const raw = readFileSync(wav);
    raw[100]! ^= 0xff;
    writeFileSync(wav, raw);
    await expect(
      verifyNarrationAudioAttachment(att, timing, wav, FFPROBE),
    ).rejects.toMatchObject({
      issues: [{ code: "NARRATION_AUDIO_FILE_HASH_MISMATCH" }],
    });
  });

  it("duration statuses against a real file", { timeout: 30000 }, async () => {
    const d = tmpDir("dur");
    const wav = join(d, "a.wav");
    writeWav(wav, { seconds: 0.5 });
    const att = await createNarrationAudioAttachment(
      baseTiming({ duration_ms: 550 }), // within 100ms tolerance
      wav,
      FFPROBE,
    );
    const v = await verifyNarrationAudioAttachment(
      att,
      baseTiming({ duration_ms: 550 }),
      wav,
      FFPROBE,
    );
    expect(v.duration.status).toBe("WITHIN_TOLERANCE");
    expect(v.duration.difference_ms).toBe(-50);
    // MISMATCH: attachment pinned to an 800 ms timing against 500 ms audio.
    const timing800 = baseTiming({
      duration_ms: 800,
      segments: [{ id: "beat-001", start_ms: 0, end_ms: 800 }],
    });
    const attLong = await createNarrationAudioAttachment(timing800, wav, FFPROBE);
    await expect(
      verifyNarrationAudioAttachment(attLong, timing800, wav, FFPROBE),
    ).rejects.toMatchObject({
      issues: [{ code: "NARRATION_AUDIO_DURATION_MISMATCH" }],
    });
  });

  it("non-media bytes reject with a sanitized PROBE_FAILED", async () => {
    const d = tmpDir("spoof");
    const fake = join(d, "fake.wav");
    writeFileSync(fake, "this is not media at all");
    try {
      await createNarrationAudioAttachment(baseTiming(), fake, FFPROBE);
      expect.unreachable();
    } catch (e) {
      expect(issueCodes(e)).toContain("NARRATION_AUDIO_PROBE_FAILED");
      expect(String(e)).not.toContain(d);
      expect(String(e)).not.toContain("fake.wav");
    }
  });
});

async function inspectAudio(path: string) {
  const m = await import("../src/index.js");
  return m.inspectNarrationAudio(path, FFPROBE);
}
