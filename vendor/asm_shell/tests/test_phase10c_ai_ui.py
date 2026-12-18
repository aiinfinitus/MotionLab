"""Phase 10C — fluxo "Novo vídeo com IA" (UI + orquestração).

Cobre: entry points, wizard, plan job (fake adapter — zero OpenAI),
edições de storyboard (ordem/título/labels/narração/remoção),
generate job com scene-engine mockado, projeto .asmproj v5 salvo e
reaberto pelo caminho normal, e ausência de jargão técnico na UI.
"""
import json
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app_desktop  # noqa: E402
from local_render import ai_video  # noqa: E402
from local_render import scene_engine as se  # noqa: E402


def _wait_job(client, job_id, timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        st = client.get(f"/api/slide-video/status/{job_id}").get_json()
        if st["status"] in ("completed", "failed", "cancelled"):
            return st
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} não terminou")


def _make_pkg(root, scene_id="scene-001"):
    """Pacote de cena fake com o shape v2 (mp4+wav+timing+attachment)."""
    d = os.path.join(root, "pkg-" + scene_id)
    os.makedirs(d, exist_ok=True)
    stem = "a" * 32
    open(os.path.join(d, stem + ".mp4"), "wb").write(b"\x00" * 64)
    wav_path = os.path.join(d, stem + ".audio.wav")
    open(wav_path, "wb").write(b"\x00" * 64)
    import hashlib
    audio_sha = hashlib.sha256(b"\x00" * 64).hexdigest()
    timing = {"format": "ASMNarrationTiming", "version": 1,
              "scene_id": scene_id, "duration_ms": 1000,
              "language": "pt-BR",
              "segments": [{"id": "beat-001", "start_ms": 0,
                            "end_ms": 1000, "text": "x"}]}
    json.dump(timing,
              open(os.path.join(d, stem + ".timing.json"), "w"))
    # narration_sha256 = SHA-256 canônico do timing (mesma regra do
    # importer autoritativo — slide_import/scene_package.py:48)
    from slide_import.scene_package import _canonical_sha256
    json.dump({"format": "ASMNarrationAudioAttachment", "version": 1,
               "duration_ms": 1000, "audio_sha256": audio_sha,
               "narration_sha256": _canonical_sha256(timing),
               "media": {"channels": 1, "codec": "pcm_s16le",
                         "container": "wav", "sample_rate_hz": 24000},
               "scene_id": scene_id},
              open(os.path.join(d, stem + ".attachment.json"), "w"))
    json.dump({"entries": {stem: {"lead_in_ms": 0, "tail_hold_ms": 400}}},
              open(os.path.join(d, "narration-index.json"), "w"))
    return d


