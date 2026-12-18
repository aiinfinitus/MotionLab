"""
Fase 9B2 — Render final com narração persistida de pacote.

Cobre: gate de integridade de render (SHA-256 dos bytes do áudio +
cadeia timing↔attachment), modelo temporal (áudio em lead_in, vídeo
autoridade de duração, tail hold), cues temporizados (words Edge-style
agrupadas / segmentos Kokoro-style sem fabricar palavras), budgets de
fronteira por cena nas transições, sanitização de erro e binding da
narração no endpoint de render.

Testes de mídia são poucos e pequenos (320x240, poucos segundos) —
a maioria das verificações é pura ou usa ffprobe leve. Fixtures de
áudio são WAV PCM16 sintetizados em Python puro (convenção 9B1).
"""

import atexit
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from slide_render.exceptions import FFmpegError  # noqa: E402
from slide_render.models import (  # noqa: E402
    SlideVideoRenderSettings,
    VideoScene,
)
from slide_render.scene_renderer import (  # noqa: E402
    _render_narrated_timing,
    _verify_narration_integrity,
    render_scene,
)
from slide_render.subtitles import (  # noqa: E402
    MAX_BLOCK_CHARS,
    SubtitleCue,
    build_timed_cues,
)
from slide_render.transitions import (  # noqa: E402
    compute_audio_boundary_trims,
)
from utils.ffmpeg_resolver import get_ffmpeg_path  # noqa: E402


# ── Helpers de fixture (convenção 9B1) ──────────────────────────────

def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _canonical_sha(doc):
    return hashlib.sha256(json.dumps(
        doc, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False).encode("utf-8")).hexdigest()


def _gen_wav(path, duration=1.0, freq=440, rate=24000):
    """WAV PCM16 mono sintetizado em Python puro — sem spawn de ffmpeg."""
    import math
    import struct
    n = int(rate * duration)
    data = bytearray()
    for i in range(n):
        v = int(12000 * math.sin(2 * math.pi * freq * i / rate))
        data += struct.pack("<h", v)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVE")
        f.write(b"fmt " + struct.pack("<IHHIIHH",
                                      16, 1, 1, rate, rate * 2, 2, 16))
        f.write(b"data" + struct.pack("<I", len(data)))
        f.write(bytes(data))
    return path


def _gen_video(path, duration=1.0, width=320, height=240, fps=30):
    ffmpeg = get_ffmpeg_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cmd = [
        ffmpeg, "-y", "-f", "lavfi", "-i",
        f"testsrc=duration={duration}:size={width}x{height}:rate={fps}:decimals=2",
        "-pix_fmt", "yuv420p", "-c:v", "libx264", "-t", str(duration), path,
    ]
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg fixture failed: {proc.stderr.decode()}")
    return path


def _timing_doc(scene_id, duration_ms, words=None, text="Hello world",
                language="en-US", segments=None):
    if segments is None:
        seg = {"id": "seg-1", "start_ms": 0, "end_ms": duration_ms,
               "text": text}
        if words is not None:
            seg["words"] = words
        segments = [seg]
    return {
        "format": "ASMNarrationTiming",
        "version": 1,
        "scene_id": scene_id,
        "duration_ms": duration_ms,
        "language": language,
        "source": "tts",
        "segments": segments,
    }


def _attachment_doc(scene_id, timing, audio_path, duration_ms):
    return {
        "format": "ASMNarrationAudioAttachment",
        "version": 1,
        "scene_id": scene_id,
        "narration_sha256": _canonical_sha(timing),
        "audio_sha256": _sha256_file(audio_path),
        "duration_ms": duration_ms,
        "media": {
            "container": "wav",
            "codec": "pcm_s16le",
            "sample_rate_hz": 24000,
            "channels": 1,
        },
    }


def _narration_block(scene_id, timing, attachment,
                     lead_in_ms=0, tail_hold_ms=0):
    return {
        "scene_id": scene_id,
        "lead_in_ms": lead_in_ms,
        "tail_hold_ms": tail_hold_ms,
        "timing": timing,
        "attachment": attachment,
    }


def _probe_stub(duration, fps=30.0):
    return {"video_duration_sec": duration, "duration_sec": duration,
            "fps": fps, "has_audio": False}


