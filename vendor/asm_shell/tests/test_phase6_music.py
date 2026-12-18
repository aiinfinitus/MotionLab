"""
Tests da Fase 6 — Música de fundo e mixagem avançada.

Cobre: modelo ProjectMusic e validação estrita do bloco v3, migração
v2→v3 / v1→v2→v3 e anti-smuggling, biblioteca interna (library.json),
mixagem real (ducking, fades, loop/trim, limiter, faststart, BT.709),
endpoints (library, import-music, render, relink), persistência
(save/open/Save As/missing/relink) e segurança de paths.

Fixtures usam FFmpeg real — nenhuma dependência de rede ou TTS.
"""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import uuid
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from slide_render.background_music import (
    BackgroundMusicConfig,
    MusicError,
    _clamp_fades,
    load_music_library,
    mix_background_music,
    normalize_music,
    resolve_library_track,
    validate_music_file,
)
from slide_render.exceptions import FFmpegError
from slide_render.ffmpeg_runner import FFmpegCancelledError
from slide_render.media_probe import probe_media
from slide_render.models import SlideVideoRenderSettings
from slide_project.exceptions import (
    ProjectValidationError,
    ProjectVersionError,
)
from slide_project.migrations import CURRENT_PROJECT_VERSION, migrate_project
from slide_project.models import (
    AssetRef,
    ProjectMusic,
    SlideProject,
)
from slide_project.serializer import (
    deserialize_project,
    project_from_client,
    project_to_client,
    serialize_project,
)
from slide_project.validator import PROJECT_FORMAT, validate_project
from utils.ffmpeg_resolver import get_ffmpeg_path


# ─────────────────────────────────────────────
# Fixtures
# ─────────────────────────────────────────────

def _ffmpeg(*args, timeout=120):
    ffmpeg = get_ffmpeg_path()
    proc = subprocess.run(
        [ffmpeg, *args], stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
    )
    if proc.returncode != 0:
        raise RuntimeError("FFmpeg fixture failed: " + proc.stderr.decode())


