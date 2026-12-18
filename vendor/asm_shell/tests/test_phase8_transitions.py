"""
Testes da Fase 8 — Transições e efeitos visuais (.asmproj v4).

Cobre:
- enums canônicos e validação estrita (incl. filter injection);
- migration v3→v4 com defaults forçados (anti-smuggling) e remoção de
  settings legadas transition_*;
- canonicalização da última cena (cut/0);
- cross-field audio safety (silence_after + silence_before);
- builders de efeitos (motion/color) — templates internos;
- mixed transition chain real (concat para cut + xfade para transições);
- audio boundary-silence compaction com preservação de fala;
- rejeição por silêncio insuficiente;
- fast path concat preservado;
- validação do endpoint /api/slide-video/render;
- campos no payload do cliente (project_from_client / to_client).
"""

import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from slide_project.exceptions import (
    ProjectValidationError,
    ProjectVersionError,
)
from slide_project.migrations import CURRENT_PROJECT_VERSION, migrate_project
from slide_project.models import (
    COLOR_EFFECTS,
    DEFAULT_SILENCE_AFTER_SEC,
    DEFAULT_SILENCE_BEFORE_SEC,
    MAX_TRANSITION_DURATION_SEC,
    MOTION_EFFECTS,
    TRANSITION_TYPES,
    ProjectScene,
    SlideProject,
)
from slide_project.serializer import (
    deserialize_project,
    project_from_client,
    project_to_client,
    serialize_project,
)
from slide_project.validator import PROJECT_FORMAT, validate_project
from slide_render.effects import (
    build_color_filter,
    build_motion_filter,
    build_scene_effect_filters,
)
from slide_render.exceptions import FFmpegError
from slide_render.models import SlideVideoRenderSettings, VideoScene
from slide_render.transitions import (
    TRANSITION_XFADE_NAMES,
    build_transition_filter_complex,
    compute_audio_boundary_trims,
    merge_scenes_with_transitions,
    needs_transition_path,
    scene_transition,
    validate_transition_timeline,
)
from utils.ffmpeg_resolver import get_ffmpeg_path

from tests.test_phase3_playback import _gen_audio, _gen_video


# ─────────────────────────────────────────────
# Fixtures
# ─────────────────────────────────────────────

def _manifest(version=4, scenes=None, settings=None, **over):
    d = {
        "format": PROJECT_FORMAT,
        "version": version,
        "project": {"id": "p8test01", "name": "P8"},
        "settings": settings if settings is not None else {},
        "scenes": scenes if scenes is not None else [
            {"id": "s1", "order": 1, "audio_source": "silent"},
        ],
    }
    d.update(over)
    return d


def _gen_scene(path, color, dur, freq=440, sb=0.3, sa=0.7):
    """Cena sintética estilo pipeline: vídeo colorido + áudio
    [silence_before + tom + silence_after]."""
    ffmpeg = get_ffmpeg_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tone = dur - sb - sa
    cmd = [
        ffmpeg, "-y",
        "-f", "lavfi", "-i",
        f"color={color}:size=1920x1080:duration={dur}:rate=30",
        "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={tone}",
        "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
        "-filter_complex",
        f"[2:a]atrim=0:{sb}[s0];[2:a]atrim=0:{sa}[s1];"
        f"[s0][1:a][s1]concat=n=3:v=0:a=1[a]",
        "-map", "0:v", "-map", "[a]",
        "-c:v", "libx264", "-preset", "fast", "-crf", "22",
        "-pix_fmt", "yuv420p",
        "-color_range", "tv", "-colorspace", "bt709",
        "-color_primaries", "bt709", "-color_trc", "bt709",
        "-r", "30", "-vsync", "cfr",
        "-c:a", "aac", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart",
        "-t", str(dur), path,
    ]
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg scene fixture failed: {proc.stderr.decode()[-400:]}")
    return path


def _probe(path):
    from slide_render.media_probe import probe_media
    return probe_media(path)


def _video_duration(path):
    p = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=duration",
         "-select_streams", "v:0", "-of", "json", path],
        capture_output=True, text=True)
    return float(json.loads(p.stdout)["streams"][0]["duration"])


def _frame_rgb(path, at_sec):
    p = subprocess.run(
        [get_ffmpeg_path(), "-ss", str(at_sec), "-i", path, "-frames:v", "1",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, timeout=120)
    d = p.stdout
    if not d:
        return (0, 0, 0)
    n = len(d) // 3
    return (sum(d[0::3]) / n, sum(d[1::3]) / n, sum(d[2::3]) / n)


def _silences(path):
    p = subprocess.run(
        [get_ffmpeg_path(), "-i", path, "-af",
         "silencedetect=noise=-40dB:d=0.05", "-f", "null", "-"],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, timeout=120)
    err = p.stderr.decode("utf-8", "replace")
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", err)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", err)]
    return list(zip(starts, ends))


def _mk_scene(sid, order, path, dur, ttype="cut", tdur=0.0):
    return VideoScene(
        id=sid, order=order, source_video_path=path,
        output_duration_sec=dur, rendered_video_path=path,
        transition_type=ttype, transition_duration_sec=tdur,
    )


# ─────────────────────────────────────────────
# Enums / validação estrita
# ─────────────────────────────────────────────