_MEDIA_DIR = tempfile.mkdtemp(prefix="asp9b2-media-")
_MEDIA_CACHE = {}
atexit.register(lambda: shutil.rmtree(_MEDIA_DIR, ignore_errors=True))


def _cached_wav(duration, freq=440):
    key = ("wav", round(duration, 3), freq)
    if key not in _MEDIA_CACHE:
        _MEDIA_CACHE[key] = _gen_wav(
            os.path.join(_MEDIA_DIR, f"wav-{key[1]}-{freq}.wav"),
            duration=duration, freq=freq)
    return _MEDIA_CACHE[key]


def _cached_video(duration, fps=30):
    key = ("mp4", round(duration, 3), fps)
    if key not in _MEDIA_CACHE:
        _MEDIA_CACHE[key] = _gen_video(
            os.path.join(_MEDIA_DIR, f"vid-{key[1]}-{fps}.mp4"),
            duration=duration, fps=fps)
    return _MEDIA_CACHE[key]


def _narrated_scene(tmpdir, scene_id="scene-001", audio_dur=1.0,
                    lead_in_ms=0, tail_hold_ms=0, words=None,
                    text="Hello world", language="en-US",
                    settings=None, fps=30):
    """
    Monta VideoScene narrada consistente: vídeo = lead + áudio + tail,
    timing/attachment coerentes com o WAV real.
    """
    audio = os.path.join(tmpdir, f"{scene_id}.audio.wav")
    shutil.copy2(_cached_wav(audio_dur), audio)
    duration_ms = int(round(audio_dur * 1000))
    timing = _timing_doc(scene_id, duration_ms, words=words,
                         text=text, language=language)
    attach = _attachment_doc(scene_id, timing, audio, duration_ms)
    video_dur = lead_in_ms / 1000 + audio_dur + tail_hold_ms / 1000
    video = os.path.join(tmpdir, f"{scene_id}.mp4")
    shutil.copy2(_cached_video(video_dur, fps=fps), video)
    scene = VideoScene(
        id=scene_id, order=1,
        source_video_path=video,
        narration_audio_path=audio,
        use_imported_audio=True,
        narration=_narration_block(
            scene_id, timing, attach, lead_in_ms, tail_hold_ms),
    )
    return scene, timing, attach


def _silence_bounds(path):
    """
    silencedetect no áudio do vídeo: (fim do silêncio inicial,
    início do silêncio final) ≈ (start, end) da narração.
    """
    ffmpeg = get_ffmpeg_path()
    cmd = [ffmpeg, "-i", path, "-af",
           "silencedetect=n=-40dB:d=0.05", "-f", "null", "-"]
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, timeout=60)
    log = proc.stderr or ""
    ends = [float(m) for m in
            re.findall(r"silence_end:\s*([0-9.]+)", log)]
    starts = [float(m) for m in
              re.findall(r"silence_start:\s*([0-9.]+)", log)]
    # Fala começa no fim do silêncio inicial; se o primeiro silêncio
    # detectado não começa em ~0, não há silêncio inicial → som em t=0.
    if starts and starts[0] <= 0.02 and ends:
        first_sound = ends[0]
    else:
        first_sound = 0.0
    last_sound = starts[-1] if starts else None
    return first_sound, last_sound


class _Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.mkdtemp(prefix="asp9b2-")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def setUp(self):
        self.work = tempfile.mkdtemp(dir=self.tmpdir)


# ── Cues temporizados (puro) ────────────────────────────────────────

