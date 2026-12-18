"""
Tests R1 — Remediação do release blocker RLB-01 (músicas sem licença).

Contrato novo: a biblioteca interna pode estar vazia (nenhuma faixa
bundled sem prova de licença). Schema `music.source=library` continua
válido para projetos legados — faixa indisponível é estado de runtime
(`music_missing`), nunca corrupção de projeto nem erro 500.

Nenhuma fixture usa os MP3s removidos; fixtures de áudio são geradas
com FFmpeg real, sem rede.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from slide_render.background_music import (
    MusicError,
    load_music_library,
    resolve_library_track,
)
from slide_project.models import AssetRef, ProjectMusic, SlideProject
from slide_project.serializer import (
    deserialize_project,
    resolve_project_assets,
)
from slide_project.validator import PROJECT_FORMAT
from utils.ffmpeg_resolver import get_ffmpeg_path


def _ffmpeg(*args, timeout=120):
    ffmpeg = get_ffmpeg_path()
    proc = subprocess.run(
        [ffmpeg, *args], stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
    )
    if proc.returncode != 0:
        raise RuntimeError("FFmpeg fixture failed: " + proc.stderr.decode())


def _gen_music(path, duration=2.0, freq=220):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    _ffmpeg("-f", "lavfi", "-i", f"sine=frequency={freq}:duration={duration}",
            "-ar", "44100", "-ac", "2", "-y", path)
    return path


def _gen_video(path, duration=1.0):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    _ffmpeg("-f", "lavfi",
            "-i", f"testsrc2=size=320x180:rate=30:duration={duration}",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", "-y", path)
    return path


class TestEmptyLibraryContract(unittest.TestCase):
    """R1 — manifest pode estar vazio; loader/endpoint não quebram."""

    def test_empty_manifest_loads(self):
        tracks = load_music_library()
        self.assertIsInstance(tracks, list)
        self.assertEqual(tracks, [])

    def test_removed_track_id_raises_clear_error(self):
        # ids que existiam antes da remoção R1 falham com MusicError claro
        for removed in ("corporate", "inspiring", "upbeat", "misterio"):
            with self.assertRaises(MusicError) as ctx:
                resolve_library_track(removed)
            self.assertIn("desconhecida", str(ctx.exception))

    def test_no_bundled_audio_files(self):
        # Regressão estrutural: static/audio/ não pode conter mídia
        # embutida sem licença comprovada.
        from config.settings import BASE_DIR
        audio_dir = os.path.join(BASE_DIR, "static", "audio")
        survivors = [
            f for f in os.listdir(audio_dir)
            if os.path.splitext(f)[1].lower()
            in (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac")
        ]
        self.assertEqual(survivors, [])

    def test_manifest_is_valid_json_contract(self):
        from slide_render.background_music import library_manifest_path
        with open(library_manifest_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data.get("version"), 1)
        self.assertEqual(data.get("tracks"), [])


class TestLibraryOptionFailClosed(unittest.TestCase):
    """R1B — a opção 'Biblioteca' é fail-closed: disabled desde o
    primeiro frame e só habilitada quando tracks.length > 0."""

    @classmethod
    def _template(cls):
        from config.settings import BASE_DIR
        path = os.path.join(
            BASE_DIR, "templates", "videos_de_slides.html")
        with open(path, "r", encoding="utf-8") as f:
            return f.read()

    def test_library_option_disabled_in_markup(self):
        html = self._template()
        # option específica do musicSource com disabled no markup inicial
        m = re.search(
            r'<option\s+value="library"[^>]*>', html)
        self.assertIsNotNone(m, "option library não encontrada")
        self.assertIn("disabled", m.group(0),
                      "option library deve nascer disabled (fail-closed)")

    def test_availability_rule_is_fail_closed(self):
        html = self._template()
        # Regra: habilitada somente quando loaded && length > 0 —
        # nunca uma condição onde loaded=false resulte em enabled.
        self.assertIn("musicLibraryLoaded && musicLibrary.length > 0", html)
        self.assertIn("libOpt.disabled = !libraryAvailable", html)
        # Não pode existir mutação silenciosa do source para 'none'
        self.assertNotIn("musicState.source = 'none'", html)

    def test_loaded_flag_starts_false(self):
        html = self._template()
        self.assertIn("let musicLibraryLoaded = false", html)


class TestLegacyLibraryProject(unittest.TestCase):
    """Projeto v4 com source=library continua abrindo; indisponibilidade
    é estado de runtime, nunca erro de schema."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_r1_legacy_")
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

    def _legacy_manifest(self, pid):
        return {
            "format": PROJECT_FORMAT,
            "version": 4,
            "project": {"id": pid, "name": "Legacy"},
            "settings": {},
            "scenes": [],
            "music": {
                "source": "library",
                "library_id": "corporate",
                "asset": None,
                "volume": 0.5,
                "ducking_enabled": True,
                "fade_in_sec": 1.0,
                "fade_out_sec": 2.0,
            },
        }

    def test_legacy_library_project_opens(self):
        # source=library é schema válido — deserialize não rejeita
        p = deserialize_project(self._legacy_manifest("r1leg1"))
        self.assertEqual(p.music.source, "library")
        self.assertEqual(p.music.library_id, "corporate")

    def test_missing_library_track_sets_runtime_flag(self):
        p = deserialize_project(self._legacy_manifest("r1leg2"))
        resolve_project_assets(p)
        self.assertTrue(p.music.music_missing)
        self.assertEqual(p.music.expected_music_path, "corporate")
        # intenção persistida preservada — sem auto-mutação para none
        self.assertEqual(p.music.source, "library")

    def test_missing_library_project_to_client_exposes_missing(self):
        from slide_project.serializer import project_to_client
        p = deserialize_project(self._legacy_manifest("r1leg3"))
        resolve_project_assets(p)
        client = project_to_client(p)
        self.assertTrue(client["music"]["music_missing"])
        self.assertEqual(client["music"]["source"], "library")

    def test_available_library_track_resolves(self):
        # defesa do mecanismo: track presente no manifest resolve path
        p = deserialize_project(self._legacy_manifest("r1leg4"))
        fake_dir = tempfile.mkdtemp(prefix="asm_r1_lib_", dir=self.tmp)
        _gen_music(os.path.join(fake_dir, "licensed.mp3"), 1.0)
        manifest = {"version": 1, "tracks": [
            {"id": "corporate", "label": "C", "filename": "licensed.mp3",
             "license_status": "commercial"}]}
        manifest_path = os.path.join(fake_dir, "library.json")
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f)
        with mock.patch(
            "slide_render.background_music.library_manifest_path",
            return_value=manifest_path,
        ):
            resolve_project_assets(p)
        self.assertFalse(p.music.music_missing)
        self.assertTrue(
            p.music.resolved_music_path.endswith("licensed.mp3"))


