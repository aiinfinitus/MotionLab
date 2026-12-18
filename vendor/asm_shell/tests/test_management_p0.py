"""
UX Gate P0 — gerenciamento de projetos e vídeos gerados.

Cobre: listagem com busca/ordenação/paginação, exclusão recuperável de
projetos (lixeira), exclusão de vídeos com confinamento de path,
bloqueio de jobs ativos, ids maliciosos, dupla exclusão, mídia
compartilhada preservada, persistência do histórico e erro de disco.

Todos os dados usam fixtures em diretórios temporários — nenhum dado
real de USER_DATA_DIR é tocado.
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import slide_project.io as proj_io
import app_desktop
from app_desktop import app
from local_render.job_queue import Job, JobStatus, job_manager


def _write_project(root, pid, name, updated_at, scene_count=2):
    pdir = os.path.join(root, pid)
    os.makedirs(os.path.join(pdir, "assets"), exist_ok=True)
    manifest = {
        "version": 5,
        "project": {"id": pid, "name": name, "updated_at": updated_at},
        "scenes": [{"id": f"s{i}"} for i in range(scene_count)],
    }
    path = os.path.join(pdir, f"{name}.asmproj")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(manifest, f)
    return pdir


class _ProjectsDirCase(unittest.TestCase):
    """Redireciona PROJECTS_DIR (io + endpoint) para tmp."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_p0_projects_")
        cls.projects = os.path.join(cls.tmp, "projects")
        os.makedirs(cls.projects)
        cls.client = app.test_client()
        app.testing = True
        cls._patches = [
            mock.patch.object(proj_io, "PROJECTS_DIR", cls.projects),
            mock.patch.object(app_desktop, "PROJECTS_DIR", cls.projects),
        ]
        for p in cls._patches:
            p.start()

    @classmethod
    def tearDownClass(cls):
        for p in cls._patches:
            p.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)


class TestProjectList(_ProjectsDirCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _write_project(cls.projects, "aaaa1111", "Alpha", "2026-10-01T10:00:00", 3)
        _write_project(cls.projects, "bbbb2222", "Beta Vídeo", "2026-10-05T10:00:00", 1)
        _write_project(cls.projects, "cccc3333", "Gamma Aula", "2026-10-03T10:00:00", 5)

    def test_list_sorted_by_updated_desc_with_scene_count(self):
        data = self.client.get("/api/slide-project/list").get_json()
        names = [p["name"] for p in data["projects"]]
        self.assertEqual(names, ["Beta Vídeo", "Gamma Aula", "Alpha"])
        self.assertEqual(data["total"], 3)
        counts = {p["name"]: p["scene_count"] for p in data["projects"]}
        self.assertEqual(counts["Gamma Aula"], 5)

    def test_search_filter(self):
        data = self.client.get("/api/slide-project/list?q=vídeo").get_json()
        self.assertEqual([p["name"] for p in data["projects"]], ["Beta Vídeo"])
        self.assertEqual(data["total"], 1)

    def test_sort_by_name(self):
        data = self.client.get("/api/slide-project/list?sort=name").get_json()
        self.assertEqual(
            [p["name"] for p in data["projects"]],
            ["Alpha", "Beta Vídeo", "Gamma Aula"])

    def test_pagination(self):
        page1 = self.client.get("/api/slide-project/list?limit=2").get_json()
        page2 = self.client.get(
            "/api/slide-project/list?limit=2&offset=2").get_json()
        self.assertEqual(len(page1["projects"]), 2)
        self.assertEqual(len(page2["projects"]), 1)
        self.assertEqual(page1["total"], 3)
        self.assertEqual(page2["total"], 3)

    def test_invalid_pagination_rejected(self):
        resp = self.client.get("/api/slide-project/list?limit=abc")
        self.assertEqual(resp.status_code, 400)


class TestProjectDelete(_ProjectsDirCase):

    def _mk(self, pid="deadbeef"):
        return _write_project(self.projects, pid, "Apagar", "2026-10-09T00:00:00")

    def test_delete_moves_dir_to_recoverable_trash(self):
        pdir = self._mk()
        resp = self.client.post(
            "/api/slide-project/delete", json={"project_id": "deadbeef"})
        self.assertEqual(resp.status_code, 200)
        trashed_as = resp.get_json()["trashed_as"]
        self.assertFalse(os.path.exists(pdir))
        trash = os.path.join(self.projects, ".trash")
        moved = os.path.join(trash, trashed_as)
        self.assertTrue(os.path.isdir(moved))
        # manifesto do projeto preservado dentro da lixeira (recuperável)
        self.assertTrue(os.path.isfile(
            os.path.join(moved, "Apagar.asmproj")))

    def test_deleted_project_disappears_from_list(self):
        self._mk("ffff0001")
        self.client.post("/api/slide-project/delete",
                         json={"project_id": "ffff0001"})
        data = self.client.get("/api/slide-project/list").get_json()
        self.assertNotIn("ffff0001",
                         [p["project_id"] for p in data["projects"]])
        # a própria lixeira não vira projeto listado
        self.assertNotIn(".trash",
                         [p["project_id"] for p in data["projects"]])

    def test_delete_traversal_and_invalid_ids(self):
        for bad in ["..", "..\\projects", "../../../etc", ".trash",
                    "a/b", "", "ab", None]:
            resp = self.client.post("/api/slide-project/delete",
                                    json={"project_id": bad})
            self.assertIn(resp.status_code, (400, 404), bad)

    def test_delete_missing_returns_404(self):
        resp = self.client.post("/api/slide-project/delete",
                                json={"project_id": "zzzz9999"})
        self.assertEqual(resp.status_code, 404)

    def test_double_delete_second_is_404(self):
        self._mk("dddd0000")
        r1 = self.client.post("/api/slide-project/delete",
                              json={"project_id": "dddd0000"})
        r2 = self.client.post("/api/slide-project/delete",
                              json={"project_id": "dddd0000"})
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 404)

    def test_external_shared_media_untouched(self):
        # mídia fora do diretório do projeto (uploads compartilhados)
        external = os.path.join(self.tmp, "uploads", "shared.wav")
        os.makedirs(os.path.dirname(external), exist_ok=True)
        with open(external, "wb") as f:
            f.write(b"RIFF")
        self._mk("eeee0001")
        self.client.post("/api/slide-project/delete",
                         json={"project_id": "eeee0001"})
        self.assertTrue(os.path.isfile(external))

    def test_delete_disk_error_returns_500(self):
        self._mk("eeff0002")
        with mock.patch.object(app_desktop.shutil, "move",
                               side_effect=OSError("disk locked")):
            resp = self.client.post("/api/slide-project/delete",
                                    json={"project_id": "eeff0002"})
        self.assertEqual(resp.status_code, 500)
        # diretório original permanece
        self.assertTrue(os.path.isdir(
            os.path.join(self.projects, "eeff0002")))


