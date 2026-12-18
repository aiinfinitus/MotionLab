"""
Fase 9A — AnimatedScenePackage v2: import de pacotes narrados.

Cobre: cena narrada (vídeo + áudio + timing + attachment), cenas
visual-only em v2, pacotes mistos, preservação byte-a-byte (SHA-256),
associação cena↔narração por stem, durações (áudio↔timing, vídeo↔domínio
narrado com tolerância de um frame), corpus malicioso (traversal,
symlink, hashes, metadados), atomicidade, limpeza, save/reload de
projeto com audio_source="imported" e neutralidade de provider
(nenhuma TTS, nenhuma rede).
"""

import hashlib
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

from slide_import.scene_package import (  # noqa: E402
    MANIFEST_NAME,
    PACKAGE_FORMAT,
    ScenePackageError,
    ScenePackageMediaError,
    ScenePackageSecurityError,
    ScenePackageValidationError,
    import_scene_package,
    inspect_scene_package,
)
from slide_render.media_probe import probe_media  # noqa: E402
from utils.ffmpeg_resolver import get_ffmpeg_path  # noqa: E402


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _canonical_sha(doc):
    """SHA-256 do JSON canônico — implementação independente do módulo
    (sort_keys + separators mínimos equivalem a stableStringify para os
    contratos ASCII do pacote)."""
    return hashlib.sha256(json.dumps(
        doc, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False).encode("utf-8")).hexdigest()


def _gen_video(path, duration=1.0, width=640, height=360, fps=30):
    ffmpeg = get_ffmpeg_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cmd = [
        ffmpeg, "-y", "-f", "lavfi", "-i",
        f"testsrc=duration={duration}:size={width}x{height}:rate={fps}:decimals=2",
        "-pix_fmt", "yuv420p", "-c:v", "libx264", "-t", str(duration), path,
    ]
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg fixture failed: {proc.stderr.decode()}")
    return path


def _gen_wav(path, duration=1.0, freq=440):
    ffmpeg = get_ffmpeg_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cmd = [
        ffmpeg, "-y", "-f", "lavfi", "-i",
        f"sine=frequency={freq}:duration={duration}",
        "-c:a", "pcm_s16le", path,
    ]
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg wav fixture failed: {proc.stderr.decode()}")
    return path


def _timing_doc(scene_id, duration_ms):
    return {
        "format": "ASMNarrationTiming",
        "version": 1,
        "scene_id": scene_id,
        "duration_ms": duration_ms,
        "language": "en-US",
        "source": "tts",
        "segments": [
            {"id": "seg-1", "start_ms": 0, "end_ms": duration_ms,
             "text": "Hello world"},
        ],
    }


def _attachment_doc(scene_id, timing, audio_path):
    """Attachment espelhando o probe real — como o exporter do SE faz."""
    probe = probe_media(audio_path)
    return {
        "format": "ASMNarrationAudioAttachment",
        "version": 1,
        "scene_id": scene_id,
        "narration_sha256": _canonical_sha(timing),
        "audio_sha256": _sha256_file(audio_path),
        "duration_ms": int(probe["audio_duration_sec"] * 1000 + 0.5),
        "media": {
            "container": probe["format_name"],
            "codec": probe["audio_codec"],
            "sample_rate_hz": probe["audio_sample_rate_hz"],
            "channels": probe["audio_channels"],
        },
    }


