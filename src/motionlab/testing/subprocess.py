"""Propagacao do guarda offline para processos Python filhos."""

from __future__ import annotations

import os
from pathlib import Path

from .network_guard import ALLOW_EXTERNAL_ENV, OFFLINE_CHILD_ENV


def repository_root() -> Path:
    return Path(__file__).resolve().parents[3]


def offline_python_env(base: dict[str, str] | None = None) -> dict[str, str]:
    """Ambiente que instala o guarda antes do codigo do processo filho.

    A propagacao usa ``tools/offline_python/sitecustomize.py``. Ela cobre
    Python filho, nao binarios nativos; binarios precisam de guards proprios
    ou isolamento operacional externo.
    """
    root = repository_root()
    env = dict(os.environ if base is None else base)
    pythonpath_parts = [str(root / "tools" / "offline_python")]
    existing = env.get("PYTHONPATH")
    if existing:
        pythonpath_parts.append(existing)
    env["PYTHONPATH"] = os.pathsep.join(pythonpath_parts)
    env[OFFLINE_CHILD_ENV] = "1"
    env.pop(ALLOW_EXTERNAL_ENV, None)
    return env