class TestTimedCues(_Base):
    """build_timed_cues: words→grupos, segmentos→cues, offset lead_in."""

    def test_segment_only_one_cue_per_segment(self):
        timing = _timing_doc("scene-001", 3000, segments=[
            {"id": "s1", "start_ms": 0, "end_ms": 1500,
             "text": "Primeira frase."},
            {"id": "s2", "start_ms": 1500, "end_ms": 3000,
             "text": "Segunda frase."},
        ])
        cues = build_timed_cues(timing, offset_sec=0.5)
        self.assertEqual(len(cues), 2)
        self.assertAlmostEqual(cues[0].start_sec, 0.5)
        self.assertAlmostEqual(cues[0].end_sec, 2.0)
        self.assertEqual(cues[0].text, "Primeira frase.")
        self.assertAlmostEqual(cues[1].start_sec, 2.0)
        self.assertAlmostEqual(cues[1].end_sec, 3.5)

    def test_words_grouped_not_one_per_word(self):
        words = [
            {"text": "a", "start_ms": 0, "end_ms": 300},
            {"text": "b", "start_ms": 300, "end_ms": 600},
            {"text": "c", "start_ms": 600, "end_ms": 900},
        ]
        timing = _timing_doc("scene-001", 900, words=words)
        cues = build_timed_cues(timing, offset_sec=0.0)
        self.assertEqual(len(cues), 1)
        self.assertEqual(cues[0].text, "a b c")
        self.assertAlmostEqual(cues[0].start_sec, 0.0)
        self.assertAlmostEqual(cues[0].end_sec, 0.9)

    def test_word_grouping_respects_block_limit(self):
        """Exceder MAX_BLOCK_CHARS quebra em cue novo com timing real."""
        wtext = "x" * (MAX_BLOCK_CHARS - 10)
        words = [
            {"text": wtext, "start_ms": 0, "end_ms": 1000},
            {"text": wtext, "start_ms": 1000, "end_ms": 2000},
        ]
        timing = _timing_doc("scene-001", 2000, words=words)
        cues = build_timed_cues(timing, offset_sec=0.0)
        self.assertEqual(len(cues), 2)
        self.assertAlmostEqual(cues[0].start_sec, 0.0)
        self.assertAlmostEqual(cues[0].end_sec, 1.0)
        self.assertAlmostEqual(cues[1].start_sec, 1.0)
        self.assertAlmostEqual(cues[1].end_sec, 2.0)

    def test_word_timing_preserved_exactly(self):
        """Cue cobre primeiro start → último end, sem re-estimativa."""
        words = [
            {"text": "olá", "start_ms": 123, "end_ms": 456},
            {"text": "mundo", "start_ms": 500, "end_ms": 890},
        ]
        timing = _timing_doc("scene-001", 1000, words=words)
        cues = build_timed_cues(timing, offset_sec=1.25)
        self.assertEqual(len(cues), 1)
        self.assertAlmostEqual(cues[0].start_sec, 1.373)
        self.assertAlmostEqual(cues[0].end_sec, 2.14)

    def test_no_fabricated_words(self):
        """Segmento sem words → cue do segmento; words nunca criados."""
        timing = _timing_doc("scene-001", 2000, text="Frase inteira.")
        cues = build_timed_cues(timing, offset_sec=0.0)
        self.assertEqual(len(cues), 1)
        self.assertEqual(cues[0].text, "Frase inteira.")

    def test_empty_timing_no_cues(self):
        self.assertEqual(build_timed_cues({}, 0.0), [])
        self.assertEqual(build_timed_cues({"segments": []}, 0.0), [])

    def test_determinism(self):
        words = [
            {"text": "a", "start_ms": 0, "end_ms": 200},
            {"text": "b", "start_ms": 200, "end_ms": 400},
        ]
        timing = _timing_doc("scene-001", 400, words=words)
        a = build_timed_cues(timing, 0.3)
        b = build_timed_cues(timing, 0.3)
        self.assertEqual(a, b)

    def test_ptbr_unicode_preserved(self):
        timing = _timing_doc(
            "scene-001", 1000, text="Ação — coração, não há problema!",
            language="pt-BR")
        cues = build_timed_cues(timing, 0.0)
        self.assertEqual(cues[0].text, "Ação — coração, não há problema!")


# ── Budgets de fronteira por cena (puro) ────────────────────────────