class TestVisualEnums(unittest.TestCase):

    def test_transition_enums_canonical(self):
        self.assertEqual(TRANSITION_TYPES,
                         {"cut", "fade", "slide_left", "slide_right", "zoom"})
        self.assertEqual(MOTION_EFFECTS,
                         {"none", "zoom_in", "zoom_out", "pan_left",
                          "pan_right", "ken_burns"})
        self.assertEqual(COLOR_EFFECTS, {"none", "grayscale", "warm", "cool"})

    def test_valid_visual_fields_accepted(self):
        d = _manifest(scenes=[
            {"id": "s1", "order": 1, "audio_source": "silent",
             "transition_type": "fade", "transition_duration_sec": 0.5,
             "motion_effect": "ken_burns", "color_effect": "warm"},
            {"id": "s2", "order": 2, "audio_source": "silent"},
        ])
        out = validate_project(d)
        s = out["scenes"][0]
        self.assertEqual(s["transition_type"], "fade")
        self.assertEqual(s["motion_effect"], "ken_burns")
        self.assertEqual(s["color_effect"], "warm")

    def test_all_transition_values_valid(self):
        for i, tt in enumerate(["fade", "slide_left", "slide_right", "zoom"]):
            d = _manifest(scenes=[
                {"id": "s1", "order": 1, "audio_source": "silent",
                 "transition_type": tt, "transition_duration_sec": 0.3},
                {"id": "s2", "order": 2, "audio_source": "silent"},
            ])
            validate_project(d)  # não deve levantar

    def test_filter_injection_transition_rejected(self):
        d = _manifest(scenes=[
            {"id": "s1", "order": 1, "audio_source": "silent",
             "transition_type": "fade;movie=evil"},
            {"id": "s2", "order": 2, "audio_source": "silent"},
        ])
        with self.assertRaises(ProjectValidationError):
            validate_project(d)

    def test_unknown_motion_rejected(self):
        d = _manifest(scenes=[
            {"id": "s1", "order": 1, "audio_source": "silent",
             "motion_effect": "spin;overlay=x"},
        ])
        with self.assertRaises(ProjectValidationError):
            validate_project(d)

    def test_unknown_color_rejected(self):
        d = _manifest(scenes=[
            {"id": "s1", "order": 1, "audio_source": "silent",
             "color_effect": "red'}movie=y"},
        ])
        with self.assertRaises(ProjectValidationError):
            validate_project(d)

    def test_duration_bool_rejected(self):
        d = _manifest(scenes=[
            {"id": "s1", "order": 1, "audio_source": "silent",
             "transition_type": "fade", "transition_duration_sec": True},
            {"id": "s2", "order": 2, "audio_source": "silent"},
        ])
        with self.assertRaises(ProjectValidationError):
            validate_project(d)

    def test_duration_string_rejected(self):
        d = _manifest(scenes=[
            {"id": "s1", "order": 1, "audio_source": "silent",
             "transition_type": "fade", "transition_duration_sec": "0.5"},
            {"id": "s2", "order": 2, "audio_source": "silent"},
        ])
        with self.assertRaises(ProjectValidationError):
            validate_project(d)

    def test_duration_nan_inf_rejected(self):
        for bad in (float("nan"), float("inf"), float("-inf")):
            d = _manifest(scenes=[
                {"id": "s1", "order": 1, "audio_source": "silent",
                 "transition_type": "fade", "transition_duration_sec": bad},
                {"id": "s2", "order": 2, "audio_source": "silent"},
            ])
            with self.assertRaises(ProjectValidationError):
                validate_project(d)

    def test_duration_negative_and_over_cap_rejected(self):
        for bad in (-0.1, 0.6, 5.0):
            d = _manifest(scenes=[
                {"id": "s1", "order": 1, "audio_source": "silent",
                 "transition_type": "fade", "transition_duration_sec": bad},
                {"id": "s2", "order": 2, "audio_source": "silent"},
            ])
            with self.assertRaises(ProjectValidationError):
                validate_project(d)

    def test_cut_with_nonzero_duration_rejected(self):
        d = _manifest(scenes=[
            {"id": "s1", "order": 1, "audio_source": "silent",
             "transition_type": "cut", "transition_duration_sec": 0.3},
            {"id": "s2", "order": 2, "audio_source": "silent"},
        ])
        with self.assertRaises(ProjectValidationError):
            validate_project(d)

    def test_transition_with_zero_duration_rejected(self):
        d = _manifest(scenes=[
            {"id": "s1", "order": 1, "audio_source": "silent",
             "transition_type": "fade", "transition_duration_sec": 0.0},
            {"id": "s2", "order": 2, "audio_source": "silent"},
        ])
        with self.assertRaises(ProjectValidationError):
            validate_project(d)

    def test_last_scene_must_be_cut(self):
        d = _manifest(scenes=[
            {"id": "s1", "order": 1, "audio_source": "silent"},
            {"id": "s2", "order": 2, "audio_source": "silent",
             "transition_type": "fade", "transition_duration_sec": 0.4},
        ])
        with self.assertRaises(ProjectValidationError):
            validate_project(d)

    def test_insufficient_silence_rejected(self):
        d = _manifest(
            settings={"silence_before_sec": 0.1, "silence_after_sec": 0.1},
            scenes=[
                {"id": "s1", "order": 1, "audio_source": "silent",
                 "transition_type": "fade", "transition_duration_sec": 0.5},
                {"id": "s2", "order": 2, "audio_source": "silent"},
            ])
        with self.assertRaises(ProjectValidationError):
            validate_project(d)

    def test_silence_boundary_exactly_at_limit_accepted(self):
        d = _manifest(
            settings={"silence_before_sec": 0.2, "silence_after_sec": 0.3},
            scenes=[
                {"id": "s1", "order": 1, "audio_source": "silent",
                 "transition_type": "fade", "transition_duration_sec": 0.5},
                {"id": "s2", "order": 2, "audio_source": "silent"},
            ])
        validate_project(d)

    def test_v4_fields_ignored_in_v3_manifest(self):
        """Campos v4 embutidos num manifesto v3 não são validados como v4
        (campos de versão futura) — a migração sobrescreve com defaults."""
        d = _manifest(version=3, scenes=[
            {"id": "s1", "order": 1, "audio_source": "silent",
             "transition_type": "fade;movie=evil",
             "transition_duration_sec": 99.0,
             "motion_effect": "hacked", "color_effect": "hacked"},
            {"id": "s2", "order": 2, "audio_source": "silent"},
        ])
        out = validate_project(d)  # não levanta
        self.assertEqual(out["scenes"][0]["transition_type"], "cut")
        self.assertEqual(out["scenes"][0]["motion_effect"], "none")


# ─────────────────────────────────────────────
# Migration v3→v4
# ─────────────────────────────────────────────