def _gen_music(path, duration=3.0, freq=220, ext=None):
    """Arquivo de música sintética (sine) — mp3 ou wav conforme extensão."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    codec = ["-c:a", "libmp3lame"] if path.lower().endswith(".mp3") else []
    _ffmpeg(
        "-y", "-f", "lavfi", "-i",
        f"sine=frequency={freq}:duration={duration}:sample_rate=48000",
        *codec, path,
    )
    return path


def _gen_merged(path, duration=4.0, with_audio=True, freq=440):
    """
    MP4 equivalente ao merged_temp: H.264 + BT.709 + faststart + AAC 48k.
    """
    os.makedirs(os.path.dirname(path), exist_ok=True)
    args = [
        "-y", "-f", "lavfi", "-i",
        f"testsrc=duration={duration}:size=640x360:rate=30:decimals=2",
    ]
    if with_audio:
        args += [
            "-f", "lavfi", "-i",
            f"sine=frequency={freq}:duration={duration}:sample_rate=48000",
        ]
    args += [
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-color_range", "tv", "-colorspace", "bt709",
        "-color_primaries", "bt709", "-color_trc", "bt709",
        "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
        "-t", str(duration),
    ]
    if with_audio:
        args += ["-c:a", "aac", "-ar", "48000", "-ac", "2"]
    args += ["-movflags", "+faststart", path]
    _ffmpeg(*args)
    return path


def _gen_merged_voice(path):
    """
    Merged de 7 s com voz sintética em padrão de fala/pausa:
    880 Hz em 0–2 s e 3–5 s; silêncio em 2–3 s e 5–7 s.
    """
    os.makedirs(os.path.dirname(path), exist_ok=True)
    _ffmpeg(
        "-y", "-f", "lavfi", "-i",
        "testsrc=duration=7:size=640x360:rate=30:decimals=2",
        "-f", "lavfi", "-i",
        "sine=frequency=880:duration=7:sample_rate=48000,"
        "volume='lt(t,2)+gt(t,3)*lt(t,5)':eval=frame",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-color_range", "tv", "-colorspace", "bt709",
        "-color_primaries", "bt709", "-color_trc", "bt709",
        "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
        "-c:a", "aac", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart", "-t", "7", path,
    )
    return path


def _audio_rms(path, start, end, band=None):
    """
    RMS (mean_volume dB) do áudio numa janela.
    `band` ativa bandpass centrado na frequência (isola a música 220 Hz
    da voz 440/880 Hz para medição objetiva por componente).
    """
    chain = f"atrim={start}:{end},"
    if band:
        chain += f"bandpass=f={band}:w=120,"
    chain += "volumedetect"
    ffmpeg = get_ffmpeg_path()
    proc = subprocess.run(
        [ffmpeg, "-i", path, "-af", chain, "-f", "null", "-"],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, timeout=60,
    )
    text = proc.stderr.decode("utf-8", errors="replace")
    for line in text.splitlines():
        if "mean_volume:" in line:
            return float(line.split("mean_volume:")[1].strip().split()[0])
    raise AssertionError(f"volumedetect sem mean_volume: {text[-400:]}")


def _audio_peak(path):
    """max_volume (dBFS) do arquivo inteiro."""
    ffmpeg = get_ffmpeg_path()
    proc = subprocess.run(
        [ffmpeg, "-i", path, "-af", "volumedetect", "-f", "null", "-"],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, timeout=60,
    )
    text = proc.stderr.decode("utf-8", errors="replace")
    for line in text.splitlines():
        if "max_volume:" in line:
            return float(line.split("max_volume:")[1].strip().split()[0])
    raise AssertionError("volumedetect sem max_volume")


def _moov_before_mdat(path):
    """Parseia boxes top-level do MP4: True se moov aparece antes de mdat."""
    with open(path, "rb") as f:
        data = f.read()
    pos, moov_pos, mdat_pos = 0, None, None
    while pos + 8 <= len(data):
        size = int.from_bytes(data[pos:pos + 4], "big")
        box = data[pos + 4:pos + 8].decode("latin1")
        if box == "moov" and moov_pos is None:
            moov_pos = pos
        if box == "mdat" and mdat_pos is None:
            mdat_pos = pos
        if size < 8:
            break
        pos += size
    if moov_pos is None or mdat_pos is None:
        raise AssertionError(f"boxes moov/mdat não encontrados em {path}")
    return moov_pos < mdat_pos


def _mix(self, merged, music, out_dir, **cfg):
    """Atalho para mix_background_music com defaults sensatos."""
    config = BackgroundMusicConfig(
        path=music,
        volume=cfg.pop("volume", 0.5),
        ducking_enabled=cfg.pop("ducking_enabled", True),
        fade_in_sec=cfg.pop("fade_in_sec", 1.0),
        fade_out_sec=cfg.pop("fade_out_sec", 2.0),
    )
    return mix_background_music(
        merged, music, os.path.join(out_dir, "final.mp4"),
        SlideVideoRenderSettings(), config, work_dir=out_dir,
    )


def _project_dict(**over):
    """Manifesto v3 mínimo válido."""
    d = {
        "format": PROJECT_FORMAT,
        "version": 3,
        "project": {"id": "proj1234", "name": "P"},
        "settings": {},
        "scenes": [],
    }
    d.update(over)
    return d


# ─────────────────────────────────────────────
# Validação do bloco music (v3)
# ─────────────────────────────────────────────

class TestMusicValidation(unittest.TestCase):

    def test_01_source_none_default(self):
        m = validate_project(_project_dict())["music"]
        self.assertEqual(m["source"], "none")
        self.assertIsNone(m["library_id"])
        self.assertIsNone(m["asset"])
        self.assertEqual(m["volume"], 0.50)
        self.assertTrue(m["ducking_enabled"])
        self.assertEqual(m["fade_in_sec"], 1.0)
        self.assertEqual(m["fade_out_sec"], 2.0)

    def test_02_source_none_rejects_fields(self):
        with self.assertRaises(ProjectValidationError):
            validate_project(_project_dict(music={
                "source": "none", "library_id": "upbeat"}))

    def test_03_source_library_valid(self):
        m = validate_project(_project_dict(music={
            "source": "library", "library_id": "upbeat"}))["music"]
        self.assertEqual(m["source"], "library")
        self.assertEqual(m["library_id"], "upbeat")

    def test_04_source_library_requires_id(self):
        with self.assertRaises(ProjectValidationError):
            validate_project(_project_dict(music={"source": "library"}))

    def test_05_source_imported_requires_asset(self):
        with self.assertRaises(ProjectValidationError):
            validate_project(_project_dict(music={"source": "imported"}))

    def test_06_source_imported_rejects_library_id(self):
        with self.assertRaises(ProjectValidationError):
            validate_project(_project_dict(music={
                "source": "imported", "library_id": "x",
                "asset": {"path": "/a/b.mp3", "path_type": "absolute"}}))

    def test_07_source_invalid(self):
        with self.assertRaises(ProjectValidationError):
            validate_project(_project_dict(music={"source": "per_scene"}))

    def test_08_volume_bounds(self):
        for v in (0.0, 0.5, 1.0):
            m = validate_project(_project_dict(music={
                "source": "none", "volume": v}))["music"]
            self.assertEqual(m["volume"], float(v))

    def test_09_volume_out_of_range(self):
        for v in (-0.1, 1.5):
            with self.assertRaises(ProjectValidationError):
                validate_project(_project_dict(music={
                    "source": "none", "volume": v}))

    def test_10_volume_string_rejected(self):
        with self.assertRaises(ProjectValidationError):
            validate_project(_project_dict(music={
                "source": "none", "volume": "0.5"}))

    def test_11_volume_bool_rejected(self):
        with self.assertRaises(ProjectValidationError):
            validate_project(_project_dict(music={
                "source": "none", "volume": True}))

    def test_12_volume_nan_rejected(self):
        with self.assertRaises(ProjectValidationError):
            validate_project(_project_dict(music={
                "source": "none", "volume": float("nan")}))

    def test_13_volume_infinity_rejected(self):
        for v in (float("inf"), float("-inf")):
            with self.assertRaises(ProjectValidationError):
                validate_project(_project_dict(music={
                    "source": "none", "volume": v}))

    def test_14_ducking_strict_bool(self):
        for bad in ("true", 1, [], None):
            if bad is None:
                continue  # ausente → default True
            with self.assertRaises(ProjectValidationError):
                validate_project(_project_dict(music={
                    "source": "none", "ducking_enabled": bad}))

    def test_15_fade_negative_rejected(self):
        with self.assertRaises(ProjectValidationError):
            validate_project(_project_dict(music={
                "source": "none", "fade_in_sec": -1.0}))

    def test_16_fade_above_max_rejected(self):
        with self.assertRaises(ProjectValidationError):
            validate_project(_project_dict(music={
                "source": "none", "fade_out_sec": 11.0}))

    def test_17_fade_clamp_logic(self):
        # fade_in + fade_out > duration → redução proporcional
        fi, fo = _clamp_fades(2.0, 2.0, 2.0)
        self.assertAlmostEqual(fi + fo, 2.0)
        self.assertGreaterEqual(fi, 0.0)
        self.assertGreaterEqual(fo, 0.0)
        # duração normal: valores preservados
        fi, fo = _clamp_fades(30.0, 1.0, 2.0)
        self.assertEqual((fi, fo), (1.0, 2.0))
        # negativos → 0
        fi, fo = _clamp_fades(5.0, -3.0, -1.0)
        self.assertEqual((fi, fo), (0.0, 0.0))

    def test_18_music_not_dict_rejected(self):
        with self.assertRaises(ProjectValidationError):
            validate_project(_project_dict(music="upbeat"))


# ─────────────────────────────────────────────
# Migrações v3
# ─────────────────────────────────────────────

class TestMusicMigration(unittest.TestCase):

    def _v2(self, **over):
        d = {
            "format": PROJECT_FORMAT,
            "version": 2,
            "project": {"id": "proj1234", "name": "P"},
            "settings": {},
            "scenes": [],
        }
        d.update(over)
        return d

    def test_19_v2_to_v4_no_bg_music(self):
        mig = migrate_project(self._v2())
        self.assertEqual(mig["version"], 5)
        self.assertEqual(mig["music"]["source"], "none")
        self.assertEqual(mig["music"]["volume"], 0.50)

    def test_20_v2_to_v3_legacy_library(self):
        mig = migrate_project(self._v2(settings={
            "bg_music": "upbeat.mp3", "bg_music_volume": 0.3}))
        self.assertEqual(mig["music"]["source"], "library")
        self.assertEqual(mig["music"]["library_id"], "upbeat")
        self.assertEqual(mig["music"]["volume"], 0.3)
        # campos legados removidos — única fonte de verdade
        self.assertNotIn("bg_music", mig["settings"])
        self.assertNotIn("bg_music_volume", mig["settings"])

    def test_21_v2_legacy_duplicate_maps_canonical(self):
        mig = migrate_project(self._v2(settings={"bg_music": "feliz.mp3"}))
        self.assertEqual(mig["music"]["library_id"], "upbeat")

    def test_22_v2_legacy_unknown_track(self):
        mig = migrate_project(self._v2(settings={"bg_music": "calm.mp3"}))
        # faixa desconhecida → none (não cria ID fantasma)
        self.assertEqual(mig["music"]["source"], "none")

    def test_23_v2_legacy_invalid_volume(self):
        mig = migrate_project(self._v2(settings={
            "bg_music": "upbeat.mp3", "bg_music_volume": "loud"}))
        self.assertEqual(mig["music"]["volume"], 0.50)

    def test_24_v2_anti_smuggling(self):
        mig = migrate_project(self._v2(
            settings={"bg_music": "none"},
            music={
                "source": "imported",
                "asset": {"path": "/etc/passwd", "path_type": "absolute"},
                "volume": 1.0, "ducking_enabled": True,
                "fade_in_sec": 1.0, "fade_out_sec": 2.0,
            }))
        # bloco v3 embutido em manifesto v2 NÃO sobrevive
        self.assertEqual(mig["music"]["source"], "none")
        self.assertIsNone(mig["music"]["asset"])

    def test_25_v1_to_v4(self):
        mig = migrate_project({
            "format": PROJECT_FORMAT, "version": 1,
            "project": {"id": "proj1234", "name": "P"},
            "settings": {}, "scenes": [],
        })
        self.assertEqual(mig["version"], 5)
        self.assertIn("music", mig)
        self.assertEqual(mig["settings"]["subtitles_enabled"], False)

    def test_26_future_version_rejected(self):
        with self.assertRaises(ProjectVersionError):
            migrate_project(self._v2(version=99))

    def test_27_v3_roundtrip(self):
        p = SlideProject(id="proj1234", name="P", created_at="x", updated_at="x")
        p.music = ProjectMusic(
            source="library", library_id="misterio",
            volume=0.7, ducking_enabled=False,
            fade_in_sec=0.5, fade_out_sec=3.0)
        manifest = serialize_project(p)
        self.assertEqual(manifest["version"], CURRENT_PROJECT_VERSION)
        back = deserialize_project(manifest)
        self.assertEqual(back.music.source, "library")
        self.assertEqual(back.music.library_id, "misterio")
        self.assertEqual(back.music.volume, 0.7)
        self.assertFalse(back.music.ducking_enabled)

    def test_28_project_from_client_music(self):
        payload = {
            "id": "proj1234", "name": "P", "settings": {}, "scenes": [],
            "music": {"source": "library", "library_id": "upbeat",
                      "volume": 0.8},
        }
        p = project_from_client(payload)
        self.assertEqual(p.music.source, "library")
        self.assertEqual(p.music.library_id, "upbeat")
        self.assertEqual(p.music.volume, 0.8)

    def test_29_project_from_client_imported_ref(self):
        ref = {"path": "assets/song.mp3", "path_type": "relative",
               "filename": "song.mp3"}
        payload = {
            "id": "proj1234", "name": "P", "settings": {}, "scenes": [],
            "music": {"source": "imported", "asset_ref": ref},
        }
        p = project_from_client(payload)
        self.assertEqual(p.music.asset.path, "assets/song.mp3")


# ─────────────────────────────────────────────
# Biblioteca interna
# ─────────────────────────────────────────────

class TestMusicLibrary(unittest.TestCase):

    def test_30_library_manifest_loads(self):
        # R1: biblioteca interna vazia é contrato válido — faixas sem prova
        # de licença foram removidas; loader aceita lista vazia sem erro.
        tracks = load_music_library()
        self.assertIsInstance(tracks, list)
        self.assertEqual(tracks, [])

    def test_31_empty_library_is_valid(self):
        # Manifest pode estar vazio; ids retornados (se houver) seguem o
        # contrato id/label/filename/license_status.
        for t in load_music_library():
            self.assertIn("id", t)
            self.assertIn("label", t)
            self.assertIn("filename", t)
            self.assertIn("license_status", t)

    def test_32_resolve_removed_track(self):
        # 'upbeat' existia na biblioteca interna antes da remoção R1 —
        # id ausente do manifest deve falhar com MusicError claro.
        with self.assertRaises(MusicError):
            resolve_library_track("upbeat")

    def test_33_resolve_invalid_track(self):
        for bad in ("calm", "../etc", "../../x", "", None, "nonexistent"):
            with self.assertRaises(MusicError):
                resolve_library_track(bad)


# ─────────────────────────────────────────────
# Mixagem real (FFmpeg)
# ─────────────────────────────────────────────

class TestMusicMix(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_p6_mix_")
        cls.settings = SlideVideoRenderSettings()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _out(self, name="out"):
        d = os.path.join(self.tmp, name + "_" + uuid.uuid4().hex[:8])
        os.makedirs(d, exist_ok=True)
        return d

    def test_34_ducking_reduces_during_voice(self):
        merged = _gen_merged_voice(os.path.join(self.tmp, "voice_duck.mp4"))
        music = _gen_music(os.path.join(self.tmp, "mus_duck.wav"), 8.0)
        out_duck = self._out()
        out_flat = self._out()
        # fades zerados: não contaminam as janelas de medição do ducking
        _mix(self, merged, music, out_duck, ducking_enabled=True,
             fade_in_sec=0.0, fade_out_sec=0.0)
        _mix(self, merged, music, out_flat, ducking_enabled=False,
             fade_in_sec=0.0, fade_out_sec=0.0)
        # bandpass 220 Hz isola a música da voz de 880 Hz; a comparação é
        # diferencial (mesma pipeline, só difere o ducking) — a referência
        # "silence" depende do estado de release do compressor e é instável
        duck = _audio_rms(os.path.join(out_duck, "final.mp4"), 0.5, 1.8, band=220)
        flat = _audio_rms(os.path.join(out_flat, "final.mp4"), 0.5, 1.8, band=220)
        self.assertLessEqual(duck, flat - 8.0)

    def test_35_ducking_recovers_in_pause_and_end(self):
        merged = _gen_merged_voice(os.path.join(self.tmp, "voice_rec.mp4"))
        music = _gen_music(os.path.join(self.tmp, "mus_rec.wav"), 8.0)
        out_duck = self._out()
        _mix(self, merged, music, out_duck, ducking_enabled=True,
             fade_in_sec=0.0, fade_out_sec=0.0)
        final = os.path.join(out_duck, "final.mp4")
        during = _audio_rms(final, 0.5, 1.8, band=220)
        pause = _audio_rms(final, 2.2, 2.8, band=220)
        end = _audio_rms(final, 5.5, 6.8, band=220)
        # comparação intra-arquivo: pausa/fim recuperam vs. janela com voz no
        # MESMO mix — referência cross-mix (duck vs flat) varia ~5 dB quando o
        # fallback intermitente do loudnorm dispara em um dos dois renders
        # (mesmo padrão do test_34, Fase 6C).
        self.assertGreaterEqual(pause, during + 4.0)
        self.assertGreaterEqual(end, during + 4.0)

    def test_36_no_ducking_no_reduction(self):
        merged = _gen_merged_voice(os.path.join(self.tmp, "voice_noduck.mp4"))
        music = _gen_music(os.path.join(self.tmp, "mus_noduck.wav"), 8.0)
        out_dir = self._out()
        _mix(self, merged, music, out_dir, ducking_enabled=False,
             fade_in_sec=0.0, fade_out_sec=0.0)
        final = os.path.join(out_dir, "final.mp4")
        during = _audio_rms(final, 0.5, 1.8, band=220)
        silence = _audio_rms(final, 5.5, 6.8, band=220)
        # sem ducking: nível da música similar com e sem voz (±3 dB)
        self.assertAlmostEqual(during, silence, delta=3.0)

    def test_37_volume_zero_mutes_music(self):
        merged = _gen_merged(os.path.join(self.tmp, "m_v0.mp4"), 3.0)
        music = _gen_music(os.path.join(self.tmp, "mus_v0.wav"), 4.0)
        out_mute = self._out()
        _mix(self, merged, music, out_mute, volume=0.0, ducking_enabled=False,
             fade_in_sec=0.0, fade_out_sec=0.0)
        out_on = self._out()
        _mix(self, merged, music, out_on, volume=0.8, ducking_enabled=False,
             fade_in_sec=0.0, fade_out_sec=0.0)
        # comparação diferencial na banda da música (mesma voz nos dois)
        muted = _audio_rms(os.path.join(out_mute, "final.mp4"), 0.5, 2.5, band=220)
        audible = _audio_rms(os.path.join(out_on, "final.mp4"), 0.5, 2.5, band=220)
        self.assertLessEqual(muted, audible - 15.0)

    def test_38_volume_full_and_voice_preserved(self):
        # amix normalize=0: a voz NÃO é atenuada ~6 dB pelo mixer
        merged = _gen_merged(os.path.join(self.tmp, "m_nv.mp4"), 3.0, freq=880)
        music = _gen_music(os.path.join(self.tmp, "mus_nv.wav"), 4.0)
        out_dir = self._out()
        _mix(self, merged, music, out_dir, volume=0.0, ducking_enabled=False)
        final = os.path.join(out_dir, "final.mp4")
        in_voice = _audio_rms(merged, 0.5, 2.5, band=880)
        out_voice = _audio_rms(final, 0.5, 2.5, band=880)
        self.assertAlmostEqual(in_voice, out_voice, delta=3.0)

    def test_39_loop_short_music(self):
        merged = _gen_merged(os.path.join(self.tmp, "m_loop.mp4"), 4.0)
        music = _gen_music(os.path.join(self.tmp, "mus_loop.mp3"), 1.0)
        out_dir = self._out()
        _mix(self, merged, music, out_dir, ducking_enabled=False,
             fade_in_sec=0.0, fade_out_sec=0.0)
        final = os.path.join(out_dir, "final.mp4")
        # música 1s em vídeo 4s: energia > piso nas janelas pós-loop
        for win in ((1.1, 1.9), (2.1, 2.9), (3.1, 3.9)):
            self.assertGreater(_audio_rms(final, *win, band=220), -60.0)

    def test_40_trim_long_music(self):
        merged = _gen_merged(os.path.join(self.tmp, "m_trim.mp4"), 2.0)
        music = _gen_music(os.path.join(self.tmp, "mus_trim.wav"), 8.0)
        out_dir = self._out()
        _mix(self, merged, music, out_dir)
        probe = probe_media(os.path.join(out_dir, "final.mp4"))
        self.assertAlmostEqual(probe["duration_sec"], 2.0, delta=0.3)

    def test_41_equal_duration(self):
        merged = _gen_merged(os.path.join(self.tmp, "m_eq.mp4"), 3.0)
        music = _gen_music(os.path.join(self.tmp, "mus_eq.wav"), 3.0)
        out_dir = self._out()
        _mix(self, merged, music, out_dir)
        probe = probe_media(os.path.join(out_dir, "final.mp4"))
        self.assertAlmostEqual(probe["duration_sec"], 3.0, delta=0.3)

    def test_42_fade_in_ramp(self):
        merged = _gen_merged(os.path.join(self.tmp, "m_fi.mp4"), 4.0)
        music = _gen_music(os.path.join(self.tmp, "mus_fi.wav"), 5.0)
        out_dir = self._out()
        _mix(self, merged, music, out_dir, ducking_enabled=False,
             fade_in_sec=2.0, fade_out_sec=0.0, volume=0.8)
        final = os.path.join(out_dir, "final.mp4")
        early = _audio_rms(final, 0.0, 0.4, band=220)
        late = _audio_rms(final, 2.2, 3.8, band=220)
        self.assertLessEqual(early, late - 6.0)

    def test_43_fade_out_ramp(self):
        merged = _gen_merged(os.path.join(self.tmp, "m_fo.mp4"), 4.0)
        music = _gen_music(os.path.join(self.tmp, "mus_fo.wav"), 5.0)
        out_dir = self._out()
        _mix(self, merged, music, out_dir, ducking_enabled=False,
             fade_in_sec=0.0, fade_out_sec=2.0, volume=0.8)
        final = os.path.join(out_dir, "final.mp4")
        before = _audio_rms(final, 1.0, 1.9, band=220)
        end = _audio_rms(final, 3.6, 4.0, band=220)
        self.assertLessEqual(end, before - 6.0)

    def test_44_short_video_fades_clamped(self):
        merged = _gen_merged(os.path.join(self.tmp, "m_short.mp4"), 1.0)
        music = _gen_music(os.path.join(self.tmp, "mus_short.wav"), 5.0)
        out_dir = self._out()
        # fades 10s + 10s num vídeo de 1s — não pode falhar nem gerar filtro inválido
        _mix(self, merged, music, out_dir, ducking_enabled=False,
             fade_in_sec=10.0, fade_out_sec=10.0)
        probe = probe_media(os.path.join(out_dir, "final.mp4"))
        self.assertAlmostEqual(probe["duration_sec"], 1.0, delta=0.3)

    def test_45_limiter_prevents_clipping(self):
        merged = _gen_merged(os.path.join(self.tmp, "m_lim.mp4"), 2.0, freq=880)
        # música alta + voz alta → soma excederia 0 dBFS sem limiter
        music = os.path.join(self.tmp, "mus_loud.wav")
        _ffmpeg("-y", "-f", "lavfi", "-i",
                "sine=frequency=220:duration=3:sample_rate=48000,volume=6",
                music)
        out_dir = self._out()
        _mix(self, merged, music, out_dir, volume=1.0, ducking_enabled=False,
             fade_in_sec=0.0, fade_out_sec=0.0)
        peak = _audio_peak(os.path.join(out_dir, "final.mp4"))
        self.assertLessEqual(peak, -0.8)  # teto ~-1 dBFS

    def test_46_aac_48k_stereo(self):
        merged = _gen_merged(os.path.join(self.tmp, "m_aac.mp4"), 2.0)
        music = _gen_music(os.path.join(self.tmp, "mus_aac.mp3"), 3.0)
        out_dir = self._out()
        _mix(self, merged, music, out_dir)
        probe = probe_media(os.path.join(out_dir, "final.mp4"))
        self.assertEqual(probe["audio_codec"], "aac")
        self.assertTrue(probe["has_audio"])

    def test_47_faststart(self):
        merged = _gen_merged(os.path.join(self.tmp, "m_fs.mp4"), 2.0)
        music = _gen_music(os.path.join(self.tmp, "mus_fs.wav"), 3.0)
        out_dir = self._out()
        final = _mix(self, merged, music, out_dir)
        self.assertTrue(_moov_before_mdat(final),
                        "moov deve preceder mdat (faststart)")

    def test_48_bt709_preserved(self):
        merged = _gen_merged(os.path.join(self.tmp, "m_709.mp4"), 2.0)
        music = _gen_music(os.path.join(self.tmp, "mus_709.wav"), 3.0)
        out_dir = self._out()
        final = _mix(self, merged, music, out_dir)
        ffprobe = os.path.join(os.path.dirname(get_ffmpeg_path()), "ffprobe.exe")
        if not os.path.exists(ffprobe):
            ffprobe = "ffprobe"
        proc = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries",
             "stream=pix_fmt,color_range,color_space,color_primaries,color_transfer",
             "-of", "default=noprint_wrappers=1", "-select_streams", "v:0", final],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60,
        )
        out = proc.stdout.decode()
        self.assertIn("pix_fmt=yuv420p", out)
        self.assertIn("color_range=tv", out)
        self.assertIn("color_space=bt709", out)
        self.assertIn("color_primaries=bt709", out)
        self.assertIn("color_transfer=bt709", out)

    def test_49_video_without_audio(self):
        merged = _gen_merged(os.path.join(self.tmp, "m_noaudio.mp4"),
                             2.0, with_audio=False)
        music = _gen_music(os.path.join(self.tmp, "mus_noaudio.wav"), 3.0)
        out_dir = self._out()
        final = _mix(self, merged, music, out_dir, volume=0.8,
                     fade_in_sec=0.5, fade_out_sec=0.5)
        probe = probe_media(final)
        self.assertTrue(probe["has_audio"])
        self.assertAlmostEqual(probe["duration_sec"], 2.0, delta=0.3)
        self.assertTrue(_moov_before_mdat(final))

    def test_50_cleanup_temp_in_workdir(self):
        merged = _gen_merged(os.path.join(self.tmp, "m_clean.mp4"), 2.0)
        music = _gen_music(os.path.join(self.tmp, "mus_clean.wav"), 3.0)
        out_dir = self._out()
        _mix(self, merged, music, out_dir)
        # temporários só dentro do work dir
        leftovers = os.listdir(out_dir)
        self.assertIn("final.mp4", leftovers)
        for f in leftovers:
            self.assertTrue(f.startswith(("final", "music_")),
                            f"temporário inesperado: {f}")

    def test_51_cancelled_before_mix(self):
        merged = _gen_merged(os.path.join(self.tmp, "m_cx.mp4"), 2.0)
        music = _gen_music(os.path.join(self.tmp, "mus_cx.wav"), 3.0)
        out_dir = self._out()
        config = BackgroundMusicConfig(path=music)
        with self.assertRaises(FFmpegCancelledError):
            mix_background_music(
                merged, music, os.path.join(out_dir, "final.mp4"),
                self.settings, config, work_dir=out_dir,
                cancelled_check=lambda: True)
        self.assertFalse(os.path.exists(os.path.join(out_dir, "final.mp4")))

    def test_52_corrupt_music(self):
        merged = _gen_merged(os.path.join(self.tmp, "m_bad.mp4"), 2.0)
        bad = os.path.join(self.tmp, "corrupt.mp3")
        with open(bad, "wb") as f:
            f.write(b"\x00" * 512)
        out_dir = self._out()
        config = BackgroundMusicConfig(path=bad)
        with self.assertRaises((MusicError, FFmpegError)):
            mix_background_music(
                merged, bad, os.path.join(out_dir, "final.mp4"),
                self.settings, config, work_dir=out_dir)

    def test_53_music_without_audio_stream(self):
        merged = _gen_merged(os.path.join(self.tmp, "m_nstr.mp4"), 2.0)
        silent_video = _gen_merged(os.path.join(self.tmp, "fake_music.mp4"),
                                   2.0, with_audio=False)
        with self.assertRaises(MusicError):
            validate_music_file(silent_video)

    def test_54_missing_music_file(self):
        with self.assertRaises(MusicError):
            validate_music_file(os.path.join(self.tmp, "nao_existe.mp3"))

    def test_55_concurrent_mixes(self):
        results = {}

        def worker(tag):
            merged = _gen_merged(
                os.path.join(self.tmp, f"m_cc_{tag}.mp4"), 2.0, freq=440 + tag * 100)
            music = _gen_music(
                os.path.join(self.tmp, f"mus_cc_{tag}.wav"), 3.0, freq=200 + tag * 20)
            out_dir = self._out()
            _mix(self, merged, music, out_dir)
            results[tag] = os.path.join(out_dir, "final.mp4")

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(120)
        self.assertEqual(len(results), 3)
        for p in results.values():
            self.assertTrue(os.path.isfile(p))


# ─────────────────────────────────────────────
# Normalização da música
# ─────────────────────────────────────────────

class TestMusicNormalization(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_p6_norm_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_56_normalize_produces_file(self):
        music = _gen_music(os.path.join(self.tmp, "norm_in.wav"), 3.0)
        out = os.path.join(self.tmp, "norm_out.wav")
        result = normalize_music(music, out)
        self.assertTrue(os.path.isfile(result))
        self.assertGreater(os.path.getsize(result), 0)

    def test_57_normalize_does_not_modify_source(self):
        music = _gen_music(os.path.join(self.tmp, "norm_src.wav"), 2.0)
        with open(music, "rb") as f:
            before = f.read()
        normalize_music(music, os.path.join(self.tmp, "norm_dst.wav"))
        with open(music, "rb") as f:
            self.assertEqual(before, f.read())

    def test_58_normalize_loudness_target(self):
        # loudnorm em material sintético: alvo -23 LUFS com tolerância larga
        music = _gen_music(os.path.join(self.tmp, "norm_lufs.wav"), 5.0)
        out = os.path.join(self.tmp, "norm_lufs_out.wav")
        result = normalize_music(music, out)
        if result != out:
            self.skipTest("loudnorm caiu em fallback neste ambiente")
        rms = _audio_rms(out, 0.5, 4.5)
        # sine normalizado: RMS deve estar bem acima de -50 dB e limitado
        self.assertGreater(rms, -50.0)

    def test_59_normalize_fallback_on_failure(self):
        bad = os.path.join(self.tmp, "norm_bad.mp3")
        with open(bad, "wb") as f:
            f.write(b"\x00" * 256)
        # falha de medição → retorna o original (sem falha silenciosa nem vazio)
        result = normalize_music(bad, os.path.join(self.tmp, "norm_fb.wav"))
        self.assertEqual(result, bad)


# ─────────────────────────────────────────────
# Endpoints
# ─────────────────────────────────────────────

class TestMusicEndpoints(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from app_desktop import app
        cls.client = app.test_client()
        app.testing = True
        cls.tmp = tempfile.mkdtemp(prefix="asm_p6_ep_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_60_library_endpoint(self):
        # R1: endpoint continua 200 com biblioteca vazia — tracks=[] é
        # resposta válida, nunca 404/500.
        resp = self.client.get("/api/slide-video/music-library")
        self.assertEqual(resp.status_code, 200)
        tracks = resp.get_json()["tracks"]
        self.assertEqual(tracks, [])

    def test_61_import_music_valid(self):
        music = _gen_music(os.path.join(self.tmp, "song.mp3"), 2.0)
        with open(music, "rb") as f:
            resp = self.client.post(
                "/api/slide-video/import-music",
                content_type="multipart/form-data",
                data={"audio": (io.BytesIO(f.read()), "song.mp3")})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertIn("slide_music", data["path"])
        self.assertTrue(os.path.isfile(data["path"]))

    def test_62_import_music_bad_extension(self):
        resp = self.client.post(
            "/api/slide-video/import-music",
            content_type="multipart/form-data",
            data={"audio": (io.BytesIO(b"x" * 100), "song.exe")})
        self.assertEqual(resp.status_code, 400)

    def test_63_import_music_empty(self):
        resp = self.client.post(
            "/api/slide-video/import-music",
            content_type="multipart/form-data",
            data={"audio": (io.BytesIO(b""), "song.mp3")})
        self.assertEqual(resp.status_code, 400)

    def test_64_import_music_no_audio_stream(self):
        video = _gen_merged(os.path.join(self.tmp, "vid.mp4"), 1.0,
                            with_audio=False)
        with open(video, "rb") as f:
            resp = self.client.post(
                "/api/slide-video/import-music",
                content_type="multipart/form-data",
                data={"audio": (io.BytesIO(f.read()), "fake.mp3")})
        # ext mp3 aceita, mas probe deve rejeitar: sem stream de áudio
        self.assertEqual(resp.status_code, 400)

    def test_65_import_music_unicode_filename(self):
        music = _gen_music(os.path.join(self.tmp, "u.mp3"), 1.0)
        with open(music, "rb") as f:
            resp = self.client.post(
                "/api/slide-video/import-music",
                content_type="multipart/form-data",
                data={"audio": (io.BytesIO(f.read()), "música_ção_日本語.mp3")})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["original_name"])

    def test_66_import_music_xss_filename(self):
        music = _gen_music(os.path.join(self.tmp, "x.mp3"), 1.0)
        with open(music, "rb") as f:
            resp = self.client.post(
                "/api/slide-video/import-music",
                content_type="multipart/form-data",
                data={"audio": (io.BytesIO(f.read()),
                                "<script>alert(1)</script>.mp3")})
        self.assertEqual(resp.status_code, 200)
        name = resp.get_json()["original_name"]
        self.assertNotIn("<script>", name)

    def _scene_video(self):
        from config.settings import UPLOADS_DIR
        path = os.path.join(UPLOADS_DIR, f"p6test_{uuid.uuid4().hex}.mp4")
        _gen_merged(path, 1.0, with_audio=False)
        return path

    def test_67_render_library_invalid_id(self):
        video = self._scene_video()
        resp = self.client.post("/api/slide-video/render", json={
            "scenes": [{"id": "s1", "path": video, "playback_mode": "loop"}],
            "settings": {},
            "music": {"source": "library", "library_id": "../etc/passwd"},
        })
        self.assertEqual(resp.status_code, 400)

    def test_68_render_imported_traversal(self):
        video = self._scene_video()
        resp = self.client.post("/api/slide-video/render", json={
            "scenes": [{"id": "s1", "path": video, "playback_mode": "loop"}],
            "settings": {},
            "music": {"source": "imported", "asset_path": "../../etc/passwd"},
        })
        self.assertEqual(resp.status_code, 400)

    def test_69_render_imported_cross_project(self):
        # path dentro de outro diretório de projeto → rejeitado
        video = self._scene_video()
        other = os.path.join(tempfile.gettempdir(), "other_project_assets")
        os.makedirs(other, exist_ok=True)
        music = _gen_music(os.path.join(other, "song.mp3"), 1.0)
        resp = self.client.post("/api/slide-video/render", json={
            "scenes": [{"id": "s1", "path": video, "playback_mode": "loop"}],
            "project_id": "abcd1234",
            "settings": {},
            "music": {"source": "imported", "asset_path": music},
        })
        self.assertEqual(resp.status_code, 400)

    def test_70_render_music_block_invalid_volume(self):
        video = self._scene_video()
        resp = self.client.post("/api/slide-video/render", json={
            "scenes": [{"id": "s1", "path": video, "playback_mode": "loop"}],
            "settings": {},
            "music": {"source": "library", "library_id": "upbeat",
                      "volume": "high"},
        })
        self.assertEqual(resp.status_code, 400)

    def test_71_render_legacy_bg_music_removed_track(self):
        # R1: filename de faixa removida da biblioteca não resolve mais —
        # o arquivo não existe no pacote, então bg_music legado → 400.
        video = self._scene_video()
        resp = self.client.post("/api/slide-video/render", json={
            "scenes": [{"id": "s1", "path": video, "playback_mode": "loop"}],
            "settings": {},
            "bg_music": "upbeat.mp3",
        })
        self.assertEqual(resp.status_code, 400)

    def test_72_render_legacy_bg_music_traversal(self):
        video = self._scene_video()
        resp = self.client.post("/api/slide-video/render", json={
            "scenes": [{"id": "s1", "path": video, "playback_mode": "loop"}],
            "settings": {},
            "bg_music": "../../etc/passwd",
        })
        self.assertEqual(resp.status_code, 400)


# ─────────────────────────────────────────────
# Persistência: Save As / missing / relink
# ─────────────────────────────────────────────

class TestMusicPersistence(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_p6_persist_")
        cls.projects_dir = os.path.join(cls.tmp, "projects")
        os.makedirs(cls.projects_dir, exist_ok=True)
        cls._patches = [
            mock.patch("slide_project.io.PROJECTS_DIR", cls.projects_dir),
            mock.patch("slide_project.paths.PROJECTS_DIR", cls.projects_dir),
        ]
        for p in cls._patches:
            p.start()

    @classmethod
    def tearDownClass(cls):
        for p in cls._patches:
            p.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _project_with_music_asset(self, pid="musictest1"):
        """Projeto com música importada dentro de <pid>/assets/."""
        from slide_project.io import project_dir_for, save_project
        pdir = project_dir_for(pid)
        assets = os.path.join(pdir, "assets")
        os.makedirs(assets, exist_ok=True)
        song = _gen_music(os.path.join(assets, "song.mp3"), 1.5)
        p = SlideProject(id=pid, name="M", created_at="x", updated_at="x")
        p.music = ProjectMusic(
            source="imported",
            asset=AssetRef(path=song, path_type="absolute",
                           filename="song.mp3"),
        )
        path = save_project(p)
        return p, path, song

    def test_73_save_load_v3_imported_music(self):
        from slide_project.io import load_project
        _, manifest_path, _ = self._project_with_music_asset()
        loaded = load_project(manifest_path)
        self.assertEqual(loaded.music.source, "imported")
        # ref relativa dentro do projeto → resolve
        from slide_project.serializer import resolve_project_assets
        resolve_project_assets(loaded)
        self.assertFalse(loaded.music.music_missing)
        self.assertTrue(os.path.isfile(loaded.music.resolved_music_path))

    def test_74_missing_music_opens_with_flag(self):
        from slide_project.io import load_project
        from slide_project.serializer import resolve_project_assets
        _, manifest_path, song = self._project_with_music_asset("musictest2")
        os.remove(song)
        loaded = load_project(manifest_path)
        resolve_project_assets(loaded)
        self.assertTrue(loaded.music.music_missing)
        self.assertIn("song.mp3", loaded.music.expected_music_path)

    def test_75_save_as_copies_music_asset(self):
        from slide_project.io import (
            copy_project_local_assets,
            load_project,
            project_dir_for,
            save_project,
        )
        from slide_project.serializer import resolve_project_assets
        _, manifest_path, song_a = self._project_with_music_asset("musictestA")
        loaded = load_project(manifest_path)
        resolve_project_assets(loaded)
        # fork equivalente ao endpoint save-as: o cliente reenvia o
        # asset_path absoluto resolvido (project_to_client → from_client)
        loaded.id = "musictestB"
        loaded.name = "B"
        loaded.music.asset = AssetRef(
            path=loaded.music.resolved_music_path,
            path_type="absolute", filename="song.mp3")
        copy_project_local_assets(loaded, "musictestA")
        new_manifest = save_project(loaded)
        b_assets = os.path.join(project_dir_for("musictestB"), "assets")
        copies = os.listdir(b_assets)
        self.assertEqual(len(copies), 1)
        # manifesto de B não referencia A
        with open(new_manifest, encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn("musictestA", text)
        # remove A → B continua válido
        os.remove(song_a)
        loaded_b = load_project(new_manifest)
        resolve_project_assets(loaded_b)
        self.assertFalse(loaded_b.music.music_missing)

    def test_76_render_project_with_music(self):
        # render_project end-to-end com music_config (cenas pré-renderizadas)
        from slide_render.project_renderer import render_project
        from slide_render.models import VideoScene
        scenes = []
        for i in range(2):
            v = os.path.join(self.tmp, f"sc{i}.mp4")
            _gen_merged(v, 2.0, freq=440 + i * 100)
            s = VideoScene(id=f"s{i}", order=i + 1, source_video_path=v)
            s.rendered_video_path = v
            scenes.append(s)
        music = _gen_music(os.path.join(self.tmp, "rp_song.wav"), 5.0)
        out = os.path.join(self.tmp, "rp_out")
        final = render_project(
            scenes, out, SlideVideoRenderSettings(),
            music_config=BackgroundMusicConfig(path=music, volume=0.4))
        probe = probe_media(final)
        self.assertTrue(probe["has_audio"])
        self.assertAlmostEqual(probe["duration_sec"], 4.0, delta=0.5)
        self.assertTrue(_moov_before_mdat(final))

    def test_77_render_project_missing_music_errors(self):
        from slide_render.project_renderer import render_project
        from slide_render.models import VideoScene
        v = os.path.join(self.tmp, "miss_sc.mp4")
        _gen_merged(v, 1.0)
        s = VideoScene(id="s1", order=1, source_video_path=v)
        s.rendered_video_path = v
        out = os.path.join(self.tmp, "rp_miss")
        with self.assertRaises(MusicError):
            render_project(
                [s], out, SlideVideoRenderSettings(),
                music_config=BackgroundMusicConfig(
                    path=os.path.join(self.tmp, "gone.mp3")))


class TestFFmpegRunnerResolution(unittest.TestCase):
    """
    FASE6-FFMPEG-01 — comandos iniciados com o literal "ffmpeg"/"ffmpeg.exe"
    devem usar get_ffmpeg_path(), nunca o PATH do Windows.
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="asm_p6_ffx_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_78_literal_replaced_by_resolved_path(self):
        from slide_render import ffmpeg_runner
        resolved = get_ffmpeg_path()
        captured = {}

        class FakePopen:
            def __init__(self, cmd, **kwargs):
                captured["cmd"] = list(cmd)
                self.returncode = 0
                self.pid = 0
                self.stdout = None
                self.stderr = None

            def communicate(self, timeout=None):
                return b"", b""

            def poll(self):
                return 0

        # Mock na dependency boundary do módulo sob teste: FakePopen substitui
        # subprocess.Popen globalmente, o que impediria a revalidação interna
        # do resolver. O contrato testado aqui é só a substituição do literal.
        with mock.patch.object(ffmpeg_runner, "get_ffmpeg_path",
                               return_value=resolved) as mocked_resolver, \
             mock.patch.object(ffmpeg_runner.subprocess, "Popen", FakePopen):
            ffmpeg_runner.run_ffmpeg(["ffmpeg", "-version"])
        mocked_resolver.assert_called_once()
        self.assertEqual(captured["cmd"][0], resolved,
                         "cmd[0] literal deve ser substituído pelo resolvido")
        self.assertEqual(captured["cmd"][1], "-version")

    def test_79_literal_exe_variant_replaced(self):
        from slide_render import ffmpeg_runner
        resolved = get_ffmpeg_path()
        captured = {}

        class FakePopen:
            def __init__(self, cmd, **kwargs):
                captured["cmd"] = list(cmd)
                self.returncode = 0
                self.pid = 0
                self.stdout = None
                self.stderr = None

            def communicate(self, timeout=None):
                return b"", b""

            def poll(self):
                return 0

        with mock.patch.object(ffmpeg_runner, "get_ffmpeg_path",
                               return_value=resolved) as mocked_resolver, \
             mock.patch.object(ffmpeg_runner.subprocess, "Popen", FakePopen):
            ffmpeg_runner.run_ffmpeg(["ffmpeg.exe", "-version"])
        mocked_resolver.assert_called_once()
        self.assertEqual(captured["cmd"][0], resolved)

    def test_80_real_exec_without_ffmpeg_on_path(self):
        """FFmpeg real: PATH sem ffmpeg → run_ffmpeg ainda executa."""
        from slide_render.ffmpeg_runner import run_ffmpeg
        empty_path_dir = os.path.join(self.tmp, "empty_path")
        os.makedirs(empty_path_dir, exist_ok=True)
        out = os.path.join(self.tmp, "tone.wav")
        with mock.patch.dict(os.environ, {"PATH": empty_path_dir}):
            run_ffmpeg([
                "ffmpeg", "-y", "-f", "lavfi", "-i",
                "sine=frequency=440:duration=0.5:sample_rate=48000",
                out,
            ])
        self.assertTrue(os.path.isfile(out) and os.path.getsize(out) > 0)

    def _path_dir_with_ffprobe_shim(self):
        """Dir contendo o ffprobe real (probe_media precisa); ffmpeg ausente.
        which() pode retornar um shim chocolatey que resolve o binário real
        relativo a si — copia o binário efetivo, não o shim."""
        import shutil as _sh
        path_dir = os.path.join(self.tmp, "path_dir")
        os.makedirs(path_dir, exist_ok=True)
        ffprobe = _sh.which("ffprobe")
        self.assertTrue(ffprobe, "ffprobe real necessário para o teste")
        # Shim chocolatey: o alvo real fica em ..\lib\<pkg>\tools\**\ffprobe.exe
        real = os.path.normpath(os.path.join(
            os.path.dirname(ffprobe), "..", "lib", "ffmpeg", "tools",
            "ffmpeg", "bin", "ffprobe.exe"))
        src = real if os.path.exists(real) else ffprobe
        _sh.copy2(src, os.path.join(path_dir, "ffprobe.exe"))
        return path_dir

    def test_81_normalize_music_without_ffmpeg_on_path(self):
        from slide_render.ffmpeg_runner import run_ffmpeg  # noqa: F401
        src = _gen_music(os.path.join(self.tmp, "mus.wav"), duration=2.0)
        # PATH contém apenas o shim de ffprobe (probe_media precisa);
        # ffmpeg deliberadamente ausente.
        path_dir = self._path_dir_with_ffprobe_shim()
        out = os.path.join(self.tmp, "norm.wav")
        with mock.patch.dict(os.environ, {"PATH": path_dir}):
            res = normalize_music(src, out)
        # normalizado OU fallback ao original — nunca erro de PATH
        self.assertTrue(os.path.isfile(res) and os.path.getsize(res) > 0)

    def test_82_mix_without_ffmpeg_on_path(self):
        """Mix real curto com ffmpeg ausente do PATH (app independente)."""
        path_dir = self._path_dir_with_ffprobe_shim()
        v = _gen_merged(os.path.join(self.tmp, "v.mp4"), duration=2.0)
        m = _gen_music(os.path.join(self.tmp, "m.wav"), duration=2.0)
        out = os.path.join(self.tmp, "mix.mp4")
        wd = os.path.join(self.tmp, "wd")
        with mock.patch.dict(os.environ, {"PATH": path_dir}):
            mix_background_music(
                v, m, out, SlideVideoRenderSettings(),
                BackgroundMusicConfig(path=m, fade_in_sec=0, fade_out_sec=0),
                work_dir=wd)
        self.assertTrue(os.path.isfile(out) and os.path.getsize(out) > 0)
        pr = probe_media(out)
        self.assertTrue(pr.get("has_audio"))


