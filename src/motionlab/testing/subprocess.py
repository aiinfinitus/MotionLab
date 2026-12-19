"""Propagacao dos guardas offline para processos filhos instrumentados."""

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


def node_guard_uri() -> str:
    """URI do guarda Node versionado no repositorio."""
    return (repository_root() / "tools" / "node_network_guard.mjs").as_uri()


def offline_node_env(base: dict[str, str] | None = None) -> dict[str, str]:
    """Ambiente que carrega o guarda Node antes do codigo do processo filho.

    ``NODE_OPTIONS`` so cobre processos Node iniciados com essa variavel. Ele
    nao instrumenta binarios nativos, Chromium ou processos que limpem/omitam o
    ambiente controlado.
    """
    env = dict(os.environ if base is None else base)
    guard_option = f"--import {node_guard_uri()}"
    existing = env.get("NODE_OPTIONS", "").strip()
    env["NODE_OPTIONS"] = f"{guard_option} {existing}".strip()
    env[OFFLINE_CHILD_ENV] = "1"
    env.pop(ALLOW_EXTERNAL_ENV, None)
    return env
