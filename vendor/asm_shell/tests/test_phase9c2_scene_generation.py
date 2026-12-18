"""
Fase 9C2 — endpoints /api/scene-engine/* + integração de geração.

Estratégia: o boundary de processo é exercido de verdade, mas o "engine"
é um script Python fake (FAKE_ENGINE) que implementa o protocolo
asm-scene-generation/1 — stdout JSON, stderr "asm-progress {...}",
exit codes e produção de um AnimatedScenePackage v2 real (mp4+wav+timing+
attachment íntegros, gerados com o ffmpeg da máquina).

Isso mantém a suíte offline e determinística: nenhum provider real é
chamado, mas transporte, job model, cancelamento, auto-import e
sanitização passam pelo código de produção de ponta a ponta.
"""

import io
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

import app_desktop  # noqa: E402
from app_desktop import app, job_manager  # noqa: E402
import local_render.scene_engine as se  # noqa: E402
from utils.ffmpeg_resolver import get_ffmpeg_path, get_ffprobe_path  # noqa: E402

FAKE_ENGINE = r'''
import hashlib, json, os, subprocess, sys, time

def _stable(v):
    if v is None: return "null"
    if v is True: return "true"
    if v is False: return "false"
    if isinstance(v, bool): return "true" if v else "false"
    if isinstance(v, int): return str(v)
    if isinstance(v, float): return str(int(v)) if v.is_integer() else repr(v)
    if isinstance(v, str): return json.dumps(v, ensure_ascii=False)
    if isinstance(v, list): return "[" + ",".join(_stable(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{" + ",".join(json.dumps(k) + ":" + _stable(v[k]) for k in sorted(v)) + "}"
    raise SystemExit(9)

def canon_sha(d): return hashlib.sha256(_stable(d).encode("utf-8")).hexdigest()

def file_sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()

def prog(phase, **kw):
    ev = {"type": "progress", "phase": phase}
    ev.update(kw)
    sys.stderr.write("asm-progress " + json.dumps(ev) + "\n")
    sys.stderr.flush()

def main():
    argv = sys.argv[1:]
    entry = argv[0]
    req = json.load(open(argv[argv.index("--request") + 1], encoding="utf-8"))
    echo = os.environ.get("FAKE_ENGINE_ECHO")
    if echo:
        with open(echo, "w", encoding="utf-8") as fh:
            json.dump(req, fh)

    if entry == "describe-providers":
        prov = {
            "adapter_id": "fake-tts", "adapter_version": "0.0.0",
            "available": True,
            "capabilities": {
                "supports_word_timestamps": False,
                "supports_segment_timestamps": True,
                "requires_network": False,
                "supported_languages": ["pt-br", "en-us"],
            },
        }
        if req.get("include_voices"):
            prov["voices"] = [
                {"voice_id": "fv_pt", "language": "pt-br", "label": "Fake PT"},
                {"voice_id": "fv_en", "language": "en-us", "label": "Fake EN"},
            ]
            prov["voices_status"] = "ok"
        print(json.dumps({"protocol": "asm-scene-generation", "version": 1,
                          "status": "ok", "providers": [prov]}))
        return 0

    mode = os.environ.get("FAKE_ENGINE_MODE", "ok")
    if mode == "sleep":
        prog("synthesize_narration")
        time.sleep(120)
        return 0
    if mode == "badstdout":
        print("this is not json at all")
        return 0
    if mode == "error":
        print(json.dumps({"protocol": "asm-scene-generation", "version": 1,
                          "status": "error",
                          "error": {"kind": "provider_failure",
                                    "message": "Narration provider failed."}}))
        return 21
    if mode == "error_path_leak":
        print(json.dumps({"protocol": "asm-scene-generation", "version": 1,
                          "status": "error",
                          "error": {"kind": "internal",
                                    "message": "traceback at D:/secret/dir"}}))
        return 99

    prog("validate_scene")
    prog("synthesize_narration")
    prog("compile_sync")
    out = req["output_dir"]
    os.makedirs(os.path.join(out, "scenes"))
    os.makedirs(os.path.join(out, "narration"))
    rt = req["runtime"]
    aud = os.path.join(out, "narration", "scene-001.audio.wav")
    subprocess.run([rt["ffmpeg_path"], "-y", "-f", "lavfi", "-i",
                    "sine=frequency=440:duration=1.0", "-ac", "1", "-ar", "16000", aud],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    probe = subprocess.run([rt["ffprobe_path"], "-v", "quiet",
                            "-print_format", "json", "-show_format",
                            "-show_streams", aud],
                           capture_output=True, text=True, check=True)
    meta = json.loads(probe.stdout)
    st = [s for s in meta["streams"] if s["codec_type"] == "audio"][0]
    dur_ms = int(round(float(meta["format"]["duration"]) * 1000))

    # O importer valida: video ≈ lead_in + narração + tail_hold (101 ms).
    lead = req["narration"].get("lead_in_ms", 0)
    tail = req["narration"].get("tail_hold_ms", 0)
    vid_sec = (dur_ms + lead + tail) / 1000.0
    vid = os.path.join(out, "scenes", "scene-001.mp4")
    subprocess.run([rt["ffmpeg_path"], "-y", "-f", "lavfi", "-i",
                    "testsrc=duration=%.3f:size=320x180:rate=10" % vid_sec,
                    "-pix_fmt", "yuv420p", "-c:v", "libx264", vid],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    segs = req["narration"]["segments"]
    step = dur_ms // len(segs)
    timing = {"format": "ASMNarrationTiming", "version": 1,
              "scene_id": "fake_scene", "duration_ms": dur_ms,
              "segments": [
                  {"id": s["id"], "text": s["text"], "start_ms": i * step,
                   "end_ms": dur_ms if i == len(segs) - 1 else (i + 1) * step}
                  for i, s in enumerate(segs)]}
    lang = req["narration"].get("language")
    if lang:
        timing["language"] = lang
    tpath = os.path.join(out, "narration", "scene-001.timing.json")
    with open(tpath, "w", encoding="utf-8") as fh:
        json.dump(timing, fh, ensure_ascii=False)
    att = {"format": "ASMNarrationAudioAttachment", "version": 1,
           "scene_id": "fake_scene",
           "narration_sha256": canon_sha(timing),
           "audio_sha256": file_sha(aud),
           "duration_ms": dur_ms,
           "media": {"codec": st["codec_name"], "container": "wav",
                     "sample_rate_hz": int(st["sample_rate"]),
                     "channels": st["channels"]}}
    apath = os.path.join(out, "narration", "scene-001.attachment.json")
    with open(apath, "w", encoding="utf-8") as fh:
        json.dump(att, fh)
    manifest = {"format": "AnimatedScenePackage", "version": 2,
                "producer": "fake-engine",
                "scenes": [{"id": "fake_scene", "video": "scenes/scene-001.mp4",
                            "narration": {
                                "audio": "narration/scene-001.audio.wav",
                                "timing": "narration/scene-001.timing.json",
                                "attachment": "narration/scene-001.attachment.json",
                                "lead_in_ms": req["narration"].get("lead_in_ms", 0),
                                "tail_hold_ms": req["narration"].get("tail_hold_ms", 0)}}]}
    if req.get("scene_title"):
        manifest["scenes"][0]["title"] = req["scene_title"]
    with open(os.path.join(out, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False)

    prog("capture_frames", index=3, total=3)
    prog("encode_video")
    prog("export_package")
    prog("complete")
    print(json.dumps({
        "protocol": "asm-scene-generation", "version": 1, "status": "ok",
        "package_path": out, "scene_id": "fake_scene",
        "duration_ms": dur_ms + 400, "narration_duration_ms": dur_ms,
        "lead_in_ms": req["narration"].get("lead_in_ms", 0),
        "tail_hold_ms": req["narration"].get("tail_hold_ms", 0),
        "precision": "segment", "segment_count": len(segs),
        "has_word_timing": False,
        "adapter_id": "fake-tts", "adapter_version": "0.0.0",
    }))
    return 0

sys.exit(main())
'''


