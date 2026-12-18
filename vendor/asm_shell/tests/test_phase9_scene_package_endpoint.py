"""
Fase 9C — endpoint POST /api/slide-video/import-scene-package + UI.

Cobre a boundary de transporte (multipart não confiável), staging
temporário, limites de upload, cleanup e o contrato de resposta.
O core importer (slide_import.scene_package) segue autoridade de
schema/mídia — estes testes não duplicam essa validação.
"""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app_desktop  # noqa: E402
from app_desktop import app  # noqa: E402
from utils.ffmpeg_resolver import get_ffmpeg_path  # noqa: E402

ENDPOINT = "/api/slide-video/import-scene-package"


def _gen_video(path, duration=1.0, width=640, height=360):
    ffmpeg = get_ffmpeg_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cmd = [
        ffmpeg, "-y", "-f", "lavfi", "-i",
        f"testsrc=duration={duration}:size={width}x{height}:rate=30:decimals=2",
        "-pix_fmt", "yuv420p", "-c:v", "libx264", "-t", str(duration), path,
    ]
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg fixture failed: {proc.stderr.decode()}")
    return path


def _read_bytes(path):
    with open(path, "rb") as fh:
        return fh.read()


def _manifest(scenes, **extra):
    data = {"format": "AnimatedScenePackage", "version": 1,
            "scenes": scenes}
    data.update(extra)
    return json.dumps(data).encode("utf-8")


class EndpointTestBase(unittest.TestCase):
    """Isola UPLOADS_DIR/TEMP_DIR do endpoint em tmp dirs por teste."""

    @classmethod
    def setUpClass(cls):
        cls.client = app.test_client()
        app.testing = True
        cls.fixtures = tempfile.mkdtemp(prefix="asp9e-fx-")
        cls.vid_a = _gen_video(os.path.join(cls.fixtures, "a.mp4"))
        cls.vid_b = _gen_video(os.path.join(cls.fixtures, "b.mp4"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.fixtures, ignore_errors=True)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="asp9e-")
        self.uploads = os.path.join(self.tmp, "uploads")
        self.temp = os.path.join(self.tmp, "temp")
        os.makedirs(self.uploads)
        os.makedirs(self.temp)
        self._p1 = mock.patch.object(app_desktop, "UPLOADS_DIR",
                                     self.uploads)
        self._p2 = mock.patch.object(app_desktop, "TEMP_DIR", self.temp)
        self._p1.start()
        self._p2.start()

    def tearDown(self):
        self._p1.stop()
        self._p2.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _post(self, scenes_manifest=None, files=None, extra_fields=None,
              manifest_bytes=None, count=None):
        """Monta o multipart. files = [(path_local, rel)] onde rel é o
        path POSIX completo do package (ex.: 'scenes/a.mp4')."""
        if scenes_manifest is None and manifest_bytes is None:
            manifest_bytes = _manifest(
                [{"id": f"scene-{i + 1:03d}", "video": rel}
                 for i, (_, rel) in enumerate(files or [])])
        data = {}
        if manifest_bytes is not None:
            data["manifest"] = (io.BytesIO(manifest_bytes), "manifest.json")
        if count is None:
            count = str(len(files or []))
        if count is not False:
            data["video_count"] = count
        for i, (local, rel) in enumerate(files or []):
            with open(local, "rb") as fh:
                payload = fh.read()
            data[f"video_{i}"] = (io.BytesIO(payload), rel)
            data[f"video_path_{i}"] = rel
        if extra_fields:
            data.update(extra_fields)
        return self.client.post(ENDPOINT, content_type="multipart/form-data",
                                data=data)

    def _import_dirs(self):
        root = os.path.join(self.uploads, "scene_packages")
        if not os.path.isdir(root):
            return []
        return os.listdir(root)

    def _staging_leftovers(self):
        root = os.path.join(self.temp, "scene_package_uploads")
        if not os.path.isdir(root):
            return []
        return os.listdir(root)