class NarratedPackageFixture(unittest.TestCase):
    """Monta um package v2 em self._pkg com vídeos/áudios reais."""

    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.mkdtemp(prefix="asp9a-")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def setUp(self):
        self._pkg = tempfile.mkdtemp(dir=self.tmpdir)
        self._dst = tempfile.mkdtemp(dir=self.tmpdir)
        os.makedirs(os.path.join(self._pkg, "scenes"), exist_ok=True)
        os.makedirs(os.path.join(self._pkg, "narration"), exist_ok=True)

    def _add_scene(self, scene_id, audio_dur=None, video_dur=None,
                   stem=None, narrate=True):
        """Cria cena no package. Retorna (entry, dict de paths/hash)."""
        stem = stem or scene_id
        video_rel = f"scenes/{stem}.mp4"
        info = {"scene_id": scene_id}
        if narrate:
            audio_rel = f"narration/{stem}.audio.wav"
            timing_rel = f"narration/{stem}.timing.json"
            attach_rel = f"narration/{stem}.attachment.json"
            audio_abs = _gen_wav(
                os.path.join(self._pkg, audio_rel), duration=audio_dur)
            timing = _timing_doc(
                scene_id,
                int(probe_media(audio_abs)["audio_duration_sec"] * 1000 + 0.5))
            attach = _attachment_doc(scene_id, timing, audio_abs)
            _gen_video(os.path.join(self._pkg, video_rel),
                       duration=video_dur or audio_dur)
            with open(os.path.join(self._pkg, timing_rel), "w",
                      encoding="utf-8") as f:
                json.dump(timing, f)
            with open(os.path.join(self._pkg, attach_rel), "w",
                      encoding="utf-8") as f:
                json.dump(attach, f)
            info.update(audio=audio_abs, timing=timing, attach=attach,
                        audio_rel=audio_rel, timing_rel=timing_rel,
                        attach_rel=attach_rel)
            entry = {"id": scene_id, "video": video_rel,
                     "narration": {"audio": audio_rel, "timing": timing_rel,
                                   "attachment": attach_rel}}
        else:
            _gen_video(os.path.join(self._pkg, video_rel),
                       duration=video_dur or 1.0)
            entry = {"id": scene_id, "video": video_rel}
        info["video_abs"] = os.path.join(self._pkg, video_rel)
        return entry, info

    def _write_manifest(self, scenes, version=2, **extra):
        data = {"format": PACKAGE_FORMAT, "version": version,
                "scenes": scenes}
        data.update(extra)
        with open(os.path.join(self._pkg, MANIFEST_NAME), "w",
                  encoding="utf-8") as f:
            json.dump(data, f)


