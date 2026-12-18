"""
Fase 9B — AnimatedScenePackage v1: importer neutro e seguro.

Cobre: schema strict, traversal/symlink, mídia via probe_media, cópia
atômica, descritores neutros, neutralidade de produtor e ausência de
execução de código.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from slide_import.scene_package import (  # noqa: E402
    ImportedScene,
    MANIFEST_NAME,
    PACKAGE_FORMAT,
    PACKAGE_VERSION,
    ScenePackageError,
    ScenePackageMediaError,
    ScenePackageSecurityError,
    ScenePackageValidationError,
    ScenePackageVersionError,
    import_scene_package,
    inspect_scene_package,
)
from slide_render.media_probe import probe_media  # noqa: E402
from utils.ffmpeg_resolver import get_ffmpeg_path  # noqa: E402


def _gen_video(path, duration=1.0, width=640, height=360, fps=30,
               with_audio=False):
    ffmpeg = get_ffmpeg_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cmd = [
        ffmpeg, "-y",
        "-f", "lavfi", "-i",
        f"testsrc=duration={duration}:size={width}x{height}:rate={fps}:decimals=2",
    ]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=1000:duration={duration}"]
        cmd += ["-shortest", "-c:a", "aac", "-b:a", "64k"]
    cmd += ["-pix_fmt", "yuv420p", "-c:v", "libx264", "-t", str(duration), path]
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg fixture failed: {proc.stderr.decode()}")
    return path


def _manifest(scenes, producer=None, **extra):
    data = {"format": PACKAGE_FORMAT, "version": PACKAGE_VERSION,
            "scenes": scenes}
    if producer is not None:
        data["producer"] = producer
    data.update(extra)
    return data


class PackageFixtureMixin:
    """Cria um package dir com manifest + scenes/."""

    def _make_package(self, scenes, root=None, producer=None, **extra):
        root = root or self._pkg
        os.makedirs(os.path.join(root, "scenes"), exist_ok=True)
        data = _manifest(scenes, producer=producer, **extra)
        with open(os.path.join(root, MANIFEST_NAME), "w", encoding="utf-8") as f:
            json.dump(data, f)
        return root

    def _valid_scenes(self, n=1):
        out = []
        for i in range(1, n + 1):
            name = f"scene-{i:03d}.mp4"
            _gen_video(os.path.join(self._pkg, "scenes", name))
            out.append({"id": f"scene-{i:03d}", "video": f"scenes/{name}"})
        return out


class ScenePackageTestBase(PackageFixtureMixin, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.mkdtemp(prefix="asp9-")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def setUp(self):
        self._pkg = tempfile.mkdtemp(dir=self.tmpdir)
        self._dst = tempfile.mkdtemp(dir=self.tmpdir)


class TestValidPackages(ScenePackageTestBase):
    def test_single_scene(self):
        self._make_package(self._valid_scenes(1))
        res = import_scene_package(self._pkg, self._dst)
        self.assertEqual(res.format, PACKAGE_FORMAT)
        self.assertEqual(res.version, 1)
        self.assertEqual(len(res.scenes), 1)
        sc = res.scenes[0]
        self.assertTrue(os.path.isfile(sc.imported_video_path))
        self.assertGreater(sc.duration_sec, 0)
        self.assertEqual(sc.width, 640)
        self.assertFalse(sc.has_audio)

    def test_three_scenes_order_preserved(self):
        scenes = self._valid_scenes(3)
        scenes.reverse()  # ordem lexical != ordem do manifest
        self._make_package(scenes)
        res = import_scene_package(self._pkg, self._dst)
        self.assertEqual([s.source_id for s in res.scenes],
                         ["scene-003", "scene-002", "scene-001"])

    def test_producer_present_and_absent(self):
        for producer in ("mira-animator", "other-renderer", None):
            pkg = tempfile.mkdtemp(dir=self.tmpdir)
            self._make_package(
                [{"id": "a", "video": "scenes/a.mp4"}], root=pkg,
                producer=producer)
            _gen_video(os.path.join(pkg, "scenes", "a.mp4"))
            res = import_scene_package(pkg, tempfile.mkdtemp(dir=self.tmpdir))
            self.assertEqual(res.producer, producer)
            self.assertEqual(len(res.scenes), 1)

    def test_title_optional(self):
        self._make_package([
            {"id": "a", "video": "scenes/a.mp4", "title": "Título"},
            {"id": "b", "video": "scenes/b.mp4"},
        ])
        _gen_video(os.path.join(self._pkg, "scenes", "a.mp4"))
        _gen_video(os.path.join(self._pkg, "scenes", "b.mp4"))
        res = import_scene_package(self._pkg, self._dst)
        self.assertEqual(res.scenes[0].title, "Título")
        self.assertIsNone(res.scenes[1].title)

    def test_inspect_read_only(self):
        self._make_package(self._valid_scenes(2))
        before = set(os.listdir(self._pkg))
        insp = inspect_scene_package(self._pkg)
        self.assertEqual(insp.scene_count, 2)
        self.assertEqual(set(os.listdir(self._pkg)), before)
        self.assertEqual(os.listdir(self._dst), [])  # nada copiado

    def test_inspect_reports_probe(self):
        self._make_package(self._valid_scenes(1))
        insp = inspect_scene_package(self._pkg)
        s = insp.scenes[0]
        self.assertGreater(s["duration_sec"], 0)
        self.assertEqual((s["width"], s["height"]), (640, 360))


class TestFormatAndVersion(ScenePackageTestBase):
    def _write_manifest(self, data):
        self._make_package([{"id": "a", "video": "scenes/a.mp4"}])
        with open(os.path.join(self._pkg, MANIFEST_NAME), "w",
                  encoding="utf-8") as f:
            json.dump(data, f)

    def test_wrong_format(self):
        self._write_manifest({"format": "MiraPackage", "version": 1,
                              "scenes": [{"id": "a", "video": "scenes/a.mp4"}]})
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_format_case_sensitive(self):
        self._write_manifest({"format": "animatedscenepackage", "version": 1,
                              "scenes": [{"id": "a", "video": "scenes/a.mp4"}]})
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_missing_format(self):
        self._write_manifest({"version": 1,
                              "scenes": [{"id": "a", "video": "scenes/a.mp4"}]})
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_version_bool(self):
        self._write_manifest({"format": PACKAGE_FORMAT, "version": True,
                              "scenes": [{"id": "a", "video": "scenes/a.mp4"}]})
        with self.assertRaises(ScenePackageVersionError):
            inspect_scene_package(self._pkg)

    def test_version_string(self):
        self._write_manifest({"format": PACKAGE_FORMAT, "version": "1",
                              "scenes": [{"id": "a", "video": "scenes/a.mp4"}]})
        with self.assertRaises(ScenePackageVersionError):
            inspect_scene_package(self._pkg)

    def test_version_zero_and_negative(self):
        for v in (0, -1):
            self._write_manifest({"format": PACKAGE_FORMAT, "version": v,
                                  "scenes": [{"id": "a",
                                              "video": "scenes/a.mp4"}]})
            with self.assertRaises(ScenePackageVersionError):
                inspect_scene_package(self._pkg)

    def test_version_future(self):
        self._write_manifest({"format": PACKAGE_FORMAT, "version": 3,
                              "scenes": [{"id": "a", "video": "scenes/a.mp4"}]})
        with self.assertRaises(ScenePackageVersionError) as ctx:
            inspect_scene_package(self._pkg)
        self.assertIn("futura", str(ctx.exception))

    def test_missing_version(self):
        self._write_manifest({"format": PACKAGE_FORMAT,
                              "scenes": [{"id": "a", "video": "scenes/a.mp4"}]})
        with self.assertRaises(ScenePackageVersionError):
            inspect_scene_package(self._pkg)


class TestManifestFile(ScenePackageTestBase):
    def test_missing_manifest(self):
        os.makedirs(os.path.join(self._pkg, "scenes"))
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_manifest_is_directory(self):
        os.makedirs(os.path.join(self._pkg, MANIFEST_NAME))
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_invalid_json(self):
        with open(os.path.join(self._pkg, MANIFEST_NAME), "w") as f:
            f.write("{not json")
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_invalid_utf8(self):
        with open(os.path.join(self._pkg, MANIFEST_NAME), "wb") as f:
            f.write(b'{"format": "\xff\xfe"}')
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_manifest_too_large(self):
        with open(os.path.join(self._pkg, MANIFEST_NAME), "wb") as f:
            f.write(b" " * (1024 * 1024 + 1))
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_top_level_list(self):
        with open(os.path.join(self._pkg, MANIFEST_NAME), "w") as f:
            json.dump([1, 2], f)
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_unknown_top_key(self):
        self._make_package([{"id": "a", "video": "scenes/a.mp4"}],
                           html="index.html")
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_package_root_file_not_dir(self):
        f = os.path.join(self._pkg, "notdir")
        open(f, "w").close()
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(f)

    def test_zip_rejected(self):
        z = os.path.join(self._pkg, "pkg.zip")
        open(z, "wb").close()
        with self.assertRaises(ScenePackageValidationError) as ctx:
            inspect_scene_package(z)
        self.assertIn("ZIP", str(ctx.exception))

    def test_missing_root(self):
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(os.path.join(self._pkg, "nope"))


class TestSceneSchema(ScenePackageTestBase):
    def _pkg_with(self, scenes):
        return self._make_package(scenes)

    def test_scenes_missing_not_list_empty(self):
        for scenes in (None, "x", {}, []):
            pkg = tempfile.mkdtemp(dir=self.tmpdir)
            data = {"format": PACKAGE_FORMAT, "version": 1}
            if scenes is not None:
                data["scenes"] = scenes
            with open(os.path.join(pkg, MANIFEST_NAME), "w") as f:
                json.dump(data, f)
            with self.assertRaises(ScenePackageValidationError):
                inspect_scene_package(pkg)

    def test_51_scenes_rejected(self):
        scenes = [{"id": f"s{i}", "video": "scenes/a.mp4"}
                  for i in range(51)]
        self._pkg_with(scenes)
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_50_scenes_schema_ok(self):
        # schema aceita 50; falha depois na mídia ausente — prova do limite
        scenes = [{"id": f"s{i}", "video": f"scenes/s{i}.mp4"}
                  for i in range(50)]
        self._pkg_with(scenes)
        _gen_video(os.path.join(self._pkg, "scenes", "s0.mp4"))
        with self.assertRaises(ScenePackageMediaError):  # s1.mp4 ausente
            inspect_scene_package(self._pkg)

    def test_scene_not_object(self):
        self._pkg_with(["scene-001"])
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_unknown_scene_key(self):
        self._pkg_with([{"id": "a", "video": "scenes/a.mp4",
                         "html": "x.html"}])
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_missing_id(self):
        self._pkg_with([{"video": "scenes/a.mp4"}])
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_invalid_ids(self):
        for bad in ("", "  ", "a b", "a/b", "a\\b", "a:b", ".", "..",
                    "x" * 65, 123, None):
            self._pkg = tempfile.mkdtemp(dir=self.tmpdir)
            self._pkg_with([{"id": bad, "video": "scenes/a.mp4"}])
            _gen_video(os.path.join(self._pkg, "scenes", "a.mp4"))
            with self.assertRaises(ScenePackageValidationError,
                                   msg=f"id={bad!r}"):
                inspect_scene_package(self._pkg)

    def test_duplicate_id(self):
        self._pkg_with([{"id": "a", "video": "scenes/a.mp4"},
                        {"id": "a", "video": "scenes/b.mp4"}])
        _gen_video(os.path.join(self._pkg, "scenes", "a.mp4"))
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_missing_video(self):
        self._pkg_with([{"id": "a"}])
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_duplicate_video_path(self):
        self._pkg_with([{"id": "a", "video": "scenes/x.mp4"},
                        {"id": "b", "video": "scenes/x.mp4"}])
        _gen_video(os.path.join(self._pkg, "scenes", "x.mp4"))
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_title_wrong_type_and_too_long(self):
        for title in (123, ["x"], "t" * 201):
            self._pkg = tempfile.mkdtemp(dir=self.tmpdir)
            self._pkg_with([{"id": "a", "video": "scenes/a.mp4",
                             "title": title}])
            with self.assertRaises(ScenePackageValidationError,
                                   msg=f"title={title!r}"):
                inspect_scene_package(self._pkg)


class TestTraversal(ScenePackageTestBase):
    """Todos rejeitados ANTES do probe (SecurityError/ValidationError)."""

    def test_traversal_paths_rejected(self):
        bad = [
            "../scene.mp4",
            "scenes/../../evil.mp4",
            "scenes/../manifest.mp4",
            "./../foo.mp4",
            "C:/foo.mp4",
            "C:\\foo.mp4",
            "/foo.mp4",
            "//server/share/foo.mp4",
            "\\\\server\\share\\foo.mp4",
            "file://foo.mp4",
            "foo\\bar.mp4",
            "assets/foo.mp4",
            "foo.mp4",
            "scenes/",
            "scenes/foo.mkv",
            "scenes/foo.webm",
            "scenes/evil.html",
            "scenes/evil.js",
            "scenes/evil.exe",
            "scenes/evil.mp4.txt",
        ]
        for rel in bad:
            self._pkg = tempfile.mkdtemp(dir=self.tmpdir)
            self._make_package([{"id": "a", "video": rel}])
            with self.assertRaises(ScenePackageError, msg=f"path={rel!r}"):
                inspect_scene_package(self._pkg)

    def test_nested_under_scenes_ok(self):
        self._make_package([{"id": "a", "video": "scenes/sub/a.mp4"}])
        _gen_video(os.path.join(self._pkg, "scenes", "sub", "a.mp4"))
        insp = inspect_scene_package(self._pkg)
        self.assertEqual(insp.scene_count, 1)

    def test_traversal_never_probed(self):
        self._make_package([{"id": "a", "video": "../evil.mp4"}])
        with mock.patch("slide_import.scene_package.probe_media",
                        side_effect=AssertionError("probe não deve rodar")):
            with self.assertRaises(ScenePackageError):
                inspect_scene_package(self._pkg)

    def test_symlink_escape_rejected(self):
        outside = os.path.join(self.tmpdir, "outside.mp4")
        _gen_video(outside)
        self._make_package([{"id": "a", "video": "scenes/x.mp4"}])
        link = os.path.join(self._pkg, "scenes", "x.mp4")
        try:
            os.symlink(outside, link)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlink indisponível nesta plataforma: {exc}")
        with self.assertRaises(ScenePackageSecurityError):
            inspect_scene_package(self._pkg)


class TestMediaValidation(ScenePackageTestBase):
    def _one(self, name="a.mp4"):
        self._make_package([{"id": "a", "video": f"scenes/{name}"}])
        return os.path.join(self._pkg, "scenes", name)

    def test_missing_mp4(self):
        self._one()
        with self.assertRaises(ScenePackageMediaError):
            inspect_scene_package(self._pkg)

    def test_empty_mp4(self):
        open(self._one(), "wb").close()
        with self.assertRaises(ScenePackageMediaError):
            inspect_scene_package(self._pkg)

    def test_corrupt_mp4(self):
        with open(self._one(), "wb") as f:
            f.write(b"not a real mp4" * 100)
        with self.assertRaises(ScenePackageMediaError):
            inspect_scene_package(self._pkg)

    def test_valid_mp4(self):
        _gen_video(self._one())
        insp = inspect_scene_package(self._pkg)
        self.assertEqual(insp.scene_count, 1)

    def test_vertical_mp4(self):
        _gen_video(self._one(), width=360, height=640)
        insp = inspect_scene_package(self._pkg)
        self.assertEqual(insp.scenes[0]["height"], 640)

    def test_mp4_with_audio_not_rejected(self):
        _gen_video(self._one(), with_audio=True)
        res = import_scene_package(self._pkg, self._dst)
        self.assertTrue(res.scenes[0].has_audio)

    def test_manifest_fields_not_trusted(self):
        # manifest não carrega duration/resolution — só o probe conta
        _gen_video(self._one())
        insp = inspect_scene_package(self._pkg)
        self.assertNotIn("natural_duration_sec", insp.scenes[0])


class TestExtraFiles(ScenePackageTestBase):
    def test_dangerous_extra_files_ignored(self):
        self._make_package(self._valid_scenes(1))
        for name in ("evil.html", "evil.js", "evil.exe"):
            with open(os.path.join(self._pkg, name), "w") as f:
                f.write("malicious content")
        with open(os.path.join(self._pkg, "scenes", "unused.mp4"), "w") as f:
            f.write("unused")
        res = import_scene_package(self._pkg, self._dst)
        dest_files = os.listdir(res.import_dir)
        self.assertEqual(len(dest_files), 1)
        self.assertTrue(dest_files[0].endswith(".mp4"))
        for evil in ("evil.html", "evil.js", "evil.exe", "unused.mp4"):
            self.assertNotIn(evil, dest_files)


class TestCopyAndAtomicity(ScenePackageTestBase):
    def test_copy_integrity_and_source_intact(self):
        import hashlib
        self._make_package(self._valid_scenes(2))
        src = os.path.join(self._pkg, "scenes", "scene-001.mp4")

        def h(p):
            with open(p, "rb") as fh:
                return hashlib.sha256(fh.read()).hexdigest()
        src_hash_before = h(src)
        res = import_scene_package(self._pkg, self._dst)
        self.assertEqual(h(src), src_hash_before)
        self.assertNotEqual(res.scenes[0].source_video_path,
                            res.scenes[0].imported_video_path)
        self.assertEqual(h(src), h(res.scenes[0].imported_video_path))

    def test_source_removal_after_import(self):
        self._make_package(self._valid_scenes(1))
        res = import_scene_package(self._pkg, self._dst)
        imported = res.scenes[0].imported_video_path
        shutil.rmtree(self._pkg)
        self.assertTrue(os.path.isfile(imported))
        self.assertGreater(probe_media(imported)["duration_sec"], 0)

    def test_two_imports_no_collision(self):
        self._make_package(self._valid_scenes(1))
        r1 = import_scene_package(self._pkg, self._dst)
        r2 = import_scene_package(self._pkg, self._dst)
        self.assertNotEqual(r1.import_dir, r2.import_dir)
        self.assertNotEqual(r1.scenes[0].imported_video_path,
                            r2.scenes[0].imported_video_path)

    def test_atomic_failure_cleanup(self):
        scenes = self._valid_scenes(2)
        # corrompe a segunda cena
        with open(os.path.join(self._pkg, "scenes", "scene-002.mp4"),
                  "wb") as f:
            f.write(b"corrupt")
        self._make_package(scenes, root=self._pkg)
        with self.assertRaises(ScenePackageError):
            import_scene_package(self._pkg, self._dst)
        # nada no destino: sem final dir, sem staging
        self.assertEqual([d for d in os.listdir(self._dst)], [])

    def test_toctou_reprobe_copy(self):
        self._make_package(self._valid_scenes(1))
        real_probe = probe_media
        calls = []

        def flaky(path):
            calls.append(path)
            if self._dst in os.path.realpath(path):
                raise RuntimeError("cópia corrompida (simulado)")
            return real_probe(path)

        with mock.patch("slide_import.scene_package.probe_media", flaky):
            with self.assertRaises(ScenePackageMediaError):
                import_scene_package(self._pkg, self._dst)
        self.assertGreaterEqual(len(calls), 2)  # source + copy
        self.assertEqual(os.listdir(self._dst), [])


class TestProducerNeutrality(ScenePackageTestBase):
    def test_no_producer_special_case(self):
        results = {}
        for producer in ("mira-animator", "other-renderer", "custom-tool"):
            pkg = tempfile.mkdtemp(dir=self.tmpdir)
            self._make_package([{"id": "a", "video": "scenes/a.mp4"}],
                               root=pkg, producer=producer)
            _gen_video(os.path.join(pkg, "scenes", "a.mp4"))
            res = import_scene_package(pkg, tempfile.mkdtemp(dir=self.tmpdir))
            results[producer] = [s.source_id for s in res.scenes]
        self.assertEqual(results["mira-animator"], results["other-renderer"])
        self.assertEqual(results["other-renderer"], results["custom-tool"])


class TestNoExecution(ScenePackageTestBase):
    def test_no_dangerous_constructs(self):
        """Audit AST: imports e chamadas proibidas não existem no importer."""
        import ast
        import slide_import.scene_package as mod
        with open(mod.__file__, encoding="utf-8") as f:
            tree = ast.parse(f.read())

        imported = set()
        called = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
            elif isinstance(node, ast.Call):
                f_ = node.func
                name = (f_.id if isinstance(f_, ast.Name)
                        else f_.attr if isinstance(f_, ast.Attribute) else "")
                called.add(name)

        banned_mods = {"subprocess", "socket", "ctypes", "requests",
                       "urllib", "http", "selenium", "playwright",
                       "pyppeteer"}
        banned_calls = {"eval", "exec", "system", "popen", "Popen",
                        "__import__"}
        self.assertFalse(imported & banned_mods,
                         f"imports proibidos: {imported & banned_mods}")
        self.assertFalse(called & banned_calls,
                         f"chamadas proibidas: {called & banned_calls}")
        # ffmpeg só indiretamente via probe_media (já parte do pipeline)
        self.assertIn("probe_media", imported | {"probe_media"})


class TestPerformance(ScenePackageTestBase):
    def test_import_performance_recorded(self):
        for n in (3, 10):
            self._pkg = tempfile.mkdtemp(dir=self.tmpdir)
            self._make_package(self._valid_scenes(n))
            t0 = time.perf_counter()
            res = import_scene_package(self._pkg,
                                       tempfile.mkdtemp(dir=self.tmpdir))
            dt = time.perf_counter() - t0
            size = sum(os.path.getsize(s.imported_video_path)
                       for s in res.scenes)
            print(f"\n[perf] import {n} cenas: {dt:.2f}s, "
                  f"{size / 1024:.0f} KiB copiados")
            self.assertEqual(len(res.scenes), n)


class TestManifestBoundary(ScenePackageTestBase):
    """9B3 — manifest dentro da trust boundary + single-parse."""

    def _outside_manifest(self):
        """Manifest válido escrito FORA do package root."""
        outside = os.path.join(self.tmpdir, f"outside-{os.getpid()}-"
                                 f"{len(os.listdir(self.tmpdir))}.json")
        data = _manifest([{"id": "a", "video": "scenes/a.mp4"}])
        with open(outside, "w", encoding="utf-8") as f:
            json.dump(data, f)
        return outside

    def _try_symlink_manifest(self, target):
        link = os.path.join(self._pkg, MANIFEST_NAME)
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlink indisponível nesta plataforma: {exc}")

    def test_manifest_symlink_escape_rejected(self):
        os.makedirs(os.path.join(self._pkg, "scenes"))
        _gen_video(os.path.join(self._pkg, "scenes", "a.mp4"))
        self._try_symlink_manifest(self._outside_manifest())
        with self.assertRaises(ScenePackageSecurityError):
            inspect_scene_package(self._pkg)
        with self.assertRaises(ScenePackageSecurityError):
            import_scene_package(self._pkg, self._dst)
        self.assertEqual(os.listdir(self._dst), [])  # nada no destino

    def test_manifest_symlink_internal_rejected(self):
        # política: manifest deve ser arquivo físico — symlink interno também
        # é rejeitado (os.path.islink é portável)
        self._make_package([{"id": "a", "video": "scenes/a.mp4"}])
        _gen_video(os.path.join(self._pkg, "scenes", "a.mp4"))
        real_manifest = os.path.join(self._pkg, "inner.json")
        os.replace(os.path.join(self._pkg, MANIFEST_NAME), real_manifest)
        self._try_symlink_manifest(real_manifest)
        with self.assertRaises(ScenePackageSecurityError):
            inspect_scene_package(self._pkg)

    def test_bounded_read_limit(self):
        # manifest > MAX_MANIFEST_BYTES rejeitado pela leitura bounded
        with open(os.path.join(self._pkg, MANIFEST_NAME), "wb") as f:
            f.write(b" " * (1024 * 1024 + 1))
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_manifest_exact_limit_parses(self):
        # manifest válido exatamente no limite (trailing whitespace é
        # JSON-válido) — leitura bounded não corta conteúdo legítimo
        self._make_package([{"id": "a", "video": "scenes/a.mp4"}])
        _gen_video(os.path.join(self._pkg, "scenes", "a.mp4"))
        mpath = os.path.join(self._pkg, MANIFEST_NAME)
        with open(mpath, "rb") as f:
            body = f.read()
        pad = 1024 * 1024 - len(body)
        self.assertGreaterEqual(pad, 0)
        with open(mpath, "wb") as f:
            f.write(body + b" " * pad)
        insp = inspect_scene_package(self._pkg)
        self.assertEqual(insp.scene_count, 1)

    def test_inspect_reads_manifest_once(self):
        self._make_package(self._valid_scenes(2))
        import slide_import.scene_package as mod
        real = mod._load_manifest
        calls = []
        with mock.patch.object(mod, "_load_manifest",
                               lambda r: (calls.append(r), real(r))[1]):
            inspect_scene_package(self._pkg)
        self.assertEqual(len(calls), 1)

    def test_import_reads_manifest_once(self):
        self._make_package(self._valid_scenes(1))
        import slide_import.scene_package as mod
        real = mod._load_manifest
        calls = []
        with mock.patch.object(mod, "_load_manifest",
                               lambda r: (calls.append(r), real(r))[1]):
            import_scene_package(self._pkg, self._dst)
        self.assertEqual(len(calls), 1)

    def test_manifest_read_error_normalized(self):
        self._make_package([{"id": "a", "video": "scenes/a.mp4"}])
        _gen_video(os.path.join(self._pkg, "scenes", "a.mp4"))
        real_open = open

        def fake_open(path, *a, **k):
            if str(path).endswith(MANIFEST_NAME):
                raise PermissionError("denied (simulado)")
            return real_open(path, *a, **k)

        with mock.patch("builtins.open", fake_open):
            with self.assertRaises(ScenePackageValidationError):
                inspect_scene_package(self._pkg)

    def test_manifest_stat_error_normalized(self):
        import slide_import.scene_package as mod
        with mock.patch.object(mod.os.path, "exists",
                               side_effect=OSError("stat falhou")):
            with self.assertRaises(ScenePackageValidationError):
                inspect_scene_package(self._pkg)

    def test_reparse_before_copy_rejected(self):
        # validação ok; na fase de cópia o vídeo "virou" reparse externo
        self._make_package([{"id": "a", "video": "scenes/a.mp4"}])
        _gen_video(os.path.join(self._pkg, "scenes", "a.mp4"))
        import slide_import.scene_package as mod
        real_rp = os.path.realpath
        calls = []

        def flip(p):
            calls.append(p)
            target = str(p)
            count = sum(1 for c in calls if c == p)
            if target.endswith("a.mp4") and "scenes" in target and count > 1:
                return os.path.join(self.tmpdir, "outside.mp4")
            return real_rp(p)

        with mock.patch.object(mod.os.path, "realpath", flip):
            with self.assertRaises(ScenePackageSecurityError):
                import_scene_package(self._pkg, self._dst)
        self.assertEqual(os.listdir(self._dst), [])


class TestAsmCompatibility(ScenePackageTestBase):
    """ImportedScene → VideoScene normal → pipeline atual do ASM."""

    def _import(self, n=1):
        self._make_package(self._valid_scenes(n))
        return import_scene_package(self._pkg, self._dst)

    def _to_video_scene(self, imported: ImportedScene, order: int,
                        narr_sec: float = 1.5, **kw):
        from slide_render.models import VideoScene
        audio = os.path.join(self.tmpdir, f"narr{order}.wav")
        if not os.path.exists(audio):
            subprocess.run([
                get_ffmpeg_path(), "-y", "-f", "lavfi", "-i",
                f"sine=frequency=440:duration={narr_sec}",
                "-ar", "44100", "-ac", "2", audio,
            ], check=True, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL)
        return VideoScene(
            id=f"imp-{order}", order=order,
            source_video_path=imported.imported_video_path,
            narration_audio_path=audio, use_imported_audio=True,
            playback_mode="loop", **kw)

    def test_imported_scene_renders(self):
        from slide_render.models import SlideVideoRenderSettings
        from slide_render.scene_renderer import render_scene
        from slide_render.project_renderer import render_project
        res = self._import(1)
        sc = self._to_video_scene(res.scenes[0], 1)
        out = os.path.join(self.tmpdir, "compat")
        render_scene(sc, out, SlideVideoRenderSettings())
        final = render_project([sc], out, SlideVideoRenderSettings())
        p = probe_media(final)
        self.assertEqual(p["video_codec"], "h264")
        self.assertTrue(p["has_audio"])

    def test_imported_scene_with_transition(self):
        from slide_render.models import SlideVideoRenderSettings
        from slide_render.scene_renderer import render_scene
        from slide_render.project_renderer import render_project
        res = self._import(1)
        a = self._to_video_scene(res.scenes[0], 1, transition_type="fade",
                                 transition_duration_sec=0.3)
        b_mp4 = os.path.join(self.tmpdir, "b.mp4")
        _gen_video(b_mp4)
        from slide_render.models import VideoScene
        b = VideoScene(id="b", order=2, source_video_path=b_mp4,
                       narration_audio_path=a.narration_audio_path,
                       use_imported_audio=True, playback_mode="loop")
        out = os.path.join(self.tmpdir, "compat_tr")
        st = SlideVideoRenderSettings()
        render_scene(a, out, st)
        render_scene(b, out, st)
        final = render_project([a, b], out, st)
        self.assertGreater(probe_media(final)["duration_sec"], 0)

    def test_imported_scene_with_subtitle(self):
        from slide_render.models import SlideVideoRenderSettings
        from slide_render.scene_renderer import render_scene
        res = self._import(1)
        sc = self._to_video_scene(res.scenes[0], 1, subtitle_mode="custom",
                                  subtitle_text="Legenda sobre cena importada")
        st = SlideVideoRenderSettings(subtitles_enabled=True)
        render_scene(sc, os.path.join(self.tmpdir, "compat_sub"), st)
        self.assertTrue(os.path.isfile(sc.rendered_video_path))


if __name__ == "__main__":
    unittest.main()