class TestValidPackage(EndpointTestBase):
    def test_two_scene_package(self):
        before = self._import_dirs()
        resp = self._post(files=[(self.vid_a, "scenes/a.mp4"), (self.vid_b, "scenes/b.mp4")])
        self.assertEqual(resp.status_code, 200, resp.get_json())
        payload = resp.get_json()
        self.assertEqual(payload["format"], "AnimatedScenePackage")
        self.assertEqual(payload["version"], 1)
        self.assertEqual(payload["scene_count"], 2)
        ids = [s["id"] for s in payload["scenes"]]
        # IDs novos do ASM — nunca os ids do package
        for s in payload["scenes"]:
            self.assertEqual(len(s["id"]), 32)
            self.assertNotIn(s["id"], ("scene-001", "scene-002"))
            self.assertTrue(os.path.isfile(s["path"]))
            self.assertTrue(s["path"].startswith(
                os.path.join(self.uploads, "scene_packages")))
            self.assertGreater(s["duration_sec"], 0)
        self.assertEqual([s["order"] for s in payload["scenes"]], [1, 2])
        self.assertEqual(len(ids), len(set(ids)))
        after = self._import_dirs()
        self.assertEqual(len(after) - len(before), 1)
        self.assertEqual(self._staging_leftovers(), [])

    def test_producer_returned_and_neutral(self):
        for producer in ("mira-animator", "other-renderer"):
            resp = self._post(files=[(self.vid_a, "scenes/a.mp4")],
                              manifest_bytes=_manifest(
                                  [{"id": "x", "video": "scenes/a.mp4"}],
                                  producer=producer))
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.get_json()["producer"], producer)
            # nada de producer dentro da cena
            self.assertNotIn("producer", resp.get_json()["scenes"][0])
            self.assertNotIn("source_id", resp.get_json()["scenes"][0])

    def test_hostile_producer_title_inert(self):
        # Schema aceita esses chars; transporte os devolve como dados.
        # A UI aplica producer via setStatus/textContent — nunca innerHTML
        # (coberto em TestUiStructure).
        hostile = "<img src=x onerror=alert(1)>"
        resp = self._post(
            files=[(self.vid_a, "scenes/a.mp4")],
            manifest_bytes=_manifest(
                [{"id": "a", "video": "scenes/a.mp4",
                  "title": "<script>alert(1)</script>"}],
                producer=hostile))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["producer"], hostile)
        self.assertNotIn("title", resp.get_json()["scenes"][0])

    def test_manifest_order_preserved(self):
        resp = self._post(
            files=[(self.vid_a, "scenes/a.mp4"), (self.vid_b, "scenes/b.mp4")],
            manifest_bytes=_manifest([
                {"id": "z", "video": "scenes/b.mp4"},
                {"id": "y", "video": "scenes/a.mp4"},
            ]))
        payload = resp.get_json()
        self.assertEqual([s["original_name"] for s in payload["scenes"]],
                         ["b.mp4", "a.mp4"])


class TestTransportTraversal(EndpointTestBase):
    def test_traversal_paths_rejected_400(self):
        bad = ["../evil.mp4", "scenes/../../evil.mp4", "C:/evil.mp4",
               "C:\\evil.mp4", "/file.mp4", "\\\\server\\share\\x.mp4",
               "file://x.mp4", "scenes/a\\evil.mp4", "scenes/a.mkv",
               "assets/a.mp4", "a.mp4"]
        for rel in bad:
            with self.subTest(rel=rel):
                resp = self._post(
                    files=[(self.vid_a, rel)],
                    manifest_bytes=_manifest(
                        [{"id": "a", "video": rel}]))
                self.assertEqual(resp.status_code, 400)
        self.assertEqual(self._import_dirs(), [])
        self.assertEqual(self._staging_leftovers(), [])

    def test_malicious_multipart_filename_ignored(self):
        # filename multipart hostil; video_path decide o destino
        data = {
            "manifest": (io.BytesIO(_manifest(
                [{"id": "a", "video": "scenes/good.mp4"}])), "manifest.json"),
            "video_count": "1",
            "video_0": (io.BytesIO(_read_bytes(self.vid_a)),
                        "../../outside.mp4"),
            "video_path_0": "scenes/good.mp4",
        }
        resp = self.client.post(ENDPOINT, content_type="multipart/form-data",
                                data=data)
        self.assertEqual(resp.status_code, 200)
        path = resp.get_json()["scenes"][0]["path"]
        self.assertTrue(path.startswith(
            os.path.join(self.uploads, "scene_packages")))
        self.assertFalse(os.path.exists(
            os.path.join(self.tmp, "outside.mp4")))

    def test_duplicate_transport_path(self):
        for pair in [("scenes/a.mp4", "scenes/a.mp4"),
                     ("scenes/A.mp4", "scenes/a.mp4")]:
            with self.subTest(pair=pair):
                resp = self._post(
                    files=[(self.vid_a, pair[0]), (self.vid_b, pair[1])],
                    manifest_bytes=_manifest([
                        {"id": "a", "video": pair[0]},
                        {"id": "b", "video": pair[1]},
                    ]))
                self.assertEqual(resp.status_code, 400)


