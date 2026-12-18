"""R3C-4B — deterministic FFmpeg+FFprobe packaging contract tests."""
import json
import os
import stat
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils import ffmpeg_resolver
from tools import fetch_ffmpeg_pair

MANIFEST_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "packaging", "ffmpeg", "manifest.json",
)


def _load_manifest():
    with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _make_exe(path, payload=b"MZ-fake"):
    with open(path, "wb") as f:
        f.write(payload)
    return path


class ManifestContract(unittest.TestCase):
    def test_manifest_schema(self):
        m = _load_manifest()
        self.assertEqual(m["schema_version"], 1)
        for k in ("provider", "release_tag", "version", "build_variant",
                  "platform", "arch", "archive_url", "archive_sha256",
                  "ffmpeg_sha256", "ffprobe_sha256", "source_commit",
                  "license_class"):
            self.assertTrue(m[k], k)

    def test_archive_url_pinned(self):
        m = _load_manifest()
        self.assertEqual(
            m["archive_url"],
            "https://github.com/GyanD/codexffmpeg/releases/download/"
            "7.1.1/ffmpeg-7.1.1-essentials_build.zip",
        )
        self.assertNotIn("latest", m["archive_url"].lower())

    def test_archive_sha_exact(self):
        m = _load_manifest()
        self.assertEqual(
            m["archive_sha256"].upper(),
            "04861D3339C5EBE38B56C19A15CF2C0CC97F5DE4FA8910E4D47E5E6404E4A2D4",
        )

    def test_exe_hashes_full_sha256(self):
        m = _load_manifest()
        self.assertEqual(len(m["ffmpeg_sha256"]), 64)
        self.assertEqual(len(m["ffprobe_sha256"]), 64)

    def test_required_config_present(self):
        m = _load_manifest()
        for flag in ("--enable-gpl", "--enable-version3", "--enable-libx264"):
            self.assertIn(flag, m["required_configuration"])
        self.assertIn("--enable-nonfree", m["forbidden_configuration"])


class FrozenResolution(unittest.TestCase):
    def setUp(self):
        ffmpeg_resolver._reset_media_tool_cache()
        self.tmp = tempfile.mkdtemp()
        self.bin_dir = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin_dir, exist_ok=True)
        self._frozen = mock.patch.object(ffmpeg_resolver.sys, "frozen", True,
                                         create=True)
        self._meipass = mock.patch.object(ffmpeg_resolver.sys, "_MEIPASS",
                                          self.tmp, create=True)
        self._frozen.start()
        self._meipass.start()

    def tearDown(self):
        self._frozen.stop()
        self._meipass.stop()
        ffmpeg_resolver._reset_media_tool_cache()

    def _stage_valid(self):
        with mock.patch.object(ffmpeg_resolver, "_is_valid_ffmpeg",
                               return_value=True):
            _make_exe(os.path.join(self.bin_dir, "ffmpeg.exe"))
            _make_exe(os.path.join(self.bin_dir, "ffprobe.exe"))
            return True

    def test_frozen_pair_missing_fails(self):
        with self.assertRaises(ffmpeg_resolver.MediaToolResolutionError):
            ffmpeg_resolver.get_ffmpeg_path()

    def test_frozen_ffprobe_missing_fails(self):
        _make_exe(os.path.join(self.bin_dir, "ffmpeg.exe"))
        with self.assertRaises(ffmpeg_resolver.MediaToolResolutionError):
            ffmpeg_resolver.get_ffprobe_path()

    def test_frozen_no_path_fallback(self):
        with mock.patch.object(ffmpeg_resolver.shutil, "which") as w:
            with self.assertRaises(ffmpeg_resolver.MediaToolResolutionError):
                ffmpeg_resolver.get_ffmpeg_path()
        w.assert_not_called()

    def test_frozen_no_imageio_fallback(self):
        with mock.patch.dict(sys.modules, {"imageio_ffmpeg": mock.MagicMock()}):
            with self.assertRaises(ffmpeg_resolver.MediaToolResolutionError):
                ffmpeg_resolver.get_ffmpeg_path()

    def test_frozen_valid_pair_resolves(self):
        _make_exe(os.path.join(self.bin_dir, "ffmpeg.exe"))
        _make_exe(os.path.join(self.bin_dir, "ffprobe.exe"))
        with mock.patch.object(ffmpeg_resolver, "_is_valid_ffmpeg",
                               return_value=True):
            ff = ffmpeg_resolver.get_ffmpeg_path()
            fp = ffmpeg_resolver.get_ffprobe_path()
        self.assertTrue(ff.endswith(os.path.join("bin", "ffmpeg.exe")))
        self.assertTrue(fp.endswith(os.path.join("bin", "ffprobe.exe")))

    def test_frozen_pair_atomic(self):
        """ffmpeg não resolve sozinho se ffprobe ausente."""
        _make_exe(os.path.join(self.bin_dir, "ffmpeg.exe"))
        with self.assertRaises(ffmpeg_resolver.MediaToolResolutionError):
            ffmpeg_resolver.get_ffmpeg_path()

    def test_sanitized_error_no_path_leak(self):
        try:
            ffmpeg_resolver.get_ffmpeg_path()
        except ffmpeg_resolver.MediaToolResolutionError as exc:
            self.assertNotIn(self.tmp, str(exc))
            self.assertIn("FFmpeg", str(exc))