class TestBoundaryBudgets(_Base):
    """Cena narrada declara lead_in/tail_hold como silêncio de fronteira."""

    def test_narrated_tail_supplies_transition(self):
        """tail_hold=400ms cobre transição de 300ms (sem invadir fala)."""
        heads, tails = compute_audio_boundary_trims(
            [("fade", 0.3)], silence_before=0.5, silence_after=0.5,
            head_budgets=[0.4, 0.2], tail_budgets=[0.4, 0.2],
        )
        self.assertAlmostEqual(tails[0], 0.3)
        self.assertAlmostEqual(heads[1], 0.0)

    def test_head_budget_from_lead_in(self):
        """Transição 500ms: tail 300 + head 200 ≤ lead_in do próximo."""
        heads, tails = compute_audio_boundary_trims(
            [("fade", 0.5)], silence_before=0.5, silence_after=0.5,
            head_budgets=[0.3, 0.25], tail_budgets=[0.3, 0.25],
        )
        self.assertAlmostEqual(tails[0], 0.3)
        self.assertAlmostEqual(heads[1], 0.2)

    def test_insufficient_lead_rejected(self):
        """Transição que excederia o lead_in do próximo → erro claro."""
        with self.assertRaises(FFmpegError):
            compute_audio_boundary_trims(
                [("fade", 0.5)], silence_before=0.5, silence_after=0.5,
                head_budgets=[0.1, 0.1], tail_budgets=[0.1, 0.1],
            )

    def test_default_budgets_preserve_legacy(self):
        """Sem budgets: comportamento idêntico ao legado."""
        heads, tails = compute_audio_boundary_trims(
            [("fade", 0.4)], silence_before=0.5, silence_after=0.5)
        self.assertAlmostEqual(tails[0], 0.4)
        self.assertAlmostEqual(heads[1], 0.0)


# ── Gate de integridade de render ───────────────────────────────────

class TestIntegrityGate(_Base):
    """_verify_narration_integrity: SHA de bytes + cadeia canônica."""

    def _scene_with(self, lead=100, tail=200, audio_dur=0.8):
        audio = _gen_wav(os.path.join(self.work, "n.wav"), audio_dur)
        timing = _timing_doc("scene-001", int(round(audio_dur * 1000)))
        attach = _attachment_doc("scene-001", timing, audio,
                                 int(round(audio_dur * 1000)))
        scene = VideoScene(
            id="scene-001", order=1,
            source_video_path=os.path.join(self.work, "v.mp4"),
            narration_audio_path=audio, use_imported_audio=True,
            narration=_narration_block("scene-001", timing, attach,
                                       lead, tail),
        )
        return scene, timing, attach, audio

    def test_valid_block_passes(self):
        scene, timing, attach, _ = self._scene_with()
        block = _verify_narration_integrity(scene)
        self.assertEqual(block["scene_id"], "scene-001")
        self.assertEqual(block["lead_in_ms"], 100)
        self.assertEqual(block["tail_hold_ms"], 200)

    def test_corrupt_audio_rejected(self):
        scene, _, _, audio = self._scene_with()
        with open(audio, "ab") as f:
            f.write(b"corruption")
        with self.assertRaises(FFmpegError) as ctx:
            _verify_narration_integrity(scene)
        # Sanitização: sem path absoluto na mensagem
        self.assertNotIn(self.work.replace(os.sep, "/"),
                         str(ctx.exception).replace(os.sep, "/"))

    def test_tampered_timing_rejected(self):
        scene, timing, _, _ = self._scene_with()
        timing["segments"][0]["text"] = "tampered text"
        with self.assertRaises(FFmpegError):
            _verify_narration_integrity(scene)

    def test_tampered_attachment_sha_rejected(self):
        scene, _, attach, _ = self._scene_with()
        attach["audio_sha256"] = "0" * 64
        with self.assertRaises(FFmpegError):
            _verify_narration_integrity(scene)

    def test_missing_audio_rejected(self):
        scene, _, _, audio = self._scene_with()
        os.remove(audio)
        with self.assertRaises(FFmpegError) as ctx:
            _verify_narration_integrity(scene)
        self.assertNotIn(self.work.replace(os.sep, "/"),
                         str(ctx.exception).replace(os.sep, "/"))

    def test_malformed_block_rejected(self):
        scene = VideoScene(id="s1", order=1, source_video_path="x",
                           narration_audio_path="y",
                           narration={"bad": True})
        with self.assertRaises(FFmpegError):
            _verify_narration_integrity(scene)


# ── Modelo temporal narrado (parcialmente puro) ─────────────────────

