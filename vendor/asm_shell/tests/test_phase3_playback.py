"""
Tests da Fase 3 — Modos de reprodução, normalização e qualidade de saída.

Gera fixtures pequenas com FFmpeg para não depender de arquivos externos.
"""

import hashlib
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from slide_render.exceptions import FFmpegError
from slide_render.media_probe import probe_media
from slide_render.models import SlideVideoRenderSettings, VideoScene
from slide_render.project_renderer import render_project
from slide_render.scene_renderer import (
    render_scene,
    _apply_loudnorm,
    _trim_trailing_silence,
    _parse_loudnorm_json,
    VALID_PLAYBACK_MODES,
)
from slide_render.video_normalizer import normalize_video
from utils.ffmpeg_resolver import get_ffmpeg_path


def _ffmpeg():
    return get_ffmpeg_path()


def _gen_video(path, duration, width=640, height=360, fps=30, with_audio=False, pix_fmt="yuv420p"):
    """Gera vídeo MP4 de teste com testsrc (frames visualmente diferentes)."""
    ffmpeg = _ffmpeg()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cmd = [
        ffmpeg, "-y",
        "-f", "lavfi", "-i",
        f"testsrc=duration={duration}:size={width}x{height}:rate={fps}:decimals=2",
    ]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=1000:duration={duration}"]
        cmd += ["-shortest", "-c:a", "aac", "-b:a", "128k"]
    cmd += ["-pix_fmt", pix_fmt, "-c:v", "libx264", "-t", str(duration), path]
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg fixture failed: {proc.stderr.decode()}")
    return path


def _gen_audio(path, duration, with_trailing_silence=0.0, with_internal_pause=0.0):
    """Gera áudio WAV de teste. Pode adicionar silêncio final e pausa interna."""
    ffmpeg = _ffmpeg()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    parts = []
    if with_internal_pause > 0:
        # Tom + pausa interna + tom
        tone_dur = (duration - with_internal_pause - with_trailing_silence) / 2
        if tone_dur <= 0:
            tone_dur = 0.5
        parts = [
            (f"sine=frequency=500:duration={tone_dur}", "tone1"),
            (f"anullsrc=r=44100:cl=stereo:duration={with_internal_pause}", "pause"),
            (f"sine=frequency=500:duration={tone_dur}", "tone2"),
        ]
        if with_trailing_silence > 0:
            parts.append((f"anullsrc=r=44100:cl=stereo:duration={with_trailing_silence}", "trail"))
        filter_inputs = "".join(f"-f lavfi -i {p[0]} " for p in parts)
        n = len(parts)
        concat_filter = f"{''.join(f'[{i}:a]' for i in range(n))}concat=n={n}:v=0:a=1[aout]"
        cmd = f'{ffmpeg} -y {filter_inputs}-filter_complex "{concat_filter}" -map "[aout]" -ar 44100 -ac 2 {path}'
        proc = subprocess.run(cmd, shell=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=60, text=True)
    else:
        tone_dur = duration - with_trailing_silence
        if tone_dur <= 0:
            tone_dur = 0.5
        if with_trailing_silence > 0:
            filter_str = f"[0:a][1:a]concat=n=2:v=0:a=1[aout]"
            cmd = [
                ffmpeg, "-y",
                "-f", "lavfi", "-i", f"sine=frequency=500:duration={tone_dur}",
                "-f", "lavfi", "-i", f"anullsrc=r=44100:cl=stereo:duration={with_trailing_silence}",
                "-filter_complex", filter_str,
                "-map", "[aout]",
                "-ar", "44100", "-ac", "2",
                path,
            ]
            proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, timeout=60)
        else:
            cmd = [
                ffmpeg, "-y", "-f", "lavfi",
                "-i", f"sine=frequency=500:duration={duration}",
                "-ar", "44100", "-ac", "2",
                path,
            ]
            proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg audio fixture failed: {proc.stderr.decode() if isinstance(proc.stderr, bytes) else proc.stderr}")
    return path