def _wait_job(client, job_id, timeout=90):
    t0 = time.time()
    while time.time() - t0 < timeout:
        data = client.get(f"/api/slide-video/status/{job_id}").get_json()
        if data["status"] in ("completed", "failed", "cancelled"):
            return data
        time.sleep(0.25)
    raise AssertionError(f"job {job_id} não terminou: {data['status']}")


def _meta(**over):
    m = {
        "title": "Cena fake",
        "project_key": "unsaved",
        "narration": {
            "language": "pt-BR",
            "segments": [
                {"id": "beat-001", "text": "Trecho um."},
                {"id": "beat-002", "text": "Trecho dois."},
            ],
            "lead_in_ms": 0,
            "tail_hold_ms": 400,
        },
        "tts": {"provider": "fake-tts", "voice": "fv_pt"},
    }
    for k, v in over.items():
        m[k] = v
    return m


def _spec_bytes():
    return json.dumps({"format": "ASMSceneSpec", "version": 1}).encode()


class SceneEngineEndpointBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixtures = tempfile.mkdtemp(prefix="9c2-fx-")
        cls.fake_engine = os.path.join(cls.fixtures, "fake_engine.py")
        with open(cls.fake_engine, "w", encoding="utf-8") as fh:
            fh.write(FAKE_ENGINE)
        cls.client = app.test_client()
        app.testing = True
        job_manager.start()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.fixtures, ignore_errors=True)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="9c2-")
        self.uploads = os.path.join(self.tmp, "uploads")
        self.temp = os.path.join(self.tmp, "temp")
        self.gen_root = os.path.join(self.tmp, "gen")
        os.makedirs(self.uploads)
        os.makedirs(self.temp)
        os.makedirs(self.gen_root)
        self.echo = os.path.join(self.tmp, "echo.json")
        env = {
            "ASM_SCENE_ENGINE_CMD": json.dumps(
                [sys.executable, self.fake_engine, "{entry}"]),
            "ASM_SCENE_ENGINE_ROOT": "",
            "FAKE_ENGINE_ECHO": self.echo,
        }
        mode = getattr(self, "_mode", None)
        if mode:
            env["FAKE_ENGINE_MODE"] = mode
        self._env = mock.patch.dict(os.environ, env)
        self._env.start()
        self._p1 = mock.patch.object(app_desktop, "UPLOADS_DIR", self.uploads)
        self._p2 = mock.patch.object(app_desktop, "TEMP_DIR", self.temp)
        self._p3 = mock.patch.object(se, "GEN_WORK_ROOT", self.gen_root)
        self._p4 = mock.patch.object(se, "UPLOADS_DIR", self.uploads)
        for p in (self._p1, self._p2, self._p3, self._p4):
            p.start()

    def tearDown(self):
        for p in (self._p1, self._p2, self._p3, self._p4):
            p.stop()
        self._env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _post_generate(self, meta=None, spec=None, **fields):
        data = dict(fields)
        if spec is not False:
            data["scene_spec"] = (io.BytesIO(
                spec if spec is not None else _spec_bytes()), "scene.json")
        if meta is not False:
            data["meta"] = json.dumps(meta if meta is not None else _meta())
        return self.client.post("/api/scene-engine/generate",
                                content_type="multipart/form-data", data=data)