class TestV2HappyPath(NarratedPackageFixture):
    def test_narrated_scene_import(self):
        entry, info = self._add_scene("scene-001", audio_dur=1.0)
        self._write_manifest([entry])
        res = import_scene_package(self._pkg, self._dst)
        self.assertEqual(res.version, 2)
        self.assertEqual(len(res.scenes), 1)
        sc = res.scenes[0]
        # vídeo + áudio byte-a-byte idênticos à origem
        self.assertEqual(_sha256_file(sc.imported_video_path),
                         _sha256_file(info["video_abs"]))
        self.assertEqual(_sha256_file(sc.narration_audio_path),
                         _sha256_file(info["audio"]))
        self.assertTrue(os.path.isfile(sc.narration_timing_path))
        self.assertTrue(os.path.isfile(sc.narration_attachment_path))
        self.assertEqual(sc.narration_audio_sha256,
                         info["attach"]["audio_sha256"])
        self.assertEqual(sc.narration_timing_sha256,
                         info["attach"]["narration_sha256"])
        self.assertEqual(sc.narration_duration_ms,
                         info["timing"]["duration_ms"])
        self.assertGreater(sc.narration_audio_duration_ms, 0)

    def test_visual_only_v2(self):
        entry, _ = self._add_scene("scene-001", narrate=False)
        self._write_manifest([entry])
        res = import_scene_package(self._pkg, self._dst)
        sc = res.scenes[0]
        self.assertIsNone(sc.narration_audio_path)
        self.assertIsNone(sc.narration_timing_path)
        self.assertIsNone(sc.narration_duration_ms)

    def test_mixed_package_order(self):
        e1, _ = self._add_scene("narr-a", audio_dur=1.0)
        e2, _ = self._add_scene("visual-b", narrate=False)
        e3, _ = self._add_scene("narr-c", audio_dur=1.0)
        self._write_manifest([e1, e2, e3])
        res = import_scene_package(self._pkg, self._dst)
        self.assertEqual([s.source_id for s in res.scenes],
                         ["narr-a", "visual-b", "narr-c"])
        self.assertIsNotNone(res.scenes[0].narration_audio_path)
        self.assertIsNone(res.scenes[1].narration_audio_path)
        self.assertIsNotNone(res.scenes[2].narration_audio_path)

    def test_inspect_reports_narration(self):
        entry, info = self._add_scene("scene-001", audio_dur=1.0)
        self._write_manifest([entry])
        insp = inspect_scene_package(self._pkg)
        self.assertEqual(insp.version, 2)
        sc = insp.scenes[0]
        self.assertTrue(sc["narration"])
        self.assertEqual(sc["audio"], "narration/scene-001.audio.wav")
        self.assertEqual(sc["timing"], "narration/scene-001.timing.json")
        self.assertEqual(sc["attachment"],
                         "narration/scene-001.attachment.json")
        self.assertEqual(sc["audio_sha256"],
                         info["attach"]["audio_sha256"])

    def test_source_removal_after_import(self):
        entry, info = self._add_scene("scene-001", audio_dur=1.0)
        self._write_manifest([entry])
        res = import_scene_package(self._pkg, self._dst)
        audio_sha = _sha256_file(info["audio"])
        shutil.rmtree(self._pkg)  # package original removido
        sc = res.scenes[0]
        self.assertTrue(os.path.isfile(sc.imported_video_path))
        self.assertTrue(os.path.isfile(sc.narration_audio_path))
        self.assertEqual(_sha256_file(sc.narration_audio_path), audio_sha)

    def test_no_network_during_import(self):
        """Provider-neutral: import não toca em rede nem em TTS."""
        entry, _ = self._add_scene("scene-001", audio_dur=1.0)
        self._write_manifest([entry])
        import socket
        with mock.patch.object(socket, "socket",
                               side_effect=AssertionError("network used")):
            res = import_scene_package(self._pkg, self._dst)
        self.assertEqual(len(res.scenes), 1)


