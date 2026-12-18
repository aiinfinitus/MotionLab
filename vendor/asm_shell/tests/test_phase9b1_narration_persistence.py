"""
Fase 9B1 — Persistência formal de metadados de narração no .asmproj v5.

Cobre: bloco narration por cena (scene_id + lead/tail + ASMNarrationTiming
+ ASMNarrationAudioAttachment embutidos), binding a partir do descritor do
import e por sidecars (stem + narration-index.json), verificação de
identidade por SHA-256 no save, validação estrutural no load, migração
v4→v5 com anti-smuggling, rejeição de versão futura, associação estável a
reorder/save-as, idempotência em save/reload repetido, corpus de
corrupção (timing/attachment/scene_id/sha), unicode e integridade de
inteiros ms. Pacotes reais Edge/Kokoro da Fase 9A são usados como gates
quando presentes no disco de artefatos.
"""

import atexit
import hashlib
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
    NARRATION_INDEX_NAME,
    PACKAGE_FORMAT,
    import_scene_package,
)
from slide_project.exceptions import (  # noqa: E402
    ProjectValidationError,
    ProjectVersionError,
)
from slide_project.io import load_project, save_project  # noqa: E402
from slide_project.migrations import (  # noqa: E402
    CURRENT_PROJECT_VERSION,
    migrate_project,
)
from slide_project.serializer import (  # noqa: E402
    deserialize_project,
    project_from_client,
    project_to_client,
    resolve_project_assets,
    serialize_project,
)
from slide_project.validator import PROJECT_FORMAT, validate_project  # noqa: E402
from slide_render.media_probe import probe_media  # noqa: E402
from utils.ffmpeg_resolver import get_ffmpeg_path  # noqa: E402

ARTIFACTS = os.environ.get(
    "ASM_TEST_ARTIFACTS",
    r"D:\ASM-Scene-Engine-Test-Artifacts\phase-9a\packages")
REAL_EDGE_PKG = os.path.join(ARTIFACTS, "real-edge-v2")
REAL_KOKORO_PKG = os.path.join(ARTIFACTS, "real-kokoro-v2")


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _canonical_sha(doc):
    return hashlib.sha256(json.dumps(
        doc, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False).encode("utf-8")).hexdigest()


def _gen_video(path, duration=1.0, width=320, height=240, fps=30):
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


def _gen_wav(path, duration=1.0, freq=440, rate=24000):
    """
    WAV PCM16 mono sintetizado em Python puro — sem spawn de ffmpeg.
    ffprobe reporta: format wav, codec pcm_s16le, 24000 Hz, 1 canal,
    duração exata = samples/rate.
    """
    import math
    import struct
    n = int(rate * duration)
    data = bytearray()
    for i in range(n):
        v = int(12000 * math.sin(2 * math.pi * freq * i / rate))
        data += struct.pack("<h", v)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVE")
        f.write(b"fmt " + struct.pack("<IHHIIHH",
                                      16, 1, 1, rate, rate * 2, 2, 16))
        f.write(b"data" + struct.pack("<I", len(data)))
        f.write(bytes(data))
    return path


def _timing_doc(scene_id, duration_ms, words=None, text="Hello world",
                language="en-US"):
    seg = {"id": "seg-1", "start_ms": 0, "end_ms": duration_ms,
           "text": text}
    if words is not None:
        seg["words"] = words
    return {
        "format": "ASMNarrationTiming",
        "version": 1,
        "scene_id": scene_id,
        "duration_ms": duration_ms,
        "language": language,
        "source": "tts",
        "segments": [seg],
    }


def _words(duration_ms):
    """Duas palavras reais dentro do segmento [0, duration_ms]."""
    half = duration_ms // 2
    return [
        {"text": "Hello", "start_ms": 0, "end_ms": half},
        {"text": "world", "start_ms": half, "end_ms": duration_ms},
    ]


def _attachment_doc(scene_id, timing, audio_path, probe=None):
    probe = probe or probe_media(audio_path)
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


def _quick_wav(path, seed=b"9b1"):
    """
    Bytes determinísticos para cenários onde o conteúdo só precisa
    existir para SHA-256 (validação de manifesto não faz probe do
    áudio). Evita spawnar ffmpeg sob pressão de memória.
    """
    os.makedirs(os.path.dirname(path), exist_ok=True)
    h = hashlib.sha256(seed).digest()
    with open(path, "wb") as f:
        f.write(b"RIFF" + h * 16)
    return path


def _quick_attachment(scene_id, timing, audio_path,
                      duration_ms=1000):
    """Attachment de manifesto sem probe (media block plausível)."""
    return {
        "format": "ASMNarrationAudioAttachment",
        "version": 1,
        "scene_id": scene_id,
        "narration_sha256": _canonical_sha(timing),
        "audio_sha256": _sha256_file(audio_path),
        "duration_ms": duration_ms,
        "media": {
            "container": "wav",
            "codec": "pcm_s16le",
            "sample_rate_hz": 24000,
            "channels": 1,
        },
    }


def _narration_block(scene_id, timing, attachment,
                     lead_in_ms=0, tail_hold_ms=0):
    return {
        "scene_id": scene_id,
        "lead_in_ms": lead_in_ms,
        "tail_hold_ms": tail_hold_ms,
        "timing": timing,
        "attachment": attachment,
    }


