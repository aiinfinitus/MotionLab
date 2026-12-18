"""
Tests da Fase 5 — Legendas e sincronização (ASS/libass).

Cobre: segmentação e timing de cues, escaping ASS e de path de filtro,
integração no render das cenas (loop/freeze_last/trim), persistência
.asmproj v2, migração v1 → v2 e limpeza de temporários.

Fixtures usam FFmpeg real com áudio importado (sine) — nenhuma dependência
de rede ou TTS.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from slide_render import scene_renderer
from slide_render.media_probe import probe_media
from slide_render.models import SlideVideoRenderSettings, VideoScene
from slide_render.subtitles import (
    MAX_BLOCK_CHARS,
    MIN_CUE_SEC,
    SubtitleCue,
    build_ass,
    build_cues,
    choose_ass_path,
    cleanup_ass_path,
    escape_ass_text,
    escape_ffmpeg_filter_path,
    split_text_blocks,
    wrap_cue_text,
    write_ass,
)
from slide_render.scene_renderer import _prepare_subtitles, render_scene
from slide_project.exceptions import (
    ProjectValidationError,
    ProjectVersionError,
)
from slide_project.migrations import CURRENT_PROJECT_VERSION, migrate_project
from slide_project.models import ProjectScene, SlideProject, AssetRef
from slide_project.serializer import (
    deserialize_project,
    project_from_client,
    project_to_client,
    project_to_json,
    serialize_project,
)
from slide_project.validator import PROJECT_FORMAT, validate_project
from utils.ffmpeg_resolver import get_ffmpeg_path


# ─────────────────────────────────────────────
# Fixtures
# ─────────────────────────────────────────────

def _gen_video(path, duration=3.0, width=640, height=360, fps=30):
    """Vídeo de fundo sólido — facilita detectar pixels de legenda."""
    ffmpeg = get_ffmpeg_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cmd = [
        ffmpeg, "-y", "-f", "lavfi", "-i",
        f"color=c=0x204080:size={width}x{height}:duration={duration}:rate={fps}",
        "-pix_fmt", "yuv420p", "-c:v", "libx264", "-t", str(duration), path,
    ]
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError("FFmpeg fixture failed: " + proc.stderr.decode())
    return path


def _gen_audio(path, duration=4.0):
    ffmpeg = get_ffmpeg_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cmd = [
        ffmpeg, "-y", "-f", "lavfi",
        "-i", f"sine=frequency=500:duration={duration}",
        "-ar", "44100", "-ac", "2", path,
    ]
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError("FFmpeg audio fixture failed")
    return path


def _extract_frame_raw(path, timestamp, output_path):
    ffmpeg = get_ffmpeg_path()
    cmd = [
        ffmpeg, "-y", "-ss", str(timestamp), "-i", path,
        "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", output_path,
    ]
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=30)
    if proc.returncode != 0:
        raise RuntimeError("Frame extraction failed")
    return output_path


def _bottom_band_differs(raw1, raw2, width=640, height=360, band=0.25):
    """True se a faixa inferior (onde ficam as legendas) difere entre frames."""
    with open(raw1, "rb") as f:
        d1 = f.read()
    with open(raw2, "rb") as f:
        d2 = f.read()
    assert len(d1) == len(d2) == width * height * 3
    start = int(height * (1 - band)) * width * 3
    diff = sum(1 for a, b in zip(d1[start:], d2[start:]) if abs(a - b) > 30)
    return diff > (width * height * band * 3) * 0.001


def _manifest_v1(**overrides):
    data = {
        "format": PROJECT_FORMAT,
        "version": 1,
        "project": {"id": uuid.uuid4().hex, "name": "Proj V1",
                    "created_at": "2024-01-01T00:00:00",
                    "updated_at": "2024-01-01T00:00:00"},
        "settings": {"normalize_narration": True, "fps": 30},
        "scenes": [{
            "id": "s1", "order": 1,
            "video": {"path": "D:/v.mp4", "path_type": "absolute",
                      "filename": "v.mp4"},
            "playback_mode": "loop", "audio_source": "tts",
            "narration_text": "Narração v1.",
            "narration_voice": "pt-BR-FranciscaNeural",
            "audio": None,
        }],
        "source_document": None, "ai": None, "storyboard": None,
        "generated_assets": [], "mira": None,
    }
    data.update(overrides)
    return data


def _assert_cue_invariants(testcase, cues, window_start, window_end):
    """Invariantes obrigatórias dos cues."""
    prev_end = None
    for c in cues:
        testcase.assertGreaterEqual(c.start_sec, window_start - 1e-9)
        testcase.assertLess(c.start_sec, c.end_sec)
        testcase.assertLessEqual(c.end_sec, window_end + 1e-9)
        if prev_end is not None:
            testcase.assertGreaterEqual(c.start_sec, prev_end - 1e-9)
        prev_end = c.end_sec
    if cues:
        testcase.assertAlmostEqual(cues[0].start_sec, window_start, places=6)
        testcase.assertAlmostEqual(cues[-1].end_sec, window_end, places=6)


# ─────────────────────────────────────────────
# 1. Segmentação e timing (puro)
# ─────────────────────────────────────────────

class TestBuildCues(unittest.TestCase):

    def test_01_empty_text(self):
        for t in (None, "", "   ", "\n\n"):
            self.assertEqual(build_cues(t, 0.0, 5.0), [])

    def test_02_zero_or_tiny_window(self):
        self.assertEqual(build_cues("Texto.", 1.0, 1.0), [])
        self.assertEqual(build_cues("Texto.", 1.0, 1.02), [])

    def test_03_short_text_single_cue(self):
        cues = build_cues("Olá mundo.", 0.0, 5.0)
        self.assertEqual(len(cues), 1)
        self.assertEqual(cues[0].text, "Olá mundo.")
        _assert_cue_invariants(self, cues, 0.0, 5.0)

    def test_04_multiple_sentences(self):
        text = "Primeira frase aqui. Segunda frase agora! Terceira também?"
        cues = build_cues(text, 0.0, 9.0)
        self.assertGreaterEqual(len(cues), 2)
        _assert_cue_invariants(self, cues, 0.0, 9.0)

    def test_05_long_text_splits_blocks(self):
        text = ("Uma frase realmente muito longa que certamente excede o "
                "limite de oitenta e quatro caracteres definido para blocos.")
        blocks = split_text_blocks(text)
        self.assertGreater(len(blocks), 1)
        for b in blocks:
            self.assertLessEqual(len(b), MAX_BLOCK_CHARS + 1)

    def test_06_unicode_preserved(self):
        text = "Operação secreta: localização do submarino — çãõ é 日本語"
        cues = build_cues(text, 0.0, 6.0)
        joined = " ".join(c.text for c in cues)
        self.assertIn("Operação", joined)
        self.assertIn("çãõ", joined)
        self.assertIn("日本語", joined)

    def test_07_short_audio_merges(self):
        # 7 frases em janela de 2s → não cabe 7*0.8 → mescla até caber
        text = "Um. Dois. Três. Quatro. Cinco. Seis. Sete."
        cues = build_cues(text, 0.0, 2.0)
        self.assertLessEqual(len(cues) * MIN_CUE_SEC, 2.0 + 1e-9)
        _assert_cue_invariants(self, cues, 0.0, 2.0)
        # todo o texto preservado após merge
        joined = " ".join(c.text for c in cues)
        for w in ("Um", "Sete"):
            self.assertIn(w, joined)

    def test_08_extremely_short_window_single_cue(self):
        cues = build_cues("Frase única cobrindo tudo.", 0.0, 0.4)
        self.assertEqual(len(cues), 1)
        _assert_cue_invariants(self, cues, 0.0, 0.4)

    def test_09_long_audio_distributes(self):
        text = "Curto. Esta é uma frase muito mais longa com mais conteúdo!"
        cues = build_cues(text, 0.0, 30.0)
        self.assertEqual(len(cues), 2)
        # cue mais longo recebe mais tempo
        self.assertGreater(
            cues[1].end_sec - cues[1].start_sec,
            cues[0].end_sec - cues[0].start_sec,
        )
        _assert_cue_invariants(self, cues, 0.0, 30.0)

    def test_10_silence_before_offset(self):
        cues = build_cues("Um. Dois.", 0.3, 4.3)
        self.assertAlmostEqual(cues[0].start_sec, 0.3, places=6)
        _assert_cue_invariants(self, cues, 0.3, 4.3)

    def test_11_no_overlap_increasing(self):
        text = " ".join(f"Frase número {i} com conteúdo." for i in range(20))
        cues = build_cues(text, 0.0, 15.0)
        _assert_cue_invariants(self, cues, 0.0, 15.0)
        for i in range(1, len(cues)):
            self.assertGreaterEqual(cues[i].start_sec, cues[i - 1].end_sec)

    def test_12_deterministic(self):
        text = "Alpha beta gamma. Delta epsilon. Zeta eta theta iota kappa."
        self.assertEqual(
            build_cues(text, 0.3, 8.8), build_cues(text, 0.3, 8.8)
        )

    def test_13_min_duration_merge_loop(self):
        # blocos muito desiguais: a menor parte proporcional ficaria < MIN
        text = "Oi. " + "palavra " * 60 + "Fim."
        cues = build_cues(text, 0.0, 5.0)
        for c in cues:
            self.assertGreater(c.end_sec - c.start_sec, 0)
        _assert_cue_invariants(self, cues, 0.0, 5.0)

    def test_14_pathological_no_spaces(self):
        text = "x" * 500
        cues = build_cues(text, 0.0, 10.0)
        self.assertGreater(len(cues), 1)
        _assert_cue_invariants(self, cues, 0.0, 10.0)

    def test_15_newline_split(self):
        cues = build_cues("Linha um\nLinha dois\nLinha três", 0.0, 6.0)
        self.assertGreaterEqual(len(cues), 2)
        _assert_cue_invariants(self, cues, 0.0, 6.0)


class TestWrap(unittest.TestCase):

    def test_16_wrap_max_two_lines(self):
        wrapped = wrap_cue_text("a " * 100)
        lines = wrapped.split("\\N")
        # máximo 2 linhas; a última absorve o excedente (input patológico)
        self.assertLessEqual(len(lines), 2)

    def test_17_wrap_short_text_single_line(self):
        self.assertEqual(wrap_cue_text("Curto."), "Curto.")


# ─────────────────────────────────────────────
# 2. Escaping ASS e paths
# ─────────────────────────────────────────────

class TestAssEscaping(unittest.TestCase):

    def test_18_override_tags_neutralized(self):
        hostile = r"{\pos(10,10)}{\an8}{\fs200}Texto"
        out = escape_ass_text(hostile)
        # nenhuma chave crua sobrevive — toda { vira \{
        import re as _re
        self.assertIsNone(_re.search(r"(?<!\\)\{", out))
        self.assertIsNone(_re.search(r"(?<!\\)\}", out))

    def test_19_backslash_controls_neutralized(self):
        out = escape_ass_text(r"literal \N and \h path C:\temp")
        # \N/\h do usuário não podem sobreviver como controle: recebem ZWSP
        self.assertIn("\\​N", out)  # \ + ZWSP + N
        self.assertIn("\\​h", out)
        self.assertIn("C:\\temp", out)

    def test_20_real_newline_becomes_intentional_break(self):
        out = escape_ass_text("linha1\nlinha2")
        self.assertEqual(out, "linha1\\Nlinha2")

    def test_21_braces_literal(self):
        out = escape_ass_text("plain {teste} braces")
        self.assertEqual(out, "plain \\{teste\\} braces")

    def test_22_escaping_empirical_render(self):
        """Hostil real: override tags não executam (frame bottom-center)."""
        tmp = tempfile.mkdtemp(prefix="asm_sub_esc_")
        try:
            cues = [SubtitleCue(0.0, 1.5, r"{\pos(10,10)}{\fs200}HUGE")]
            ass = os.path.join(tmp, "h.ass")
            write_ass(cues, ass, 640, 360)
            vf = "subtitles=" + escape_ffmpeg_filter_path(ass)
            out = os.path.join(tmp, "o.mp4")
            r = subprocess.run(
                [get_ffmpeg_path(), "-y", "-f", "lavfi", "-i",
                 "color=c=0x204080:size=640x360:duration=2:rate=10",
                 "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", out],
                capture_output=True, timeout=60,
            )
            self.assertEqual(r.returncode, 0, r.stderr.decode(errors="replace"))
            # frame no topo deve ser uniforme (pos não executou): compara
            # topo do frame com e sem legenda
            raw = os.path.join(tmp, "f.raw")
            _extract_frame_raw(out, 0.5, raw)
            with open(raw, "rb") as f:
                data = f.read()
            top = data[: 640 * 90 * 3]  # quarto superior
            # fundo uniforme 0x204080 → R=32,G=64,B=128; desvio pequeno
            diffs = sum(1 for i in range(0, len(top), 3)
                        if abs(top[i] - 32) > 20)
            self.assertEqual(diffs, 0, "override \\pos executou no topo")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestPathEscaping(unittest.TestCase):

    def test_23_windows_drive(self):
        out = escape_ffmpeg_filter_path(r"C:\tmp\sub.ass")
        self.assertTrue(out.startswith("'"))
        self.assertIn("\\:", out)
        self.assertTrue(out.endswith("'"))

    def test_24_path_with_spaces(self):
        out = escape_ffmpeg_filter_path(r"D:\meus videos\sub.ass")
        self.assertIn("meus videos", out)

    def test_25_apostrophe_staged(self):
        """Paths com ' são desviados para diretório sanitizado."""
        base = tempfile.mkdtemp(prefix="asm sub'test_")
        try:
            p = choose_ass_path(base, "scene.ass")
            self.assertNotIn("'", os.path.abspath(p))
            self.assertNotEqual(os.path.dirname(p), base)
            # cleanup remove o arquivo e o dir staged
            with open(p, "w") as f:
                f.write("x")
            cleanup_ass_path(p, base)
            self.assertFalse(os.path.exists(p))
            self.assertFalse(os.path.exists(os.path.dirname(p)))
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def test_26_normal_path_not_staged(self):
        base = tempfile.mkdtemp(prefix="asm_sub_ok_")
        try:
            p = choose_ass_path(base, "scene.ass")
            self.assertEqual(os.path.dirname(p), base)
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def test_27_cleanup_removes_ass_file(self):
        base = tempfile.mkdtemp(prefix="asm_sub_in_")
        try:
            p = os.path.join(base, "scene.ass")
            with open(p, "w") as f:
                f.write("x")
            cleanup_ass_path(p, base)
            self.assertFalse(os.path.exists(p))
        finally:
            shutil.rmtree(base, ignore_errors=True)