class TestNarratedTiming(_Base):
    """_render_narrated_timing: validações sem spawn de FFmpeg."""

    def _settings(self):
        return SlideVideoRenderSettings(normalize_narration=False)

    def test_video_duration_mismatch_rejected(self):
        scene, timing, attach, _ = TestIntegrityGate._scene_with(self)
        narr = _narration_block("scene-001", timing, attach, 100, 200)
        scene.narration = narr
        probe = _probe_stub(duration=9.9)  # ≠ 0.1+0.8+0.2=1.1
        with mock.patch(
                "slide_render.scene_renderer._build_final_audio",
                return_value="x"):
            with self.assertRaises(FFmpegError):
                _render_narrated_timing(
                    scene, self._settings(), self.work, probe, narr)

    def test_video_within_frame_tolerance(self):
        scene, timing, attach, _ = TestIntegrityGate._scene_with(self)
        narr = _narration_block("scene-001", timing, attach, 100, 200)
        scene.narration = narr
        expected = 0.1 + 0.8 + 0.2
        probe = _probe_stub(duration=expected + 0.02)  # ~meio frame @30
        with mock.patch(
                "slide_render.scene_renderer.get_audio_duration",
                return_value=0.8), mock.patch(
                "slide_render.scene_renderer._build_final_audio",
                return_value="final.mp3") as m_audio:
            target, out = _render_narrated_timing(
                scene, self._settings(), self.work, probe, narr)
        self.assertAlmostEqual(target, expected + 0.02)
        self.assertEqual(out, "final.mp3")
        # Áudio posicionado em lead_in (0.1s), não em silence_before
        _, kwargs = m_audio.call_args
        self.assertAlmostEqual(kwargs["before_sec"], 0.1)
        self.assertAlmostEqual(kwargs["after_sec"], 0.22, places=2)

    def test_audio_duration_mismatch_rejected(self):
        scene, timing, attach, _ = TestIntegrityGate._scene_with(self)
        narr = _narration_block("scene-001", timing, attach, 100, 200)
        probe = _probe_stub(duration=1.1)
        with mock.patch(
                "slide_render.scene_renderer.get_audio_duration",
                return_value=1.6):  # diverge de timing 0.8
            with self.assertRaises(FFmpegError):
                _render_narrated_timing(
                    scene, self._settings(), self.work, probe, narr)

    def test_no_loudnorm_when_disabled(self):
        scene, timing, attach, _ = TestIntegrityGate._scene_with(self)
        narr = _narration_block("scene-001", timing, attach, 0, 0)
        probe = _probe_stub(duration=0.8)
        with mock.patch(
                "slide_render.scene_renderer.get_audio_duration",
                return_value=0.8), mock.patch(
                "slide_render.scene_renderer._apply_loudnorm") as m_ln, \
                mock.patch(
                "slide_render.scene_renderer._build_final_audio",
                return_value="f"):
            _render_narrated_timing(
                scene, self._settings(), self.work, probe, narr)
        m_ln.assert_not_called()

    def test_trim_trailing_silence_never_applied(self):
        """Timing é autoridade: trim de silêncio não roda em narrada."""
        scene, timing, attach, _ = TestIntegrityGate._scene_with(self)
        narr = _narration_block("scene-001", timing, attach, 0, 0)
        probe = _probe_stub(duration=0.8)
        settings = SlideVideoRenderSettings(
            normalize_narration=False, trim_trailing_silence=True)
        with mock.patch(
                "slide_render.scene_renderer.get_audio_duration",
                return_value=0.8), mock.patch(
                "slide_render.scene_renderer._trim_trailing_silence"
                ) as m_trim, mock.patch(
                "slide_render.scene_renderer._build_final_audio",
                return_value="f"):
            _render_narrated_timing(scene, settings, self.work, probe, narr)
        m_trim.assert_not_called()


# ── Integração real (poucos FFmpeg) ─────────────────────────────────