# Cache de mídia GLOBAL ao módulo: bytes gerados uma única vez por
# duração e copiados para cada pacote — minimiza spawns de ffmpeg sob
# pressão de RAM do host (16 GB compartilhados).
_MEDIA_DIR = tempfile.mkdtemp(prefix="asp9b1-media-")
_MEDIA_CACHE = {}
atexit.register(lambda: shutil.rmtree(_MEDIA_DIR, ignore_errors=True))


def _cached_wav(duration):
    key = ("wav", round(duration, 3))
    if key not in _MEDIA_CACHE:
        _MEDIA_CACHE[key] = _gen_wav(
            os.path.join(_MEDIA_DIR, f"wav-{key[1]}.wav"),
            duration=duration)
    return _MEDIA_CACHE[key]


def _cached_video(duration):
    key = ("mp4", round(duration, 3))
    if key not in _MEDIA_CACHE:
        _MEDIA_CACHE[key] = _gen_video(
            os.path.join(_MEDIA_DIR, f"vid-{key[1]}.mp4"),
            duration=duration)
    return _MEDIA_CACHE[key]


def _cached_audio_probe(duration):
    key = ("probe", round(duration, 3))
    if key not in _MEDIA_CACHE:
        _MEDIA_CACHE[key] = probe_media(_cached_wav(duration))
    return _MEDIA_CACHE[key]


class NarrationPersistenceFixture(unittest.TestCase):
    """Package v2 + import + payload de save — convenções da Fase 9A."""

    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.mkdtemp(prefix="asp9b1-")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def setUp(self):
        self._pkg = tempfile.mkdtemp(dir=self.tmpdir)
        os.makedirs(os.path.join(self._pkg, "scenes"), exist_ok=True)
        os.makedirs(os.path.join(self._pkg, "narration"), exist_ok=True)
        # Raiz confiável falsa: USER_DATA_DIR é requisito das refs
        # absolutas e do confinamento dos docs de narração.
        self.user_data = os.path.join(self.tmpdir, "udata")
        self._dst = os.path.join(self.user_data, "uploads", "scene_packages")
        os.makedirs(self._dst, exist_ok=True)
        import slide_project.paths as sp_paths
        import slide_project.narration as sp_narr
        self._patches = [
            mock.patch.object(sp_paths, "USER_DATA_DIR", self.user_data),
            mock.patch.object(sp_narr, "USER_DATA_DIR", self.user_data),
        ]
        for p in self._patches:
            p.start()
        self.addCleanup(self._stop_patches)

    def _stop_patches(self):
        for p in self._patches:
            p.stop()

    # ── Package helpers ────────────────────────────────────────────

    def _add_scene(self, scene_id, audio_dur=1.0, narrate=True,
                   words=None, text="Hello world", language="en-US",
                   lead_in_ms=0, tail_hold_ms=0):
        stem = scene_id
        video_rel = f"scenes/{stem}.mp4"
        info = {"scene_id": scene_id}
        if narrate:
            audio_rel = f"narration/{stem}.audio.wav"
            timing_rel = f"narration/{stem}.timing.json"
            attach_rel = f"narration/{stem}.attachment.json"
            audio_abs = os.path.join(self._pkg, audio_rel)
            shutil.copy2(_cached_wav(audio_dur), audio_abs)
            duration_ms = int(
                _cached_audio_probe(audio_dur)[
                    "audio_duration_sec"] * 1000 + 0.5)
            timing = _timing_doc(
                scene_id, duration_ms, words=words, text=text,
                language=language)
            attach = _attachment_doc(
                scene_id, timing, audio_abs,
                probe=_cached_audio_probe(audio_dur))
            video_dur = (lead_in_ms / 1000 + audio_dur
                         + tail_hold_ms / 1000)
            shutil.copy2(_cached_video(video_dur),
                         os.path.join(self._pkg, video_rel))
            with open(os.path.join(self._pkg, timing_rel), "w",
                      encoding="utf-8") as f:
                json.dump(timing, f, ensure_ascii=False)
            with open(os.path.join(self._pkg, attach_rel), "w",
                      encoding="utf-8") as f:
                json.dump(attach, f, ensure_ascii=False)
            info.update(audio=audio_abs, timing=timing, attach=attach,
                        audio_rel=audio_rel, timing_rel=timing_rel,
                        attach_rel=attach_rel)
            entry = {"id": scene_id, "video": video_rel,
                     "narration": {"audio": audio_rel,
                                   "timing": timing_rel,
                                   "attachment": attach_rel}}
            if lead_in_ms:
                entry["narration"]["lead_in_ms"] = lead_in_ms
            if tail_hold_ms:
                entry["narration"]["tail_hold_ms"] = tail_hold_ms
        else:
            shutil.copy2(_cached_video(1.0),
                         os.path.join(self._pkg, video_rel))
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

    def _import(self, scenes_entries):
        self._write_manifest(scenes_entries)
        return import_scene_package(self._pkg, self._dst)

    # ── Payload de save ────────────────────────────────────────────

    def _scene_payload(self, i, imp_scene, narr_mode="sidecar",
                       audio_source=None):
        """narr_mode: 'sidecar' (sem campo), 'descriptor', 'embedded'."""
        p = {
            "id": f"sc{i}", "order": i,
            "video_path": imp_scene.imported_video_path,
            "video_filename": os.path.basename(imp_scene.original_name),
            "playback_mode": "loop",
            "audio_source": audio_source or (
                "imported" if imp_scene.narration_audio_path else "silent"),
            "audio_path": imp_scene.narration_audio_path,
            "audio_filename": (
                os.path.basename(imp_scene.narration_audio_path)
                if imp_scene.narration_audio_path else ""),
        }
        if imp_scene.narration_audio_path and narr_mode == "descriptor":
            p["narration"] = {
                "audio_path": imp_scene.narration_audio_path,
                "timing_path": imp_scene.narration_timing_path,
                "attachment_path": imp_scene.narration_attachment_path,
                "audio_sha256": imp_scene.narration_audio_sha256,
                "timing_sha256": imp_scene.narration_timing_sha256,
                "lead_in_ms": imp_scene.narration_lead_in_ms,
                "tail_hold_ms": imp_scene.narration_tail_hold_ms,
            }
        return p

    def _save_payload(self, scenes_payload, pid="proj9b1x"):
        return {"id": pid, "name": "P9B1", "settings": {},
                "scenes": scenes_payload}

    def _save_and_reload(self, project, name="proj-9b1"):
        pdir = os.path.join(self.tmpdir, name)
        manifest = save_project(project, project_dir=pdir)
        back = load_project(manifest)
        resolve_project_assets(back)
        return back, manifest