class TestCountAndFields(EndpointTestBase):
    def test_count_invalid(self):
        for count in (False, "0", "51", "foo", "1.5", "-1"):
            with self.subTest(count=count):
                resp = self._post(files=[(self.vid_a, "scenes/a.mp4")],
                                  count=count)
                self.assertEqual(resp.status_code, 400)

    def test_count_non_ascii_digits_400(self):
        # isdigit() aceita dígitos unicode exóticos mas int() quebraria —
        # o endpoint valida ASCII estrito e devolve 400 sem side effects.
        import slide_import.scene_package as scene_package
        for count in ("²", "١", "１２", "NaN", "1.0", " 1", "1 "):
            with self.subTest(count=count):
                with mock.patch.object(
                        scene_package, "import_scene_package") as imp:
                    resp = self._post(
                        files=[(self.vid_a, "scenes/a.mp4")], count=count)
                self.assertEqual(resp.status_code, 400)
                self.assertIn("video_count", resp.get_json()["error"])
                imp.assert_not_called()
        self.assertEqual(self._staging_leftovers(), [])
        self.assertEqual(self._import_dirs(), [])

    def test_count_valid_ascii_parses(self):
        # "1" com 1 arquivo importa; "10"/"50" passam no parser e falham
        # depois por campo ausente — prova que o decimal ASCII parseou.
        resp = self._post(files=[(self.vid_a, "scenes/a.mp4")], count="1")
        self.assertEqual(resp.status_code, 200)
        for count in ("10", "50"):
            with self.subTest(count=count):
                resp = self._post(files=[(self.vid_a, "scenes/a.mp4")],
                                  count=count)
                self.assertEqual(resp.status_code, 400)
                self.assertIn("ausentes", resp.get_json()["error"])

    def test_count_mismatch_missing_video(self):
        resp = self._post(files=[(self.vid_a, "scenes/a.mp4")], count="2")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(self._import_dirs(), [])

    def test_missing_path_field(self):
        data = {
            "manifest": (io.BytesIO(_manifest(
                [{"id": "a", "video": "scenes/a.mp4"}])), "manifest.json"),
            "video_count": "1",
            "video_0": (io.BytesIO(_read_bytes(self.vid_a)), "a.mp4"),
            # video_path_0 ausente
        }
        resp = self.client.post(ENDPOINT, content_type="multipart/form-data",
                                data=data)
        self.assertEqual(resp.status_code, 400)

    def test_missing_manifest(self):
        data = {"video_count": "0"}
        resp = self.client.post(ENDPOINT, content_type="multipart/form-data",
                                data=data)
        self.assertEqual(resp.status_code, 400)


