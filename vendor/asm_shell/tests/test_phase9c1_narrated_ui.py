"""
Fase 9C1 — Narrated Project UI.

Cobre:
- novo endpoint POST /api/slide-video/preview-scene-video (stream seguro
  do MP4 da cena, mesmas raízes do preview de áudio);
- resposta do /import-scene-package v2 com bloco narration + narration_info
  neutro (idioma, duração, precisão, segmentos — sem paths/SHAs/provider);
- regressão v1: resposta sem narration;
- markers do template: badge de narração, info neutra, prévia de vídeo
  sincronizada (lead_in/seek/pause), exclusão de cena, limpeza de
  narração ao trocar fonte, single-flight do render, labels PT-BR;
- neutralidade: nenhum seletor de provider, SceneSpec, LLM ou TTS novo.
"""

import hashlib
import io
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

import app_desktop  # noqa: E402
from app_desktop import app  # noqa: E402
from config.settings import UPLOADS_DIR  # noqa: E402
from slide_render.media_probe import probe_media  # noqa: E402
from utils.ffmpeg_resolver import get_ffmpeg_path  # noqa: E402

TEMPLATE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "templates", "videos_de_slides.html")


def _html():
    with open(TEMPLATE, encoding="utf-8") as fh:
        return fh.read()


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


def _gen_video(path, duration=1.0):
    ffmpeg = get_ffmpeg_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cmd = [
        ffmpeg, "-y", "-f", "lavfi", "-i",
        f"testsrc=duration={duration}:size=640x360:rate=30:decimals=2",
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


def _gen_audio_only_mp4(path, duration=0.5):
    ffmpeg = get_ffmpeg_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cmd = [
        ffmpeg, "-y", "-f", "lavfi", "-i",
        f"sine=frequency=330:duration={duration}",
        "-c:a", "aac", path,
    ]
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg mp4 fixture failed: {proc.stderr.decode()}")
    return path


def _timing_doc(scene_id, duration_ms, with_words=False, language="en-US"):
    seg = {"id": "seg-1", "start_ms": 0, "end_ms": duration_ms,
           "text": "Hello world"}
    if with_words:
        half = max(1, duration_ms // 2)
        seg["words"] = [
            {"text": "Hello", "start_ms": 0, "end_ms": half},
            {"text": "world", "start_ms": half, "end_ms": duration_ms},
        ]
    return {
        "format": "ASMNarrationTiming",
        "version": 1,
        "scene_id": scene_id,
        "duration_ms": duration_ms,
        "language": language,
        "source": "tts",
        "segments": [seg],
    }


def _attachment_doc(scene_id, timing, audio_path):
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


# ─────────────────────────────────────────────
# POST /api/slide-video/preview-scene-video
# ─────────────────────────────────────────────

class TestSceneVideoPreviewEndpoint(unittest.TestCase):
    """Mesmas raízes seguras do preview de áudio (UPLOADS_DIR + projeto)."""

    ENDPOINT = "/api/slide-video/preview-scene-video"

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_p9c1_vid_")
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
        cls.video_dir = os.path.join(UPLOADS_DIR, "scene_packages", "p9c1")
        os.makedirs(cls.video_dir, exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        for p in cls._patches:
            p.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)
        shutil.rmtree(cls.video_dir, ignore_errors=True)

    def _video_in_uploads(self, tag="v"):
        path = os.path.join(self.video_dir, f"p9c1_{tag}_{uuid.uuid4().hex}.mp4")
        _gen_video(path, 0.5)
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
        return path

    def _post(self, project_id=None, asset_path=None):
        return self.client.post(self.ENDPOINT,
                                json={"project_id": project_id,
                                      "asset_path": asset_path})

    def test_01_missing_asset_path(self):
        self.assertEqual(self._post(asset_path=None).status_code, 400)
        self.assertEqual(self._post(asset_path="   ").status_code, 400)

    def test_02_traversal_rejected(self):
        for p in ("../x.mp4", "..\\x.mp4", "scene_packages/../../etc/x.mp4"):
            self.assertEqual(self._post(asset_path=p).status_code, 400, p)

    def test_03_external_absolute_rejected(self):
        ext = os.path.join(self.tmp, "outside.mp4")
        _gen_video(ext, 0.5)
        self.assertEqual(self._post(asset_path=ext).status_code, 400)

    def test_04_unc_rejected(self):
        self.assertEqual(
            self._post(asset_path="\\\\server\\share\\a.mp4").status_code, 400)

    def test_05_invalid_extension_rejected(self):
        wav = os.path.join(self.video_dir, f"p9c1_aud_{uuid.uuid4().hex}.wav")
        _gen_wav(wav, 0.5)
        self.addCleanup(lambda: os.path.exists(wav) and os.remove(wav))
        self.assertEqual(self._post(asset_path=wav).status_code, 400)

    def test_06_no_video_stream_rejected(self):
        mp4 = os.path.join(self.video_dir, f"p9c1_novid_{uuid.uuid4().hex}.mp4")
        _gen_audio_only_mp4(mp4)
        self.addCleanup(lambda: os.path.exists(mp4) and os.remove(mp4))
        r = self._post(asset_path=mp4)
        self.assertEqual(r.status_code, 400)
        self.assertIn("vídeo", r.get_json()["error"].lower())

    def test_07_invalid_project_id_rejected(self):
        vid = self._video_in_uploads("pid")
        self.assertEqual(
            self._post(project_id="../evil", asset_path=vid).status_code, 400)
        self.assertEqual(
            self._post(project_id="a/b", asset_path=vid).status_code, 400)

    def test_08_fresh_upload_ok(self):
        vid = self._video_in_uploads("fresh")
        r = self._post(asset_path=vid)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.mimetype, "video/mp4")
        self.assertEqual(r.data, open(vid, "rb").read())

    def test_09_saved_project_asset_ok(self):
        pid = uuid.uuid4().hex
        assets = os.path.join(self.projects_dir, pid, "assets")
        os.makedirs(assets)
        vid = os.path.join(assets, "scene.mp4")
        _gen_video(vid, 0.5)
        r = self._post(project_id=pid, asset_path=vid)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data, open(vid, "rb").read())

    def test_10_cross_project_rejected(self):
        other = uuid.uuid4().hex
        mine = uuid.uuid4().hex
        os.makedirs(os.path.join(self.projects_dir, other, "assets"))
        os.makedirs(os.path.join(self.projects_dir, mine))
        vid = os.path.join(self.projects_dir, other, "assets", "x.mp4")
        _gen_video(vid, 0.5)
        self.assertEqual(
            self._post(project_id=mine, asset_path=vid).status_code, 400)
        self.assertEqual(
            self._post(project_id=None, asset_path=vid).status_code, 400)