class TestV5Schema(NarrationPersistenceFixture):
    """Contrato do formato: versão, migração, anti-smuggling."""

    def _manifest(self, version=5, scenes=None, **over):
        d = {"format": PROJECT_FORMAT, "version": version,
             "project": {"id": "proj9b1x", "name": "P"},
             "settings": {}, "scenes": scenes or []}
        d.update(over)
        return d

    def test_current_version_is_5(self):
        self.assertEqual(CURRENT_PROJECT_VERSION, 5)

    def test_future_version_rejected(self):
        with self.assertRaises(ProjectVersionError):
            migrate_project(self._manifest(version=6))

    def test_serialize_writes_v5(self):
        from slide_project.models import ProjectScene, SlideProject
        p = SlideProject(id="proj9b1x", name="P",
                         created_at="x", updated_at="x")
        p.scenes = [ProjectScene(id="s1", order=1)]
        out = serialize_project(p)
        self.assertEqual(out["version"], 5)
        self.assertNotIn("narration", out["scenes"][0])

    def test_v4_without_narration_migrates(self):
        mig = migrate_project(validate_project(self._manifest(
            version=4, scenes=[{"id": "s1", "order": 1,
                                "audio_source": "silent"}])))
        self.assertEqual(mig["version"], 5)
        self.assertNotIn("narration", mig["scenes"][0])

    def test_v4_smuggled_narration_stripped(self):
        """Bloco narration embutido num manifesto v4 é removido."""
        timing = _timing_doc("scene-001", 1000)
        audio = _quick_wav(os.path.join(self.tmpdir, "smug.wav"))
        attach = _quick_attachment("scene-001", timing, audio)
        scene = {"id": "s1", "order": 1, "audio_source": "imported",
                 "audio": {"path": audio, "path_type": "absolute"},
                 "narration": _narration_block("scene-001", timing, attach)}
        mig = migrate_project(validate_project(
            self._manifest(version=4, scenes=[scene])))
        self.assertEqual(mig["version"], 5)
        self.assertNotIn("narration", mig["scenes"][0])

    def test_v5_narration_block_validates(self):
        timing = _timing_doc("scene-001", 1000, words=_words(1000))
        audio = _quick_wav(os.path.join(self.user_data, "a.wav"))
        attach = _quick_attachment("scene-001", timing, audio)
        scene = {"id": "s1", "order": 1, "audio_source": "imported",
                 "audio": {"path": audio, "path_type": "absolute"},
                 "narration": _narration_block(
                     "scene-001", timing, attach, tail_hold_ms=499)}
        mig = validate_project(self._manifest(version=5, scenes=[scene]))
        n = mig["scenes"][0]["narration"]
        self.assertEqual(n["scene_id"], "scene-001")
        self.assertEqual(n["tail_hold_ms"], 499)
        self.assertEqual(n["timing"], timing)
        self.assertEqual(n["attachment"], attach)

    def test_narration_requires_imported_audio(self):
        timing = _timing_doc("scene-001", 1000)
        audio = _quick_wav(os.path.join(self.user_data, "b.wav"))
        attach = _quick_attachment("scene-001", timing, audio)
        for source in ("tts", "silent", "original"):
            scene = {"id": "s1", "order": 1, "audio_source": source,
                     "narration": _narration_block(
                         "scene-001", timing, attach)}
            with self.assertRaises(ProjectValidationError, msg=source):
                validate_project(self._manifest(version=5, scenes=[scene]))

    def test_narration_requires_audio_ref(self):
        timing = _timing_doc("scene-001", 1000)
        audio = _quick_wav(os.path.join(self.user_data, "c.wav"))
        attach = _quick_attachment("scene-001", timing, audio)
        scene = {"id": "s1", "order": 1, "audio_source": "imported",
                 "narration": _narration_block("scene-001", timing, attach)}
        with self.assertRaises(ProjectValidationError):
            validate_project(self._manifest(version=5, scenes=[scene]))


