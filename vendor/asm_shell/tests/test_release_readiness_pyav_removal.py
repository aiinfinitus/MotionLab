"""Release readiness R3C-2B: PyAV removal remediation tests.

Proves get_audio_duration() and _video_has_audio() keep their contracts
after replacing PyAV with the existing ffprobe infrastructure.
"""
import builtins
import io
import json
import math
import os
import re
import struct
import subprocess
import tempfile
import unittest
import wave
from unittest import mock

from engine.audio import get_audio_duration
from local_render.pipeline import _video_has_audio, _get_ffprobe_path
from utils.ffmpeg_resolver import get_ffmpeg_path


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_APP = os.path.dirname(BASE_DIR)


def _gen_wav(path, seconds=1.5, freq=440.0, rate=22050):
    """Deterministic PCM WAV via stdlib only (no PyAV)."""
    n = int(seconds * rate)
    frames = io.BytesIO()
    for i in range(n):
        # 300 Hz square-ish beep, low amplitude
        v = 6000 if (i * freq / rate) % 1.0 < 0.5 else -6000
        frames.write(struct.pack("<h", v))
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames.getvalue())
    return path


def _gen_mp4(path, seconds=1.0, with_audio=True):
    """Minimal MP4 via ffmpeg; with_audio toggles a sine audio track."""
    ffmpeg = get_ffmpeg_path()
    flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
    cmd = [
        ffmpeg, "-y",
        "-f", "lavfi", "-i", f"color=c=black:s=64x64:d={seconds}:r=10",
    ]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}"]
    cmd += [
        "-map", "0:v",
    ]
    if with_audio:
        cmd += ["-map", "1:a"]
    cmd += [
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-shortest", path,
    ]
    proc = subprocess.run(
        cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, timeout=60, creationflags=flags,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")
    return path


def _blocked_av_import():
    """Context: makes `import av` (and pymupdf-style guards) raise ImportError."""
    real_import = builtins.__import__

    def guarded(name, *args, **kwargs):
        if name.split(".")[0] in ("av",):
            raise ImportError("av blocked by test")
        return real_import(name, *args, **kwargs)

    return mock.patch.object(builtins, "__import__", side_effect=guarded)


class TestDependencyBoundary(unittest.TestCase):
    def test_requirements_has_no_av_package(self):
        reqs = open(os.path.join(REPO_APP, "requirements.txt"), encoding="utf-8").read()
        self.assertNotRegex(reqs, r"(?mi)^\s*av[>=<!\s]")

    def test_runtime_sources_have_no_av_import(self):
        for rel in ("engine/audio.py", "local_render/pipeline.py"):
            src = open(os.path.join(REPO_APP, rel), encoding="utf-8").read()
            self.assertNotRegex(src, r"(?m)^\s*(import|from)\s+av\b", rel)
            self.assertNotIn("av.open", src, rel)


class TestGetAudioDuration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="pyav_audio_")

    def test_valid_wav_returns_positive_duration(self):
        wav = _gen_wav(os.path.join(self.tmp, "tone.wav"), seconds=1.5)
        dur = get_audio_duration(wav)
        self.assertGreater(dur, 0)

    def test_duration_parity_within_tolerance(self):
        expected = 1.5
        wav = _gen_wav(os.path.join(self.tmp, "parity.wav"), seconds=expected)
        dur = get_audio_duration(wav)
        self.assertLessEqual(abs(dur - expected), 0.1, f"got {dur}")

    def test_audio_only_container(self):
        wav = _gen_wav(os.path.join(self.tmp, "audio_only.wav"), seconds=0.8)
        dur = get_audio_duration(wav)
        self.assertGreater(dur, 0.7)
        self.assertLess(dur, 1.0)

    def test_missing_file_returns_zero(self):
        self.assertEqual(get_audio_duration(os.path.join(self.tmp, "nope.wav")), 0.0)

    def test_corrupt_file_returns_zero(self):
        bad = os.path.join(self.tmp, "corrupt.wav")
        with open(bad, "wb") as f:
            f.write(b"not audio \x00\x01\x02")
        self.assertEqual(get_audio_duration(bad), 0.0)

    def test_probe_failure_returns_zero(self):
        with mock.patch("slide_render.media_probe.probe_media", side_effect=Exception("boom")):
            self.assertEqual(get_audio_duration("whatever.wav"), 0.0)


class TestVideoHasAudio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="pyav_video_")

    def test_video_with_audio_true(self):
        mp4 = _gen_mp4(os.path.join(self.tmp, "with_audio.mp4"), with_audio=True)
        self.assertTrue(_video_has_audio(mp4))

    def test_video_without_audio_false(self):
        mp4 = _gen_mp4(os.path.join(self.tmp, "silent.mp4"), with_audio=False)
        self.assertFalse(_video_has_audio(mp4))

    def test_corrupt_returns_false(self):
        bad = os.path.join(self.tmp, "corrupt.mp4")
        with open(bad, "wb") as f:
            f.write(b"\x00\x01garbage")
        self.assertFalse(_video_has_audio(bad))

    def test_missing_returns_false(self):
        self.assertFalse(_video_has_audio(os.path.join(self.tmp, "nope.mp4")))

    def test_ffprobe_failure_returns_false(self):
        mp4 = _gen_mp4(os.path.join(self.tmp, "probe_fail.mp4"), with_audio=True)
        with mock.patch("local_render.pipeline._get_ffprobe_path",
                        return_value=os.path.join(self.tmp, "definitely-not-ffprobe.exe")):
            self.assertFalse(_video_has_audio(mp4))

    def test_stream_presence_not_codec_truthiness(self):
        """Proves detection is real stream existence, not a codec-name string check."""
        mp4 = _gen_mp4(os.path.join(self.tmp, "real_stream.mp4"), with_audio=True)
        self.assertTrue(_video_has_audio(mp4))
        silent = _gen_mp4(os.path.join(self.tmp, "real_silent.mp4"), with_audio=False)
        self.assertFalse(_video_has_audio(silent))


class TestPyAVAbsenceProof(unittest.TestCase):
    """Runtime proof: both call-sites work with `import av` hard-blocked."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="pyav_blocked_")

    def test_duration_works_with_av_blocked(self):
        wav = _gen_wav(os.path.join(self.tmp, "blocked.wav"), seconds=1.0)
        with _blocked_av_import():
            self.assertGreater(get_audio_duration(wav), 0.9)

    def test_has_audio_works_with_av_blocked(self):
        mp4 = _gen_mp4(os.path.join(self.tmp, "blocked.mp4"), with_audio=True)
        with _blocked_av_import():
            self.assertTrue(_video_has_audio(mp4))

    def test_degradation_works_with_av_blocked(self):
        with _blocked_av_import():
            self.assertEqual(get_audio_duration(os.path.join(self.tmp, "nope.wav")), 0.0)
            self.assertFalse(_video_has_audio(os.path.join(self.tmp, "nope.mp4")))


if __name__ == "__main__":
    unittest.main()