class TestStreamingLimits(EndpointTestBase):
    """9D3: limite total é enforcement DENTRO do loop de chunks — sem
    overflow transitório mesmo sem Content-Length confiável."""

    def test_total_limit_inside_chunk_loop(self):
        # helper isolado: chunk de 64B, restante=100, dados=200.
        # Escreve 64; no 2º chunk (128>100) aborta ANTES de escrever.
        class FakeStorage:
            def __init__(self, data):
                self.stream = io.BytesIO(data)

        dest = os.path.join(self.tmp, "out.mp4")
        with mock.patch.object(app_desktop, "_SCENE_PACKAGE_CHUNK", 64):
            with self.assertRaises(app_desktop._ScenePackageUploadTooLarge):
                app_desktop._copy_upload_bounded(
                    FakeStorage(b"x" * 200), dest,
                    per_file_limit=1000, total_remaining=100)
        # prova: disco nunca recebeu mais que o restante
        self.assertEqual(os.path.getsize(dest), 64)

    def test_total_limit_no_transient_overflow(self):
        # per-file OK; total = tamanho(a) + 50 → 2º arquivo aborta no
        # meio do stream, não depois de gravado inteiro.
        import slide_import.scene_package as scene_package
        size_a = os.path.getsize(self.vid_a)
        with mock.patch.object(
                app_desktop, "MAX_SCENE_PACKAGE_TOTAL_VIDEO_BYTES",
                size_a + 50):
            with mock.patch.object(
                    scene_package, "import_scene_package") as imp:
                resp = self._post(
                    files=[(self.vid_a, "scenes/a.mp4"),
                           (self.vid_b, "scenes/b.mp4")])
        self.assertEqual(resp.status_code, 413)
        imp.assert_not_called()
        self.assertEqual(self._staging_leftovers(), [])
        self.assertEqual(self._import_dirs(), [])

    def test_limits_independent_of_content_length(self):
        # O Content-Length real deste request (~KiB) está abaixo do
        # threshold de fast-reject — o 413 vem exclusivamente dos
        # contadores de streaming, provando que CL não é a autoridade.
        with mock.patch.object(
                app_desktop, "MAX_SCENE_PACKAGE_VIDEO_BYTES", 100):
            resp = self._post(files=[(self.vid_a, "scenes/a.mp4")])
        self.assertEqual(resp.status_code, 413)
        self.assertIn("limite", resp.get_json()["error"])
        self.assertEqual(self._staging_leftovers(), [])


class TestErrorSanitization(EndpointTestBase):
    """9D3: respostas de erro nunca expõem paths absolutos locais."""

    def test_media_error_sanitized(self):
        from slide_import.scene_package import (
            ScenePackageMediaError)
        import slide_import.scene_package as scene_package
        secret = os.path.join(self.tmp, "uploads", "x",
                              "secret.mp4")
        with mock.patch.object(
                scene_package, "import_scene_package",
                side_effect=ScenePackageMediaError(
                    f"probe falhou: {secret}")):
            resp = self._post(files=[(self.vid_a, "scenes/a.mp4")])
        self.assertEqual(resp.status_code, 400)
        body = resp.get_data(as_text=True)
        for leak in (self.tmp, "secret.mp4", "AppData",
                     "scene_package_uploads"):
            self.assertNotIn(leak, body)
        self.assertEqual(self._staging_leftovers(), [])

    def test_declarative_error_preserved(self):
        # Erro declarativo do manifest (rel enviado pelo cliente) segue
        # legível — sanitização só remove paths absolutos locais.
        resp = self._post(
            files=[(self.vid_a, "scenes/a.mp4")],
            manifest_bytes=_manifest(
                [{"id": "a", "video": "scenes/../evil.mp4"}]))
        self.assertEqual(resp.status_code, 400)
        err = resp.get_json()["error"]
        self.assertIn("scenes/../evil.mp4", err)


class TestLimits(EndpointTestBase):
    def test_manifest_oversize_413(self):
        big = b" " * (1024 * 1024 + 1)
        resp = self._post(files=[(self.vid_a, "scenes/a.mp4")],
                          manifest_bytes=big)
        self.assertEqual(resp.status_code, 413)
        self.assertEqual(self._staging_leftovers(), [])

    def test_per_video_limit_413(self):
        with mock.patch.object(app_desktop, "MAX_SCENE_PACKAGE_VIDEO_BYTES",
                               100):
            resp = self._post(files=[(self.vid_a, "scenes/a.mp4")])
        self.assertEqual(resp.status_code, 413)
        self.assertEqual(self._staging_leftovers(), [])
        self.assertEqual(self._import_dirs(), [])

    def test_total_limit_413(self):
        with mock.patch.object(
                app_desktop, "MAX_SCENE_PACKAGE_TOTAL_VIDEO_BYTES", 100):
            resp = self._post(
                files=[(self.vid_a, "scenes/a.mp4"), (self.vid_b, "scenes/b.mp4")])
        self.assertEqual(resp.status_code, 413)
        self.assertEqual(self._staging_leftovers(), [])
        self.assertEqual(self._import_dirs(), [])

    def test_zero_byte_video_400(self):
        empty = os.path.join(self.tmp, "empty.mp4")
        open(empty, "wb").close()
        resp = self._post(files=[(empty, "a.mp4")])
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(self._staging_leftovers(), [])