class DevResolution(unittest.TestCase):
    def setUp(self):
        ffmpeg_resolver._reset_media_tool_cache()
        self.tmp = tempfile.mkdtemp()
        self.patchers = [
            mock.patch.object(ffmpeg_resolver.sys, "frozen", False,
                              create=True),
        ]
        for p in self.patchers:
            p.start()

    def tearDown(self):
        for p in self.patchers:
            p.stop()
        ffmpeg_resolver._reset_media_tool_cache()

    def test_env_pair_dir_preferred(self):
        _make_exe(os.path.join(self.tmp, "ffmpeg.exe"))
        _make_exe(os.path.join(self.tmp, "ffprobe.exe"))
        with mock.patch.dict(os.environ, {"ASM_FFMPEG_BIN_DIR": self.tmp}):
            with mock.patch.object(ffmpeg_resolver, "_is_valid_ffmpeg",
                                   return_value=True):
                ff = ffmpeg_resolver.get_ffmpeg_path()
        self.assertEqual(ff, os.path.join(self.tmp, "ffmpeg.exe"))

    def test_staged_pair_preferred(self):
        stage = ffmpeg_resolver._staged_bin_dir()
        if not (os.path.isfile(os.path.join(stage, "ffmpeg.exe"))
                and os.path.isfile(os.path.join(stage, "ffprobe.exe"))):
            self.skipTest("staged pair não materializado ainda")
        ff = ffmpeg_resolver.get_ffmpeg_path()
        fp = ffmpeg_resolver.get_ffprobe_path()
        self.assertTrue(ff.startswith(stage))
        self.assertTrue(fp.startswith(stage))

    def test_get_ffprobe_path_central_api(self):
        self.assertTrue(callable(ffmpeg_resolver.get_ffprobe_path))


class Delegation(unittest.TestCase):
    def test_media_probe_delegates(self):
        import slide_render.media_probe as mp
        with mock.patch.object(
            mp, "get_ffprobe_path", return_value="C:/x/ffprobe.exe"
        ) as g:
            self.assertEqual(mp._ffprobe_bin(), "C:/x/ffprobe.exe")
            g.assert_called_once()

    def test_pipeline_delegates(self):
        import local_render.pipeline as pl
        with mock.patch.object(
            pl, "get_ffprobe_path", return_value="C:/x/ffprobe.exe"
        ) as g:
            self.assertEqual(pl._get_ffprobe_path(), "C:/x/ffprobe.exe")
            g.assert_called_once()


