"""Identidade provisoria e caminhos de produto do MotionLab.

Este modulo e o unico ponto do codigo novo que conhece nome, namespace e
diretorios do aplicativo. Ele nao cria diretorios na importacao e nao depende
dos produtos legados vendorizados.
"""

from __future__ import annotations

import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

PRODUCT_NAME = "MotionLab"
PRODUCT_ID = "motionlab"
PRODUCT_VERSION = "0.1.0"
CONFIG_NAMESPACE = "motionlab"
ENV_PREFIX = "MOTIONLAB_"
WINDOWS_APP_ID = "MotionLab.Dev"
LEGACY_PRODUCT_IDS = ("animatedslidesmaker", "whiteboardmaker", "kinetostory")

HOME_ENV = "MOTIONLAB_HOME"
CONFIG_ENV = "MOTIONLAB_CONFIG_DIR"
DATA_ENV = "MOTIONLAB_DATA_DIR"
CACHE_ENV = "MOTIONLAB_CACHE_DIR"
LOG_ENV = "MOTIONLAB_LOG_DIR"
TEMP_ENV = "MOTIONLAB_TEMP_DIR"


@dataclass(frozen=True)
class ProductIdentity:
    """Identidade e diretorios efetivos, sem efeito colateral."""

    product_name: str
    product_id: str
    version: str
    config_namespace: str
    windows_app_id: str
    config_dir: Path
    data_dir: Path
    cache_dir: Path
    log_dir: Path
    temp_dir: Path

    def as_dict(self) -> dict[str, str]:
        return {
            "product_name": self.product_name,
            "product_id": self.product_id,
            "version": self.version,
            "config_namespace": self.config_namespace,
            "windows_app_id": self.windows_app_id,
            "config_dir": str(self.config_dir),
            "data_dir": str(self.data_dir),
            "cache_dir": str(self.cache_dir),
            "log_dir": str(self.log_dir),
            "temp_dir": str(self.temp_dir),
        }


def _absolute(path: str | Path) -> Path:
    return Path(path).expanduser().resolve(strict=False)


def _env_path(env: Mapping[str, str], name: str) -> Path | None:
    value = env.get(name)
    return _absolute(value) if value else None


def _env_or_default(env: Mapping[str, str], name: str, default: str | Path) -> str | Path:
    value = env.get(name)
    return value if value else default


def resolve_identity(env: Mapping[str, str] | None = None) -> ProductIdentity:
    """Resolve caminhos reproduziveis a partir de env explicita.

    ``MOTIONLAB_HOME`` e a raiz de isolamento usada por testes e ambientes
    portateis. Overrides especificos por diretorio tem precedencia sobre ela.
    """
    env = os.environ if env is None else env
    home = _env_path(env, HOME_ENV)
    if home is not None:
        base_config = home / "config"
        base_data = home / "data"
        base_cache = home / "cache"
        base_log = home / "logs"
        base_temp = home / "temp"
    elif sys.platform.startswith("win"):
        roaming = _absolute(_env_or_default(env, "APPDATA", Path.home() / "AppData" / "Roaming"))
        local = _absolute(_env_or_default(env, "LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        base_config = roaming / PRODUCT_NAME / "config"
        base_data = local / PRODUCT_NAME / "data"
        base_cache = local / PRODUCT_NAME / "cache"
        base_log = local / PRODUCT_NAME / "logs"
        base_temp = _absolute(_env_or_default(env, "TEMP", tempfile.gettempdir())) / PRODUCT_NAME
    else:
        xdg_config = _absolute(_env_or_default(env, "XDG_CONFIG_HOME", Path.home() / ".config"))
        xdg_data = _absolute(_env_or_default(env, "XDG_DATA_HOME", Path.home() / ".local" / "share"))
        xdg_cache = _absolute(_env_or_default(env, "XDG_CACHE_HOME", Path.home() / ".cache"))
        base_config = xdg_config / PRODUCT_ID
        base_data = xdg_data / PRODUCT_ID
        base_cache = xdg_cache / PRODUCT_ID
        base_log = xdg_data / PRODUCT_ID / "logs"
        base_temp = _absolute(_env_or_default(env, "TMPDIR", tempfile.gettempdir())) / PRODUCT_ID

    return ProductIdentity(
        product_name=PRODUCT_NAME,
        product_id=PRODUCT_ID,
        version=PRODUCT_VERSION,
        config_namespace=CONFIG_NAMESPACE,
        windows_app_id=WINDOWS_APP_ID,
        config_dir=_env_path(env, CONFIG_ENV) or base_config,
        data_dir=_env_path(env, DATA_ENV) or base_data,
        cache_dir=_env_path(env, CACHE_ENV) or base_cache,
        log_dir=_env_path(env, LOG_ENV) or base_log,
        temp_dir=_env_path(env, TEMP_ENV) or base_temp,
    )


def ensure_directories(identity: ProductIdentity) -> ProductIdentity:
    """Cria apenas os diretorios MotionLab resolvidos explicitamente."""
    for path in (
        identity.config_dir,
        identity.data_dir,
        identity.cache_dir,
        identity.log_dir,
        identity.temp_dir,
    ):
        path.mkdir(parents=True, exist_ok=True)
    return identity