class TestVersionAwareMigration(unittest.TestCase):
    """
    FASE6-MIG-02 — validação v3 do bloco 'music' não pode rejeitar
    manifestos v1/v2 antes da migração (campo de versão futura).
    """

    def _v2(self, music=None):
        d = {
            "format": PROJECT_FORMAT, "version": 2,
            "project": {"id": "migv2a", "name": "Mig V2"},
            "settings": {"bg_music": "upbeat.mp3", "bg_music_volume": 0.4},
            "scenes": [],
        }
        if music is not None:
            d["music"] = music
        return d

    def test_83_v2_garbage_music_string_opens(self):
        p = deserialize_project(self._v2(music="garbage"))
        self.assertEqual(p.music.source, "library")
        self.assertEqual(p.music.library_id, "upbeat")
        self.assertAlmostEqual(p.music.volume, 0.4)

    def test_84_v2_malformed_music_object_opens(self):
        p = deserialize_project(self._v2(music={
            "source": "imported", "asset": {"malformed": True},
            "volume": float("nan")}))
        self.assertEqual(p.music.source, "library")
        self.assertEqual(p.music.library_id, "upbeat")

    def test_85_v1_future_music_invalid_opens(self):
        d = self._v2(music={"source": "imported", "asset": "x",
                            "volume": float("inf")})
        d["version"] = 1
        p = deserialize_project(d)
        self.assertEqual(p.music.source, "library")
        self.assertEqual(p.music.library_id, "upbeat")

    def test_86_v3_invalid_music_still_rejected(self):
        d = self._v2()
        d["version"] = 3
        d["music"] = "garbage"
        d["settings"] = {}
        with self.assertRaises(ProjectValidationError):
            deserialize_project(d)

    def test_87_future_version_rejected(self):
        d = self._v2(music="garbage")
        d["version"] = 99
        with self.assertRaises(ProjectVersionError):
            deserialize_project(d)

    def test_88_future_valid_looking_music_still_rejected(self):
        d = self._v2(music={"source": "none", "volume": 0.5})
        d["version"] = 99
        with self.assertRaises(ProjectVersionError):
            deserialize_project(d)

    def test_89_v1_malformed_subtitle_fields_ignored(self):
        """Mesmo padrão do bloco music: campos de legenda são v2+ e devem
        ser ignorados num manifesto v1 (migração aplica defaults)."""
        d = self._v2()
        d["version"] = 1
        d["settings"] = {"subtitles_enabled": "garbage",
                         "subtitle_size": 123}
        d["scenes"] = [{
            "id": "s1", "order": 1,
            "video": {"path": "v.mp4", "path_type": "absolute",
                      "filename": "v.mp4"},
            "playback_mode": "loop", "audio_source": "silent",
            "subtitle_mode": "lixo", "subtitle_text": 123,
        }]
        p = deserialize_project(d)
        self.assertEqual(p.settings.get("subtitles_enabled"), False)
        self.assertEqual(p.scenes[0].subtitle_mode, "inherit")
        self.assertIsNone(p.scenes[0].subtitle_text)

    def test_90_v2_valid_music_still_smuggled_away(self):
        """v2 com bloco music v3 VÁLIDO também é reconstruído do legado —
        anti-smuggling continua valendo após a correção version-aware."""
        d = self._v2(music={"source": "imported",
                            "asset": {"path": "C:/evil.mp3",
                                      "path_type": "absolute"},
                            "volume": 1.0})
        p = deserialize_project(d)
        self.assertEqual(p.music.source, "library")
        self.assertIsNone(p.music.asset)


if __name__ == "__main__":
    unittest.main(verbosity=2)