class FetchVerification(unittest.TestCase):
    def setUp(self):
        self.m = _load_manifest()
        self.tmp = tempfile.mkdtemp()

    def _zip_with(self, members):
        zpath = os.path.join(self.tmp, "a.zip")
        with zipfile.ZipFile(zpath, "w") as z:
            for name, data in members.items():
                z.writestr(name, data)
        return zpath

    def test_zip_traversal_rejected(self):
        zpath = self._zip_with({"../evil.exe": b"x"})
        with zipfile.ZipFile(zpath) as z:
            with self.assertRaises(fetch_ffmpeg_pair.FetchError):
                fetch_ffmpeg_pair._extract_member(
                    z, "../evil.exe", "0" * 64)

    def test_exe_hash_mismatch_rejected(self):
        member = self.m["archive_ffmpeg_path"]
        zpath = self._zip_with({member: b"wrong-bytes"})
        with zipfile.ZipFile(zpath) as z:
            with self.assertRaises(fetch_ffmpeg_pair.FetchError):
                fetch_ffmpeg_pair._extract_member(
                    z, member, "f" * 64)

    def test_archive_hash_mismatch_rejected(self):
        zpath = self._zip_with({"x": b"y"})
        with self.assertRaises(fetch_ffmpeg_pair.FetchError):
            fetch_ffmpeg_pair._verify_archive(zpath, self.m)

    def test_offline_no_network(self):
        cache = os.path.join(self.tmp, "cache")
        os.makedirs(cache)
        with mock.patch.object(fetch_ffmpeg_pair.urllib.request,
                               "urlretrieve") as dl:
            with self.assertRaises(fetch_ffmpeg_pair.FetchError):
                fetch_ffmpeg_pair.stage_pair(cache_dir=cache, offline=True)
        dl.assert_not_called()

    def test_partial_pair_never_promoted(self):
        stage = os.path.join(self.tmp, "stage")
        cache = os.path.join(self.tmp, "cache2")
        os.makedirs(cache)
        # Archive com hash errado → nunca promove.
        zpath = os.path.join(cache, self.m["archive_filename"])
        with zipfile.ZipFile(zpath, "w") as z:
            z.writestr(self.m["archive_ffmpeg_path"], b"ff")
            z.writestr(self.m["archive_ffprobe_path"], b"fp")
        with self.assertRaises(fetch_ffmpeg_pair.FetchError):
            fetch_ffmpeg_pair.stage_pair(cache_dir=cache, offline=True,
                                         stage_dir=stage)
        self.assertFalse(
            os.path.exists(os.path.join(stage, "ffmpeg.exe")))
        self.assertFalse(
            os.path.exists(os.path.join(stage, "ffprobe.exe")))