class TestBindingFromImport(NarrationPersistenceFixture):
    """Import v2 → save: sidecars, descritor e embedded echo."""

    def _imported_scene(self, **kw):
        entry, info = self._add_scene("scene-001", audio_dur=1.0, **kw)
        res = self._import([entry])
        return res.scenes[0], info

    def test_sidecar_derivation_binds_narration(self):
        """Sem campo narration no payload: stem + narration-index."""
        sc, info = self._imported_scene(tail_hold_ms=250)
        project = project_from_client(self._save_payload(
            [self._scene_payload(1, sc, narr_mode="sidecar")]))
        n = project.scenes[0].narration
        self.assertIsNotNone(n)
        self.assertEqual(n["scene_id"], "scene-001")
        self.assertEqual(n["tail_hold_ms"], 250)
        self.assertEqual(n["timing"], info["timing"])
        self.assertEqual(n["attachment"], info["attach"])

    def test_descriptor_binding(self):
        sc, info = self._imported_scene(tail_hold_ms=499)
        project = project_from_client(self._save_payload(
            [self._scene_payload(1, sc, narr_mode="descriptor")]))
        n = project.scenes[0].narration
        self.assertIsNotNone(n)
        self.assertEqual(n["tail_hold_ms"], 499)
        self.assertEqual(n["attachment"]["audio_sha256"],
                         info["attach"]["audio_sha256"])

    def test_narration_index_written_on_import(self):
        sc, info = self._imported_scene(tail_hold_ms=300)
        index_path = os.path.join(
            os.path.dirname(sc.narration_audio_path), NARRATION_INDEX_NAME)
        self.assertTrue(os.path.isfile(index_path))
        with open(index_path, encoding="utf-8") as f:
            doc = json.load(f)
        self.assertEqual(doc["format"], "ASMNarrationImportIndex")
        entry = doc["entries"][os.path.basename(sc.narration_audio_path)]
        self.assertEqual(entry["scene_id"], "scene-001")
        self.assertEqual(entry["tail_hold_ms"], 300)

    def test_visual_only_scene_has_no_narration(self):
        entry, _ = self._add_scene("scene-002", narrate=False)
        res = self._import([entry])
        sc = res.scenes[0]
        project = project_from_client(self._save_payload(
            [self._scene_payload(1, sc)]))
        self.assertIsNone(project.scenes[0].narration)

    def test_ordinary_imported_audio_no_narration(self):
        """Áudio importado comum (sem marcador .audio.) não deriva narração."""
        entry, _ = self._add_scene("scene-003", narrate=False)
        res = self._import([entry])
        wav = _quick_wav(os.path.join(self.user_data, "plain.wav"))
        payload = self._scene_payload(1, res.scenes[0])
        payload["audio_source"] = "imported"
        payload["audio_path"] = wav
        payload["audio_filename"] = "plain.wav"
        project = project_from_client(self._save_payload([payload]))
        self.assertIsNone(project.scenes[0].narration)