# ─────────────────────────────────────────────
# /import-scene-package v2 — narration + narration_info
# ─────────────────────────────────────────────

class TestV2ImportNarrationFields(unittest.TestCase):
    """O endpoint devolve, por cena narrada, o descritor narration
    (paths do staging copiado) + narration_info neutro para a UI."""

    ENDPOINT = "/api/slide-video/import-scene-package"

    @classmethod
    def setUpClass(cls):
        cls.client = app.test_client()
        app.testing = True

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="asp9c1-")
        self.pkg = os.path.join(self.tmp, "pkg")
        self.uploads = os.path.join(self.tmp, "uploads")
        self.temp = os.path.join(self.tmp, "temp")
        os.makedirs(os.path.join(self.pkg, "scenes"))
        os.makedirs(os.path.join(self.pkg, "narration"))
        os.makedirs(self.uploads)
        os.makedirs(self.temp)
        self._p1 = mock.patch.object(app_desktop, "UPLOADS_DIR", self.uploads)
        self._p2 = mock.patch.object(app_desktop, "TEMP_DIR", self.temp)
        self._p1.start()
        self._p2.start()

    def tearDown(self):
        self._p1.stop()
        self._p2.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _add_scene(self, scene_id, narrate=True, with_words=False,
                   language="en-US", lead_in=0, tail_hold=0):
        stem = scene_id
        video_rel = f"scenes/{stem}.mp4"
        entry = {"id": scene_id, "video": video_rel}
        extras = []
        if narrate:
            audio_rel = f"narration/{stem}.audio.wav"
            timing_rel = f"narration/{stem}.timing.json"
            attach_rel = f"narration/{stem}.attachment.json"
            audio_abs = _gen_wav(
                os.path.join(self.pkg, audio_rel), duration=1.0)
            timing = _timing_doc(
                scene_id,
                int(probe_media(audio_abs)["audio_duration_sec"] * 1000 + 0.5),
                with_words=with_words, language=language)
            attach = _attachment_doc(scene_id, timing, audio_abs)
            _gen_video(os.path.join(self.pkg, video_rel),
                       duration=1.0 + (lead_in + tail_hold) / 1000.0)
            timing_abs = os.path.join(self.pkg, timing_rel)
            attach_abs = os.path.join(self.pkg, attach_rel)
            with open(timing_abs, "w", encoding="utf-8") as f:
                json.dump(timing, f)
            with open(attach_abs, "w", encoding="utf-8") as f:
                json.dump(attach, f)
            narr = {"audio": audio_rel, "timing": timing_rel,
                    "attachment": attach_rel}
            if lead_in:
                narr["lead_in_ms"] = lead_in
            if tail_hold:
                narr["tail_hold_ms"] = tail_hold
            entry["narration"] = narr
            extras = [audio_abs, timing_abs, attach_abs]
        else:
            _gen_video(os.path.join(self.pkg, video_rel), duration=1.0)
        return entry, video_rel, extras

    def _post_package(self, manifest, videos, extras):
        """videos: [(abs_path, rel)]; extras: [(abs_path, rel)]."""
        data = {"manifest": (io.BytesIO(
                    json.dumps(manifest).encode("utf-8")), "manifest.json"),
                "video_count": str(len(videos)),
                "extra_count": str(len(extras))}
        for i, (local, rel) in enumerate(videos):
            with open(local, "rb") as fh:
                data[f"video_{i}"] = (io.BytesIO(fh.read()), rel)
            data[f"video_path_{i}"] = rel
        for i, (local, rel) in enumerate(extras):
            with open(local, "rb") as fh:
                data[f"extra_{i}"] = (io.BytesIO(fh.read()), rel)
            data[f"extra_path_{i}"] = rel
        return self.client.post(self.ENDPOINT,
                                content_type="multipart/form-data", data=data)

    def test_11_v2_narrated_scene_fields(self):
        e1, v1, x1 = self._add_scene("narr-a", with_words=True,
                                   language="pt-BR", lead_in=400,
                                   tail_hold=300)
        e2, v2, _ = self._add_scene("vis-b", narrate=False)
        manifest = {"format": "AnimatedScenePackage", "version": 2,
                    "producer": "test-fixture", "scenes": [e1, e2]}
        videos = [
            (os.path.join(self.pkg, v1), v1),
            (os.path.join(self.pkg, v2), v2),
        ]
        extras = [(x1[0], e1["narration"]["audio"]),
                  (x1[1], e1["narration"]["timing"]),
                  (x1[2], e1["narration"]["attachment"])]
        resp = self._post_package(manifest, videos, extras)
        self.assertEqual(resp.status_code, 200, resp.get_json())
        payload = resp.get_json()
        self.assertEqual(payload["version"], 2)
        narr, visual = payload["scenes"]

        # Descritor para bind no save/render (paths do staging importado)
        self.assertIn("narration", narr)
        self.assertTrue(os.path.isfile(narr["narration"]["audio_path"]))
        self.assertTrue(os.path.isfile(narr["narration"]["timing_path"]))
        self.assertTrue(os.path.isfile(narr["narration"]["attachment_path"]))
        self.assertEqual(narr["narration"]["lead_in_ms"], 400)
        self.assertEqual(narr["narration"]["tail_hold_ms"], 300)

        # narration_info: metadados neutros — sem paths nem SHAs
        info = narr["narration_info"]
        self.assertEqual(info["language"], "pt-BR")
        self.assertGreater(info["duration_ms"], 0)
        self.assertEqual(info["segment_count"], 1)
        self.assertTrue(info["has_word_timing"])
        self.assertEqual(info["lead_in_ms"], 400)
        self.assertEqual(info["tail_hold_ms"], 300)
        info_str = json.dumps(info)
        self.assertNotIn("sha256", info_str)
        self.assertNotIn(self.pkg, info_str)
        self.assertNotIn("path", info_str)

        # Cena visual-only: sem narration, sem narration_info
        self.assertNotIn("narration", visual)
        self.assertNotIn("narration_info", visual)

    def test_12_segment_only_timing_flag(self):
        e1, v1, x1 = self._add_scene("narr-seg", with_words=False)
        manifest = {"format": "AnimatedScenePackage", "version": 2,
                    "scenes": [e1]}
        videos = [(os.path.join(self.pkg, v1), v1)]
        extras = [(x1[0], e1["narration"]["audio"]),
                  (x1[1], e1["narration"]["timing"]),
                  (x1[2], e1["narration"]["attachment"])]
        resp = self._post_package(manifest, videos, extras)
        self.assertEqual(resp.status_code, 200, resp.get_json())
        info = resp.get_json()["scenes"][0]["narration_info"]
        self.assertFalse(info["has_word_timing"])
        self.assertEqual(info["segment_count"], 1)

    def test_13_v1_response_unchanged(self):
        _gen_video(os.path.join(self.pkg, "scenes", "a.mp4"), 0.5)
        manifest = {"format": "AnimatedScenePackage", "version": 1,
                    "scenes": [{"id": "s1", "video": "scenes/a.mp4"}]}
        videos = [(os.path.join(self.pkg, "scenes", "a.mp4"), "scenes/a.mp4")]
        resp = self._post_package(manifest, videos, [])
        self.assertEqual(resp.status_code, 200, resp.get_json())
        sc = resp.get_json()["scenes"][0]
        self.assertNotIn("narration", sc)
        self.assertNotIn("narration_info", sc)

    def test_14_malformed_v2_missing_extra_rejected(self):
        """Manifest v2 referencia narração que o upload não enviou —
        nenhuma cena parcial é devolvida."""
        e1, v1, _ = self._add_scene("narr-x", with_words=False)
        manifest = {"format": "AnimatedScenePackage", "version": 2,
                    "scenes": [e1]}
        videos = [(os.path.join(self.pkg, v1), v1)]
        resp = self._post_package(manifest, videos, [])
        self.assertEqual(resp.status_code, 400)
        err = resp.get_json()["error"]
        # Erro sanitizado: sem path absoluto do staging/usuário
        self.assertNotRegex(err, r"[A-Za-z]:[\\/]")