class TestNarratedRenderIntegration(_Base):
    """render_scene real: offset, duração, legendas, falhas claras."""

    def _settings(self, subtitles=False):
        return SlideVideoRenderSettings(
            width=320, height=240, fps=30,
            normalize_narration=False, trim_trailing_silence=False,
            subtitles_enabled=subtitles,
        )

    def test_narrated_scene_audio_offset(self):
        """Narração começa em lead_in e termina em lead+domínio."""
        scene, timing, _ = _narrated_scene(
            self.work, lead_in_ms=400, tail_hold_ms=300,
            audio_dur=1.0)
        render_scene(scene, self.work, self._settings())
        out = scene.rendered_video_path
        self.assertTrue(os.path.isfile(out))
        start, end = _silence_bounds(out)
        self.assertAlmostEqual(start, 0.4, delta=0.10)
        self.assertIsNotNone(end)
        self.assertAlmostEqual(end, 1.4, delta=0.12)
        from slide_render.media_probe import probe_media
        probe = probe_media(out)
        self.assertAlmostEqual(probe["duration_sec"], 1.7, delta=0.15)
        self.assertTrue(probe["has_audio"])

    def test_narrated_no_lead_starts_at_zero(self):
        scene, _, _ = _narrated_scene(
            self.work, lead_in_ms=0, tail_hold_ms=200, audio_dur=1.0)
        render_scene(scene, self.work, self._settings())
        start, _ = _silence_bounds(scene.rendered_video_path)
        self.assertLess(start, 0.15)

    def test_narrated_scene_captions_on(self):
        """Legendas do timing queimadas: render OK + .ass gerou cues."""
        words = [
            {"text": "Olá", "start_ms": 50, "end_ms": 400},
            {"text": "mundo", "start_ms": 450, "end_ms": 900},
        ]
        scene, timing, _ = _narrated_scene(
            self.work, lead_in_ms=300, tail_hold_ms=200,
            audio_dur=1.0, words=words, language="pt-BR")
        render_scene(scene, self.work, self._settings(subtitles=True))
        self.assertTrue(os.path.isfile(scene.rendered_video_path))
        # Cues gerados do timing com offset de lead_in
        cues = build_timed_cues(timing, offset_sec=0.3)
        self.assertEqual(len(cues), 1)
        self.assertEqual(cues[0].text, "Olá mundo")
        self.assertAlmostEqual(cues[0].start_sec, 0.35)
        self.assertAlmostEqual(cues[0].end_sec, 1.2)

    def test_narrated_scene_captions_off(self):
        """Captions off: narração renderiza, sem .ass residual."""
        scene, _, _ = _narrated_scene(
            self.work, lead_in_ms=100, tail_hold_ms=100, audio_dur=0.8)
        render_scene(scene, self.work, self._settings(subtitles=False))
        self.assertTrue(os.path.isfile(scene.rendered_video_path))
        self.assertFalse(
            [f for f in os.listdir(self.work) if f.endswith(".ass")])

    def test_corrupt_audio_blocks_render(self):
        """Bytes do áudio alterados → render recusa antes do FFmpeg."""
        scene, timing, _ = _narrated_scene(
            self.work, lead_in_ms=0, tail_hold_ms=100, audio_dur=0.8)
        audio = scene.narration_audio_path
        with open(audio, "ab") as f:
            f.write(b"corrupt")
        with self.assertRaises(FFmpegError):
            render_scene(scene, self.work, self._settings())

    def test_tampered_timing_blocks_render(self):
        scene, timing, _ = _narrated_scene(
            self.work, lead_in_ms=0, tail_hold_ms=100, audio_dur=0.8)
        scene.narration["timing"]["segments"][0]["text"] = "outra"
        with self.assertRaises(FFmpegError):
            render_scene(scene, self.work, self._settings())

    def test_missing_audio_blocks_render(self):
        scene, _, _ = _narrated_scene(
            self.work, lead_in_ms=0, tail_hold_ms=100, audio_dur=0.8)
        os.remove(scene.narration_audio_path)
        with self.assertRaises(FFmpegError):
            render_scene(scene, self.work, self._settings())

    def test_no_tts_invoked(self):
        """Cena narrada nunca chama o caminho de TTS."""
        scene, _, _ = _narrated_scene(
            self.work, lead_in_ms=100, tail_hold_ms=100, audio_dur=0.8)
        with mock.patch(
                "slide_render.scene_renderer.generate_tts_audio"
                ) as m_tts:
            render_scene(scene, self.work, self._settings())
        m_tts.assert_not_called()

    def test_narration_plus_original_audio_rejected(self):
        scene, _, _ = _narrated_scene(
            self.work, lead_in_ms=0, tail_hold_ms=100, audio_dur=0.8)
        scene.keep_original_audio = True
        with self.assertRaises(FFmpegError):
            render_scene(scene, self.work, self._settings())