class TestDiscovery(SceneEngineEndpointBase):
    def test_status_configured(self):
        r = self.client.get("/api/scene-engine/status")
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        self.assertTrue(d["configured"])
        self.assertEqual(d["providers"][0]["adapter_id"], "fake-tts")
        self.assertTrue(d["providers"][0]["available"])
        self.assertFalse(d["providers"][0]["requires_network"])

    def test_status_unconfigured(self):
        with mock.patch.object(se, "engine_configured", return_value=False):
            r = self.client.get("/api/scene-engine/status")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.get_json()["configured"])

    def test_voices(self):
        r = self.client.get(
            "/api/scene-engine/voices?provider=fake-tts&language=pt-br")
        self.assertEqual(r.status_code, 200)
        voices = r.get_json()["voices"]
        self.assertEqual({v["voice_id"] for v in voices}, {"fv_pt", "fv_en"})

    def test_voices_provider_validation(self):
        for bad in ("", "bad;provider", "a b", "../x", "x" * 65):
            r = self.client.get(
                f"/api/scene-engine/voices?provider={bad}")
            self.assertEqual(r.status_code, 400, bad)

    def test_voices_language_validation(self):
        r = self.client.get(
            "/api/scene-engine/voices?provider=fake-tts&language=x;rm -rf")
        self.assertEqual(r.status_code, 400)


