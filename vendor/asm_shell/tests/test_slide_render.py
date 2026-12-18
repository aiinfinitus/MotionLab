"""
Tests para o motor de cenas de vídeo MP4 do AnimatedSlidesMaker.

Gera fixtures pequenas com FFmpeg para não depender de arquivos pessoais.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

# Adiciona o diretório pai (animatedslidesmaker-desktop) ao path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from slide_render.exceptions import FFmpegError, ProbeError
from slide_render.media_probe import probe_media
from slide_render.models import SlideVideoRenderSettings, VideoScene
from slide_render.project_renderer import render_project
from slide_render.scene_renderer import render_scene
from slide_render.video_normalizer import normalize_video
from utils.ffmpeg_resolver import get_ffmpeg_path


def _generate_video(path: str, duration: float, width: int, height: int, fps: int = 30, with_audio: bool = False):
    """Gera um vídeo MP4 de teste com FFmpeg usando testsrc."""
    ffmpeg = get_ffmpeg_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)

    cmd = [
        ffmpeg, "-y",
        "-f", "lavfi", "-i", f"testsrc=duration={duration}:size={width}x{height}:rate={fps}:decimals=2",
    ]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=1000:duration={duration}"]
        cmd += ["-shortest", "-c:a", "aac", "-b:a", "128k"]

    cmd += [
        "-pix_fmt", "yuv420p",
        "-c:v", "libx264",
        "-t", str(duration),
        path,
    ]

    proc = subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg fixture failed: {proc.stderr.decode()}")
    return path


def _generate_audio(path: str, duration: float):
    """Gera um áudio WAV de teste com FFmpeg."""
    ffmpeg = get_ffmpeg_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cmd = [
        ffmpeg, "-y", "-f", "lavfi",
        "-i", f"sine=frequency=500:duration={duration}",
        "-ar", "44100", "-ac", "2",
        path,
    ]
    proc = subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg audio fixture failed: {proc.stderr.decode()}")
    return path


class TestSlideRenderFixtures(unittest.TestCase):
    """Testa a geração das fixtures antes dos testes reais."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_slide_test_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_ffmpeg_available(self):
        ffmpeg = get_ffmpeg_path()
        self.assertTrue(os.path.exists(ffmpeg), f"FFmpeg não encontrado: {ffmpeg}")

    def test_generate_video_without_audio(self):
        path = os.path.join(self.tmp, "no_audio.mp4")
        _generate_video(path, 2.0, 640, 360)
        probe = probe_media(path)
        self.assertTrue(probe["duration_sec"] >= 1.8)
        self.assertFalse(probe["has_audio"])

    def test_generate_video_with_audio(self):
        path = os.path.join(self.tmp, "with_audio.mp4")
        _generate_video(path, 2.0, 640, 360, with_audio=True)
        probe = probe_media(path)
        self.assertTrue(probe["has_audio"])