class PairPromotionTransaction(unittest.TestCase):
    """R3C-4B1 — promoção transacional por diretório (M1)."""

    def setUp(self):
        self.parent = tempfile.mkdtemp()
        self.stage_dir = os.path.join(self.parent, "bin")
        self.new_dir = tempfile.mkdtemp(prefix="bin.__new__",
                                        dir=self.parent)
        self.new_ff = _make_exe(os.path.join(self.new_dir, "ffmpeg.exe"),
                                b"MZ-new-ffmpeg")
        self.new_fp = _make_exe(os.path.join(self.new_dir, "ffprobe.exe"),
                                b"MZ-new-ffprobe")
        self.m = dict(_load_manifest())
        self.m["ffmpeg_sha256"] = fetch_ffmpeg_pair._sha256_file(self.new_ff)
        self.m["ffprobe_sha256"] = fetch_ffmpeg_pair._sha256_file(self.new_fp)

    def _seed_old_pair(self):
        os.makedirs(self.stage_dir, exist_ok=True)
        old_ff = _make_exe(os.path.join(self.stage_dir, "ffmpeg.exe"),
                           b"MZ-old-ffmpeg")
        old_fp = _make_exe(os.path.join(self.stage_dir, "ffprobe.exe"),
                           b"MZ-old-ffprobe")
        return (fetch_ffmpeg_pair._sha256_file(old_ff),
                fetch_ffmpeg_pair._sha256_file(old_fp))

    def _final_hashes(self):
        ff = os.path.join(self.stage_dir, "ffmpeg.exe")
        fp = os.path.join(self.stage_dir, "ffprobe.exe")
        if not (os.path.isfile(ff) and os.path.isfile(fp)):
            return None
        return (fetch_ffmpeg_pair._sha256_file(ff),
                fetch_ffmpeg_pair._sha256_file(fp))

    def test_success_promotes_new_pair_and_removes_backup(self):
        self._seed_old_pair()
        fetch_ffmpeg_pair._promote_pair_dir(self.new_dir, self.stage_dir,
                                            self.m)
        self.assertEqual(
            self._final_hashes(),
            (self.m["ffmpeg_sha256"], self.m["ffprobe_sha256"]))
        leftovers = [d for d in os.listdir(self.parent)
                     if d.startswith("bin.__")]
        self.assertEqual(leftovers, [])

    def test_failure_before_old_rename_keeps_pair(self):
        old = self._seed_old_pair()
        with mock.patch.object(fetch_ffmpeg_pair.os, "replace",
                               side_effect=PermissionError("locked")):
            with self.assertRaises(fetch_ffmpeg_pair.FetchError):
                fetch_ffmpeg_pair._promote_pair_dir(
                    self.new_dir, self.stage_dir, self.m)
        self.assertEqual(self._final_hashes(), old)

    def test_failure_promoting_new_dir_rolls_back(self):
        old = self._seed_old_pair()
        real_replace = os.replace

        def flaky(src, dst):
            # Falha persistente apenas na promoção new->bin (por src);
            # restore bak->bin continua possível.
            if os.path.basename(src).startswith("bin.__new__"):
                raise PermissionError("inject: promotion fails")
            return real_replace(src, dst)

        with mock.patch.object(fetch_ffmpeg_pair.time, "sleep",
                               lambda *_: None), \
             mock.patch.object(fetch_ffmpeg_pair.os, "replace", flaky):
            with self.assertRaises(fetch_ffmpeg_pair.FetchError):
                fetch_ffmpeg_pair._promote_pair_dir(
                    self.new_dir, self.stage_dir, self.m)
        self.assertEqual(self._final_hashes(), old)
        self.assertFalse(any(d.startswith("bin.__bak__")
                             for d in os.listdir(self.parent)))

    def test_post_promotion_rehash_failure_rolls_back(self):
        old = self._seed_old_pair()
        real_sha = fetch_ffmpeg_pair._sha256_file
        state = {"promoted": False}
        real_replace = os.replace

        def tracking_replace(src, dst):
            result = real_replace(src, dst)
            if os.path.basename(dst) == "bin":
                state["promoted"] = True
            return result

        def flaky_sha(path):
            if state["promoted"]:
                return "0" * 64
            return real_sha(path)

        with mock.patch.object(fetch_ffmpeg_pair.os, "replace",
                               tracking_replace), \
             mock.patch.object(fetch_ffmpeg_pair, "_sha256_file",
                               flaky_sha):
            with self.assertRaises(fetch_ffmpeg_pair.FetchError):
                fetch_ffmpeg_pair._promote_pair_dir(
                    self.new_dir, self.stage_dir, self.m)
        self.assertEqual(self._final_hashes(), old)

    def test_no_previous_pair_failure_leaves_no_partial(self):
        # Sem pair anterior; falha na promoção → nenhum exe final parcial.
        def flaky(src, dst):
            if os.path.basename(dst) == "bin":
                raise PermissionError("inject")
            return real_replace(src, dst)

        real_replace = os.replace
        with mock.patch.object(fetch_ffmpeg_pair.os, "replace", flaky):
            with self.assertRaises(fetch_ffmpeg_pair.FetchError):
                fetch_ffmpeg_pair._promote_pair_dir(
                    self.new_dir, self.stage_dir, self.m)
        self.assertIsNone(self._final_hashes())
        self.assertFalse(os.path.exists(
            os.path.join(self.stage_dir, "ffmpeg.exe")))
        self.assertFalse(os.path.exists(
            os.path.join(self.stage_dir, "ffprobe.exe")))

    def test_transient_lock_retries_then_succeeds(self):
        self._seed_old_pair()
        attempts = {"n": 0}
        real_replace = os.replace

        def flaky(src, dst):
            if os.path.basename(dst) == "bin" and attempts["n"] < 2:
                attempts["n"] += 1
                raise PermissionError("WinError 32 transient")
            return real_replace(src, dst)

        with mock.patch.object(fetch_ffmpeg_pair.time, "sleep",
                               lambda *_: None), \
             mock.patch.object(fetch_ffmpeg_pair.os, "replace", flaky):
            fetch_ffmpeg_pair._promote_pair_dir(
                self.new_dir, self.stage_dir, self.m)
        self.assertEqual(
            self._final_hashes(),
            (self.m["ffmpeg_sha256"], self.m["ffprobe_sha256"]))
        self.assertEqual(attempts["n"], 2)

    def test_persistent_lock_bounded_failure(self):
        self._seed_old_pair()
        attempts = {"n": 0}

        def always_locked(src, dst):
            attempts["n"] += 1
            raise PermissionError("persistent WinError 32")

        with mock.patch.object(fetch_ffmpeg_pair.time, "sleep",
                               lambda *_: None), \
             mock.patch.object(fetch_ffmpeg_pair.os, "replace",
                               always_locked):
            with self.assertRaises(fetch_ffmpeg_pair.FetchError):
                fetch_ffmpeg_pair._promote_pair_dir(
                    self.new_dir, self.stage_dir, self.m)
        self.assertLessEqual(attempts["n"], 10)


