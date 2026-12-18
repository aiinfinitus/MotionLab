"""
Fase 9D — runtime empacotado do ASM Scene Engine.

Cobre os resolvedores de runtime bundled (node/engine/browser/bridge),
o runtime block com tts_bridge_argv, o env PLAYWRIGHT_BROWSERS_PATH e
o self-bridge mode (--internal-asm-tts-bridge) como processo real.

Todos os testes são offline: o subprocesso de bridge recebe requests
que falham dentro do protocolo (sem providers de rede).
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

import config.scene_engine as cse  # noqa: E402
import local_render.scene_engine as se  # noqa: E402

DESKTOP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STAGED = os.path.join(DESKTOP, "packaging", "scene_engine", "runtime")
HAS_STAGED = os.path.isdir(STAGED)


def _bundle_env(root):
    return {
        "ASM_SCENE_ENGINE_CMD": "",
        "ASM_SCENE_ENGINE_ROOT": "",
        "ASM_SCENE_ENGINE_BUNDLE": root,
    }


class TestBundledRuntimeResolution(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="9d-")
        self._env = mock.patch.dict(os.environ, {
            "ASM_SCENE_ENGINE_CMD": "",
            "ASM_SCENE_ENGINE_ROOT": "",
            "ASM_SCENE_ENGINE_BUNDLE": "",
        })
        self._env.start()

    def tearDown(self):
        self._env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _mk_bundle(self, node=True, engine=True, browser=True,
                   bridge=True, name="bundle"):
        root = os.path.join(self.tmp, name)
        if node:
            os.makedirs(os.path.join(root, "node"))
            with open(os.path.join(root, "node", "node.exe"), "wb") as f:
                f.write(b"MZ")
        if engine:
            os.makedirs(os.path.join(
                root, "engine", "dist", "src", "cli"))
            for e in ("generate-narrated-scene", "describe-providers"):
                with open(os.path.join(
                        root, "engine", "dist", "src", "cli",
                        f"{e}.js"), "w") as f:
                    f.write("//x")
        if browser:
            os.makedirs(os.path.join(
                root, "browser", "chromium_headless_shell-1243"))
        if bridge:
            os.makedirs(os.path.join(root, "bridge"))
            with open(os.path.join(root, "bridge", "tts-bridge.py"),
                      "w") as f:
                f.write("print('{}')")
        return root

    def test_env_override(self):
        root = self._mk_bundle()
        with mock.patch.dict(os.environ, {"ASM_SCENE_ENGINE_BUNDLE": root}):
            self.assertEqual(
                os.path.realpath(cse.bundled_runtime_root()),
                os.path.realpath(root))

    def test_env_override_missing_fails_closed(self):
        with mock.patch.dict(os.environ,
                             {"ASM_SCENE_ENGINE_BUNDLE": "/no/such/dir"}):
            self.assertIsNone(cse.bundled_runtime_root())

    def test_frozen_style_layout(self):
        """<BASE_DIR>/asm-scene-engine é o caminho bundled em frozen."""
        fake_base = os.path.join(self.tmp, "meipass")
        bundle = self._mk_bundle()
        os.makedirs(fake_base, exist_ok=True)
        shutil.copytree(bundle, os.path.join(fake_base, "asm-scene-engine"))
        with mock.patch.object(cse, "BASE_DIR", fake_base):
            self.assertEqual(
                os.path.realpath(cse.bundled_runtime_root()),
                os.path.realpath(
                    os.path.join(fake_base, "asm-scene-engine")))

    @unittest.skipUnless(HAS_STAGED, "runtime staged ausente")
    def test_dev_staged_default(self):
        """Em dev, packaging/scene_engine/runtime resolve por default."""
        root = cse.bundled_runtime_root()
        self.assertEqual(os.path.realpath(root), os.path.realpath(STAGED))

    def test_missing_everywhere(self):
        fake_base = os.path.join(self.tmp, "empty-base")
        os.makedirs(fake_base)
        with mock.patch.object(cse, "BASE_DIR", fake_base):
            self.assertIsNone(cse.bundled_runtime_root())
            self.assertIsNone(cse.bundled_node_exe())
            self.assertIsNone(cse.bundled_engine_root())
            self.assertIsNone(cse.bundled_browser_dir())
            self.assertIsNone(cse.bundled_bridge_path())

    def test_component_paths(self):
        root = self._mk_bundle()
        with mock.patch.dict(os.environ, {"ASM_SCENE_ENGINE_BUNDLE": root}):
            self.assertEqual(
                cse.bundled_node_exe(),
                os.path.join(root, "node", "node.exe"))
            self.assertEqual(
                cse.bundled_engine_root(), os.path.join(root, "engine"))
            self.assertEqual(
                cse.bundled_browser_dir(), os.path.join(root, "browser"))
            self.assertEqual(
                cse.bundled_bridge_path(),
                os.path.join(root, "bridge", "tts-bridge.py"))

    def test_engine_command_uses_bundled_node(self):
        root = self._mk_bundle()
        with mock.patch.dict(os.environ, {"ASM_SCENE_ENGINE_BUNDLE": root}):
            cmd = cse.engine_command("describe-providers")
        self.assertEqual(cmd[0], os.path.join(root, "node", "node.exe"))
        self.assertTrue(cmd[1].endswith(
            os.path.join("dist", "src", "cli", "describe-providers.js")))

    def test_engine_command_incomplete_bundle_fails_closed(self):
        root = self._mk_bundle(node=False)
        with mock.patch.dict(os.environ, {"ASM_SCENE_ENGINE_BUNDLE": root}):
            with self.assertRaises(cse.SceneEngineConfigError):
                cse.engine_command("describe-providers")

    def test_env_cmd_still_wins(self):
        root = self._mk_bundle()
        with mock.patch.dict(os.environ, {
            "ASM_SCENE_ENGINE_BUNDLE": root,
            "ASM_SCENE_ENGINE_CMD": json.dumps(["custom", "{entry}"]),
        }):
            cmd = cse.engine_command("describe-providers")
        self.assertEqual(cmd, ["custom", "describe-providers"])

    def test_engine_root_env_still_wins(self):
        root = self._mk_bundle()
        other = self._mk_bundle(name="other")
        with mock.patch.dict(os.environ, {
            "ASM_SCENE_ENGINE_BUNDLE": root,
            "ASM_SCENE_ENGINE_ROOT": os.path.join(other, "engine"),
            "ASM_NODE_EXE": os.path.join(other, "node", "node.exe"),
        }):
            cmd = cse.engine_command("generate-narrated-scene")
        self.assertTrue(cmd[0].endswith("node.exe"))
        self.assertTrue("generate-narrated-scene.js" in cmd[1])


class TestRuntimeBlockBundle(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="9d-")
        # ffmpeg é ortogonal ao runtime block — isola do ambiente dev.
        for name, ret in (("get_ffmpeg_path", "/ff/ffmpeg"),
                          ("get_ffprobe_path", "/ff/ffprobe")):
            patcher = mock.patch.object(se, name, return_value=ret)
            patcher.start()
            self.addCleanup(patcher.stop)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_tts_bridge_argv_in_dev(self):
        with mock.patch.object(
                se, "bundled_runtime_root",
                return_value="/bundle"), \
             mock.patch.object(sys, "frozen", False, create=True):
            rt = se._runtime_block("ms-edge-tts")
        self.assertEqual(rt["python_path"], sys.executable)
        argv = rt["tts_bridge_argv"]
        self.assertEqual(argv[0], sys.executable)
        self.assertTrue(argv[1].endswith("run.py"))
        self.assertEqual(argv[2], "--internal-asm-tts-bridge")

    def test_tts_bridge_argv_frozen(self):
        with mock.patch.object(
                se, "bundled_runtime_root",
                return_value="/bundle"), \
             mock.patch.object(sys, "frozen", True, create=True):
            rt = se._runtime_block("kokoro-onnx")
        self.assertEqual(
            rt["tts_bridge_argv"],
            [sys.executable, "--internal-asm-tts-bridge"])

    def test_no_bundle_no_argv(self):
        with mock.patch.object(
                se, "bundled_runtime_root", return_value=None):
            rt = se._runtime_block("ms-edge-tts")
        self.assertNotIn("tts_bridge_argv", rt)


class TestEngineEnv(unittest.TestCase):
    def test_browsers_path_set(self):
        with mock.patch.object(
                se, "bundled_browser_dir",
                return_value="/bundle/browser"):
            env = se._engine_env()
        self.assertEqual(
            env["PLAYWRIGHT_BROWSERS_PATH"], "/bundle/browser")

    def test_no_bundle_no_env(self):
        with mock.patch.object(
                se, "bundled_browser_dir", return_value=None):
            self.assertIsNone(se._engine_env())


class TestSelfBridgeMode(unittest.TestCase):
    """O modo --internal-asm-tts-bridge roda como processo real."""

    def _run_bridge(self, payload, extra_env=None, cwd=None):
        env = dict(os.environ)
        if extra_env:
            env.update(extra_env)
        proc = subprocess.run(
            [sys.executable, os.path.join(DESKTOP, "run.py"),
             "--internal-asm-tts-bridge"],
            input=payload, capture_output=True, text=True,
            timeout=60, env=env, cwd=cwd or DESKTOP,
            creationflags=(
                subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0))
        return proc

    def test_bad_request_returns_json_error(self):
        proc = self._run_bridge("{}")
        out = proc.stdout.strip()
        result = json.loads(out.splitlines()[-1])
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["kind"], "bad_request")

    def test_probe_edge_offline_shape(self):
        """probe falha dentro do protocolo quando edge_tts ausente —
        mas o JSON sai íntegro qualquer que seja o resultado."""
        proc = self._run_bridge(
            json.dumps({"provider": "edge", "op": "probe"}))
        result = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertIn("ok", result)

    def test_missing_bridge_fails_closed(self):
        """Sem bridge resolvível: erro JSON + exit != 0, nunca traceback."""
        tmp = tempfile.mkdtemp(prefix="9d-nb-")
        try:
            # run.py copiado p/ dir sem runtime staged → nenhum candidato
            for name in ("run.py", "asm_tts_bridge_mode.py"):
                shutil.copy2(os.path.join(DESKTOP, name),
                             os.path.join(tmp, name))
            proc = subprocess.run(
                [sys.executable, os.path.join(tmp, "run.py"),
                 "--internal-asm-tts-bridge"],
                input="{}", capture_output=True, text=True,
                timeout=60, cwd=tmp,
                env={**os.environ,
                     "ASM_SCENE_ENGINE_BRIDGE": "/no/such/bridge.py"},
                creationflags=(
                    subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0))
            self.assertNotEqual(proc.returncode, 0)
            result = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertEqual(result["status"], "error")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestAsciiEspeakData(unittest.TestCase):
    """_ensure_ascii_espeak_data: espeak recebe data_path como utf-8→ANSI —
    prefixo não-ASCII quebra. A cópia espelhada deve ficar em dir ASCII."""

    def test_nonascii_path_is_mirrored(self):
        import asm_tts_bridge_mode as bm
        try:
            import espeakng_loader
        except ImportError:
            self.skipTest("espeakng_loader ausente no env de teste")
        tmp = tempfile.mkdtemp(prefix="9d-esp-")
        fake_root = os.path.join(tmp, "Ção único", "espeak-ng-data")
        os.makedirs(fake_root)
        with open(os.path.join(fake_root, "phontab"), "w") as fh:
            fh.write("x")
        mirror_base = os.path.join(tmp, "ascii-base")
        os.makedirs(mirror_base)
        orig = espeakng_loader.get_data_path
        env = {"ProgramData": mirror_base, "TEMP": mirror_base,
               "TMP": mirror_base}
        try:
            espeakng_loader.get_data_path = lambda: fake_root
            with mock.patch.dict(os.environ, env):
                bm._ensure_ascii_espeak_data()
            resolved = espeakng_loader.get_data_path()
            self.assertNotEqual(resolved, fake_root)
            resolved.encode("ascii")  # deve ser ASCII-safe
            self.assertTrue(bm._espeak_data_complete(resolved))
            # idempotente: segunda chamada reusa o espelho existente
            with mock.patch.dict(os.environ, env):
                bm._ensure_ascii_espeak_data()
            self.assertEqual(resolved, espeakng_loader.get_data_path())
        finally:
            espeakng_loader.get_data_path = orig
            shutil.rmtree(tmp, ignore_errors=True)

    def test_ascii_path_unchanged(self):
        import asm_tts_bridge_mode as bm
        try:
            import espeakng_loader
        except ImportError:
            self.skipTest("espeakng_loader ausente no env de teste")
        orig = espeakng_loader.get_data_path
        try:
            espeakng_loader.get_data_path = lambda: r"C:\ascii\only\path"
            bm._ensure_ascii_espeak_data()
            self.assertEqual(
                espeakng_loader.get_data_path(), r"C:\ascii\only\path")
        finally:
            espeakng_loader.get_data_path = orig


@unittest.skipUnless(os.name == "nt", "Job Objects são Windows-only")
class TestKillOnCloseJob(unittest.TestCase):
    """Fase 9D — kill abrupto do host não pode deixar engine órfão."""

    def _sleeper(self):
        return subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(300)"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW)

    def test_assign_registers_and_release_kills(self):
        proc = self._sleeper()
        try:
            se._assign_kill_on_close(proc)
            self.assertIn(proc.pid, se._JOB_HANDLES)
            se._release_job(proc)  # último handle → SO mata a árvore
            self.assertNotIn(proc.pid, se._JOB_HANDLES)
            self.assertIsNotNone(proc.wait(timeout=15))
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=15)

    def test_release_without_assign_is_noop(self):
        proc = self._sleeper()
        try:
            se._release_job(proc)  # nunca atribuído — não pode matar
            self.assertIsNone(proc.poll())
        finally:
            proc.kill()
            proc.wait(timeout=15)


if __name__ == "__main__":
    unittest.main()