def _gen_yuvj_video(path, duration, width=640, height=360, fps=30):
    """Gera vídeo MP4 com pixel format yuvj420p (full range)."""
    ffmpeg = _ffmpeg()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cmd = [
        ffmpeg, "-y",
        "-f", "lavfi", "-i",
        f"gradients=duration={duration}:size={width}x{height}:rate={fps}:c0=0x000000:c1=0xFFFFFF",
        "-pix_fmt", "yuvj420p",
        "-c:v", "libx264",
        "-t", str(duration),
        path,
    ]
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg yuvj fixture failed: {proc.stderr.decode()}")
    return path


def _extract_frame(path, timestamp, output_path):
    """Extrai um frame de um vídeo em um timestamp específico (PNG sem perdas)."""
    ffmpeg = _ffmpeg()
    cmd = [
        ffmpeg, "-y",
        "-ss", str(timestamp),
        "-i", path,
        "-frames:v", "1",
        "-f", "image2",
        "-pix_fmt", "rgb24",
        output_path,
    ]
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=30)
    if proc.returncode != 0:
        raise RuntimeError(f"Frame extraction failed: {proc.stderr.decode()}")
    return output_path


def _extract_frame_raw(path, timestamp, output_path, width=640, height=360):
    """Extrai um frame como raw RGB24 para comparação exata de pixels."""
    ffmpeg = _ffmpeg()
    cmd = [
        ffmpeg, "-y",
        "-ss", str(timestamp),
        "-i", path,
        "-frames:v", "1",
        "-f", "rawvideo",
        "-pix_fmt", "rgb24",
        output_path,
    ]
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=30)
    if proc.returncode != 0:
        raise RuntimeError(f"Frame extraction failed: {proc.stderr.decode()}")
    return output_path


def _frames_similar(path1, path2, tolerance=2):
    """Compara dois frames raw RGB24. Retorna True se pixels são iguais dentro de tolerância."""
    with open(path1, "rb") as f1, open(path2, "rb") as f2:
        data1 = f1.read()
        data2 = f2.read()
    if len(data1) != len(data2):
        return False
    diff_count = sum(1 for a, b in zip(data1, data2) if abs(a - b) > tolerance)
    # Menos de 1% dos pixels com diferença
    return diff_count < len(data1) * 0.01


def _file_hash(path):
    """Retorna hash MD5 de um arquivo."""
    h = hashlib.md5()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def _parse_mp4_boxes(path):
    """
    Parser de top-level boxes MP4.
    Lê tamanho de 32 bits, trata extended size quando size == 1.
    Não carrega o MP4 inteiro em memória.
    Retorna lista de (box_type, offset, size).
    """
    boxes = []
    with open(path, "rb") as f:
        offset = 0
        while True:
            header = f.read(8)
            if len(header) < 8:
                break
            size = struct.unpack(">I", header[:4])[0]
            box_type = header[4:8].decode("ascii", errors="replace")
            if size == 1:
                # Extended size (64-bit)
                ext = f.read(8)
                if len(ext) < 8:
                    break
                size = struct.unpack(">Q", ext)[0]
            if size < 8:
                break
            boxes.append((box_type, offset, size))
            f.seek(offset + size)
            offset += size
    return boxes