# ─────────────────────────────────────────────
# Markers do template (UI estática)
# ─────────────────────────────────────────────

class TestNarratedUiMarkers(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.html = _html()

    def test_20_narrated_badge_and_info(self):
        self.assertIn('class="narr-badge hidden"', self.html)
        self.assertIn('narrBadge_${idx}', self.html)
        self.assertIn('Narração', self.html)
        self.assertIn('id="narrInfo_${idx}"', self.html)
        # .hidden deve vencer .narr-badge (display:inline-block) — regra
        # dedicada evita badge visível em cena visual-only.
        self.assertIn(".narr-badge.hidden", self.html)
        # info é aplicada via textContent — nunca innerHTML com dados do pacote
        self.assertIn("ninfo.textContent = (s && s.narration) ? _narrationInfoText(s)",
                      self.html)

    def test_21_neutral_metadata_labels_ptbr(self):
        for label in ("Narração importada", "Precisão por palavra",
                      "Precisão por segmento", "segmento"):
            self.assertIn(label, self.html)
        # provider/jargão interno fora da UI normal
        # ("SceneSpec"/"SyncPlan" viraram vocabulário legítimo da UI na 9C2:
        #  o painel de geração tem picker de spec; o que segue proibido é
        #  jargão de contrato interno e hash)
        for banned in ("NarrationTiming", "NarrationAudioAttachment",
                       "SHA-256", "SyncPlan"):
            self.assertNotIn(banned, self.html)

    def test_22_video_preview_elements(self):
        self.assertIn('id="watchBtn_${idx}"', self.html)
        self.assertIn('id="videoWrap_${idx}"', self.html)
        self.assertIn('id="videoEl_${idx}"', self.html)
        self.assertIn("onclick=\"toggleVideoPreview(${idx})\"", self.html)
        self.assertIn("<video", self.html)

    def test_23_video_preview_endpoint_and_abort(self):
        m = re.search(
            r"fetch\('/api/slide-video/preview-scene-video'.*?"
            r"signal: req\.controller\.signal", self.html, re.S)
        self.assertIsNotNone(m)

    def test_24_narrated_video_preview_fetches_narration(self):
        m = re.search(r"window\.toggleVideoPreview = async \(idx\).*?\n    \};",
                      self.html, re.S)
        self.assertIsNotNone(m)
        body = m.group(0)
        self.assertIn("s.narration", body)
        self.assertIn("preview-imported-audio", body)
        self.assertIn("s.imported_audio_path", body)
        # resposta stale revoga ambos os blobs
        self.assertGreaterEqual(body.count("isPreviewRequestCurrent(req)"), 2)
        self.assertIn("URL.revokeObjectURL(videoUrl)", body)

    def test_25_narration_sync_lead_in(self):
        m = re.search(r"function _playSceneVideoPreview\(.*?\n    \}",
                      self.html, re.S)
        self.assertIsNotNone(m)
        body = m.group(0)
        self.assertIn("video.currentTime - narrTiming.leadSec", body)
        for ev in ("'play'", "'timeupdate'", "'seeked'", "'pause'", "'ended'"):
            self.assertIn(ev, body)
        # vídeo mudo exceto áudio original
        self.assertIn("video.muted", body)

    def test_26_preview_cleanup_integrations(self):
        inv = re.search(r"window\.invalidateScenePreviewContext = \(\) => \{(.*?)\};",
                        self.html, re.S)
        self.assertIsNotNone(inv)
        self.assertIn("stopSceneVideoPreview()", inv.group(1))
        invs = re.search(r"function invalidatePreviewForScene\(sceneId\) \{(.*?)\n    \}",
                         self.html, re.S)
        self.assertIsNotNone(invs)
        self.assertIn("stopSceneVideoPreview()", invs.group(1))
        tgl = re.search(r"window\.toggleScenePreview = async \(idx\).*?\n    \};",
                        self.html, re.S)
        self.assertIsNotNone(tgl)
        self.assertIn("stopSceneVideoPreview()", tgl.group(0))

    def test_27_scene_delete_stops_preview(self):
        m = re.search(r"window\.deleteScene = \(idx\).*?\n    \};",
                      self.html, re.S)
        self.assertIsNotNone(m)
        body = m.group(0)
        self.assertIn("invalidatePreviewForScene(s.id)", body)
        self.assertIn("scenes.splice(idx, 1)", body)
        # botão acessível no card
        self.assertIn('onclick="deleteScene(${idx})"', self.html)
        self.assertIn('aria-label="Excluir a cena"', self.html)

    def test_28_package_import_sends_extras(self):
        m = re.search(r"async function doPackageImport\(files\).*?\n    \}",
                      self.html, re.S)
        self.assertIsNotNone(m)
        body = m.group(0)
        for field in ("extra_count", "extra_${i}", "extra_path_${i}",
                      "narration"):
            self.assertIn(field, body)

    def test_29_narrated_import_maps_import_source(self):
        m = re.search(r"function _applyNarratedImport\(s\).*?\n    \}",
                      self.html, re.S)
        self.assertIsNotNone(m)
        body = m.group(0)
        self.assertIn("s.audio_source = 'import'", body)
        self.assertIn("s.narration.audio_path", body)

    def test_30_narration_cleared_on_source_or_audio_change(self):
        # troca de fonte fora de 'import' desvincula a narração
        m = re.search(r"e\.target\.value !== 'import'.*?s\.narration = null",
                      self.html, re.S)
        self.assertIsNotNone(m)
        # remover/substituir áudio importado também desvincula
        rm = re.search(r"window\.removeImportedAudio = \(idx\).*?\n    \};",
                       self.html, re.S)
        self.assertIsNotNone(rm)
        self.assertIn("s.narration = null", rm.group(0))
        up = re.search(r"window\.uploadAudio = async \(idx\).*?\n    \};",
                       self.html, re.S)
        self.assertIsNotNone(up)
        self.assertIn("currentScene.narration = null", up.group(0))

    def test_31_apply_project_restores_narration_info(self):
        self.assertIn("narration_info: _narrationInfoFromBlock(s.narration)",
                      self.html)
        self.assertIn("narration: s.narration || null", self.html)

    def test_32_render_payload_echoes_narration(self):
        self.assertIn("if (s.narration) scene.narration = s.narration;",
                      self.html)

    def test_33_project_payload_keeps_narration(self):
        m = re.search(r"function collectProjectPayload\(\).*?\n    \}",
                      self.html, re.S)
        self.assertIsNotNone(m)
        self.assertIn("narration: s.narration || null", m.group(0))
        # narration_info é derivado para a UI — nunca serializado
        self.assertNotIn("narration_info", m.group(0))

    def test_34_caption_controls_mapped_to_render(self):
        m = re.search(r"settings: \{(.*?)\}", self.html, re.S)
        self.assertIsNotNone(m)
        body = m.group(0)
        for f in ("subtitles_enabled", "subtitle_position",
                  "subtitle_size", "subtitle_background"):
            self.assertIn(f, body)

    def test_35_render_single_flight(self):
        self.assertIn("$('renderBtn').disabled = true;", self.html)
        self.assertIn("$('renderBtn').disabled = false;", self.html)

    def test_36_no_provider_or_llm_ui(self):
        # 9C2 adicionou painel de geração com provider/SceneSpec — o que
        # segue proibido é LLM/storyboard (não há IA generativa na UI)
        for banned in ("storyboard", "openai", "gemini", "claude"):
            self.assertNotIn(banned, self.html.lower())

    def test_37_audio_only_preview_uses_project_owned_path(self):
        m = re.search(r"async function _previewImported\(idx, s\).*?\n    \}",
                      self.html, re.S)
        self.assertIsNotNone(m)
        body = m.group(0)
        self.assertIn("asset_path: s.imported_audio_path", body)
        self.assertIn("project_id: req.projectId", body)


if __name__ == "__main__":
    unittest.main()
