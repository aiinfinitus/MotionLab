"""
Release-readiness R2A — audio_source=original preserva o áudio do MP4 fonte.

Fixtures são geradas em runtime com FFmpeg (sem assets binários no repo,
sem rede). Renderizações reais são intencionalmente pequenas.
"""

import io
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

from app_desktop import app, job_manager
from slide_render.exceptions import FFmpegError
from slide_render.media_probe import _ffprobe_bin, probe_media
from slide_render.models import SlideVideoRenderSettings, VideoScene
from slide_render.scene_renderer import render_scene
from utils.ffmpeg_resolver import get_ffmpeg_path


def _run(cmd):
    proc = subprocess.run(
        cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, timeout=120,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg fixture falhou: {proc.stderr.decode()[-300:]}")


def _gen_av(path, video_dur, audio_dur, freq=440):
    """MP4 com vídeo (testsrc) e áudio (sine) de durações independentes."""
    _run([
        get_ffmpeg_path(), "-y",
        "-f", "lavfi", "-i",
        f"testsrc=duration={video_dur}:size=320x240:rate=30",
        "-f", "lavfi", "-i",
        f"sine=frequency={freq}:duration={audio_dur}:sample_rate=44100",
        "-pix_fmt", "yuv420p", "-c:v", "libx264", "-c:a", "aac",
        path,
    ])
    return path


def _gen_video_only(path, dur):
    _run([
        get_ffmpeg_path(), "-y",
        "-f", "lavfi", "-i", f"testsrc=duration={dur}:size=320x240:rate=30",
        "-pix_fmt", "yuv420p", "-c:v", "libx264", "-an",
        path,
    ])
    return path


def _mean_volume_db(path, start=None, end=None):
    """volumedetect em janela opcional; retorna mean_volume em dB."""
    af = "volumedetect"
    if start is not None and end is not None:
        af = f"atrim={start}:{end},asetpts=PTS-STARTPTS,volumedetect"
    proc = subprocess.run(
        [get_ffmpeg_path(), "-i", path, "-af", af, "-f", "null", "-"],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, timeout=60,
    )
    m = re.search(r"mean_volume:\s*(-?\d+(?:\.\d+)?)\s*dB", proc.stderr or "")
    return float(m.group(1)) if m else None


class TestProbeAudioDuration(unittest.TestCase):
    """probe_media deve expor audio_duration_sec (item 48)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_rlb02_probe_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_equal_durations(self):
        p = _gen_av(os.path.join(self.tmp, "eq.mp4"), 2.0, 2.0)
        probe = probe_media(p)
        self.assertTrue(probe["has_audio"])
        self.assertAlmostEqual(probe["audio_duration_sec"], 2.0, delta=0.2)

    def test_audio_shorter_than_video(self):
        p = _gen_av(os.path.join(self.tmp, "short.mp4"), 3.0, 1.5)
        probe = probe_media(p)
        self.assertAlmostEqual(probe["audio_duration_sec"], 1.5, delta=0.2)

    def test_audio_longer_than_video(self):
        p = _gen_av(os.path.join(self.tmp, "long.mp4"), 1.0, 2.0)
        probe = probe_media(p)
        self.assertGreaterEqual(probe["audio_duration_sec"], 1.8)

    def test_no_audio_stream(self):
        p = _gen_video_only(os.path.join(self.tmp, "mute.mp4"), 1.5)
        probe = probe_media(p)
        self.assertFalse(probe["has_audio"])
        self.assertEqual(probe["audio_duration_sec"], 0.0)
        self.assertIn("duration_sec", probe)


class TestOriginalAudioRender(unittest.TestCase):
    """Caminho de render com keep_original_audio=True."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_rlb02_render_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _settings(self, **kw):
        kw.setdefault("min_scene_duration_sec", 0.5)
        kw.setdefault("width", 320)
        kw.setdefault("height", 240)
        return SlideVideoRenderSettings(**kw)

    def _scene(self, path, mode="loop", **kw):
        return VideoScene(
            id="r2" + os.urandom(3).hex(),
            order=1,
            source_video_path=path,
            playback_mode=mode,
            keep_original_audio=True,
            **kw,
        )

    def _render(self, scene, settings=None):
        out = os.path.join(self.tmp, "out_" + scene.id)
        render_scene(scene, out, settings or self._settings())
        return scene.rendered_video_path

    def test_loop_audio_plays_once_then_silence(self):
        # vídeo 1s + áudio 1s, min_scene=2 → target=2s: vídeo loopeia,
        # áudio toca UMA vez; janela [1,2] deve ser silêncio (itens 16/46).
        src = _gen_av(os.path.join(self.tmp, "loop1.mp4"), 1.0, 1.0)
        scene = self._scene(src, mode="loop")
        out = self._render(scene, self._settings(min_scene_duration_sec=2.0))
        probe = probe_media(out)
        self.assertAlmostEqual(probe["duration_sec"], 2.0, delta=0.4)
        first = _mean_volume_db(out, 0.0, 0.9)
        tail = _mean_volume_db(out, 1.1, 1.9)
        self.assertIsNotNone(first)
        self.assertGreater(first, -45.0)  # tom 440Hz presente
        self.assertLess(tail, first - 20)  # sem repetição do áudio

    def test_freeze_last_audio_once(self):
        # vídeo 0.8s + áudio 1.5s → target=1.5, visual congela (item 17/19).
        src = _gen_av(os.path.join(self.tmp, "frz.mp4"), 0.8, 1.5)
        out = self._render(self._scene(src, mode="freeze_last"))
        probe = probe_media(out)
        self.assertAlmostEqual(probe["duration_sec"], 1.5, delta=0.4)
        self.assertGreater(_mean_volume_db(out, 0.2, 1.3) or -99, -45.0)

    def test_trim_cuts_video_at_audio(self):
        # vídeo 3s + áudio 1.5s → vídeo corta no target (item 18/20).
        src = _gen_av(os.path.join(self.tmp, "trim.mp4"), 3.0, 1.5)
        out = self._render(self._scene(src, mode="trim"))
        self.assertAlmostEqual(
            probe_media(out)["duration_sec"], 1.5, delta=0.4)

    def test_no_silence_before(self):
        # silence_before_sec != 0 não desloca áudio original (item 21).
        src = _gen_av(os.path.join(self.tmp, "nosil.mp4"), 1.5, 1.5)
        out = self._render(
            self._scene(src),
            self._settings(silence_before_sec=0.4, silence_after_sec=0.4))
        self.assertGreater(_mean_volume_db(out, 0.0, 0.25) or -99, -45.0)

    def test_narration_pipeline_not_invoked(self):
        # loudnorm / trailing-trim / final-audio não rodam (itens 5/22/23).
        src = _gen_av(os.path.join(self.tmp, "pipe.mp4"), 1.2, 1.2)
        with mock.patch(
            "slide_render.scene_renderer._apply_loudnorm"
        ) as m_norm, mock.patch(
            "slide_render.scene_renderer._trim_trailing_silence"
        ) as m_trim, mock.patch(
            "slide_render.scene_renderer._build_final_audio"
        ) as m_final:
            self._render(self._scene(src), self._settings(
                normalize_narration=True, trim_trailing_silence=True))
        m_norm.assert_not_called()
        m_trim.assert_not_called()
        m_final.assert_not_called()

    def test_source_without_audio_raises(self):
        src = _gen_video_only(os.path.join(self.tmp, "mute.mp4"), 1.0)
        with self.assertRaises(FFmpegError) as ctx:
            self._render(self._scene(src))
        self.assertIn("áudio original", str(ctx.exception))
        self.assertNotIn(self.tmp, str(ctx.exception))  # sem path leak

    def test_output_format(self):
        src = _gen_av(os.path.join(self.tmp, "fmt.mp4"), 1.2, 1.2)
        out = self._render(self._scene(src))
        probe = probe_media(out)
        self.assertEqual(probe["video_codec"], "h264")
        self.assertEqual(probe["audio_codec"], "aac")
        self.assertAlmostEqual(probe["fps"], 30.0, delta=0.5)
        streams_ok = subprocess.run(
            [_ffprobe_bin(),
             "-v", "error", "-show_streams", "-print_format", "json", out],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, timeout=60)
        data = json.loads(streams_ok.stdout or "{}")
        astream = next(
            s for s in data["streams"] if s.get("codec_type") == "audio")
        self.assertEqual(int(astream["sample_rate"]), 48000)
        self.assertEqual(astream["channels"], 2)

    def test_custom_subtitle_over_original(self):
        src = _gen_av(os.path.join(self.tmp, "sub.mp4"), 1.2, 1.2)
        out = self._render(
            self._scene(src, subtitle_mode="custom",
                        subtitle_text="Legenda sobre áudio original"))
        self.assertTrue(os.path.exists(out))
        self.assertGreater(_mean_volume_db(out) or -99, -45.0)

    def test_auto_subtitle_without_text_produces_no_cues(self):
        src = _gen_av(os.path.join(self.tmp, "auto.mp4"), 1.0, 1.0)
        scene = self._scene(src, subtitle_mode="auto")
        out = self._render(scene)
        self.assertTrue(os.path.exists(out))  # zero cues, render OK

    def test_effects_preserve_original_audio(self):
        src = _gen_av(os.path.join(self.tmp, "fx.mp4"), 1.2, 1.2)
        out = self._render(
            self._scene(src, motion_effect="zoom_in", color_effect="grayscale"))
        self.assertGreater(_mean_volume_db(out) or -99, -45.0)

    def test_silent_control_unaffected(self):
        src = _gen_av(os.path.join(self.tmp, "ctl.mp4"), 1.2, 1.2)
        scene = VideoScene(id="ctl1", order=1, source_video_path=src,
                           playback_mode="loop", keep_original_audio=False)
        out = os.path.join(self.tmp, "out_ctl1")
        render_scene(scene, out, self._settings(min_scene_duration_sec=1.2))
        vol = _mean_volume_db(scene.rendered_video_path) or -99
        self.assertLess(vol, -60.0)  # controle silencioso


class TestEndpointOriginalAudio(unittest.TestCase):
    """Trust boundary do /api/slide-video/render para keep_original_audio."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_rlb02_ep_")
        cls.client = app.test_client()
        app.testing = True
        cls.video = _gen_av(os.path.join(cls.tmp, "ep_av.mp4"), 1.5, 1.5)
        cls.video_mute = _gen_video_only(
            os.path.join(cls.tmp, "ep_mute.mp4"), 1.5)
        cls.scene_path = cls._import(cls, cls.video)
        cls.mute_path = cls._import(cls, cls.video_mute)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _import(self, video_path):
        resp = self.client.post(
            "/api/slide-video/import",
            content_type="multipart/form-data",
            data={"videos": (io.BytesIO(open(video_path, "rb").read()),
                             os.path.basename(video_path))})
        assert resp.status_code == 200, resp.get_json()
        return resp.get_json()["scenes"][0]["path"]

    def _payload(self, scenes, **extra):
        return {
            "scenes": scenes,
            "settings": {"normalize_narration": False,
                         "trim_trailing_silence": False},
            "music": {"source": "none"},
            **extra,
        }

    def _post(self, payload):
        with mock.patch.object(
            job_manager, "enqueue", return_value="job-fake"
        ) as m_enqueue:
            resp = self.client.post(
                "/api/slide-video/render",
                content_type="application/json",
                data=json.dumps(payload))
        return resp, m_enqueue

    def _scene(self, **kw):
        base = {"id": "s1", "path": self.scene_path, "playback_mode": "loop"}
        base.update(kw)
        return base

    # ── strict boolean (item 8/42) ────────────────────────────────
    def test_boolean_true_accepted(self):
        resp, m = self._post(self._payload(
            [self._scene(keep_original_audio=True)]))
        self.assertEqual(resp.status_code, 200, resp.get_json())
        self.assertTrue(m.called)
        params = m.call_args.kwargs["params"]
        self.assertTrue(params["scenes"][0]["keep_original_audio"])

    def test_boolean_false_accepted(self):
        resp, m = self._post(self._payload(
            [self._scene(keep_original_audio=False)]))
        self.assertEqual(resp.status_code, 200, resp.get_json())
        self.assertTrue(m.called)

    def test_boolean_absent_defaults_false(self):
        resp, m = self._post(self._payload([self._scene()]))
        self.assertEqual(resp.status_code, 200, resp.get_json())
        params = m.call_args.kwargs["params"]
        self.assertFalse(params["scenes"][0]["keep_original_audio"])

    def test_boolean_invalid_values_rejected(self):
        for bad in ("true", "false", 1, 0, [], {}):
            resp, m = self._post(self._payload(
                [self._scene(keep_original_audio=bad)]))
            self.assertEqual(resp.status_code, 400,
                             f"{bad!r} deveria ser 400: {resp.get_json()}")
            self.assertFalse(m.called, f"{bad!r} chegou ao enqueue")

    # ── conflitos de fonte (item 9/43) ────────────────────────────
    def test_conflict_narration_text(self):
        resp, m = self._post(self._payload([self._scene(
            keep_original_audio=True, narration_text="texto")]))
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(m.called)

    def test_conflict_imported_audio_id(self):
        resp, m = self._post(self._payload([self._scene(
            keep_original_audio=True, imported_audio_id="x.mp3")]))
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(m.called)

    def test_conflict_imported_audio_path(self):
        resp, m = self._post(self._payload([self._scene(
            keep_original_audio=True, imported_audio_path="x.mp3")]))
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(m.called)

    # ── source sem áudio (item 7/44) ──────────────────────────────
    def test_no_audio_source_400_before_enqueue(self):
        resp, m = self._post(self._payload([self._scene(
            path=self.mute_path, keep_original_audio=True)]))
        self.assertEqual(resp.status_code, 400)
        self.assertIn("áudio", resp.get_json()["error"])
        self.assertFalse(m.called)

    def test_no_audio_source_silent_ok(self):
        resp, m = self._post(self._payload([self._scene(
            path=self.mute_path)]))
        self.assertEqual(resp.status_code, 200, resp.get_json())

    # ── transition guard (item 28/40/41) ──────────────────────────
    def _two(self, first_orig, second_orig, transition):
        s1 = {"id": "a", "path": self.scene_path,
              "transition_type": transition}
        s2 = {"id": "b", "path": self.scene_path}
        if transition != "cut":
            s1["transition_duration_sec"] = 0.3
        if first_orig:
            s1["keep_original_audio"] = True
        if second_orig:
            s2["keep_original_audio"] = True
        return [s1, s2]

    def test_fade_into_original_rejected(self):
        resp, m = self._post(self._payload(self._two(False, True, "fade")))
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Corte", resp.get_json()["error"])
        self.assertFalse(m.called)

    def test_fade_out_of_original_rejected(self):
        resp, m = self._post(self._payload(self._two(True, False, "fade")))
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(m.called)

    def test_fade_between_originals_rejected(self):
        resp, m = self._post(self._payload(self._two(True, True, "zoom")))
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(m.called)

    def test_cut_boundaries_accepted(self):
        resp, m = self._post(self._payload(self._two(True, False, "cut")))
        self.assertEqual(resp.status_code, 200, resp.get_json())
        self.assertTrue(m.called)


class TestOriginalAudioProject(unittest.TestCase):
    """render_project: cenas cut + música importada com ducking (item 39/40)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_rlb02_proj_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_original_plus_imported_music_ducking(self):
        from slide_render.background_music import BackgroundMusicConfig
        from slide_render.project_renderer import render_project

        src = _gen_av(os.path.join(self.tmp, "p1.mp4"), 1.2, 1.2)
        music = os.path.join(self.tmp, "music.mp3")
        _run([get_ffmpeg_path(), "-y",
              "-f", "lavfi", "-i",
              "sine=frequency=880:duration=3:sample_rate=44100",
              "-c:a", "libmp3lame", music])

        settings = SlideVideoRenderSettings(
            width=320, height=240, min_scene_duration_sec=0.5)
        scene = VideoScene(id="pm1", order=1, source_video_path=src,
                           keep_original_audio=True, playback_mode="loop")
        render_scene(scene, os.path.join(self.tmp, "s_pm1"), settings)

        out = render_project(
            [scene], os.path.join(self.tmp, "proj_out"), settings,
            music_config=BackgroundMusicConfig(
                path=music, volume=0.5, ducking_enabled=True,
                fade_in_sec=0.2, fade_out_sec=0.2))
        probe = probe_media(out)
        self.assertTrue(probe["has_audio"])
        self.assertGreater(_mean_volume_db(out) or -99, -45.0)


class TestVideoDurationSec(unittest.TestCase):
    """R2C: video_duration_sec distingue stream visual do container."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_rlb02_vd_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _probe_with_streams(self, streams, fmt_dur="1.8"):
        """probe_media com _run_ffprobe mockado — arquivo real só p/ exist()."""
        f = os.path.join(self.tmp, "stub.bin")
        with open(f, "wb") as fh:
            fh.write(b"x")
        with mock.patch(
            "slide_render.media_probe._run_ffprobe",
            return_value={"format": {"duration": fmt_dur}, "streams": streams},
        ):
            return probe_media(f)

    def test_video_duration_field_present(self):
        p = self._probe_with_streams([
            {"codec_type": "video", "duration": "0.8", "width": 320,
             "height": 240, "r_frame_rate": "30/1"},
            {"codec_type": "audio", "duration": "1.8"},
        ])
        self.assertAlmostEqual(p["duration_sec"], 1.8)       # container
        self.assertAlmostEqual(p["video_duration_sec"], 0.8) # stream visual
        self.assertAlmostEqual(p["audio_duration_sec"], 1.8)

    def test_video_duration_ts_time_base(self):
        p = self._probe_with_streams([
            {"codec_type": "video", "duration_ts": 12288,
             "time_base": "1/15360", "r_frame_rate": "30/1"},
            {"codec_type": "audio", "duration": "1.8"},
        ])
        self.assertAlmostEqual(p["video_duration_sec"], 0.8)

    def test_video_nb_frames_fallback(self):
        p = self._probe_with_streams([
            {"codec_type": "video", "nb_frames": 24,
             "r_frame_rate": "30/1"},
            {"codec_type": "audio", "duration": "1.8"},
        ])
        self.assertAlmostEqual(p["video_duration_sec"], 0.8)

    def test_audio_duration_ts_time_base(self):
        p = self._probe_with_streams([
            {"codec_type": "video", "duration": "0.8", "r_frame_rate": "30/1"},
            {"codec_type": "audio", "duration_ts": "79380",
             "time_base": "1/44100"},
        ])
        self.assertAlmostEqual(p["audio_duration_sec"], 1.8)

    def test_audio_format_fallback(self):
        p = self._probe_with_streams([
            {"codec_type": "video", "duration": "0.8", "r_frame_rate": "30/1"},
            {"codec_type": "audio"},  # sem duration nem duration_ts
        ], fmt_dur="1.8")
        self.assertAlmostEqual(p["audio_duration_sec"], 1.8)

    def test_invalid_time_base_falls_back(self):
        p = self._probe_with_streams([
            {"codec_type": "video", "duration_ts": 12288,
             "time_base": "1/0", "nb_frames": 24, "r_frame_rate": "30/1"},
            {"codec_type": "audio", "duration": "1.8"},
        ])
        self.assertAlmostEqual(p["video_duration_sec"], 0.8)  # nb_frames/fps

    def test_no_audio_zero(self):
        p = self._probe_with_streams([
            {"codec_type": "video", "duration": "2.0", "r_frame_rate": "30/1"},
        ], fmt_dur="2.0")
        self.assertEqual(p["audio_duration_sec"], 0.0)
        self.assertAlmostEqual(p["video_duration_sec"], 2.0)

    def test_real_fixture_short_video_long_audio(self):
        """Fixture real: container=1.8, stream de vídeo=0.8, áudio=1.8."""
        src = os.path.join(self.tmp, "shortv.mp4")
        _run([
            get_ffmpeg_path(), "-y",
            "-f", "lavfi", "-i", "color=red:size=160x120:duration=0.8:rate=30",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1.8",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", "-c:a", "aac", src,
        ])
        p = probe_media(src)
        self.assertAlmostEqual(p["duration_sec"], 1.8, places=1)
        self.assertAlmostEqual(p["video_duration_sec"], 0.8, places=1)
        self.assertAlmostEqual(p["audio_duration_sec"], 1.8, places=1)


class TestVisualStreamDuration(unittest.TestCase):
    """R2C: stream de vídeo do output deve cobrir o target (não só container)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_rlb02_vsd_")
        # Fixture A: vídeo 0.8s (vermelho→azul) + áudio 1.8s
        cls.src = os.path.join(cls.tmp, "fxA.mp4")
        _run([
            get_ffmpeg_path(), "-y",
            "-f", "lavfi", "-i", "color=red:size=160x120:duration=0.4:rate=30",
            "-f", "lavfi", "-i", "color=blue:size=160x120:duration=0.4:rate=30",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1.8",
            "-filter_complex", "[0:v][1:v]concat=n=2:v=1[v]",
            "-map", "[v]", "-map", "2:a",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", "-c:a", "aac", cls.src,
        ])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _render(self, mode):
        settings = SlideVideoRenderSettings(
            width=160, height=120, min_scene_duration_sec=0.5)
        scene = VideoScene(id=f"vsd_{mode}", order=1,
                           source_video_path=self.src, playback_mode=mode,
                           keep_original_audio=True)
        render_scene(scene, os.path.join(self.tmp, f"out_{mode}"), settings)
        return scene.rendered_video_path

    def _stream_durations(self, path):
        from slide_render.media_probe import _run_ffprobe
        raw = _run_ffprobe(path)
        vs = next(s for s in raw["streams"] if s["codec_type"] == "video")
        au = next(s for s in raw["streams"] if s["codec_type"] == "audio")
        return float(vs["duration"]), float(au["duration"])

    def _has_frame_at(self, path, t):
        out = os.path.join(self.tmp, f"fr_{os.path.basename(path)}_{t}.png")
        proc = subprocess.run(
            [get_ffmpeg_path(), "-y", "-ss", str(t), "-i", path,
             "-frames:v", "1", out],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, timeout=60)
        return proc.returncode == 0 and os.path.exists(out) \
            and os.path.getsize(out) > 0

    def test_loop_video_stream_covers_target(self):
        out = self._render("loop")
        v, a = self._stream_durations(out)
        self.assertAlmostEqual(v, 1.8, delta=0.15)
        self.assertAlmostEqual(a, 1.8, delta=0.15)
        self.assertTrue(self._has_frame_at(out, 1.7))

    def test_freeze_last_video_stream_covers_target(self):
        out = self._render("freeze_last")
        v, a = self._stream_durations(out)
        self.assertAlmostEqual(v, 1.8, delta=0.15)
        self.assertAlmostEqual(a, 1.8, delta=0.15)
        self.assertTrue(self._has_frame_at(out, 1.7))

    def test_trim_falls_back_to_freeze(self):
        out = self._render("trim")
        v, a = self._stream_durations(out)
        self.assertAlmostEqual(v, 1.8, delta=0.15)
        self.assertAlmostEqual(a, 1.8, delta=0.15)
        self.assertTrue(self._has_frame_at(out, 1.7))


class TestProbeErrorSanitization(unittest.TestCase):
    """R2C: preflight de áudio original não vaza path/stderr ao cliente."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_rlb02_san_")
        app.testing = True
        cls.client = app.test_client()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_corrupt_mp4_400_sanitized(self):
        # Arquivo deve estar DENTRO de uma media root para alcançar o
        # preflight de probe (fora da root → PathSecurityError antes).
        from app_desktop import UPLOADS_DIR
        corrupt = os.path.join(UPLOADS_DIR, "r2c_corrupt_probe.mp4")
        try:
            with open(corrupt, "wb") as f:
                f.write(b"GARBAGE_NOT_MP4" + b"x" * 2048)
            with mock.patch.object(job_manager, "enqueue") as m:
                resp = self.client.post(
                    "/api/slide-video/render", content_type="application/json",
                    data=json.dumps({
                        "scenes": [{"id": "c", "path": corrupt,
                                    "keep_original_audio": True}],
                        "settings": {}, "music": {"source": "none"},
                    }))
        finally:
            try:
                os.remove(corrupt)
            except OSError:
                pass
        self.assertEqual(resp.status_code, 400)
        body = resp.get_json().get("error", "")
        self.assertFalse(m.called)
        for leak in (corrupt, "appdata", "uploads", "ffprobe", "stderr",
                     "moov", "atom", os.sep):
            self.assertNotIn(leak.lower(), body.lower())


class TestReorderCanonicalizationWiring(unittest.TestCase):
    """R2C: reorder por botão e drag-drop compartilham a canonicalização
    de boundaries adjacentes a áudio original (helper no template)."""

    @classmethod
    def setUpClass(cls):
        tpl = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "templates", "videos_de_slides.html")
        with open(tpl, encoding="utf-8") as f:
            cls.html = f.read()

    def test_shared_helper_exists(self):
        self.assertIn("canonicalizeOriginalAudioBoundaries", self.html)
        self.assertIn("afterScenesReordered", self.html)

    def test_button_reorder_uses_shared_routine(self):
        m = re.search(
            r"window\.moveScene\s*=\s*\(idx,\s*delta\).*?\};",
            self.html, re.DOTALL)
        self.assertIsNotNone(m)
        self.assertIn("afterScenesReordered()", m.group(0))

    def test_drag_drop_uses_shared_routine(self):
        m = re.search(
            r"addEventListener\('drop'.*?\}\);",
            self.html, re.DOTALL)
        self.assertIsNotNone(m)
        self.assertIn("afterScenesReordered()", m.group(0))

    def test_helper_not_called_on_load(self):
        """Canonicalização NÃO roda no applyProject/renderScenes (legacy)."""
        for fn in re.findall(
            r"function (applyProject|renderScenes)\b.*?\n    \}",
            self.html, re.DOTALL):
            self.assertNotIn("canonicalizeOriginalAudioBoundaries", fn)


class TestFirstAudioStreamContract(unittest.TestCase):
    """R2E: 'áudio original' = PRIMEIRA faixa de áudio — normalizer deve
    mapear 0:a:0? explicitamente, não a seleção automática do FFmpeg."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_rlb02_multi_")
        # default no SEGUNDO stream — força a política real de seleção
        cls.src = os.path.join(cls.tmp, "multi.mp4")
        _run([
            get_ffmpeg_path(), "-y",
            "-f", "lavfi", "-i", "testsrc=duration=2.5:size=160x120:rate=30",
            "-f", "lavfi", "-i",
            "sine=frequency=440:duration=1.2:sample_rate=44100",
            "-f", "lavfi", "-i",
            "sine=frequency=880:duration=2.0:sample_rate=48000",
            "-filter_complex", "[2:a]aformat=channel_layouts=stereo[a1]",
            "-map", "0:v", "-map", "1:a", "-map", "[a1]",
            "-disposition:a:0", "0", "-disposition:a:1", "default",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", "-c:a", "aac",
            cls.src,
        ])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _band_db(self, path, freq):
        proc = subprocess.run(
            [get_ffmpeg_path(), "-i", path, "-af",
             f"bandpass=f={freq}:width_type=h:w=100,volumedetect",
             "-f", "null", "-"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, timeout=60)
        m = re.search(r"mean_volume:\s*(-?\d+(?:\.\d+)?)", proc.stderr or "")
        return float(m.group(1)) if m else -99.0

    def test_normalizer_keeps_first_audio_not_default(self):
        from slide_render.video_normalizer import normalize_video
        from slide_render.media_probe import _run_ffprobe
        out = os.path.join(self.tmp, "norm.mp4")
        normalize_video(self.src, out, SlideVideoRenderSettings(
            width=160, height=120))
        streams = _run_ffprobe(out)["streams"]
        audio = [s for s in streams if s["codec_type"] == "audio"]
        video = [s for s in streams if s["codec_type"] == "video"]
        self.assertEqual(len(video), 1)
        self.assertEqual(len(audio), 1)
        # stream 0 = 440Hz/1.2s — não o default 880Hz/2.0s
        self.assertAlmostEqual(float(audio[0]["duration"]), 1.2, delta=0.1)
        self.assertGreater(self._band_db(out, 440), -30.0)
        self.assertLess(self._band_db(out, 880), -40.0)

    def test_original_render_uses_first_audio(self):
        settings = SlideVideoRenderSettings(
            width=160, height=120, min_scene_duration_sec=0.5)
        scene = VideoScene(id="m_orig", order=1, source_video_path=self.src,
                           playback_mode="freeze_last",
                           keep_original_audio=True)
        render_scene(scene, os.path.join(self.tmp, "out"), settings)
        # target vem do stream 0 (1.2s); conteúdo deve ser 440Hz
        self.assertAlmostEqual(scene.output_duration_sec, 1.2, delta=0.15)
        self.assertGreater(self._band_db(scene.rendered_video_path, 440), -30.0)
        self.assertLess(self._band_db(scene.rendered_video_path, 880), -40.0)

    def test_no_audio_source_still_normalizes(self):
        from slide_render.video_normalizer import normalize_video
        from slide_render.media_probe import _run_ffprobe
        src = os.path.join(self.tmp, "mute.mp4")
        _gen_video_only(src, 0.5)
        out = os.path.join(self.tmp, "mute_norm.mp4")
        normalize_video(src, out, SlideVideoRenderSettings(
            width=160, height=120))
        streams = _run_ffprobe(out)["streams"]
        self.assertEqual(
            sum(1 for s in streams if s["codec_type"] == "audio"), 0)


class TestPtsOffsetAudio(unittest.TestCase):
    """R2E: fonte com audio start_time > 0 — asetpts deve zerar PTS ANTES
    do atrim, preservando o conteúdo completo da faixa."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_rlb02_pts_")
        cls.src = os.path.join(cls.tmp, "pts.mp4")
        _run([
            get_ffmpeg_path(), "-y",
            "-f", "lavfi", "-i",
            "testsrc=duration=1.5:size=160x120:rate=30",
            "-itsoffset", "0.7", "-f", "lavfi", "-i",
            "sine=frequency=440:duration=1.0:sample_rate=44100",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", "-c:a", "aac",
            cls.src,
        ])
        from slide_render.media_probe import _run_ffprobe
        raw = _run_ffprobe(cls.src)
        au = next(s for s in raw["streams"] if s["codec_type"] == "audio")
        cls.audio_start = float(au.get("start_time") or 0)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_source_has_offset(self):
        self.assertGreater(self.audio_start, 0.3)

    def test_output_starts_at_zero_and_preserves_content(self):
        from slide_render.media_probe import _run_ffprobe
        settings = SlideVideoRenderSettings(
            width=160, height=120, min_scene_duration_sec=0.5)
        scene = VideoScene(id="pts", order=1, source_video_path=self.src,
                           playback_mode="freeze_last",
                           keep_original_audio=True)
        render_scene(scene, os.path.join(self.tmp, "out"), settings)
        raw = _run_ffprobe(scene.rendered_video_path)
        au = next(s for s in raw["streams"] if s["codec_type"] == "audio")
        self.assertAlmostEqual(float(au.get("start_time") or 0), 0.0,
                               delta=0.05)
        # conteúdo ~1.0s preservado — não 0.3s (bug do atrim pré-asetpts)
        self.assertAlmostEqual(float(au["duration"]), 1.0, delta=0.2)
        self.assertGreater(_mean_volume_db(
            scene.rendered_video_path, 0.0, 0.25) or -99, -40.0)
        self.assertGreater(_mean_volume_db(
            scene.rendered_video_path, 0.7, 0.95) or -99, -40.0)


if __name__ == "__main__":
    unittest.main()
