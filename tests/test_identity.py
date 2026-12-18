"""Verificacao do isolamento da identidade provisoria MotionLab."""

from __future__ import annotations

import os
import re
from pathlib import Path

import motionlab
from motionlab.identity import (
    CONFIG_NAMESPACE,
    ENV_PREFIX,
    LEGACY_PRODUCT_IDS,
    PRODUCT_ID,
    PRODUCT_NAME,
    PRODUCT_VERSION,
    WINDOWS_APP_ID,
    ensure_directories,
    resolve_identity,
)

ROOT = Path(__file__).resolve().parents[1]


def test_identity_is_centralized_and_exported():
    assert PRODUCT_NAME == "MotionLab"
    assert PRODUCT_ID == "motionlab"
    assert PRODUCT_VERSION == motionlab.__version__
    assert motionlab.__product__ == PRODUCT_NAME
    assert motionlab.__product_id__ == PRODUCT_ID
    assert CONFIG_NAMESPACE == "motionlab"
    assert ENV_PREFIX == "MOTIONLAB_"
    assert WINDOWS_APP_ID.startswith("MotionLab.")


def test_motionlab_home_gives_reproducible_isolated_paths(tmp_path):
    env = {"MOTIONLAB_HOME": str(tmp_path)}
    first = resolve_identity(env)
    second = resolve_identity(env)
    assert first == second
    assert first.config_dir == tmp_path / "config"
    assert first.data_dir == tmp_path / "data"
    assert first.cache_dir == tmp_path / "cache"
    assert first.log_dir == tmp_path / "logs"
    assert first.temp_dir == tmp_path / "temp"
    for path in (first.config_dir, first.data_dir, first.cache_dir, first.log_dir, first.temp_dir):
        assert path.is_absolute()


def test_specific_directory_overrides_have_precedence(tmp_path):
    home = tmp_path / "home"
    custom_config = tmp_path / "custom-config"
    custom_cache = tmp_path / "custom-cache"
    env = {
        "MOTIONLAB_HOME": str(home),
        "MOTIONLAB_CONFIG_DIR": str(custom_config),
        "MOTIONLAB_CACHE_DIR": str(custom_cache),
    }
    identity = resolve_identity(env)
    assert identity.config_dir == custom_config
    assert identity.cache_dir == custom_cache
    assert identity.data_dir == home / "data"


def test_ensure_directories_creates_only_motionlab_tree(tmp_path):
    identity = resolve_identity({"MOTIONLAB_HOME": str(tmp_path)})
    ensure_directories(identity)
    for path in (identity.config_dir, identity.data_dir, identity.cache_dir, identity.log_dir, identity.temp_dir):
        assert path.is_dir()
    assert not (tmp_path / "AnimatedSlidesMaker").exists()
    assert not (tmp_path / "WhiteboardMaker").exists()
    assert not (tmp_path / "Kinetostory").exists()


def test_identity_does_not_collide_with_legacy_products(tmp_path):
    identity = resolve_identity({"MOTIONLAB_HOME": str(tmp_path)})
    assert PRODUCT_ID not in LEGACY_PRODUCT_IDS
    for path in (identity.config_dir, identity.data_dir, identity.cache_dir, identity.log_dir, identity.temp_dir):
        lowered = str(path).lower()
        for legacy in LEGACY_PRODUCT_IDS:
            assert legacy not in lowered


def test_empty_platform_environment_values_do_not_resolve_to_cwd():
    identity = resolve_identity({"APPDATA": "", "LOCALAPPDATA": "", "TEMP": ""})
    cwd = str(Path.cwd()).lower()
    for path in (identity.config_dir, identity.data_dir, identity.cache_dir, identity.log_dir, identity.temp_dir):
        assert path.is_absolute()
        assert not str(path).lower().startswith(cwd)


def test_windows_default_paths_are_namespaced_without_legacy_names():
    user_root = "C:\\Users" + "\\fixture"
    env = {
        "APPDATA": user_root + r"\AppData\Roaming",
        "LOCALAPPDATA": user_root + r"\AppData\Local",
        "TEMP": user_root + r"\AppData\Local\Temp",
    }
    identity = resolve_identity(env)
    assert str(identity.config_dir).lower().endswith(os.path.join("motionlab", "config").lower())
    assert "motionlab" in str(identity.data_dir).lower()
    for forbidden in LEGACY_PRODUCT_IDS:
        assert forbidden not in str(identity.config_dir).lower()
        assert forbidden not in str(identity.data_dir).lower()


def test_new_core_source_has_no_legacy_product_dependency():
    forbidden = ("AnimatedSlidesMaker", "WhiteboardMaker", "Kinetostory")
    offenders = []
    for path in (ROOT / "src" / "motionlab").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for name in forbidden:
            if name in text:
                offenders.append(f"{path}:{name}")
    assert offenders == []


def test_new_core_source_has_no_machine_specific_absolute_paths():
    windows_user = r"[A-Za-z]:[\\/]" + "Users" + r"[\\/]"
    posix_home = "/" + "home" + r"/[^/'\s]+"
    project_drive = r"D:[\\/]" + "Projetos"
    pattern = re.compile("(" + "|".join((windows_user, posix_home, project_drive)) + ")")
    offenders = []
    for base in (ROOT / "src" / "motionlab", ROOT / "tests"):
        for path in base.rglob("*.py"):
            if pattern.search(path.read_text(encoding="utf-8")):
                offenders.append(str(path))
    assert offenders == []
