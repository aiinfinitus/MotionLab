"""Canonicalização + hashing determinístico de artefatos do planner.

stable_json() produz a forma canônica usada para identidade SHA-256:
chaves ordenadas recursivamente, sem espaços, UTF-8. A mesma regra vale
para request identity e output identity (§59/§60) — nunca inclui
credenciais.
"""

from __future__ import annotations

import hashlib
import json


def stable_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


def sha256_of(value) -> str:
    return hashlib.sha256(stable_json(value).encode("utf-8")).hexdigest()


def request_identity(request_payload: dict) -> str:
    """Identidade determinística do pedido de planejamento.

    request_payload deve conter APENAS campos não-sensíveis:
    texto normalizado, versões de prompt/schema, mode, idioma, modelo.
    """
    return sha256_of(request_payload)


def plan_identity(plan: dict) -> str:
    """SHA-256 canônico do StoryboardPlan validado."""
    return sha256_of(plan)