class TestV2Validation(NarratedPackageFixture):
    def test_narration_key_rejected_in_v1(self):
        entry, _ = self._add_scene("scene-001", audio_dur=1.0)
        self._write_manifest([entry], version=1)
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_traversal_in_audio_path(self):
        entry, _ = self._add_scene("scene-001", audio_dur=1.0)
        entry["narration"]["audio"] = "../evil.wav"
        self._write_manifest([entry])
        with self.assertRaises(ScenePackageSecurityError):
            inspect_scene_package(self._pkg)

    def test_absolute_audio_path(self):
        entry, _ = self._add_scene("scene-001", audio_dur=1.0)
        entry["narration"]["audio"] = "/etc/passwd.wav"
        self._write_manifest([entry])
        with self.assertRaises(ScenePackageSecurityError):
            inspect_scene_package(self._pkg)

    def test_backslash_in_narration_path(self):
        entry, _ = self._add_scene("scene-001", audio_dur=1.0)
        entry["narration"]["timing"] = "narration\\scene-001.timing.json"
        self._write_manifest([entry])
        with self.assertRaises(ScenePackageSecurityError):
            inspect_scene_package(self._pkg)

    def test_audio_outside_narration_dir(self):
        entry, _ = self._add_scene("scene-001", audio_dur=1.0)
        entry["narration"]["audio"] = "scenes/scene-001.audio.wav"
        self._write_manifest([entry])
        with self.assertRaises(ScenePackageSecurityError):
            inspect_scene_package(self._pkg)

    def test_wrong_stem_rejected(self):
        entry, _ = self._add_scene("scene-001", audio_dur=1.0)
        entry["narration"]["timing"] = "narration/other.timing.json"
        self._write_manifest([entry])
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_missing_audio_file(self):
        entry, info = self._add_scene("scene-001", audio_dur=1.0)
        os.remove(info["audio"])
        self._write_manifest([entry])
        with self.assertRaises(ScenePackageMediaError):
            inspect_scene_package(self._pkg)

    def test_missing_timing_file(self):
        entry, _ = self._add_scene("scene-001", audio_dur=1.0)
        os.remove(os.path.join(self._pkg, "narration",
                               "scene-001.timing.json"))
        self._write_manifest([entry])
        with self.assertRaises(ScenePackageMediaError):
            inspect_scene_package(self._pkg)

    def test_missing_attachment_file(self):
        entry, _ = self._add_scene("scene-001", audio_dur=1.0)
        os.remove(os.path.join(self._pkg, "narration",
                               "scene-001.attachment.json"))
        self._write_manifest([entry])
        with self.assertRaises(ScenePackageMediaError):
            inspect_scene_package(self._pkg)

    def test_malformed_timing_json(self):
        entry, _ = self._add_scene("scene-001", audio_dur=1.0)
        with open(os.path.join(self._pkg, "narration",
                               "scene-001.timing.json"), "wb") as f:
            f.write(b"{not json")
        self._write_manifest([entry])
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_timing_scene_id_mismatch(self):
        entry, info = self._add_scene("scene-001", audio_dur=1.0)
        timing = dict(info["timing"], scene_id="other")
        with open(os.path.join(self._pkg, info["timing_rel"]), "w",
                  encoding="utf-8") as f:
            json.dump(timing, f)
        self._write_manifest([entry])
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_attachment_scene_id_mismatch(self):
        entry, info = self._add_scene("scene-001", audio_dur=1.0)
        attach = dict(info["attach"], scene_id="other")
        with open(os.path.join(self._pkg, info["attach_rel"]), "w",
                  encoding="utf-8") as f:
            json.dump(attach, f)
        self._write_manifest([entry])
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_timing_sha_mismatch(self):
        entry, info = self._add_scene("scene-001", audio_dur=1.0)
        attach = dict(info["attach"],
                      narration_sha256="0" * 64)
        with open(os.path.join(self._pkg, info["attach_rel"]), "w",
                  encoding="utf-8") as f:
            json.dump(attach, f)
        self._write_manifest([entry])
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_audio_sha_mismatch(self):
        entry, info = self._add_scene("scene-001", audio_dur=1.0)
        # adultera os bytes do áudio após gerar o attachment
        with open(info["audio"], "ab") as f:
            f.write(b"\x00" * 64)
        self._write_manifest([entry])
        with self.assertRaises((ScenePackageValidationError,
                                ScenePackageMediaError)):
            inspect_scene_package(self._pkg)

    def test_media_metadata_mismatch(self):
        entry, info = self._add_scene("scene-001", audio_dur=1.0)
        attach = dict(info["attach"])
        attach["media"] = dict(attach["media"], channels=8)
        with open(os.path.join(self._pkg, info["attach_rel"]), "w",
                  encoding="utf-8") as f:
            json.dump(attach, f)
        self._write_manifest([entry])
        with self.assertRaises(ScenePackageMediaError):
            inspect_scene_package(self._pkg)

    def test_audio_vs_timing_duration_mismatch(self):
        # áudio ~1s mas timing declara domínio de 3s (> 100 ms de tolerância)
        entry, info = self._add_scene("scene-001", audio_dur=1.0)
        timing = dict(info["timing"], duration_ms=3000,
                      segments=[{"id": "seg-1", "start_ms": 0,
                                 "end_ms": 3000, "text": "x"}])
        attach = dict(info["attach"],
                      narration_sha256=_canonical_sha(timing))
        with open(os.path.join(self._pkg, info["timing_rel"]), "w",
                  encoding="utf-8") as f:
            json.dump(timing, f)
        with open(os.path.join(self._pkg, info["attach_rel"]), "w",
                  encoding="utf-8") as f:
            json.dump(attach, f)
        self._write_manifest([entry])
        with self.assertRaises(ScenePackageMediaError):
            inspect_scene_package(self._pkg)

    def test_video_vs_narration_domain_mismatch(self):
        # vídeo 3s, narração ~1s — muito além de um frame de tolerância
        entry, _ = self._add_scene("scene-001", audio_dur=1.0,
                                   video_dur=3.0)
        self._write_manifest([entry])
        with self.assertRaises(ScenePackageMediaError):
            inspect_scene_package(self._pkg)

    def test_lead_in_ms_accepted(self):
        # lead_in_ms>0 desloca o domínio esperado: vídeo deve ser ~1.5s
        entry, _ = self._add_scene("scene-001", audio_dur=1.0,
                                   video_dur=1.5)
        entry["narration"]["lead_in_ms"] = 500
        self._write_manifest([entry])
        res = import_scene_package(self._pkg, self._dst)
        self.assertEqual(len(res.scenes), 1)

    def test_unknown_narration_key(self):
        entry, _ = self._add_scene("scene-001", audio_dur=1.0)
        entry["narration"]["provider"] = "evil-tts"
        self._write_manifest([entry])
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_narration_wrong_type(self):
        entry, _ = self._add_scene("scene-001", audio_dur=1.0)
        entry["narration"] = "yes"
        self._write_manifest([entry])
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_missing_narration_field(self):
        entry, _ = self._add_scene("scene-001", audio_dur=1.0)
        del entry["narration"]["timing"]
        self._write_manifest([entry])
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)

    def test_symlink_escape_rejected(self):
        entry, _ = self._add_scene("scene-001", audio_dur=1.0)
        outside = _gen_wav(os.path.join(self.tmpdir, "outside.wav"))
        link = os.path.join(self._pkg, "narration",
                            "scene-001.audio.wav")
        os.remove(link)
        try:
            os.symlink(outside, link)
        except (OSError, NotImplementedError):
            self.skipTest("symlink indisponível neste ambiente")
        self._write_manifest([entry])
        with self.assertRaises((ScenePackageSecurityError,
                                ScenePackageValidationError,
                                ScenePackageMediaError)):
            inspect_scene_package(self._pkg)

    def test_duplicate_scene_id(self):
        e1, _ = self._add_scene("dup", audio_dur=1.0)
        e2 = dict(e1)
        self._write_manifest([e1, e2])
        with self.assertRaises(ScenePackageValidationError):
            inspect_scene_package(self._pkg)


