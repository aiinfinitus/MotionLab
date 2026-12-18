"""Phase 10D — configuração do provedor de IA (BYOK) e precedência.

Todos os caminhos de persistência são isolados em tmpdirs — os testes
nunca tocam o AppData real nem a rede (requests.post bloqueado).
"""

import json
import os
import tempfile
import unittest
from unittest import mock

import app_desktop
from planner import user_config

_FAKE_KEY = "sk-test-phase10d-not-real"


def _no_network(*a, **kw):
    raise AssertionError("rede não permitida em teste de config")


class _IsolatedConfig:
    """Redireciona CONFIG_PATH/KEY_PATH para um tmpdir."""

    def __init__(self):
        self.td = tempfile.TemporaryDirectory()
        self.cfg = os.path.join(self.td.name, "ai_provider.json")
        self.key = os.path.join(self.td.name, ".ai_provider_key")

    def __enter__(self):
        self._p1 = mock.patch.object(user_config, "CONFIG_PATH", self.cfg)
        self._p2 = mock.patch.object(user_config, "KEY_PATH", self.key)
        self._p1.start()
        self._p2.start()
        return self

    def __exit__(self, *exc):
        self._p1.stop()
        self._p2.stop()
        self.td.cleanup()


class TestConfigEndpoints(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = app_desktop.app.test_client()

    def setUp(self):
        self._iso = _IsolatedConfig()
        self._iso.__enter__()
        self._env = mock.patch.dict(os.environ, {}, clear=True)
        self._env.start()
        self._net = mock.patch("requests.post", _no_network)
        self._net.start()

    def tearDown(self):
        self._net.stop()
        self._env.stop()
        self._iso.__exit__(None, None, None)

    # ── GET ────────────────────────────────────────────────────
    def test_get_status_shape_no_secret(self):
        r = self.c.get("/api/ai-provider/config")
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        for k in ("provider", "model", "configured", "key_source",
                  "supported_providers", "supported_models"):
            self.assertIn(k, data)
        self.assertNotIn(_FAKE_KEY, json.dumps(data))
        self.assertEqual(data["provider"], "openai")
        self.assertEqual(data["configured"], False)

    # ── POST ───────────────────────────────────────────────────
    def test_save_model_and_provider(self):
        r = self.c.post("/api/ai-provider/config",
                        json={"provider": "openai",
                              "model": "gpt-6.1-sol"})
        self.assertEqual(r.status_code, 200)
        cfg = json.load(open(self._iso.cfg, encoding="utf-8"))
        self.assertEqual(cfg["provider"], "openai")
        self.assertEqual(cfg["model"], "gpt-6.1-sol")

    def test_save_key_persists_and_status_configured(self):
        r = self.c.post("/api/ai-provider/config",
                        json={"api_key": _FAKE_KEY})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["configured"])
        self.assertEqual(r.get_json()["key_source"], "stored")
        # chave não está em texto claro no arquivo
        blob = open(self._iso.key, "rb").read()
        self.assertNotIn(_FAKE_KEY.encode(), blob)
        self.assertEqual(user_config.stored_key(), _FAKE_KEY)

    def test_save_rejects_bad_provider_and_model(self):
        for body in ({"provider": "evil-corp"},
                     {"model": "gpt-99-ultra"}):
            r = self.c.post("/api/ai-provider/config", json=body)
            self.assertEqual(r.status_code, 400, body)

    def test_save_rejects_bad_key_format(self):
        for bad in ("not-a-key", "sk-", "sk-short",
                    "sk-with space-in-it"):
            r = self.c.post("/api/ai-provider/config",
                            json={"api_key": bad})
            self.assertEqual(r.status_code, 400, bad)

    def test_fake_provider_requires_flag(self):
        r = self.c.post("/api/ai-provider/config",
                        json={"provider": "fake"})
        self.assertEqual(r.status_code, 400)
        with mock.patch.dict(os.environ,
                             {user_config.ENV_FAKE: "1"}):
            r = self.c.post("/api/ai-provider/config",
                            json={"provider": "fake"})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.get_json()["provider"], "fake")

    # ── DELETE ─────────────────────────────────────────────────
    def test_delete_key(self):
        self.c.post("/api/ai-provider/config",
                    json={"api_key": _FAKE_KEY})
        self.assertTrue(user_config.stored_key())
        r = self.c.delete("/api/ai-provider/key")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.get_json()["configured"])
        self.assertIsNone(user_config.stored_key())
        self.assertFalse(os.path.exists(self._iso.key))

    # ── precedência ────────────────────────────────────────────
    def test_env_key_overrides_stored(self):
        user_config.save_key(_FAKE_KEY)
        with mock.patch.dict(os.environ,
                             {user_config.ENV_KEY:
                              "sk-env-override-fake-123"}):
            self.assertEqual(user_config.resolve_api_key(),
                             "sk-env-override-fake-123")
            self.assertEqual(user_config.key_source(), "env")
        self.assertEqual(user_config.resolve_api_key(), _FAKE_KEY)
        self.assertEqual(user_config.key_source(), "stored")

    def test_env_model_overrides_stored(self):
        user_config.save_config(model="gpt-6.1-sol")
        with mock.patch.dict(os.environ,
                             {user_config.ENV_MODEL: "gpt-x-dev"}):
            self.assertEqual(user_config.resolve_model(), "gpt-x-dev")
        self.assertEqual(user_config.resolve_model(), "gpt-6.1-sol")

    def test_missing_both_unavailable(self):
        self.assertIsNone(user_config.resolve_api_key())
        self.assertIsNone(user_config.key_source())

    # ── plan route: pre-flight de chave ────────────────────────
    def test_plan_openai_without_key_400_no_job(self):
        r = self.c.post("/api/ai-video/plan",
                        json={"topic": "tema suficientemente longo",
                              "provider": "openai"})
        self.assertEqual(r.status_code, 400)
        self.assertNotIn("job_id", r.get_json())

    def test_plan_fake_needs_no_key(self):
        r = self.c.post("/api/ai-video/plan",
                        json={"topic": "tema suficientemente longo",
                              "provider": "fake"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("job_id", r.get_json())

    # ── /api/ai-video/config additive contract ─────────────────
    def test_ai_video_config_additive(self):
        data = self.c.get("/api/ai-video/config").get_json()
        for k in ("ai_available", "styles", "durations", "languages",
                  "default_voice", "planner_model", "provider",
                  "provider_configured", "key_source",
                  "supported_providers", "min_scenes", "max_scenes"):
            self.assertIn(k, data)


if __name__ == "__main__":
    unittest.main()