class TestSaveReload(NarrationPersistenceFixture):
    """Save/reload: round-trip do bloco embedded e identidades."""

    def _narrated_project(self, narr_mode="descriptor", **kw):
        entry, info = self._add_scene("scene-001", audio_dur=1.0, **kw)
        res = self._import([entry])
        sc = res.scenes[0]
        project = project_from_client(self._save_payload(
            [self._scene_payload(1, sc, narr_mode=narr_mode)]))
        return project, info

    def test_save_reload_preserves_all(self):
        project, info = self._narrated_project(tail_hold_ms=499)
        back, manifest = self._save_and_reload(project)
        n = back.scenes[0].narration
        self.assertIsNotNone(n)
        self.assertEqual(n["scene_id"], "scene-001")
        self.assertEqual(n["tail_hold_ms"], 499)
        self.assertEqual(n["timing"], info["timing"])
        self.assertEqual(n["attachment"], info["attach"])
        # identidades intactas
        self.assertEqual(n["attachment"]["audio_sha256"],
                         _sha256_file(back.scenes[0].resolved_audio_path))
        self.assertEqual(n["attachment"]["narration_sha256"],
                         _canonical_sha(n["timing"]))

    def test_embedded_echo_roundtrip(self):
        """project_to_client → re-save: eco embedded preserva tudo."""
        project, info = self._narrated_project(tail_hold_ms=200)
        back, _ = self._save_and_reload(project)
        # simula o ciclo do frontend: to_client → payload de save
        client = project_to_client(back)
        sc_payload = client["scenes"][0]
        self.assertIsNotNone(sc_payload["narration"])
        payload = self._save_payload([{
            "id": sc_payload["id"], "order": sc_payload["order"],
            "video_path": sc_payload["video_path"],
            "video_filename": sc_payload["video_filename"],
            "video_ref": sc_payload["video_ref"],
            "playback_mode": sc_payload["playback_mode"],
            "audio_source": sc_payload["audio_source"],
            "audio_path": sc_payload["audio_path"],
            "audio_filename": sc_payload["audio_filename"],
            "audio_ref": sc_payload["audio_ref"],
            "narration": sc_payload["narration"],
        }])
        project2 = project_from_client(payload)
        n2 = project2.scenes[0].narration
        self.assertEqual(n2, project.scenes[0].narration)
        back2, _ = self._save_and_reload(project2, name="proj-9b1b")
        self.assertEqual(back2.scenes[0].narration,
                         project.scenes[0].narration)

    def test_word_timestamps_survive(self):
        words = _words(1000)
        project, info = self._narrated_project(words=words)
        back, _ = self._save_and_reload(project)
        seg = back.scenes[0].narration["timing"]["segments"][0]
        self.assertEqual(seg["words"], words)

    def test_unicode_text_preserved(self):
        text = "Narração com açúcar, coração e emoji 🎬"
        project, _ = self._narrated_project(text=text, language="pt-BR")
        back, manifest = self._save_and_reload(project)
        n = back.scenes[0].narration
        self.assertEqual(n["timing"]["segments"][0]["text"], text)
        self.assertEqual(n["timing"]["language"], "pt-BR")
        with open(manifest, "rb") as f:
            raw = f.read()
        self.assertIn("açúcar".encode("utf-8"), raw)
        self.assertIn("🎬".encode("utf-8"), raw)

    def test_integer_ms_no_float_drift(self):
        project, info = self._narrated_project()
        back, _ = self._save_and_reload(project)
        n = back.scenes[0].narration
        for field in ("duration_ms",):
            self.assertIsInstance(n["timing"][field], int)
        for seg in n["timing"]["segments"]:
            self.assertIsInstance(seg["start_ms"], int)
            self.assertIsInstance(seg["end_ms"], int)
        self.assertIsInstance(n["lead_in_ms"], int)
        self.assertIsInstance(n["tail_hold_ms"], int)

    def test_no_absolute_paths_in_manifest(self):
        project, info = self._narrated_project()
        back, manifest = self._save_and_reload(project)
        with open(manifest, encoding="utf-8") as f:
            raw = f.read()
        n = json.loads(raw)["scenes"][0]["narration"]
        self.assertNotIn("audio_path", json.dumps(n))
        self.assertNotIn("timing_path", json.dumps(n))
        self.assertNotIn("attachment_path", json.dumps(n))
        # nenhum path de pacote/temp vaza no bloco
        self.assertNotIn(self._pkg.replace("\\", "/"), json.dumps(n))
        self.assertNotIn("scene_packages", json.dumps(n))

    def test_repeated_save_reload_stable(self):
        project, info = self._narrated_project(tail_hold_ms=150)
        for i in range(3):
            back, manifest = self._save_and_reload(
                project, name=f"proj-r{i}")
            n = back.scenes[0].narration
            self.assertEqual(n["timing"], info["timing"])
            self.assertEqual(n["attachment"], info["attach"])
            self.assertEqual(
                n["attachment"]["narration_sha256"],
                _canonical_sha(n["timing"]))
            # próxima iteração ecoa a forma embedded — sem drift
            client = project_to_client(back)
            sc = client["scenes"][0]
            project = project_from_client(self._save_payload([{
                "id": sc["id"], "order": sc["order"],
                "video_path": sc["video_path"],
                "video_ref": sc["video_ref"],
                "audio_source": sc["audio_source"],
                "audio_path": sc["audio_path"],
                "audio_ref": sc["audio_ref"],
                "narration": sc["narration"],
            }]))

    def test_reorder_keeps_association(self):
        e1, info1 = self._add_scene("narr-a", audio_dur=1.0,
                                    tail_hold_ms=111)
        e2, _ = self._add_scene("vis-b", narrate=False)
        e3, info3 = self._add_scene("narr-c", audio_dur=1.0,
                                    tail_hold_ms=333)
        res = self._import([e1, e2, e3])
        s_a, s_b, s_c = res.scenes
        # import → save na ordem original
        project = project_from_client(self._save_payload([
            self._scene_payload(1, s_a, "sidecar"),
            self._scene_payload(2, s_b),
            self._scene_payload(3, s_c, "sidecar"),
        ]))
        back, _ = self._save_and_reload(project)
        # reordena como o cliente faria (c,a,b) e salva de novo
        client = project_to_client(back)
        by_id = {s["id"]: s for s in client["scenes"]}
        order = [by_id["sc3"], by_id["sc1"], by_id["sc2"]]
        payload = self._save_payload([dict(
            id=s["id"], order=i + 1, video_path=s["video_path"],
            video_ref=s["video_ref"], audio_source=s["audio_source"],
            audio_path=s["audio_path"], audio_ref=s["audio_ref"],
            narration=s["narration"],
        ) for i, s in enumerate(order)])
        project2 = project_from_client(payload)
        back2, _ = self._save_and_reload(project2, name="proj-reo")
        narrs = {s.narration["scene_id"]: s.id
                 for s in back2.scenes if s.narration}
        self.assertEqual(set(narrs), {"narr-a", "narr-c"})
        # a narração migrou com a cena, não com o índice antigo
        sc_map = {s.id: s for s in back2.scenes}
        self.assertEqual(sc_map["sc1"].narration["tail_hold_ms"], 111)
        self.assertEqual(sc_map["sc3"].narration["tail_hold_ms"], 333)
        self.assertIsNone(sc_map["sc2"].narration)

    def test_duplicate_scene_shares_media(self):
        """Duas cenas apontando o mesmo áudio: associação independente."""
        entry, info = self._add_scene("scene-001", audio_dur=1.0)
        res = self._import([entry])
        sc = res.scenes[0]
        p1 = self._scene_payload(1, sc, "descriptor")
        p2 = self._scene_payload(2, sc, "descriptor")
        p2["id"] = "sc2dup"
        payload = self._save_payload([p1, p2])
        project = project_from_client(payload)
        back, _ = self._save_and_reload(project)
        for s in back.scenes:
            self.assertIsNotNone(s.narration)
            self.assertEqual(s.narration["attachment"]["audio_sha256"],
                             info["attach"]["audio_sha256"])

    def test_delete_scene_keeps_remaining(self):
        e1, _ = self._add_scene("narr-a", audio_dur=1.0)
        e2, info2 = self._add_scene("narr-b", audio_dur=1.0)
        res = self._import([e1, e2])
        project = project_from_client(self._save_payload([
            self._scene_payload(1, res.scenes[0], "sidecar"),
            self._scene_payload(2, res.scenes[1], "sidecar"),
        ]))
        back, _ = self._save_and_reload(project)
        # remove cena 1 → salva de novo só com a cena 2
        client = project_to_client(back)
        s2 = client["scenes"][1]
        project2 = project_from_client(self._save_payload([{
            "id": s2["id"], "order": 1, "video_path": s2["video_path"],
            "video_ref": s2["video_ref"],
            "audio_source": s2["audio_source"],
            "audio_path": s2["audio_path"], "audio_ref": s2["audio_ref"],
            "narration": s2["narration"],
        }]))
        back2, _ = self._save_and_reload(project2, name="proj-del")
        self.assertEqual(len(back2.scenes), 1)
        self.assertEqual(back2.scenes[0].narration["scene_id"], "narr-b")
        self.assertEqual(back2.scenes[0].narration["attachment"],
                         info2["attach"])

    def test_missing_audio_keeps_metadata(self):
        """Load com áudio ausente: flag de missing, bloco preservado."""
        project, info = self._narrated_project()
        back, manifest = self._save_and_reload(project)
        os.remove(back.scenes[0].resolved_audio_path)
        back2 = load_project(manifest)
        resolve_project_assets(back2)
        self.assertTrue(back2.scenes[0].audio_missing)
        self.assertIsNotNone(back2.scenes[0].narration)
        self.assertEqual(back2.scenes[0].narration["timing"],
                         info["timing"])


