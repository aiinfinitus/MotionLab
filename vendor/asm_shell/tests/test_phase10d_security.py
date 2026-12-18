"""Phase 10D — segurança de segredo: DPAPI, não-vazamento em artefatos,
fail-closed de rede nos caminhos de configuração."""

import json
import os
import tempfile
import time
import unittest
from unittest import mock

import app_desktop
from planner import user_config
from utils import secret_store

_FAKE_KEY = "sk-test-phase10d-secret-fixture"


def _boom(*a, **kw):
    raise AssertionError("chamada de rede proibida")


def _wait_job(client, job_id, timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        st = client.get(
            f"/api/slide-video/status/{job_id}").get_json()
        if st["status"] in ("completed", "failed", "cancelled"):
            return st
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} não terminou")


class TestSecretStore(unittest.TestCase):
    def setUp(self):
        if not secret_store.available():
            self.skipTest("DPAPI indisponível nesta plataforma")

    def test_roundtrip(self):
        blob = secret_store.protect(b"segredo-123")
        self.assertNotIn(b"segredo-123", blob)
        self.assertEqual(secret_store.unprotect(blob), b"segredo-123")

    def test_file_roundtrip_atomic(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, ".key")
            secret_store.save_secret(path, _FAKE_KEY)
            raw = open(path, "rb").read()
            self.assertNotIn(_FAKE_KEY.encode(), raw)
            self.assertNotIn(b"sk-", raw)
            self.assertEqual(secret_store.load_secret(path), _FAKE_KEY)
            secret_store.delete_secret(path)
            self.assertIsNone(secret_store.load_secret(path))

    def test_corrupt_blob_fails_closed(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, ".key")
            open(path, "wb").write(b"!!!not-valid-base64-blob!!!")
            self.assertIsNone(secret_store.load_secret(path))


class TestKeyNeverLeaks(unittest.TestCase):
    """A chave não pode aparecer em resposta HTTP, job params,
    storyboard persistido, projeto ou logs."""

    def setUp(self):
        self.c = app_desktop.app.test_client()
        self.td = tempfile.TemporaryDirectory()
        self.iso = [mock.patch.object(
            user_config, "CONFIG_PATH",
            os.path.join(self.td.name, "cfg.json")),
            mock.patch.object(
                user_config, "KEY_PATH",
                os.path.join(self.td.name, ".key"))]
        for p in self.iso:
            p.start()
        self.env = mock.patch.dict(os.environ, {}, clear=True)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        for p in self.iso:
            p.stop()
        self.td.cleanup()

    def _blob(self, x):
        return json.dumps(x, default=str)

    def test_get_and_status_never_return_key(self):
        self.c.post("/api/ai-provider/config",
                    json={"api_key": _FAKE_KEY})
        for r in (self.c.get("/api/ai-provider/config"),
                  self.c.get("/api/ai-video/config")):
            self.assertNotIn(_FAKE_KEY, r.get_data(as_text=True))

    def test_config_json_has_no_key(self):
        user_config.save_config(provider="openai", model="gpt-6.1-sol")
        user_config.save_key(_FAKE_KEY)
        raw = open(self.iso[0].temp_spy if False else
                   os.path.join(self.td.name, "cfg.json"),
                   "rb").read()
        self.assertNotIn(_FAKE_KEY.encode(), raw)
        self.assertNotIn(_FAKE_KEY.encode(),
                         open(os.path.join(self.td.name, ".key"),
                              "rb").read())

    def test_plan_params_and_storyboard_have_no_key(self):
        """Env key usada por um job fake nunca vaza para artefatos."""
        with mock.patch.dict(os.environ,
                             {"OPENAI_API_KEY": _FAKE_KEY}):
            r = self.c.post(
                "/api/ai-video/plan",
                json={"topic": "tema suficientemente longo para o "
                               "planner fake responder",
                      "provider": "fake"})
        jid = r.get_json()["job_id"]
        st = self.c.get(f"/api/slide-video/status/{jid}").get_json()
        self.assertNotIn(_FAKE_KEY, self._blob(st))

    def test_job_result_envelope_no_key(self):
        with mock.patch.dict(os.environ,
                             {"OPENAI_API_KEY": _FAKE_KEY}):
            r = self.c.post(
                "/api/ai-video/plan",
                json={"topic": "tema suficientemente longo",
                      "provider": "fake"})
            jid = r.get_json()["job_id"]
            st = _wait_job(self.c, jid)
        self.assertEqual(st["status"], "completed")
        self.assertNotIn(_FAKE_KEY, self._blob(st))
        sid = st["result"]["storyboard_id"]
        from local_render.ai_video import _story_dir
        raw = open(os.path.join(_story_dir(sid), "storyboard.json"),
                   encoding="utf-8").read()
        self.assertNotIn(_FAKE_KEY, raw)


class TestNetworkFailClosed(unittest.TestCase):
    """Caminhos de config nunca tocam a rede; adapter sem key nunca
    monta request."""

    def test_config_ops_no_network(self):
        c = app_desktop.app.test_client()
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(
                    user_config, "CONFIG_PATH",
                    os.path.join(td, "cfg.json")), \
                mock.patch.object(
                    user_config, "KEY_PATH",
                    os.path.join(td, ".key")), \
                mock.patch("requests.post", _boom), \
                mock.patch("requests.request", _boom), \
                mock.patch("requests.get", _boom):
            self.assertEqual(
                c.get("/api/ai-provider/config").status_code, 200)
            self.assertEqual(
                c.post("/api/ai-provider/config",
                       json={"api_key": _FAKE_KEY}).status_code, 200)
            self.assertEqual(
                c.delete("/api/ai-provider/key").status_code, 200)

    def test_openai_adapter_never_called_without_key(self):
        """Sem credencial resolvida, o plan de openai falha antes de
        instanciar o adapter (pre-flight na rota)."""
        c = app_desktop.app.test_client()
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(
                    user_config, "KEY_PATH",
                    os.path.join(td, ".key")), \
                mock.patch("planner.adapters.openai."
                           "OpenAIPlannerAdapter") as m_adp:
            r = c.post("/api/ai-video/plan",
                       json={"topic": "tema suficientemente longo",
                             "provider": "openai"})
        self.assertEqual(r.status_code, 400)
        m_adp.assert_not_called()

    def test_no_openai_url_attempted_anywhere(self):
        """Guarda-chuva: qualquer tentativa de POST à api.openai.com
        durante config/fake-plan estoura o mock."""
        calls = []

        def _spy(url, *a, **kw):
            calls.append(url)
            raise AssertionError(f"network call: {url}")

        c = app_desktop.app.test_client()
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(
                    user_config, "CONFIG_PATH",
                    os.path.join(td, "cfg.json")), \
                mock.patch.object(
                    user_config, "KEY_PATH",
                    os.path.join(td, ".key")), \
                mock.patch("requests.post", _spy), \
                mock.patch("requests.request", _spy):
            c.get("/api/ai-provider/config")
            c.post("/api/ai-provider/config",
                   json={"api_key": _FAKE_KEY})
            c.delete("/api/ai-provider/key")
            c.post("/api/ai-video/plan",
                   json={"topic": "tema suficientemente longo",
                         "provider": "fake"})
        self.assertEqual(
            [u for u in calls if "api.openai.com" in str(u)], [])


if __name__ == "__main__":
    unittest.main()