# ─────────────────────────────────────────────
# 3. Geração ASS
# ─────────────────────────────────────────────

class TestAssGeneration(unittest.TestCase):

    def _cues(self):
        return [SubtitleCue(0.0, 2.0, "Primeira linha."),
                SubtitleCue(2.0, 4.0, "Segunda linha.")]

    def test_28_valid_structure(self):
        ass = build_ass(self._cues(), 1920, 1080)
        for sec in ("[Script Info]", "[V4+ Styles]", "[Events]",
                    "ScriptType: v4.00+", "PlayResX: 1920", "PlayResY: 1080",
                    "Style: Default,", "Dialogue: 0,0:00:00.00"):
            self.assertIn(sec, ass)

    def test_29_utf8_bom_written(self):
        tmp = tempfile.mkdtemp(prefix="asm_ass_")
        try:
            p = os.path.join(tmp, "s.ass")
            write_ass([SubtitleCue(0, 1, "Ação çãõ")], p, 640, 360)
            with open(p, "rb") as f:
                raw = f.read()
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
            self.assertIn("Ação çãõ", raw.decode("utf-8-sig"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_30_background_styles(self):
        on = build_ass(self._cues(), 1920, 1080, background=True)
        off = build_ass(self._cues(), 1920, 1080, background=False)
        self.assertIn(",3,", on)   # BorderStyle=3 (caixa)
        self.assertIn(",1,", off)  # BorderStyle=1 (outline)
        self.assertIn("&H96000000", on)

    def test_31_sizes_scale(self):
        from slide_render.subtitles import _font_size
        for size in ("small", "medium", "large"):
            self.assertEqual(
                _font_size(size, 2160), _font_size(size, 1080) * 2)
        self.assertLess(_font_size("small", 1080), _font_size("medium", 1080))
        self.assertLess(_font_size("medium", 1080), _font_size("large", 1080))
        self.assertGreaterEqual(_font_size("small", 240), 14)  # clamp

    def test_32_dialogue_lines_match_cues(self):
        cues = self._cues()
        ass = build_ass(cues, 640, 360)
        dlg = [l for l in ass.splitlines() if l.startswith("Dialogue:")]
        self.assertEqual(len(dlg), 2)
        self.assertIn("0:00:02.00", dlg[1])


# ─────────────────────────────────────────────
# 4. Resolução de modo e janela (_prepare_subtitles)
# ─────────────────────────────────────────────

class TestPrepareSubtitles(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_p5_prep_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.scene_dir = tempfile.mkdtemp(prefix="asm_p5_scene_", dir=self.tmp)

    def _scene(self, **kw):
        kw.setdefault("id", "sc1")
        kw.setdefault("order", 1)
        kw.setdefault("source_video_path", "v.mp4")
        return VideoScene(**kw)

    def _settings(self, **kw):
        kw.setdefault("width", 640)
        kw.setdefault("height", 360)
        kw.setdefault("silence_before_sec", 0.3)
        return SlideVideoRenderSettings(**kw)

    def test_33_disabled_global_inherit_no_subs(self):
        s = self._settings(subtitles_enabled=False)
        scene = self._scene(subtitle_mode="inherit", narration_text="Texto.")
        scene.narration_duration_sec = 2.0
        self.assertIsNone(_prepare_subtitles(scene, s, self.scene_dir, 3.0))

    def test_34_enabled_inherit_uses_narration(self):
        s = self._settings(subtitles_enabled=True)
        scene = self._scene(subtitle_mode="inherit",
                            narration_text="Narração automática.")
        scene.narration_duration_sec = 2.0
        p = _prepare_subtitles(scene, s, self.scene_dir, 3.0)
        self.assertIsNotNone(p)
        with open(p, encoding="utf-8-sig") as f:
            content = f.read()
        self.assertIn("Narração automática.", content)

    def test_35_auto_without_narration_text_no_cues(self):
        s = self._settings(subtitles_enabled=True)
        scene = self._scene(subtitle_mode="auto", narration_text=None)
        scene.narration_duration_sec = 2.0
        self.assertIsNone(_prepare_subtitles(scene, s, self.scene_dir, 3.0))

    def test_36_scene_none_overrides_global(self):
        s = self._settings(subtitles_enabled=True)
        scene = self._scene(subtitle_mode="none", narration_text="Texto.")
        scene.narration_duration_sec = 2.0
        self.assertIsNone(_prepare_subtitles(scene, s, self.scene_dir, 3.0))

    def test_37_custom_without_narration_full_window(self):
        s = self._settings(subtitles_enabled=False)
        scene = self._scene(subtitle_mode="custom",
                            subtitle_text="Legenda custom.")
        scene.narration_duration_sec = None
        p = _prepare_subtitles(scene, s, self.scene_dir, 5.0)
        self.assertIsNotNone(p)
        with open(p, encoding="utf-8-sig") as f:
            content = f.read()
        # janela completa [0, 5.0] → último cue termina em 5s
        self.assertIn("0:00:05.00", content)

    def test_38_narration_window_offset(self):
        s = self._settings(subtitles_enabled=True, silence_before_sec=0.5)
        scene = self._scene(subtitle_mode="auto", narration_text="Um. Dois.")
        scene.narration_duration_sec = 3.0
        p = _prepare_subtitles(scene, s, self.scene_dir, 4.0)
        with open(p, encoding="utf-8-sig") as f:
            content = f.read()
        self.assertIn("0:00:00.50", content)   # começa no silence_before
        self.assertIn("0:00:03.50", content)   # termina antes do silence_after


# ─────────────────────────────────────────────
# 5. Render real por playback mode
# ─────────────────────────────────────────────

class TestRenderIntegration(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_p5_render_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.scene_dir = tempfile.mkdtemp(prefix="asm_p5_sc_", dir=self.tmp)
        self.video = _gen_video(os.path.join(self.tmp, f"v_{self.id()}.mp4"), 3.0)
        self.audio = _gen_audio(os.path.join(self.tmp, f"a_{self.id()}.wav"), 4.0)

    def _settings(self, **kw):
        d = dict(width=640, height=360, fps=30,
                 silence_before_sec=0.0, silence_after_sec=0.0,
                 min_scene_duration_sec=0.5,
                 normalize_narration=False, trim_trailing_silence=False,
                 subtitles_enabled=True)
        d.update(kw)
        return SlideVideoRenderSettings(**d)

    def _render(self, mode, scene_id=None, scene_dir=None, **scene_kw):
        scene = VideoScene(
            id=scene_id or f"sc_{mode}", order=1,
            source_video_path=self.video,
            narration_audio_path=self.audio,
            use_imported_audio=True,
            playback_mode=mode,
            **scene_kw,
        )
        settings = self._settings()
        captured = []
        orig = scene_renderer.run_ffmpeg

        def spy(cmd, out, **kw):
            captured.append(list(cmd))
            return orig(cmd, out, **kw)

        with mock.patch.object(scene_renderer, "run_ffmpeg", spy):
            render_scene(scene, scene_dir or self.scene_dir, settings)
        return scene, captured

    def _vf_args(self, captured):
        return [c[c.index("-vf") + 1] for c in captured if "-vf" in c]

    def test_40_loop_with_subtitle(self):
        scene, captured = self._render(
            "loop", subtitle_mode="custom",
            subtitle_text="Legenda em loop çãõ.")
        vfs = self._vf_args(captured)
        self.assertEqual(len(vfs), 1)
        self.assertIn("subtitles=", vfs[0])
        probe = probe_media(scene.rendered_video_path)
        self.assertGreaterEqual(probe["duration_sec"], 3.8)

    def test_41_freeze_last_with_subtitle(self):
        scene, captured = self._render(
            "freeze_last", subtitle_mode="custom", subtitle_text="Freeze.")
        self.assertIn("subtitles=", self._vf_args(captured)[0])
        probe = probe_media(scene.rendered_video_path)
        self.assertGreaterEqual(probe["duration_sec"], 3.8)

    def test_42_trim_with_subtitle(self):
        scene, captured = self._render(
            "trim", subtitle_mode="custom", subtitle_text="Trim.")
        self.assertIn("subtitles=", self._vf_args(captured)[0])

    def test_43_subtitles_off_no_filter(self):
        scene, captured = self._render(
            "loop", subtitle_mode="none", subtitle_text="Não deve aparecer")
        for vf in self._vf_args(captured):
            self.assertNotIn("subtitles=", vf)
        probe = probe_media(scene.rendered_video_path)
        self.assertGreaterEqual(probe["duration_sec"], 3.8)

    def test_44_auto_uses_narration_text(self):
        scene, captured = self._render(
            "loop", subtitle_mode="auto",
            narration_text="Narração para legenda.")
        self.assertIn("subtitles=", self._vf_args(captured)[0])

    def test_45_auto_no_text_no_filter(self):
        scene, captured = self._render("loop", subtitle_mode="auto")
        for vf in self._vf_args(captured):
            self.assertNotIn("subtitles=", vf)

    def test_46_ass_temp_removed(self):
        self._render("loop", subtitle_mode="custom", subtitle_text="Temp.")
        leftovers = [f for f in os.listdir(self.scene_dir)
                     if f.endswith(".ass")]
        self.assertEqual(leftovers, [])

    def test_47_subtitle_pixels_visible(self):
        """Frame do meio da narração difere na faixa inferior com legenda."""
        dir_on = tempfile.mkdtemp(prefix="asm_p5_on_", dir=self.tmp)
        dir_off = tempfile.mkdtemp(prefix="asm_p5_off_", dir=self.tmp)
        scene_on, _ = self._render(
            "loop", scene_id="sc_on", scene_dir=dir_on,
            subtitle_mode="custom",
            subtitle_text="LEGENDA VISÍVEL GRANDE")
        scene_off, _ = self._render(
            "loop", scene_id="sc_off", scene_dir=dir_off,
            subtitle_mode="none")
        f1 = os.path.join(self.scene_dir, "on.raw")
        f2 = os.path.join(self.scene_dir, "off.raw")
        _extract_frame_raw(scene_on.rendered_video_path, 2.0, f1)
        _extract_frame_raw(scene_off.rendered_video_path, 2.0, f2)
        self.assertTrue(
            _bottom_band_differs(f1, f2),
            "faixa inferior deveria diferir com legenda")

    def test_48_hostile_text_render_rc0(self):
        """Texto hostil completo não quebra o render."""
        hostile = "Texto {teste}\n{\\pos(10,10)}\n{\\an8}{\\fs200}\n" \
                  "C:\\temp\\arquivo\n“ação: çãõ é”"
        scene, captured = self._render(
            "loop", subtitle_mode="custom", subtitle_text=hostile)
        probe = probe_media(scene.rendered_video_path)
        self.assertGreaterEqual(probe["duration_sec"], 3.8)

    def test_49_multiple_scenes_independent(self):
        scene_dir2 = tempfile.mkdtemp(prefix="asm_p5_sc2_", dir=self.tmp)
        s1, c1 = self._render("loop", subtitle_mode="custom",
                              subtitle_text="Cena um.")
        scene2 = VideoScene(
            id="sc_b", order=2, source_video_path=self.video,
            narration_audio_path=self.audio, use_imported_audio=True,
            playback_mode="trim", subtitle_mode="none")
        render_scene(scene2, scene_dir2, self._settings())
        self.assertTrue(os.path.exists(s1.rendered_video_path))
        self.assertTrue(os.path.exists(scene2.rendered_video_path))


# ─────────────────────────────────────────────
# 6. Persistência .asmproj v2 e migração
# ─────────────────────────────────────────────

class TestProjectV2(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_p5_proj_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_50_current_version_is_5(self):
        self.assertEqual(CURRENT_PROJECT_VERSION, 5)

    def test_51_v1_migrates_with_subtitle_defaults(self):
        data = _manifest_v1()
        migrated = migrate_project(validate_project(data))
        self.assertEqual(migrated["version"], 5)
        st = migrated["settings"]
        self.assertEqual(st["subtitles_enabled"], False)
        self.assertEqual(st["subtitle_position"], "bottom")
        self.assertEqual(st["subtitle_size"], "medium")
        self.assertEqual(st["subtitle_background"], True)
        self.assertEqual(migrated["scenes"][0]["subtitle_mode"], "inherit")
        self.assertIsNone(migrated["scenes"][0]["subtitle_text"])

    def test_52_v1_opens_intact(self):
        p = deserialize_project(_manifest_v1())
        self.assertEqual(p.name, "Proj V1")
        self.assertEqual(p.settings["fps"], 30)
        self.assertFalse(p.settings["subtitles_enabled"])
        s = p.scenes[0]
        self.assertEqual(s.narration_text, "Narração v1.")
        self.assertEqual(s.subtitle_mode, "inherit")
        self.assertIsNone(s.subtitle_text)

    def test_53_v1_saved_becomes_v4(self):
        p = deserialize_project(_manifest_v1())
        out = serialize_project(p)
        self.assertEqual(out["version"], 5)
        self.assertIn("subtitle_mode", out["scenes"][0])

    def test_54_v2_roundtrip_preserves(self):
        p = deserialize_project(_manifest_v1())
        p.settings.update({
            "subtitles_enabled": True,
            "subtitle_size": "large",
            "subtitle_background": False,
        })
        p.scenes[0].subtitle_mode = "custom"
        p.scenes[0].subtitle_text = "Legenda personalizada ção"
        back = deserialize_project(serialize_project(p))
        self.assertTrue(back.settings["subtitles_enabled"])
        self.assertEqual(back.settings["subtitle_size"], "large")
        self.assertFalse(back.settings["subtitle_background"])
        self.assertEqual(back.scenes[0].subtitle_mode, "custom")
        self.assertEqual(back.scenes[0].subtitle_text,
                         "Legenda personalizada ção")

    def test_55_future_version_rejected(self):
        with self.assertRaises(ProjectVersionError):
            migrate_project(_manifest_v1(version=99))

    def test_56_invalid_subtitle_mode_rejected(self):
        data = _manifest_v1(version=2)
        data["scenes"][0]["subtitle_mode"] = "hacked"
        with self.assertRaises(ProjectValidationError):
            validate_project(data)

    def test_57_subtitle_text_too_long_rejected(self):
        data = _manifest_v1(version=2)
        data["scenes"][0]["subtitle_text"] = "x" * 20000
        with self.assertRaises(ProjectValidationError):
            validate_project(data)

    def test_58_invalid_subtitle_size_rejected(self):
        data = _manifest_v1(version=2)
        data["settings"]["subtitle_size"] = "gigante"
        with self.assertRaises(ProjectValidationError):
            validate_project(data)

    def test_59_invalid_subtitle_bool_rejected(self):
        data = _manifest_v1(version=2)
        data["settings"]["subtitles_enabled"] = "yes"
        with self.assertRaises(ProjectValidationError):
            validate_project(data)

    def test_60_client_payload_roundtrip(self):
        payload = {
            "id": uuid.uuid4().hex,
            "name": "P",
            "created_at": "2024-01-01T00:00:00",
            "settings": {"subtitles_enabled": True, "subtitle_size": "small"},
            "scenes": [{
                "id": "s1", "order": 1,
                "video_path": "D:/v.mp4", "video_filename": "v.mp4",
                "playback_mode": "freeze_last", "audio_source": "tts",
                "narration_text": "abc", "narration_voice": "v1",
                "subtitle_mode": "custom",
                "subtitle_text": "Legenda <b>custom</b>",
            }],
        }
        p = project_from_client(payload)
        self.assertEqual(p.scenes[0].subtitle_mode, "custom")
        self.assertEqual(p.scenes[0].subtitle_text, "Legenda <b>custom</b>")
        c = project_to_client(p)
        self.assertEqual(c["scenes"][0]["subtitle_mode"], "custom")
        self.assertEqual(c["scenes"][0]["subtitle_text"], "Legenda <b>custom</b>")

    def test_61_client_bad_mode_rejected(self):
        payload = {
            "id": uuid.uuid4().hex, "name": "P",
            "settings": {},
            "scenes": [{
                "id": "s1", "order": 1, "video_path": "D:/v.mp4",
                "subtitle_mode": "evil",
            }],
        }
        with self.assertRaises(ProjectValidationError):
            project_from_client(payload)

    def test_62_save_reopen_via_io(self):
        """Persistência real em disco: salva v4 e reabre preservando."""
        from slide_project.io import load_project, save_project
        p = deserialize_project(_manifest_v1())
        p.name = "Proj V2"
        p.settings["subtitles_enabled"] = True
        p.scenes[0].subtitle_mode = "custom"
        p.scenes[0].subtitle_text = "Persistida!"
        save_path = save_project(p, os.path.join(self.tmp, "proj_v2"))
        with open(save_path, encoding="utf-8") as f:
            data = json.loads(f.read())
        self.assertEqual(data["version"], 5)
        back = load_project(save_path)
        self.assertTrue(back.settings["subtitles_enabled"])
        self.assertEqual(back.scenes[0].subtitle_text, "Persistida!")

    def test_63_no_cues_persisted(self):
        """Manifesto nunca contém dados derivados de cue."""
        p = deserialize_project(_manifest_v1())
        p.scenes[0].subtitle_mode = "auto"
        text = project_to_json(p)
        for bad in ("start_sec", "end_sec", "cues"):
            self.assertNotIn(bad, text)

    def test_64_html_subtitle_stays_text(self):
        """subtitle_text malicioso é dado textual — roundtrip preserva
        a string intacta (DOM safety garantida no template via .value)."""
        evil = "<script>alert(1)</script><img onerror=x src=y>"
        p = deserialize_project(_manifest_v1())
        p.scenes[0].subtitle_text = evil
        back = deserialize_project(serialize_project(p))
        self.assertEqual(back.scenes[0].subtitle_text, evil)
        # template nunca insere subtitle_text via innerHTML
        tpl_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "templates", "videos_de_slides.html")
        with open(tpl_path, encoding="utf-8") as f:
            tpl = f.read()
        # o textarea recebe o valor via .value — verificar padrão
        self.assertIn("subtitleText_${idx}`).value", tpl)
        self.assertNotIn("subtitleText_${idx}`).innerHTML", tpl)


class TestSettingsValidation(unittest.TestCase):

    def test_65_validate_slide_settings_subtitles(self):
        from app_desktop import _validate_slide_settings
        s = _validate_slide_settings({
            "subtitles_enabled": True,
            "subtitle_size": "large",
            "subtitle_background": False,
        })
        self.assertTrue(s["subtitles_enabled"])
        self.assertEqual(s["subtitle_size"], "large")
        self.assertFalse(s["subtitle_background"])

    def test_66_validate_slide_settings_defaults(self):
        from app_desktop import _validate_slide_settings
        s = _validate_slide_settings({})
        self.assertFalse(s["subtitles_enabled"])
        self.assertEqual(s["subtitle_size"], "medium")
        self.assertTrue(s["subtitle_background"])

    def test_67_validate_slide_settings_bad_size(self):
        from app_desktop import _validate_slide_settings
        with self.assertRaises(ValueError):
            _validate_slide_settings({"subtitle_size": "huge"})

    def test_68_validate_slide_settings_bad_position(self):
        from app_desktop import _validate_slide_settings
        with self.assertRaises(ValueError):
            _validate_slide_settings({"subtitle_position": "top"})


# ─────────────────────────────────────────────
# 7. Hardening 5C — revisão do PR #4
# ─────────────────────────────────────────────

class TestHardening5C(unittest.TestCase):
    """
    FASE5-API-01  bool estrito em _validate_slide_settings
    FASE5-MIG-02  v1 com campos v2 escondidos (version smuggling)
    FASE5-PATH-03 apóstrofo no filename também dispara staging seguro
    FASE5-CLEAN-04 falha em write_ass limpa diretório staged
    """

    # ── FASE5-API-01 ──

    def test_69_bool_string_rejected(self):
        from app_desktop import _validate_slide_settings
        for key in ("subtitles_enabled", "subtitle_background"):
            for bad in ("false", "true", 1, 0, [], {}, "yes"):
                with self.assertRaises(ValueError, msg=f"{key}={bad!r}"):
                    _validate_slide_settings({key: bad})

    def test_70_bool_real_accepted(self):
        from app_desktop import _validate_slide_settings
        s = _validate_slide_settings(
            {"subtitles_enabled": True, "subtitle_background": False})
        self.assertTrue(s["subtitles_enabled"])
        self.assertFalse(s["subtitle_background"])
        s = _validate_slide_settings(
            {"subtitles_enabled": False, "subtitle_background": True})
        self.assertFalse(s["subtitles_enabled"])
        self.assertTrue(s["subtitle_background"])

    def test_71_render_endpoint_bad_bool_400(self):
        from app_desktop import app
        client = app.test_client()
        payload = {
            "scenes": [{"id": "sc1", "path": "x.mp4"}],
            "settings": {"subtitles_enabled": "false"},
        }
        resp = client.post("/api/slide-video/render",
                           content_type="application/json",
                           data=json.dumps(payload))
        self.assertEqual(resp.status_code, 400)

    # ── FASE5-MIG-02 ──

    def test_72_v1_version_smuggling(self):
        """v1 com campos v2 escondidos → migração aplica defaults v2."""
        v1 = {
            "format": "AnimatedSlidesMakerProject",
            "version": 1,
            "project": {"id": "smug01", "name": "Smuggled",
                        "created_at": "2024-01-01", "updated_at": "2024-01-01"},
            "settings": {
                "fps": 24, "silence_before_sec": 0.6,
                # campos v2 escondidos num manifesto que declara v1
                "subtitles_enabled": True,
                "subtitle_size": "large",
                "subtitle_background": False,
            },
            "scenes": [{
                "id": "s1", "order": 1,
                "video": {"path": "v.mp4", "path_type": "absolute",
                          "filename": "v.mp4"},
                "playback_mode": "freeze_last", "audio_source": "tts",
                "narration_text": "narração v1",
                "narration_voice": "pt-BR-AntonioNeural", "audio": None,
                "subtitle_mode": "custom",
                "subtitle_text": "não deveria sobreviver",
            }],
        }
        tmp = tempfile.mkdtemp(prefix="asm_p5_smug_")
        try:
            fp = os.path.join(tmp, "smug.asmproj")
            with open(fp, "w", encoding="utf-8") as f:
                json.dump(v1, f)
            from slide_project.io import load_project, save_project
            proj = load_project(fp)
            s = proj.settings
            self.assertFalse(s["subtitles_enabled"])
            self.assertEqual(s["subtitle_position"], "bottom")
            self.assertEqual(s["subtitle_size"], "medium")
            self.assertTrue(s["subtitle_background"])
            sc = proj.scenes[0]
            self.assertEqual(sc.subtitle_mode, "inherit")
            self.assertIsNone(sc.subtitle_text)
            # campos v1 intactos
            self.assertEqual(s["fps"], 24)
            self.assertEqual(s["silence_before_sec"], 0.6)
            self.assertEqual(sc.playback_mode, "freeze_last")
            self.assertEqual(sc.narration_text, "narração v1")
            self.assertEqual(sc.narration_voice, "pt-BR-AntonioNeural")
            # save → version 4
            saved = save_project(proj, project_dir=tmp)
            with open(saved, encoding="utf-8") as f:
                self.assertEqual(json.load(f)["version"], 5)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    # ── FASE5-PATH-03 ──

    def _assert_staged_safe(self, output_dir, filename):
        p = choose_ass_path(output_dir, filename)
        self.assertNotIn("'", os.path.abspath(p))
        self.assertNotEqual(os.path.dirname(p), os.path.abspath(output_dir))
        # filename staged seguro: sem apóstrofo, sem separador, .ass
        base = os.path.basename(p)
        self.assertNotIn("'", base)
        self.assertTrue(base.endswith(".ass"))
        self.assertEqual(base, os.path.basename(base))
        return p

    def test_73_apostrophe_in_output_dir(self):
        base = tempfile.mkdtemp(prefix="asm out'dir_")
        try:
            p = self._assert_staged_safe(base, "scene_ok.ass")
            write_ass([SubtitleCue(0.0, 1.0, "texto")], p, 640, 360)
            cleanup_ass_path(p, base)
            self.assertFalse(os.path.exists(p))
            self.assertFalse(os.path.exists(os.path.dirname(p)))
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def test_74_apostrophe_in_filename(self):
        """Bug 5C: apóstrofo no filename também exige nome staged seguro."""
        base = tempfile.mkdtemp(prefix="asm_clean_")
        try:
            p = self._assert_staged_safe(base, "scene_o'neil.ass")
            write_ass([SubtitleCue(0.0, 1.0, "texto")], p, 640, 360)
            cleanup_ass_path(p, base)
            self.assertFalse(os.path.exists(os.path.dirname(p)))
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def test_75_apostrophe_in_both(self):
        base = tempfile.mkdtemp(prefix="asm bo'th_")
        try:
            p = self._assert_staged_safe(base, "sc'ene.ass")
            write_ass([SubtitleCue(0.0, 1.0, "texto")], p, 640, 360)
            cleanup_ass_path(p, base)
            self.assertFalse(os.path.exists(os.path.dirname(p)))
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def test_76_apostrophe_filename_real_render(self):
        """Render FFmpeg real com staging por apóstrofo no filename."""
        from utils.ffmpeg_resolver import get_ffmpeg_path
        ffmpeg = get_ffmpeg_path()
        base = tempfile.mkdtemp(prefix="asm_p5_ff_")
        try:
            p = self._assert_staged_safe(base, "o'brien.ass")
            write_ass([SubtitleCue(0.0, 1.5, "Render real apóstrofo")],
                      p, 640, 360)
            out = os.path.join(base, "out.mp4")
            vf = "subtitles=" + escape_ffmpeg_filter_path(p)
            r = subprocess.run(
                [ffmpeg, "-y", "-f", "lavfi", "-i",
                 "color=c=0x204080:size=640x360:duration=1.5:rate=10",
                 "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", out],
                capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr[-400:])
            self.assertTrue(os.path.exists(out))
            cleanup_ass_path(p, base)
            self.assertFalse(os.path.exists(os.path.dirname(p)))
        finally:
            shutil.rmtree(base, ignore_errors=True)

    # ── FASE5-CLEAN-04 ──

    def test_77_write_ass_failure_cleans_staging(self):
        """write_ass falha → diretório asm_sub_* removido, exceção propaga."""
        base = tempfile.mkdtemp(prefix="asm cl'ean_")
        try:
            s = SlideVideoRenderSettings(
                width=640, height=360, subtitles_enabled=True)
            scene = VideoScene(id="cl", order=1, source_video_path="v.mp4",
                               subtitle_mode="custom",
                               subtitle_text="vai falhar")
            scene.narration_duration_sec = None
            import slide_render.scene_renderer as srm
            from unittest import mock
            with mock.patch.object(
                    srm, "write_ass", side_effect=OSError("disco cheio")):
                with self.assertRaises(OSError):
                    srm._prepare_subtitles(scene, s, base, 3.0)
            # arquivo staged nunca existiu + diretório asm_sub_* removido
            leftovers = [d for d in os.listdir(tempfile.gettempdir())
                         if d.startswith("asm_sub_")]
            self.assertEqual(leftovers, [])
            self.assertFalse(
                any(f.endswith(".ass") for f in os.listdir(base)))
        finally:
            shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
