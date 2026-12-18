"""Diretor: decide o que cada cena mostra. tres adaptadores, um contrato.

- rules : zero IA, dicionario + heuristicas. Sempre disponivel.
- local : modelo pequeno local (llama.cpp / OpenAI-compatible em localhost).
- cloud : endpoint OpenAI-compatible com BYOK (1 chamada por video).

O roteador escolhe a ordem conforme a politica (offline | hibrido | nuvem) e
nunca deixa o diretor bloquear o render: ha sempre um fallback.
"""

from __future__ import annotations

from .router import DirectorRouter, DirectorRequest, PlanResult, modes
from .rules import plan_with_rules

__all__ = [
    "DirectorRouter",
    "DirectorRequest",
    "PlanResult",
    "modes",
    "plan_with_rules",
]