class TestMediaProbe(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="asm_probe_test_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_probe_invalid_file(self):
        path = os.path.join(self.tmp, "empty.mp4")
        with open(path, "w") as f:
            f.write("")
        with self.assertRaises(ProbeError):
            probe_media(path)

    def test_probe_missing_file(self):
        with self.assertRaises(ProbeError):
            probe_media(os.path.join(self.tmp, "missing.mp4"))

    def test_probe_video_dimensions(self):
        path = os.path.join(self.tmp, "video.mp4")
        _generate_video(path, 1.0, 1280, 720)
        probe = probe_media(path)
        self.assertEqual(probe["width"], 1280)
        self.assertEqual(probe["height"], 720)


from utils.path_security import natural_sort_key


class TestNaturalSort(unittest.TestCase):

    def test_natural_order_via_sorted(self):
        names = ["slide-10.mp4", "slide-1.mp4", "slide-2.mp4"]
        sorted_names = sorted(names, key=natural_sort_key)
        self.assertEqual(sorted_names, ["slide-1.mp4", "slide-2.mp4", "slide-10.mp4"])


class TestSceneRenderer(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="asm_scene_test_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_render_scene_video_shorter_than_audio(self):
        """Vídeo curto (2s) deve repetir para acompanhar narração mais longa."""
        video = os.path.join(self.tmp, "short.mp4")
        _generate_video(video, 2.0, 640, 360)
        scene = VideoScene(
            id="s1",
            order=1,
            source_video_path=video,
            narration_text="Olá, esta é uma narração de teste.",
            narration_voice="pt-BR-FranciscaNeural",
        )
        settings = SlideVideoRenderSettings()
        out_dir = os.path.join(self.tmp, "out")
        render_scene(scene, out_dir, settings)

        self.assertIsNotNone(scene.rendered_video_path)
        self.assertTrue(os.path.exists(scene.rendered_video_path))
        probe = probe_media(scene.rendered_video_path)
        self.assertGreaterEqual(probe["duration_sec"], scene.narration_duration_sec or 0)

    def test_render_scene_video_longer_than_audio(self):
        """Vídeo longo (10s) deve ser cortado para duração da narração curta."""
        video = os.path.join(self.tmp, "long.mp4")
        _generate_video(video, 10.0, 640, 360)
        scene = VideoScene(
            id="s2",
            order=1,
            source_video_path=video,
            narration_text="Teste.",
            narration_voice="pt-BR-FranciscaNeural",
        )
        settings = SlideVideoRenderSettings()
        out_dir = os.path.join(self.tmp, "out")
        render_scene(scene, out_dir, settings)

        probe = probe_media(scene.rendered_video_path)
        self.assertLessEqual(probe["duration_sec"], 10.0)
        self.assertGreater(probe["duration_sec"], 0)

    def test_render_scene_without_narration(self):
        """Cena sem narração deve preservar duração original."""
        video = os.path.join(self.tmp, "silent.mp4")
        _generate_video(video, 3.0, 640, 360)
        scene = VideoScene(
            id="s3",
            order=1,
            source_video_path=video,
        )
        settings = SlideVideoRenderSettings()
        out_dir = os.path.join(self.tmp, "out")
        render_scene(scene, out_dir, settings)

        probe = probe_media(scene.rendered_video_path)
        self.assertGreaterEqual(probe["duration_sec"], 2.5)


class TestVideoNormalizer(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="asm_norm_test_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_normalize_to_1080p_30fps(self):
        path = os.path.join(self.tmp, "input.mp4")
        _generate_video(path, 2.0, 640, 360, fps=25)
        out = os.path.join(self.tmp, "normalized.mp4")
        settings = SlideVideoRenderSettings()
        normalize_video(path, out, settings)
        probe = probe_media(out)
        self.assertEqual(probe["width"], 1920)
        self.assertEqual(probe["height"], 1080)
        self.assertEqual(probe["fps"], 30.0)


class TestProjectRenderer(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="asm_project_test_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_render_project_two_scenes(self):
        """Renderiza duas cenas e une em um vídeo final."""
        settings = SlideVideoRenderSettings()
        scenes = []
        for i in range(2):
            video = os.path.join(self.tmp, f"scene{i}.mp4")
            _generate_video(video, 3.0, 640, 360)
            scene = VideoScene(
                id=f"sc{i}",
                order=i,
                source_video_path=video,
                narration_text=f"Narração da cena {i + 1}.",
                narration_voice="pt-BR-FranciscaNeural",
            )
            render_scene(scene, os.path.join(self.tmp, f"out{i}"), settings)
            scenes.append(scene)

        final = render_project(scenes, os.path.join(self.tmp, "final"), settings)
        probe = probe_media(final)
        self.assertGreater(probe["duration_sec"], 0)
        self.assertEqual(probe["width"], 1920)
        self.assertEqual(probe["height"], 1080)


class TestSlideProcessorEndToEnd(unittest.TestCase):
    """Teste end-to-end completo do processador de slides."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="asm_e2e_test_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_end_to_end_two_videos_different_durations(self):
        """Dois vídeos, duas narrações, durações diferentes, geração do vídeo final."""
        from local_render.job_queue import Job
        from local_render.slide_processor import process_slide_job

        scenes_data = []
        for i, duration in enumerate([2.0, 10.0], start=1):
            video = os.path.join(self.tmp, f"video{i}.mp4")
            _generate_video(video, duration, 640, 360)
            scenes_data.append({
                "id": f"scene{i}",
                "order": i,
                "source_video_path": video,
                "narration_text": f"Texto de narração da cena número {i}.",
                "narration_voice": "pt-BR-FranciscaNeural",
                "narration_audio_path": None,
                "use_imported_audio": False,
                "keep_original_audio": False,
                "transition_type": "cut",
                "transition_duration_sec": 0.0,
            })

        job = Job(job_id="e2e-test", image_path="__slide_video__", params={
            "job_type": "slide_video",
            "scenes": scenes_data,
            "settings": {},
            "bg_music_path": None,
            "bg_music_volume": 0.15,
        })

        progress_log = []
        def progress(pct):
            progress_log.append(pct)

        result = process_slide_job(job, progress)

        self.assertIn("video_path", result)
        self.assertTrue(os.path.exists(result["video_path"]))
        probe = probe_media(result["video_path"])
        self.assertGreater(probe["duration_sec"], 0)
        self.assertTrue(progress_log[-1] >= 90)


class TestPathSecurity(unittest.TestCase):
    """Testes para validação segura de caminhos."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="asm_security_test_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_is_path_inside_allows_subdirectory(self):
        from utils.path_security import is_path_inside
        sub = os.path.join(self.tmp, "sub", "file.txt")
        self.assertTrue(is_path_inside(sub, self.tmp))

    def test_is_path_inside_rejects_traversal(self):
        from utils.path_security import is_path_inside
        self.assertFalse(is_path_inside(os.path.join(self.tmp, "..", "etc"), self.tmp))

    def test_safe_join_rejects_traversal(self):
        from utils.path_security import safe_join, PathSecurityError
        with self.assertRaises(PathSecurityError):
            safe_join(self.tmp, "..", "etc")

    def test_validate_upload_path_rejects_missing(self):
        from utils.path_security import validate_upload_path, PathSecurityError
        with self.assertRaises(PathSecurityError):
            validate_upload_path(os.path.join(self.tmp, "missing.mp4"), self.tmp, {"mp4"})


class TestFFmpegCancellation(unittest.TestCase):
    """Testes para cancelamento de FFmpeg via FFmpegRunner."""

    def test_cancel_before_execution(self):
        from slide_render.ffmpeg_runner import FFmpegRunner, FFmpegCancelledError

        cancelled = [False]
        runner = FFmpegRunner(cancelled_check=lambda: cancelled[0])
        cancelled[0] = True
        with self.assertRaises(FFmpegCancelledError):
            runner.run(["ffmpeg", "-f", "lavfi", "-i", "testsrc=duration=0.1", "-f", "null", "-"])

    def test_cancel_while_running(self):
        from slide_render.ffmpeg_runner import FFmpegRunner, FFmpegCancelledError
        import threading
        import time

        cancelled = [False]
        runner = FFmpegRunner(cancelled_check=lambda: cancelled[0], poll_interval=0.1)

        def delayed_cancel():
            time.sleep(0.2)
            cancelled[0] = True

        threading.Thread(target=delayed_cancel, daemon=True).start()
        with self.assertRaises(FFmpegCancelledError):
            runner.run([
                "ffmpeg",
                "-f", "lavfi",
                "-i", "testsrc=duration=10:size=320x240:rate=30",
                "-pix_fmt", "yuv420p",
                "-c:v", "libx264",
                os.path.join(tempfile.mkdtemp(), "cancelled.mp4"),
            ])


class TestSlideProcessorCleanup(unittest.TestCase):
    """Testa limpeza do diretório temporário do job."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="asm_cleanup_test_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_job_dir_cleaned_after_success(self):
        from local_render.job_queue import Job
        from local_render.slide_processor import process_slide_job
        from config.settings import TEMP_DIR

        video = os.path.join(self.tmp, "scene.mp4")
        _generate_video(video, 2.0, 640, 360)

        job = Job(job_id="cleanup-success", image_path="__slide_video__", params={
            "job_type": "slide_video",
            "scenes": [{
                "id": "s1",
                "order": 1,
                "source_video_path": video,
                "transition_type": "cut",
                "transition_duration_sec": 0.0,
            }],
            "settings": {},
            "bg_music_path": None,
            "bg_music_volume": 0.15,
        })

        result = process_slide_job(job, lambda pct: None)
        job_dir = os.path.join(TEMP_DIR, "jobs", "cleanup-success")
        self.assertFalse(os.path.exists(job_dir), "Temp dir do job deveria ser removido no sucesso")
        self.assertTrue(os.path.exists(result["video_path"]))

    def test_job_dir_cleaned_after_cancel(self):
        from local_render.job_queue import Job
        from local_render.slide_processor import process_slide_job, cancel_slide_job
        from slide_render.ffmpeg_runner import FFmpegRunner
        from config.settings import TEMP_DIR

        video = os.path.join(self.tmp, "scene.mp4")
        _generate_video(video, 10.0, 640, 360)

        job = Job(job_id="cleanup-cancel", image_path="__slide_video__", params={
            "job_type": "slide_video",
            "scenes": [{
                "id": "s1",
                "order": 1,
                "source_video_path": video,
                "narration_text": "Texto de narração longo o suficiente para termos tempo de cancelar o processamento.",
                "narration_voice": "pt-BR-FranciscaNeural",
                "transition_type": "cut",
                "transition_duration_sec": 0.0,
            }],
            "settings": {},
            "bg_music_path": None,
            "bg_music_volume": 0.15,
        })

        def progress_callback(pct):
            if pct > 5:
                cancel_slide_job(job.job_id)

        with self.assertRaises(Exception):
            process_slide_job(job, progress_callback)

        # Força limpeza do runner
        FFmpegRunner.cancel_job(job.job_id)

        job_dir = os.path.join(TEMP_DIR, "jobs", "cleanup-cancel")
        self.assertFalse(os.path.exists(job_dir), "Temp dir do job deveria ser removido após cancelamento")


class TestImportedAudioAndSilent(unittest.TestCase):
    """Testa importação de áudio e cenas silenciosas."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="asm_audio_test_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_scene_with_imported_audio(self):
        video = os.path.join(self.tmp, "video.mp4")
        audio = os.path.join(self.tmp, "audio.wav")
        _generate_video(video, 3.0, 640, 360)
        _generate_audio(audio, 2.0)

        scene = VideoScene(
            id="s_import",
            order=1,
            source_video_path=video,
            narration_audio_path=audio,
            use_imported_audio=True,
        )
        settings = SlideVideoRenderSettings()
        out_dir = os.path.join(self.tmp, "out")
        render_scene(scene, out_dir, settings)

        probe = probe_media(scene.rendered_video_path)
        self.assertTrue(probe["has_audio"])

    def test_silent_scene_has_silent_audio_stream(self):
        video = os.path.join(self.tmp, "video.mp4")
        _generate_video(video, 2.0, 640, 360)

        scene = VideoScene(
            id="s_silent",
            order=1,
            source_video_path=video,
        )
        settings = SlideVideoRenderSettings()
        out_dir = os.path.join(self.tmp, "out")
        render_scene(scene, out_dir, settings)

        probe = probe_media(scene.rendered_video_path)
        self.assertTrue(probe["has_audio"])


class TestMusicWithoutVideoAudio(unittest.TestCase):
    """Testa música de fundo em vídeos sem áudio original."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="asm_music_test_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_background_music_on_silent_video(self):
        """Dois vídeos sem áudio devem receber música de fundo como áudio principal."""
        music = os.path.join(self.tmp, "music.wav")
        _generate_audio(music, 30.0)

        scenes = []
        for i in range(2):
            video = os.path.join(self.tmp, f"scene{i}.mp4")
            _generate_video(video, 3.0, 640, 360)
            scene = VideoScene(
                id=f"sc{i}",
                order=i,
                source_video_path=video,
            )
            render_scene(scene, os.path.join(self.tmp, f"out{i}"), SlideVideoRenderSettings())
            scenes.append(scene)

        from slide_render.background_music import BackgroundMusicConfig
        final = render_project(scenes, os.path.join(self.tmp, "final"), SlideVideoRenderSettings(), music_config=BackgroundMusicConfig(path=music))
        probe = probe_media(final)
        self.assertTrue(probe["has_audio"])
        self.assertGreaterEqual(probe["duration_sec"], 5.5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
