"""
Testes da Fase 7 — Interface de Cenas: drag-and-drop + preview de áudio.

Cobre:
- hardening do endpoint legado POST /preview_audio (TTS);
- novo endpoint POST /api/slide-video/preview-imported-audio (stream seguro);
- persistência de ordem Save/Open/Save As;
- schema_version == 4 (v4 introduzido na Fase 8);
- render order real com cenas coloridas;
- marcadores estruturais do template (handle, fallback ↑↓, player singleton).

Interações de browser (drag real, player, XSS) ficam no E2E Playwright
em D:\\AnimatedSlidesMaker-Test-Artifacts\\phase7\\.
"""

import io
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

from app_desktop import app, PREVIEW_AUDIO_DIR
from config.settings import UPLOADS_DIR
from slide_project.validator import MAX_NARRATION_LEN, MAX_VOICE_LEN
from utils.ffmpeg_resolver import get_ffmpeg_path


def _gen_video(path: str, duration: float = 1.0, color: str = None):
    """Gera MP4 de teste (testsrc ou cor sólida)."""
    ffmpeg = get_ffmpeg_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    src = f"color={color}:size=320x180:duration={duration}:rate=30" if color \
        else f"testsrc=duration={duration}:size=320x180:rate=30:decimals=2"
    proc = subprocess.run(
        [ffmpeg, "-y", "-f", "lavfi", "-i", src,
         "-pix_fmt", "yuv420p", "-c:v", "libx264", "-t", str(duration), path],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg fixture failed: {proc.stderr.decode()}")
    return path


def _gen_audio(path: str, duration: float = 0.5, freq: int = 440):
    """Gera arquivo de áudio real (sine wave)."""
    ffmpeg = get_ffmpeg_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    proc = subprocess.run(
        [ffmpeg, "-y", "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={duration}",
         path],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg audio fixture failed: {proc.stderr.decode()}")
    return path


def _dominant_color(video: str, t: float):
    """Retorna o pixel central do frame em t (r, g, b)."""
    ffmpeg = get_ffmpeg_path()
    proc = subprocess.run(
        [ffmpeg, "-ss", str(t), "-i", video, "-frames:v", "1",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60)
    data = proc.stdout
    w, h = 1920, 1080
    off = (h // 2) * w * 3 + (w // 2) * 3
    return data[off], data[off + 1], data[off + 2]


async def _fake_tts(text, voice, out_path):
    """Substituto determinístico de generate_tts_audio (sem rede)."""
    with open(out_path, "wb") as f:
        f.write(b"ID3" + f"::{voice}::{text[:32]}".encode("utf-8", "replace"))


# ─────────────────────────────────────────────
# Estrutura do template (marcadores estáticos)
# ─────────────────────────────────────────────

class TestTemplateStructure(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.html = open(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "templates", "videos_de_slides.html"),
            encoding="utf-8").read()

    def test_01_drag_handle_present(self):
        self.assertIn('class="drag-handle"', self.html)
        self.assertIn('draggable="true"', self.html)
        self.assertIn("aria-label", self.html)

    def test_02_drag_uses_scene_id_identity(self):
        self.assertIn("draggedSceneId", self.html)
        self.assertIn("scenes.findIndex(sc => sc.id === draggedSceneId)", self.html)
        self.assertIn("scenes.splice", self.html)

    def test_03_drop_before_after_midpoint(self):
        self.assertIn("drag-over-before", self.html)
        self.assertIn("drag-over-after", self.html)
        self.assertIn("r.top + r.height / 2", self.html)

    def test_04_move_buttons_fallback_kept(self):
        self.assertIn("window.moveScene = (idx, delta)", self.html)
        self.assertIn("moveScene(${idx}, -1)", self.html)
        self.assertIn("moveScene(${idx}, 1)", self.html)

    def test_05_no_external_dnd_library(self):
        for lib in ("sortable", "react", "vue", "jquery.ui", "draggable.js"):
            self.assertNotIn(lib, self.html.lower())

    def test_06_preview_button_and_hint_per_scene(self):
        self.assertIn('id="previewBtn_${idx}"', self.html)
        self.assertIn('id="previewHint_${idx}"', self.html)
        self.assertIn("toggleScenePreview(${idx})", self.html)

    def test_07_player_singleton_state(self):
        for name in ("scenePreviewAudio", "scenePreviewBlobUrl",
                     "activePreviewSceneId", "previewLoadingSceneId",
                     "stopSceneAudioPreview", "updatePreviewControls"):
            self.assertIn(name, self.html)

    def test_08_preview_does_not_mark_dirty(self):
        # O handler de preview não pode chamar markDirty diretamente.
        m = re.search(r"toggleScenePreview = async.*?\n    \};", self.html, re.S)
        self.assertIsNotNone(m)
        self.assertNotIn("markDirty", m.group(0))

    def test_09_preview_never_in_payload(self):
        # collectProjectPayload não referencia nada de preview.
        m = re.search(r"function collectProjectPayload\(\).*?\n    \}", self.html, re.S)
        self.assertIsNotNone(m)
        self.assertNotIn("preview", m.group(0).lower())

    def test_10_blob_url_revoked(self):
        self.assertIn("URL.revokeObjectURL", self.html)
        self.assertIn("URL.createObjectURL", self.html)

    def test_11_only_handle_is_draggable(self):
        # draggable só no handle — textarea/selects não devem ser arrastáveis.
        self.assertEqual(self.html.count('draggable="true"'), 1)


# ─────────────────────────────────────────────
# POST /preview_audio — hardening TTS
# ─────────────────────────────────────────────

class TestPreviewTtsEndpoint(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.client = app.test_client()
        app.testing = True

    def test_12_empty_text_rejected(self):
        r = self.client.post("/preview_audio", json={"text": "", "voice": "v"})
        self.assertEqual(r.status_code, 400)

    def test_13_whitespace_text_rejected(self):
        r = self.client.post("/preview_audio", json={"text": "   \n\t ", "voice": "v"})
        self.assertEqual(r.status_code, 400)

    def test_14_non_string_text_rejected(self):
        r = self.client.post("/preview_audio", json={"text": 12345, "voice": "v"})
        self.assertEqual(r.status_code, 400)

    def test_15_text_too_long_rejected(self):
        r = self.client.post("/preview_audio",
                             json={"text": "x" * (MAX_NARRATION_LEN + 1), "voice": "v"})
        self.assertEqual(r.status_code, 400)

    def test_16_non_string_voice_rejected(self):
        r = self.client.post("/preview_audio", json={"text": "oi", "voice": 123})
        self.assertEqual(r.status_code, 400)

    def test_17_voice_too_long_rejected(self):
        r = self.client.post("/preview_audio",
                             json={"text": "oi", "voice": "v" * (MAX_VOICE_LEN + 1)})
        self.assertEqual(r.status_code, 400)

    def test_18_success_returns_url_and_serves_file(self):
        with mock.patch("engine.audio.generate_tts_audio", _fake_tts):
            r = self.client.post("/preview_audio",
                                 json={"text": "Olá mundo", "voice": "pt-BR-AntonioNeural"})
        self.assertEqual(r.status_code, 200)
        url = r.get_json()["url"]
        self.assertIn("preview_", url)
        self.assertTrue(url.endswith(".mp3"))
        g = self.client.get(url)
        self.assertEqual(g.status_code, 200)
        self.assertEqual(g.mimetype, "audio/mpeg")
        self.assertIn(b"pt-BR-AntonioNeural", g.data)

    def test_19_current_text_and_voice_passed_to_generator(self):
        captured = {}

        async def spy(text, voice, out):
            captured["text"] = text
            captured["voice"] = voice
            with open(out, "wb") as f:
                f.write(b"ID3")

        with mock.patch("engine.audio.generate_tts_audio", spy):
            r = self.client.post("/preview_audio",
                                 json={"text": "texto atual do form",
                                       "voice": "pt-PT-RaquelNeural"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(captured["text"], "texto atual do form")
        self.assertEqual(captured["voice"], "pt-PT-RaquelNeural")

    def test_20_voice_defaults_when_absent(self):
        captured = {}

        async def spy(text, voice, out):
            captured["voice"] = voice
            with open(out, "wb") as f:
                f.write(b"ID3")

        with mock.patch("engine.audio.generate_tts_audio", spy):
            r = self.client.post("/preview_audio", json={"text": "oi"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(captured["voice"], "pt-BR-FranciscaNeural")

    def test_21_traversal_file_serving_rejected(self):
        self.assertEqual(self.client.get("/preview_audio_file/..%2F..%2Fetc").status_code, 404)
        self.assertEqual(self.client.get("/preview_audio_file/notpreview.mp3").status_code, 404)
        self.assertEqual(self.client.get("/preview_audio_file/preview_x.txt").status_code, 404)
        self.assertEqual(self.client.get("/preview_audio_file/preview_missing.mp3").status_code, 404)

    def test_22_cleanup_removes_old_keeps_fresh(self):
        old = os.path.join(PREVIEW_AUDIO_DIR, f"preview_{uuid.uuid4().hex}.mp3")
        new = os.path.join(PREVIEW_AUDIO_DIR, f"preview_{uuid.uuid4().hex}.mp3")
        other = os.path.join(PREVIEW_AUDIO_DIR, f"keep_{uuid.uuid4().hex}.mp3")
        for p in (old, new, other):
            with open(p, "wb") as f:
                f.write(b"ID3")
        old_mtime = time.time() - 25 * 3600
        os.utime(old, (old_mtime, old_mtime))
        try:
            from app_desktop import _cleanup_old_preview_audio_files
            _cleanup_old_preview_audio_files(max_age_seconds=24 * 3600)
            self.assertFalse(os.path.exists(old))
            self.assertTrue(os.path.exists(new))
            self.assertTrue(os.path.exists(other))  # prefixo fora do escopo é ignorado
        finally:
            for p in (old, new, other):
                if os.path.exists(p):
                    os.remove(p)


# ─────────────────────────────────────────────
# POST /api/slide-video/preview-imported-audio
# ─────────────────────────────────────────────

class TestImportedAudioPreview(unittest.TestCase):
    """PROJECTS_DIR redirecionado — padrão _EndpointBase da Fase 4."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_p7_imp_")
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
        cls.audio_dir = os.path.join(UPLOADS_DIR, "slide_audio")
        os.makedirs(cls.audio_dir, exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        for p in cls._patches:
            p.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _audio_in_uploads(self, tag="a", ext="wav"):
        path = os.path.join(self.audio_dir, f"p7_{tag}_{uuid.uuid4().hex}.{ext}")
        _gen_audio(path)
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
        return path

    def _post(self, project_id=None, asset_path=None):
        return self.client.post("/api/slide-video/preview-imported-audio",
                                json={"project_id": project_id, "asset_path": asset_path})

    def test_23_missing_asset_path(self):
        self.assertEqual(self._post(asset_path=None).status_code, 400)
        self.assertEqual(self._post(asset_path="   ").status_code, 400)

    def test_24_traversal_rejected(self):
        for p in ("../x.mp3", "..\\x.mp3", "slide_audio/../../etc/passwd.mp3"):
            self.assertEqual(self._post(asset_path=p).status_code, 400, p)

    def test_25_external_absolute_rejected(self):
        ext = os.path.join(self.tmp, "outside.wav")
        _gen_audio(ext)
        self.assertEqual(self._post(asset_path=ext).status_code, 400)

    def test_26_unc_rejected(self):
        self.assertEqual(self._post(asset_path="\\\\server\\share\\a.mp3").status_code, 400)

    def test_27_invalid_extension_rejected(self):
        bad = os.path.join(self.audio_dir, f"p7_bad_{uuid.uuid4().hex}.txt")
        with open(bad, "w") as f:
            f.write("not audio")
        self.addCleanup(lambda: os.path.exists(bad) and os.remove(bad))
        self.assertEqual(self._post(asset_path=bad).status_code, 400)

    def test_28_no_audio_stream_rejected(self):
        vid = os.path.join(self.audio_dir, f"p7_noaudio_{uuid.uuid4().hex}.mp4")
        _gen_video(vid, 0.5)  # mp4 é extensão aceita, mas sem stream de áudio
        self.addCleanup(lambda: os.path.exists(vid) and os.remove(vid))
        r = self._post(asset_path=vid)
        self.assertEqual(r.status_code, 400)
        self.assertIn("áudio", r.get_json()["error"].lower())

    def test_29_invalid_project_id_rejected(self):
        audio = self._audio_in_uploads("pid")
        self.assertEqual(self._post(project_id="../evil", asset_path=audio).status_code, 400)
        self.assertEqual(self._post(project_id="a/b", asset_path=audio).status_code, 400)

    def test_30_fresh_upload_ok(self):
        audio = self._audio_in_uploads("fresh")
        r = self._post(asset_path=audio)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data, open(audio, "rb").read())

    def test_31_saved_project_asset_ok(self):
        pid = uuid.uuid4().hex
        assets = os.path.join(self.projects_dir, pid, "assets")
        os.makedirs(assets)
        audio = os.path.join(assets, "narr.wav")
        _gen_audio(audio)
        r = self._post(project_id=pid, asset_path=audio)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data, open(audio, "rb").read())

    def test_32_cross_project_rejected(self):
        other = uuid.uuid4().hex
        mine = uuid.uuid4().hex
        os.makedirs(os.path.join(self.projects_dir, other, "assets"))
        os.makedirs(os.path.join(self.projects_dir, mine))
        audio = os.path.join(self.projects_dir, other, "assets", "x.wav")
        _gen_audio(audio)
        # projeto próprio não pode ler asset de outro projeto
        self.assertEqual(self._post(project_id=mine, asset_path=audio).status_code, 400)
        # nem sem project_id (só UPLOADS_DIR seria raiz)
        self.assertEqual(self._post(project_id=None, asset_path=audio).status_code, 400)

    def test_33_response_is_audio_stream_not_url(self):
        audio = self._audio_in_uploads("mime", ext="mp3")
        r = self._post(asset_path=audio)
        self.assertEqual(r.status_code, 200)
        self.assertIn(r.mimetype, ("audio/mpeg", "application/octet-stream"))
        self.assertFalse(r.is_json)


# ─────────────────────────────────────────────
# Persistência de ordem Save/Open/Save As (v3)
# ─────────────────────────────────────────────

class TestOrderPersistence(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="asm_p7_ord_")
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
        # 4 vídeos A,B,C,D dentro de UPLOADS_DIR (raiz confiável)
        cls.videos = {}
        for tag in "abcd":
            path = os.path.join(UPLOADS_DIR, f"p7vid_{tag}_{uuid.uuid4().hex}.mp4")
            _gen_video(path, 1.0)
            cls.videos[tag] = path

    @classmethod
    def tearDownClass(cls):
        for p in cls._patches:
            p.stop()
        for path in cls.videos.values():
            if os.path.exists(path):
                os.remove(path)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _new_project(self, name):
        r = self.client.post("/api/slide-project/new", json={"name": name})
        self.assertEqual(r.status_code, 200)
        return r.get_json()["project"]["id"]

    def _payload(self, pid, order, narrations=None):
        """order = lista de tags na sequência desejada (ex.: ['d','b','a','c'])."""
        narrations = narrations or {}
        return {
            "id": pid, "name": "P7 Order",
            "settings": {"normalize_narration": True, "trim_trailing_silence": True,
                         "subtitles_enabled": False},
            "music": {"source": "none"},
            "scenes": [{
                "id": uuid.uuid4().hex, "order": i + 1,
                "video_path": self.videos[tag],
                "video_filename": os.path.basename(self.videos[tag]),
                "playback_mode": "loop", "audio_source": "tts",
                "narration_text": narrations.get(tag, f"Narração {tag.upper()}"),
                "narration_voice": "pt-BR-FranciscaNeural",
                "audio_path": None, "audio_filename": "",
                "subtitle_mode": "inherit", "subtitle_text": None,
            } for i, tag in enumerate(order)],
        }

    def _open_names(self, pid):
        r = self.client.post("/api/slide-project/open", json={"project_id": pid})
        self.assertEqual(r.status_code, 200)
        scenes = r.get_json()["project"]["scenes"]
        return [os.path.basename(s["video_path"])[6] for s in scenes], scenes

    def test_34_save_reload_preserves_order_and_narration(self):
        pid = self._new_project("P7 Ordem")
        order = ["d", "b", "a", "c"]
        narr = {"b": "Texto editado de B"}
        r = self.client.post("/api/slide-project/save",
                             json={"project": self._payload(pid, order, narr)})
        self.assertEqual(r.status_code, 200)
        names, scenes = self._open_names(pid)
        self.assertEqual(names, order)
        self.assertEqual(scenes[1]["narration_text"], "Texto editado de B")
        # IDs e refs seguem as cenas
        self.assertEqual([s["order"] for s in scenes], [1, 2, 3, 4])

    def test_35_save_as_preserves_order_and_copies_assets(self):
        pid = self._new_project("P7 SaveAs")
        order = ["c", "a", "d", "b"]
        r = self.client.post("/api/slide-project/save",
                             json={"project": self._payload(pid, order)})
        self.assertEqual(r.status_code, 200)
        r2 = self.client.post("/api/slide-project/save-as",
                              json={"project": self._payload(pid, order), "name": "P7 Fork"})
        self.assertEqual(r2.status_code, 200)
        new_id = r2.get_json()["project"]["id"]
        self.assertNotEqual(new_id, pid)
        names, scenes = self._open_names(new_id)
        self.assertEqual(names, order)
        # refs permanecem válidas e resolvíveis após o fork
        for s in scenes:
            self.assertTrue(s["video_path"])
            self.assertTrue(os.path.exists(s["video_path"]))

    def test_36_asmproj_is_v4_no_preview_refs(self):
        pid = self._new_project("P7 V3")
        self.client.post("/api/slide-project/save",
                         json={"project": self._payload(pid, ["a", "b", "c", "d"])})
        manifests = [f for f in os.listdir(os.path.join(self.projects_dir, pid))
                     if f.endswith(".asmproj")]
        self.assertTrue(manifests)
        raw = open(os.path.join(self.projects_dir, pid, manifests[0]),
                   encoding="utf-8").read()
        data = json.loads(raw)
        self.assertEqual(data.get("version"), 5)
        self.assertNotIn("preview_", raw)

    def test_37_imported_audio_saved_project_preview(self):
        """Áudio importado persiste no projeto e preview funciona após reopen."""
        audio = os.path.join(UPLOADS_DIR, "slide_audio", f"p7_sav_{uuid.uuid4().hex}.wav")
        _gen_audio(audio)
        self.addCleanup(lambda: os.path.exists(audio) and os.remove(audio))
        pid = self._new_project("P7 ImpAud")
        payload = self._payload(pid, ["a"])
        payload["scenes"][0].update({
            "audio_source": "imported",
            "audio_path": audio,
            "audio_filename": "narr.wav",
            "narration_text": None, "narration_voice": None,
        })
        r = self.client.post("/api/slide-project/save", json={"project": payload})
        self.assertEqual(r.status_code, 200)
        _, scenes = self._open_names(pid)
        saved_path = scenes[0]["audio_path"]
        self.assertTrue(saved_path)
        # preview pelo endpoint seguro com path persistido (raiz UPLOADS_DIR)
        r2 = self.client.post("/api/slide-video/preview-imported-audio",
                              json={"project_id": pid, "asset_path": saved_path})
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.data, open(saved_path, "rb").read())

    def test_38_save_as_imported_audio_preview(self):
        """Save As: áudio importado copiado → preview funciona no fork."""
        audio = os.path.join(UPLOADS_DIR, "slide_audio", f"p7_sa_{uuid.uuid4().hex}.wav")
        _gen_audio(audio)
        self.addCleanup(lambda: os.path.exists(audio) and os.remove(audio))
        pid = self._new_project("P7 ImpSA")
        payload = self._payload(pid, ["b"])
        payload["scenes"][0].update({
            "audio_source": "imported", "audio_path": audio,
            "audio_filename": "s.wav", "narration_text": None, "narration_voice": None,
        })
        self.client.post("/api/slide-project/save", json={"project": payload})
        r = self.client.post("/api/slide-project/save-as",
                             json={"project": payload, "name": "P7 ImpSA Fork"})
        self.assertEqual(r.status_code, 200)
        fork = r.get_json()["project"]
        fork_path = fork["scenes"][0]["audio_path"]
        self.assertTrue(fork_path)
        r2 = self.client.post("/api/slide-video/preview-imported-audio",
                              json={"project_id": fork["id"], "asset_path": fork_path})
        self.assertEqual(r2.status_code, 200)


# ─────────────────────────────────────────────
# Render order real (frames coloridos)
# ─────────────────────────────────────────────

class TestRenderOrder(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="asm_p7_render_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_39_render_respects_scene_order(self):
        """Cenas RGB reordenadas → frames do MP4 final confirmam a ordem."""
        from slide_render.models import VideoScene, SlideVideoRenderSettings
        from slide_render.scene_renderer import render_scene
        from slide_render.project_renderer import render_project

        colors = {"a": "red", "b": "green", "c": "blue"}
        videos = {t: _gen_video(os.path.join(self.tmp, f"{t}.mp4"), 1.0, color=c)
                  for t, c in colors.items()}
        settings = SlideVideoRenderSettings()
        # Ordem reordenada: C (azul), A (vermelho), B (verde) — sem narração
        # (narration_text=None evita TTS/rede; o que importa é a ordem visual).
        scenes = []
        for i, t in enumerate(("c", "a", "b")):
            scene = VideoScene(id=t, order=i, source_video_path=videos[t],
                               playback_mode="loop")
            render_scene(scene, os.path.join(self.tmp, f"out_{t}"), settings)
            scenes.append(scene)
        final = render_project(scenes, os.path.join(self.tmp, "final"), settings)

        def classify(rgb):
            r, g, b = rgb
            if b > r and b > g: return "c"   # azul
            if g > r and g > b: return "b"   # verde
            return "a"                        # vermelho

        from slide_render.media_probe import probe_media
        dur = probe_media(final)["duration_sec"]
        seg = dur / 3.0
        order = [classify(_dominant_color(final, seg * i + seg / 2)) for i in range(3)]
        self.assertEqual(order, ["c", "a", "b"])


# ─────────────────────────────────────────────
# Fase 7B — hardening do preview assíncrono
# (stale scene / stale project). Marcadores estruturais;
# verificação comportamental fica no browser race audit
# em D:\AnimatedSlidesMaker-Test-Artifacts\phase7-hardening\.
# ─────────────────────────────────────────────

class TestPreviewRaceHardening(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.html = open(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "templates", "videos_de_slides.html"),
            encoding="utf-8").read()

    def test_40_scene_id_lookup_helper(self):
        self.assertIn("function findSceneIndexById(sceneId)", self.html)
        self.assertIn("scenes.findIndex(sc => sc.id === sceneId)", self.html)

    def test_41_request_token_and_context_state(self):
        self.assertIn("previewContextVersion", self.html)
        self.assertIn("previewRequestSeq", self.html)
        self.assertIn("activePreviewRequest", self.html)

    def test_42_request_object_fields(self):
        m = re.search(r"const req = \{(.*?)\};", self.html, re.S)
        self.assertIsNotNone(m)
        body = m.group(1)
        for field in ("token: ++previewRequestSeq", "sceneId",
                      "projectId: project.id",
                      "contextVersion: previewContextVersion",
                      "controller: new AbortController()"):
            self.assertIn(field, body)

    def test_43_is_current_checks_all_criteria(self):
        m = re.search(r"function isPreviewRequestCurrent\(req\) \{(.*?)\}", self.html, re.S)
        self.assertIsNotNone(m)
        body = m.group(1)
        self.assertIn("activePreviewRequest === req", body)
        self.assertIn("req.contextVersion === previewContextVersion", body)
        self.assertIn("req.projectId === project.id", body)
        self.assertIn("findSceneIndexById(req.sceneId) !== -1", body)

    def test_44_stale_response_discarded_in_tts(self):
        tts = re.search(r"async function _previewTts\(.*?\n    \}", self.html, re.S)
        self.assertIsNotNone(tts)
        self.assertGreaterEqual(tts.group(0).count("isPreviewRequestCurrent(req)"), 2)

    def test_45_stale_response_discarded_in_imported(self):
        imp = re.search(r"async function _previewImported\(.*?\n    \}", self.html, re.S)
        self.assertIsNotNone(imp)
        self.assertGreaterEqual(imp.group(0).count("isPreviewRequestCurrent(req)"), 2)

    def test_46_stale_imported_blob_revoked(self):
        self.assertIn("if (!isPreviewRequestCurrent(req)) { URL.revokeObjectURL(url); return; }",
                      self.html)

    def test_47_abort_signal_in_both_fetches(self):
        tts = re.search(r"fetch\('/preview_audio'.*?signal: req\.controller\.signal",
                        self.html, re.S)
        self.assertIsNotNone(tts)
        imp = re.search(
            r"fetch\('/api/slide-video/preview-imported-audio'.*?signal: req\.controller\.signal",
            self.html, re.S)
        self.assertIsNotNone(imp)

    def test_48_invalidate_context_exists_and_used(self):
        self.assertIn("window.invalidateScenePreviewContext = () =>", self.html)
        m = re.search(r"function applyProject\(p\) \{\n(.*?)\n", self.html, re.S)
        self.assertIsNotNone(m)
        self.assertIn("invalidateScenePreviewContext();", m.group(1))
        npj = re.search(r"async function newProject\(name\) \{(.*?)\n    \}",
                        self.html, re.S)
        self.assertIsNotNone(npj)
        self.assertIn("invalidateScenePreviewContext();", npj.group(1))

    def test_49_invalidate_aborts_and_clears(self):
        m = re.search(r"window\.invalidateScenePreviewContext = \(\) => \{(.*?)\};",
                      self.html, re.S)
        self.assertIsNotNone(m)
        body = m.group(1)
        self.assertIn("previewContextVersion++", body)
        self.assertIn("controller.abort()", body)
        self.assertIn("activePreviewRequest = null", body)
        self.assertIn("previewLoadingSceneId = null", body)
        self.assertIn("stopSceneAudioPreview()", body)

    def test_50_play_resolves_scene_by_id(self):
        m = re.search(r"function _playScenePreview\(req, url, isBlob\) \{(.*?)\n    \}",
                      self.html, re.S)
        self.assertIsNotNone(m)
        body = m.group(1)
        self.assertIn("findSceneIndexById(req.sceneId)", body)
        self.assertIn("activePreviewSceneId = req.sceneId", body)
        # botão marcado no índice RELOCALIZADO, não no idx capturado
        self.assertIn("_setPreviewBtn(idx, '■ Parar'", body)

    def test_51_loading_cleared_only_if_request_active(self):
        m = re.search(r"function _clearPreviewRequest\(req\) \{(.*?)\}", self.html, re.S)
        self.assertIsNotNone(m)
        body = m.group(1)
        self.assertIn("activePreviewRequest === req", body)
        self.assertIn("previewLoadingSceneId === req.sceneId", body)

    def test_52_no_legacy_idx_play_call(self):
        self.assertNotIn("_playScenePreview(idx, s,", self.html)
        self.assertNotIn("_previewFail(idx, e)", self.html)

    def test_53_reorder_does_not_invalidate_context(self):
        drop = re.search(r"addEventListener\('drop'.*?\n        \}\);", self.html, re.S)
        self.assertIsNotNone(drop)
        self.assertNotIn("invalidateScenePreviewContext", drop.group(0))
        self.assertNotIn("previewContextVersion++", drop.group(0))
        # call sites de invalidação: apenas applyProject + newProject
        self.assertEqual(self.html.count("invalidateScenePreviewContext();"), 2)

    def test_54_loading_state_is_scene_id_not_index(self):
        # previewLoadingSceneId continua sendo scene.id (comparado com s.id)
        m = re.search(r"window\.updatePreviewControls = \(idx\) => \{(.*?)\n    \};",
                      self.html, re.S)
        self.assertIsNotNone(m)
        body = m.group(1)
        self.assertIn("s.id === activePreviewSceneId", body)
        self.assertIn("s.id === previewLoadingSceneId", body)

    def test_55_same_scene_loading_click_no_duplicate(self):
        m = re.search(r"window\.toggleScenePreview = async \(idx\) => \{(.*?)\n    \};",
                      self.html, re.S)
        self.assertIsNotNone(m)
        body = m.group(1)
        self.assertIn("s.id === previewLoadingSceneId", body)

    # ── Fase 7D: invalidação por mudança da própria cena ──

    def test_56_invalidate_for_scene_helper(self):
        m = re.search(r"function invalidatePreviewForScene\(sceneId\) \{(.*?)\n    \}",
                      self.html, re.S)
        self.assertIsNotNone(m)
        body = m.group(1)
        self.assertIn("req.sceneId === sceneId", body)
        self.assertIn("controller.abort()", body)
        self.assertIn("previewLoadingSceneId = null", body)
        self.assertIn("activePreviewSceneId === sceneId", body)
        self.assertIn("stopSceneAudioPreview()", body)
        self.assertIn("findSceneIndexById(sceneId)", body)

    def test_57_text_input_invalidates_scene_preview(self):
        m = re.search(r"\$\(`text_\$\{idx\}`\)\.addEventListener\('input'.*?\}\);",
                      self.html, re.S)
        self.assertIsNotNone(m)
        self.assertIn("invalidatePreviewForScene(s.id)", m.group(0))

    def test_58_voice_change_invalidates_scene_preview(self):
        m = re.search(r"\$\(`voice_\$\{idx\}`\)\.addEventListener\('change'.*?\}\);",
                      self.html, re.S)
        self.assertIsNotNone(m)
        self.assertIn("invalidatePreviewForScene(s.id)", m.group(0))

    def test_59_source_change_invalidates_scene_preview(self):
        m = re.search(r"radio\.addEventListener\('change'.*?\}\);", self.html, re.S)
        self.assertIsNotNone(m)
        self.assertIn("invalidatePreviewForScene(s.id)", m.group(0))
        # não pode ser apenas playback: request em loading também é cancelada
        self.assertIn("req.sceneId === sceneId", self.html)

    def test_60_remove_imported_audio_full_sync(self):
        m = re.search(r"window\.removeImportedAudio = \(idx\) => \{(.*?)\n    \};",
                      self.html, re.S)
        self.assertIsNotNone(m)
        body = m.group(1)
        self.assertIn("invalidatePreviewForScene(s.id)", body)
        for field in ("s.audio_source = 'tts'",
                      "s.imported_audio_id = null",
                      "s.imported_audio_path = null",
                      "s.imported_audio_name = ''",
                      "s.audio_ref = null",
                      "s.audio_missing = false",
                      "s.expected_audio_path = ''"):
            self.assertIn(field, body)

    def test_61_upload_audio_relinks_by_scene_id(self):
        m = re.search(r"window\.uploadAudio = async \(idx\) => \{(.*?)\n    \};",
                      self.html, re.S)
        self.assertIsNotNone(m)
        body = m.group(1)
        # captura scene.id ANTES do await (reorder não troca a cena)
        self.assertLess(body.index("const sceneId = s.id"),
                        body.index("await fetch"))
        self.assertIn("invalidatePreviewForScene(sceneId)", body)
        self.assertIn("findSceneIndexById(sceneId)", body)
        # não escreve em scenes[idx] nem no objeto antigo após o await
        self.assertNotIn("scenes[idx].imported_audio", body)
        self.assertNotIn("s.imported_audio", body)

    # ── Fase 7E: lifecycle assíncrono — player por instância + upload context ──

    def test_62_player_uses_local_instance(self):
        m = re.search(r"function _playScenePreview\(req, url, isBlob\) \{(.*?)\n    \}",
                      self.html, re.S)
        self.assertIsNotNone(m)
        body = m.group(1)
        self.assertIn("const audio = new Audio(url)", body)
        self.assertIn("scenePreviewAudio = audio", body)
        self.assertIn("scenePreviewAudio === audio", body)
        self.assertIn("activePreviewSceneId === req.sceneId", body)

    def test_63_stale_audio_callbacks_guarded(self):
        m = re.search(r"function _playScenePreview\(req, url, isBlob\) \{(.*?)\n    \}",
                      self.html, re.S)
        self.assertIsNotNone(m)
        body = m.group(1)
        # ended, error e play().catch verificam a instância antes de agir
        self.assertGreaterEqual(body.count("if (!isCurrentAudio()) return;"), 3)
        ended = re.search(r"addEventListener\('ended'.*?\}\);", body, re.S)
        error = re.search(r"addEventListener\('error'.*?\}\);", body, re.S)
        catch = re.search(r"p\.catch\(.*?\}\);", body, re.S)
        for blk in (ended, error, catch):
            self.assertIsNotNone(blk)
            self.assertLess(blk.group(0).index("if (!isCurrentAudio()) return;"),
                            blk.group(0).index("stopSceneAudioPreview()"))

    def test_64_upload_captures_context_before_await(self):
        m = re.search(r"window\.uploadAudio = async \(idx\) => \{(.*?)\n    \};",
                      self.html, re.S)
        self.assertIsNotNone(m)
        body = m.group(1)
        pos_fetch = body.index("await fetch")
        for marker in ("const sceneId = s.id",
                       "const uploadProjectId = project.id",
                       "const uploadContextVersion = previewContextVersion"):
            self.assertLess(body.index(marker), pos_fetch, marker)

    def test_65_upload_stale_context_discarded(self):
        m = re.search(r"window\.uploadAudio = async \(idx\) => \{(.*?)\n    \};",
                      self.html, re.S)
        self.assertIsNotNone(m)
        body = m.group(1)
        pos_fetch = body.index("await fetch")
        tail = body[pos_fetch:]
        for cond in ("project.id !== uploadProjectId",
                     "previewContextVersion !== uploadContextVersion",
                     "curIdx === -1"):
            self.assertIn(cond, tail)
        # descarte stale acontece antes de qualquer mutação/dirty/status
        pos_return = tail.index("curIdx === -1) return;")
        self.assertLess(pos_return, tail.index("markDirty()"))
        self.assertLess(pos_return, tail.index("setStatus('Áudio importado.')"))

    def test_66_upload_writes_current_scene_object(self):
        m = re.search(r"window\.uploadAudio = async \(idx\) => \{(.*?)\n    \};",
                      self.html, re.S)
        self.assertIsNotNone(m)
        body = m.group(1)
        self.assertIn("const currentScene = scenes[curIdx]", body)
        for field in ("imported_audio_id", "imported_audio_path",
                      "imported_audio_name", "audio_missing",
                      "audio_ref", "expected_audio_path"):
            self.assertIn(f"currentScene.{field}", body)

    def test_67_stale_upload_error_silent(self):
        m = re.search(r"window\.uploadAudio = async \(idx\) => \{(.*?)\n    \};",
                      self.html, re.S)
        self.assertIsNotNone(m)
        body = m.group(1)
        # o check de staleness vem ANTES do branch de erro — erro stale não
        # sobrescreve o status do projeto novo
        self.assertLess(body.index("curIdx === -1) return;"),
                        body.index("if (!res.ok)"))


if __name__ == "__main__":
    unittest.main()