class ComponentTokenCheck(unittest.TestCase):
    """R3C-4B1 — component check deve ser token-aware (MINOR)."""

    def test_substring_does_not_satisfy(self):
        self.assertFalse(
            fetch_ffmpeg_pair._has_component("notlibx264 aac", "libx264"))
        self.assertFalse(
            fetch_ffmpeg_pair._has_component("libx264foo aac", "libx264"))
        self.assertFalse(
            fetch_ffmpeg_pair._has_component("myeq volume", "eq"))
        self.assertFalse(
            fetch_ffmpeg_pair._has_component("loudnormalizer", "loudnorm"))

    def test_real_tokens_match(self):
        self.assertTrue(fetch_ffmpeg_pair._has_component(
            " V..... libx264              libx264 H.264", "libx264"))
        self.assertTrue(fetch_ffmpeg_pair._has_component(
            " T.. loudnorm           A->A       loudness", "loudnorm"))
        self.assertTrue(fetch_ffmpeg_pair._has_component(
            " ... eq                 V->V       equalizer", "eq"))


class PipelineResolutionContract(unittest.TestCase):
    """R3C-4B1 — _probe_media_signature: falha de resolução → None (M2)."""

    def test_signature_resolution_error_returns_none(self):
        import local_render.pipeline as pipeline
        with mock.patch.object(
                pipeline, "_get_ffprobe_path",
                side_effect=ffmpeg_resolver.MediaToolResolutionError("x")):
            self.assertIsNone(
                pipeline._probe_media_signature("qualquer.mp4"))

    def test_signature_generic_failure_returns_none(self):
        import local_render.pipeline as pipeline
        with mock.patch.object(pipeline, "_get_ffprobe_path",
                               side_effect=RuntimeError("boom")):
            self.assertIsNone(
                pipeline._probe_media_signature("qualquer.mp4"))

    def test_has_audio_resolution_error_returns_false(self):
        import local_render.pipeline as pipeline
        with mock.patch.object(
                pipeline, "_get_ffprobe_path",
                side_effect=ffmpeg_resolver.MediaToolResolutionError("x")):
            self.assertFalse(pipeline._video_has_audio("qualquer.mp4"))


class LivePairValidation(unittest.TestCase):
    """Valida o par staged real (somente se materializado)."""

    def setUp(self):
        self.stage = ffmpeg_resolver._staged_bin_dir()
        self.ff = os.path.join(self.stage, "ffmpeg.exe")
        self.fp = os.path.join(self.stage, "ffprobe.exe")
        if not (os.path.isfile(self.ff) and os.path.isfile(self.fp)):
            self.skipTest("staged pair não materializado")

    def test_staged_pair_hashes_match_manifest(self):
        m = _load_manifest()
        self.assertEqual(fetch_ffmpeg_pair._sha256_file(self.ff),
                         m["ffmpeg_sha256"])
        self.assertEqual(fetch_ffmpeg_pair._sha256_file(self.fp),
                         m["ffprobe_sha256"])

    def test_staged_pair_validates(self):
        m = _load_manifest()
        info = fetch_ffmpeg_pair._validate_pair(self.ff, self.fp, m)
        self.assertIn("7.1.1", info["ffmpeg_version"])
        self.assertIn("7.1.1", info["ffprobe_version"])


if __name__ == "__main__":
    unittest.main()
