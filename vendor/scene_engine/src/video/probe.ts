/**
 * ffprobe contract validation for encoded MP4 output.
 * Verifies the stream/container contract: h264, yuv420p, video-only,
 * exact geometry, exact CFR rate, exact frame count, expected duration.
 */

import { runProcess } from "./ffmpeg-tool.js";
import { VideoError } from "./errors.js";

export interface VideoProbe {
  codec: string;
  pixFmt: string;
  width: number;
  height: number;
  /** Rational string e.g. "30/1". */
  avgFrameRate: string;
  /** Frames decoded by -count_frames. */
  frames: number;
  durationSec: number;
  videoStreams: number;
  audioStreams: number;
  sar?: string;
  colorSpace?: string;
}

interface ProbeJson {
  streams?: Array<{
    codec_type?: string;
    codec_name?: string;
    pix_fmt?: string;
    width?: number;
    height?: number;
    avg_frame_rate?: string;
    r_frame_rate?: string;
    nb_read_frames?: string;
    duration?: string;
    sample_aspect_ratio?: string;
    color_space?: string;
  }>;
  format?: { duration?: string };
}

function rationalToFps(r: string | undefined): number | undefined {
  if (!r) return undefined;
  const [a, b] = r.split("/").map(Number);
  if (!a || !b) return undefined;
  return a / b;
}

export async function probeVideo(
  ffprobePath: string,
  file: string,
  opts: { timeoutMs?: number } = {},
): Promise<VideoProbe> {
  const res = await runProcess(
    ffprobePath,
    [
      "-hide_banner", "-v", "error", "-count_frames",
      "-show_entries",
      "stream=codec_type,codec_name,pix_fmt,width,height,r_frame_rate,avg_frame_rate,nb_read_frames,duration,sample_aspect_ratio,color_space:format=duration,format_name",
      "-of", "json", file,
    ],
    { timeoutMs: opts.timeoutMs ?? 120000 },
  );
  if (res.code !== 0) {
    throw new VideoError(
      "VIDEO_PROBE_FAILED", "probe",
      "ffprobe could not read the encoded output.");
  }
  let j: ProbeJson;
  try {
    j = JSON.parse(res.stdout) as ProbeJson;
  } catch {
    throw new VideoError("VIDEO_PROBE_FAILED", "parse", "ffprobe returned unparseable JSON.");
  }
  const streams = j.streams ?? [];
  const v = streams.filter((s) => s.codec_type === "video");
  const a = streams.filter((s) => s.codec_type === "audio");
  const s = v[0];
  if (!s) throw new VideoError("VIDEO_PROBE_FAILED", "video", "No video stream in output.");
  const frames = Number(s.nb_read_frames ?? "0");
  const dur = Number(s.duration ?? j.format?.duration ?? "0");
  return {
    codec: s.codec_name ?? "",
    pixFmt: s.pix_fmt ?? "",
    width: s.width ?? 0,
    height: s.height ?? 0,
    avgFrameRate: s.avg_frame_rate ?? "",
    frames,
    durationSec: dur,
    videoStreams: v.length,
    audioStreams: a.length,
    ...(s.sample_aspect_ratio ? { sar: s.sample_aspect_ratio } : {}),
    ...(s.color_space ? { colorSpace: s.color_space } : {}),
  };
}

/** Assert the probed output matches the sequence contract. Fail closed. */
export function assertProbeContract(
  probe: VideoProbe,
  expected: { fps: number; width: number; height: number; totalFrames: number },
): void {
  const bad = (ctx: string, msg: string) => {
    throw new VideoError("VIDEO_CONTRACT_VIOLATION", ctx, msg);
  };
  if (probe.videoStreams !== 1) bad("streams", `expected 1 video stream, got ${probe.videoStreams}`);
  if (probe.audioStreams !== 0) bad("streams", `expected 0 audio streams, got ${probe.audioStreams}`);
  if (probe.codec !== "h264") bad("codec", `expected h264, got ${probe.codec}`);
  if (probe.pixFmt !== "yuv420p") bad("pix_fmt", `expected yuv420p, got ${probe.pixFmt}`);
  if (probe.width !== expected.width || probe.height !== expected.height) {
    bad("geometry", `${probe.width}x${probe.height} != ${expected.width}x${expected.height}`);
  }
  const fps = rationalToFps(probe.avgFrameRate);
  if (fps === undefined || Math.abs(fps - expected.fps) > 0.001) {
    bad("fps", `expected ${expected.fps}, got ${probe.avgFrameRate}`);
  }
  if (probe.frames !== expected.totalFrames) {
    bad("frames", `expected ${expected.totalFrames} decoded frames, got ${probe.frames}`);
  }
  const expectedDur = expected.totalFrames / expected.fps;
  if (Math.abs(probe.durationSec - expectedDur) > 0.05) {
    bad("duration", `expected ~${expectedDur}s, got ${probe.durationSec}s`);
  }
}