class TestV2ImportAtomicity(NarratedPackageFixture):
    def test_failed_package_leaves_no_import(self):
        e1, _ = self._add_scene("ok", audio_dur=1.0)
        e2, info2 = self._add_scene("bad", audio_dur=1.0)
        # corrompe o áudio da segunda cena após gerar o attachment
        with open(info2["audio"], "ab") as f:
            f.write(b"\x00" * 64)
        self._write_manifest([e1, e2])
        with self.assertRaises(ScenePackageError):
            import_scene_package(self._pkg, self._dst)
        # nenhum diretório de import criado no destino
        self.assertEqual(os.listdir(self._dst), [])

    def test_failed_copy_cleans_staging(self):
        entry, info = self._add_scene("scene-001", audio_dur=1.0)
        self._write_manifest([entry])
        # falha induzida na cópia do áudio → staging inteiro removido
        real_copy = shutil.copy2

        def boom(src, dst):
            if "audio" in os.path.basename(src):
                raise OSError("disk full (simulated)")
            return real_copy(src, dst)

        with mock.patch(
                "slide_import.scene_package.shutil.copy2", boom):
            with self.assertRaises(OSError):
                import_scene_package(self._pkg, self._dst)
        self.assertEqual(os.listdir(self._dst), [])


class TestV2SaveReload(NarratedPackageFixture):
    """Import → projeto com audio_source="imported" → save → reload."""

    def _build_project_payload(self, res):
        scenes = []
        for i, s in enumerate(res.scenes):
            scenes.append({
                "id": f"sc{i + 1}", "order": i + 1,
                "video_path": s.imported_video_path,
                "video_filename": os.path.basename(s.original_name),
                "playback_mode": "loop",
                "audio_source": "imported" if s.narration_audio_path else "silent",
                "audio_path": s.narration_audio_path,
                "audio_filename": (
                    os.path.basename(s.narration_audio_path)
                    if s.narration_audio_path else ""),
            })
        return {"id": "proj9a", "name": "P9A",
                "settings": {}, "scenes": scenes}

    def test_import_save_reload(self):
        import slide_project.paths as sp_paths
        e1, info1 = self._add_scene("scene-001", audio_dur=1.0)
        e2, _ = self._add_scene("scene-002", narrate=False)
        self._write_manifest([e1, e2])

        # Raiz confiável falsa contendo o destino do import
        user_data = os.path.join(self.tmpdir, "user-data-9a")
        dest = os.path.join(user_data, "uploads", "scene_packages")
        os.makedirs(dest)
        with mock.patch.object(sp_paths, "USER_DATA_DIR", user_data):
            res = import_scene_package(self._pkg, dest)
            from slide_project.serializer import (
                project_from_client, resolve_project_assets)
            from slide_project.io import save_project, load_project

            payload = self._build_project_payload(res)
            project = project_from_client(payload)
            pdir = os.path.join(self.tmpdir, "proj-9a")
            manifest = save_project(project, project_dir=pdir)

            # Pacote original apagado: mídia importada é do app
            shutil.rmtree(self._pkg)

            back = load_project(manifest)
            resolve_project_assets(back)
            self.assertEqual(len(back.scenes), 2)
            sc0, sc1 = back.scenes
            self.assertFalse(sc0.video_missing)
            self.assertFalse(sc0.audio_missing)
            self.assertTrue(os.path.isfile(sc0.resolved_video_path))
            self.assertTrue(os.path.isfile(sc0.resolved_audio_path))
            # ordem preservada e áudio idêntico à origem
            self.assertEqual(
                _sha256_file(sc0.resolved_audio_path),
                info1["attach"]["audio_sha256"])
            self.assertTrue(sc1.audio_missing or sc1.audio is None)


