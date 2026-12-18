"""
Cliente de checagem de versão/update.

ESTA FASE: update desativado para uso pessoal/local.
Não consulta servidor externo. O módulo é preservado para referência futura.
"""

from typing import Optional
from config.settings import APP_VERSION, LICENSING_MODE


def _is_update_disabled() -> bool:
    return str(LICENSING_MODE).lower() == "disabled-personal-use"


def _parse_version(version: str) -> tuple[int, ...]:
    parts = []
    for part in (version or "").split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        parts.append(int(digits or 0))
    return tuple(parts or [0])


def _is_newer_version(latest_version: str, current_version: str) -> bool:
    latest = _parse_version(latest_version)
    current = _parse_version(current_version)
    max_len = max(len(latest), len(current))
    latest += (0,) * (max_len - len(latest))
    current += (0,) * (max_len - len(current))
    return latest > current


def check_for_update(license_key: Optional[str] = None) -> dict:
    """
    Consulta o servidor se há nova versão disponível.

    No modo pessoal, retorna resposta local sem rede.
    """
    if _is_update_disabled():
        return {
            "has_update": False,
            "current_version": APP_VERSION,
            "latest_version": APP_VERSION,
            "is_mandatory": False,
            "download_url": None,
            "changelog": None,
            "updates_allowed": True,
        }

    # Modo online não implementado nesta fase.
    return {
        "has_update": False,
        "current_version": APP_VERSION,
        "latest_version": APP_VERSION,
        "is_mandatory": False,
        "download_url": None,
        "changelog": None,
        "updates_allowed": False,
    }