class TestCorruption(NarrationPersistenceFixture):
    """Corpus malicioso: timing/attachment/cena — nada passa."""

    def _manifest(self, scenes, version=5):
        return {"format": PROJECT_FORMAT, "version": version,
                "project": {"id": "proj9b1x", "name": "P"},
                "settings": {}, "scenes": scenes}

    def _valid_scene(self, **kw):
        timing = _timing_doc("scene-001", 1000, **kw)
        self._audio = _quick_wav(
            os.path.join(self.user_data, f"a{id(self)}.wav"),
            seed=repr(id(self)).encode())
        attach = _quick_attachment("scene-001", timing, self._audio)
        return {
            "id": "s1", "order": 1, "audio_source": "imported",
            "audio": {"path": self._audio, "path_type": "absolute"},
            "narration": _narration_block("scene-001", timing, attach),
        }, timing, attach

    def test_timing_unknown_keys_rejected(self):
        scene, timing, _ = self._valid_scene()
        timing["evil"] = True
        with self.assertRaises(ProjectValidationError):
            validate_project(self._manifest([scene]))

    def test_timing_negative_ms_rejected(self):
        scene, timing, _ = self._valid_scene()
        timing["segments"][0]["start_ms"] = -5
        with self.assertRaises(ProjectValidationError):
            validate_project(self._manifest([scene]))

    def test_timing_inverted_segment_rejected(self):
        scene, timing, _ = self._valid_scene()
        timing["segments"][0]["end_ms"] = 0
        timing["segments"][0]["start_ms"] = 500
        with self.assertRaises(ProjectValidationError):
            validate_project(self._manifest([scene]))

    def test_timing_unsorted_segments_rejected(self):
        scene, timing, _ = self._valid_scene()
        timing["segments"] = [
            {"id": "seg-2", "start_ms": 500, "end_ms": 1000, "text": "b"},
            {"id": "seg-1", "start_ms": 0, "end_ms": 400, "text": "a"},
        ]
        with self.assertRaises(ProjectValidationError):
            validate_project(self._manifest([scene]))

    def test_timing_overlap_rejected(self):
        scene, timing, _ = self._valid_scene()
        timing["segments"] = [
            {"id": "seg-1", "start_ms": 0, "end_ms": 700, "text": "a"},
            {"id": "seg-2", "start_ms": 600, "end_ms": 1000, "text": "b"},
        ]
        with self.assertRaises(ProjectValidationError):
            validate_project(self._manifest([scene]))

    def test_word_outside_segment_rejected(self):
        scene, timing, _ = self._valid_scene()
        timing["segments"][0]["words"] = [
            {"text": "x", "start_ms": 0, "end_ms": 5000}]
        with self.assertRaises(ProjectValidationError):
            validate_project(self._manifest([scene]))

    def test_attachment_bad_sha_format_rejected(self):
        scene, _, attach = self._valid_scene()
        attach["audio_sha256"] = "not-a-sha"
        with self.assertRaises(ProjectValidationError):
            validate_project(self._manifest([scene]))

    def test_attachment_timing_sha_mismatch_rejected(self):
        scene, timing, attach = self._valid_scene()
        timing["segments"][0]["text"] = "texto adulterado"
        # narration_sha256 não recalculado → cadeia quebrada
        with self.assertRaises(ProjectValidationError):
            validate_project(self._manifest([scene]))

    def test_scene_id_mismatch_rejected(self):
        scene, timing, attach = self._valid_scene()
        scene["narration"]["scene_id"] = "scene-999"
        with self.assertRaises(ProjectValidationError):
            validate_project(self._manifest([scene]))

    def test_timing_scene_id_vs_block_rejected(self):
        scene, timing, attach = self._valid_scene()
        timing["scene_id"] = "scene-999"
        # attachment segue scene-001 → mismatch com o timing
        with self.assertRaises(ProjectValidationError):
            validate_project(self._manifest([scene]))

    def test_narration_unknown_keys_rejected(self):
        scene, _, _ = self._valid_scene()
        scene["narration"]["extra"] = 1
        with self.assertRaises(ProjectValidationError):
            validate_project(self._manifest([scene]))

    def test_descriptor_paths_outside_userdata_rejected(self):
        entry, info = self._add_scene("scene-001", audio_dur=1.0)
        res = self._import([entry])
        sc = res.scenes[0]
        payload = self._scene_payload(1, sc, "descriptor")
        outside = os.path.join(self.tmpdir, "outside.timing.json")
        with open(outside, "w") as f:
            json.dump(info["timing"], f)
        payload["narration"]["timing_path"] = outside
        with self.assertRaises(ProjectValidationError):
            project_from_client(self._save_payload([payload]))

    def test_save_audio_sha_mismatch_rejected(self):
        """attachment.audio_sha256 != bytes do áudio → save rejeita."""
        entry, info = self._add_scene("scene-001", audio_dur=1.0)
        res = self._import([entry])
        sc = res.scenes[0]
        # audio correto mas timing de OUTRA narração → audio_sha errado
        other_wav = _quick_wav(
            os.path.join(self.user_data, "other.wav"), seed=b"other")
        bad_attach = dict(info["attach"])
        bad_attach["audio_sha256"] = _sha256_file(other_wav)
        payload = self._scene_payload(1, sc, "sidecar")
        payload["narration"] = _narration_block(
            "scene-001", info["timing"], bad_attach)
        with self.assertRaises(ProjectValidationError):
            project_from_client(self._save_payload([payload]))

    def test_save_scene_attachment_mismatch_rejected(self):
        """Attachment da cena A aplicado à narração da cena B."""
        e1, info1 = self._add_scene("narr-a", audio_dur=1.0)
        res = self._import([e1])
        sc = res.scenes[0]
        timing_b = _timing_doc("narr-b", int(
            info1["timing"]["duration_ms"]))
        payload = self._scene_payload(1, sc, "sidecar")
        payload["narration"] = _narration_block(
            "narr-b", timing_b, info1["attach"])  # attach é de narr-a
        with self.assertRaises(ProjectValidationError):
            project_from_client(self._save_payload([payload]))


