"""Avaliacao honesta do gate de isolamento Chromium.

O navegador e um processo nativo fora do controle dos monkeypatches Python/Node.
Por isso a disponibilidade de Chrome/Chromium nunca pode ser convertida em prova
offline sem um mecanismo operacional de isolamento que tambem cubra processos
filhos do navegador.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Any, Iterable


def _first_existing(paths: Iterable[Path]) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    for path in paths:
        try:
            if not path.is_file():
                continue
            resolved = str(path.resolve())
        except OSError:
            continue
        key = resolved.lower()
        if key in seen:
            continue
        seen.add(key)
        found.append({"name": path.name, "path": resolved, "source": "standard-path"})
    return found


def discover_chromium_browsers() -> list[dict[str, str]]:
    """Descobre navegadores Chromium-based ja instalados, sem baixar nada."""
    candidates: list[dict[str, str]] = []
    seen: set[str] = set()
    for command in ("chrome", "chromium", "chromium-browser", "msedge"):
        location = shutil.which(command)
        if location:
            resolved = str(Path(location).resolve())
            key = resolved.lower()
            if key not in seen:
                seen.add(key)
                candidates.append({"name": command, "path": resolved, "source": "PATH"})
    if sys.platform.startswith("win"):
        roots = [
            os.environ.get("ProgramFiles"),
            os.environ.get("ProgramFiles(x86)"),
            os.environ.get("LocalAppData"),
        ]
        suffixes = [
            Path("Google") / "Chrome" / "Application" / "chrome.exe",
            Path("Microsoft") / "Edge" / "Application" / "msedge.exe",
            Path("Chromium") / "Application" / "chrome.exe",
        ]
        paths = [Path(root) / suffix for root in roots if root for suffix in suffixes]
        for item in _first_existing(paths):
            key = item["path"].lower()
            if key not in seen:
                seen.add(key)
                candidates.append(item)
    return candidates


def detect_os_network_isolation() -> dict[str, Any]:
    """Detecta isolamento operacional realmente disponivel.

    Nenhum mecanismo seguro e autorizado esta implementado na F0.2-R1. Em
    particular, a suite nao altera firewall global, adaptadores, politicas do
    Windows nem baixa/cria ambientes pesados. Variaveis de ambiente ou simples
    declaracoes do operador nao sao aceitas como prova.
    """
    return {
        "available": False,
        "mechanism": None,
        "evidence_status": "NOT_VERIFIED",
        "reason": (
            "nenhum mecanismo autorizado e verificavel de isolamento de rede "
            "operacional para processos nativos esta configurado nesta fase"
        ),
        "required_future_gate": (
            "antes de homologar renderizacao nativa/offline completa, executar "
            "probe Chromium dentro de container, VM, namespace ou controle de "
            "firewall temporario autorizado que cubra processos filhos"
        ),
    }


def evaluate_chromium_isolation_gate(
    *,
    browsers: list[dict[str, str]] | None = None,
    isolation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Avalia o gate sem transformar ausencia de evidencia em PASS."""
    discovered = discover_chromium_browsers() if browsers is None else list(browsers)
    isolation_state = detect_os_network_isolation() if isolation is None else dict(isolation)
    browser_available = bool(discovered)
    isolation_available = isolation_state.get("available") is True

    if not browser_available:
        probe_reason = "browser_unavailable"
    elif not isolation_available:
        probe_reason = "os_isolation_unavailable"
    else:
        probe_reason = "probe_executor_not_configured"

    probe_execution = {
        "status": "NOT_RUN",
        "reason": probe_reason,
        "external_probe_url": "not_executed_without_os_isolation",
        "loopback_probe_url": "not_executed_without_os_isolation",
    }
    external_block = {
        "status": "NOT_VERIFIED",
        "reason": "probe externo nao executado; nenhuma garantia offline de navegador foi observada",
    }
    loopback_preservation = {
        "status": "NOT_VERIFIED",
        "reason": "probe loopback de navegador nao executado; preservacao nao demonstrada neste gate",
    }
    return {
        "gate": "chromium_os_network_isolation",
        "overall_status": "NOT_VERIFIED",
        "browser_availability": {
            "status": "AVAILABLE" if browser_available else "NOT_AVAILABLE",
            "browsers": discovered,
        },
        "os_isolation_availability": isolation_state,
        "probe_execution": probe_execution,
        "external_block_result": external_block,
        "loopback_preservation": loopback_preservation,
        "false_pass_guard": (
            "PASS exige browser disponivel, isolamento operacional verificado, "
            "probe executado, destino externo bloqueado e loopback preservado"
        ),
    }