class TestGenerateValidation(SceneEngineEndpointBase):
    def test_missing_spec(self):
        r = self._post_generate(spec=False)
        self.assertEqual(r.status_code, 400)

    def test_missing_meta(self):
        r = self._post_generate(meta=False)
        self.assertEqual(r.status_code, 400)

    def test_bad_meta_json(self):
        r = self.client.post("/api/scene-engine/generate",
                             content_type="multipart/form-data",
                             data={"scene_spec": (io.BytesIO(_spec_bytes()),
                                                  "s.json"),
                                   "meta": "not-json{"})
        self.assertEqual(r.status_code, 400)

    def test_blank_beat(self):
        m = _meta()
        m["narration"]["segments"][0]["text"] = "   "
        r = self._post_generate(meta=m)
        self.assertEqual(r.status_code, 400)

    def test_too_many_beats(self):
        m = _meta()
        m["narration"]["segments"] = [
            {"id": f"beat-{i:03d}", "text": "x"} for i in range(51)]
        r = self._post_generate(meta=m)
        self.assertEqual(r.status_code, 400)

    def test_bad_provider_chars(self):
        m = _meta()
        m["tts"]["provider"] = "x;rm -rf /"
        r = self._post_generate(meta=m)
        self.assertEqual(r.status_code, 400)

    def test_bad_language(self):
        m = _meta()
        m["narration"]["language"] = "pt-BR; drop"
        r = self._post_generate(meta=m)
        self.assertEqual(r.status_code, 400)

    def test_bad_project_key(self):
        m = _meta()
        m["project_key"] = "../escape"
        r = self._post_generate(meta=m)
        self.assertEqual(r.status_code, 400)

    def test_bad_precision(self):
        m = _meta()
        m["tts"]["precision"] = "phoneme"
        r = self._post_generate(meta=m)
        self.assertEqual(r.status_code, 400)

    def test_bad_pad(self):
        m = _meta()
        m["narration"]["tail_hold_ms"] = 999999
        r = self._post_generate(meta=m)
        self.assertEqual(r.status_code, 400)

    def test_spec_too_large(self):
        r = self._post_generate(spec=b"x" * (1024 * 1024 + 1))
        self.assertEqual(r.status_code, 413)

    def test_unconfigured(self):
        with mock.patch.object(se, "engine_configured", return_value=False):
            r = self._post_generate()
        self.assertEqual(r.status_code, 503)