class TestRealPackages(NarrationPersistenceFixture):
    """Gates com pacotes reais da Fase 9A (Edge/Kokoro)."""

    def _import_real(self, pkg_dir):
        return import_scene_package(pkg_dir, self._dst)

    def _persist_cycle(self, sc):
        project = project_from_client(self._save_payload(
            [self._scene_payload(1, sc, "descriptor")]))
        return self._save_and_reload(project)

    @unittest.skipUnless(
        os.path.isdir(REAL_EDGE_PKG), "pacote real Edge ausente")
    def test_edge_real_persistence(self):
        res = self._import_real(REAL_EDGE_PKG)
        sc = res.scenes[0]
        self.assertEqual(sc.narration_tail_hold_ms, 499)
        back, _ = self._persist_cycle(sc)
        n = back.scenes[0].narration
        self.assertEqual(n["scene_id"], "edge-process-real")
        self.assertEqual(n["tail_hold_ms"], 499)
        self.assertEqual(n["attachment"]["audio_sha256"],
                         _sha256_file(back.scenes[0].resolved_audio_path))
        self.assertEqual(n["attachment"]["narration_sha256"],
                         _canonical_sha(n["timing"]))
        segs = n["timing"]["segments"]
        self.assertTrue(segs)
        for s in segs:
            if "words" in s:
                self.assertIsInstance(s["words"], list)

    @unittest.skipUnless(
        os.path.isdir(REAL_KOKORO_PKG), "pacote real Kokoro ausente")
    def test_kokoro_real_persistence(self):
        res = self._import_real(REAL_KOKORO_PKG)
        sc = res.scenes[0]
        self.assertEqual(sc.narration_tail_hold_ms, 488)
        back, _ = self._persist_cycle(sc)
        n = back.scenes[0].narration
        self.assertEqual(n["scene_id"], "kokoro-process-real")
        self.assertEqual(n["tail_hold_ms"], 488)
        for s in n["timing"]["segments"]:
            self.assertNotIn("words", s)  # nunca fabrica words
        self.assertEqual(n["attachment"]["audio_sha256"],
                         _sha256_file(back.scenes[0].resolved_audio_path))