class TestV4Migration(unittest.TestCase):

    def test_current_version_is_5(self):
        self.assertEqual(CURRENT_PROJECT_VERSION, 5)

    def test_v3_migrates_with_visual_defaults(self):
        d = _manifest(version=3, scenes=[
            {"id": "s1", "order": 1, "audio_source": "silent"},
        ])
        mig = migrate_project(validate_project(d))
        self.assertEqual(mig["version"], 5)
        s = mig["scenes"][0]
        self.assertEqual(s["transition_type"], "cut")
        self.assertEqual(s["transition_duration_sec"], 0.0)
        self.assertEqual(s["motion_effect"], "none")
        self.assertEqual(s["color_effect"], "none")

    def test_v1_v2_chain_to_v5(self):
        for v in (1, 2):
            mig = migrate_project(validate_project(_manifest(version=v)))
            self.assertEqual(mig["version"], 5)

    def test_v4_anti_smuggling_scene_fields(self):
        """Manifesto version=3 com campos v4 embutidos → defaults."""
        d = _manifest(version=3, scenes=[
            {"id": "s1", "order": 1, "audio_source": "silent",
             "transition_type": "fade", "transition_duration_sec": 0.5,
             "motion_effect": "ken_burns", "color_effect": "warm"},
            {"id": "s2", "order": 2, "audio_source": "silent"},
        ])
        mig = migrate_project(validate_project(d))
        for s in mig["scenes"]:
            self.assertEqual(s["transition_type"], "cut")
            self.assertEqual(s["transition_duration_sec"], 0.0)
            self.assertEqual(s["motion_effect"], "none")
            self.assertEqual(s["color_effect"], "none")

    def test_v3_legacy_settings_not_promoted(self):
        """settings.transition_type=fade em v3 NUNCA produziu fade —
        a migração remove e não promove para as cenas."""
        d = _manifest(version=3,
                      settings={"transition_type": "fade",
                                "transition_duration_sec": 0.9},
                      scenes=[
                          {"id": "s1", "order": 1, "audio_source": "silent"},
                          {"id": "s2", "order": 2, "audio_source": "silent"},
                      ])
        mig = migrate_project(validate_project(d))
        self.assertNotIn("transition_type", mig["settings"])
        self.assertNotIn("transition_duration_sec", mig["settings"])
        for s in mig["scenes"]:
            self.assertEqual(s["transition_type"], "cut")

    def test_v4_roundtrip_preserves_visuals(self):
        p = SlideProject(id="p8test01", name="P", created_at="x", updated_at="x")
        p.scenes = [
            ProjectScene(id="s1", order=1, transition_type="fade",
                         transition_duration_sec=0.4,
                         motion_effect="zoom_in", color_effect="grayscale"),
            ProjectScene(id="s2", order=2),
        ]
        back = deserialize_project(serialize_project(p))
        s = back.scenes[0]
        self.assertEqual(s.transition_type, "fade")
        self.assertEqual(s.transition_duration_sec, 0.4)
        self.assertEqual(s.motion_effect, "zoom_in")
        self.assertEqual(s.color_effect, "grayscale")
        self.assertEqual(back.scenes[1].transition_type, "cut")

    def test_future_version_rejected(self):
        with self.assertRaises(ProjectVersionError):
            migrate_project(_manifest(version=6))

    def test_serialize_writes_v4_fields(self):
        p = SlideProject(id="p8test01", name="P", created_at="x", updated_at="x")
        p.scenes = [ProjectScene(id="s1", order=1, motion_effect="pan_left")]
        out = serialize_project(p)
        self.assertEqual(out["version"], 5)
        self.assertEqual(out["scenes"][0]["motion_effect"], "pan_left")
        self.assertNotIn("transition_type", out["settings"])


# ─────────────────────────────────────────────
# Client payload
# ─────────────────────────────────────────────

class TestClientPayload(unittest.TestCase):

    def _payload(self, scenes):
        return {
            "id": uuid.uuid4().hex, "name": "P8",
            "settings": {},
            "scenes": scenes,
        }

    def _scene(self, sid, **over):
        s = {"id": sid, "order": 1, "video_path": "D:/v.mp4",
             "audio_source": "silent"}
        s.update(over)
        return s

    def test_visual_fields_from_client(self):
        p = project_from_client(self._payload([
            self._scene("s1", order=1, transition_type="slide_left",
                        transition_duration_sec=0.3,
                        motion_effect="pan_right", color_effect="cool"),
            self._scene("s2", order=2),
        ]))
        s = p.scenes[0]
        self.assertEqual(s.transition_type, "slide_left")
        self.assertEqual(s.motion_effect, "pan_right")
        self.assertEqual(s.color_effect, "cool")
        c = project_to_client(p)
        self.assertEqual(c["scenes"][0]["transition_type"], "slide_left")
        self.assertEqual(c["scenes"][0]["motion_effect"], "pan_right")

    def test_client_defaults_absent_fields(self):
        p = project_from_client(self._payload([self._scene("s1")]))
        self.assertEqual(p.scenes[0].transition_type, "cut")
        self.assertEqual(p.scenes[0].motion_effect, "none")
        self.assertEqual(p.scenes[0].color_effect, "none")

    def test_client_bad_enum_rejected(self):
        with self.assertRaises(ProjectValidationError):
            project_from_client(self._payload([
                self._scene("s1", transition_type="fade;movie=x"),
            ]))

    def test_client_last_scene_canonicalized(self):
        p = project_from_client(self._payload([
            self._scene("s1", order=1, transition_type="fade",
                        transition_duration_sec=0.4),
            self._scene("s2", order=2, transition_type="zoom",
                        transition_duration_sec=0.4),
        ]))
        self.assertEqual(p.scenes[0].transition_type, "fade")
        self.assertEqual(p.scenes[1].transition_type, "cut")
        self.assertEqual(p.scenes[1].transition_duration_sec, 0.0)

    def test_client_insufficient_silence_rejected(self):
        payload = self._payload([
            self._scene("s1", order=1, transition_type="fade",
                        transition_duration_sec=0.5),
            self._scene("s2", order=2),
        ])
        payload["settings"] = {"silence_before_sec": 0.1,
                               "silence_after_sec": 0.1}
        with self.assertRaises(ProjectValidationError):
            project_from_client(payload)


# ─────────────────────────────────────────────
# Effects builders (unit)
# ─────────────────────────────────────────────