class TestV2Endpoint(NarratedPackageFixture):
    """Multipart v2 via POST /api/slide-video/import-scene-package."""

    ENDPOINT = "/api/slide-video/import-scene-package"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        import app_desktop
        cls._app_module = app_desktop
        cls.client = app_desktop.app.test_client()
        app_desktop.app.testing = True

    def setUp(self):
        super().setUp()
        self.uploads = os.path.join(self.tmpdir,
                                    f"up-{os.path.basename(self._pkg)}")
        self.temp = os.path.join(self.tmpdir,
                                 f"tp-{os.path.basename(self._pkg)}")
        os.makedirs(self.uploads, exist_ok=True)
        os.makedirs(self.temp, exist_ok=True)
        self._p1 = mock.patch.object(self._app_module, "UPLOADS_DIR",
                                     self.uploads)
        self._p2 = mock.patch.object(self._app_module, "TEMP_DIR",
                                     self.temp)
        self._p1.start()
        self._p2.start()
        self.addCleanup(self._p1.stop)
        self.addCleanup(self._p2.stop)

    def _post_package(self, manifest, files, extras=None):
        """files = [(abs, rel)] vídeos; extras = [(abs, rel)] narração."""
        data = {"video_count": str(len(files))}
        if manifest is None:
            with open(os.path.join(self._pkg, MANIFEST_NAME), "rb") as f:
                manifest = f.read()
        data["manifest"] = (io.BytesIO(manifest), "manifest.json")
        for i, (local, rel) in enumerate(files):
            with open(local, "rb") as fh:
                data[f"video_{i}"] = (io.BytesIO(fh.read()), rel)
            data[f"video_path_{i}"] = rel
        extras = extras or []
        data["extra_count"] = str(len(extras))
        for i, (local, rel) in enumerate(extras):
            with open(local, "rb") as fh:
                data[f"extra_{i}"] = (io.BytesIO(fh.read()), rel)
            data[f"extra_path_{i}"] = rel
        return self.client.post(self.ENDPOINT,
                                content_type="multipart/form-data",
                                data=data)

    def test_narrated_package_via_endpoint(self):
        entry, info = self._add_scene("scene-001", audio_dur=1.0)
        self._write_manifest([entry])
        resp = self._post_package(
            None,
            [(info["video_abs"], "scenes/scene-001.mp4")],
            [(info["audio"], info["audio_rel"]),
             (os.path.join(self._pkg, info["timing_rel"]),
              info["timing_rel"]),
             (os.path.join(self._pkg, info["attach_rel"]),
              info["attach_rel"])])
        self.assertEqual(resp.status_code, 200, resp.get_json())
        payload = resp.get_json()
        self.assertEqual(payload["version"], 2)
        sc = payload["scenes"][0]
        self.assertIn("narration", sc)
        n = sc["narration"]
        self.assertTrue(os.path.isfile(n["audio_path"]))
        self.assertTrue(os.path.isfile(n["timing_path"]))
        self.assertTrue(os.path.isfile(n["attachment_path"]))
        self.assertEqual(_sha256_file(n["audio_path"]),
                         info["attach"]["audio_sha256"])
        self.assertEqual(n["audio_sha256"],
                         info["attach"]["audio_sha256"])
        self.assertEqual(n["timing_sha256"],
                         info["attach"]["narration_sha256"])
        self.assertGreater(n["duration_ms"], 0)
        # vídeo importado também byte-a-byte
        self.assertEqual(_sha256_file(sc["path"]),
                         _sha256_file(info["video_abs"]))

    def test_extra_path_outside_narration_rejected(self):
        entry, info = self._add_scene("scene-001", audio_dur=1.0)
        self._write_manifest([entry])
        resp = self._post_package(
            None,
            [(info["video_abs"], "scenes/scene-001.mp4")],
            [(info["audio"], "scenes/evil.wav")])
        self.assertEqual(resp.status_code, 400)
        self.assertIn("extra_path", resp.get_json()["error"])

    def test_extra_path_traversal_rejected(self):
        entry, info = self._add_scene("scene-001", audio_dur=1.0)
        self._write_manifest([entry])
        resp = self._post_package(
            None,
            [(info["video_abs"], "scenes/scene-001.mp4")],
            [(info["audio"], "narration/../escape.wav")])
        self.assertEqual(resp.status_code, 400)

    def test_missing_extra_file_rejected(self):
        entry, info = self._add_scene("scene-001", audio_dur=1.0)
        self._write_manifest([entry])
        resp = self._post_package(
            None,
            [(info["video_abs"], "scenes/scene-001.mp4")],
            [(info["audio"], info["audio_rel"])])  # falta timing/attach
        self.assertEqual(resp.status_code, 400)

    def test_v1_package_still_works_via_endpoint(self):
        entry, info = self._add_scene("scene-001", narrate=False)
        self._write_manifest([entry], version=1)
        resp = self._post_package(
            None, [(info["video_abs"], "scenes/scene-001.mp4")])
        self.assertEqual(resp.status_code, 200, resp.get_json())
        payload = resp.get_json()
        self.assertEqual(payload["version"], 1)
        self.assertNotIn("narration", payload["scenes"][0])

    def test_error_sanitization_no_absolute_path(self):
        entry, info = self._add_scene("scene-001", audio_dur=1.0)
        os.remove(info["audio"])  # falta de mídia → erro de probe
        self._write_manifest([entry])
        resp = self._post_package(
            None,
            [(info["video_abs"], "scenes/scene-001.mp4")],
            [(os.path.join(self._pkg, info["timing_rel"]),
              info["timing_rel"]),
             (os.path.join(self._pkg, info["attach_rel"]),
              info["attach_rel"])])
        self.assertEqual(resp.status_code, 400)
        err = resp.get_json()["error"]
        self.assertNotIn(self.tmpdir, err)
        self.assertNotRegex(err, r"[A-Za-z]:[\\/]")


if __name__ == "__main__":
    unittest.main()