class TestCoreValidationPassesThrough(EndpointTestBase):
    def test_corrupt_mp4_400(self):
        bad = os.path.join(self.tmp, "bad.mp4")
        with open(bad, "wb") as f:
            f.write(b"not mp4" * 100)
        resp = self._post(files=[(bad, "a.mp4")])
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(self._import_dirs(), [])
        self.assertEqual(self._staging_leftovers(), [])

    def test_manifest_video_mismatch_400(self):
        # manifest pede a.mp4; cliente mandou b.mp4
        resp = self._post(
            files=[(self.vid_a, "b.mp4")],
            manifest_bytes=_manifest([{"id": "a", "video": "scenes/a.mp4"}]))
        self.assertEqual(resp.status_code, 400)

    def test_unknown_manifest_key_400(self):
        resp = self._post(
            files=[(self.vid_a, "scenes/a.mp4")],
            manifest_bytes=_manifest(
                [{"id": "a", "video": "scenes/a.mp4"}],
                html="index.html"))
        self.assertEqual(resp.status_code, 400)

    def test_future_version_400(self):
        resp = self._post(
            files=[(self.vid_a, "scenes/a.mp4")],
            manifest_bytes=_manifest(
                [{"id": "a", "video": "scenes/a.mp4"}], version=3))
        self.assertEqual(resp.status_code, 400)
        self.assertIn("futura", resp.get_json()["error"])

    def test_extra_fields_ignored(self):
        resp = self._post(
            files=[(self.vid_a, "scenes/a.mp4")],
            extra_fields={
                "evil": (io.BytesIO(b"<script>x</script>"), "evil.js"),
                "html": "<html></html>",
            })
        self.assertEqual(resp.status_code, 200)
        # nada extra materializado no destino
        imp = os.path.join(self.uploads, "scene_packages",
                           self._import_dirs()[-1])
        self.assertTrue(all(f.endswith(".mp4") for f in os.listdir(imp)))

    def test_zip_rejected(self):
        data = {
            "manifest": (io.BytesIO(b"PK\x03\x04fake"), "pkg.zip"),
            "video_count": "0",
        }
        resp = self.client.post(ENDPOINT, content_type="multipart/form-data",
                                data=data)
        self.assertEqual(resp.status_code, 400)


class TestUiStructure(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tpl = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "templates",
            "videos_de_slides.html")
        with open(tpl, encoding="utf-8") as f:
            cls.html = f.read()

    def test_directory_picker_present(self):
        self.assertIn('id="scenePackageInput"', self.html)
        self.assertIn("webkitdirectory", self.html)
        self.assertIn('id="importPackageBtn"', self.html)
        self.assertIn("Importar pacote de cenas", self.html)

    def test_endpoint_url_and_handler(self):
        self.assertIn("/api/slide-video/import-scene-package", self.html)
        self.assertIn("doPackageImport", self.html)
        self.assertIn("webkitRelativePath", self.html)
        self.assertIn("video_path_", self.html)

    def test_scene_lifecycle_hooks(self):
        self.assertIn("enforceLastSceneTransition", self.html)
        self.assertIn("markDirty", self.html)
        self.assertIn("guardDirty", self.html)

    def test_singleflight_lock_before_await(self):
        # 9D3: packageImporting é travado ANTES de qualquer await —
        # duas chamadas concorrentes não passam do guard.
        start = self.html.index("async function doPackageImport")
        end = self.html.index("function renderScenes")
        block = self.html[start:end]
        self.assertLess(block.index("packageImporting = true"),
                        block.index("await manifest.text()"))
        self.assertIn("input.disabled = true", block)
        self.assertIn("input.disabled = false", block)
        # guard de tamanho do manifest no client (UX; backend é autoridade)
        self.assertIn("PKG_MAX_MANIFEST_BYTES", block)
        self.assertIn("manifest.size", block)

    def test_no_innerhtml_with_package_data(self):
        # producer/title nunca interpolados via innerHTML; status usa
        # textContent (setStatus)
        import re
        pkg_start = self.html.index("Fase 9C")
        pkg_end = self.html.index("function renderScenes")
        pkg_block = self.html[pkg_start:pkg_end]
        self.assertIn("setStatus", pkg_block)
        self.assertNotRegex(
            pkg_block, re.compile(r"innerHTML\s*=.*(producer|title|scenes)"))


if __name__ == "__main__":
    unittest.main()