class TestSaveAs(NarrationPersistenceFixture):
    """Save-as: áudio copiado para assets do novo projeto; metadata segue."""

    def test_save_as_narration_follows_copy(self):
        """
        Fluxo real de save-as: asset local do projeto de origem é
        copiado para o novo projeto e a narração continua verificando
        contra os BYTES copiados (identidade por conteúdo, não por path).
        """
        from slide_project.io import copy_project_local_assets
        import slide_project.io as sp_io

        entry, info = self._add_scene("scene-001", audio_dur=1.0)
        res = self._import([entry])
        sc = res.scenes[0]

        projects_dir = os.path.join(self.tmpdir, "projects-sa")
        src_pid, dst_pid = "srcproj1", "dstproj1"
        src_dir = os.path.join(projects_dir, src_pid)
        assets_dir = os.path.join(src_dir, "assets")
        os.makedirs(assets_dir)
        # áudio passa a ser asset local do projeto de origem
        local_audio = os.path.join(assets_dir, "voice.wav")
        shutil.copy2(sc.narration_audio_path, local_audio)

        with mock.patch.object(sp_io, "PROJECTS_DIR", projects_dir):
            # Save-as real: o cliente reenvia os paths ABSOLUTOS
            # resolvidos do projeto de origem + narração embedded;
            # copy_project_local_assets copia o asset do dir de origem.
            project = project_from_client(self._save_payload([{
                "id": "sc1", "order": 1,
                "video_path": sc.imported_video_path,
                "audio_source": "imported",
                "audio_path": local_audio,
                "audio_filename": "voice.wav",
                "narration": _narration_block(
                    "scene-001", info["timing"], info["attach"],
                    tail_hold_ms=321),
            }], pid=dst_pid))
            self.assertIsNotNone(project.scenes[0].narration)
            copy_project_local_assets(project, src_pid)
            manifest = save_project(project)

        back = load_project(manifest)
        resolve_project_assets(back)
        n = back.scenes[0].narration
        self.assertIsNotNone(n)
        self.assertEqual(n["tail_hold_ms"], 321)
        # ref re-apontada para a cópia no novo projeto; identidade por bytes
        new_audio = back.scenes[0].resolved_audio_path
        self.assertNotEqual(new_audio, local_audio)
        self.assertEqual(n["attachment"]["audio_sha256"],
                         _sha256_file(new_audio))
        self.assertTrue(os.path.isfile(new_audio))


class TestV2EndpointDescriptor(NarrationPersistenceFixture):
    """Endpoint /api/slide-video/import-scene-package: descritor v2
    com lead/tail no JSON de resposta."""

    def test_descriptor_includes_lead_tail(self):
        import io
        entry, _ = self._add_scene(
            "scene-001", audio_dur=1.0, tail_hold_ms=499)
        self._write_manifest([entry])

        # Multipart real do endpoint: manifest + video_0/video_path_0
        # + extra_i/extra_path_i para recursos sob narration/.
        manifest_path = os.path.join(self._pkg, MANIFEST_NAME)
        data = {
            "manifest": (io.BytesIO(
                open(manifest_path, "rb").read()), "manifest.json"),
            "video_count": "1",
            "video_0": (io.BytesIO(open(
                os.path.join(self._pkg, "scenes", "scene-001.mp4"),
                "rb").read()), "scene-001.mp4"),
            "video_path_0": "scenes/scene-001.mp4",
            "extra_count": "3",
        }
        for i, rel in enumerate((
                "narration/scene-001.audio.wav",
                "narration/scene-001.timing.json",
                "narration/scene-001.attachment.json")):
            with open(os.path.join(self._pkg, rel), "rb") as fh:
                payload = fh.read()
            data[f"extra_{i}"] = (io.BytesIO(payload), os.path.basename(rel))
            data[f"extra_path_{i}"] = rel

        import app_desktop
        tmp = tempfile.mkdtemp(dir=self.tmpdir)
        uploads = os.path.join(self.user_data, "uploads")
        with mock.patch.object(app_desktop, "TEMP_DIR", tmp), \
                mock.patch.object(app_desktop, "UPLOADS_DIR", uploads):
            client = app_desktop.app.test_client()
            resp = client.post(
                "/api/slide-video/import-scene-package",
                data=data, content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 200, resp.get_json())
        scene = resp.get_json()["scenes"][0]
        self.assertEqual(scene["narration"]["tail_hold_ms"], 499)
        self.assertEqual(scene["narration"]["lead_in_ms"], 0)
        self.assertIn("timing_path", scene["narration"])


if __name__ == "__main__":
    unittest.main()