class TestGenerateJob(SceneEngineEndpointBase):
    def test_success_auto_import(self):
        r = self._post_generate()
        self.assertEqual(r.status_code, 200, r.get_json())
        job = _wait_job(self.client, r.get_json()["job_id"])
        self.assertEqual(job["status"], "completed", job.get("error"))
        res = job["result"]
        self.assertEqual(res["format"], "AnimatedScenePackage")
        self.assertEqual(res["version"], 2)
        self.assertEqual(res["project_key"], "unsaved")
        self.assertEqual(len(res["scenes"]), 1)
        sc = res["scenes"][0]
        self.assertTrue(sc["narration"])
        self.assertEqual(sc["narration_info"]["segment_count"], 2)
        # mídia virou project-owned
        self.assertTrue(os.path.isfile(sc["path"]))
        self.assertTrue(os.path.isfile(sc["narration"]["audio_path"]))
        self.assertTrue(sc["path"].startswith(
            os.path.realpath(self.uploads)) or
            self.uploads in sc["path"])
        # workspace do job limpo
        self.assertEqual(os.listdir(self.gen_root), [])
        self.assertEqual(res["scene_engine"]["adapter_id"], "fake-tts")

    def test_request_shape(self):
        r = self._post_generate()
        self.assertEqual(r.status_code, 200)
        _wait_job(self.client, r.get_json()["job_id"])
        req = json.load(open(self.echo, encoding="utf-8"))
        self.assertEqual(req["protocol"], "asm-scene-generation")
        self.assertEqual(req["version"], 1)
        self.assertEqual(req["tts"]["provider"], "fake-tts")
        self.assertEqual(len(req["narration"]["segments"]), 2)
        self.assertIn("ffmpeg_path", req["runtime"])
        self.assertIn("python_path", req["runtime"])
        # spec_path fica dentro do workspace do job
        self.assertTrue(os.path.realpath(req["scene_spec_path"])
                        .startswith(os.path.realpath(self.gen_root)))

    def test_provider_failure_sanitized(self):
        self._mode = "error"
        self._env.stop()
        self._env = mock.patch.dict(os.environ, {
            "ASM_SCENE_ENGINE_CMD": json.dumps(
                [sys.executable, self.fake_engine, "{entry}"]),
            "FAKE_ENGINE_MODE": "error"})
        self._env.start()
        r = self._post_generate()
        job = _wait_job(self.client, r.get_json()["job_id"])
        self.assertEqual(job["status"], "failed")
        self.assertIn("narração", job["error"])
        self.assertNotIn(self.tmp, job["error"])
        self.assertNotIn("D:\\", job["error"])

    def test_error_path_not_leaked(self):
        self._env.stop()
        self._env = mock.patch.dict(os.environ, {
            "ASM_SCENE_ENGINE_CMD": json.dumps(
                [sys.executable, self.fake_engine, "{entry}"]),
            "FAKE_ENGINE_MODE": "error_path_leak"})
        self._env.start()
        r = self._post_generate()
        job = _wait_job(self.client, r.get_json()["job_id"])
        self.assertEqual(job["status"], "failed")
        self.assertNotIn("D:/secret", job["error"] or "")

    def test_malformed_stdout(self):
        self._env.stop()
        self._env = mock.patch.dict(os.environ, {
            "ASM_SCENE_ENGINE_CMD": json.dumps(
                [sys.executable, self.fake_engine, "{entry}"]),
            "FAKE_ENGINE_MODE": "badstdout"})
        self._env.start()
        r = self._post_generate()
        job = _wait_job(self.client, r.get_json()["job_id"])
        self.assertEqual(job["status"], "failed")

    def test_cancel_kills_child(self):
        self._env.stop()
        self._env = mock.patch.dict(os.environ, {
            "ASM_SCENE_ENGINE_CMD": json.dumps(
                [sys.executable, self.fake_engine, "{entry}"]),
            "FAKE_ENGINE_MODE": "sleep"})
        self._env.start()
        r = self._post_generate()
        jid = r.get_json()["job_id"]
        # espera o processo-filho spawnar
        t0 = time.time()
        while jid not in se._ACTIVE_PROCS and time.time() - t0 < 20:
            time.sleep(0.2)
        self.assertIn(jid, se._ACTIVE_PROCS)
        proc = se._ACTIVE_PROCS[jid]
        rc = self.client.post(f"/api/scene-engine/cancel/{jid}")
        self.assertEqual(rc.status_code, 200)
        job = _wait_job(self.client, jid)
        self.assertEqual(job["status"], "cancelled")
        self.assertIsNotNone(proc.poll())  # processo-filho morto
        self.assertEqual(os.listdir(self.gen_root), [])

    def test_cancel_unknown_job(self):
        r = self.client.post("/api/scene-engine/cancel/nonexistent")
        self.assertEqual(r.status_code, 404)

    def test_singleflight(self):
        self._env.stop()
        self._env = mock.patch.dict(os.environ, {
            "ASM_SCENE_ENGINE_CMD": json.dumps(
                [sys.executable, self.fake_engine, "{entry}"]),
            "FAKE_ENGINE_MODE": "sleep"})
        self._env.start()
        r1 = self._post_generate()
        self.assertEqual(r1.status_code, 200)
        jid = r1.get_json()["job_id"]
        r2 = self._post_generate()
        self.assertEqual(r2.status_code, 409)
        self.client.post(f"/api/scene-engine/cancel/{jid}")
        _wait_job(self.client, jid)


class TestDiscardImport(SceneEngineEndpointBase):
    def test_discard_ok(self):
        root = os.path.join(self.uploads, "scene_packages")
        target = os.path.join(root, "abc123")
        os.makedirs(target)
        r = self.client.post("/api/scene-engine/discard-import",
                             json={"import_dir": "abc123"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(os.path.exists(target))

    def test_discard_traversal(self):
        for bad in ("../x", "..\\x", "a/b", ".", ""):
            r = self.client.post("/api/scene-engine/discard-import",
                                 json={"import_dir": bad})
            self.assertEqual(r.status_code, 400, bad)


class TestUiMarkers(unittest.TestCase):
    def test_template_has_generation_ui(self):
        path = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "templates", "videos_de_slides.html")
        html = open(path, encoding="utf-8").read()
        for marker in (
            'id="genPanel"', 'id="genSpecFile"', 'id="genPlanFile"',
            'id="genBeats"', 'id="genProvider"', 'id="genVoice"',
            'id="genStartBtn"', 'id="genCancelBtn"',
            "/api/scene-engine/status", "/api/scene-engine/voices",
            "/api/scene-engine/generate", "/api/scene-engine/cancel/",
            "/api/scene-engine/discard-import",
            "beat-",  # ids determinísticos
        ):
            self.assertIn(marker, html)


if __name__ == "__main__":
    unittest.main()