class TestAIEntryPoints(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = app_desktop.app.test_client()

    def test_root_redirects_to_home(self):
        r = self.c.get("/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/home", r.headers["Location"])

    def test_home_has_primary_actions(self):
        r = self.c.get("/home")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn("Novo vídeo com IA", html)
        self.assertIn("/novo-video-ia", html)
        self.assertIn("Abrir projeto", html)
        self.assertIn("Criar manualmente", html)
        self.assertNotIn("WhiteboardMaker", html)

    def test_wizard_page_no_jargon(self):
        r = self.c.get("/novo-video-ia")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        for term in ("SceneSpec", "SyncPlan", "StoryboardPlan",
                     "adapter_id", "scene_spec"):
            self.assertNotIn(term, html)
        self.assertIn("Tema do vídeo", html)
        self.assertIn("Gerar storyboard", html)

    def test_config_shape(self):
        r = self.c.get("/api/ai-video/config")
        data = r.get_json()
        self.assertEqual(r.status_code, 200)
        self.assertTrue(data["styles"])
        self.assertTrue(all(s["id"] for s in data["styles"]))
        self.assertEqual([d["id"] for d in data["durations"]],
                         [30, 60, 120])
        self.assertIn("ai_available", data)
        self.assertIn("pt-BR", [l["id"] for l in data["languages"]])

    def test_plan_rejects_empty_topic(self):
        r = self.c.post("/api/ai-video/plan", json={"topic": "  "})
        self.assertEqual(r.status_code, 400)
        self.assertIn("tema", r.get_json()["error"].lower())

    def test_plan_rejects_bad_provider(self):
        r = self.c.post("/api/ai-video/plan",
                        json={"topic": "tema suficientemente longo",
                              "provider": "evil-corp"})
        self.assertEqual(r.status_code, 400)


class TestAIPlanJob(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = app_desktop.app.test_client()

    def _plan(self, **over):
        payload = {"topic": "Como o coração bombeia sangue pelo corpo.",
                   "theme": "educational_cartoon_white",
                   "language": "pt-BR", "provider": "fake"}
        payload.update(over)
        jid = self.c.post("/api/ai-video/plan", json=payload).get_json()["job_id"]
        return _wait_job(self.c, jid)

    def test_fake_plan_completes(self):
        st = self._plan()
        self.assertEqual(st["status"], "completed")
        res = st["result"]
        self.assertIn("storyboard_id", res)
        self.assertTrue(res["scenes"])
        s0 = res["scenes"][0]
        for k in ("scene_id", "title", "visual_type", "elements", "beats"):
            self.assertIn(k, s0)

    def test_duration_hint_changes_scene_count(self):
        short = self._plan(target_duration_s=30)["result"]
        long_ = self._plan(target_duration_s=120)["result"]
        self.assertEqual(len(short["scenes"]), 3)
        self.assertEqual(len(long_["scenes"]), 5)

    def test_openai_without_key_fails_before_job(self):
        """Sem chave configurada a rota falha antes de criar o job —
        sem rede, sem traceback, mensagem produto-facing (10D §15)."""
        import tempfile
        from planner import user_config
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(user_config, "KEY_PATH",
                                  os.path.join(td, "k")):
            r = self.c.post("/api/ai-video/plan",
                            json={"topic": "tema suficientemente longo",
                                  "provider": "openai"})
        self.assertEqual(r.status_code, 400)
        body = r.get_json()
        self.assertEqual(body["kind"], "provider_unavailable")
        self.assertIn("configurações de IA", body["error"])

    def test_generate_requires_storyboard(self):
        r = self.c.post("/api/ai-video/generate", json={})
        self.assertEqual(r.status_code, 400)
        r = self.c.post("/api/ai-video/generate",
                        json={"storyboard_id": "zz" * 16})
        self.assertEqual(r.status_code, 404)


class TestStoryboardEdits(unittest.TestCase):
    def _plan(self):
        return {"format": "ASMStoryboardPlan", "version": 1,
                "language": "pt-BR", "title": "T", "summary": "s",
                "theme": "educational_cartoon_white",
                "scenes": [
                    {"purpose": "p", "title": f"cena-{i}",
                     "visual_type": "title" if i == 0 else "summary",
                     "visual_elements": [
                         {"id": f"e{i}", "kind": "concept",
                          "text": f"label-{i}"}],
                     "narration_beats": [
                         {"beat_id": "b1",
                          "text": f"narr-{i}",
                          "targets": []}]}
                    for i in range(4)]}

    def test_reorder(self):
        plan = self._plan()
        out = ai_video.apply_storyboard_edits(
            plan, {"order": ["s3", "s0", "s1", "s2"]})
        self.assertEqual([s["title"] for s in out["scenes"]],
                         ["cena-3", "cena-0", "cena-1", "cena-2"])

    def test_text_edits(self):
        plan = self._plan()
        out = ai_video.apply_storyboard_edits(plan, {"scenes": {
            "s1": {"title": "novo título",
                   "elements": {"e1": "novo rótulo"},
                   "beats": {"b1": "nova narração"}}}})
        s1 = out["scenes"][1]
        self.assertEqual(s1["title"], "novo título")
        self.assertEqual(s1["visual_elements"][0]["text"], "novo rótulo")
        self.assertEqual(s1["narration_beats"][0]["text"], "nova narração")

    def test_drop(self):
        plan = self._plan()
        out = ai_video.apply_storyboard_edits(plan, {"drop": ["s1"]})
        self.assertEqual(len(out["scenes"]), 3)
        self.assertNotIn("cena-1", [s["title"] for s in out["scenes"]])

    def test_ignores_unknown_ids(self):
        plan = self._plan()
        out = ai_video.apply_storyboard_edits(plan, {
            "order": ["s0", "s1", "s2", "s3", "s99"],
            "scenes": {"s99": {"title": "x"}},
            "drop": ["s99"]})
        self.assertEqual(len(out["scenes"]), 4)


class TestAIGenerateJob(unittest.TestCase):
    """Generate end-to-end com scene engine mockado — prova projeto real."""

    @classmethod
    def setUpClass(cls):
        cls.c = app_desktop.app.test_client()

    def test_generate_produces_saved_project(self):
        import tempfile
        tmp = tempfile.mkdtemp()
        patches = [
            mock.patch.object(ai_video, "AI_STORY_ROOT",
                              os.path.join(tmp, "stories")),
            mock.patch.object(se, "GEN_WORK_ROOT",
                              os.path.join(tmp, "gen")),
            mock.patch("slide_project.io.PROJECTS_DIR",
                       os.path.join(tmp, "projects")),
            mock.patch("slide_project.paths.PROJECTS_DIR",
                       os.path.join(tmp, "projects")),
        ]
        for p in patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in patches])

        # 1. plan com fake adapter
        jid = self.c.post("/api/ai-video/plan", json={
            "topic": "Como o coração bombeia sangue.",
            "theme": "educational_cartoon_white",
            "provider": "fake"}).get_json()["job_id"]
        res = _wait_job(self.c, jid)["result"]
        sb = res["storyboard_id"]
        scene_ids = [s["scene_id"] for s in res["scenes"]]
        self.assertEqual(len(scene_ids), 3)

        # 2. engine mockado — cria pacote fake por cena e registra ordem
        calls = []

        def fake_engine(sub_job, cb):
            calls.append(sub_job.params["spec_path"])
            spec = json.load(open(sub_job.params["spec_path"]))
            cb(50)
            return {"import_dir": _make_pkg(tmp, spec["scene_id"])}
        with mock.patch.object(ai_video.se, "process_scene_generation_job",
                               side_effect=fake_engine):
            # 3. gera com edição: reordena (s2 primeiro) + renomeia título
            edits = {"order": ["s2", "s0", "s1"],
                     "scenes": {"s0": {"title": "Abertura editada"}}}
            jid = self.c.post("/api/ai-video/generate", json={
                "storyboard_id": sb, "edits": edits,
                "tts_voice": "pf_dora"}).get_json()["job_id"]
            st = _wait_job(self.c, jid)

        self.assertEqual(st["status"], "completed", st.get("error"))
        out = st["result"]
        self.assertEqual(out["scene_count"], 3)
        self.assertEqual(len(calls), 3)

        # 4. ordem recompilada: scene-001 deve ser a cena s2 (summary)
        spec0 = json.load(open(calls[0]))
        self.assertEqual(spec0["scene_id"], "scene-001")
        # spec da primeira cena renderizada = cena reordenada (summary)
        self.assertEqual(spec0["layout"]["type"], "three_column")

        # 5. projeto salvo e reabre pelo caminho normal
        from slide_project.io import load_managed_project
        proj = load_managed_project(out["project_id"])
        self.assertEqual(len(proj.scenes), 3)
        self.assertTrue(all(s.narration and s.narration.get("timing")
                            for s in proj.scenes))

        # 6. API de open também devolve
        r = self.c.post("/api/slide-project/open",
                        json={"project_id": out["project_id"]})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.get_json()["project"]["scenes"]), 3)

    def test_generate_with_invalid_edits_fails(self):
        import tempfile
        tmp = tempfile.mkdtemp()
        with mock.patch.object(ai_video, "AI_STORY_ROOT",
                               os.path.join(tmp, "stories")):
            jid = self.c.post("/api/ai-video/plan", json={
                "topic": "Tema válido para teste.",
                "provider": "fake"}).get_json()["job_id"]
            sb = _wait_job(self.c, jid)["result"]["storyboard_id"]

        # drop deixando <3 cenas → rejeitado pela validação autoritativa
        with mock.patch.object(ai_video, "AI_STORY_ROOT",
                               os.path.join(tmp, "stories")), \
             mock.patch.object(se, "GEN_WORK_ROOT",
                               os.path.join(tmp, "gen")):
            jid = self.c.post("/api/ai-video/generate", json={
                "storyboard_id": sb,
                "edits": {"drop": ["s1"]}}).get_json()["job_id"]
            st = _wait_job(self.c, jid)
        self.assertEqual(st["status"], "failed")
        self.assertIn("inválid", st["error"])

    def test_editor_has_open_param_marker(self):
        """?open=<id> — ponte do fluxo IA para o editor."""
        r = self.c.get("/videos_de_slides")
        html = r.get_data(as_text=True)
        self.assertIn("location.search", html)
        self.assertIn("'open'", html)

    def test_engine_cancel_route_rejects_other_jobs(self):
        r = self.c.post("/api/ai-video/cancel/nao-existe")
        self.assertEqual(r.status_code, 404)


if __name__ == "__main__":
    unittest.main()
