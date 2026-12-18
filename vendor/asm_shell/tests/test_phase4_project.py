"""
Testes da Fase 4 — Formato de projeto .asmproj.

Cobre: serialize/deserialize, versionamento, paths relativos/absolutos,
salvamento atômico, backup .bak, assets ausentes, relink, isolamento entre
projetos, segurança contra traversal e fluxo end-to-end via endpoints.

Os testes de endpoint redirecionam PROJECTS_DIR para um diretório temporário
(via mock.patch) para não tocar nos projetos reais do usuário.
"""

import glob
import io as _io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config.settings import ALLOWED_AUDIO_EXTENSIONS, UPLOADS_DIR
from slide_project.exceptions import (
    ProjectIOError,
    ProjectPathError,
    ProjectValidationError,
    ProjectVersionError,
)
from slide_project.io import (
    find_manifest,
    list_projects,
    load_project,
    manifest_filename,
    project_dir_for,
    save_project,
)
from slide_project.migrations import CURRENT_PROJECT_VERSION, migrate_project
from slide_project.models import AssetRef, ProjectScene, SlideProject
from slide_project.paths import (
    allowed_media_roots,
    make_asset_ref,
    resolve_asset_ref,
)
from slide_project.serializer import (
    deserialize_project,
    project_from_client,
    project_from_json,
    project_to_client,
    project_to_json,
    resolve_project_assets,
    serialize_project,
)
from slide_project.validator import PROJECT_FORMAT, validate_project
from utils.ffmpeg_resolver import get_ffmpeg_path

from tests.test_phase3_playback import _gen_audio, _gen_video


def _now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def _make_project(name="Projeto Teste", scenes=None, settings=None, pid=None):
    now = _now()
    return SlideProject(
        id=pid or uuid.uuid4().hex,
        name=name,
        created_at=now,
        updated_at=now,
        settings=settings if settings is not None else {
            "normalize_narration": True,
            "trim_trailing_silence": False,
            "bg_music": "none",
            "bg_music_volume": 0.15,
        },
        scenes=scenes or [],
    )


def _make_scene(sid="s1", order=1, video_path=None, playback="loop",
                audio_source="tts", text="Olá", audio_path=None):
    return ProjectScene(
        id=sid,
        order=order,
        video=AssetRef(path=video_path or "C:/fake/v.mp4",
                       path_type="absolute", filename="v.mp4"),
        playback_mode=playback,
        audio_source=audio_source,
        narration_text=text,
        narration_voice="pt-BR-FranciscaNeural",
        audio=AssetRef(path=audio_path, path_type="absolute",
                       filename="a.wav") if audio_path else None,
    )


def _manifest_dict(**overrides):
    data = {
        "format": PROJECT_FORMAT,
        "version": 1,
        "project": {"id": uuid.uuid4().hex, "name": "P",
                    "created_at": _now(), "updated_at": _now()},
        "settings": {"normalize_narration": True},
        "scenes": [],
        "source_document": None, "ai": None, "storyboard": None,
        "generated_assets": [], "mira": None,
    }
    data.update(overrides)
    return data


def _client_payload(project):
    """Converte SlideProject para o payload que o frontend envia."""
    return {
        "id": project.id,
        "name": project.name,
        "created_at": project.created_at,
        "settings": project.settings,
        "scenes": [
            {
                "id": s.id, "order": s.order,
                "video_path": s.video.path if s.video else None,
                "video_filename": s.video.filename if s.video else "",
                "playback_mode": s.playback_mode,
                "audio_source": s.audio_source,
                "narration_text": s.narration_text,
                "narration_voice": s.narration_voice,
                "audio_path": s.audio.path if s.audio else None,
                "audio_filename": s.audio.filename if s.audio else "",
            }
            for s in project.scenes
        ],
    }