class _VideoJobsCase(unittest.TestCase):
    """Injeta jobs-fixture no job_manager e VIDEOS_DIR temporário."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_p0_videos_")
        cls.videos = os.path.join(cls.tmp, "videos")
        os.makedirs(cls.videos)
        cls.client = app.test_client()
        app.testing = True
        cls.history_file = os.path.join(cls.tmp, "jobs_history.json")
        cls._patches = [
            mock.patch.object(app_desktop, "VIDEOS_DIR", cls.videos),
            mock.patch.object(job_manager, "history_file", cls.history_file),
        ]
        for p in cls._patches:
            p.start()

    @classmethod
    def tearDownClass(cls):
        for p in cls._patches:
            p.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self._saved = dict(job_manager._jobs)
        job_manager._jobs.clear()

    def tearDown(self):
        job_manager._jobs.clear()
        job_manager._jobs.update(self._saved)

    def _mk_video(self, name="out.mp4", inside=True):
        d = self.videos if inside else self.tmp
        path = os.path.join(d, name)
        with open(path, "wb") as f:
            f.write(b"\x00" * 2048)
        return path

    def _mk_job(self, job_id, status, video_path=None, label=""):
        job = Job(job_id, "__test__", {"label": label} if label else {})
        job.status = status
        job.result = {"video_path": video_path} if video_path else None
        job_manager._jobs[job_id] = job
        return job


class TestVideoList(_VideoJobsCase):

    def test_list_shows_name_size_date_missing(self):
        vp = self._mk_video()
        self._mk_job("jobdone1", JobStatus.COMPLETED, vp, "Aula de matemática")
        self._mk_job("jobgone2", JobStatus.COMPLETED, os.path.join(
            self.videos, "desaparecido.mp4"))
        data = self.client.get("/api/videos").get_json()
        vids = {v["job_id"]: v for v in data["videos"]}
        self.assertEqual(vids["jobdone1"]["name"], "Aula de matemática")
        self.assertEqual(vids["jobdone1"]["size_bytes"], 2048)
        self.assertFalse(vids["jobdone1"]["file_missing"])
        self.assertTrue(vids["jobgone2"]["file_missing"])
        self.assertIsNotNone(vids["jobdone1"]["created_at"])


class TestVideoDelete(_VideoJobsCase):

    def test_delete_removes_mp4_and_history_entry(self):
        vp = self._mk_video()
        self._mk_job("delme000", JobStatus.COMPLETED, vp)
        resp = self.client.post("/api/video/delete/delme000")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["file_deleted"])
        self.assertFalse(os.path.exists(vp))
        self.assertIsNone(job_manager.get_status("delme000"))
        # histórico persistido em disco sem o job
        with open(self.history_file, encoding="utf-8") as f:
            ids = [j["job_id"] for j in json.load(f)]
        self.assertNotIn("delme000", ids)

    def test_delete_active_job_blocked(self):
        for status in (JobStatus.QUEUED, JobStatus.PROCESSING):
            self._mk_job("active01", status)
            resp = self.client.post("/api/video/delete/active01")
            self.assertEqual(resp.status_code, 409, status)
            self.assertIsNotNone(job_manager.get_status("active01"))

    def test_delete_missing_file_still_clears_history(self):
        self._mk_job("gone0001", JobStatus.COMPLETED,
                     os.path.join(self.videos, "nada.mp4"))
        resp = self.client.post("/api/video/delete/gone0001")
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.get_json()["file_deleted"])
        self.assertIsNone(job_manager.get_status("gone0001"))

    def test_delete_unknown_job_404(self):
        resp = self.client.post("/api/video/delete/naoexiste")
        self.assertEqual(resp.status_code, 404)

    def test_double_delete_second_is_404(self):
        vp = self._mk_video()
        self._mk_job("twice001", JobStatus.COMPLETED, vp)
        self.assertEqual(
            self.client.post("/api/video/delete/twice001").status_code, 200)
        self.assertEqual(
            self.client.post("/api/video/delete/twice001").status_code, 404)

    def test_file_outside_videos_dir_never_deleted(self):
        outside = self._mk_video("fora.mp4", inside=False)
        self._mk_job("outside1", JobStatus.COMPLETED, outside)
        resp = self.client.post("/api/video/delete/outside1")
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.get_json()["file_deleted"])
        # arquivo fora do diretório autorizado preservado
        self.assertTrue(os.path.isfile(outside))
        # registro ainda removido do histórico
        self.assertIsNone(job_manager.get_status("outside1"))

    def test_non_mp4_never_deleted(self):
        sneaky = os.path.join(self.videos, "notavideo.txt")
        with open(sneaky, "w") as f:
            f.write("x")
        self._mk_job("sneaky01", JobStatus.COMPLETED, sneaky)
        resp = self.client.post("/api/video/delete/sneaky01")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(os.path.isfile(sneaky))

    def test_delete_disk_error_keeps_job(self):
        vp = self._mk_video()
        self._mk_job("diskerr1", JobStatus.COMPLETED, vp)
        with mock.patch.object(app_desktop.os, "remove",
                               side_effect=OSError("locked")):
            resp = self.client.post("/api/video/delete/diskerr1")
        self.assertEqual(resp.status_code, 500)
        self.assertIsNotNone(job_manager.get_status("diskerr1"))
        self.assertTrue(os.path.isfile(vp))

    def test_traversal_like_job_id_safe(self):
        for bad in ["..", "..%2F..", "../x", "a/b"]:
            resp = self.client.post("/api/video/delete/" + bad)
            self.assertIn(resp.status_code, (404, 405, 308), bad)

    def test_history_survives_reload(self):
        vp = self._mk_video()
        self._mk_job("persist1", JobStatus.COMPLETED, vp)
        self.client.post("/api/video/delete/persist1")
        # simula restart: nova instância lendo o mesmo history_file
        from local_render.job_queue import LocalJobManager
        fresh = LocalJobManager.__new__(LocalJobManager)
        import queue, threading
        fresh._queue = queue.Queue()
        fresh._jobs = {}
        fresh._lock = threading.RLock()
        fresh.history_file = self.history_file
        fresh._load_history()
        self.assertNotIn("persist1", fresh._jobs)


if __name__ == "__main__":
    unittest.main()