class TestEffectBuilders(unittest.TestCase):

    def test_none_returns_empty(self):
        self.assertEqual(
            build_scene_effect_filters("none", "none", 1920, 1080, 30, 5.0), "")
        self.assertIsNone(build_motion_filter("none", 1920, 1080, 30, 5.0))
        self.assertIsNone(build_color_filter("none"))

    def test_invalid_enums_rejected(self):
        with self.assertRaises(FFmpegError):
            build_motion_filter("evil;filter", 1920, 1080, 30, 5.0)
        with self.assertRaises(FFmpegError):
            build_color_filter("hack}")

    def test_zoom_in_out_filters(self):
        zi = build_motion_filter("zoom_in", 1920, 1080, 30, 5.0)
        zo = build_motion_filter("zoom_out", 1920, 1080, 30, 5.0)
        self.assertIn("zoompan", zi)
        self.assertIn("min(", zi)
        self.assertIn("max(", zo)
        self.assertIn("s=1920x1080", zi)

    def test_pan_filters_overscan_and_crop(self):
        for eff, xdir in (("pan_left", "1-t/"), ("pan_right", "t/")):
            f = build_motion_filter(eff, 1920, 1080, 30, 5.0)
            self.assertIn("scale=2112:1188", f)   # ~110% overscan, par
            self.assertIn("crop=1920:1080", f)
            self.assertIn(xdir, f)

    def test_ken_burns_filter(self):
        f = build_motion_filter("ken_burns", 1920, 1080, 30, 5.0)
        self.assertIn("zoompan", f)
        self.assertIn("x='", f)  # drift

    def test_color_filters(self):
        self.assertEqual(build_color_filter("grayscale"), "eq=saturation=0")
        self.assertIn("colortemperature", build_color_filter("warm"))
        self.assertIn("colortemperature", build_color_filter("cool"))
        self.assertNotIn("colorbalance", build_color_filter("warm") or "")
        self.assertNotIn("colorbalance", build_color_filter("cool") or "")

    def test_combined_motion_and_color(self):
        f = build_scene_effect_filters("zoom_in", "grayscale", 1920, 1080, 30, 5.0)
        self.assertIn("zoompan", f)
        self.assertIn("eq=saturation=0", f)


# ─────────────────────────────────────────────
# Transitions module (unit)
# ─────────────────────────────────────────────

class TestTransitionLogic(unittest.TestCase):

    def test_scene_transition_normalization(self):
        s = _mk_scene("a", 1, "x", 4.0, "cut", 0.0)
        self.assertEqual(scene_transition(s), ("cut", 0.0))
        s.transition_type = "fade"; s.transition_duration_sec = 0.0
        self.assertEqual(scene_transition(s), ("cut", 0.0))  # t=0 → cut
        s.transition_duration_sec = 0.4
        self.assertEqual(scene_transition(s), ("fade", 0.4))

    def test_needs_transition_path(self):
        scenes = [_mk_scene("a", 1, "x", 4.0),
                  _mk_scene("b", 2, "x", 4.0)]
        self.assertFalse(needs_transition_path(scenes))
        scenes[0].transition_type = "fade"
        scenes[0].transition_duration_sec = 0.5
        self.assertTrue(needs_transition_path(scenes))

    def test_audio_trims_default(self):
        heads, tails = compute_audio_boundary_trims([("fade", 0.5)], 0.3, 0.7)
        self.assertEqual(tails, [0.5, 0.0])
        self.assertEqual(heads, [0.0, 0.0])

    def test_audio_trims_split(self):
        heads, tails = compute_audio_boundary_trims([("fade", 0.5)], 0.3, 0.2)
        self.assertEqual(tails, [0.2, 0.0])
        self.assertEqual(heads, [0.0, 0.3])

    def test_audio_trims_insufficient_rejected(self):
        with self.assertRaises(FFmpegError):
            compute_audio_boundary_trims([("fade", 0.5)], 0.1, 0.1)

    def test_filter_graph_offsets_incremental(self):
        fc, dur = build_transition_filter_complex(
            [4.0, 5.0, 3.0],
            [("fade", 0.5), ("slide_left", 0.3)],
            0.3, 0.7, 30)
        self.assertAlmostEqual(dur, 12.0 - 0.8)
        self.assertIn("offset=3.500000", fc)   # 4.0 - 0.5
        self.assertIn("offset=8.200000", fc)   # (4+5-0.5) - 0.3
        self.assertIn("xfade=transition=fade", fc)
        self.assertIn("xfade=transition=slideleft", fc)

    def test_cut_uses_concat_never_xfade_zero(self):
        fc, dur = build_transition_filter_complex(
            [4.0, 5.0, 3.0],
            [("fade", 0.5), ("cut", 0.0)],
            0.3, 0.7, 30)
        self.assertNotIn("duration=0.0", fc)
        self.assertIn("concat=n=2:v=1:a=0", fc)
        # normalização após cada boundary
        self.assertEqual(fc.count("setpts=PTS-STARTPTS,fps=30"), 3 + 2)

    def test_transition_duration_over_scene_rejected(self):
        # cap global 0.5 não dispara; o bound é min(durA,durB) - 1 frame
        with self.assertRaises(FFmpegError):
            build_transition_filter_complex(
                [0.5, 5.0], [("fade", 0.5)], 0.3, 0.7, 30)

    def test_transition_duration_over_global_cap_rejected(self):
        with self.assertRaises(FFmpegError):
            build_transition_filter_complex(
                [5.0, 5.0], [("fade", 0.6)], 0.3, 0.7, 30)

    def test_transition_map_internal_only(self):
        self.assertNotIn("cut", TRANSITION_XFADE_NAMES)
        self.assertEqual(TRANSITION_XFADE_NAMES["slide_left"], "slideleft")
        self.assertEqual(TRANSITION_XFADE_NAMES["zoom"], "zoomin")


# ─────────────────────────────────────────────
# Real FFmpeg — mixed chain + effects + compaction
# ─────────────────────────────────────────────