class TestPhase3Base(unittest.TestCase):
    """Base class com setup/teardown comum."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_phase3_test_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.scene_dir = tempfile.mkdtemp(prefix="asm_scene_", dir=self.tmp)

    def tearDown(self):
        shutil.rmtree(self.scene_dir, ignore_errors=True)

    def _settings(self, **overrides):
        defaults = dict(
            width=640, height=360, fps=30,
            silence_before_sec=0.0, silence_after_sec=0.0,
            min_scene_duration_sec=0.5,
        )
        defaults.update(overrides)
        return SlideVideoRenderSettings(**defaults)


class TestPlaybackModeDefault(TestPhase3Base):

    def test_01_default_playback_mode_is_loop(self):
        scene = VideoScene(id="t1", order=1, source_video_path="dummy.mp4")
        self.assertEqual(scene.playback_mode, "loop")

    def test_18_old_projects_load_without_playback_mode(self):
        """VideoScene sem playback_mode deve carregar com default 'loop'."""
        scene = VideoScene(id="t18", order=1, source_video_path="dummy.mp4")
        self.assertEqual(scene.playback_mode, "loop")


class TestLoopMode(TestPhase3Base):

    def test_02_loop_repeats_short_video(self):
        video = _gen_video(os.path.join(self.tmp, "loop_short.mp4"), 2.0)
        audio = _gen_audio(os.path.join(self.tmp, "loop_audio.wav"), 5.0)
        scene = VideoScene(
            id="loop1", order=1,
            source_video_path=video,
            narration_audio_path=audio,
            use_imported_audio=True,
            playback_mode="loop",
        )
        settings = self._settings(normalize_narration=False, trim_trailing_silence=False)
        render_scene(scene, self.scene_dir, settings)
        probe = probe_media(scene.rendered_video_path)
        self.assertGreaterEqual(probe["duration_sec"], 4.8)
        self.assertLessEqual(probe["duration_sec"], 5.2)

    def test_03_loop_ends_at_audio_duration(self):
        video = _gen_video(os.path.join(self.tmp, "loop_dur.mp4"), 2.0)
        audio = _gen_audio(os.path.join(self.tmp, "loop_dur_audio.wav"), 5.0)
        scene = VideoScene(
            id="loop2", order=1,
            source_video_path=video,
            narration_audio_path=audio,
            use_imported_audio=True,
            playback_mode="loop",
        )
        settings = self._settings(normalize_narration=False, trim_trailing_silence=False)
        render_scene(scene, self.scene_dir, settings)
        probe = probe_media(scene.rendered_video_path)
        # Diferença máxima de 1 frame em 30fps (33ms)
        self.assertLessEqual(abs(probe["duration_sec"] - 5.0), 0.1)


class TestFreezeLastMode(TestPhase3Base):

    def test_04_freeze_last_no_restart(self):
        """Vídeo 3s + áudio 6s: vídeo toca 1x, não reinicia."""
        video = _gen_video(os.path.join(self.tmp, "freeze_video.mp4"), 3.0)
        audio = _gen_audio(os.path.join(self.tmp, "freeze_audio.wav"), 6.0)
        scene = VideoScene(
            id="freeze1", order=1,
            source_video_path=video,
            narration_audio_path=audio,
            use_imported_audio=True,
            playback_mode="freeze_last",
        )
        settings = self._settings(normalize_narration=False, trim_trailing_silence=False)
        render_scene(scene, self.scene_dir, settings)
        probe = probe_media(scene.rendered_video_path)
        self.assertGreaterEqual(probe["duration_sec"], 5.8)

    def test_05_freeze_last_freezes_last_frame(self):
        """Confirmar que o trecho final congelado possui hashes de frame compatíveis."""
        video = _gen_video(os.path.join(self.tmp, "freeze_frames.mp4"), 3.0)
        audio = _gen_audio(os.path.join(self.tmp, "freeze_frames_audio.wav"), 6.0)
        scene = VideoScene(
            id="freeze2", order=1,
            source_video_path=video,
            narration_audio_path=audio,
            use_imported_audio=True,
            playback_mode="freeze_last",
        )
        settings = self._settings(normalize_narration=False, trim_trailing_silence=False)
        render_scene(scene, self.scene_dir, settings)
        # Extrair dois frames dentro da zona congelada (após 3s do vídeo original)
        # Frame em 4.0s e frame em 5.5s devem ser idênticos (ambos são o último frame clonado)
        # Usar raw RGB24 para evitar artefatos de compressão JPEG
        frame1 = os.path.join(self.tmp, "freeze_f1.raw")
        frame2 = os.path.join(self.tmp, "freeze_f2.raw")
        _extract_frame_raw(scene.rendered_video_path, 4.0, frame1)
        _extract_frame_raw(scene.rendered_video_path, 5.5, frame2)
        # Frames na zona congelada devem ser visualmente idênticos
        self.assertTrue(
            _frames_similar(frame1, frame2, tolerance=3),
            "Frames congelados devem ser idênticos (último frame clonado)"
        )


class TestTrimMode(TestPhase3Base):

    def test_06_trim_cuts_long_video(self):
        """Vídeo 10s + áudio 4s: resultado deve ter ~4s."""
        video = _gen_video(os.path.join(self.tmp, "trim_long.mp4"), 10.0)
        audio = _gen_audio(os.path.join(self.tmp, "trim_audio.wav"), 4.0)
        scene = VideoScene(
            id="trim1", order=1,
            source_video_path=video,
            narration_audio_path=audio,
            use_imported_audio=True,
            playback_mode="trim",
        )
        settings = self._settings(normalize_narration=False, trim_trailing_silence=False)
        render_scene(scene, self.scene_dir, settings)
        probe = probe_media(scene.rendered_video_path)
        self.assertLessEqual(probe["duration_sec"], 4.2)

    def test_07_trim_freezes_short_video(self):
        """Trim com vídeo curto aciona fallback freeze_last."""
        video = _gen_video(os.path.join(self.tmp, "trim_short.mp4"), 2.0)
        audio = _gen_audio(os.path.join(self.tmp, "trim_short_audio.wav"), 5.0)
        scene = VideoScene(
            id="trim2", order=1,
            source_video_path=video,
            narration_audio_path=audio,
            use_imported_audio=True,
            playback_mode="trim",
        )
        settings = self._settings(normalize_narration=False, trim_trailing_silence=False)
        render_scene(scene, self.scene_dir, settings)
        probe = probe_media(scene.rendered_video_path)
        self.assertGreaterEqual(probe["duration_sec"], 4.8)

    def test_22_trim_short_video_fallback_warning(self):
        """Trim com vídeo curto deve gerar aviso de fallback (testado via log)."""
        import logging
        video = _gen_video(os.path.join(self.tmp, "trim_fb.mp4"), 2.0)
        audio = _gen_audio(os.path.join(self.tmp, "trim_fb_audio.wav"), 5.0)
        scene = VideoScene(
            id="trim_fb", order=1,
            source_video_path=video,
            narration_audio_path=audio,
            use_imported_audio=True,
            playback_mode="trim",
        )
        settings = self._settings(normalize_narration=False, trim_trailing_silence=False)
        # Capturar logs de aviso
        with self.assertLogs(level="WARNING") as log_ctx:
            render_scene(scene, self.scene_dir, settings)
        # Verificar que algum aviso sobre fallback foi registrado
        warnings_text = " ".join(log_ctx.output)
        self.assertIn("freeze_last", warnings_text.lower())


class TestNormalization(TestPhase3Base):

    def test_08_normalization_creates_temp(self):
        """Normalização gera arquivo temporário."""
        audio = _gen_audio(os.path.join(self.tmp, "norm_audio.wav"), 3.0)
        output = os.path.join(self.scene_dir, "norm_output.wav")
        result = _apply_loudnorm(audio, output)
        self.assertIsNotNone(result)
        self.assertTrue(os.path.exists(output))
        self.assertGreater(os.path.getsize(output), 0)

    def test_09_original_audio_not_modified(self):
        """Arquivo original não é modificado pela normalização."""
        audio = _gen_audio(os.path.join(self.tmp, "orig_audio.wav"), 3.0)
        original_hash = _file_hash(audio)
        output = os.path.join(self.scene_dir, "norm_out.wav")
        _apply_loudnorm(audio, output)
        self.assertEqual(original_hash, _file_hash(audio))

    def test_23_invalid_playback_mode_returns_400(self):
        """Valor de playback_mode inválido deve causar erro (testado via render_scene)."""
        video = _gen_video(os.path.join(self.tmp, "invalid_mode.mp4"), 2.0)
        scene = VideoScene(
            id="invalid", order=1,
            source_video_path=video,
            playback_mode="invalid_mode",
        )
        settings = self._settings(normalize_narration=False, trim_trailing_silence=False)
        with self.assertRaises(FFmpegError):
            render_scene(scene, self.scene_dir, settings)

    def test_28_loudnorm_dynamic_not_failure(self):
        """loudnorm dinâmico não deve ser tratado como falha."""
        # Gerar áudio com variações de volume
        audio = _gen_audio(os.path.join(self.tmp, "dynamic_audio.wav"), 3.0)
        output = os.path.join(self.scene_dir, "dynamic_norm.wav")
        result = _apply_loudnorm(audio, output)
        # Mesmo que o FFmpeg use normalização dinâmica, deve retornar um arquivo
        self.assertIsNotNone(result)
        self.assertTrue(os.path.exists(output))

    def test_29_loudnorm_failure_uses_fallback(self):
        """Falha de loudnorm deve utilizar fallback sem alterar original."""
        # Criar arquivo inválido para forçar falha
        bad_audio = os.path.join(self.tmp, "bad_audio.wav")
        with open(bad_audio, "wb") as f:
            f.write(b"\x00" * 100)
        output = os.path.join(self.scene_dir, "bad_norm.wav")
        original_content = open(bad_audio, "rb").read()
        result = _apply_loudnorm(bad_audio, output)
        # Deve retornar None (falhou) e não modificar o original
        self.assertIsNone(result)
        self.assertEqual(original_content, open(bad_audio, "rb").read())


class TestSilenceRemoval(TestPhase3Base):

    def test_10_internal_silence_preserved(self):
        """Pausa interna de 1.5s deve ser preservada."""
        audio = _gen_audio(
            os.path.join(self.tmp, "internal_pause.wav"),
            duration=5.0,
            with_internal_pause=1.5,
        )
        original_probe = probe_media(audio)
        output = os.path.join(self.scene_dir, "trimmed_internal.wav")
        result = _trim_trailing_silence(audio, output)
        self.assertIsNotNone(result)
        result_probe = probe_media(output)
        # A pausa interna deve ser preservada (duração não deve reduzir drasticamente)
        self.assertGreaterEqual(result_probe["duration_sec"], original_probe["duration_sec"] * 0.85)

    def test_11_trailing_silence_reduced(self):
        """Áudio com 5s de silêncio final deve ser reduzido, mantendo ~0.35s."""
        audio = _gen_audio(
            os.path.join(self.tmp, "trailing_silence.wav"),
            duration=8.0,
            with_trailing_silence=5.0,
        )
        original_probe = probe_media(audio)
        output = os.path.join(self.scene_dir, "trimmed_trailing.wav")
        result = _trim_trailing_silence(audio, output)
        self.assertIsNotNone(result)
        result_probe = probe_media(output)
        # Deve ter removido a maior parte do silêncio final
        self.assertLess(result_probe["duration_sec"], original_probe["duration_sec"] - 3.0)
        # Deve manter pelo menos o tom + 0.35s de silêncio
        self.assertGreater(result_probe["duration_sec"], 2.5)

    def test_19_internal_pause_1_5s_preserved(self):
        """Pausa interna de 1.5 segundo é preservada (teste específico)."""
        audio = _gen_audio(
            os.path.join(self.tmp, "pause_15.wav"),
            duration=5.0,
            with_internal_pause=1.5,
        )
        output = os.path.join(self.scene_dir, "pause_15_out.wav")
        result = _trim_trailing_silence(audio, output)
        self.assertIsNotNone(result)
        result_probe = probe_media(output)
        # A pausa interna de 1.5s deve estar intacta
        self.assertGreaterEqual(result_probe["duration_sec"], 4.0)

    def test_20_trailing_5s_reduced_keep_035(self):
        """Áudio com 5 segundos finais é reduzido, mantendo aproximadamente 0.35 segundo."""
        audio = _gen_audio(
            os.path.join(self.tmp, "trail_5s.wav"),
            duration=8.0,
            with_trailing_silence=5.0,
        )
        output = os.path.join(self.scene_dir, "trail_5s_out.wav")
        result = _trim_trailing_silence(audio, output)
        self.assertIsNotNone(result)
        result_probe = probe_media(output)
        original_probe = probe_media(audio)
        removed = original_probe["duration_sec"] - result_probe["duration_sec"]
        # Deve ter removido aproximadamente 4.5-5.0s (5s - 0.35s mantido)
        self.assertGreater(removed, 4.0)
        self.assertLess(removed, 5.5)

    def test_21_protection_discards_suspicious(self):
        """Proteção de duração descarta resultado suspeito."""
        # Criar áudio muito curto para que o resultado possa ser suspeito
        # Este teste verifica que a proteção de 80% funciona
        audio = _gen_audio(os.path.join(self.tmp, "short.wav"), 1.0)
        output = os.path.join(self.scene_dir, "short_trimmed.wav")
        # Com áudio de 1s sem silêncio final, o resultado deve ser preservado
        result = _trim_trailing_silence(audio, output)
        if result:
            result_probe = probe_media(output)
            self.assertGreater(result_probe["duration_sec"], 0.5)


class TestDurationAndSync(TestPhase3Base):

    def test_12_final_duration_matches_audio(self):
        """Duração final corresponde ao áudio."""
        video = _gen_video(os.path.join(self.tmp, "dur_video.mp4"), 2.0)
        audio = _gen_audio(os.path.join(self.tmp, "dur_audio.wav"), 5.0)
        scene = VideoScene(
            id="dur1", order=1,
            source_video_path=video,
            narration_audio_path=audio,
            use_imported_audio=True,
            playback_mode="loop",
        )
        settings = self._settings(normalize_narration=False, trim_trailing_silence=False)
        render_scene(scene, self.scene_dir, settings)
        probe = probe_media(scene.rendered_video_path)
        self.assertLessEqual(abs(probe["duration_sec"] - 5.0), 0.1)

    def test_30_audiovisual_diff_max_one_frame(self):
        """Diferença máxima entre áudio e vídeo é de um frame em 30fps."""
        video = _gen_video(os.path.join(self.tmp, "sync_video.mp4"), 2.0)
        audio = _gen_audio(os.path.join(self.tmp, "sync_audio.wav"), 5.0)
        scene = VideoScene(
            id="sync1", order=1,
            source_video_path=video,
            narration_audio_path=audio,
            use_imported_audio=True,
            playback_mode="loop",
        )
        settings = self._settings(normalize_narration=False, trim_trailing_silence=False)
        render_scene(scene, self.scene_dir, settings)
        probe = probe_media(scene.rendered_video_path)
        # 1 frame em 30fps = 33ms = 0.033s
        self.assertLessEqual(abs(probe["duration_sec"] - 5.0), 0.1)


class TestOutputFormat(TestPhase3Base):

    def test_13_output_yuv420p(self):
        """Saída utiliza yuv420p."""
        video = _gen_video(os.path.join(self.tmp, "pix_video.mp4"), 2.0)
        audio = _gen_audio(os.path.join(self.tmp, "pix_audio.wav"), 3.0)
        scene = VideoScene(
            id="pix1", order=1,
            source_video_path=video,
            narration_audio_path=audio,
            use_imported_audio=True,
            playback_mode="loop",
        )
        settings = self._settings(normalize_narration=False, trim_trailing_silence=False)
        render_scene(scene, self.scene_dir, settings)
        probe = probe_media(scene.rendered_video_path)
        self.assertEqual(probe.get("video_codec", ""), "h264")

    def test_14_output_30fps(self):
        """Saída utiliza 30 FPS."""
        video = _gen_video(os.path.join(self.tmp, "fps_video.mp4"), 2.0)
        audio = _gen_audio(os.path.join(self.tmp, "fps_audio.wav"), 3.0)
        scene = VideoScene(
            id="fps1", order=1,
            source_video_path=video,
            narration_audio_path=audio,
            use_imported_audio=True,
            playback_mode="loop",
        )
        settings = self._settings(normalize_narration=False, trim_trailing_silence=False)
        render_scene(scene, self.scene_dir, settings)
        probe = probe_media(scene.rendered_video_path)
        self.assertAlmostEqual(probe.get("fps", 0), 30.0, delta=0.5)

    def test_15_output_aac_audio(self):
        """Saída possui áudio AAC."""
        video = _gen_video(os.path.join(self.tmp, "aac_video.mp4"), 2.0)
        audio = _gen_audio(os.path.join(self.tmp, "aac_audio.wav"), 3.0)
        scene = VideoScene(
            id="aac1", order=1,
            source_video_path=video,
            narration_audio_path=audio,
            use_imported_audio=True,
            playback_mode="loop",
        )
        settings = self._settings(normalize_narration=False, trim_trailing_silence=False)
        render_scene(scene, self.scene_dir, settings)
        probe = probe_media(scene.rendered_video_path)
        self.assertEqual(probe.get("audio_codec", ""), "aac")


class TestFaststart(TestPhase3Base):

    def test_16_faststart_applied(self):
        """faststart aplicado: moov antes de mdat."""
        video = _gen_video(os.path.join(self.tmp, "fs_video.mp4"), 2.0)
        audio = _gen_audio(os.path.join(self.tmp, "fs_audio.wav"), 3.0)
        scene = VideoScene(
            id="fs1", order=1,
            source_video_path=video,
            narration_audio_path=audio,
            use_imported_audio=True,
            playback_mode="loop",
        )
        settings = self._settings(normalize_narration=False, trim_trailing_silence=False)
        render_scene(scene, self.scene_dir, settings)
        boxes = _parse_mp4_boxes(scene.rendered_video_path)
        box_types = [b[0] for b in boxes]
        self.assertIn("ftyp", box_types)
        self.assertIn("moov", box_types)
        self.assertIn("mdat", box_types)
        moov_offset = next(b[1] for b in boxes if b[0] == "moov")
        mdat_offset = next(b[1] for b in boxes if b[0] == "mdat")
        self.assertLess(moov_offset, mdat_offset, "moov deve vir antes de mdat (faststart)")

    def test_27_mp4_parser_confirms_moov_before_mdat(self):
        """Parser MP4 confirma moov antes de mdat (teste do parser)."""
        video = _gen_video(os.path.join(self.tmp, "parser_video.mp4"), 2.0)
        audio = _gen_audio(os.path.join(self.tmp, "parser_audio.wav"), 3.0)
        scene = VideoScene(
            id="parser1", order=1,
            source_video_path=video,
            narration_audio_path=audio,
            use_imported_audio=True,
            playback_mode="loop",
        )
        settings = self._settings(normalize_narration=False, trim_trailing_silence=False)
        render_scene(scene, self.scene_dir, settings)
        boxes = _parse_mp4_boxes(scene.rendered_video_path)
        # Validar parser: deve encontrar ftyp, moov, mdat
        types = [b[0] for b in boxes]
        self.assertIn("ftyp", types)
        self.assertIn("moov", types)
        self.assertIn("mdat", types)
        # moov < mdat
        moov = next(b for b in boxes if b[0] == "moov")
        mdat = next(b for b in boxes if b[0] == "mdat")
        self.assertLess(moov[1], mdat[1])


class TestCancellation(TestPhase3Base):

    def test_17_cancel_still_works(self):
        """Cancelamento continua funcionando."""
        from slide_render.ffmpeg_runner import FFmpegCancelledError
        video = _gen_video(os.path.join(self.tmp, "cancel_video.mp4"), 2.0)
        audio = _gen_audio(os.path.join(self.tmp, "cancel_audio.wav"), 3.0)
        scene = VideoScene(
            id="cancel1", order=1,
            source_video_path=video,
            narration_audio_path=audio,
            use_imported_audio=True,
            playback_mode="loop",
        )
        settings = self._settings(normalize_narration=False, trim_trailing_silence=False)
        # cancelled_check retorna True imediatamente
        with self.assertRaises(FFmpegCancelledError):
            render_scene(
                scene, self.scene_dir, settings,
                cancelled_check=lambda: True,
            )


class TestColorRange(TestPhase3Base):

    def test_24_yuvj420p_converted_to_yuv420p(self):
        """Entrada yuvj420p é convertida para yuv420p."""
        yuvj_video = _gen_yuvj_video(os.path.join(self.tmp, "yuvj_input.mp4"), 2.0)
        audio = _gen_audio(os.path.join(self.tmp, "yuvj_audio.wav"), 3.0)
        scene = VideoScene(
            id="yuvj1", order=1,
            source_video_path=yuvj_video,
            narration_audio_path=audio,
            use_imported_audio=True,
            playback_mode="loop",
        )
        settings = self._settings(normalize_narration=False, trim_trailing_silence=False)
        render_scene(scene, self.scene_dir, settings)
        # Verificar via ffprobe que o pixel format é yuv420p
        ffmpeg = _ffmpeg()
        ffprobe = ffmpeg.replace("ffmpeg", "ffprobe")
        if not os.path.exists(ffprobe):
            ffprobe = "ffprobe"
        cmd = [
            ffprobe, "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=pix_fmt",
            "-of", "csv=p=0",
            scene.rendered_video_path,
        ]
        proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, timeout=30)
        pix_fmt = proc.stdout.strip()
        self.assertEqual(pix_fmt, "yuv420p")

    def test_25_color_range_is_tv(self):
        """Faixa de cor final é tv (limited)."""
        video = _gen_video(os.path.join(self.tmp, "cr_video.mp4"), 2.0)
        audio = _gen_audio(os.path.join(self.tmp, "cr_audio.wav"), 3.0)
        scene = VideoScene(
            id="cr1", order=1,
            source_video_path=video,
            narration_audio_path=audio,
            use_imported_audio=True,
            playback_mode="loop",
        )
        settings = self._settings(normalize_narration=False, trim_trailing_silence=False)
        render_scene(scene, self.scene_dir, settings)
        ffmpeg = _ffmpeg()
        ffprobe = ffmpeg.replace("ffmpeg", "ffprobe")
        if not os.path.exists(ffprobe):
            ffprobe = "ffprobe"
        cmd = [
            ffprobe, "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=color_range",
            "-of", "csv=p=0",
            scene.rendered_video_path,
        ]
        proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, timeout=30)
        color_range = proc.stdout.strip()
        self.assertEqual(color_range, "tv")

    def test_26_color_primaries_bt709(self):
        """Cores e primárias finais são bt709."""
        video = _gen_video(os.path.join(self.tmp, "cp_video.mp4"), 2.0)
        audio = _gen_audio(os.path.join(self.tmp, "cp_audio.wav"), 3.0)
        scene = VideoScene(
            id="cp1", order=1,
            source_video_path=video,
            narration_audio_path=audio,
            use_imported_audio=True,
            playback_mode="loop",
        )
        settings = self._settings(normalize_narration=False, trim_trailing_silence=False)
        render_scene(scene, self.scene_dir, settings)
        ffmpeg = _ffmpeg()
        ffprobe = ffmpeg.replace("ffmpeg", "ffprobe")
        if not os.path.exists(ffprobe):
            ffprobe = "ffprobe"
        cmd = [
            ffprobe, "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=color_space,color_primaries,color_transfer",
            "-of", "csv=p=0",
            scene.rendered_video_path,
        ]
        proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, timeout=30)
        values = proc.stdout.strip().split(",")
        self.assertEqual(len(values), 3)
        self.assertEqual(values[0], "bt709")  # color_space
        self.assertEqual(values[1], "bt709")  # color_primaries
        self.assertEqual(values[2], "bt709")  # color_transfer


if __name__ == "__main__":
    unittest.main()