class TestSerializer(unittest.TestCase):
    """serialize/deserialize round-trip e preservação de campos."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_p4_ser_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_01_serialize_deserialize_roundtrip(self):
        p = _make_project(scenes=[_make_scene()])
        data = serialize_project(p)
        back = deserialize_project(data)
        self.assertEqual(back.id, p.id)
        self.assertEqual(back.name, p.name)
        self.assertEqual(len(back.scenes), 1)
        self.assertEqual(back.scenes[0].id, "s1")

    def test_02_playback_mode_preserved(self):
        for mode in ("loop", "freeze_last", "trim"):
            p = _make_project(scenes=[_make_scene(playback=mode)])
            back = deserialize_project(serialize_project(p))
            self.assertEqual(back.scenes[0].playback_mode, mode)

    def test_03_narration_preserved(self):
        p = _make_project(scenes=[_make_scene(text="Narração de teste")])
        back = deserialize_project(serialize_project(p))
        self.assertEqual(back.scenes[0].narration_text, "Narração de teste")

    def test_04_settings_preserved(self):
        st = {"normalize_narration": False, "trim_trailing_silence": True,
              "bg_music": "calm.mp3", "fps": 60}
        p = _make_project(settings=st)
        back = deserialize_project(serialize_project(p))
        self.assertEqual(back.settings["fps"], 60)
        self.assertFalse(back.settings["normalize_narration"])

    def test_05_scene_order_preserved(self):
        scenes = [_make_scene("a", 1, playback="trim"),
                  _make_scene("b", 2), _make_scene("c", 3)]
        p = _make_project(scenes=scenes)
        # grava fora de ordem de propósito
        data = serialize_project(p)
        data["scenes"] = [data["scenes"][2], data["scenes"][0], data["scenes"][1]]
        back = deserialize_project(data)
        self.assertEqual([s.id for s in back.scenes], ["a", "b", "c"])

    def test_06_old_project_without_optional_fields_gets_defaults(self):
        data = _manifest_dict(scenes=[{
            "id": "x1", "order": 1,
            "video": {"path": "D:/v.mp4", "path_type": "absolute"},
            # sem playback_mode, audio_source, narration_*
        }])
        back = deserialize_project(data)
        s = back.scenes[0]
        self.assertEqual(s.playback_mode, "loop")
        self.assertEqual(s.audio_source, "tts")
        self.assertEqual(s.narration_voice, "pt-BR-FranciscaNeural")

    def test_07_unicode_and_accents_preserved(self):
        p = _make_project(name="Operação Ação Ç Ñ é", scenes=[
            _make_scene(text="Narração com acentos: ção, maçã, coração — 日本語")
        ])
        text = project_to_json(p)
        back = project_from_json(text)
        self.assertEqual(back.name, "Operação Ação Ç Ñ é")
        self.assertIn("日本語", back.scenes[0].narration_text)


class TestValidatorAndMigrations(unittest.TestCase):

    def test_08_version_1_accepted(self):
        # v1 é aceita e migrada para a versão corrente (v2 — legendas)
        data = migrate_project(_manifest_dict())
        self.assertEqual(data["version"], CURRENT_PROJECT_VERSION)

    def test_09_invalid_format_rejected(self):
        with self.assertRaises(ProjectValidationError):
            validate_project(_manifest_dict(format="OtherFormat"))

    def test_10_unknown_future_version_rejected(self):
        with self.assertRaises(ProjectVersionError):
            migrate_project(_manifest_dict(version=99))

    def test_11_invalid_version_rejected(self):
        for bad in ("1", 0, -1, None):
            with self.assertRaises(ProjectVersionError):
                migrate_project(_manifest_dict(version=bad))

    def test_12_invalid_json_rejected(self):
        with self.assertRaises(ProjectValidationError):
            project_from_json("{not valid json")

    def test_13_non_dict_rejected(self):
        with self.assertRaises(ProjectValidationError):
            validate_project(["not", "a", "dict"])

    def test_14_invalid_playback_mode_rejected(self):
        data = _manifest_dict(scenes=[{
            "id": "s1", "order": 1, "playback_mode": "rewind",
            "video": {"path": "a.mp4", "path_type": "relative"},
        }])
        with self.assertRaises(ProjectValidationError):
            validate_project(data)

    def test_15_invalid_path_type_rejected(self):
        data = _manifest_dict(scenes=[{
            "id": "s1", "order": 1,
            "video": {"path": "a.mp4", "path_type": "ftp"},
        }])
        with self.assertRaises(ProjectValidationError):
            validate_project(data)

    def test_16_reserved_block_with_content_rejected(self):
        with self.assertRaises(ProjectValidationError):
            validate_project(_manifest_dict(ai={"prompt": "x"}))

    def test_17_invalid_project_id_rejected(self):
        data = _manifest_dict()
        data["project"]["id"] = "../evil"
        with self.assertRaises(ProjectValidationError):
            validate_project(data)

    def test_18_missing_video_path_rejected(self):
        data = _manifest_dict(scenes=[{
            "id": "s1", "order": 1,
            "video": {"path_type": "relative"},  # sem path
        }])
        with self.assertRaises(ProjectValidationError):
            validate_project(data)


class TestPaths(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_p4_paths_")
        cls.project_dir = os.path.join(cls.tmp, "projA")
        os.makedirs(os.path.join(cls.project_dir, "assets"), exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_19_relative_path_resolved(self):
        f = os.path.join(self.project_dir, "assets", "cena.mp4")
        _gen_video(f, 1.0)
        ref = {"path": "assets/cena.mp4", "path_type": "relative"}
        r = resolve_asset_ref(ref, self.project_dir, {"mp4"})
        self.assertFalse(r.missing)
        self.assertEqual(os.path.realpath(r.path), os.path.realpath(f))

    def test_20_absolute_path_inside_allowed_root_resolved(self):
        f = os.path.join(UPLOADS_DIR, f"test_{uuid.uuid4().hex}.mp4")
        _gen_video(f, 1.0)
        try:
            ref = {"path": f, "path_type": "absolute"}
            r = resolve_asset_ref(ref, self.project_dir, {"mp4"})
            self.assertFalse(r.missing)
        finally:
            os.remove(f)

    def test_21_absolute_outside_allowed_root_flagged(self):
        f = os.path.join(self.tmp, "ext.mp4")  # fora de USER_DATA_DIR
        _gen_video(f, 1.0)
        ref = {"path": f, "path_type": "absolute"}
        r = resolve_asset_ref(ref, self.project_dir, {"mp4"})
        self.assertTrue(r.missing)
        self.assertEqual(r.reason, "external")

    def test_22_relative_traversal_rejected(self):
        ref = {"path": "../../etc/passwd", "path_type": "relative"}
        with self.assertRaises(ProjectPathError):
            resolve_asset_ref(ref, self.project_dir, {"mp4"})

    def test_23_cross_project_relative_rejected(self):
        ref = {"path": "../outro_projeto/assets/v.mp4", "path_type": "relative"}
        with self.assertRaises(ProjectPathError):
            resolve_asset_ref(ref, self.project_dir, {"mp4"})

    def test_24_missing_relative_marked_not_error(self):
        ref = {"path": "assets/sumiu.mp4", "path_type": "relative"}
        r = resolve_asset_ref(ref, self.project_dir, {"mp4"})
        self.assertTrue(r.missing)
        self.assertIn("sumiu.mp4", r.expected_path)

    def test_25_missing_absolute_marked(self):
        ref = {"path": os.path.join(UPLOADS_DIR, "nao_existe_xyz.mp4"),
               "path_type": "absolute"}
        r = resolve_asset_ref(ref, self.project_dir, {"mp4"})
        self.assertTrue(r.missing)

    def test_26_make_ref_prefers_relative_inside_project(self):
        f = os.path.join(self.project_dir, "assets", "r.mp4")
        _gen_video(f, 1.0)
        ref = make_asset_ref(f, self.project_dir)
        self.assertEqual(ref.path_type, "relative")
        self.assertEqual(ref.path, "assets/r.mp4")

    def test_27_make_ref_absolute_outside_project(self):
        f = os.path.join(UPLOADS_DIR, f"abs_{uuid.uuid4().hex}.mp4")
        _gen_video(f, 1.0)
        try:
            ref = make_asset_ref(f, self.project_dir)
            self.assertEqual(ref.path_type, "absolute")
        finally:
            os.remove(f)


class TestAtomicIO(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_p4_io_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _save_to_tmp(self, project):
        return save_project(project, project_dir=os.path.join(self.tmp, project.id))

    def test_28_save_creates_manifest_and_assets_dir(self):
        p = _make_project(scenes=[_make_scene()])
        path = self._save_to_tmp(p)
        self.assertTrue(path.endswith(".asmproj"))
        self.assertTrue(os.path.isfile(path))
        self.assertTrue(os.path.isdir(os.path.join(self.tmp, p.id, "assets")))

    def test_29_overwrite_creates_bak(self):
        p = _make_project(name="V1", scenes=[_make_scene(text="v1")])
        self._save_to_tmp(p)
        p.name = "V1"  # mesmo nome → mesmo arquivo
        p.scenes[0].narration_text = "v2"
        path = self._save_to_tmp(p)
        bak = path + ".bak"
        self.assertTrue(os.path.isfile(bak))
        old = project_from_json(open(bak, encoding="utf-8").read())
        self.assertEqual(old.scenes[0].narration_text, "v1")

    def test_30_atomic_save_leaves_no_tmp(self):
        p = _make_project(scenes=[_make_scene()])
        path = self._save_to_tmp(p)
        leftovers = glob.glob(os.path.join(os.path.dirname(path), "*.tmp"))
        self.assertEqual(leftovers, [])

    def test_31_failure_preserves_original(self):
        p = _make_project(name="Falha", scenes=[_make_scene(text="original")])
        path = self._save_to_tmp(p)
        original = open(path, "rb").read()

        p.scenes[0].narration_text = "corrompido"
        with mock.patch("slide_project.io.os.replace",
                        side_effect=OSError("simulated disk failure")):
            with self.assertRaises(ProjectIOError):
                self._save_to_tmp(p)

        self.assertEqual(open(path, "rb").read(), original)
        self.assertFalse(os.path.exists(path + ".tmp"))

    def test_32_load_project(self):
        p = _make_project(name="Recarregar", scenes=[_make_scene()])
        path = self._save_to_tmp(p)
        back = load_project(path)
        self.assertEqual(back.name, "Recarregar")
        self.assertEqual(back.project_dir, os.path.dirname(path))

    def test_33_load_rejects_wrong_extension(self):
        bad = os.path.join(self.tmp, "x.json")
        with open(bad, "w") as f:
            f.write("{}")
        with self.assertRaises(ProjectIOError):
            load_project(bad)

    def test_34_manifest_filename_sanitized(self):
        self.assertEqual(manifest_filename("Op K-129"), "Op_K-129.asmproj")
        name = manifest_filename("../../evil")
        self.assertNotIn("..", name)
        self.assertNotIn("/", name)
        self.assertTrue(name.endswith(".asmproj"))


class _EndpointBase(unittest.TestCase):
    """Base: PROJECTS_DIR redirecionado para diretório temporário."""

    @classmethod
    def setUpClass(cls):
        from app_desktop import app
        cls.tmp = tempfile.mkdtemp(prefix="asm_p4_ep_")
        cls.projects_dir = os.path.join(cls.tmp, "projects")
        os.makedirs(cls.projects_dir, exist_ok=True)
        cls._patches = [
            mock.patch("slide_project.io.PROJECTS_DIR", cls.projects_dir),
            mock.patch("slide_project.paths.PROJECTS_DIR", cls.projects_dir),
        ]
        for p in cls._patches:
            p.start()
        cls.client = app.test_client()
        app.testing = True

    @classmethod
    def tearDownClass(cls):
        for p in cls._patches:
            p.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _new(self, name="Meu Projeto"):
        return self.client.post("/api/slide-project/new",
                                json={"name": name})

    def _save(self, payload):
        return self.client.post("/api/slide-project/save",
                                json={"project": payload})

    def _open(self, project_id):
        return self.client.post("/api/slide-project/open",
                                json={"project_id": project_id})

    def _client_scene(self, video_path, sid=None, playback="loop",
                      audio_source="silent", audio_path=None, text=None):
        return {
            "id": sid or uuid.uuid4().hex, "order": 1,
            "video_path": video_path, "video_filename": os.path.basename(video_path),
            "playback_mode": playback, "audio_source": audio_source,
            "narration_text": text, "narration_voice": "pt-BR-FranciscaNeural",
            "audio_path": audio_path, "audio_filename": "",
        }

    def _uploads_video(self, tag):
        """Gera vídeo dentro de UPLOADS_DIR (raiz confiável para assets)."""
        path = os.path.join(UPLOADS_DIR, f"p4test_{tag}_{uuid.uuid4().hex}.mp4")
        _gen_video(path, 1.0)
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
        return path

    def _relink(self, project_id, scene_id, field, src_path, filename):
        """Upload de relink para <proj>/assets via endpoint."""
        with open(src_path, "rb") as fh:
            r = self.client.post(
                "/api/slide-project/relink",
                content_type="multipart/form-data",
                data={
                    "scene_id": scene_id, "field": field,
                    "project_id": project_id,
                    "file": (_io.BytesIO(fh.read()), filename),
                })
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()

    def _save_as(self, payload, name):
        return self.client.post("/api/slide-project/save-as",
                                json={"project": payload, "name": name})

    def _wait_job(self, job_id, timeout=180):
        from local_render.job_queue import JobStatus
        for _ in range(timeout):
            r = self.client.get(f"/api/slide-video/status/{job_id}")
            st = r.get_json()
            if st.get("status") == JobStatus.COMPLETED:
                self.assertTrue(os.path.exists(st["result"]["video_path"]))
                return st
            if st.get("status") in (JobStatus.FAILED, JobStatus.CANCELLED):
                self.fail(f"Job {st.get('status')}: {st.get('error')}")
            time.sleep(1)
        self.fail("Timeout aguardando job")


class TestProjectEndpoints(_EndpointBase):

    def test_35_new_project(self):
        r = self._new("K-129")
        self.assertEqual(r.status_code, 200)
        p = r.get_json()["project"]
        self.assertTrue(p["id"])
        self.assertEqual(p["name"], "K-129")
        self.assertEqual(p["scenes"], [])

    def test_36_save_creates_managed_file(self):
        pid = self._new().get_json()["project"]["id"]
        v = os.path.join(self.tmp, "v1.mp4")
        _gen_video(v, 1.0)
        payload = {"id": pid, "name": "Teste Save",
                   "settings": {}, "scenes": [self._client_scene(v)]}
        r = self._save(payload)
        self.assertEqual(r.status_code, 200, r.get_json())
        manifest = find_manifest(pid)
        self.assertTrue(manifest)
        self.assertTrue(manifest.startswith(self.projects_dir))

    def test_37_save_as_creates_independent_copy(self):
        pid = self._new().get_json()["project"]["id"]
        v = os.path.join(self.tmp, "v2.mp4")
        _gen_video(v, 1.0)
        payload = {"id": pid, "name": "Orig",
                   "settings": {}, "scenes": [self._client_scene(v)]}
        self._save(payload)
        r = self.client.post("/api/slide-project/save-as",
                             json={"project": payload, "name": "Cópia"})
        self.assertEqual(r.status_code, 200, r.get_json())
        new_id = r.get_json()["project"]["id"]
        self.assertNotEqual(new_id, pid)
        self.assertTrue(find_manifest(pid))       # original intacto
        self.assertTrue(find_manifest(new_id))    # cópia existe

    def test_38_save_as_malicious_name_rejected(self):
        r = self.client.post("/api/slide-project/save-as", json={
            "project": {"id": uuid.uuid4().hex, "name": "x", "scenes": []},
            "name": "../../evil.asmproj",
        })
        self.assertEqual(r.status_code, 400)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "evil.asmproj")))

    def test_39_malicious_project_id_rejected(self):
        for bad in ("../../other-project", "../x", "a/b", "..\\.."):
            r = self._open(bad)
            self.assertEqual(r.status_code, 400, bad)

    def test_40_open_managed_project(self):
        pid = self._new("Para Abrir").get_json()["project"]["id"]
        v = self._uploads_video("vo")
        payload = {"id": pid, "name": "Para Abrir", "settings": {"fps": 60},
                   "scenes": [self._client_scene(v, playback="freeze_last", text="oi")]}
        self._save(payload)
        r = self._open(pid)
        self.assertEqual(r.status_code, 200, r.get_json())
        p = r.get_json()["project"]
        self.assertEqual(p["name"], "Para Abrir")
        self.assertEqual(p["scenes"][0]["playback_mode"], "freeze_last")
        self.assertEqual(p["scenes"][0]["narration_text"], "oi")
        self.assertEqual(p["settings"]["fps"], 60)
        self.assertFalse(p["scenes"][0]["video_missing"])

    def test_41_open_external_upload(self):
        data = _manifest_dict(scenes=[{
            "id": "s1", "order": 1,
            "video": {"path": "assets/v.mp4", "path_type": "relative",
                      "filename": "v.mp4"},
            "playback_mode": "trim",
        }])
        r = self.client.post(
            "/api/slide-project/open",
            content_type="multipart/form-data",
            data={"project": (_io.BytesIO(json.dumps(data).encode()),
                              "externo.asmproj")},
        )
        self.assertEqual(r.status_code, 200, r.get_json())
        p = r.get_json()["project"]
        # ref relativa de upload isolado → esperado: missing
        self.assertTrue(p["scenes"][0]["video_missing"])
        self.assertEqual(r.get_json()["missing_assets"], 1)

    def test_42_open_upload_bad_extension_rejected(self):
        r = self.client.post(
            "/api/slide-project/open",
            content_type="multipart/form-data",
            data={"project": (_io.BytesIO(b"{}"), "evil.exe")},
        )
        self.assertEqual(r.status_code, 400)

    def test_43_open_upload_invalid_json_rejected(self):
        r = self.client.post(
            "/api/slide-project/open",
            content_type="multipart/form-data",
            data={"project": (_io.BytesIO(b"not json"), "x.asmproj")},
        )
        self.assertEqual(r.status_code, 400)

    def test_44_export_project(self):
        pid = self._new("Exportável").get_json()["project"]["id"]
        self._save({"id": pid, "name": "Exportável", "settings": {}, "scenes": []})
        r = self.client.get(f"/api/slide-project/export/{pid}")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b'"AnimatedSlidesMakerProject"', r.get_data())

    def test_45_export_malicious_id_rejected(self):
        r = self.client.get("/api/slide-project/export/..%2F..%2Fetc")
        self.assertEqual(r.status_code, 404)

    def test_46_save_invalid_payload_rejected(self):
        r = self._save({"id": "!!bad!!", "name": "x", "scenes": []})
        self.assertEqual(r.status_code, 400)

    def test_47_list_projects(self):
        pid = self._new("Listável").get_json()["project"]["id"]
        self._save({"id": pid, "name": "Listável", "settings": {}, "scenes": []})
        r = self.client.get("/api/slide-project/list")
        names = [p["name"] for p in r.get_json()["projects"]]
        self.assertIn("Listável", names)


class TestIsolation(_EndpointBase):
    """Isolamento entre projetos — nenhum estado compartilhado."""

    def test_48_project_A_not_altered_by_B(self):
        v = self._uploads_video("iso")
        pa = self._new("Proj A").get_json()["project"]
        pb = self._new("Proj B").get_json()["project"]
        self._save({"id": pa["id"], "name": "Proj A", "settings": {"fps": 24},
                    "scenes": [self._client_scene(v, playback="loop", text="A")]})
        self._save({"id": pb["id"], "name": "Proj B", "settings": {"fps": 60},
                    "scenes": [self._client_scene(v, playback="trim", text="B")]})
        a = self._open(pa["id"]).get_json()["project"]
        self.assertEqual(a["name"], "Proj A")
        self.assertEqual(a["settings"]["fps"], 24)
        self.assertEqual(a["scenes"][0]["narration_text"], "A")

    def test_49_sequential_opens_no_shared_state(self):
        pa = self._new("Seq A").get_json()["project"]
        pb = self._new("Seq B").get_json()["project"]
        self._save({"id": pa["id"], "name": "Seq A", "settings": {}, "scenes": []})
        self._save({"id": pb["id"], "name": "Seq B", "settings": {}, "scenes": []})
        a = self._open(pa["id"]).get_json()["project"]
        b = self._open(pb["id"]).get_json()["project"]
        self.assertEqual(a["id"], pa["id"])
        self.assertEqual(b["id"], pb["id"])
        self.assertNotEqual(a["name"], b["name"])

    def test_50_cross_project_asset_escape_rejected(self):
        # Manifesto de A com ref relativa apontando para assets de B
        pa = self._new("Esc A").get_json()["project"]
        pb = self._new("Esc B").get_json()["project"]
        pdir_a = project_dir_for(pa["id"])
        os.makedirs(pdir_a, exist_ok=True)
        data = _manifest_dict(scenes=[{
            "id": "s1", "order": 1,
            "video": {"path": f"../{pb['id']}/assets/v.mp4",
                      "path_type": "relative", "filename": "v.mp4"},
        }])
        data["project"]["id"] = pa["id"]
        with open(os.path.join(pdir_a, "x.asmproj"), "w", encoding="utf-8") as f:
            json.dump(data, f)
        r = self._open(pa["id"])
        self.assertEqual(r.status_code, 400)

    def test_51_render_project_id_traversal_rejected(self):
        r = self.client.post("/api/slide-video/render", json={
            "project_id": "../../etc",
            "scenes": [{"id": "s", "path": "x.mp4"}],
            "settings": {}, "bg_music": "none",
        })
        self.assertEqual(r.status_code, 400)


class TestEndToEnd(_EndpointBase):
    """Fluxo completo: criar → importar → salvar → abrir → render →
    mover asset → missing → relink → render novamente."""

    def test_52_e2e_full_cycle(self):
        # 1. Novo projeto
        proj = self._new("E2E").get_json()["project"]
        pid = proj["id"]

        # 2. Importa dois MP4 sintéticos + um áudio de narração
        v1 = os.path.join(self.tmp, "e2e-1.mp4")
        v2 = os.path.join(self.tmp, "e2e-2.mp4")
        a1 = os.path.join(self.tmp, "e2e-narr.wav")
        _gen_video(v1, 2.0)
        _gen_video(v2, 3.0)
        _gen_audio(a1, 2.0)

        def upload(field, path, url):
            with open(path, "rb") as fh:
                r = self.client.post(url, content_type="multipart/form-data",
                                     data={field: (_io.BytesIO(fh.read()),
                                                   os.path.basename(path))})
            self.assertEqual(r.status_code, 200, r.get_json())
            return r.get_json()

        imp = self.client.post("/api/slide-video/import",
                               content_type="multipart/form-data",
                               data={
                                   "videos": [
                                       (_io.BytesIO(open(v1, "rb").read()), "e2e-1.mp4"),
                                       (_io.BytesIO(open(v2, "rb").read()), "e2e-2.mp4"),
                                   ]
                               })
        self.assertEqual(imp.status_code, 200)
        imported = imp.get_json()["scenes"]
        self.assertEqual(len(imported), 2)

        audio = upload("audio", a1, "/api/slide-video/import-audio")

        # 3. Monta cenas: loop + freeze_last com narração importada
        scenes = []
        for i, item in enumerate(imported):
            scenes.append({
                "id": item["id"], "order": i + 1,
                "video_path": item["path"],
                "video_filename": item["original_name"],
                "playback_mode": "loop" if i == 0 else "freeze_last",
                "audio_source": "imported",
                "narration_text": None, "narration_voice": None,
                "audio_path": audio["path"],
                "audio_filename": audio["original_name"],
            })

        # 4. Salva
        payload = {"id": pid, "name": "E2E",
                   "settings": {"normalize_narration": False,
                                "trim_trailing_silence": False},
                   "scenes": scenes}
        r = self._save(payload)
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertTrue(find_manifest(pid))

        # 5. Reabre e confirma restauração
        r = self._open(pid)
        self.assertEqual(r.status_code, 200)
        opened = r.get_json()["project"]
        self.assertEqual(r.get_json()["missing_assets"], 0)
        self.assertEqual(opened["scenes"][0]["playback_mode"], "loop")
        self.assertEqual(opened["scenes"][1]["playback_mode"], "freeze_last")
        self.assertEqual(opened["scenes"][0]["audio_source"], "imported")
        self.assertFalse(opened["settings"]["normalize_narration"])

        # 6. Renderiza a partir do projeto aberto
        render_scenes = [{
            "id": s["id"], "path": s["video_path"],
            "playback_mode": s["playback_mode"],
            "imported_audio_path": s["audio_path"],
        } for s in opened["scenes"]]
        r = self.client.post("/api/slide-video/render", json={
            "project_id": pid, "scenes": render_scenes,
            "settings": {"width": 640, "height": 360},
            "bg_music": "none",
        })
        self.assertEqual(r.status_code, 200, r.get_json())
        job_id = r.get_json()["job_id"]
        self._wait_job(job_id)

        # 7. Move um MP4 e reabre → missing
        moved_path = opened["scenes"][0]["video_path"]
        moved_away = moved_path + ".moved"
        os.replace(moved_path, moved_away)
        try:
            r = self._open(pid)
            self.assertEqual(r.status_code, 200)
            reopened = r.get_json()["project"]
            self.assertTrue(reopened["scenes"][0]["video_missing"])
            self.assertIn(".mp4", reopened["scenes"][0]["expected_video_path"])
            self.assertFalse(reopened["scenes"][1]["video_missing"])
            self.assertEqual(r.get_json()["missing_assets"], 1)

            # 8. Relink via upload
            with open(moved_away, "rb") as fh:
                r = self.client.post(
                    "/api/slide-project/relink",
                    content_type="multipart/form-data",
                    data={
                        "scene_id": reopened["scenes"][0]["id"],
                        "field": "video",
                        "project_id": pid,
                        "file": (_io.BytesIO(fh.read()), "relinked.mp4"),
                    })
            self.assertEqual(r.status_code, 200, r.get_json())
            new_path = r.get_json()["path"]
            self.assertIn("assets", new_path)  # foi para assets/ do projeto
        finally:
            os.replace(moved_away, moved_path)  # restaura para cleanup

        # 9. Renderiza de novo com o asset relinked
        render_scenes[0]["path"] = new_path
        r = self.client.post("/api/slide-video/render", json={
            "project_id": pid, "scenes": render_scenes,
            "settings": {"width": 640, "height": 360},
            "bg_music": "none",
        })
        self.assertEqual(r.status_code, 200, r.get_json())
        self._wait_job(r.get_json()["job_id"])


class TestSaveAsIndependence(_EndpointBase):
    """FASE4-PROJ-02: Save As deve copiar assets locais do projeto de origem.

    Sem a cópia, o manifesto de B apontaria para PROJECTS_DIR/<A>/assets e
    /render rejeitaria (B só autoriza UPLOADS_DIR + PROJECTS_DIR/<B>).
    """

    def _project_with_relinked_video(self):
        """Cria projeto A salvo com vídeo relinkado dentro de A/assets."""
        pid = self._new("Proj A").get_json()["project"]["id"]
        v = self._uploads_video("sai")
        payload = {"id": pid, "name": "Proj A", "settings": {},
                   "scenes": [self._client_scene(v, sid="sc1")]}
        r = self._save(payload)
        self.assertEqual(r.status_code, 200, r.get_json())

        relinked_src = os.path.join(self.tmp, f"relink_{uuid.uuid4().hex}.mp4")
        _gen_video(relinked_src, 1.0)
        rel = self._relink(pid, "sc1", "video", relinked_src, "rel_vid.mp4")
        a_asset = rel["path"]
        self.assertTrue(os.path.realpath(a_asset).startswith(
            os.path.realpath(project_dir_for(pid))), a_asset)

        payload["scenes"][0]["video_path"] = a_asset
        payload["scenes"][0]["video_filename"] = "rel_vid.mp4"
        r = self._save(payload)
        self.assertEqual(r.status_code, 200, r.get_json())
        return pid, payload, a_asset

    def test_53_save_as_copies_project_local_video(self):
        pid, payload, a_asset = self._project_with_relinked_video()

        r = self._save_as(payload, "Proj B")
        self.assertEqual(r.status_code, 200, r.get_json())
        bid = r.get_json()["project"]["id"]
        self.assertNotEqual(bid, pid)

        # B. manifesto de B não referencia o diretório de A
        manifest_b = find_manifest(bid)
        with open(manifest_b, encoding="utf-8") as f:
            manifest_text = f.read()
        self.assertNotIn(pid, manifest_text)

        # E. cópia física dentro de PROJECTS_DIR/B/assets/
        b_assets = os.path.join(project_dir_for(bid), "assets")
        copies = [f for f in os.listdir(b_assets) if f.endswith(".mp4")]
        self.assertEqual(len(copies), 1, os.listdir(b_assets))
        self.assertEqual(open(os.path.join(b_assets, copies[0]), "rb").read(),
                         open(a_asset, "rb").read())

        # C. remover asset de A → B continua válido
        os.remove(a_asset)
        r = self._open(bid)
        self.assertEqual(r.status_code, 200, r.get_json())
        opened = r.get_json()["project"]
        self.assertFalse(opened["scenes"][0]["video_missing"])
        self.assertTrue(os.path.realpath(opened["scenes"][0]["video_path"])
                        .startswith(os.path.realpath(project_dir_for(bid))))

        # A. render de B (path autorizado: PROJECTS_DIR/B)
        r = self.client.post("/api/slide-video/render", json={
            "project_id": bid,
            "scenes": [{"id": "sc1", "path": opened["scenes"][0]["video_path"],
                        "playback_mode": "loop"}],
            "settings": {"width": 640, "height": 360},
            "bg_music": "none",
        })
        self.assertEqual(r.status_code, 200, r.get_json())
        self._wait_job(r.get_json()["job_id"])

    def test_54_save_as_copies_project_local_audio(self):
        # D. mesmo cenário para áudio importado/relinkado
        pid = self._new("Proj Aa").get_json()["project"]["id"]
        v = self._uploads_video("saa")
        a_src = os.path.join(self.tmp, "narr.wav")
        _gen_audio(a_src, 1.0)
        payload = {"id": pid, "name": "Proj Aa", "settings": {},
                   "scenes": [self._client_scene(v, sid="sc1",
                                                 audio_source="silent")]}
        self._save(payload)

        rel = self._relink(pid, "sc1", "audio", a_src, "rel_audio.wav")
        a_audio = rel["path"]
        self.assertTrue(os.path.realpath(a_audio).startswith(
            os.path.realpath(project_dir_for(pid))))

        payload["scenes"][0]["audio_source"] = "imported"
        payload["scenes"][0]["audio_path"] = a_audio
        payload["scenes"][0]["audio_filename"] = "rel_audio.wav"
        self._save(payload)

        r = self._save_as(payload, "Proj Ba")
        self.assertEqual(r.status_code, 200, r.get_json())
        bid = r.get_json()["project"]["id"]

        with open(find_manifest(bid), encoding="utf-8") as f:
            self.assertNotIn(pid, f.read())

        b_audio = os.path.join(project_dir_for(bid), "assets", "rel_audio.wav")
        self.assertTrue(os.path.isfile(b_audio))

        os.remove(a_audio)  # remove asset de A
        opened = self._open(bid).get_json()["project"]
        self.assertFalse(opened["scenes"][0]["audio_missing"])
        self.assertEqual(opened["scenes"][0]["audio_source"], "imported")

    def test_55_save_as_shares_uploads_assets(self):
        # Assets em UPLOADS_DIR continuam compartilhados — não são copiados
        pid = self._new("Proj U").get_json()["project"]["id"]
        v = self._uploads_video("sau")
        payload = {"id": pid, "name": "Proj U", "settings": {},
                   "scenes": [self._client_scene(v)]}
        self._save(payload)

        r = self._save_as(payload, "Proj Ub")
        self.assertEqual(r.status_code, 200, r.get_json())
        bid = r.get_json()["project"]["id"]

        opened = self._open(bid).get_json()["project"]
        self.assertEqual(os.path.realpath(opened["scenes"][0]["video_path"]),
                         os.path.realpath(v))
        # nenhuma cópia criada em B/assets
        b_assets = os.path.join(project_dir_for(bid), "assets")
        self.assertEqual(os.listdir(b_assets), [])

    def test_56_save_as_missing_source_asset_stays_missing_in_b(self):
        # Asset de A já ausente no Save As: ref é re-apontada para B/assets
        # (relativa) e a cena abre como missing — relinkável em B.
        pid = self._new("Proj M").get_json()["project"]["id"]
        v = self._uploads_video("sam")
        payload = {"id": pid, "name": "Proj M", "settings": {},
                   "scenes": [self._client_scene(v, sid="sc1")]}
        self._save(payload)

        src = os.path.join(self.tmp, "gone.mp4")
        _gen_video(src, 1.0)
        rel = self._relink(pid, "sc1", "video", src, "gone.mp4")
        payload["scenes"][0]["video_path"] = rel["path"]
        self._save(payload)
        os.remove(rel["path"])  # some antes do Save As

        r = self._save_as(payload, "Proj Mb")
        self.assertEqual(r.status_code, 200, r.get_json())
        bid = r.get_json()["project"]["id"]
        with open(find_manifest(bid), encoding="utf-8") as f:
            self.assertNotIn(pid, f.read())
        opened = self._open(bid).get_json()["project"]
        self.assertTrue(opened["scenes"][0]["video_missing"])


class TestModalOverlayRegression(unittest.TestCase):
    """FASE4-UI-01: modais .modal-overlay.hidden devem ter display:none.

    Bug: `.hidden{display:none}` perdia para `.modal-overlay{display:flex}`
    (mesma especificidade, regra posterior vencia) — os overlays ficavam
    permanentemente visíveis e bloqueavam todos os cliques da página.
    """

    def test_modal_overlay_hidden_rule_prevents_click_blocker(self):
        template_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "templates", "videos_de_slides.html")
        with open(template_path, encoding="utf-8") as f:
            css = f.read()
        css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)

        # Extrai regras "seletor { corpo }" e procura uma que combine
        # .modal-overlay + .hidden com display:none.
        found = False
        for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
            selectors, body = m.group(1), m.group(2)
            for sel in selectors.split(","):
                sel = sel.strip()
                if (".modal-overlay" in sel and ".hidden" in sel
                        and re.search(r"display\s*:\s*none", body)):
                    found = True
        self.assertTrue(
            found,
            "Falta regra '.modal-overlay.hidden { display:none }' no template — "
            "modais ficariam permanentemente visíveis bloqueando cliques "
            "(regressão FASE4-UI-01)")

        # Garante também que o modal aberto continua flex (fix não quebrou o caso normal)
        open_ok = False
        for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
            selectors, body = m.group(1), m.group(2)
            for sel in selectors.split(","):
                sel = sel.strip()
                if (".modal-overlay" in sel and ".hidden" not in sel
                        and re.search(r"display\s*:\s*flex", body)):
                    open_ok = True
        self.assertTrue(open_ok, "Regra .modal-overlay{display:flex} ausente")


class TestUntrustedDataRendering(unittest.TestCase):
    """FASE4-SEC-01: dados do .asmproj são entrada não confiável — nunca
    interpolados em innerHTML/insertAdjacentHTML. Guarda estática de
    regressão contra as interpolações inseguras conhecidas."""

    TEMPLATE = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "templates", "videos_de_slides.html")

    # Campos vindos do manifesto/serializador — não podem aparecer como
    # expressão ${...} dentro de template literals atribuídos a innerHTML.
    UNTRUSTED = (
        "s.original_name", "s.expected_video_path", "s.expected_audio_path",
        "s.narration_text", "s.path", "importedName",
        "p.name", "p.updated_at", "data.path", "data.filename",
        "data.original_name",
    )

    def test_57_no_untrusted_interpolation_in_innerhtml(self):
        with open(self.TEMPLATE, encoding="utf-8") as f:
            html = f.read()

        # Blocos `innerHTML = `...`` (template literals)
        blocks = re.findall(r"innerHTML\s*\+?=\s*`([^`]*)`", html)
        self.assertTrue(blocks, "Nenhum template literal de innerHTML encontrado")
        for block in blocks:
            for field in self.UNTRUSTED:
                self.assertNotIn(
                    "${" + field, block,
                    f"Interpolação insegura de '{field}' em innerHTML")

        # Nenhum insertAdjacentHTML/outerHTML/document.write no arquivo
        for bad in ("insertAdjacentHTML", ".outerHTML", "document.write"):
            self.assertNotIn(
                bad, html, f"Uso de {bad} proibido para dados não confiáveis")

        # innerHTML restante deve ser literal estático (sem ${)
        for m in re.finditer(r"innerHTML\s*\+?=\s*'([^']*)'", html):
            self.assertNotIn("${", m.group(1))

    def test_58_saveas_cancel_clears_pending_action(self):
        """FASE4-UI-03: cancelar Save As deve limpar pendingAction —
        senão um Save As posterior executaria a ação adiada obsoleta."""
        with open(self.TEMPLATE, encoding="utf-8") as f:
            html = f.read()
        m = re.search(
            r"\$\('saveAsCancel'\)\.addEventListener\('click',\s*"
            r"(?:async\s*)?\(\)\s*=>\s*\{([^}]*)\}",
            html)
        self.assertIsNotNone(m, "Handler saveAsCancel não encontrado")
        self.assertIn("pendingAction = null", m.group(1),
                      "saveAsCancel não limpa pendingAction (FASE4-UI-03)")


if __name__ == "__main__":
    unittest.main(verbosity=2)