class TestRealTransitions(unittest.TestCase):
    """Provas reais no FFmpeg do runtime (pesado — ~1 min)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_p8_real_")
        cls.settings = SlideVideoRenderSettings()
        colors = [("red", 4.0, 440), ("green", 5.0, 520), ("blue", 3.0, 600),
                  ("yellow", 4.0, 700), ("magenta", 3.5, 800)]
        cls.paths, cls.durs = [], []
        for i, (c, d, f) in enumerate(colors):
            p = _gen_scene(os.path.join(cls.tmp, f"s{i}.mp4"), c, d, f)
            cls.paths.append(p)
            cls.durs.append(d)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_mixed_chain_fade_cut_slide_cut(self):
        scenes = [
            _mk_scene("a", 1, self.paths[0], 4.0, "fade", 0.5),
            _mk_scene("b", 2, self.paths[1], 5.0, "cut", 0.0),
            _mk_scene("c", 3, self.paths[2], 3.0, "slide_left", 0.3),
            _mk_scene("d", 4, self.paths[3], 4.0, "cut", 0.0),
            _mk_scene("e", 5, self.paths[4], 3.5, "cut", 0.0),
        ]
        out = os.path.join(self.tmp, "mixed.mp4")
        merge_scenes_with_transitions(
            scenes, self.paths, out, self.settings)
        vdur = _video_duration(out)
        # ~1 frame de quantização por boundary xfade (mesmo observado no gate
        # 8A); tolerância 0.1s cobre sem esconder erro de fórmula real.
        self.assertAlmostEqual(vdur, 18.7, delta=0.1)
        p = _probe(out)
        self.assertEqual(p["video_codec"], "h264")
        self.assertEqual(p["width"], 1920)
        self.assertEqual(p["height"], 1080)
        # ordem visual: vermelho ~2s, verde ~6s, azul ~10s, amarelo ~13s
        self.assertGreater(_frame_rgb(out, 2.0)[0], 150)
        self.assertGreater(_frame_rgb(out, 6.0)[1], 100)
        self.assertGreater(_frame_rgb(out, 10.0)[2], 150)
        self.assertGreater(_frame_rgb(out, 13.0)[0], 150)

    def test_alternating_7_scenes(self):
        """cut→fade→cut→slideright→zoom→cut — offsets posteriores ok."""
        extra = [
            _gen_scene(os.path.join(self.tmp, "s5.mp4"), "cyan", 3.0, 350),
            _gen_scene(os.path.join(self.tmp, "s6.mp4"), "0x404040", 2.5, 450),
        ]
        paths = self.paths + extra
        durs = self.durs + [3.0, 2.5]
        trs = [("cut", 0.0), ("fade", 0.5), ("cut", 0.0),
               ("slide_right", 0.4), ("zoom", 0.3), ("cut", 0.0)]
        scenes = [
            _mk_scene(f"s{i}", i + 1, paths[i], durs[i], trs[i][0], trs[i][1])
            for i in range(6)
        ] + [_mk_scene("s6", 7, paths[6], durs[6])]
        out = os.path.join(self.tmp, "mixed7.mp4")
        merge_scenes_with_transitions(scenes, paths, out, self.settings)
        self.assertAlmostEqual(
            _video_duration(out), sum(durs) - 1.2, delta=0.15)

    def test_audio_compaction_preserves_speech(self):
        """Tons distintos por cena; compaction remove só silêncio de fronteira."""
        scenes = [
            _mk_scene("a", 1, self.paths[0], 4.0, "fade", 0.5),
            _mk_scene("b", 2, self.paths[1], 5.0, "cut", 0.0),
        ]
        out = os.path.join(self.tmp, "compact.mp4")
        merge_scenes_with_transitions(
            scenes, self.paths[:2], out, self.settings)
        sil = _silences(out)
        # Layout esperado: sil inicial 0-0.3; tom A 0.3-3.3; gap de fronteira;
        # tom B; sil final. Nenhum silêncio INTERNO ao tom.
        self.assertLessEqual(len(sil), 5)
        # primeiro silêncio ≈ silence_before
        self.assertAlmostEqual(sil[0][0], 0.0, delta=0.05)
        self.assertAlmostEqual(sil[0][1], 0.3, delta=0.1)
        # vídeo: 4+5-0.5 = 8.5 (±quantização de frame do xfade)
        self.assertAlmostEqual(_video_duration(out), 8.5, delta=0.1)

    def test_cancelled_check(self):
        from slide_render.ffmpeg_runner import FFmpegCancelledError
        scenes = [
            _mk_scene("a", 1, self.paths[0], 4.0, "fade", 0.5),
            _mk_scene("b", 2, self.paths[1], 5.0),
        ]
        with self.assertRaises(FFmpegCancelledError):
            merge_scenes_with_transitions(
                scenes, self.paths[:2],
                os.path.join(self.tmp, "cancelled.mp4"),
                self.settings,
                cancelled_check=lambda: True)


class TestRealEffects(unittest.TestCase):
    """Efeitos aplicados sobre vídeo real via ffmpeg do runtime."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_p8_fx_")
        cls.src = _gen_video(
            os.path.join(cls.tmp, "src.mp4"), 3.0, 640, 360)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _apply(self, effects_vf, name):
        out = os.path.join(self.tmp, f"{name}.mp4")
        vf = f"scale=1920:1080,format=yuv420p,{effects_vf}"
        cmd = [get_ffmpeg_path(), "-y", "-i", self.src,
               "-vf", vf, "-c:v", "libx264", "-preset", "fast",
               "-pix_fmt", "yuv420p", "-r", "30", "-t", "3", out]
        p = subprocess.run(cmd, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr.decode()[-400:])
        return out

    def test_zoom_in_real(self):
        vf = build_motion_filter("zoom_in", 1920, 1080, 30, 3.0)
        out = self._apply(vf, "zi")
        p = _probe(out)
        self.assertEqual((p["width"], p["height"]), (1920, 1080))
        self.assertAlmostEqual(p["duration_sec"], 3.0, delta=0.1)

    def test_pan_real(self):
        for eff in ("pan_left", "pan_right"):
            vf = build_motion_filter(eff, 1920, 1080, 30, 3.0)
            out = self._apply(vf, eff)
            self.assertEqual(_probe(out)["width"], 1920)

    def test_ken_burns_real(self):
        vf = build_motion_filter("ken_burns", 1920, 1080, 30, 3.0)
        out = self._apply(vf, "kb")
        self.assertAlmostEqual(_probe(out)["duration_sec"], 3.0, delta=0.1)

    def test_grayscale_real(self):
        out = self._apply(build_color_filter("grayscale"), "gray")
        r, g, b = _frame_rgb(out, 1.0)
        self.assertAlmostEqual(r, g, delta=8)
        self.assertAlmostEqual(g, b, delta=8)

    def test_warm_cool_real(self):
        warm = self._apply(build_color_filter("warm"), "warm")
        cool = self._apply(build_color_filter("cool"), "cool")
        rw, gw, bw = _frame_rgb(warm, 1.0)
        rc, gc, bc = _frame_rgb(cool, 1.0)
        self.assertGreater(rw, bw)   # warm: mais vermelho
        self.assertGreater(bc, rc)   # cool: mais azul


# ─────────────────────────────────────────────
# Scene renderer: efeitos veem a timeline FINAL (loop/freeze/trim)
# ─────────────────────────────────────────────

