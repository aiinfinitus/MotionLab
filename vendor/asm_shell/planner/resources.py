"""Resolução central de recursos estáticos do planner (prompts, schema).

Dev: relativo à raiz do pacote (animatedslidesmaker-desktop/).
Frozen (PyInstaller): relativo a sys._MEIPASS — build_desktop.spec
copia planner/prompts e planner/schema preservando a hierarquia.

Fail-closed: recurso ausente → PlannerResourceError. Nunca resolve
contra o CWD nem contra caminhos externos ao bundle.
"""

import os
import sys


class PlannerResourceError(FileNotFoundError):
    """Recurso estático do planner ausente ou inválido no runtime."""


def _bundle_root() -> str:
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", None)
        if not base:
            raise PlannerResourceError(
                "Runtime empacotado sem sys._MEIPASS.")
        return os.path.realpath(base)
    return os.path.realpath(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def resource_path(relative_path: str) -> str:
    """Resolve um recurso relativo à raiz do bundle.

    Aceita apenas caminhos relativos com '/'; rejeita absolutos,
    '..' e NUL. O resultado deve existir como arquivo dentro do bundle.
    """
    if not isinstance(relative_path, str) or not relative_path \
            or "\x00" in relative_path or os.path.isabs(relative_path):
        raise PlannerResourceError("Caminho de recurso inválido.")
    norm = relative_path.replace("\\", "/").strip("/")
    parts = norm.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise PlannerResourceError("Caminho de recurso inválido.")
    base = _bundle_root()
    full = os.path.realpath(os.path.join(base, *parts))
    try:
        inside = os.path.commonpath((base, full)) == base
    except ValueError:
        inside = False
    if not inside:
        raise PlannerResourceError("Recurso fora do bundle.")
    if not os.path.isfile(full):
        raise PlannerResourceError(
            f"Recurso do planner ausente: {relative_path}")
    return full


def read_resource(relative_path: str, encoding: str = "utf-8") -> str:
    with open(resource_path(relative_path), "r",
              encoding=encoding) as fh:
        return fh.read()