class TestLibraryEndpoints(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from app_desktop import app
        cls.client = app.test_client()
        app.testing = True
        cls.tmp = tempfile.mkdtemp(prefix="asm_r1_ep_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_library_endpoint_200_empty(self):
        resp = self.client.get("/api/slide-video/music-library")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["tracks"], [])

    def test_render_missing_library_track_400_before_ffmpeg(self):
        from config.settings import UPLOADS_DIR
        video = os.path.join(
            UPLOADS_DIR, f"r1test_{uuid.uuid4().hex}.mp4")
        _gen_video(video)
        try:
            with mock.patch(
                "app_desktop.job_manager.enqueue",
                return_value="fake-job",
            ) as enq:
                resp = self.client.post("/api/slide-video/render", json={
                    "scenes": [{"id": "s1", "path": video,
                                "playback_mode": "loop"}],
                    "settings": {},
                    "music": {"source": "library",
                              "library_id": "corporate"},
                })
            self.assertEqual(resp.status_code, 400)
            # erro claro, sem vazamento de path ou 500
            self.assertIn("desconhecida", resp.get_json()["error"])
            enq.assert_not_called()
        finally:
            if os.path.exists(video):
                os.remove(video)

    def test_render_none_source_still_enqueues(self):
        from config.settings import UPLOADS_DIR
        video = os.path.join(
            UPLOADS_DIR, f"r1test_{uuid.uuid4().hex}.mp4")
        _gen_video(video)
        try:
            with mock.patch(
                "app_desktop.job_manager.enqueue",
                return_value="fake-job",
            ) as enq:
                resp = self.client.post("/api/slide-video/render", json={
                    "scenes": [{"id": "s1", "path": video,
                                "playback_mode": "loop"}],
                    "settings": {},
                    "music": {"source": "none"},
                })
            self.assertEqual(resp.status_code, 200)
            enq.assert_called_once()
        finally:
            if os.path.exists(video):
                os.remove(video)

    def test_render_imported_source_still_enqueues(self):
        from config.settings import UPLOADS_DIR
        video = os.path.join(
            UPLOADS_DIR, f"r1test_{uuid.uuid4().hex}.mp4")
        music = os.path.join(
            UPLOADS_DIR, "slide_music",
            f"r1test_{uuid.uuid4().hex}.mp3")
        _gen_video(video)
        _gen_music(music)
        try:
            with mock.patch(
                "app_desktop.job_manager.enqueue",
                return_value="fake-job",
            ) as enq:
                resp = self.client.post("/api/slide-video/render", json={
                    "scenes": [{"id": "s1", "path": video,
                                "playback_mode": "loop"}],
                    "settings": {},
                    "music": {"source": "imported",
                              "asset_path": music},
                })
            self.assertEqual(resp.status_code, 200)
            params = enq.call_args.kwargs.get(
                "params") or enq.call_args[0][-1]
            self.assertEqual(params["music"]["path"], music)
        finally:
            for f in (video, music):
                if os.path.exists(f):
                    os.remove(f)


if __name__ == "__main__":
    unittest.main(verbosity=2)