class TestSceneRendererEffects(unittest.TestCase):
    """Prova que motion/color são injetados DEPOIS de fit/playback/setpts
    e ANTES das legendas, em todos os modos de playback."""

    def _render_capture_vf(self, tmp, mode, motion="zoom_in",
                           color="grayscale", src_dur=1.0, wav_dur=2.5,
                           with_sub=True):
        import slide_render.scene_renderer as sr
        src = _gen_video(os.path.join(tmp, "src.mp4"), src_dur, 640, 360)
        wav = _gen_audio(os.path.join(tmp, "n.wav"), wav_dur)
        scene = VideoScene(
            id="fx", order=1, source_video_path=src,
            narration_audio_path=wav, use_imported_audio=True,
            playback_mode=mode,
            motion_effect=motion, color_effect=color,
            subtitle_mode="custom" if with_sub else "none",
            subtitle_text="Legenda de teste" if with_sub else None,
        )
        captured = []
        orig = sr.run_ffmpeg

        def spy(cmd, out, **kw):
            captured.append(list(cmd))
            return orig(cmd, out, **kw)

        with unittest.mock.patch.object(sr, "run_ffmpeg", spy):
            scene = sr.render_scene(scene, tmp, SlideVideoRenderSettings())
        vf = captured[-1][captured[-1].index("-vf") + 1]
        return scene, vf

    def test_loop_effect_on_final_timeline(self):
        tmp = tempfile.mkdtemp(prefix="asm_p8_loop_")
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        scene, vf = self._render_capture_vf(tmp, "loop")
        # playback trim antes do efeito; zoompan denominador usa a
        # duração FINAL (~3.5s), não o source de 1s → efeito não reinicia
        self.assertIn("trim=0:", vf)
        self.assertLess(vf.index("trim=0:"), vf.index("zoompan"))
        frames = int(round(scene.output_duration_sec * 30))
        self.assertIn(f"on/{frames}", vf)
        self.assertGreater(frames, 90)  # >> 30 do source 1s

    def test_freeze_last_effect_keeps_camera_moving(self):
        tmp = tempfile.mkdtemp(prefix="asm_p8_freeze_")
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        scene, vf = self._render_capture_vf(
            tmp, "freeze_last", motion="ken_burns")
        self.assertIn("tpad=stop_mode=clone", vf)
        self.assertLess(vf.index("tpad"), vf.index("zoompan"))
        frames = int(round(scene.output_duration_sec * 30))
        self.assertIn(f"on/{frames}", vf)

    def test_trim_effect_ends_with_scene(self):
        tmp = tempfile.mkdtemp(prefix="asm_p8_trim_")
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        scene, vf = self._render_capture_vf(
            tmp, "trim", motion="pan_right", src_dur=6.0)
        self.assertIn("trim=0:", vf)
        self.assertLess(vf.index("trim=0:"), vf.index("crop="))
        frames = int(round(scene.output_duration_sec * 30))
        dur = f"{scene.output_duration_sec:.6f}"
        self.assertIn(f"t/{dur}", vf)

    def test_subtitles_after_effects_in_vf(self):
        tmp = tempfile.mkdtemp(prefix="asm_p8_sub_")
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        _, vf = self._render_capture_vf(tmp, "loop", with_sub=True)
        self.assertIn("subtitles=", vf)
        self.assertLess(vf.index("zoompan"), vf.index("subtitles="))
        self.assertLess(vf.index("eq=saturation=0"), vf.index("subtitles="))

    def test_no_effects_vf_unchanged(self):
        tmp = tempfile.mkdtemp(prefix="asm_p8_noefx_")
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        _, vf = self._render_capture_vf(
            tmp, "loop", motion="none", color="none")
        self.assertNotIn("zoompan", vf)
        self.assertNotIn("colortemperature", vf)


# ─────────────────────────────────────────────
# Fast path + render endpoint
# ─────────────────────────────────────────────

class TestFastPath(unittest.TestCase):

    def test_render_project_all_cut_uses_concat(self):
        from slide_render.project_renderer import render_project
        tmp = tempfile.mkdtemp(prefix="asm_p8_fp_")
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        p1 = _gen_scene(os.path.join(tmp, "a.mp4"), "red", 2.0, 440)
        p2 = _gen_scene(os.path.join(tmp, "b.mp4"), "blue", 2.0, 550)
        scenes = [_mk_scene("a", 1, p1, 2.0), _mk_scene("b", 2, p2, 2.0)]
        out = render_project(scenes, tmp, SlideVideoRenderSettings())
        # concat demuxer escreve concat.txt — prova de que o fast path
        # estável foi usado (nenhum filter_complex novo).
        self.assertTrue(os.path.exists(os.path.join(tmp, "concat.txt")))
        self.assertAlmostEqual(_video_duration(out), 4.0, delta=0.1)