# ── Endpoint de render: binding da narração ─────────────────────────

class TestRenderEndpointBinding(unittest.TestCase):
    """POST /api/slide-video/render aceita e valida scene.narration."""

    @classmethod
    def setUpClass(cls):
        import app_desktop
        cls.app_module = app_desktop
        cls.client = app_desktop.app.test_client()
        app_desktop.app.testing = True
        cls.fixtures = tempfile.mkdtemp(prefix="asp9b2-ep-")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.fixtures, ignore_errors=True)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(dir=self.fixtures)
        self.uploads = os.path.join(self.tmp, "uploads")
        os.makedirs(self.uploads)
        import slide_project.paths as sp_paths
        import app_desktop
        self._patches = [
            mock.patch.object(sp_paths, "UPLOADS_DIR", self.uploads),
            mock.patch.object(app_desktop, "UPLOADS_DIR", self.uploads),
        ]
        for p in self._patches:
            p.start()
        self.addCleanup(self._stop)
        self.video = _gen_video(os.path.join(self.uploads, "v.mp4"), 1.8)
        self.audio = _gen_wav(os.path.join(self.uploads, "a.wav"), 1.0)
        timing = _timing_doc("scene-001", 1000)
        attach = _attachment_doc("scene-001", timing, self.audio, 1000)
        self.narr = _narration_block("scene-001", timing, attach,
                                     lead_in_ms=400, tail_hold_ms=300)

    def _stop(self):
        for p in self._patches:
            p.stop()

    def _payload(self, **scene_over):
        scene = {
            "id": "s1",
            "path": self.video,
            "playback_mode": "loop",
            "imported_audio_path": self.audio,
        }
        scene.update(scene_over)
        return {"scenes": [scene], "settings": {}}

    def _post(self, payload):
        with mock.patch.object(
                self.app_module.job_manager, "enqueue",
                return_value="job-9b2") as m_enq:
            resp = self.client.post("/api/slide-video/render", json=payload)
        return resp, m_enq

    def test_narrated_scene_binds_and_enqueues(self):
        payload = self._payload(narration=self.narr)
        resp, m_enq = self._post(payload)
        self.assertEqual(resp.status_code, 200, resp.get_json())
        params = m_enq.call_args[1]["params"]
        self.assertEqual(params["scenes"][0]["narration"]["scene_id"],
                         "scene-001")
        self.assertEqual(params["scenes"][0]["narration"]["lead_in_ms"],
                         400)

    def test_narration_plus_tts_text_rejected(self):
        resp, _ = self._post(self._payload(
            narration=self.narr, narration_text="texto"))
        self.assertEqual(resp.status_code, 400)

    def test_narration_plus_original_rejected(self):
        resp, _ = self._post(self._payload(
            narration=self.narr, keep_original_audio=True))
        self.assertEqual(resp.status_code, 400)

    def test_narration_without_audio_rejected(self):
        payload = self._payload(narration=self.narr)
        payload["scenes"][0].pop("imported_audio_path")
        resp, _ = self._post(payload)
        self.assertEqual(resp.status_code, 400)

    def test_narration_corrupt_audio_rejected_at_request(self):
        with open(self.audio, "ab") as f:
            f.write(b"corrupt")
        resp, _ = self._post(self._payload(narration=self.narr))
        self.assertEqual(resp.status_code, 400)

    def test_plain_imported_audio_still_works(self):
        """Áudio importado comum (sem narration) → bind retorna None."""
        resp, m_enq = self._post(self._payload())
        self.assertEqual(resp.status_code, 200, resp.get_json())
        params = m_enq.call_args[1]["params"]
        self.assertIsNone(params["scenes"][0]["narration"])


if __name__ == "__main__":
    unittest.main()