class TestRenderEndpoint(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from app_desktop import app
        from config.settings import UPLOADS_DIR
        cls.client = app.test_client()
        # vídeo precisa estar sob raiz permitida (mesma convenção dos
        # testes de render da Fase 6)
        cls.video = os.path.join(
            UPLOADS_DIR, f"p8test_{uuid.uuid4().hex}.mp4")
        _gen_video(cls.video, 2.0, 320, 180)

    @classmethod
    def tearDownClass(cls):
        try:
            os.remove(cls.video)
        except OSError:
            pass

    def _post(self, scenes):
        return self.client.post("/api/slide-video/render", json={
            "scenes": scenes, "settings": {}})

    def test_transition_injection_rejected_400(self):
        r = self._post([{
            "id": "s1", "path": self.video,
            "transition_type": "fade;movie=/etc/passwd",
        }])
        self.assertEqual(r.status_code, 400)

    def test_motion_injection_rejected_400(self):
        r = self._post([{
            "id": "s1", "path": self.video,
            "motion_effect": "x;movie=y",
        }])
        self.assertEqual(r.status_code, 400)

    def test_color_injection_rejected_400(self):
        r = self._post([{
            "id": "s1", "path": self.video,
            "color_effect": "hack'}",
        }])
        self.assertEqual(r.status_code, 400)

    def test_bool_duration_rejected_400(self):
        r = self._post([
            {"id": "s1", "path": self.video,
             "transition_type": "fade", "transition_duration_sec": True},
            {"id": "s2", "path": self.video},
        ])
        self.assertEqual(r.status_code, 400)

    def test_valid_transition_accepted_200(self):
        # mock do enqueue evita job real em background (race com teardown)
        from unittest import mock
        with mock.patch("app_desktop.job_manager.enqueue",
                        return_value="fake-job"):
            r = self._post([
                {"id": "s1", "path": self.video,
                 "transition_type": "fade", "transition_duration_sec": 0.3},
                {"id": "s2", "path": self.video},
            ])
        self.assertEqual(r.status_code, 200)
        self.assertIn("job_id", r.get_json())

    def test_insufficient_silence_rejected_400(self):
        from unittest import mock
        with mock.patch("app_desktop.job_manager.enqueue",
                        return_value="fake-job"):
            r = self._post([
                {"id": "s1", "path": self.video,
                 "transition_type": "fade", "transition_duration_sec": 0.5},
                {"id": "s2", "path": self.video},
            ])
            # defaults 0.3+0.7=1.0 ≥ 0.5 → aceito
            self.assertEqual(r.status_code, 200)
            r = self.client.post("/api/slide-video/render", json={
                "scenes": [
                    {"id": "s1", "path": self.video,
                     "transition_type": "fade",
                     "transition_duration_sec": 0.5},
                    {"id": "s2", "path": self.video},
                ],
                "settings": {"silence_before_sec": 0.1,
                             "silence_after_sec": 0.1}})
        self.assertEqual(r.status_code, 400)


# ─────────────────────────────────────────────
# F8D — invariante cumulativa + last-scene estrito
# ─────────────────────────────────────────────

class TestCumulativeTransitionSafety(unittest.TestCase):
    """
    F8C-01: a soma incoming+outgoing das transições adjacentes a uma
    cena deve caber na janela segura (duração - 1 frame). Reproduzido
    na auditoria 8C: A=2.0/B=0.6/C=2.0 com fade0.4+slide0.4 renderizava
    com B sem janela própria.
    """

    def test_helper_rejects_cumulative_overlap(self):
        scenes = [
            _mk_scene("a", 1, "x", 2.0, "fade", 0.4),
            _mk_scene("b", 2, "x", 0.6, "slide_left", 0.4),
            _mk_scene("c", 3, "x", 2.0),
        ]
        with self.assertRaises(FFmpegError) as ctx:
            validate_transition_timeline(scenes, 30)
        # diagnóstico identifica a cena e os dois lados
        self.assertIn("b", str(ctx.exception))

    def test_build_graph_rejects_cumulative_overlap(self):
        with self.assertRaises(FFmpegError):
            build_transition_filter_complex(
                [2.0, 0.6, 2.0],
                [("fade", 0.4), ("slide_left", 0.4)],
                0.3, 0.7, 30)

    def test_invalid_case_never_calls_ffmpeg(self):
        """Repro 8C: merge deve falhar antes de run_ffmpeg."""
        with unittest.mock.patch(
                "slide_render.transitions.run_ffmpeg") as m_ff:
            scenes = [
                _mk_scene("a", 1, "x.mp4", 2.0, "fade", 0.4),
                _mk_scene("b", 2, "y.mp4", 0.6, "slide_left", 0.4),
                _mk_scene("c", 3, "z.mp4", 2.0),
            ]
            with self.assertRaises(FFmpegError):
                merge_scenes_with_transitions(
                    scenes, ["x.mp4", "y.mp4", "z.mp4"],
                    "out.mp4", SlideVideoRenderSettings())
        m_ff.assert_not_called()

    def test_valid_middle_scene_accepted(self):
        # 0.4 + 0.4 = 0.8 <= 1.0 - 1/30 ≈ 0.9667
        scenes = [
            _mk_scene("a", 1, "x", 2.0, "fade", 0.4),
            _mk_scene("b", 2, "x", 1.0, "slide_left", 0.4),
            _mk_scene("c", 3, "x", 2.0),
        ]
        validate_transition_timeline(scenes, 30)  # não levanta
        fc, dur = build_transition_filter_complex(
            [2.0, 1.0, 2.0],
            [("fade", 0.4), ("slide_left", 0.4)],
            0.3, 0.7, 30)
        self.assertAlmostEqual(dur, 4.2, delta=0.05)

    def test_first_scene_invariant(self):
        # primeira cena: só outgoing conta — 0.5 > 0.5 - 1/30 → rejeita
        scenes = [
            _mk_scene("a", 1, "x", 0.5, "fade", 0.5),
            _mk_scene("b", 2, "x", 4.0, "cut", 0.0),
            _mk_scene("c", 3, "x", 4.0),
        ]
        with self.assertRaises(FFmpegError):
            validate_transition_timeline(scenes, 30)

    def test_last_scene_invariant(self):
        # última cena: só incoming conta; outgoing da última é ignorado
        scenes = [
            _mk_scene("a", 1, "x", 4.0),
            _mk_scene("b", 2, "x", 4.0, "zoom", 0.5),
            _mk_scene("c", 3, "x", 0.5),  # incoming 0.5 > 0.5-1/30
        ]
        with self.assertRaises(FFmpegError):
            validate_transition_timeline(scenes, 30)

    def test_cut_contributes_zero(self):
        # B curta (0.6) com cut de saída: só incoming 0.5 conta → passa
        scenes = [
            _mk_scene("a", 1, "x", 2.0, "fade", 0.5),
            _mk_scene("b", 2, "x", 0.6, "cut", 0.0),
            _mk_scene("c", 3, "x", 2.0),
        ]
        validate_transition_timeline(scenes, 30)

    def test_threshold_accept(self):
        # dur B=1.0, janela segura = 0.9667; 0.4833+0.4833=0.9666 ≤ limite
        scenes = [
            _mk_scene("a", 1, "x", 3.0, "fade", 0.4833),
            _mk_scene("b", 2, "x", 1.0, "zoom", 0.4833),
            _mk_scene("c", 3, "x", 3.0),
        ]
        validate_transition_timeline(scenes, 30)

    def test_threshold_reject(self):
        # 0.49+0.49 = 0.98 > 1.0 - 1/30 ≈ 0.9667
        scenes = [
            _mk_scene("a", 1, "x", 3.0, "fade", 0.49),
            _mk_scene("b", 2, "x", 1.0, "zoom", 0.49),
            _mk_scene("c", 3, "x", 3.0),
        ]
        with self.assertRaises(FFmpegError):
            validate_transition_timeline(scenes, 30)

    def test_five_scene_cumulative(self):
        # fade / cut / slide / zoom / cut — cena 3 curta demais
        scenes = [
            _mk_scene("a", 1, "x", 3.0, "fade", 0.4),
            _mk_scene("b", 2, "x", 3.0, "cut", 0.0),
            _mk_scene("c", 3, "x", 0.7, "slide_right", 0.4),
            _mk_scene("d", 4, "x", 3.0, "zoom", 0.4),
            _mk_scene("e", 5, "x", 3.0),
        ]
        # c: incoming 0 (cut b→c), outgoing 0.4 → ok;
        # d: incoming 0.4 + outgoing 0.4 = 0.8 <= 2.967 → ok;
        # b: incoming 0.4 → ok. Torna c curta de verdade:
        scenes[2].output_duration_sec = 0.7  # já era; força falha via d
        scenes[3].output_duration_sec = 0.75  # in 0.4 + out 0.4 > 0.7167
        with self.assertRaises(FFmpegError):
            validate_transition_timeline(scenes, 30)
        # mesmo layout com d longa passa
        scenes[3].output_duration_sec = 3.0
        validate_transition_timeline(scenes, 30)

    def test_audio_empty_guard(self):
        # cena de duração ~0 com boundaries cut: vídeo não falha,
        # mas o atrim end<=start deve rejeitar antes do FFmpeg.
        with self.assertRaises(FFmpegError):
            build_transition_filter_complex(
                [1.0, 0.0, 1.0],
                [("cut", 0.0), ("cut", 0.0)],
                0.3, 0.7, 30)


class TestCumulativeRealRender(unittest.TestCase):
    """Prova real: caso válido do par repro da auditoria 8C."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_p8d_real_")
        cls.settings = SlideVideoRenderSettings()
        cls.p_a = _gen_scene(os.path.join(cls.tmp, "a.mp4"), "red", 2.0, 440)
        cls.p_b = _gen_scene(os.path.join(cls.tmp, "b.mp4"), "green", 1.0, 520)
        cls.p_c = _gen_scene(os.path.join(cls.tmp, "c.mp4"), "blue", 2.0, 600)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_valid_middle_scene_renders(self):
        scenes = [
            _mk_scene("a", 1, self.p_a, 2.0, "fade", 0.4),
            _mk_scene("b", 2, self.p_b, 1.0, "slide_left", 0.4),
            _mk_scene("c", 3, self.p_c, 2.0),
        ]
        out = os.path.join(self.tmp, "valid_mid.mp4")
        merge_scenes_with_transitions(
            scenes, [self.p_a, self.p_b, self.p_c], out, self.settings)
        # esperado matemático: 2+1+2 - 0.4 - 0.4 = 4.2 (±quantização ≤2f)
        self.assertAlmostEqual(_video_duration(out), 4.2, delta=0.1)
        # janela solo de B existe: ~2.0s puro verde
        self.assertGreater(_frame_rgb(out, 2.1)[1], 100)


class TestStrictLastSceneEndpoint(unittest.TestCase):
    """F8C-02: /render rejeita última cena explicitamente non-cut."""

    @classmethod
    def setUpClass(cls):
        from app_desktop import app
        from config.settings import UPLOADS_DIR
        cls.client = app.test_client()
        cls.video = os.path.join(
            UPLOADS_DIR, f"p8dtest_{uuid.uuid4().hex}.mp4")
        _gen_video(cls.video, 2.0, 320, 180)

    @classmethod
    def tearDownClass(cls):
        try:
            os.remove(cls.video)
        except OSError:
            pass

    def _post(self, scenes):
        from unittest import mock
        with mock.patch("app_desktop.job_manager.enqueue",
                        return_value="fake-job"):
            return self.client.post("/api/slide-video/render", json={
                "scenes": scenes, "settings": {}})

    def test_last_fade_rejected_400(self):
        r = self._post([
            {"id": "s1", "path": self.video},
            {"id": "s2", "path": self.video,
             "transition_type": "fade", "transition_duration_sec": 0.5},
        ])
        self.assertEqual(r.status_code, 400)
        self.assertIn("ltima", r.get_json()["error"])

    def test_last_fade_zero_duration_rejected_400(self):
        # transition_type explícito non-cut já é inválido (validator
        # exige duration>0 para não-cut — rejeita antes do check last)
        r = self._post([
            {"id": "s1", "path": self.video},
            {"id": "s2", "path": self.video,
             "transition_type": "fade", "transition_duration_sec": 0.0},
        ])
        self.assertEqual(r.status_code, 400)

    def test_last_cut_nonzero_duration_rejected_400(self):
        r = self._post([
            {"id": "s1", "path": self.video},
            {"id": "s2", "path": self.video,
             "transition_type": "cut", "transition_duration_sec": 0.5},
        ])
        self.assertEqual(r.status_code, 400)

    def test_last_zoom_rejected_400(self):
        r = self._post([
            {"id": "s1", "path": self.video},
            {"id": "s2", "path": self.video,
             "transition_type": "zoom", "transition_duration_sec": 0.3},
        ])
        self.assertEqual(r.status_code, 400)

    def test_last_cut_zero_accepted_200(self):
        r = self._post([
            {"id": "s1", "path": self.video},
            {"id": "s2", "path": self.video,
             "transition_type": "cut", "transition_duration_sec": 0.0},
        ])
        self.assertEqual(r.status_code, 200)

    def test_last_fields_absent_accepted_200(self):
        # cliente antigo (Fase 7): sem nenhum campo visual → defaults
        r = self._post([
            {"id": "s1", "path": self.video},
            {"id": "s2", "path": self.video},
        ])
        self.assertEqual(r.status_code, 200)

    def test_penultimate_transition_preserved(self):
        # strict só na última — penúltima com fade continua aceita
        r = self._post([
            {"id": "s1", "path": self.video,
             "transition_type": "fade", "transition_duration_sec": 0.4},
            {"id": "s2", "path": self.video},
        ])
        self.assertEqual(r.status_code, 200)


# ─────────────────────────────────────────────
# Template markers
# ─────────────────────────────────────────────

class TestTemplateVisualControls(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.html = open(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "templates", "videos_de_slides.html"),
            encoding="utf-8").read()

    def test_transition_controls_present(self):
        self.assertIn('id="transition_${idx}"', self.html)
        self.assertIn('id="transitionDur_${idx}"', self.html)
        self.assertIn('value="slide_left"', self.html)
        self.assertIn('value="zoom"', self.html)

    def test_effect_controls_present(self):
        self.assertIn('id="motion_${idx}"', self.html)
        self.assertIn('id="color_${idx}"', self.html)
        self.assertIn('value="ken_burns"', self.html)
        self.assertIn('value="grayscale"', self.html)

    def test_last_scene_canonicalization_present(self):
        self.assertIn("enforceLastSceneTransition", self.html)

    def test_visual_fields_in_payloads(self):
        self.assertIn("transition_type: s.transition_type", self.html)
        self.assertIn("motion_effect: s.motion_effect", self.html)
        self.assertIn("color_effect: s.color_effect", self.html)

    def test_last_scene_transition_disabled(self):
        self.assertIn("idx === scenes.length - 1 ? 'disabled' : ''", self.html)


if __name__ == "__main__":
    unittest.main()
